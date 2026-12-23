/*
 * Anonymisierer: gemeinsame Bausteine fuer alle Seiten.
 *
 *  - artText(art): Oberflaechentext je Datenart (EINE Tabelle – Chat-Bericht,
 *    Bestaetigungskarte und Rueckfrage lesen sie hier).
 *  - fragen(arten): Rueckfrage vor dem Schreiben nach aussen (Confluence-Knopf
 *    im Destillat). Ergebnis: Promise mit 'ausblenden' | 'klartext' | null
 *    (abgebrochen). Eigener Dialog statt window.confirm: drei Antworten, und
 *    confirm ist in Office-Aufgabenfenstern unterdrueckt.
 *  - exportSchuetzen(wurzel, umgebung): Chat als PDF. Das Dokument entsteht im
 *    Browser; seine Texte gehen vorher an den Server und kommen anonymisiert
 *    zurueck. Vorgeschrieben = ersetzt ohne Frage, sonst Rueckfrage.
 */
(function () {
    'use strict';

    // window.t kennt nur den Schluessel; fehlt er, kommt der Schluessel zurueck.
    function T(k, d) {
        var v = (typeof window.t === 'function') ? window.t(k) : '';
        return (v && v !== k) ? v : d;
    }

    var ARTEN = {
        PERSON: ['anon.art_person', 'Name'],
        EMAIL: ['anon.art_email', 'E-Mail-Adresse'],
        TELEFON: ['anon.art_telefon', 'Telefonnummer'],
        ADRESSE: ['anon.art_adresse', 'Anschrift'],
        GEBURTSDATUM: ['anon.art_geburtsdatum', 'Geburtsdatum'],
        IBAN: ['anon.art_iban', 'IBAN'],
        BIC: ['anon.art_bic', 'BIC'],
        KREDITKARTE: ['anon.art_kreditkarte', 'Kreditkartennummer'],
        STEUER_ID: ['anon.art_steuer_id', 'Steuer-ID'],
        SV_NUMMER: ['anon.art_sv_nummer', 'Sozialversicherungsnummer'],
        KV_NUMMER: ['anon.art_kv_nummer', 'Krankenversichertennummer'],
        AUSWEIS: ['anon.art_ausweis', 'Ausweisnummer'],
        GEHEIMNIS: ['anon.art_geheimnis', 'Geheimnis'],
        UNGEPRUEFT: ['anon.art_ungeprueft', 'nicht prüfbarer Teil']
    };

    function artText(art) {
        var e = ARTEN[art];
        return e ? T(e[0], e[1]) : String(art || '');
    }

    function liste(arten) {
        return Object.keys(arten || {}).sort().map(function (a) {
            return String(arten[a]) + '× ' + artText(a);
        }).join(', ');
    }

    /** ``opt`` (alles freiwillig): dokument, titel, text, klartext, anonym;
     *  ``anonym: false`` laesst den Knopf weg (nichts zu ersetzen moeglich). */
    function fragen(arten, opt) {
        opt = opt || {};
        var document = opt.dokument || window.document;
        return new Promise(function (fertig) {
            var huelle = document.createElement('div');
            huelle.className = 'anon-dialog-huelle';
            var d = document.createElement('div');
            d.className = 'anon-dialog';
            d.setAttribute('role', 'dialog');
            d.setAttribute('aria-modal', 'true');
            var h = document.createElement('h3');
            h.textContent = opt.titel || T('anon.rueckfrage_titel', 'Angaben vor dem Schreiben anonymisieren?');
            var p = document.createElement('p');
            p.textContent = (opt.text || T('anon.rueckfrage_text', 'Der Text enthält erkannte Angaben: {liste}. Anonymisiert werden sie durch Platzhalter ersetzt.'))
                .replace('{liste}', liste(arten));
            var kn = document.createElement('div');
            kn.className = 'anon-dialog-knoepfe';
            function knopf(cls, text, wert) {
                var b = document.createElement('button');
                b.type = 'button';
                if (cls) b.className = cls;
                b.textContent = text;
                b.addEventListener('click', function () { zu(wert); });
                kn.appendChild(b);
                return b;
            }
            function zu(wert) {
                document.removeEventListener('keydown', taste, true);
                huelle.remove();
                fertig(wert);
            }
            function taste(ev) { if (ev.key === 'Escape') { ev.preventDefault(); zu(null); } }
            knopf('', T('common.cancel', 'Abbrechen'), null);
            var haupt = knopf('', opt.klartext || T('anon.klartext', 'Im Klartext schreiben'), 'klartext');
            if (opt.anonym !== false) {
                haupt = knopf('anon-haupt', opt.anonym || T('anon.ausgeblendet', 'Anonymisiert schreiben'), 'ausblenden');
            }
            d.appendChild(h); d.appendChild(p); d.appendChild(kn);
            huelle.appendChild(d);
            document.body.appendChild(huelle);
            document.addEventListener('keydown', taste, true);
            try { haupt.focus(); } catch (e) { /* nur Komfort */ }
        });
    }

    var BLOCK = 'p,li,td,th,h1,h2,h3,h4,h5,h6,pre,blockquote,dt,dd,summary,figcaption,text,div,article';
    // Eigene Zutaten des Dokuments: Absender, Uhrzeit, Datum, Zaehler.
    var EIGENES = '.jv-pdf-kopf,.jv-pdf-datum,.jv-pdf-stats,script,style';

    /** Textknoten je Absatz bzw. Zelle; dazu der Spaltenkopf einer Tabelle. */
    function _stuecke(wurzel) {
        var gruppen = [], koepfe = [], je = new Map();
        var w = document.createTreeWalker(wurzel, NodeFilter.SHOW_TEXT, null);
        while (w.nextNode()) {
            var n = w.currentNode, el = n.parentElement;
            if (!n.nodeValue.trim() && !/ /.test(n.nodeValue)) continue;
            if (!el || el.closest(EIGENES)) continue;
            var b = el.closest(BLOCK) || wurzel;
            var g = je.get(b);
            if (!g) {
                g = [];
                je.set(b, g);
                gruppen.push(g);
                var kopf = '';
                if (b.tagName === 'TD' && b.closest('table')) {
                    var k = b.closest('table').querySelector('tr');
                    k = k && k.children[b.cellIndex];
                    if (k && k !== b) kopf = k.textContent || '';
                }
                koepfe.push(kopf);
            }
            g.push(n);
        }
        return { gruppen: gruppen, koepfe: koepfe };
    }

    /** Vor dem Druck. ``u``: {token, anonym, sensibel, titel, getippt, dokument, verborgen}.
     *  Ergebnis {ok, titel, hinweis}; ok=false = kein Dokument herausgeben. */
    async function exportSchuetzen(wurzel, u) {
        var nein = { ok: false, hinweis: T('anon.pdf_nicht', 'Das PDF wurde nicht erstellt: Die vorgeschriebene Anonymisierung ist gerade nicht möglich.') };
        var st = _stuecke(wurzel), d = null, status = 0;
        try {
            var r = await fetch('/api/anonymisierer/export', {
                method: 'POST',
                headers: { 'Authorization': 'Bearer ' + u.token, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    gruppen: st.gruppen.map(function (g) { return g.map(function (n) { return n.nodeValue; }); }).concat([[u.titel || '']]),
                    koepfe: st.koepfe.concat(['']),
                    getippt: u.getippt || '', anonym: u.anonym, sensibel: !!u.sensibel,
                    // false = in keiner Antwort wurde etwas anonymisiert: keine Frage
                    verborgen: u.verborgen === false ? false : null
                })
            });
            status = r.status;
            d = await r.json();
        } catch (e) { d = null; }
        // Ohne verwertbare Auskunft kein Dokument: ob vorgeschrieben ist, weiss nur der Server.
        if (!d || (status !== 200 && !d.modus)) return nein;
        if (d.modus === 'aus') return { ok: true, titel: u.titel };
        var arten = d.arten || {};
        if (status === 200 && !Object.keys(arten).length) return { ok: true, titel: u.titel };
        if (d.modus === 'immer' && status !== 200) return nein;
        if (d.modus !== 'immer') {
            var wahl = await fragen(arten, {
                dokument: u.dokument,
                titel: T('anon.pdf_titel', 'Angaben im PDF anonymisieren?'),
                text: status === 200
                    ? T('anon.pdf_text', 'Der Verlauf enthält eingelesene Angaben: {liste}. Anonymisiert werden sie durch Platzhalter ersetzt.')
                    : T('anon.pdf_ungeprueft', 'Der Verlauf lässt sich gerade nicht auf personenbezogene Angaben prüfen.'),
                klartext: T('anon.pdf_klartext', 'Im Klartext erstellen'),
                anonym: status === 200 ? T('anon.pdf_anonym', 'Anonymisiert erstellen') : false
            });
            if (!wahl) return { ok: false, hinweis: T('anon.pdf_abgebrochen', 'Abgebrochen – es wurde kein PDF erstellt.') };
            if (wahl === 'klartext') return { ok: true, titel: u.titel };
        }
        if (!Array.isArray(d.gruppen) || d.gruppen.length !== st.gruppen.length + 1) return nein;
        st.gruppen.forEach(function (g, i) {
            g.forEach(function (n, j) {
                var neu = String(d.gruppen[i][j]);
                if (neu === n.nodeValue) return;
                n.nodeValue = neu;
                // Das Linkziel truege die Angabe sonst weiter ins PDF.
                var a = n.parentElement && n.parentElement.closest('a[href]');
                if (a) a.removeAttribute('href');
            });
        });
        wurzel.querySelectorAll('a[href^="mailto:" i],a[href^="tel:" i]').forEach(function (a) { a.removeAttribute('href'); });
        wurzel.querySelectorAll('[title],[alt]').forEach(function (e) { e.removeAttribute('title'); e.removeAttribute('alt'); });
        return { ok: true, titel: String(d.gruppen[st.gruppen.length][0]),
                 hinweis: T('anon.pdf_hinweis', 'Anonymisiert – ersetzt: {liste}').replace('{liste}', liste(arten)) };
    }

    window.JarvisAnonymText = { artText: artText, liste: liste, fragen: fragen,
                                exportSchuetzen: exportSchuetzen };
})();
