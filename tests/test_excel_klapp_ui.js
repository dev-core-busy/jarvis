/* Waechter: Klapp-Karten der Seite /excel (excel_portal.js) – Tastatur und Klick.
 *
 * Review 2026-12-18 (Optimierung): der keydown-Handler an `.ja-card-head` pruefte –
 * anders als der Klick-Handler – NICHT, ob das Ereignis aus einem Bedienelement IN
 * der Kopfzeile kommt, und rief preventDefault(). Ein spaeter ergaenzter Knopf
 * (z. B. ein Info-Symbol) haette mit Enter/Leertaste die Karte zugeklappt, statt
 * seine eigene Aktion auszuloesen.
 *
 * Gemessen wird am ECHTEN Markup (frontend/excel.html) mit dem ECHTEN Modul:
 *   0. Positivkontrolle: drei Karten, Enter/Leertaste/Klick auf die Kopfzeile klappen
 *   1. Enter/Leertaste aus einem Knopf, einem Eingabefeld und einem Link IN der
 *      Kopfzeile klappen NICHT und werden nicht verschluckt (kein preventDefault)
 *   2. Klick auf ein Bedienelement klappt ebenfalls nicht (bestehende Zusage)
 *
 * EXCEL_PORTAL_JS=<pfad> legt statt frontend/js/excel_portal.js eine KOPIE vor –
 * fuer die Gegenprobe (gegen_excel_klapp_ui.py), die echte Datei bleibt unberuehrt.
 *
 * Lauf: node tests/test_excel_klapp_ui.js   (Exit 0 gruen, 1 FAIL, 2 konnte nicht laufen)
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const { JSDOM, VirtualConsole } = require('./lib/jsdom_laden')();

const ROOT = path.resolve(__dirname, '..');
const MODUL = process.env.EXCEL_PORTAL_JS || path.join(ROOT, 'frontend/js/excel_portal.js');
let ok = 0, fail = 0, bilanz = false;
function check(name, cond, detail) {
    if (cond) { ok++; console.log('  OK   ' + name); }
    else { fail++; console.log('  FAIL ' + name + (detail !== undefined ? '  → ' + String(detail).slice(0, 200) : '')); }
}
function abbruch(t) { bilanz = true; console.log('ABBRUCH: ' + t); process.exit(2); }
process.on('exit', function (code) {
    if (!bilanz && code === 0) { console.log('ABBRUCH: ohne Bilanzzeile'); process.exitCode = 1; }
});
const WACHHUND = require('./lib/wachhund')(function () {
    bilanz = true;
    console.log('FAIL Wachhund (>20 s)');
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
}, 20000);
WACHHUND.unref && WACHHUND.unref();

const lies = function (p) { return fs.readFileSync(path.join(ROOT, p), 'utf8'); };
const HTML = lies('frontend/excel.html');
function schlaf(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

async function seite() {
    const vc = new VirtualConsole();
    vc.on('jsdomError', function () { /* Navigation u. a. – hier ohne Belang */ });
    const dom = new JSDOM(HTML, { url: 'https://localhost/excel', runScripts: 'outside-only', virtualConsole: vc });
    const w = dom.window;
    w.localStorage.setItem('jarvis_token', 't');
    // Kein Zugang: die Seite zeigt den Sperrhinweis, die Karten bleiben im Markup.
    const f = function () {
        return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ permissions: {} }); } });
    };
    w.fetch = f;
    w.eval(lies('frontend/js/sitzung.js'));
    w.eval(lies('frontend/js/i18n.js'));
    w.eval(fs.readFileSync(MODUL, 'utf8'));
    await schlaf(20);
    return w;
}
function taste(w, el, key) {
    const ev = new w.KeyboardEvent('keydown', { key: key, bubbles: true, cancelable: true });
    el.dispatchEvent(ev);
    return ev.defaultPrevented;
}
function zu(karte) { return karte.classList.contains('is-zu'); }

(async function () {
    const w = await seite();
    const d = w.document;
    const karten = Array.prototype.slice.call(d.querySelectorAll('.xp-card[data-klapp]'));
    console.log('── 0. Positivkontrolle');
    if (karten.length < 3) abbruch('weniger als drei Klapp-Karten in excel.html (' + karten.length + ')');
    const karte = karten[0];
    const kopf = karte.querySelector('.ja-card-head');
    if (!kopf) abbruch('Karte ohne .ja-card-head');
    const vor = zu(karte);
    const verschluckt = taste(w, kopf, 'Enter');
    check('Enter auf der Kopfzeile klappt um (und wird abgefangen)', zu(karte) !== vor && verschluckt === true);
    taste(w, kopf, ' ');
    check('Leertaste klappt zurueck', zu(karte) === vor);
    kopf.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    check('Klick auf die Kopfzeile klappt um', zu(karte) !== vor);
    kopf.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    if (zu(karte) !== vor) abbruch('Ausgangslage nicht wiederhergestellt – Messaufbau defekt');
    if (fail) { bilanz = true; console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL'); process.exit(2); }

    console.log('── 1. Tasten aus einem Bedienelement IN der Kopfzeile');
    // Kuenftige Bedienelemente in der Kopfzeile nachbilden (heute gibt es keine).
    const knopf = d.createElement('button'); knopf.type = 'button'; knopf.textContent = 'i';
    const feld = d.createElement('input'); feld.type = 'text';
    const link = d.createElement('a'); link.href = '#x'; link.textContent = 'Hilfe';
    const innen = d.createElement('span'); innen.textContent = 'x'; knopf.appendChild(innen);
    [knopf, feld, link].forEach(function (el) { kopf.appendChild(el); });
    [['Knopf', knopf], ['Eingabefeld', feld], ['Link', link], ['Kind eines Knopfs', innen]].forEach(function (p) {
        ['Enter', ' '].forEach(function (k) {
            const pd = taste(w, p[1], k);
            check(p[0] + ': ' + (k === ' ' ? 'Leertaste' : k) + ' klappt NICHT und wird nicht verschluckt',
                  zu(karte) === vor && pd === false, 'zu=' + zu(karte) + ' preventDefault=' + pd);
        });
    });

    console.log('── 2. Klick auf ein Bedienelement');
    // Je Element einzeln messen: zwei Klicks hintereinander hoeben sich auf.
    [['Knopf', knopf], ['Eingabefeld', feld]].forEach(function (p) {
        p[1].dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        check('Klick auf ' + p[0] + ' in der Kopfzeile klappt nicht', zu(karte) === vor);
        if (zu(karte) !== vor) kopf.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    });

    w.close();
    bilanz = true;
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch(function (e) {
    bilanz = true;
    console.log('ABBRUCH: ' + (e && e.stack || e));
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
});
