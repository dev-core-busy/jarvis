/* Waechter: "Zentral verteilen (Chrome und Edge)" in Einstellungen -> Jira – GEKLICKT.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#ji-sect-share), die ECHTEN icons.js,
 * i18n.js, fernzugang.js (Code-Abfrage) und addon_verteilung.js; der Server ist eine
 * fetch-Attrappe mit der Antwortform von main.py (broker_erweiterung[_status]).
 *
 *   0. Einbindung: neben (nicht statt) Freigabe und ZIP; Skript-Tag; jira.js ruft onShow;
 *      jede Meldungs-Kennung des Brokers hat einen Text in DE/EN/FR/NL.
 *   1. Status je Zustand als TEXT; der Eintrag fuer die Richtlinie nur, wenn es ihn gibt.
 *   1a. Die Schritte fuer die AD-Administration stehen in JEDEM Zustand da, und wo der
 *      Eintrag fehlt oder nichts bewirkt, steht warum (Meldung 2026-12-13: "es steht aber
 *      keine Info unten").
 *   2. Schalter ein zeigt nur das Formular; Speichern verlangt den Code.
 *   3. Aus: Rueckfrage, kein Code; abgelehnt -> kein Aufruf.
 *   4. Fehler am Knopf in der Oberflaechensprache; drehender Kreis; Kopieren.
 *   4a. "Richtlinie ist aktiv": schickt den EINTRAG, zeigt den Stand des Servers.
 *   5. Erweiterung: zentral verteilt -> kein "Hol das Paket im Portal".
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const ROOT = path.resolve(__dirname, '..');
const FE = path.join(ROOT, 'frontend');
const MODUL = process.env.JARVIS_AVUI_PRUEFLING || path.join(FE, 'js', 'addon_verteilung.js');
const POPUP = process.env.JARVIS_POPUP_PRUEFLING || path.join(ROOT, 'browser-addon', 'popup.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['ji-sect-share'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #ji-sect-share fehlt in settings.html'); process.exit(2); }
const KENNUNG = 'abcdefghijklmnopabcdefghijklmnop';
const EINTRAG = KENNUNG + ';https://jarvis.beispiel.de/erweiterung/jira/updates.xml';
const NEU = { ok: true, an: false, kennung: null, basis: null, jira: null, version: null, gebaut: null, marke: null,
    eingerichtet: false, schluessel: false, paket: false, richtlinie: '',
    vorschlag: { basis: 'https://jarvis.beispiel.de', jira: 'https://jira.beispiel.de' } };
const AN = Object.assign({}, NEU, { an: true, kennung: KENNUNG, basis: 'https://jarvis.beispiel.de', jira: '', version: '0.13.1.4',
    gebaut: 1797000000, eingerichtet: true, schluessel: true, paket: true, richtlinie: EINTRAG, anleitung_zentral: false });

async function seite(status, antwort) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], stand: status, antwort: antwort || { ok: true, code: 'gebaut', meldung: 'roh', werte: { version: '0.13.1.1' } }, halten: null };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null };
        s.aufrufe.push(a);
        const inhalt = a.methode === 'GET' ? s.stand : s.antwort;
        const r = { ok: !(a.methode === 'POST' && s.status), status: s.status || 200, json: () => Promise.resolve(inhalt) };
        return a.methode === 'POST' && s.halten ? new Promise(x => { s.halten.los = () => x(r); }) : Promise.resolve(r);
    };
    w.fetch = f; global.fetch = f;
    w.__confirm = true; w.__prompt = '12 34 56'; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.prompt = () => w.__prompt;
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.AddonVerteilung.onShow(); await warte();
    s.el = (id) => w.document.getElementById(id);
    s.text = (id) => s.el(id).textContent.replace(/\s+/g, ' ').trim();
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST');
    // Mit allen Vorfahren: ein sichtbares Kind in einem versteckten Block sieht niemand
    s.sichtbar = (id) => { for (let e = s.el(id); e && e.id !== 'addonv'; e = e.parentElement) if (e.style.display === 'none') return false; return true; };
    s.schalte = async (an) => { const c = s.el('addonv-an'); c.checked = an; c.dispatchEvent(new w.Event('change')); await warte(15); };
    s.klick = async (id) => { s.el(id).click(); await warte(15); };
    return s;
}

/** Der Hinweis der Erweiterung, WIRKLICH ausgefuehrt: updateHinweis aus popup.js. */
async function hinweis(manifest, serverVersion) {
    const quelle = fs.readFileSync(POPUP, 'utf-8');
    const baum = acorn.parse(quelle, { ecmaVersion: 'latest', sourceType: 'module' });
    const f = baum.body.find(k => k.type === 'FunctionDeclaration' && k.id.name === 'updateHinweis');
    if (!f) { console.log('ABBRUCH: updateHinweis fehlt in popup.js'); process.exit(2); }
    const p = { hidden: true, textContent: '' };
    const api = { runtime: { getManifest: () => manifest } };
    await new Function('$', 'healthHolen', 'api', quelle.slice(f.start, f.end) + '; return updateHinweis();')(
        () => p, async () => ({ paket_version: serverVersion }), api);
    return p;
}

(async function () {
    console.log('── 0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const k = voll.getElementById('ji-sect-share-body');
    check('steht im Abschnitt "Browser Plugin Bereitstellung"', !!k && k.contains(voll.getElementById('addonv')));
    check('der bisherige Weg steht daneben', ['jshare-chrome', 'jshare-firefox', 'jshare-save', 'jshare-dl-chrome', 'jshare-dl-firefox']
        .every(id => k.contains(voll.getElementById(id))));
    const iA = html.indexOf('/static/js/addon_verteilung.js?v='), iF = html.indexOf('/static/js/fernzugang.js?v=');
    check('genau ein Skript-Tag, nach fernzugang.js', (html.match(/addon_verteilung\.js\?v=\d+/g) || []).length === 1 && iF > 0 && iA > iF);
    const jira = lies('js/jira.js');
    let gerufen = false;
    (function lauf(n, inShow) {
        if (!n || typeof n !== 'object') return;
        if (Array.isArray(n)) { n.forEach(x => lauf(x, inShow)); return; }
        if (n.type === 'Property' && n.key.name === 'onShow') inShow = true;
        if (inShow && n.type === 'CallExpression' && jira.slice(n.callee.start, n.callee.end) === 'window.AddonVerteilung.onShow') gerufen = true;
        Object.keys(n).forEach(x => { if (n[x] && typeof n[x] === 'object') lauf(n[x], inShow); });
    })(acorn.parse(jira, { ecmaVersion: 'latest' }), false);
    check('der Jira-Reiter laedt sie', gerufen);
    const py = fs.readFileSync(path.join(ROOT, 'backend/broker/erweiterung.py'), 'utf-8');
    const codes = [...new Set([...py.matchAll(/Meldung\(\s*"(\w+)"/g)].map(m => m[1]))].filter(c => c !== 'eingerichtet');
    check('Positivkontrolle: Kennungen im Broker gefunden', codes.length >= 12, codes.join());
    const de = lies('js/i18n.js'), fr = lies('js/i18n_fr.js'), nl = lies('js/i18n_nl.js');
    const fehlt = codes.filter(c => de.split("'addonv.m_" + c + "'").length !== 3 || !fr.includes('"addonv.m_' + c + '"') || !nl.includes('"addonv.m_' + c + '"'));
    check('jede Kennung hat einen Text in vier Sprachen', fehlt.length === 0, fehlt.join());

    console.log('── 1. Status');
    let s = await seite(NEU);
    check('aus: Text, Schalter aus, kein Formular, kein Eintrag', /^Aus\./.test(s.text('addonv-status')) && !s.el('addonv-an').checked
        && !s.sichtbar('addonv-form') && !s.sichtbar('addonv-wert-zeile') && !s.sichtbar('addonv-gpo-block'));
    s = await seite(AN);
    check('an: Version, Formular, Eintrag und Kennung', s.text('addonv-status').includes('0.13.1.4') && s.el('addonv-an').checked
        && s.sichtbar('addonv-form') && s.sichtbar('addonv-wert-zeile') && s.sichtbar('addonv-gpo-block') && s.el('addonv-wert').value === EINTRAG && s.text('addonv-kennung') === KENNUNG);
    check('leer gespeichertes Jira-Feld bekommt keinen Vorschlag', s.el('addonv-jira').value === '', s.el('addonv-jira').value);
    s = await seite(Object.assign({}, AN, { paket: false }));
    check('an ohne gueltiges Paket sagt es', /kein gültiges Paket/.test(s.text('addonv-status')), s.text('addonv-status'));
    s = await seite({ ok: false });
    check('nicht abfragbar ist nicht "aus"', /nicht abfragen/.test(s.text('addonv-status')) && s.el('addonv-an').disabled);

    console.log('── 1a. Schritte fuer die AD-Administration');
    const WAR_AN = Object.assign({}, AN, { an: false });
    const PFADE = ['Google\\Chrome', 'Microsoft\\Edge'].map(x => 'SOFTWARE\\Policies\\' + x + '\\ExtensionInstallForcelist');
    for (const [name, lage, hinweis] of [['nie eingerichtet', NEU, /noch nicht.*Speichern und einschalten/], ['war schon an', WAR_AN, /gerade aus/],
        ['an', AN, null], ['nicht abfragbar', { ok: false }, /nicht abfragen/]]) {
        s = await seite(lage);
        const t = s.text('addonv-schritte');
        check(name + ': Schritte sichtbar, beide Schluesselpfade', s.sichtbar('addonv-schritte') && s.el('addonv-schritte').closest('details').open
            && s.el('addonv-schritte').querySelectorAll('ol > li').length === 5 && PFADE.every(x => t.includes(x)) && t.includes('gpupdate /force'), t.slice(0, 80));
        check(name + ': ' + (hinweis ? 'Hinweis sagt warum' : 'kein Hinweis'), hinweis
            ? s.sichtbar('addonv-wert-hinweis') && hinweis.test(s.text('addonv-wert-hinweis')) : !s.sichtbar('addonv-wert-hinweis'), s.text('addonv-wert-hinweis'));
    }
    s = await seite(WAR_AN);
    check('war schon an: der Eintrag bleibt ablesbar, der Schalter "ist aktiv" nicht', s.sichtbar('addonv-wert-zeile') && s.el('addonv-wert').value === EINTRAG && !s.sichtbar('addonv-gpo-block'));
    let kopie = null;
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: { writeText: (t) => { kopie = t; return Promise.resolve(); } } });
    await s.klick('addonv-anl-kopieren');
    check('Anleitung kopieren: Eintrag, Hinweis, Schritte 1-5, beide Wege, kein Markup', !!kopie && kopie.includes(EINTRAG) && /gerade aus/.test(kopie)
        && [1, 2, 3, 4, 5].every(n => new RegExp('^' + n + '\\. \\S', 'm').test(kopie)) && (kopie.match(/^ {3}- /gm) || []).length === 2
        && PFADE.every(x => kopie.split(x).length === 2) && !/[<>]/.test(kopie), kopie);   // {marke} setzt branding.js ein, hier nicht geladen
    check('… und sagt es dort', /Anleitung kopiert/.test(s.text('addonv-anl-result')) && s.text('addonv-result') === '');
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: undefined });
    await s.klick('addonv-anl-kopieren');
    check('Kopieren unmoeglich: Anleitung markiert, sagt es', s.el('addonv-anl-result').classList.contains('fehler') && /gpupdate/.test(String(s.w.getSelection())));
    s.w.setLang('en'); await warte(10);
    check('Sprachwechsel: Hinweis und Schritte uebersetzt', /currently off/.test(s.text('addonv-wert-hinweis')) && /test computer/.test(s.text('addonv-schritte')));
    const fb = voll.getElementById('addonv-schritte').innerHTML, de1 = (await seite(NEU)).w;
    check('Rueckfall-Text in settings.html = DE-Text', fb.replace(/\s+/g, ' ') === de1.document.getElementById('addonv-schritte').innerHTML.replace(/\s+/g, ' '));

    console.log('── 2. Einschalten');
    s = await seite(NEU);
    await s.schalte(true);
    check('Schalter ein: nur das Formular, Vorschlaege eingetragen', s.posts().length === 0 && s.sichtbar('addonv-form')
        && s.el('addonv-basis').value === 'https://jarvis.beispiel.de' && s.el('addonv-jira').value === 'https://jira.beispiel.de');
    s.w.__prompt = null;
    await s.klick('addonv-speichern');
    check('Code-Abfrage abgebrochen: kein Aufruf', s.posts().length === 0);
    s.w.__prompt = '12 34 56';
    s.stand = AN;
    await s.klick('addonv-speichern');
    const p = s.posts()[0] || { body: {} };
    check('Speichern schickt Adressen und Code', p.url === '/api/broker/erweiterung' && JSON.stringify(p.body)
        === JSON.stringify({ aktion: 'einrichten', basis: 'https://jarvis.beispiel.de', jira: 'https://jira.beispiel.de', nachweis: '123456' }), JSON.stringify(p.body));
    check('danach: Meldung mit Version, Eintrag sichtbar', s.text('addonv-result').includes('0.13.1.1') && s.sichtbar('addonv-wert-zeile'), s.text('addonv-result'));

    console.log('── 3. Neu bauen und ausschalten');
    s = await seite(AN);
    await s.klick('addonv-bauen');
    check('neu bauen: ohne Code, nur die Aktion', JSON.stringify((s.posts()[0] || {}).body) === '{"aktion":"bauen"}');
    s = await seite(AN);
    s.w.__confirm = false;
    await s.schalte(false);
    check('Ausschalten abgelehnt: kein Aufruf, Schalter wieder an', s.posts().length === 0 && s.el('addonv-an').checked && s.w.__fragen.length === 1);
    s.w.__confirm = true; s.stand = Object.assign({}, AN, { an: false }); s.antwort = { ok: true, code: 'aus', meldung: 'roh', werte: {} };
    await s.schalte(false);
    check('Ausschalten: nur die Aktion, danach aus', JSON.stringify((s.posts()[0] || {}).body) === '{"aktion":"aus"}' && !s.el('addonv-an').checked
        && !s.sichtbar('addonv-gpo-block'));

    console.log('── 4. Rueckmeldung');
    s = await seite(AN, { ok: false, code: 'adresse_basis', meldung: 'roh', werte: {} });
    s.halten = {};
    await s.klick('addonv-speichern');
    check('laeuft: drehender Kreis, Knoepfe gesperrt', !!s.el('addonv-result').querySelector('.jv-pkg-spin') && s.el('addonv-speichern').disabled);
    s.halten.los(); await warte(20);
    check('Fehler am Knopf, Knoepfe frei', s.el('addonv-result').classList.contains('fehler') && /ungültig/.test(s.text('addonv-result')) && !s.el('addonv-speichern').disabled);
    s = await seite(AN, { ok: false, grund: 'nachweis_falsch', error: 'roh' });
    await s.klick('addonv-speichern');
    check('falscher Code im Klartext', /falsch oder abgelaufen/.test(s.text('addonv-result')), s.text('addonv-result'));
    s = await seite(AN, { ok: false, code: 'schluessel_fehlt', werte: { pfad: '/etc/jarvis/x.pem' }, meldung: 'roh' });
    s.w.setLang && s.w.setLang('en'); await warte(10);
    await s.klick('addonv-bauen');
    check('Werte eingesetzt, Oberflaechensprache', /signing key/.test(s.text('addonv-result')) && s.text('addonv-result').includes('/etc/jarvis/x.pem'), s.text('addonv-result'));
    s = await seite(AN);
    let geschrieben = null;
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: { writeText: (t) => { geschrieben = t; return Promise.resolve(); } } });
    await s.klick('addonv-kopieren');
    check('Kopieren legt den Eintrag ab und sagt es', geschrieben === EINTRAG && /kopiert/.test(s.text('addonv-result')));
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: undefined });
    await s.klick('addonv-kopieren');
    check('Kopieren unmoeglich: sagt es', s.el('addonv-result').classList.contains('fehler'));

    console.log('── 4a. Anleitung umstellen');
    const gpo = async (x, an) => { const c = x.el('addonv-gpo'); c.checked = an; c.dispatchEvent(new x.w.Event('change')); await warte(20); };
    s = await seite(AN, { success: true });
    check('Vorgabe aus, Schalter steht beim Eintrag', !s.el('addonv-gpo').checked && s.el('addonv-richtlinie').contains(s.el('addonv-gpo')));
    s.stand = Object.assign({}, AN, { anleitung_zentral: true });
    s.halten = {};
    await gpo(s, true);
    check('laeuft: drehender Kreis', !!s.el('addonv-gpo-result').querySelector('.jv-pkg-spin') && s.el('addonv-gpo').disabled);
    s.halten.los(); await warte(20);
    const q = s.posts()[0] || { body: {} };
    check('schickt genau den Eintrag, nur dieses Feld', q.url === '/api/skills/jira/config' && JSON.stringify(q.body) === JSON.stringify({ addon_richtlinie_aktiv: EINTRAG }), JSON.stringify(q.body));
    check('danach an, Meldung an diesem Schalter', s.el('addonv-gpo').checked && /schon installiert/.test(s.text('addonv-gpo-result')) && !s.el('addonv-gpo').disabled && s.text('addonv-result') === '');
    s.halten = null; s.stand = AN;
    await gpo(s, false);
    check('aus: leert das Feld', JSON.stringify(s.posts()[1].body) === '{"addon_richtlinie_aktiv":""}' && !s.el('addonv-gpo').checked && /von Hand/.test(s.text('addonv-gpo-result')));
    s = await seite(AN, { success: true });
    await gpo(s, true);
    check('Server sagt weiter nein: kein falscher Erfolg', !s.el('addonv-gpo').checked && s.el('addonv-gpo-result').classList.contains('fehler'));
    s = await seite(AN, { success: false, error: 'Platte voll' });
    s.status = 500;
    await gpo(s, true);
    check('Fehlschlag: Schalter zurueck, Grund sichtbar', !s.el('addonv-gpo').checked && /Platte voll/.test(s.text('addonv-gpo-result')) && !s.el('addonv-gpo').disabled);

    console.log('── 5. Hinweis in der Erweiterung');
    let h = await hinweis({ version: '0.13.1' }, '0.14.0');
    check('Positivkontrolle: von Hand geladen bekommt den Hinweis', h.hidden === false && h.textContent.includes('0.14.0'));
    h = await hinweis({ version: '0.13.1.4', update_url: 'https://jarvis.beispiel.de/x' }, '0.14.0');
    check('zentral verteilt: kein Hinweis', h.hidden === true && h.textContent === '');

    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    fertig();
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
