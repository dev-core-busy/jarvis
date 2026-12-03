/* Waechter: Schalter "Programmcode schuetzen" unter KI & System – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#code-schutz), die ECHTEN i18n.js,
 * fernzugang.js (Code-Abfrage) und code_schutz.js in jsdom; der Server ist eine
 * fetch-Attrappe mit der Antwortform von backend/broker/code_schutz.py bzw. main.py::broker_code.
 *
 *   0. Einbindung: eigener Unter-Container, Skript-Tag, jede Ladestelle in app.js, DE/EN.
 *   1. Status je Zustand als Text; "nicht abfragbar" ist nicht "ungeschuetzt".
 *   2. Einschalten: erst pruefen, dann Rueckfrage + Code; abgelehnt/abgebrochen/unmoeglich
 *      startet nichts, der Schalter steht wieder wie vorher.
 *   3. Laufender Vorgang: Schritt mit drehendem Kreis, Schalter gesperrt; ein Ausfall des
 *      Servers (Neustart des Dienstes) beendet die Beobachtung nicht.
 *      Gleich nach dem Start kennt der Server den Vorgang noch nicht – das ist kein Ende
 *      (DEV 2026-12-03: eine Abfrage, danach blieb "Wird vorbereitet" fuer immer stehen).
 *      Balken, Schritt, Paket und Laufzeit kommen vom Server; abgemeldet wird gesagt.
 *   4. Ende: Erfolg nennt Beiseitegelegtes, Fehler nennt den Grund; ein FRUEHERER Vorgang
 *      wird nach dem Laden der Seite nicht noch einmal gemeldet.
 *   5. Ausschalten mit Rueckfrage und Code, ohne Vorpruefung.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_CSUI_PRUEFLING || path.join(FE, 'js', 'code_schutz.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['code-schutz'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #code-schutz fehlt in settings.html'); process.exit(2); }
const stand = (t) => Object.assign({ ok: true, an: false, wirksam: false, abweichung: '', lauf: null, entwicklung: false }, t || {});
const AN = { an: true, wirksam: true };
const vorgang = (t) => Object.assign({ kennung: 'k1', art: 'an', laeuft: true, schritt: 'laden', erfolg: null, fehler: '', aussortiert: [] }, t || {});

async function seite(status) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], stand: status, pruef: { ok: true, moeglich: true, gruende: [], hinweise: [] }, antwort: { ok: true, kennung: 'k1' }, wecker: [] };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null };
        s.aufrufe.push(a);
        if (a.methode === 'GET' && s.stand === 'weg') return Promise.reject(new Error('Verbindung abgelehnt'));
        if (a.methode === 'GET' && s.stand === '401') return Promise.resolve({ ok: false, status: 401, json: () => Promise.resolve({ detail: 'x' }) });
        const inhalt = a.methode === 'GET' ? s.stand : (a.body.aktion === 'pruefen' ? s.pruef : s.antwort);
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(inhalt) });
    };
    w.fetch = f; global.fetch = f;
    // Den Takt von Hand schlagen statt Sekunden zu warten
    w.setTimeout = (fn) => { s.wecker.push(fn); return s.wecker.length; };
    w.clearTimeout = () => { s.wecker = []; };
    s.takt = async () => { const l = s.wecker; s.wecker = []; l.forEach(x => x()); await warte(); };
    w.__confirm = true; w.__prompt = '12 34 56'; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.prompt = () => w.__prompt;
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.CodeSchutz.onShow(); await warte();
    s.$ = (id) => w.document.getElementById(id);
    s.klick = async () => { const cb = s.$('csz-an'); cb.checked = !cb.checked; cb.dispatchEvent(new w.Event('change', { bubbles: true })); await warte(15); };
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST').map(a => a.body.aktion);
    s.text = () => s.$('csz-result').style.display === 'none' ? '' : s.$('csz-result').textContent;
    return s;
}

(async function () {
    console.log('0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const sub = voll.getElementById('prof-sub-code-body'), sys = voll.getElementById('prof-sect-tuning-body');
    check('eigener Unter-Container in den System-Einstellungen', !!sub && !!sys && sys.contains(sub) && sub.contains(voll.getElementById('code-schutz')));
    check('genau ein Skript-Tag, nach fernzugang.js', (html.match(/js\/code_schutz\.js\?v=\d+/g) || []).length === 1
          && html.indexOf('/static/js/fernzugang.js') < html.indexOf('/static/js/code_schutz.js'));
    const app = lies('js/app.js'), rufe = (n) => (app.match(new RegExp('window\\.' + n + '\\.onShow\\(\\)', 'g')) || []).length;
    check('app.js laedt ihn an jeder Stelle, an der es den Startschutz laedt', rufe('CodeSchutz') === rufe('GrubSchutz') && rufe('CodeSchutz') >= 2, rufe('CodeSchutz'));
    check('der Container klappt (Eintrag in app.js)', app.indexOf("hdr: 'prof-sub-code-hdr'") > 0);

    console.log('1. Status');
    let s = await seite(stand());
    const i18n = s.w;
    const schl = Array.from(new Set((fs.readFileSync(MODUL, 'utf-8') + AUS.html).match(/csz\.[a-z_]+/g)));
    const vor = i18n._lang; const fehlt = [];
    ['de', 'en'].forEach(l => { i18n.setLang ? i18n.setLang(l) : (i18n._lang = l); schl.forEach(k => { if (i18n.t(k) === k) fehlt.push(l + ':' + k); }); });
    i18n.setLang ? i18n.setLang(vor || 'de') : (i18n._lang = vor);
    check('alle Texte in DE und EN', schl.length > 20 && !fehlt.length, fehlt.join(', '));
    s = await seite(stand());
    check('aus: Schalter aus und bedienbar, Text nennt die Folge', !s.$('csz-an').checked && !s.$('csz-an').disabled && /^Nicht geschützt/.test(s.$('csz-status').textContent));
    s = await seite(stand(AN));
    check('an und wirksam', s.$('csz-an').checked && /^Geschützt/.test(s.$('csz-status').textContent));
    s = await seite(stand({ an: true, abweichung: 'backend/x.py' }));
    check('an, aber nicht wirksam: Pfad im Text', /nicht wirksam.*backend\/x\.py/.test(s.$('csz-status').textContent), s.$('csz-status').textContent);
    s = await seite({ ok: false });
    check('nicht abfragbar: eigener Text, Schalter gesperrt', /nicht abfragen/.test(s.$('csz-status').textContent) && s.$('csz-an').disabled);

    console.log('2. Einschalten');
    s = await seite(stand()); await s.klick();
    check('erst pruefen, dann starten – mit Code', s.posts().join() === 'pruefen,an' && s.aufrufe.filter(a => a.body && a.body.aktion === 'an')[0].body.nachweis.replace(/\s/g, '') === '123456', s.posts().join());
    check('Rueckfrage nennt Dauer und Trennung der Benutzer', s.w.__fragen.length === 1 && /Minuten/.test(s.w.__fragen[0]) && /getrennt/.test(s.w.__fragen[0]));
    s = await seite(stand()); s.w.__confirm = false; await s.klick();
    check('Rueckfrage abgelehnt: nichts gestartet, Schalter zurueck', s.posts().join() === 'pruefen' && !s.$('csz-an').checked && !s.$('csz-an').disabled, s.posts().join());
    s = await seite(stand()); s.w.__prompt = null; await s.klick();
    check('Code abgebrochen: nichts gestartet, Schalter zurueck', s.posts().join() === 'pruefen' && !s.$('csz-an').checked);
    s = await seite(stand()); s.pruef = { ok: true, moeglich: false, gruende: ['Zu wenig freier Platz (8 GB nötig)'], hinweise: [] }; await s.klick();
    check('nicht moeglich: Grund am Schalter, keine Rueckfrage', /Zu wenig freier Platz/.test(s.text()) && !s.w.__fragen.length && s.posts().join() === 'pruefen' && !s.$('csz-an').checked, s.text());
    s = await seite(stand()); s.antwort = { ok: false, grund: 'nachweis_falsch', error: 'Code falsch' }; await s.klick();
    check('Code falsch: Fehler bleibt stehen, Schalter zurueck', /^Nicht gestartet: ./.test(s.text()) && s.$('csz-result').className.indexOf('fehler') > 0 && !s.$('csz-an').checked, s.text());

    console.log('3. Laufender Vorgang');
    s = await seite(stand({ lauf: vorgang() }));
    check('Schritt mit drehendem Kreis, Schalter gesperrt und an', !!s.$('csz-result').querySelector('.jv-pkg-spin') && /geladen und gebaut/.test(s.text()) && s.$('csz-an').disabled && s.$('csz-an').checked, s.text());
    const schritte = ['holen', 'laden', 'einspielen', 'umstellen', 'start', 'zurueck', 'festhalten'], texte = new Set(schritte.map(x => s.w.CodeSchutz.schrittText({ schritt: x })));
    check('jeder Schritt des Brokers hat einen eigenen Text', texte.size === schritte.length);
    s.stand = 'weg'; await s.takt();
    check('Dienst startet neu: die Anzeige bleibt, gefragt wird weiter', /geladen und gebaut/.test(s.text()) && s.wecker.length === 1, s.text() + ' ' + s.wecker.length);
    s.stand = stand(Object.assign({ lauf: vorgang({ laeuft: false, erfolg: true, schritt: '', aussortiert: ['backend/boese.py'] }) }, AN)); await s.takt();

    const alt = vorgang({ kennung: 'k0', laeuft: false, erfolg: true });
    for (const [was, vorher] of [['keinen Vorgang', null], ['nur einen frueheren', alt]]) {
        const t = await seite(stand({ lauf: vorher })); await t.klick();
        check(`gleich nach dem Start kennt der Server ${was}: es wird weitergefragt`, /Wird vorbereitet/.test(t.text()) && t.wecker.length === 1 && t.$('csz-an').checked && t.$('csz-an').disabled, t.text() + ' ' + t.wecker.length);
        t.stand = stand({ lauf: vorgang() }); await t.takt();
        check('… dann steht der Schritt da', /geladen und gebaut/.test(t.text()), t.text());
        t.stand = stand(Object.assign({ lauf: vorgang({ laeuft: false, erfolg: true }) }, AN)); await t.takt();
        check('… und am Ende das Ergebnis', /ist geschützt/.test(t.text()) && !t.wecker.length, t.text());
    }
    let t = await seite(stand(AN)); await t.klick();
    check('ebenso beim Ausschalten: der Schalter steht schon auf aus', !t.$('csz-an').checked && t.$('csz-an').disabled && t.wecker.length === 1 && !/5 bis 20/.test(t.text()), t.text());
    t = await seite(stand()); await t.klick();
    let n = 0; while (t.wecker.length && n < 100) { n++; await t.takt(); }
    check('meldet er sich nie, hoert das Fragen auf und wird gesagt', n >= 5 && n < 100 && /keine Rückmeldung/.test(t.text()) && !t.$('csz-an').disabled && !t.$('csz-an').checked, n + ' ' + t.text());
    t = await seite(stand({ lauf: vorgang() })); t.stand = '401'; await t.takt();
    check('Anmeldung abgelaufen: wird gesagt, kein ewiges Weiterfragen', /Anmeldung ist abgelaufen/.test(t.text()) && !t.wecker.length, t.text());

    const weit = (x) => vorgang(Object.assign({ prozent: 37, schritt_nr: 2, schritte: 6, dauer_s: 192, paket: { name: 'numpy', bau: true, nr: 65, von: 171 } }, x || {}));
    t = await seite(stand({ lauf: weit() }));
    const balken = () => t.$('csz-result').querySelector('[role=progressbar]');
    check('Balken zeigt den Anteil des Servers', !!balken() && balken().style.display !== 'none' && balken().firstChild.style.width === '37%' && balken().getAttribute('aria-valuenow') === '37', balken() && balken().outerHTML);
    check('Schritt, Paket und was gerade lange dauert', /Schritt 2 von 6 · Paket 65 von 171 · numpy wird gebaut/.test(t.text()), t.text());
    check('Laufzeit und wie lange es meist dauert', /Läuft seit 3:12 min/.test(t.text()) && /5 bis 20 Minuten/.test(t.text()) && /geschlossen werden/.test(t.text()), t.text());
    const kreis = t.$('csz-result').querySelector('.jv-pkg-spin');
    t.stand = stand({ lauf: weit({ prozent: 60, dauer_s: 245, paket: { name: '<b>x</b>', bau: false, nr: 120, von: 171 } }) }); await t.takt();
    check('naechster Stand: Balken waechst, der Kreis faengt nicht neu an', balken().firstChild.style.width === '60%' && t.$('csz-result').querySelector('.jv-pkg-spin') === kreis && /4:05/.test(t.text()), t.text());
    check('Paketnamen sind Text, kein Markup', !t.$('csz-result').querySelector('b') && t.text().indexOf('<b>x</b>') > 0);
    t.stand = stand({ lauf: weit({ schritt: 'zurueck', prozent: null, schritt_nr: 0, paket: null }) }); await t.takt();
    check('Ruecknahme: kein Balken, kein Schrittzaehler', balken().style.display === 'none' && !/Schritt \d/.test(t.text()) && /vorige Zustand wird/.test(t.text()), t.text());

    console.log('4. Ende');
    check('Erfolg nennt das Beiseitegelegte, Schalter frei', /ist geschützt.*1 Datei.*backend\/boese\.py/.test(s.text()) && !s.$('csz-an').disabled && !s.wecker.length && !s.$('csz-result').querySelector('.jv-pkg-spin, [role=progressbar]'), s.text());
    s = await seite(stand({ lauf: vorgang() }));
    s.stand = stand({ lauf: vorgang({ laeuft: false, erfolg: false, fehler: 'Import-Test: kaputt' }) }); await s.takt();
    check('Fehler nennt den Grund und dass der alte Zustand gilt', /vorige Zustand gilt weiter: Import-Test: kaputt/.test(s.text()) && !s.$('csz-an').checked, s.text());
    s = await seite(stand(Object.assign({ lauf: vorgang({ laeuft: false, erfolg: false, fehler: 'alt' }) }, AN)));
    check('ein frueherer Vorgang wird beim Laden nicht gemeldet', s.text() === '', s.text());

    console.log('5. Ausschalten');
    s = await seite(stand(AN)); await s.klick();
    check('ohne Vorpruefung, mit Rueckfrage und Code', s.posts().join() === 'aus' && s.w.__fragen.length === 1, s.posts().join());
    s = await seite(stand(AN)); s.w.__confirm = false; await s.klick();
    check('abgelehnt: bleibt an', !s.posts().length && s.$('csz-an').checked);

    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    fertig();
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH:', e && e.stack || e); process.exit(2); });
