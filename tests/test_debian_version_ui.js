/* Waechter: Gruppe "Debian-Version" unter Paket-Updates – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#debian-version), die ECHTEN icons.js,
 * i18n*.js, sitzung.js und debian_version.js in jsdom; der Server ist eine fetch-Attrappe
 * mit der Antwortform von backend/broker/debian_version.py.
 *
 *   0. Einbindung: im Container, Skript-Tag, app.js laedt sie an jeder Stelle, klappbar;
 *      jeder Punkt und jeder Zustand, den der Broker melden kann, hat einen Satz in DE/EN/FR/NL.
 *   1. Status, Punkte als TEXT (nicht nur Farbe), Listen, Werte eingesetzt.
 *   2. Der Upgrade-Knopf ist gesperrt und sagt warum; frei nur auf Zusage des Brokers.
 *   3. Pruefen: ein Aufruf ohne Angaben, drehender Kreis, Fehler bleiben stehen.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const ROOT = path.resolve(__dirname, '..');
const FE = path.join(ROOT, 'frontend');
const MODUL = process.env.JARVIS_DVUI_PRUEFLING || path.join(FE, 'js', 'debian_version.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['debian-version'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #debian-version fehlt in settings.html'); process.exit(2); }

const P = (id, stand, werte, liste) => ({ id, stand, werte: werte || {}, liste: liste || [] });
const PUNKTE = [P('erschienen', 'offen', { datum: '' }), P('jarvis', 'offen'), P('python', 'offen', { ist: '3.13', ziel: '3.14' }),
    P('quellen', 'offen', { anzahl: 4, fehlen: 1 }, ['http://spiegel.beispiel.de/debian forky']), P('updates', 'unklar', { tage: 30 }),
    P('paketzustand', 'ok', { gehalten: 0, halb: 0 }), P('platz', 'ok', { ort: '/', frei: 30, bedarf: 10 }),
    P('fremdpakete', 'hinweis', { anzahl: 1 }, ['<b>waechter</b> 26.3'])];
const stand = (t) => Object.assign({ ok: true, haupt: 13, codename: 'trixie', version: '13.8', bis: '2028-08-09', bis_lts: '2030-06-30',
    naechste: { haupt: 14, codename: 'forky', datum: '' }, letzte: null, laeuft: false,
    upgrade: { frei: false, gebaut: false, bereit: false } }, t || {});
const MIT = { letzte: { zeit: 1798009112, ziel: 14, punkte: PUNKTE, fehler: [], bereit: false } };

async function seite(status, antwort) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js'));
    // EIN eval: _I18N ist ein const und lebt nur im selben Skript
    w.eval(['js/i18n.js', 'js/i18n_fr.js', 'js/i18n_nl.js'].map(lies).join('\n') + '\nwindow.__I18N = _I18N;');
    await warte();
    w.localStorage.setItem('jarvis_token', 'TOKEN');
    require('./lib/sitzung_laden')(w);
    const s = { w, aufrufe: [], stand: status, antwort, halten: null, wirf: false };
    const f = (url, opt) => {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body, kopf: (opt && opt.headers) || {} };
        s.aufrufe.push(a);
        if (a.methode === 'POST' && s.wirf) return Promise.reject(new Error('Netz weg'));
        const r = { ok: true, json: () => Promise.resolve(a.methode === 'GET' ? s.stand : s.antwort) };
        return a.methode === 'POST' && s.halten ? new Promise(x => { s.halten.los = () => x(r); }) : Promise.resolve(r);
    };
    w.fetch = f; global.fetch = f;
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.DebianVersion.onShow(); await warte();
    s.el = (id) => w.document.getElementById(id);
    s.text = (id) => s.el(id).textContent.replace(/\s+/g, ' ').trim();
    s.punkt = (id) => { const e = s.el('dv-punkte').querySelector('[data-punkt="' + id + '"]'); return e ? e.textContent : ''; };
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST');
    s.klick = async (id) => { s.el(id).click(); await warte(15); };
    return s;
}

(async function () {
    console.log('── 0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const g = voll.getElementById('debian-version'), pk = voll.getElementById('prof-sect-pakete-body');
    check('steht im Container "Paket-Updates und Integritaet"', !!g && !!pk && pk.contains(g));
    check('genau ein Skript-Tag', (html.match(/\/static\/js\/debian_version\.js\?v=\d+/g) || []).length === 1);
    const app = lies('js/app.js').replace(/\/\/[^\n]*/g, '');
    const zahl = (n) => app.split('window.' + n + '.onShow()').length - 1;
    check('app.js laedt sie an jeder Stelle, an der es die Paketquelle laedt', zahl('DebianVersion') === zahl('PaketQuelle') && zahl('PaketQuelle') >= 2, zahl('DebianVersion'));
    const ids = ['prof-sub-dv-hdr', 'prof-sub-dv-body', 'prof-sub-dv-tog'];
    check('klappbar: Kopf, Koerper und Pfeil sind angemeldet und vorhanden', ids.every(i => app.includes("'" + i + "'") && voll.getElementById(i)));
    check('im Markup gesperrt, bevor irgendein Skript laeuft', voll.getElementById('dv-upgrade').disabled === true);

    let s = await seite(stand());
    // Punkte und Zustaende aus dem Broker-Modul lesen, nicht abtippen
    const py = fs.readFileSync(path.join(ROOT, 'backend', 'broker', 'debian_version.py'), 'utf-8');
    const paare = new Set();
    for (const m of py.matchAll(/_punkt\("([a-z]+)",([^\n]*)/g)) for (const z of m[2].matchAll(/"(ok|offen|hinweis|unklar)"/g)) paare.add(m[1] + '_' + z[1]);
    for (const m of py.matchAll(/_messen\("([a-z]+)"/g)) paare.add(m[1] + '_unklar');
    const codes = [...py.matchAll(/"code": "([a-z]+)"/g)].map(m => 'dv.m_' + m[1]);
    check('Positivkontrolle: Punkte und Kennungen des Brokers gefunden', paare.size >= 22 && paare.has('platz_offen') && codes.length === 2, paare.size + '/' + codes.length);
    const modul = fs.readFileSync(MODUL, 'utf-8');
    const schluessel = new Set([...paare].map(p => 'dv.' + p).concat(codes, [...paare].map(p => 'dv.p_' + p.split('_')[0]),
        ['ok', 'offen', 'hinweis', 'unklar'].map(z => 'dv.w_' + z), ['dv.erschienen_offen_datum'],
        [...modul.matchAll(/'(dv\.[a-z_]+)'/g)].map(m => m[1]).filter(k => !k.endsWith('_') && k !== 'dv.'),
        [...html.matchAll(/data-i18n="(dv\.[a-z_]+)"/g)].map(m => m[1])));
    for (const l of ['de', 'en', 'fr', 'nl']) {
        const fehlt = s.w.eval('(' + JSON.stringify([...schluessel]) + ').filter(function (k) { return !(__I18N.' + l + ' && __I18N.' + l + '[k]); })');
        check('jeder Satz vorhanden: ' + l, schluessel.size > 50 && fehlt.length === 0, fehlt.join(', '));
    }

    console.log('── 1. Anzeige');
    check('Version, Ende der Updates und naechste Version', /Debian 13\.8 \(trixie\)/.test(s.text('dv-status')) && /2028/.test(s.text('dv-status'))
          && /2030/.test(s.text('dv-status')) && /Debian 14 \(forky\)/.test(s.text('dv-status')), s.text('dv-status'));
    check('noch nicht geprueft: sagt es, keine Punkte', /Noch nicht geprüft/.test(s.text('dv-kopf')) && s.el('dv-punkte').children.length === 0);
    s.w.close();
    s = await seite(stand(MIT));
    check('jeder Punkt eine Zeile', s.el('dv-punkte').children.length === PUNKTE.length, s.el('dv-punkte').children.length);
    check('Kopf zaehlt nur Erfuelltes', /2 von 8/.test(s.text('dv-kopf')), s.text('dv-kopf'));
    check('Zustand steht als Wort da', /\(offen\)/.test(s.punkt('quellen')) && /\(erfüllt\)/.test(s.punkt('platz')) && /\(selbst klären\)/.test(s.punkt('fremdpakete')));
    check('nicht messbar: eigenes Wort und eigene Farbe, nicht gruen', /\(nicht messbar\)/.test(s.punkt('updates'))
          && !s.el('dv-punkte').querySelector('[data-punkt="updates"] .jv-punkt-ok'));
    check('Farbe je Zustand', !!s.el('dv-punkte').querySelector('[data-punkt="quellen"] .jv-punkt-err') && !!s.el('dv-punkte').querySelector('[data-punkt="platz"] .jv-punkt-ok')
          && !!s.el('dv-punkte').querySelector('[data-punkt="fremdpakete"] .jv-punkt-warn'));
    check('Werte eingesetzt, kein Platzhalter uebrig', /1 von 4/.test(s.punkt('quellen')) && /Python 3\.14/.test(s.punkt('python'))
          && /30 GB frei.*10 GB/.test(s.punkt('platz')) && !/\{\w+\}/.test(s.text('debian-version')), s.text('debian-version'));
    check('betroffene Quelle wird genannt', /spiegel\.beispiel\.de\/debian forky/.test(s.punkt('quellen')));
    check('Namen aus dem System sind Text, kein Markup', !s.el('dv-punkte').querySelector('b') && /<b>waechter<\/b>/.test(s.punkt('fremdpakete')));
    s.w.close();
    s = await seite(stand(MIT));
    s.w.jarvisMarke = () => 'Contoso'; s.w.DebianVersion.zeigen(s.stand);
    check('eingestellter Name statt des Standardnamens', /^ Contoso \(offen\): Contoso ist/.test(s.punkt('jarvis')) && /Contoso-Update/.test(s.text('dv-gesperrt')), s.punkt('jarvis'));
    s.w.close();
    s = await seite(stand({ letzte: { zeit: 1798009112, ziel: 14, punkte: [P('erschienen', 'offen', { datum: '2027-08-07' })] } }));
    check('angekuendigtes Datum steht im Satz', /angekündigt.*2027/.test(s.punkt('erschienen')), s.punkt('erschienen'));
    s.w._lang = 'en'; s.w.dispatchEvent(new s.w.Event('jarvis-lang-changed'));
    check('Sprachwechsel zeichnet neu', /has not been released/.test(s.punkt('erschienen')) && /is installed/.test(s.text('dv-status')), s.punkt('erschienen'));
    s.w.close();
    s = await seite({ ok: false });
    check('nicht abfragbar: eigener Satz, Pruefen gesperrt', /ließ sich nicht abfragen/.test(s.text('dv-status')) && s.el('dv-pruefen').disabled);
    s.w.close();
    s = await seite(stand({ naechste: null }));
    check('naechste Version unbekannt: gesagt, Pruefen gesperrt', /noch nicht bekannt/.test(s.text('dv-status')) && s.el('dv-pruefen').disabled && s.el('dv-upgrade').disabled);
    s.w.close();

    console.log('── 2. Upgrade-Knopf');
    s = await seite(stand(MIT));
    check('gesperrt, nennt das Ziel', s.el('dv-upgrade').disabled && s.text('dv-upgrade') === 'Upgrade auf Debian 14', s.text('dv-upgrade'));
    check('sagt warum', /späteres .*Update schaltet es frei/.test(s.text('dv-gesperrt')), s.text('dv-gesperrt'));
    s.w.close();
    s = await seite(stand({ letzte: { zeit: 1, ziel: 14, punkte: [P('platz', 'ok', {})], bereit: true }, upgrade: { frei: false, gebaut: false, bereit: true } }));
    check('alle Punkte gruen, aber ohne Zusage des Brokers: bleibt gesperrt', s.el('dv-upgrade').disabled);
    s.w.close();
    s = await seite(stand(Object.assign({ upgrade: { frei: false, gebaut: true, bereit: false } }, MIT)));
    check('gebaut, aber Punkte offen: anderer Grund', /roten Punkte/.test(s.text('dv-gesperrt')), s.text('dv-gesperrt'));
    s.w.close();
    s = await seite(stand({ upgrade: { frei: true, gebaut: true, bereit: true } }));
    check('Gegenkontrolle: mit Zusage waere er frei, ohne Sperrhinweis', !s.el('dv-upgrade').disabled && s.text('dv-gesperrt') === '');
    s.w.close();

    console.log('── 3. Pruefen');
    s = await seite(stand(), stand(MIT));
    s.halten = {};
    await s.klick('dv-pruefen');
    check('waehrenddessen: drehender Kreis, Knopf gesperrt', !!s.el('dv-result').querySelector('.jv-pkg-spin') && s.el('dv-pruefen').disabled);
    s.halten.los(); await warte(15);
    check('ein Aufruf, ohne Angaben, mit Anmeldung', s.posts().length === 1 && s.posts()[0].url === '/api/broker/debian/pruefen' && !s.posts()[0].body
          && s.posts()[0].kopf.Authorization === 'Bearer TOKEN', JSON.stringify(s.posts()));
    check('Ergebnis steht da, Kreis weg, Knopf wieder frei', s.el('dv-punkte').children.length === PUNKTE.length
          && !s.el('dv-result').querySelector('.jv-pkg-spin') && !s.el('dv-pruefen').disabled && /abgeschlossen/.test(s.text('dv-result')));
    s.halten = null;
    s.antwort = { ok: false, code: 'laeuft', meldung: 'Es laeuft bereits' };
    await s.klick('dv-pruefen');
    check('Fehler aus der Kennung, am Knopf, altes Ergebnis bleibt', /Es läuft bereits/.test(s.text('dv-result')) && s.el('dv-result').classList.contains('fehler')
          && s.el('dv-punkte').children.length === PUNKTE.length, s.text('dv-result'));
    s.antwort = { ok: false, error: 'unbekannte Op' };
    await s.klick('dv-pruefen');
    check('Fehler ohne Kennung: Grund des Servers', /unbekannte Op/.test(s.text('dv-result')), s.text('dv-result'));
    s.wirf = true;
    await s.klick('dv-pruefen');
    check('Netz weg: Fehler sichtbar, Knopf wieder frei', /Netz weg/.test(s.text('dv-result')) && !s.el('dv-pruefen').disabled);
    await s.w.DebianVersion.onShow(); s.wirf = false; s.antwort = stand(MIT); s.aufrufe.length = 0;
    await s.klick('dv-pruefen');
    check('mehrfaches Oeffnen der Seite: weiter genau ein Aufruf je Klick', s.posts().length === 1, s.posts().length);
    s.w.close();

    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    fertig();
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
