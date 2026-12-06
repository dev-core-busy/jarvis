/* Waechter: "Stimmen verwalten" in den System-Einstellungen – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (Zeile "Sprachausgabe" samt Liste),
 * die ECHTEN icons.js, i18n.js, settings_bedienung.js und tts_stimmen.js in jsdom; der
 * Server ist eine fetch-Attrappe mit der Antwortform von main.py::tts_stimmen_liste
 * (sprachausgabe.stimmen_status).
 *
 *   0. Einbindung: Knopf + Listenzeile im Markup, Skript-Tag, Schluessel in DE/EN/FR/NL.
 *   1. Zuklappen/Aufklappen: erst beim Oeffnen wird gefragt; je Stimme eine Zeile.
 *   2. Je Zustand die richtige Darstellung: installiert -> Muelleimer (Loeschen),
 *      fehlt -> "Laden", laedt -> drehender Kreis + Prozent, fehler -> Grund + Hinweis.
 *   3. "Laden" schickt POST an die Adresse DIESER Stimme und fragt danach neu.
 *   4. Waehrend eine Stimme laedt, fragt die Liste nach – sonst nicht, und nicht bei
 *      zugeklappter Zeile.
 *   5. Muelleimer: Rueckfrage; abgelehnt -> kein DELETE, bestaetigt -> DELETE.
 *   6. Abfrage scheitert: Grund sichtbar, nicht "keine Stimmen".
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_TTSST_PRUEFLING || path.join(FE, 'js', 'tts_stimmen.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['btn-tts-stimmen', 'tts-stimmen'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: fehlt in settings.html: ' + AUS.fehlend.join(', ')); process.exit(2); }

const stimme = (name, zustand, extra) => Object.assign({
    name, display: name + ' (Anzeige)', locale: name.split('-').slice(0, 2).join('-'), gender: 'Male',
    lizenz: 'CC0', groesse: 63228439, vorgabe: false, zustand,
}, extra || {});
const LISTE = () => ({ ok: true, paket: true, stimmen: [
    stimme('de-DE-Thorsten', 'installiert', { vorgabe: true }),
    stimme('de-DE-Kerstin', 'fehlt'),
    stimme('fr-FR-Siwis', 'laedt', { geladen: 31614220, gesamt: 63228439 }),
    stimme('nl-NL-Pim', 'fehler', { fehler: 'ConnectError: Verbindung abgelehnt' }),
] });

async function seite(antwort) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], antwort, wecker: [] };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', auth: opt && opt.headers && opt.headers.Authorization };
        s.aufrufe.push(a);
        if (s.antwort === 'weg') return Promise.reject(new Error('Verbindung abgelehnt'));
        if (s.antwort === '403') return Promise.resolve({ ok: false, status: 403, json: () => Promise.resolve({ detail: 'Nur Administratoren' }) });
        const inhalt = a.methode === 'GET' ? s.antwort : { ok: true };
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(inhalt) });
    };
    w.fetch = f; global.fetch = f;
    w.setTimeout = (fn) => { s.wecker.push(fn); return s.wecker.length; };
    w.clearTimeout = () => { s.wecker = []; };
    s.takt = async () => { const l = s.wecker; s.wecker = []; l.forEach(x => x()); await warte(); };
    w.__confirm = true; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.eval(lies('js/settings_bedienung.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await warte();
    s.$ = (id) => w.document.getElementById(id);
    s.zeile = () => s.$('tts-stimmen').closest('tr');
    s.oeffnen = async () => { s.$('btn-tts-stimmen').click(); await warte(15); };
    s.reihe = (name) => s.$('tts-stimmen').querySelector('tr[data-tts-stimme="' + name + '"]');
    s.gets = () => s.aufrufe.filter(a => a.methode === 'GET').length;
    return s;
}

(async function () {
    console.log('0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const knopf = voll.getElementById('btn-tts-stimmen'), box = voll.getElementById('tts-stimmen');
    check('(Positivkontrolle) Knopf und Liste stehen in settings.html', !!knopf && !!box);
    const ttsZeile = voll.getElementById('setting-tts-voice') && voll.getElementById('setting-tts-voice').closest('tr');
    check('Knopf steht in der Zeile "Sprachausgabe"', !!ttsZeile && ttsZeile.contains(knopf));
    const hint = ttsZeile && ttsZeile.nextElementSibling;
    check('Liste steht in der Erlaeuterungszeile direkt darunter (zugeklappt)',
        !!hint && hint.classList.contains('systab-hint') && hint.hidden && hint.contains(box));
    check('Knopf klappt ueber settings_bedienung.js (systab-details)', knopf && knopf.getAttribute('data-klick') === 'systab-details');
    check('Skript-Tag fuer tts_stimmen.js', /<script src="\/static\/js\/tts_stimmen\.js\?v=\d+"><\/script>/.test(html));
    const quelle = fs.readFileSync(MODUL, 'utf-8');
    const schluessel = [...new Set([...quelle.matchAll(/T\('(ttsst\.[a-z_]+)'/g)].map(m => m[1]))];
    check('(Positivkontrolle) Schluessel im Modul gefunden', schluessel.length >= 15, String(schluessel.length));
    const de = lies('js/i18n.js'), fr = lies('js/i18n_fr.js'), nl = lies('js/i18n_nl.js');
    const zaehle = (txt, k) => (txt.match(new RegExp("['\"]" + k.replace('.', '\\.') + "['\"]\\s*:", 'g')) || []).length;
    const fehlend = schluessel.filter(k => zaehle(de, k) !== 2 || zaehle(fr, k) !== 1 || zaehle(nl, k) !== 1);
    check('jeder Schluessel in DE+EN (i18n.js), FR und NL', !fehlend.length, fehlend.join(', '));
    check('Knopfbeschriftung uebersetzt (data-i18n in DE/EN/FR/NL)',
        zaehle(de, 'ttsst.verwalten') === 2 && zaehle(fr, 'ttsst.verwalten') === 1 && zaehle(nl, 'ttsst.verwalten') === 1);

    console.log('1. Aufklappen');
    let s = await seite(LISTE());
    check('zugeklappt: noch keine Abfrage', s.gets() === 0, String(s.gets()));
    await s.oeffnen();
    check('aufgeklappt: Zeile sichtbar', !s.zeile().hidden);
    check('aufgeklappt: GET /api/settings/tts/stimmen mit Anmeldung',
        s.aufrufe.length >= 1 && s.aufrufe[0].url === '/api/settings/tts/stimmen' && s.aufrufe[0].auth === 'Bearer TOKEN',
        JSON.stringify(s.aufrufe[0]));
    check('je Stimme eine Zeile', s.$('tts-stimmen').querySelectorAll('tr[data-tts-stimme]').length === 4);

    console.log('2. Zustaende');
    // Fehlt eine Zeile, misst jede Pruefung eine leere Attrappe und schlaegt fehl –
    // ein TypeError hier waere Exit 2 ohne Bilanz (Register: Absturz ist kein Biss)
    const leer = s.w.document.createElement('tr');
    const reihe = (n) => s.reihe(n) || leer;
    const thor = reihe('de-DE-Thorsten'), kers = reihe('de-DE-Kerstin'), siwis = reihe('fr-FR-Siwis'), pim = reihe('nl-NL-Pim');
    check('installiert: Muelleimer (Loeschen), kein "Laden"',
        !!thor.querySelector('button[data-tts-entfernen] .jv-ico-trash') && !thor.querySelector('button[data-tts-laden]'));
    check('installiert: Zustand als Text', /Auf dem Server/.test(thor.textContent), thor.textContent);
    check('Vorgabe der Sprache markiert', /Vorgabe der Sprache/.test(thor.textContent));
    check('fehlt: Knopf "Laden"', !!kers.querySelector('button[data-tts-laden="de-DE-Kerstin"]') && /Nicht geladen/.test(kers.textContent));
    check('laedt: drehender Kreis und Prozent, kein Knopf',
        !!siwis.querySelector('.jv-pkg-spin') && /50 %/.test(siwis.textContent) && !siwis.querySelector('button'), siwis.textContent);
    check('fehler: Grund und Hinweis auf den Ausgangsfilter, Knopf "Erneut laden"',
        /ConnectError/.test(pim.textContent) && /Ausgangsfilter/.test(pim.textContent)
        && /Erneut laden/.test((pim.querySelector('button[data-tts-laden]') || {}).textContent || ''), pim.textContent);
    check('Groesse in MB', /63 MB/.test(kers.textContent), kers.textContent);

    console.log('3. Laden');
    const vorher = s.aufrufe.length;
    const ladeKnopf = kers.querySelector('button[data-tts-laden]');
    if (ladeKnopf) ladeKnopf.click();
    await warte(15);
    const neu = s.aufrufe.slice(vorher);
    check('POST an die Adresse DIESER Stimme', neu.length >= 1 && neu[0].methode === 'POST'
        && neu[0].url === '/api/settings/tts/stimmen/de-DE-Kerstin/laden', JSON.stringify(neu[0]));
    check('danach neu gefragt', neu.some(a => a.methode === 'GET'));

    console.log('4. Nachfragen nur waehrend des Ladens');
    s = await seite(LISTE()); await s.oeffnen();
    check('eine Stimme laedt: Wecker gestellt', s.wecker.length === 1, String(s.wecker.length));
    const g = s.gets(); await s.takt();
    check('Wecker fragt erneut', s.gets() === g + 1, String(s.gets() - g));
    const ohne = LISTE(); ohne.stimmen = ohne.stimmen.filter(x => x.zustand !== 'laedt');
    s = await seite(ohne); await s.oeffnen();
    check('nichts laedt: kein Wecker', s.wecker.length === 0, String(s.wecker.length));
    s = await seite(LISTE()); await s.oeffnen();
    s.$('btn-tts-stimmen').click(); await warte(15);   // wieder zuklappen
    await s.takt();
    check('zugeklappt: kein weiterer Wecker', s.zeile().hidden && s.wecker.length === 0, String(s.wecker.length));

    console.log('5. Loeschen');
    s = await seite(LISTE()); await s.oeffnen();
    s.w.__confirm = false;
    { const b = (s.reihe('de-DE-Thorsten') || leer).querySelector('button[data-tts-entfernen]'); if (b) b.click(); }
    await warte(15);
    check('Rueckfrage nennt die Stimme', s.w.__fragen.length === 1 && /de-DE-Thorsten \(Anzeige\)/.test(s.w.__fragen[0]), s.w.__fragen[0]);
    check('abgelehnt: kein DELETE', !s.aufrufe.some(a => a.methode === 'DELETE'));
    s.w.__confirm = true;
    { const b = (s.reihe('de-DE-Thorsten') || leer).querySelector('button[data-tts-entfernen]'); if (b) b.click(); }
    await warte(15);
    const del = s.aufrufe.filter(a => a.methode === 'DELETE');
    check('bestaetigt: DELETE an die Adresse der Stimme', del.length === 1 && del[0].url === '/api/settings/tts/stimmen/de-DE-Thorsten',
        JSON.stringify(del));

    console.log('6. Abfrage scheitert');
    s = await seite('403'); await s.oeffnen();
    check('403: Grund sichtbar', /nicht abfragen/.test(s.$('tts-stimmen').textContent) && /Nur Administratoren/.test(s.$('tts-stimmen').textContent),
        s.$('tts-stimmen').textContent);
    s = await seite('weg'); await s.oeffnen();
    check('Netzfehler: Grund sichtbar, keine leere Tabelle', /nicht abfragen/.test(s.$('tts-stimmen').textContent)
        && !s.$('tts-stimmen').querySelector('table'));

    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    fertig();
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH:', e && e.stack || e); process.exit(2); });
