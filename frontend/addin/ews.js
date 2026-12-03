/* ═══════════════════════════════════════════════════════════════════════
   Outlook-Add-in – das Postfach SELBST lesen (Weg B, 2026-12-03)
   ───────────────────────────────────────────────────────────────────────
   Nur aktiv, wenn der Administrator unter Einstellungen → E-Mail das Lesen
   durch das Add-in eingeschaltet hat: dann traegt das Manifest das Recht
   `ReadWriteMailbox`, und erst damit erlaubt Outlook `makeEwsRequestAsync`.

   DAS RECHT IST GROSS – EWS koennte damit auch senden, verschieben, loeschen.
   Deshalb gilt hier:
   * Es gibt GENAU EINEN Weg zu `makeEwsRequestAsync` (`_rufen`), und der
     nimmt nur einen Vorgang aus der festen Liste `VORGAENGE` an – allesamt
     lesend: FindFolder, GetFolder, FindItem, GetItem. Ein Waechter
     (`tests/test_addin_postfach_ui.js`) prueft die Liste und dass kein
     anderer Aufruf existiert.
   * Kein freies XML: jede Anfrage entsteht aus einer Vorlage, jeder Wert geht
     durch `x()` (XML-Maskierung). Ein Suchwort mit `<`, `"` oder `]]>` bleibt
     ein Wert.
   * Das Modell baut NIE eine Anfrage – die Kriterien kommen aus dem Formular
     oder aus `/api/email/postfach/filter`, das sie serverseitig prueft.

   Gemessen am Exchange 2019 im Haus (ueber den Server-Weg, dieselben
   Operationen): Volltext ueber den Suchordner `AllItems` mit Einschraenkung auf
   `IPM.Note` 1,4 s, Gespraech ueber `AllItems` 1,3 s. AQS (QueryString) taugt
   dort nicht – deshalb Restriktionen.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var VORGAENGE = ['FindFolder', 'GetFolder', 'FindItem', 'GetItem'];
    var NS_T = 'http://schemas.microsoft.com/exchange/services/2006/types';
    var NS_M = 'http://schemas.microsoft.com/exchange/services/2006/messages';
    var HTML_JE_MAIL = 150000;     // je Nachricht an den Server (Deckel dort: 1 MB)
    var GET_JE_AUFRUF = 3;         // Antwortgroesse von makeEwsRequestAsync begrenzt

    var _ordner = null;            // { alle: FolderId|null, aus: [FolderId…] }

    function x(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[c];
        });
    }

    function postfach() {
        try { return Office.context.mailbox; } catch (e) { return null; }
    }

    /* Kann Outlook hier ueberhaupt EWS-Anfragen stellen? (Das RECHT zeigt sich
       erst am ersten Aufruf – ein altes Manifest ohne ReadWriteMailbox meldet
       dann einen Fehler, den `fehlerText` in Klartext uebersetzt.) */
    function verfuegbar() {
        var mb = postfach();
        return !!(mb && typeof mb.makeEwsRequestAsync === 'function');
    }

    function umschlag(rumpf) {
        return '<?xml version="1.0" encoding="utf-8"?>' +
            '<soap:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"' +
            ' xmlns:m="' + NS_M + '" xmlns:t="' + NS_T + '"' +
            ' xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">' +
            '<soap:Header><t:RequestServerVersion Version="Exchange2013"/></soap:Header>' +
            '<soap:Body>' + rumpf + '</soap:Body></soap:Envelope>';
    }

    /* Der EINZIGE Weg zu makeEwsRequestAsync. */
    function _rufen(vorgang, rumpf) {
        return new Promise(function (ok, fehler) {
            if (VORGAENGE.indexOf(vorgang) < 0) {
                fehler(new Error('EWS-Vorgang nicht erlaubt: ' + vorgang));
                return;
            }
            // Der Rumpf MUSS mit genau diesem Vorgang beginnen – sonst koennte
            // ein Aufrufer unter einem erlaubten Namen einen anderen schicken.
            if (rumpf.indexOf('<m:' + vorgang + ' ') !== 0 && rumpf.indexOf('<m:' + vorgang + '>') !== 0) {
                fehler(new Error('EWS-Rumpf passt nicht zum Vorgang ' + vorgang));
                return;
            }
            var mb = postfach();
            if (!mb || typeof mb.makeEwsRequestAsync !== 'function') {
                fehler(new Error('kein_ews'));
                return;
            }
            try {
                mb.makeEwsRequestAsync(umschlag(rumpf), function (erg) {
                    if (!erg || erg.status !== 'succeeded') {
                        var f = new Error((erg && erg.error && erg.error.message) || 'EWS-Anfrage gescheitert');
                        f.code = erg && erg.error && erg.error.code;
                        fehler(f);
                        return;
                    }
                    var doc;
                    try {
                        doc = new DOMParser().parseFromString(String(erg.value || ''), 'text/xml');
                    } catch (e) { fehler(e); return; }
                    // Jede Antwortnachricht traegt ihren eigenen ResponseCode.
                    var codes = doc.getElementsByTagNameNS(NS_M, 'ResponseCode');
                    for (var i = 0; i < codes.length; i++) {
                        var c = codes[i].textContent;
                        if (c && c !== 'NoError' && c !== 'ErrorItemNotFound') {
                            var txt = doc.getElementsByTagNameNS(NS_M, 'MessageText')[0];
                            fehler(new Error(c + (txt ? ': ' + txt.textContent : '')));
                            return;
                        }
                    }
                    ok(doc);
                });
            } catch (e) { fehler(e); }
        });
    }

    function kind(el, name) {
        if (!el) return null;
        var l = el.getElementsByTagNameNS(NS_T, name);
        return l.length ? l[0] : null;
    }
    function text(el, name) {
        var k = kind(el, name);
        return k ? (k.textContent || '') : '';
    }

    /* ── Ordner: AllItems + was nie dazugehoert ─────────────────────────── */
    function ordnerHolen() {
        if (_ordner) return Promise.resolve(_ordner);
        var such = '<m:FindFolder Traversal="Shallow"><m:FolderShape><t:BaseShape>IdOnly</t:BaseShape>' +
            '</m:FolderShape><m:Restriction><t:IsEqualTo><t:FieldURI FieldURI="folder:DisplayName"/>' +
            '<t:FieldURIOrConstant><t:Constant Value="AllItems"/></t:FieldURIOrConstant></t:IsEqualTo>' +
            '</m:Restriction><m:ParentFolderIds><t:DistinguishedFolderId Id="root"/></m:ParentFolderIds>' +
            '</m:FindFolder>';
        var aus = '<m:GetFolder><m:FolderShape><t:BaseShape>IdOnly</t:BaseShape></m:FolderShape>' +
            '<m:FolderIds><t:DistinguishedFolderId Id="deleteditems"/>' +
            '<t:DistinguishedFolderId Id="junkemail"/><t:DistinguishedFolderId Id="drafts"/>' +
            '</m:FolderIds></m:GetFolder>';
        return Promise.all([
            _rufen('FindFolder', such).catch(function () { return null; }),
            _rufen('GetFolder', aus).catch(function () { return null; })
        ]).then(function (r) {
            var alle = null;
            if (r[0]) {
                var f = r[0].getElementsByTagNameNS(NS_T, 'FolderId')[0];
                if (f) alle = f.getAttribute('Id');
            }
            var ausIds = [];
            if (r[1]) {
                var l = r[1].getElementsByTagNameNS(NS_T, 'FolderId');
                for (var i = 0; i < l.length; i++) ausIds.push(l[i].getAttribute('Id'));
            }
            _ordner = { alle: alle, aus: ausIds };
            return _ordner;
        });
    }

    function elternXml(ordnerArt, o) {
        if (ordnerArt === 'inbox') return '<t:DistinguishedFolderId Id="inbox"/>';
        if (ordnerArt === 'sent') return '<t:DistinguishedFolderId Id="sentitems"/>';
        if (o.alle) return '<t:FolderId Id="' + x(o.alle) + '"/>';
        // Ohne AllItems: Posteingang und Gesendete (die beiden Ordner, in denen
        // ein Gespraech fast immer vollstaendig liegt). Die Oberflaeche sagt es.
        return '<t:DistinguishedFolderId Id="inbox"/><t:DistinguishedFolderId Id="sentitems"/>';
    }

    /* ── Restriktion aus GEPRUEFTEN Kriterien ───────────────────────────── */
    function enthaelt(feld, wert) {
        return '<t:Contains ContainmentMode="Substring" ContainmentComparison="IgnoreCase">' +
            '<t:FieldURI FieldURI="' + feld + '"/><t:Constant Value="' + x(wert) + '"/></t:Contains>';
    }
    function vergleich(op, feld, wert) {
        return '<t:' + op + '><t:FieldURI FieldURI="' + feld + '"/><t:FieldURIOrConstant>' +
            '<t:Constant Value="' + x(wert) + '"/></t:FieldURIOrConstant></t:' + op + '>';
    }
    function iso(sek) {
        try { return new Date(sek * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z'); } catch (e) { return ''; }
    }
    function restriktion(k) {
        k = k || {};
        var teile = ['<t:Contains ContainmentMode="Prefixed" ContainmentComparison="IgnoreCase">' +
            '<t:FieldURI FieldURI="item:ItemClass"/><t:Constant Value="IPM.Note"/></t:Contains>'];
        if (k.text) teile.push('<t:Or>' + enthaelt('item:Subject', k.text) + enthaelt('item:Body', k.text) + '</t:Or>');
        if (k.von) teile.push(enthaelt('message:Sender', k.von));
        if (k.seit) teile.push(vergleich('IsGreaterThanOrEqualTo', 'item:DateTimeReceived', iso(k.seit)));
        if (k.bis) teile.push(vergleich('IsLessThan', 'item:DateTimeReceived', iso(k.bis)));
        if (k.ungelesen === true) teile.push(vergleich('IsEqualTo', 'message:IsRead', 'false'));
        if (k.anhang === true) teile.push(vergleich('IsEqualTo', 'item:HasAttachments', 'true'));
        if (k.gespraech) teile.push(vergleich('IsEqualTo', 'item:ConversationId', k.gespraech));
        return '<m:Restriction><t:And>' + teile.join('') + '</t:And></m:Restriction>';
    }

    function adresse(el) {
        var mb = kind(el, 'Mailbox');
        return { adresse: text(mb, 'EmailAddress'), name: text(mb, 'Name') };
    }

    function kopfAus(msg, ordnerArt) {
        var von = adresse(kind(msg, 'From') || kind(msg, 'Sender'));
        var id = kind(msg, 'ItemId');
        var cid = kind(msg, 'ConversationId');
        var datum = text(msg, 'DateTimeReceived');
        return {
            id: id ? id.getAttribute('Id') : '',
            gespraech: cid ? cid.getAttribute('Id') : '',
            eltern: (kind(msg, 'ParentFolderId') || { getAttribute: function () { return ''; } }).getAttribute('Id'),
            von: von.adresse, von_name: von.name,
            an: text(msg, 'DisplayTo') ? [text(msg, 'DisplayTo')] : [],
            betreff: text(msg, 'Subject'),
            datum: datum,
            ungelesen: text(msg, 'IsRead') === 'false',
            anhang: text(msg, 'HasAttachments') === 'true',
            ordner: ordnerArt === 'sent' ? 'sent' : (ordnerArt === 'inbox' ? 'inbox' : '')
        };
    }

    var KOPF_FELDER = ['item:Subject', 'message:From', 'message:Sender', 'item:DateTimeReceived',
        'message:IsRead', 'item:HasAttachments', 'item:ConversationId', 'item:ParentFolderId',
        'item:DisplayTo'];

    /* Kopfdaten passender Nachrichten, neueste zuerst. */
    function suchen(kriterien, limit) {
        var k = kriterien || {};
        var n = Math.max(1, Math.min(parseInt(limit, 10) || 25, 300));
        return ordnerHolen().then(function (o) {
            var rumpf = '<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>' +
                '<t:AdditionalProperties>' + KOPF_FELDER.map(function (f) {
                    return '<t:FieldURI FieldURI="' + f + '"/>';
                }).join('') + '</t:AdditionalProperties></m:ItemShape>' +
                // Reserve fuer das Aussortieren von Papierkorb/Junk/Entwuerfen
                '<m:IndexedPageItemView MaxEntriesReturned="' + Math.min(n * 2, 400) +
                '" Offset="0" BasePoint="Beginning"/>' + restriktion(k) +
                '<m:SortOrder><t:FieldOrder Order="Descending"><t:FieldURI FieldURI="item:DateTimeReceived"/>' +
                '</t:FieldOrder></m:SortOrder><m:ParentFolderIds>' + elternXml(k.ordner || '', o) +
                '</m:ParentFolderIds></m:FindItem>';
            return _rufen('FindItem', rumpf).then(function (doc) {
                var liste = doc.getElementsByTagNameNS(NS_T, 'Message');
                var raus = [];
                for (var i = 0; i < liste.length && raus.length < n; i++) {
                    var kopf = kopfAus(liste[i], k.ordner || '');
                    if (kopf.eltern && o.aus.indexOf(kopf.eltern) >= 0) continue;
                    delete kopf.eltern;
                    raus.push(kopf);
                }
                return { treffer: raus, alleOrdner: !!o.alle || !!k.ordner };
            });
        });
    }

    function htmlKuerzen(h) {
        // Eingebettete Bilder sind kein Text und machen Megabytes aus.
        return String(h || '').replace(/data:[a-z]+\/[^"'\s)>]{60,}/gi, 'data:,').slice(0, HTML_JE_MAIL);
    }

    function nachrichtAus(msg) {
        var von = adresse(kind(msg, 'From'));
        var body = kind(msg, 'Body');
        var art = body ? String(body.getAttribute('BodyType') || '').toLowerCase() : '';
        var inhalt = body ? body.textContent || '' : '';
        function liste(name) {
            var el = kind(msg, name);
            if (!el) return [];
            var mbs = el.getElementsByTagNameNS(NS_T, 'Mailbox');
            var r = [];
            for (var i = 0; i < mbs.length && r.length < 50; i++) {
                var a = text(mbs[i], 'EmailAddress') || text(mbs[i], 'Name');
                if (a) r.push(a);
            }
            return r;
        }
        var id = kind(msg, 'ItemId');
        var cid = kind(msg, 'ConversationId');
        return {
            id: id ? id.getAttribute('Id') : '',
            gespraech: cid ? cid.getAttribute('Id') : '',
            von: von.adresse, von_name: von.name,
            an: liste('ToRecipients'), cc: liste('CcRecipients'),
            betreff: text(msg, 'Subject'), datum: text(msg, 'DateTimeReceived'),
            html: art === 'html' ? htmlKuerzen(inhalt) : '',
            text: art === 'html' ? '' : String(inhalt).slice(0, 20000)
        };
    }

    /* Volle Nachrichten (mit Inhalt) zu Kennungen – in kleinen Bloecken. */
    function lesen(ids) {
        var alle = (ids || []).filter(Boolean).slice(0, 40);
        var bloecke = [];
        for (var i = 0; i < alle.length; i += GET_JE_AUFRUF) bloecke.push(alle.slice(i, i + GET_JE_AUFRUF));
        var raus = [];
        return bloecke.reduce(function (kette, block) {
            return kette.then(function () {
                var rumpf = '<m:GetItem><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>' +
                    '<t:BodyType>HTML</t:BodyType><t:AdditionalProperties>' +
                    ['item:Subject', 'message:From', 'message:ToRecipients', 'message:CcRecipients',
                        'item:DateTimeReceived', 'item:Body', 'item:ConversationId'].map(function (f) {
                        return '<t:FieldURI FieldURI="' + f + '"/>';
                    }).join('') + '</t:AdditionalProperties></m:ItemShape><m:ItemIds>' +
                    block.map(function (id) { return '<t:ItemId Id="' + x(id) + '"/>'; }).join('') +
                    '</m:ItemIds></m:GetItem>';
                return _rufen('GetItem', rumpf).then(function (doc) {
                    var l = doc.getElementsByTagNameNS(NS_T, 'Message');
                    for (var j = 0; j < l.length; j++) raus.push(nachrichtAus(l[j]));
                });
            });
        }, Promise.resolve()).then(function () { return raus; });
    }

    /* Alle Nachrichten EINES Gespraechs, aelteste zuerst, mit Inhalt. */
    function verlauf(gespraech, limit) {
        if (!gespraech) return Promise.reject(new Error('kein_gespraech'));
        return suchen({ gespraech: gespraech, ordner: '' }, limit || 40).then(function (r) {
            var ids = r.treffer.slice().reverse().map(function (k) { return k.id; });
            return lesen(ids);
        });
    }

    /* Klartext fuer die typischen Fehler – vor allem das alte Manifest. */
    function fehlerText(e, T) {
        var m = String((e && e.message) || e || '');
        if (m === 'kein_ews') {
            return T('addin.pf_err_noews', 'Outlook erlaubt dem Add-in hier keinen Zugriff auf das Postfach.');
        }
        if (/permission|berechtigung|9030|9017|not\s*allowed|access/i.test(m) || (e && (e.code === 9030 || e.code === 9017))) {
            return T('addin.pf_err_perm',
                'Das installierte Add-in hat noch kein Leserecht für das Postfach. Die Administration muss die neue Manifest-Datei verteilen (Einstellungen → E-Mail).');
        }
        return m;
    }

    window.JarvisEws = {
        VORGAENGE: VORGAENGE.slice(),
        verfuegbar: verfuegbar,
        suchen: suchen,
        lesen: lesen,
        verlauf: verlauf,
        fehlerText: fehlerText,
        // nur fuer Waechter: Bausteine ohne Netz pruefbar
        _restriktion: restriktion,
        // Die Schranke selbst – fuer den Waechter. Kein neuer Weg: sie nimmt
        // weiterhin nur die vier lesenden Vorgaenge an.
        _rufen: _rufen,
        _x: x,
        _zuruecksetzen: function () { _ordner = null; }
    };
})();
