/* ═══════════════════════════════════════════════════════════════════════
   Outlook-Add-in – Postfach-Assistent (2026-12-03)
   ───────────────────────────────────────────────────────────────────────
   Reiter „Suche" (Suchen, Nachverfolgen, Auswerten) und der Block
   „Gesprächsverlauf" im Reiter „Nachricht".

   ZWEI WEGE ZUM POSTFACH – gewaehlt nach `/api/email/status` → `postfach_wege`:
   * `client` (Weg B): das Add-in liest selbst (`ews.js`), wenn der
     Administrator es eingeschaltet hat und Outlook EWS anbietet. Bevorzugt,
     weil der Server dafuer keine Zugangsdaten braucht.
   * `server` (Weg A): der Server liest mit den hinterlegten Zugangsdaten
     (Serverzugriff). Rueckfall, wenn Weg B scheitert (z.B. altes Manifest).
   Ist beides zu, sagt der Reiter das – Auswerten und Antworten der GEOEFFNETEN
   Nachricht gehen unabhaengig davon.

   Was hier NICHT passiert: kein Senden, kein Verschieben, kein Loeschen. Die
   Ergebnisse liest nur der Benutzer. Der Server prueft alles noch einmal –
   was hier steht, ist Benutzerfuehrung.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
    'use strict';

    var A = null;              // Schnittstelle aus addin.js (init)
    var _form = { frage: '', text: '', von: '', tage: '30', ordner: '', ungelesen: false, anhang: false };
    var _treffer = null;       // [{id, gespraech, von, betreff, datum, …}]
    var _gewaehlt = {};        // id → true
    var _beschreibung = '';
    var _nv = null;            // { art, gespraeche: [...] }
    var _nvArt = 'wartet_auf_mich';
    var _nvTage = '14';
    var _ergebnis = null;      // { text, quellen, titel } im Reiter Suche
    var _verlauf = null;       // { text, quellen } im Reiter Nachricht
    var _art = 'ueberblick';
    var _laeuft = false;

    function T(k, f) { return A ? A.T(k, f) : f; }
    function esc(s) { return A.esc(s); }
    function $(id) { return document.getElementById(id); }

    /* ── Weg ──────────────────────────────────────────────────────────── */
    function wege() { return ((A.status() || {}).postfach_wege) || {}; }
    function weg() {
        var w = wege();
        if (w.client && window.JarvisEws && window.JarvisEws.verfuegbar()) return 'client';
        if (w.server) return 'server';
        return '';
    }
    function wegHinweis() {
        var w = weg();
        if (w === 'client') return T('addin.pf_via_client', 'Gelesen wird direkt aus Outlook.');
        if (w === 'server') return T('addin.pf_via_server', 'Gelesen wird über den Server (Serverzugriff).');
        return '';
    }
    function keinWegText() {
        return T('addin.pf_no_way',
            'Für Suche und Gesprächsverlauf braucht es entweder den Serverzugriff oder das Lesen durch das Add-in – beides schaltet die Administration unter Einstellungen → E-Mail frei. Auswerten und Antworten der geöffneten Nachricht gehen trotzdem.');
    }

    /* Ein Vorgang ueber Weg B, bei Scheitern ueber Weg A (falls erlaubt). */
    function mitRueckfall(client, server) {
        var w = weg();
        if (w === 'client') {
            return client().catch(function (e) {
                if (wege().server) return server();
                throw new Error(window.JarvisEws.fehlerText(e, T));
            });
        }
        if (w === 'server') return server();
        return Promise.reject(new Error(keinWegText()));
    }

    function oeffnen(id) {
        if (!id) return;
        try { Office.context.mailbox.displayMessageForm(id); } catch (e) {
            if ($('ad-pf-status')) A.melde('ad-pf-status', T('addin.pf_open_fail', 'Outlook konnte die Nachricht nicht öffnen.'), 'fehler');
        }
    }

    function datum(s) {
        if (!s) return '';
        try { return new Date(s).toLocaleString(); } catch (e) { return s; }
    }

    /* ── Ergebnisanzeige (Text + Quellen) ─────────────────────────────── */
    function ergebnisHtml(praefix, e) {
        if (!e) return '';
        var t = [];
        if (e.titel) t.push('<p class="ad-hint" style="margin-top:8px;">' + esc(e.titel) + '</p>');
        t.push('<textarea id="' + praefix + '-text" class="ad-ausw" rows="12" readonly></textarea>');
        if (e.weggelassen) {
            t.push('<p class="ad-hint">' + esc(T('addin.pf_cut', '{n} weitere Nachrichten wurden nicht mit ausgewertet.')
                .replace('{n}', String(e.weggelassen))) + '</p>');
        }
        if (e.zurueckgehalten) {
            // Server liess Nachrichten mit zurueckgehaltenem Text weg (Ueberlast
            // oder zu aufwendig) – sie fehlen im Ergebnis, das muss sichtbar sein.
            t.push('<p class="ad-hint">' + esc(T('addin.pf_withheld', '{n} Nachrichten konnten gerade nicht gelesen werden (Server ausgelastet oder Nachricht zu aufwendig) und fehlen in der Auswertung – bitte gleich erneut versuchen.')
                .replace('{n}', String(e.zurueckgehalten))) + '</p>');
        }
        if (e.quellen && e.quellen.length) {
            t.push('<details class="ad-pf-quellen"><summary>' + esc(T('addin.pf_sources', 'Quellen')) +
                ' (' + e.quellen.length + ')</summary><ol>' + e.quellen.map(function (q) {
                    return '<li><button type="button" class="ad-linkbtn" data-pf-open="' + esc(q.id || '') + '"' +
                        (q.id ? '' : ' disabled') + '>' + esc(q.betreff || T('mail.log_nosubject', '(kein Betreff)')) +
                        '</button><span class="ad-hint"> · ' + esc(q.von_name || q.von || '') + ' · ' +
                        esc(datum(q.datum)) + '</span></li>';
                }).join('') + '</ol></details>');
        }
        t.push('<div class="ad-row" style="margin-top:6px;">' +
            '<button class="ad-btn" id="' + praefix + '-copy">' + esc(T('addin.eval_copy', 'Kopieren')) + '</button>' +
            '<button class="ad-btn" id="' + praefix + '-close" title="' + esc(T('addin.eval_close', 'Schließen')) + '">' +
            esc(T('addin.eval_close', 'Schließen')) + '</button></div>');
        return t.join('');
    }
    function ergebnisBinden(praefix, e, schliessen) {
        var ta = $(praefix + '-text');
        if (ta && e) ta.value = e.text || '';
        var kop = $(praefix + '-copy');
        if (kop) kop.addEventListener('click', function () { kopieren(ta, praefix); });
        var zu = $(praefix + '-close');
        if (zu) zu.addEventListener('click', schliessen);
    }
    function kopieren(ta, praefix) {
        if (!ta) return;
        var status = praefix === 'ad-vl-erg' ? 'ad-vl-status' : 'ad-pf-status';
        var ok = function () { A.melde(status, T('addin.eval_copied', '✓ Kopiert.'), 'ok'); };
        var alt = function () {
            try { ta.focus(); ta.select(); if (document.execCommand && document.execCommand('copy')) { ok(); return; } } catch (e) { }
            A.melde(status, T('addin.eval_copy_fail', 'Kopieren ist hier nicht möglich – markiere den Text und kopiere ihn von Hand.'), 'fehler');
        };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(ta.value).then(ok, alt);
        else alt();
    }

    /* ── Auswertung: Inhalte holen und an den Server ──────────────────── */
    function auswertenMit(ids, art, extra) {
        extra = extra || {};
        var rumpf = { art: art, frage: extra.frage || '', vorlage: extra.vorlage || '',
                      postfach: A.postfachAdresse(), lang: A.serverSprache() };
        return mitRueckfall(function () {
            return window.JarvisEws.lesen(ids).then(function (n) {
                return A.sende('/api/email/postfach/auswerten', 'POST',
                    Object.assign({ nachrichten: n }, rumpf));
            });
        }, function () {
            return A.sende('/api/email/postfach/auswerten', 'POST', Object.assign({ ids: ids }, rumpf));
        });
    }
    function verlaufAuswerten(gespraech) {
        return mitRueckfall(function () {
            return window.JarvisEws.verlauf(gespraech, 40).then(function (n) {
                if (!n.length) throw new Error(T('addin.pf_vl_none', 'Zu diesem Gespräch wurden keine Nachrichten gefunden.'));
                return A.sende('/api/email/postfach/verlauf', 'POST', {
                    nachrichten: n, postfach: A.postfachAdresse(), lang: A.serverSprache() });
            });
        }, function () {
            return A.sende('/api/email/postfach/verlauf', 'POST', {
                gespraech: gespraech, lang: A.serverSprache() });
        });
    }

    /* ═══ Block „Gesprächsverlauf" im Reiter Nachricht ════════════════ */
    function verlaufBlock() {
        if (!A) return '';
        var o = A.office();
        // Trennlinie und Ueberschrift setzt addin.js (Klapp-Container).
        var t = [];
        if (!weg()) {
            t.push('<div class="ad-empty">' + esc(keinWegText()) + '</div>');
            return t.join('');
        }
        var cid = '';
        try { cid = (A.item() && A.item().conversationId) || ''; } catch (e) { cid = ''; }
        if (!o || !cid) {
            t.push('<div class="ad-empty">' + esc(T('addin.vl_noconv', 'Outlook liefert für diese Nachricht keine Gesprächskennung.')) + '</div>');
            return t.join('');
        }
        t.push('<p class="ad-hint">' + esc(T('addin.vl_hint',
            'Holt alle Nachrichten dieses Gesprächs – auch aus „Gesendete Elemente“ und Unterordnern – und fasst Stand, offene Punkte, Zusagen und Fristen zusammen.')) +
            ' ' + esc(wegHinweis()) + '</p>');
        if (_verlauf) {
            t.push(ergebnisHtml('ad-vl-erg', _verlauf));
        } else {
            t.push('<button class="ad-btn ad-btn-primary ad-btn-block" id="ad-vl-run">' +
                esc(T('addin.vl_run', 'Verlauf auswerten')) + '</button>');
        }
        t.push('<p class="ad-status" id="ad-vl-status" style="margin-top:8px;"></p>');
        return t.join('');
    }
    function verlaufBinden() {
        var los = $('ad-vl-run');
        if (los) los.addEventListener('click', function () {
            if (_laeuft) return;
            var cid = '';
            try { cid = A.item().conversationId || ''; } catch (e) { cid = ''; }
            if (!cid) return;
            _laeuft = true;
            los.disabled = true;
            A.melde('ad-vl-status', T('addin.vl_working', 'Lese das Gespräch und werte es aus…'), 'laeuft');
            verlaufAuswerten(cid).then(function (d) {
                _laeuft = false;
                _verlauf = { text: d.text, quellen: d.quellen, weggelassen: d.weggelassen, zurueckgehalten: d.zurueckgehalten,
                    titel: T('addin.vl_done', '{n} Nachrichten ausgewertet.').replace('{n}', String(d.anzahl || 0)) };
                A.neuZeichnen();
            }).catch(function (e) {
                _laeuft = false;
                los.disabled = false;
                if (String(e.message) !== '401') A.melde('ad-vl-status', e.message, 'fehler');
            });
        });
        ergebnisBinden('ad-vl-erg', _verlauf, function () { _verlauf = null; A.neuZeichnen(); });
        quellenBinden();
    }
    function quellenBinden() {
        document.querySelectorAll('[data-pf-open]').forEach(function (b) {
            if (b._pfGebunden) return;
            b._pfGebunden = true;
            b.addEventListener('click', function () { oeffnen(b.getAttribute('data-pf-open')); });
        });
    }

    /* ═══ Reiter „Suche" ══════════════════════════════════════════════ */
    function formLesen() {
        if (!$('ad-pf-frage')) return;
        _form = {
            frage: $('ad-pf-frage').value, text: $('ad-pf-text').value, von: $('ad-pf-von').value,
            tage: $('ad-pf-tage').value, ordner: $('ad-pf-ordner').value,
            ungelesen: $('ad-pf-ungelesen').checked, anhang: $('ad-pf-anhang').checked
        };
    }
    function opt(wert, text, gewaehlt) {
        return '<option value="' + esc(wert) + '"' + (String(wert) === String(gewaehlt) ? ' selected' : '') + '>' + esc(text) + '</option>';
    }
    function tageOptionen(g) {
        return [['7', T('addin.pf_d7', 'letzte 7 Tage')], ['30', T('addin.pf_d30', 'letzte 30 Tage')],
            ['90', T('addin.pf_d90', 'letzte 90 Tage')], ['365', T('addin.pf_d365', 'letztes Jahr')],
            ['', T('addin.pf_dall', 'beliebig')]].map(function (p) { return opt(p[0], p[1], g); }).join('');
    }

    function zeichne() {
        var box = $('ad-suche-box');
        if (!box || !A) return;
        var t = [];
        if (!weg()) {
            t.push('<div class="ad-empty">' + esc(keinWegText()) + '</div>');
            box.innerHTML = t.join('');
            return;
        }
        t.push('<p class="ad-hint" style="margin-bottom:8px;">' + esc(T('addin.pf_hint',
            'Durchsucht dein eigenes Postfach. Die Ergebnisse siehst nur du – es wird nichts gesendet oder verschoben.')) +
            ' ' + esc(wegHinweis()) + '</p>');
        // Suche
        t.push('<div class="ad-field"><div class="ad-label-zeile"><label for="ad-pf-frage">' +
            esc(T('addin.pf_ask', 'Frage (optional)')) + '</label>' +
            (window.JarvisAddinMikro ? window.JarvisAddinMikro.knopf('ad-pf-frage', 'addin.mic_ask', 'Frage sprechen') : '') +
            '</div>' +
            '<input type="text" id="ad-pf-frage" data-tabfill-nein="Beispielfrage, kein Wert" placeholder="' +
            esc(T('addin.pf_ask_ph', 'z. B. Was hat Contoso im November zum Angebot geschrieben?')) + '"></div>');
        t.push('<div class="ad-grid2"><div class="ad-field"><label>' + esc(T('addin.pf_text', 'Suchwort')) +
            '</label><input type="text" id="ad-pf-text"></div><div class="ad-field"><label>' +
            esc(T('addin.pf_from', 'Von')) + '</label><input type="text" id="ad-pf-von"></div></div>');
        t.push('<div class="ad-grid2"><div class="ad-field"><label>' + esc(T('addin.pf_range', 'Zeitraum')) +
            '</label><select id="ad-pf-tage">' + tageOptionen(_form.tage) + '</select></div>' +
            '<div class="ad-field"><label>' + esc(T('addin.pf_folder', 'Ordner')) + '</label><select id="ad-pf-ordner">' +
            opt('', T('addin.pf_f_all', 'alle Ordner'), _form.ordner) +
            opt('inbox', T('addin.pf_f_inbox', 'Posteingang'), _form.ordner) +
            opt('sent', T('addin.pf_f_sent', 'Gesendete Elemente'), _form.ordner) + '</select></div></div>');
        t.push('<label class="ad-check"><input type="checkbox" id="ad-pf-ungelesen"' + (_form.ungelesen ? ' checked' : '') +
            '> <span>' + esc(T('addin.pf_unread', 'nur ungelesene')) + '</span></label>');
        t.push('<label class="ad-check"><input type="checkbox" id="ad-pf-anhang"' + (_form.anhang ? ' checked' : '') +
            '> <span>' + esc(T('addin.pf_attach', 'nur mit Anhang')) + '</span></label>');
        t.push('<button class="ad-btn ad-btn-primary ad-btn-block" id="ad-pf-run">' +
            esc(T('addin.pf_run', 'Suchen')) + '</button>');
        t.push('<p class="ad-status" id="ad-pf-status" style="margin-top:8px;"></p>');

        if (_treffer) {
            if (_beschreibung) t.push('<p class="ad-hint">' + esc(T('addin.pf_searched', 'Gesucht')) + ': ' + esc(_beschreibung) + '</p>');
            if (!_treffer.length) {
                t.push('<div class="ad-empty">' + esc(T('addin.pf_none', 'Keine passenden Nachrichten.')) + '</div>');
            } else {
                t.push('<div class="ad-pf-liste">' + _treffer.map(function (k) {
                    return '<div class="ad-pf-zeile"><input type="checkbox" data-pf-wahl="' + esc(k.id) + '"' +
                        (_gewaehlt[k.id] ? ' checked' : '') + ' aria-label="' + esc(T('addin.pf_pick', 'auswählen')) + '">' +
                        '<div class="ad-pf-info"><button type="button" class="ad-linkbtn" data-pf-open="' + esc(k.id) + '">' +
                        esc(k.betreff || T('mail.log_nosubject', '(kein Betreff)')) + '</button>' +
                        '<div class="ad-hint">' + (k.ungelesen ? '● ' : '') + esc(k.von_name || k.von || '') + ' · ' +
                        esc(datum(k.datum)) + (k.anhang ? ' · ' + esc(T('addin.pf_has_att', 'Anhang')) : '') + '</div></div></div>';
                }).join('') + '</div>');
                // Auswerten der Auswahl
                var vorl = A.vorlagen();
                var arten = opt('ueberblick', T('addin.pf_a_overview', 'Überblick'), _art);
                if (_form.frage) arten += opt('frage', T('addin.pf_a_question', 'Frage beantworten'), _art);
                if (vorl && vorl.liste) vorl.liste.forEach(function (v) {
                    arten += opt('vorlage:' + v.id, T('addin.eval_pick', 'Vorlage') + ': ' + v.name, _art);
                });
                t.push('<div class="ad-field" style="margin-top:8px;"><label>' + esc(T('addin.pf_eval_as', 'Auswerten als')) +
                    '</label><select id="ad-pf-art">' + arten + '</select></div>');
                t.push('<button class="ad-btn ad-btn-block" id="ad-pf-eval">' + esc(T('addin.pf_eval', 'Ausgewählte auswerten')) +
                    '</button><p class="ad-hint">' + esc(T('addin.pf_eval_hint', 'Ohne Auswahl werden die obersten 15 Treffer ausgewertet.')) + '</p>');
            }
        }
        if (_ergebnis) t.push(ergebnisHtml('ad-pf-erg', _ergebnis));

        // Nachverfolgung
        t.push('<div class="ad-sep"></div><div class="ad-h">' + esc(T('addin.nv_head', 'Nachverfolgen')) + '</div>');
        t.push('<p class="ad-hint">' + esc(T('addin.nv_hint',
            'Ermittelt aus Absender und Datum der letzten Nachricht je Gespräch, was noch offen ist – ohne KI.')) + '</p>');
        t.push('<div class="ad-grid2"><div class="ad-field"><label>' + esc(T('addin.nv_kind', 'Was')) + '</label><select id="ad-nv-art">' +
            opt('wartet_auf_mich', T('addin.nv_me', 'wartet auf mich'), _nvArt) +
            opt('wartet_auf_andere', T('addin.nv_others', 'wartet auf andere (seit 3 Tagen)'), _nvArt) +
            opt('offen', T('addin.nv_unread', 'ungelesene Gespräche'), _nvArt) + '</select></div>' +
            '<div class="ad-field"><label>' + esc(T('addin.pf_range', 'Zeitraum')) + '</label><select id="ad-nv-tage">' +
            opt('7', T('addin.pf_d7', 'letzte 7 Tage'), _nvTage) + opt('14', T('addin.nv_d14', 'letzte 14 Tage'), _nvTage) +
            opt('30', T('addin.pf_d30', 'letzte 30 Tage'), _nvTage) + '</select></div></div>');
        t.push('<button class="ad-btn ad-btn-block" id="ad-nv-run">' + esc(T('addin.nv_run', 'Anzeigen')) + '</button>');
        t.push('<p class="ad-status" id="ad-nv-status" style="margin-top:8px;"></p>');
        if (_nv) {
            if (!_nv.gespraeche.length) {
                t.push('<div class="ad-empty">' + esc(T('addin.nv_none', 'Nichts offen.')) + '</div>');
            } else {
                t.push('<div class="ad-pf-liste">' + _nv.gespraeche.map(function (g, i) {
                    var l = g.letzte || {};
                    return '<div class="ad-pf-zeile"><div class="ad-pf-info"><button type="button" class="ad-linkbtn" data-pf-open="' +
                        esc(l.id || '') + '">' + esc(g.betreff || T('mail.log_nosubject', '(kein Betreff)')) + '</button>' +
                        '<div class="ad-hint">' + esc(l.von_name || l.von || '') + ' · ' + esc(datum(l.datum)) + ' · ' +
                        esc(T('addin.nv_count', '{n} Nachrichten').replace('{n}', String(g.anzahl))) +
                        (g.ungelesen ? ' · ' + esc(T('addin.nv_unread_n', '{n} ungelesen').replace('{n}', String(g.ungelesen))) : '') +
                        '</div>' + (g.gespraech ? '<button type="button" class="ad-btn" style="margin-top:4px;" data-nv-vl="' + i + '">' +
                            esc(T('addin.vl_run', 'Verlauf auswerten')) + '</button>' : '') + '</div></div>';
                }).join('') + '</div>');
                t.push('<button class="ad-btn ad-btn-block" id="ad-nv-ueber" style="margin-top:6px;">' +
                    esc(T('addin.nv_overview', 'Überblick über diese Gespräche')) + '</button>');
            }
        }
        box.innerHTML = t.join('');
        binden();
    }

    function binden() {
        if ($('ad-pf-frage')) {
            $('ad-pf-frage').value = _form.frage; $('ad-pf-text').value = _form.text; $('ad-pf-von').value = _form.von;
        }
        ['ad-pf-frage', 'ad-pf-text', 'ad-pf-von'].forEach(function (id) {
            var e = $(id);
            if (e) e.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') suchen(); });
        });
        if ($('ad-pf-run')) $('ad-pf-run').addEventListener('click', suchen);
        // Spiegel _form.frage: ein Diktat, das nach dem Neuzeichnen ohne Feld
        // endet, steht beim naechsten Zeichnen im Feld (2026-12-20).
        if (window.JarvisAddinMikro) window.JarvisAddinMikro.binden('ad-pf-frage', 'ad-pf-status', 'addin.mic_ask', 'Frage sprechen',
            { lesen: function () { return _form.frage; }, schreiben: function (v) { _form.frage = v; } });
        document.querySelectorAll('[data-pf-wahl]').forEach(function (c) {
            c.addEventListener('change', function () { _gewaehlt[c.getAttribute('data-pf-wahl')] = c.checked; });
        });
        if ($('ad-pf-art')) $('ad-pf-art').addEventListener('change', function () { _art = this.value; });
        if ($('ad-pf-eval')) $('ad-pf-eval').addEventListener('click', auswahlAuswerten);
        if ($('ad-nv-art')) $('ad-nv-art').addEventListener('change', function () { _nvArt = this.value; });
        if ($('ad-nv-tage')) $('ad-nv-tage').addEventListener('change', function () { _nvTage = this.value; });
        if ($('ad-nv-run')) $('ad-nv-run').addEventListener('click', nachverfolgen);
        if ($('ad-nv-ueber')) $('ad-nv-ueber').addEventListener('click', nvUeberblick);
        document.querySelectorAll('[data-nv-vl]').forEach(function (b) {
            b.addEventListener('click', function () {
                var g = _nv && _nv.gespraeche[parseInt(b.getAttribute('data-nv-vl'), 10)];
                if (g) nvVerlauf(g, b);
            });
        });
        ergebnisBinden('ad-pf-erg', _ergebnis, function () { _ergebnis = null; zeichne(); });
        quellenBinden();
    }

    function kriterienAusForm() {
        var k = { ordner: _form.ordner || '' };
        if (_form.text.trim()) k.text = _form.text.trim().slice(0, 200);
        if (_form.von.trim()) k.von = _form.von.trim().slice(0, 200);
        if (_form.tage) k.seit = Math.floor(Date.now() / 1000) - parseInt(_form.tage, 10) * 86400;
        if (_form.ungelesen) k.ungelesen = true;
        if (_form.anhang) k.anhang = true;
        return k;
    }

    function beschaeftigt(knopf, an) {
        _laeuft = an;
        if (knopf) knopf.disabled = an;
    }

    function suchen() {
        if (_laeuft) return;
        formLesen();
        var knopf = $('ad-pf-run');
        beschaeftigt(knopf, true);
        A.melde('ad-pf-status', T('addin.pf_working', 'Suche…'), 'laeuft');
        var mitFrage = !!_form.frage.trim() && !_form.text.trim() && !_form.von.trim();
        var kriterien = mitFrage
            ? A.sende('/api/email/postfach/filter', 'POST', { frage: _form.frage }).then(function (d) {
                // Die Felder zeigen, was die Frage ergeben hat – der Benutzer
                // sieht, WONACH gesucht wird, und kann nachschaerfen.
                _form.text = d.kriterien.text || ''; _form.von = d.kriterien.von || '';
                _form.ordner = d.kriterien.ordner || ''; _form.ungelesen = !!d.kriterien.ungelesen;
                _form.anhang = !!d.kriterien.anhang;
                _beschreibung = d.beschreibung || '';
                return d.kriterien;
            })
            : Promise.resolve(kriterienAusForm());
        kriterien.then(function (k) {
            return mitRueckfall(function () {
                return window.JarvisEws.suchen(k, 50).then(function (r) {
                    if (!mitFrage) _beschreibung = '';
                    return r.treffer;
                });
            }, function () {
                return A.sende('/api/email/postfach/suche', 'POST', { kriterien: k, limit: 50 }).then(function (d) {
                    _beschreibung = d.beschreibung || _beschreibung;
                    return d.treffer;
                });
            });
        }).then(function (liste) {
            beschaeftigt(knopf, false);
            _treffer = liste || [];
            _gewaehlt = {};
            _art = mitFrage ? 'frage' : 'ueberblick';
            zeichne();
            A.melde('ad-pf-status', T('addin.pf_found', '{n} Treffer.').replace('{n}', String(_treffer.length)));
        }).catch(function (e) {
            beschaeftigt(knopf, false);
            if (String(e.message) !== '401') A.melde('ad-pf-status', e.message, 'fehler');
        });
    }

    function auswahlAuswerten() {
        if (_laeuft || !_treffer || !_treffer.length) return;
        var ids = _treffer.filter(function (k) { return _gewaehlt[k.id]; }).map(function (k) { return k.id; });
        if (!ids.length) ids = _treffer.slice(0, 15).map(function (k) { return k.id; });
        var art = _art || 'ueberblick';
        var extra = {};
        if (art.indexOf('vorlage:') === 0) { extra.vorlage = art.slice(8); art = 'vorlage'; }
        if (art === 'frage') extra.frage = _form.frage;
        var knopf = $('ad-pf-eval');
        beschaeftigt(knopf, true);
        A.melde('ad-pf-status', T('addin.pf_eval_working', 'Lese {n} Nachrichten und werte sie aus…').replace('{n}', String(ids.length)), 'laeuft');
        auswertenMit(ids, art, extra).then(function (d) {
            beschaeftigt(knopf, false);
            _ergebnis = { text: d.text, quellen: d.quellen, weggelassen: d.weggelassen, zurueckgehalten: d.zurueckgehalten,
                titel: T('addin.pf_eval_done', '{n} Nachrichten ausgewertet.').replace('{n}', String(d.anzahl || 0)) };
            zeichne();
        }).catch(function (e) {
            beschaeftigt(knopf, false);
            if (String(e.message) !== '401') A.melde('ad-pf-status', e.message, 'fehler');
        });
    }

    function nachverfolgen() {
        if (_laeuft) return;
        var knopf = $('ad-nv-run');
        var tage = parseInt(_nvTage, 10) || 14;
        beschaeftigt(knopf, true);
        A.melde('ad-nv-status', T('addin.nv_working', 'Sehe die Gespräche durch…'), 'laeuft');
        mitRueckfall(function () {
            var seit = Math.floor(Date.now() / 1000) - tage * 86400;
            return window.JarvisEws.suchen({ seit: seit, ordner: '' }, 300).then(function (r) {
                return A.sende('/api/email/postfach/nachverfolgung', 'POST', {
                    koepfe: r.treffer, ich: [A.postfachAdresse()], art: _nvArt, frist_tage: 3 });
            });
        }, function () {
            return A.sende('/api/email/postfach/nachverfolgung', 'POST', { art: _nvArt, tage: tage, frist_tage: 3 });
        }).then(function (d) {
            beschaeftigt(knopf, false);
            _nv = { art: _nvArt, gespraeche: d.gespraeche || [] };
            zeichne();
            A.melde('ad-nv-status', T('addin.nv_found', '{n} Gespräche.').replace('{n}', String(d.anzahl || 0)));
        }).catch(function (e) {
            beschaeftigt(knopf, false);
            if (String(e.message) !== '401') A.melde('ad-nv-status', e.message, 'fehler');
        });
    }

    function nvVerlauf(g, knopf) {
        if (_laeuft) return;
        beschaeftigt(knopf, true);
        A.melde('ad-nv-status', T('addin.vl_working', 'Lese das Gespräch und werte es aus…'), 'laeuft');
        verlaufAuswerten(g.gespraech).then(function (d) {
            beschaeftigt(knopf, false);
            _ergebnis = { text: d.text, quellen: d.quellen, weggelassen: d.weggelassen, zurueckgehalten: d.zurueckgehalten,
                titel: T('addin.vl_head', 'Gesprächsverlauf') + ': ' + (g.betreff || '') };
            zeichne();
            A.melde('ad-nv-status', '');
        }).catch(function (e) {
            beschaeftigt(knopf, false);
            if (String(e.message) !== '401') A.melde('ad-nv-status', e.message, 'fehler');
        });
    }

    function nvUeberblick() {
        if (_laeuft || !_nv || !_nv.gespraeche.length) return;
        var ids = _nv.gespraeche.map(function (g) { return g.letzte && g.letzte.id; }).filter(Boolean).slice(0, 30);
        var knopf = $('ad-nv-ueber');
        beschaeftigt(knopf, true);
        A.melde('ad-nv-status', T('addin.pf_eval_working', 'Lese {n} Nachrichten und werte sie aus…').replace('{n}', String(ids.length)), 'laeuft');
        auswertenMit(ids, 'ueberblick').then(function (d) {
            beschaeftigt(knopf, false);
            _ergebnis = { text: d.text, quellen: d.quellen, weggelassen: d.weggelassen, zurueckgehalten: d.zurueckgehalten,
                titel: T('addin.nv_overview', 'Überblick über diese Gespräche') };
            zeichne();
            A.melde('ad-nv-status', '');
        }).catch(function (e) {
            beschaeftigt(knopf, false);
            if (String(e.message) !== '401') A.melde('ad-nv-status', e.message, 'fehler');
        });
    }

    window.JarvisAddinPostfach = {
        init: function (api) { A = api; },
        zeichne: function () { formLesen(); zeichne(); },
        verlaufBlock: verlaufBlock,
        verlaufBinden: verlaufBinden,
        // Beim Wechsel der Nachricht gehoert der alte Verlauf nicht mehr dazu.
        nachrichtGewechselt: function () { _verlauf = null; },
        _weg: weg
    };
})();
