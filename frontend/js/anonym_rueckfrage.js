/*
 * Anonymisierer: gemeinsame Bausteine fuer alle Seiten.
 *
 *  - artText(art): Oberflaechentext je Datenart (EINE Tabelle – Chat-Bericht,
 *    Bestaetigungskarte und Rueckfrage lesen sie hier).
 *  - fragen(arten): Rueckfrage vor dem Schreiben nach aussen (Confluence-Knopf
 *    im Destillat). Ergebnis: Promise mit 'ausblenden' | 'klartext' | null
 *    (abgebrochen). Eigener Dialog statt window.confirm: drei Antworten, und
 *    confirm ist in Office-Aufgabenfenstern unterdrueckt.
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
        GEHEIMNIS: ['anon.art_geheimnis', 'Geheimnis']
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

    function fragen(arten) {
        return new Promise(function (fertig) {
            var huelle = document.createElement('div');
            huelle.className = 'anon-dialog-huelle';
            var d = document.createElement('div');
            d.className = 'anon-dialog';
            d.setAttribute('role', 'dialog');
            d.setAttribute('aria-modal', 'true');
            var h = document.createElement('h3');
            h.textContent = T('anon.rueckfrage_titel', 'Angaben vor dem Schreiben anonymisieren?');
            var p = document.createElement('p');
            p.textContent = T('anon.rueckfrage_text', 'Der Text enthält erkannte Angaben: {liste}. Anonymisiert werden sie durch Platzhalter ersetzt.')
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
            knopf('', T('anon.klartext', 'Im Klartext schreiben'), 'klartext');
            var haupt = knopf('anon-haupt', T('anon.ausgeblendet', 'Anonymisiert schreiben'), 'ausblenden');
            d.appendChild(h); d.appendChild(p); d.appendChild(kn);
            huelle.appendChild(d);
            document.body.appendChild(huelle);
            document.addEventListener('keydown', taste, true);
            try { haupt.focus(); } catch (e) { /* nur Komfort */ }
        });
    }

    window.JarvisAnonymText = { artText: artText, liste: liste, fragen: fragen };
})();
