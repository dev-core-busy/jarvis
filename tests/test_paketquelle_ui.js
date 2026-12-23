/* Waechter: Gruppe "Paketquelle (zentraler Spiegel)" unter Paket-Updates – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#paketquelle), die ECHTEN icons.js,
 * i18n.js, fernzugang.js (Code-Abfrage) und paketquelle.js in jsdom; der Server ist eine
 * fetch-Attrappe mit der Antwortform von backend/broker/paketquelle.py bzw. main.py.
 *
 *   0. Einbindung: im Container "Paket-Updates und Integritaet", Skript-Tag nach
 *      fernzugang.js, JEDE Stelle in app.js, die den Ausgangsfilter laedt, laedt auch die
 *      Paketquelle; Texte DE/EN/FR/NL; jede Meldungs- und Hinweis-Kennung des Brokers
 *      hat einen Text (sonst saehe der Benutzer den deutschen Rohsatz bzw. die Kennung).
 *   1. Status je Zustand als TEXT, Schalter und Formular passend; Hinterlegtes ohne Inhalt.
 *   2. Einschalten zeigt nur das Formular (kein Aufruf); "Pruefen" ohne Rueckfrage/Code.
 *   3. Speichern: Rueckfrage + Code; abgelehnt/abgebrochen -> kein Aufruf. Der
 *      Client-Schluessel verlaesst das Dokument nach Erfolg, bleibt bei Fehler (korrigieren).
 *   4. Ausschalten: Rueckfrage + Code, nur Aktion und Code gehen hinaus.
 *   5. Fehler im Klartext am Knopf, in der Oberflaechensprache; drehender Kreis.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const ROOT = path.resolve(__dirname, '..');
const MODUL = process.env.JARVIS_PQUI_PRUEFLING || path.join(FE, 'js', 'paketquelle.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
// Der Abdruck der Eingaben (WebCrypto) rechnet in einem eigenen Thread. Eine feste
// Wartezeit misst dann die Last des Rechners (2026-12-23: 13 von 16 Laeufen rot, wenn sie
// gleichzeitig liefen) – gewartet wird deshalb, bis keine Rechnung mehr offen ist.
let rechnet = 0;
const KRYPTO = { subtle: { digest: (...a) => {
    rechnet++;
    return require('crypto').webcrypto.subtle.digest(...a).finally(() => { rechnet--; });
} } };
const warte = async (ms) => {
    do { await new Promise(r => setTimeout(r, ms || 5)); } while (rechnet);
    await new Promise(r => setTimeout(r, 0));
    if (rechnet) await warte(ms);
};
const html = lies('settings.html');
const AUS = ausschnitt(html, ['paketquelle'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #paketquelle fehlt in settings.html'); process.exit(2); }
const PRIV = '-----BEGIN PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgSONDE\n-----END PRIVATE KEY-----';
const stand = (t) => Object.assign({
    ok: true, an: false, url: '', host: '', quellen: ['debian trixie main', 'debian-security trixie-security main'],
    vorgabe_quellen: ['debian trixie main', 'debian-security trixie-security main'], node: '', codename: 'trixie',
    schluessel: { da: false, fingerabdruecke: [] }, ca: { da: false }, zert: { da: false }, privat: { da: false },
    uu_muster: false, node_quelle: 'aus', fremde: [{ pfad: '/etc/apt/sources.list.d/alt.list', eintraege: ['deb https://alt.beispiel.de/ x main'] }],
    fremde_konf: [], abgeschaltet: [], hinweise: [], letzte_pruefung: null, letztes_update: null }, t || {});
const AN = {
    an: true, url: 'https://spiegel.beispiel.de', host: 'spiegel.beispiel.de', fremde: [], uu_muster: true, node_quelle: 'aus',
    schluessel: { da: true, fingerabdruecke: ['ABCDEF0123456789'] }, zert: { da: true, betreff: 'CN = client1', bis: 'Jan  1 00:00:00 2030 GMT' },
    ca: { da: false }, privat: { da: true }, hinweise: ['node_ohne_quelle', 'fremde_konf'], fremde_konf: ['/etc/apt/apt.conf.d/99mtls'],
    abgeschaltet: ['/etc/apt/sources.list.d/alt.list'],
    letzte_pruefung: { ok: true, zeit: 1796200000, quellen: [{ quelle: 'debian trixie main', ok: true, label: 'debian trixie' }, { quelle: 'debian-security trixie-security main', ok: false }] } };

async function seite(status, antwort, opt) {
    opt = opt || {};
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    // Ein Browser im sicheren Kontext hat WebCrypto + TextEncoder, jsdom nicht.
    // ``ohneKrypto``: unsicherer Kontext (http) – dann gibt es keinen Abdruck.
    if (!opt.ohneKrypto) {
        Object.defineProperty(w, 'crypto', { configurable: true, value: KRYPTO });
        w.TextEncoder = TextEncoder;
    }
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], stand: status, antwort: antwort || { ok: true, code: 'gespeichert', meldung: 'x', werte: {} }, halten: null };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null };
        s.aufrufe.push(a);
        const inhalt = a.methode === 'GET' ? s.stand : (s.folge && s.folge.length ? s.folge.shift() : s.antwort);
        const r = { ok: true, json: () => Promise.resolve(inhalt) };
        return a.methode === 'POST' && s.halten ? new Promise(x => { s.halten.los = () => x(r); }) : Promise.resolve(r);
    };
    w.fetch = f; global.fetch = f;
    w.__confirm = true; w.__prompt = '12 34 56'; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.__codeFragen = 0;
    w.prompt = () => { w.__codeFragen++; return w.__prompt; };
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.PaketQuelle.onShow(); await warte();
    s.el = (id) => w.document.getElementById(id);
    s.text = (id) => s.el(id).textContent.replace(/\s+/g, ' ').trim();
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST');
    s.sichtbar = (id) => s.el(id).style.display !== 'none';
    s.schalte = async (an) => { const c = s.el('pq-an'); c.checked = an; c.dispatchEvent(new w.Event('change')); await warte(15); };
    s.klick = async (id) => { s.el(id).click(); await warte(15); };
    s.setze = (id, v) => { s.el(id).value = v; };
    return s;
}

(async function () {
    console.log('── 0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const g = voll.getElementById('paketquelle'), pk = voll.getElementById('prof-sect-pakete-body');
    check('steht im Container "Paket-Updates und Integritaet"', !!g && !!pk && pk.contains(g));
    check('genau ein Skript-Tag, nach fernzugang.js', (html.match(/paketquelle\.js\?v=\d+/g) || []).length === 1
          && html.indexOf('/static/js/fernzugang.js') < html.indexOf('/static/js/paketquelle.js'));
    const rufe = (name) => {
        let n = 0;
        (function geh(k) {
            if (!k || typeof k.type !== 'string') return;
            if (k.type === 'CallExpression' && k.callee.type === 'MemberExpression' && k.callee.property.name === 'onShow'
                && k.callee.object.type === 'MemberExpression' && k.callee.object.property.name === name) n++;
            for (const x of Object.keys(k)) { const v = k[x]; if (Array.isArray(v)) v.forEach(geh); else if (v && typeof v === 'object') geh(v); }
        })(acorn.parse(lies('js/app.js'), { ecmaVersion: 'latest', sourceType: 'script' }));
        return n;
    };
    check('app.js laedt sie an jeder Stelle, an der es den Ausgangsfilter laedt', rufe('PaketQuelle') === rufe('Ausgangsfilter') && rufe('PaketQuelle') >= 2, rufe('PaketQuelle'));
    const modul = fs.readFileSync(MODUL, 'utf-8');
    const py = fs.readFileSync(path.join(ROOT, 'backend', 'broker', 'paketquelle.py'), 'utf-8');
    const codes = new Set([...py.matchAll(/Meldung\("([a-z_]+)"/g), ...py.matchAll(/_(?:PGP|CERT|KEY), "([a-z_]+)"/g)].map(m => 'pq.m_' + m[1]));
    const hinweise = new Set([...py.matchAll(/hinweise\.append\("([a-z_]+)"\)/g)].map(m => m[1]));
    const schluessel = new Set([...modul.matchAll(/T\('(pq\.[a-z_]+)'/g), ...html.matchAll(/data-i18n(?:-placeholder)?="(pq\.[a-z_]+)"/g)].map(m => m[1]).filter(k => !k.endsWith('_')).concat([...codes]));
    const i18n = lies('js/i18n.js'), fr = lies('js/i18n_fr.js'), nl = lies('js/i18n_nl.js');
    const fehlt = [...schluessel].filter(k => i18n.split("'" + k + "'").length - 1 < 2 || !fr.includes('"' + k + '"') || !nl.includes('"' + k + '"'));
    check('Positivkontrolle: Meldungskennungen des Brokers gefunden', codes.size >= 20 && codes.has('pq.m_ca_ungueltig') && hinweise.size >= 5, [codes.size, hinweise.size].join('/'));
    check('alle Texte und jede Meldungskennung in DE, EN, FR, NL', schluessel.size > 60 && fehlt.length === 0, schluessel.size + ' ' + fehlt.join(', '));

    console.log('── 1. Status');
    let s = await seite(stand());
    check('aus: Text, Schalter aus, Formular verborgen', /^Aus\./.test(s.text('pq-status')) && !s.el('pq-an').checked && !s.el('pq-an').disabled && !s.sichtbar('pq-form'), s.text('pq-status'));
    const ohneText = [...hinweise].filter(h => s.w.PaketQuelle.hinweisText(h) === h);
    check('jeder Hinweis des Brokers hat einen Satz', ohneText.length === 0, ohneText.join(', '));
    s.w.close();
    s = await seite(stand(AN));
    check('an: Adresse im Text, Schalter an, Formular sichtbar', /spiegel\.beispiel\.de/.test(s.text('pq-status')) && s.el('pq-an').checked && s.sichtbar('pq-form'), s.text('pq-status'));
    check('Felder aus dem Stand gefuellt', s.el('pq-url').value === AN.url && s.el('pq-quellen').value.split('\n').length === 2);
    check('Hinterlegtes nur als Merkmal (Fingerabdruck, Betreff, "hinterlegt")', /ABCDEF0123456789/.test(s.text('pq-schluessel-ist'))
          && /client1.*2030/.test(s.text('pq-zert-ist')) && s.text('pq-privat-ist') === 'hinterlegt' && s.text('pq-ca-ist') === 'nicht hinterlegt' && s.el('pq-privat').value === '');
    check('Hinweise, fremde Einstellung, Abgeschaltetes und letzte Pruefung stehen da', /keine Updates/.test(s.text('pq-details'))
          && /99mtls/.test(s.text('pq-details')) && /alt\.list/.test(s.text('pq-details')) && /fehlt – debian-security/.test(s.text('pq-details')), s.text('pq-details'));
    s.w.close();
    s = await seite({ ok: false });
    check('nicht abfragbar: eigener Satz, Schalter gesperrt', /ließ sich nicht abfragen/.test(s.text('pq-status')) && s.el('pq-an').disabled);
    s.w.close();

    console.log('── 2. Einschalten und Pruefen');
    s = await seite(stand());
    check('aus: fremde Quelle wird gezeigt', /alt\.list/.test(s.text('pq-details')));
    await s.schalte(true);
    check('Einschalten: nur Formular, kein Aufruf', s.posts().length === 0 && s.sichtbar('pq-form') && s.el('pq-an').checked && /Speichern und anwenden/.test(s.text('pq-result')));
    await s.w.PaketQuelle.laden(); await warte();
    check('Formular bleibt bei neuem Status offen', s.sichtbar('pq-form') && s.el('pq-an').checked);
    s.setze('pq-quellen', ''); await s.klick('pq-vorgabe');
    check('Vorgabe-Knopf setzt die Debian-Quellen des Servers', s.el('pq-quellen').value === 'debian trixie main\ndebian-security trixie-security main');
    s.setze('pq-url', ' https://spiegel.beispiel.de '); s.setze('pq-schluessel', 'PGP'); s.setze('pq-privat', PRIV);
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, meldung: 'roh' };
    await s.klick('pq-pruefen');
    const p = s.posts()[0] || { body: {} };
    // Befund Q14: neue Angaben pruefen nur mit Freigabe-Code (Bestaetigung bleibt aus)
    check('Q14: Pruefen neuer Angaben: ohne Rueckfrage, aber mit Code', s.posts().length === 1 && s.w.__fragen.length === 0
          && s.w.__codeFragen === 1 && p.body.nachweis === '123456', JSON.stringify(p.body).slice(0, 200));
    check('Pruefen: Adresse getrimmt, Quellen als Liste, Schluessel mit', p.body.aktion === 'pruefen' && p.body.url === 'https://spiegel.beispiel.de'
          && JSON.stringify(p.body.quellen) === JSON.stringify(['debian trixie main', 'debian-security trixie-security main']) && p.body.privat === PRIV);
    check('Meldung aus der Kennung, Werte eingesetzt', /alle 2 Quellen sind signiert/.test(s.text('pq-result')), s.text('pq-result'));
    check('nach dem Pruefen bleibt der Schluessel im Feld (noch nicht gespeichert)', s.el('pq-privat').value === PRIV);
    s.w.__prompt = null; s.aufrufe.length = 0;
    await s.klick('pq-pruefen');
    check('Q14: Code-Abfrage abgebrochen: nichts gesendet', s.posts().length === 0);
    s.w.close();

    console.log('── 2b. Pruefen des Hinterlegten (Befund Q14)');
    s = await seite(stand(AN), { ok: true, code: 'probe_ok', werte: { n: 2 } });
    await s.klick('pq-pruefen');
    check('unveraendertes Formular: nur die Aktion, ohne Code und ohne Felder',
          JSON.stringify(s.posts().map(a => a.body)) === JSON.stringify([{ aktion: 'pruefen' }]) && s.w.__codeFragen === 0,
          JSON.stringify(s.posts().map(a => a.body)));
    const FELD = [['pq-url', 'https://boese.beispiel.de'], ['pq-quellen', 'debian trixie main'], ['pq-node', 'node nodistro main'],
                  ['pq-schluessel', 'PGP'], ['pq-ca', 'CA'], ['pq-zert', 'Z'], ['pq-privat', PRIV]];
    for (const [id, wert] of FELD) {
        const alt = s.el(id).value;
        s.setze(id, wert); s.aufrufe.length = 0; s.w.__codeFragen = 0;
        await s.klick('pq-pruefen');
        const b = (s.posts()[0] || { body: {} }).body;
        check('Q14: geaendertes ' + id + ' verlangt den Code', s.w.__codeFragen === 1 && b.nachweis === '123456' && 'url' in b, JSON.stringify(b).slice(0, 120));
        s.setze(id, alt);
    }
    s.w.close();

    console.log('── 3. Speichern');
    s = await seite(stand(AN));
    s.setze('pq-privat', PRIV);
    s.w.__confirm = false; await s.klick('pq-speichern');
    check('Rueckfrage abgelehnt: kein Aufruf', s.posts().length === 0 && /anderen Paketquellen werden abgeschaltet/.test(s.w.__fragen[0] || ''));
    s.w.__confirm = true; s.w.__prompt = null; await s.klick('pq-speichern');
    check('Code abgebrochen: kein Aufruf', s.posts().length === 0);
    s.w.__prompt = '12 34 56'; s.antwort = { ok: false, code: 'mtls_passt_nicht', meldung: 'roh' };
    await s.klick('pq-speichern');
    check('mit Code: ein POST speichern', s.posts().length === 1 && s.posts()[0].body.aktion === 'speichern' && s.posts()[0].body.nachweis === '123456');
    check('Fehler: Klartext am Knopf, Schluessel bleibt zum Korrigieren', /Fehlgeschlagen: Der Client-Schlüssel gehört nicht/.test(s.text('pq-result')) && s.el('pq-privat').value === PRIV, s.text('pq-result'));
    s.antwort = { ok: true, code: 'gespeichert', meldung: 'roh' };
    await s.klick('pq-speichern');
    const irgendwo = () => s.w.document.documentElement.outerHTML + [...s.w.document.querySelectorAll('input, textarea')].map(e => e.value).join()
        + JSON.stringify(Object.entries(s.w.localStorage)) + JSON.stringify(Object.entries(s.w.sessionStorage)) + s.w.location.href + s.aufrufe.map(a => a.url).join();
    check('Positivkontrolle: die Sonde steckt im Schluessel', PRIV.indexOf('SONDE') > 0);
    check('Erfolg: Meldung, alle Schluesselfelder geleert', /eingerichtet/.test(s.text('pq-result')) && ['pq-schluessel', 'pq-ca', 'pq-zert', 'pq-privat'].every(id => s.el(id).value === ''));
    check('Client-Schluessel steht danach nirgends mehr', irgendwo().indexOf('SONDE') < 0, 'gefunden');
    s.w.close();

    console.log('── 3b. Pruef-Bestaetigung: nach Pruefung mit Code speichern ohne zweiten Code');
    s = await seite(stand(AN));
    s.setze('pq-url', 'https://neu.beispiel.de');
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, pruefschein: 'SCHEIN1' };
    await s.klick('pq-pruefen');
    check('Schein: Pruefung neuer Angaben mit Code, Hinweis auf 10 Minuten', s.w.__codeFragen === 1 && /10 Minuten/.test(s.text('pq-result')), s.text('pq-result'));
    s.aufrufe.length = 0; s.w.__codeFragen = 0; s.w.__fragen = [];
    s.antwort = { ok: true, code: 'gespeichert', meldung: 'roh' };
    await s.klick('pq-speichern');
    let b = (s.posts()[0] || { body: {} }).body;
    check('Schein: Speichern derselben Angaben schickt den Schein, fragt keinen Code', s.posts().length === 1 && b.pruefschein === 'SCHEIN1'
          && !('nachweis' in b) && s.w.__codeFragen === 0, JSON.stringify(b).slice(0, 160));
    check('Schein: die Rueckfrage vor dem Einrichten bleibt', s.w.__fragen.length === 1);
    s.setze('pq-url', 'https://neu.beispiel.de'); s.aufrufe.length = 0; s.w.__codeFragen = 0;
    await s.klick('pq-speichern');
    b = (s.posts()[0] || { body: {} }).body;
    check('Schein: nur einmal – danach wieder mit Code', s.w.__codeFragen === 1 && b.nachweis === '123456' && !b.pruefschein, JSON.stringify(b).slice(0, 160));
    s.setze('pq-url', 'https://neu.beispiel.de');
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, pruefschein: 'SCHEIN2' };
    await s.klick('pq-pruefen');
    s.setze('pq-node', 'node nodistro main'); s.aufrufe.length = 0; s.w.__codeFragen = 0;
    s.antwort = { ok: true, code: 'gespeichert', meldung: 'roh' };
    await s.klick('pq-speichern');
    b = (s.posts()[0] || { body: {} }).body;
    check('Schein: nach geaendertem Feld nicht vorgelegt, Code verlangt', s.w.__codeFragen === 1 && b.nachweis === '123456' && !b.pruefschein, JSON.stringify(b).slice(0, 160));
    s.setze('pq-url', 'https://neu.beispiel.de'); s.setze('pq-node', '');
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, pruefschein: 'SCHEIN3' };
    await s.klick('pq-pruefen');
    s.aufrufe.length = 0; s.w.__codeFragen = 0; s.w.__fragen = [];
    s.folge = [{ ok: false, grund: 'nachweis_fehlt', error: 'Freigabe-Code fehlt' }, { ok: true, code: 'gespeichert', meldung: 'roh' }];
    await s.klick('pq-speichern'); await warte(30);
    const bs = s.posts().map(a => a.body);
    check('Schein: vom Broker abgewiesen – einmal mit Code nachgefragt, ohne zweite Rueckfrage',
          bs.length === 2 && bs[0].pruefschein === 'SCHEIN3' && !bs[1].pruefschein && bs[1].nachweis === '123456'
          && s.w.__codeFragen === 1 && s.w.__fragen.length === 1 && /eingerichtet/.test(s.text('pq-result')), JSON.stringify(bs).slice(0, 240));
    s.w.close();

    console.log('── 3c. Abdruck des Pruefscheins ohne Klartext (Review 2026-12-18)');
    s = await seite(stand(AN));
    s.setze('pq-url', 'https://neu.beispiel.de'); s.setze('pq-privat', PRIV);
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, pruefschein: 'SCHEIN4' };
    await s.klick('pq-pruefen'); await warte(20);
    const sch = s.w.PaketQuelle._schein;
    check('Positivkontrolle: Schein nach Pruefung mit Schluessel gemerkt', !!sch && sch.wert === 'SCHEIN4'
          && s.posts().length === 1 && s.posts()[0].body.privat === PRIV, JSON.stringify(sch));
    // Kein Abbruch ohne Schein: "Schein wird nicht gemerkt" ist eine Zusage (3b) und
    // muss als FAIL zaehlen, nicht als "konnte nicht laufen". Die Folgepruefungen
    // verlangen den Schein selbst und sind ohne ihn nicht trivial wahr.
    const merk = JSON.stringify(sch || null);
    check('Abdruck ist ein SHA-256 (64 Hex), kein Klartext', !!sch && /^[0-9a-f]{64}$/.test(String(sch.abdruck)), merk.slice(0, 120));
    check('weder Schluessel noch Adresse im gemerkten Schein', !!sch && merk.indexOf('SONDE') < 0 && merk.indexOf('PRIVATE KEY') < 0
          && merk.indexOf('neu.beispiel.de') < 0, merk.slice(0, 160));
    s.aufrufe.length = 0; s.w.__codeFragen = 0;
    s.antwort = { ok: true, code: 'gespeichert', meldung: 'roh' };
    await s.klick('pq-speichern'); await warte(20);
    b = (s.posts()[0] || { body: {} }).body;
    check('derselbe Stand (mit Schluessel) wird ueber den Abdruck erkannt: Schein, kein Code',
          s.posts().length === 1 && b.pruefschein === 'SCHEIN4' && !('nachweis' in b) && s.w.__codeFragen === 0, JSON.stringify(b).slice(0, 160));
    s.w.close();
    s = await seite(stand(AN), null, { ohneKrypto: true });
    s.setze('pq-url', 'https://neu.beispiel.de'); s.setze('pq-privat', PRIV);
    s.antwort = { ok: true, code: 'probe_ok', werte: { n: 2 }, pruefschein: 'SCHEIN5' };
    await s.klick('pq-pruefen'); await warte(20);
    check('ohne WebCrypto: kein Schein gemerkt, kein 10-Minuten-Hinweis', s.posts().length === 1
          && !s.w.PaketQuelle._schein && !/10 Minuten/.test(s.text('pq-result')), s.text('pq-result'));
    s.aufrufe.length = 0; s.w.__codeFragen = 0;
    s.antwort = { ok: true, code: 'gespeichert', meldung: 'roh' };
    await s.klick('pq-speichern'); await warte(20);
    b = (s.posts()[0] || { body: {} }).body;
    check('ohne WebCrypto: Speichern verlangt den Code', s.posts().length === 1 && b.nachweis === '123456' && !b.pruefschein
          && s.w.__codeFragen === 1, JSON.stringify(b).slice(0, 160));
    s.w.close();

    console.log('── 4. Ausschalten');
    s = await seite(stand(AN));
    s.w.__confirm = false; await s.schalte(false);
    check('Rueckfrage abgelehnt: kein Aufruf, Schalter wieder an', s.posts().length === 0 && s.el('pq-an').checked);
    s.w.__confirm = true; s.stand = stand(); s.antwort = { ok: true, code: 'aus', meldung: 'roh' };
    await s.schalte(false);
    check('ein POST: nur Aktion und Code', JSON.stringify(s.posts().map(a => a.body)) === JSON.stringify([{ aktion: 'aus', nachweis: '123456' }]), JSON.stringify(s.posts().map(a => a.body)));
    check('danach aus, Formular zu, Meldung da', !s.el('pq-an').checked && !s.sichtbar('pq-form') && /vorherigen Paketquellen gelten wieder/.test(s.text('pq-result')), s.text('pq-result'));
    s.w.close();
    s = await seite(stand());
    await s.schalte(true); await s.schalte(false);
    check('nicht eingerichtet + wieder aus: kein Aufruf, keine Rueckfrage', s.posts().length === 0 && s.w.__fragen.length === 0 && !s.sichtbar('pq-form'));
    s.w.close();

    console.log('── 5. Fehler, Sprache, Kreis');
    s = await seite(stand(AN), { ok: false, grund: 'nachweis_falsch', error: 'x' });
    await s.klick('pq-speichern');
    check('falscher Code: Klartext', /Freigabe-Code ist falsch/.test(s.text('pq-result')), s.text('pq-result'));
    s.w._lang = 'en'; s.antwort = { ok: false, code: 'probe_quelle', werte: { quellen: 'debian trixie main', grund: 'E: 404' }, meldung: 'Der Spiegel liefert …' };
    await s.klick('pq-pruefen');
    check('Meldung in der Oberflaechensprache (EN)', /mirror does not provide debian trixie main: E: 404/.test(s.text('pq-result')), s.text('pq-result'));
    s.antwort = { ok: false, meldung: 'unbekannter Satz' };
    await s.klick('pq-pruefen');
    check('ohne Kennung: Satz des Servers', /unbekannter Satz/.test(s.text('pq-result')));
    s.halten = {}; s.antwort = { ok: true, code: 'probe_ok', werte: { n: 1 } };
    s.el('pq-pruefen').click(); await warte(15);
    check('waehrenddessen: drehender Kreis, Knoepfe gesperrt', !!s.w.document.querySelector('#pq-result .jv-pkg-spin') && s.el('pq-pruefen').disabled && s.el('pq-speichern').disabled && s.el('pq-an').disabled);
    s.halten.los(); await warte(15);
    check('danach frei, Kreis weg', !s.el('pq-pruefen').disabled && !s.w.document.querySelector('#pq-result .jv-pkg-spin'));
    s.w.close();

    fertig();
    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    process.exit(fail ? 1 : 0);
})();
