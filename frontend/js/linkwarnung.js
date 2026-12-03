/* Externe Adressen in KI-Antworten oeffnen erst nach einer Rueckfrage.
 *
 * ANLASS (Test der E-Mail-Funktion mit Mythos 5.2, 2026-12-03, Empfehlung 2): der
 * Text einer Antwort kann aus einer fremden Mail stammen. Ein Link darin fuehrt
 * auf eine nachgebaute Anmeldeseite – oder traegt Angaben aus dem Gespraech in
 * der Adresse mit (`https://fremd/?d=…`), und EIN Klick verschickt sie.
 *
 * Die Renderer kennzeichnen solche Links mit der Klasse `jv-ext` (chatlib.js,
 * avatar.js, wissen_destillat.js); hier sitzt der eine Klick-Riegel fuer alle.
 * Ohne Rueckfrage oeffnen der eigene Server und die eingerichteten Jira-/
 * Confluence-Server (`/api/me` -> `link_hosts`): eine Warnung an jedem
 * Ticket-Link waere nach einem Tag weggeklickt. Ist die Liste nicht geladen,
 * wird gefragt.
 *
 * ⚠ Adresse und Linktext sind FREMDTEXT: nur textContent, nie innerHTML.
 * ⚠ Rechtsklick → "In neuem Tab oeffnen" bleibt der Weg des Browsers; den kann
 * eine Seite nicht abfangen.
 */
(function () {
    'use strict';

    var KLASSE = 'jv-ext';
    var _hosts = null;          // null = nicht geladen
    var _offen = null;

    function T(key, ersatz) {
        var v = (typeof window.t === 'function') ? window.t(key) : key;
        return (v && v !== key) ? v : ersatz;
    }

    function _el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }

    function _url(roh) {
        try { return new URL(String(roh || ''), window.location.href); }
        catch (e) { return null; }
    }

    /** Fuehrt die Adresse zu einem fremden Server? Unlesbares gilt als fremd. */
    function istExtern(roh) {
        var u = _url(roh);
        if (!u) return true;
        if (u.origin === window.location.origin && u.origin !== 'null') return false;
        if (u.protocol !== 'https:' && u.protocol !== 'http:') return true;
        // Port gehoert dazu: ein anderer Dienst auf demselben Rechner ist ein
        // anderes Ziel. Zugangsdaten in der Adresse sind nie ein Haus-Link.
        return !!(u.username || u.password) || (_hosts || []).indexOf(u.host.toLowerCase()) < 0;
    }

    /** Nennt der sichtbare Text eine ANDERE Adresse als das Ziel? */
    function textTaeuscht(text, u) {
        var m = /^\s*(?:https?:\/\/)?((?:[a-z0-9¡-￿-]+\.)+[a-z¡-￿]{2,})(?::\d+)?(?:[\/?#]\S*)?\s*$/i
            .exec(String(text || ''));
        if (!m || !u) return false;
        var genannt = _url('https://' + m[1]);
        return !!genannt && genannt.hostname.replace(/^www\./, '') !== u.hostname.replace(/^www\./, '');
    }

    function _oeffnen(adresse) {
        window.open(adresse, '_blank', 'noopener,noreferrer');
    }

    function schliessen() {
        if (!_offen) return;
        var o = _offen;
        _offen = null;
        document.removeEventListener('keydown', o.taste, true);
        if (o.flaeche.parentNode) o.flaeche.parentNode.removeChild(o.flaeche);
        try { if (o.zurueck && o.zurueck.focus) o.zurueck.focus(); } catch (e) { /* weg */ }
    }

    function fragen(adresse, linktext, ausloeser) {
        schliessen();
        var u = _url(adresse);
        var flaeche = _el('div', 'jv-erh-overlay jv-linkw');
        var dlg = _el('div', 'jv-erh-dlg');
        dlg.setAttribute('role', 'alertdialog');
        dlg.setAttribute('aria-modal', 'true');
        dlg.setAttribute('aria-labelledby', 'jv-linkw-titel');
        var titel = _el('h3', '', T('linkw.titel', 'Externe Adresse öffnen?'));
        titel.id = 'jv-linkw-titel';
        var kopf = _el('div', 'jv-erh-kopf');
        kopf.appendChild(titel);
        dlg.appendChild(kopf);
        dlg.appendChild(_el('p', 'jv-linkw-text', T('linkw.text',
            'Dieser Link steht in einer KI-Antwort und führt zu einem fremden Server. ' +
            'Der Text kann aus einer E-Mail oder einem Dokument stammen.')));
        // Der Rechnername allein und gross: in einer langen Adresse ist er das,
        // was man uebersieht ("firma.de.boese.example").
        dlg.appendChild(_el('div', 'jv-linkw-host', u ? u.host : '?'));
        dlg.appendChild(_el('div', 'jv-linkw-adresse', u ? u.href : String(adresse || '')));
        if (textTaeuscht(linktext, u)) {
            dlg.appendChild(_el('p', 'jv-linkw-warn', T('linkw.anders',
                'Achtung: Der angezeigte Text nennt eine andere Adresse.')));
        }
        if (u && (u.search || u.hash.length > 1 || u.username || u.password)) {
            dlg.appendChild(_el('p', 'jv-linkw-warn', T('linkw.daten',
                'Die Adresse enthält zusätzliche Angaben. Sie werden beim Öffnen übertragen.')));
        }
        var zeile = _el('div', 'jv-linkw-knoepfe');
        var kopieren = _el('button', 'jv-linkw-btn', T('linkw.kopieren', 'Adresse kopieren'));
        var nein = _el('button', 'jv-linkw-btn', T('linkw.abbrechen', 'Abbrechen'));
        var ja = _el('button', 'jv-linkw-btn jv-linkw-ja', T('linkw.oeffnen', 'Öffnen'));
        [kopieren, nein, ja].forEach(function (b) { b.type = 'button'; zeile.appendChild(b); });
        dlg.appendChild(zeile);
        flaeche.appendChild(dlg);

        kopieren.addEventListener('click', function () {
            var fertig = function () { kopieren.textContent = T('linkw.kopiert', 'Kopiert'); };
            try { navigator.clipboard.writeText(u ? u.href : String(adresse)).then(fertig, function () {}); }
            catch (e) { /* ohne Zwischenablage bleibt die Adresse markierbar */ }
        });
        nein.addEventListener('click', schliessen);
        ja.addEventListener('click', function () {
            schliessen();
            if (u && (u.protocol === 'https:' || u.protocol === 'http:')) _oeffnen(u.href);
        });

        var taste = function (ev) {
            if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); schliessen(); }
            if (ev.key === 'Tab') {
                // Der Fokus bleibt im Fenster.
                var r = [kopieren, nein, ja], i = r.indexOf(document.activeElement);
                ev.preventDefault();
                r[(i + (ev.shiftKey ? r.length - 1 : 1) + (i < 0 ? 1 : 0)) % r.length].focus();
            }
        };
        document.addEventListener('keydown', taste, true);
        _offen = { flaeche: flaeche, taste: taste, zurueck: ausloeser };
        document.body.appendChild(flaeche);
        nein.focus();           // die vorsichtige Wahl ist vorbelegt
    }

    function _klick(ev) {
        // Linke Taste (auch mit Strg/Umschalt) und mittlere Taste; die rechte
        // oeffnet das Menue des Browsers.
        if (ev.type === 'auxclick' && ev.button !== 1) return;
        var ziel = ev.target && ev.target.closest ? ev.target.closest('a.' + KLASSE) : null;
        if (!ziel) return;
        var roh = ziel.getAttribute('href') || '';
        if (!istExtern(roh)) return;
        ev.preventDefault();
        ev.stopPropagation();
        fragen(roh, ziel.textContent, ziel);
    }

    function _laden() {
        var S = window.JarvisSitzung;
        var token = '';
        try { token = (S && S.token()) || ''; } catch (e) { token = ''; }
        if (!token || typeof window.fetch !== 'function') return;
        window.fetch('/api/me', { headers: { 'Authorization': 'Bearer ' + token } })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (d && Array.isArray(d.link_hosts)) {
                    _hosts = d.link_hosts.map(function (h) { return String(h).toLowerCase(); });
                }
            })
            .catch(function () { /* nicht geladen heisst: fragen */ });
    }

    // Erst, wenn ein solcher Link ueberhaupt in Reichweite ist – die meisten
    // Seitenaufrufe zeigen keinen, und eine Anfrage je Seite waere Verschwendung.
    var _angefragt = false;
    function _naehe(ev) {
        if (_angefragt || !ev.target || !ev.target.closest || !ev.target.closest('a.' + KLASSE)) return;
        _angefragt = true;
        _laden();
    }

    document.addEventListener('click', _klick, true);
    document.addEventListener('auxclick', _klick, true);
    document.addEventListener('pointerover', _naehe, true);
    document.addEventListener('focusin', _naehe, true);

    window.JarvisLinks = { istExtern: istExtern, fragen: fragen, schliessen: schliessen,
                           KLASSE: KLASSE, laden: _laden };
})();
