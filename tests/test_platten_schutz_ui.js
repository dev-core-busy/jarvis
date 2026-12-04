/* Waechter: Schalter "Datenplatte verschluesseln" unter KI & System – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#platten-schutz), die ECHTEN i18n.js,
 * fernzugang.js (Code-Abfrage) und platten_schutz.js in jsdom; der Server ist eine fetch-Attrappe
 * mit der Antwortform von backend/broker/datendisk.py bzw. main.py::broker_platte.
 *
 *   0. Einbindung: eigener Unter-Container, Skript-Tag, jede Ladestelle in app.js, DE/EN.
 *   1. Status je Zustand als Text; ohne Datenplatte kein Schalter.
 *   2. Warnung ohne TPM: steht VOR dem Einschalten da, mit Befehl; mit TPM nicht.
 *   3. Einschalten: pruefen, Passphrase einmal zeigen, Haekchen nur ohne TPM, dann aus dem Tresor
 *      zurueckholen; der Server bekommt den zugestimmten Weg.
 *   4. Vorgang: Balken, Restzeit, Stillstand der Dienste beendet die Beobachtung nicht.
 *   5. Ausschalten mit Passphrase und Code; Fortsetzen nach einem Abbruch.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_PLV_PRUEFLING || path.join(FE, 'js', 'platten_schutz.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['platten-schutz'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #platten-schutz fehlt in settings.html'); process.exit(2); }
const OHNE = { da: false, grund: 'keins', sicherer_start: false }, MIT = { da: true, grund: '', sicherer_start: true };
const BEFEHL = 'sudo jarvis-datendisk entsperren';
const stand = (t) => Object.assign({ ok: true, platte: true, gesperrt: false, an: false, umstellung: '', modus: '', tpm: OHNE, groesse: 1e11, lauf: null, seit: null, befehl: BEFEHL }, t || {});
const vorgang = (t) => Object.assign({ kennung: 'k1', art: 'an', laeuft: true, schritt: 'verschluesseln', erfolg: null, fehler: '', prozent: 40, rest_s: 600, still: false, warnung: '' }, t || {});
const PP = 'abcd-efgh-ABCD-EFGH-2345-6789';

async function seite(status) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], stand: status, pruef: { ok: true, moeglich: true, gruende: [], hinweise: [], modus: status.tpm && status.tpm.da ? 'tpm' : 'passphrase', tpm: status.tpm },
                vorb: { ok: true, passphrase: PP }, antwort: { ok: true, kennung: 'k1', art: 'an' }, wecker: [] };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null };
        s.aufrufe.push(a);
        if (a.methode === 'GET' && s.stand === 'weg') return Promise.reject(new Error('Verbindung abgelehnt'));
        const inhalt = a.methode === 'GET' ? s.stand : a.body.aktion === 'pruefen' ? s.pruef : a.body.aktion === 'vorbereiten' ? s.vorb : s.antwort;
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(inhalt) });
    };
    w.fetch = f; global.fetch = f;
    w.setTimeout = (fn) => { s.wecker.push(fn); return s.wecker.length; };
    w.clearTimeout = () => { s.wecker = []; };
    s.takt = async () => { const l = s.wecker; s.wecker = []; l.forEach(x => x()); await warte(); };
    w.__prompt = '12 34 56'; w.__codes = 0;
    w.prompt = () => { w.__codes++; return w.__prompt; };
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.PlattenSchutz.onShow(); await warte();
    s.$ = (id) => w.document.getElementById(id);
    s.sicht = (id) => { for (let e = s.$(id); e && e.id !== 'platten-schutz'; e = e.parentElement) if (e.style.display === 'none') return false; return true; };
    s.schalte = async () => { const cb = s.$('plv-an'); cb.checked = !cb.checked; cb.dispatchEvent(new w.Event('change', { bubbles: true })); await warte(15); };
    s.klick = async (id) => { s.$(id).click(); await warte(15); };
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST').map(a => a.body.aktion);
    s.letzter = () => s.aufrufe.filter(a => a.methode === 'POST').pop().body;
    s.text = () => s.sicht('plv-result') ? s.$('plv-result').textContent : '';
    s.status = () => s.$('plv-status').textContent;
    return s;
}

(async function () {
    console.log('0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const sub = voll.getElementById('prof-sub-platte-body'), sys = voll.getElementById('prof-sect-tuning-body');
    check('eigener Unter-Container in den System-Einstellungen', !!sub && !!sys && sys.contains(sub) && sub.contains(voll.getElementById('platten-schutz')));
    check('genau ein Skript-Tag, nach fernzugang.js', (html.match(/js\/platten_schutz\.js\?v=\d+/g) || []).length === 1
          && html.indexOf('/static/js/fernzugang.js') < html.indexOf('/static/js/platten_schutz.js'));
    const app = lies('js/app.js'), rufe = (n) => (app.match(new RegExp('window\\.' + n + '\\.onShow\\(\\)', 'g')) || []).length;
    check('app.js laedt ihn an jeder Stelle, an der es den Code-Schutz laedt', rufe('PlattenSchutz') === rufe('CodeSchutz') && rufe('PlattenSchutz') >= 2, rufe('PlattenSchutz'));
    check('der Container klappt (Eintrag in app.js)', app.indexOf("hdr: 'prof-sub-platte-hdr'") > 0);

    console.log('1. Status');
    let s = await seite(stand());
    const schl = Array.from(new Set((fs.readFileSync(MODUL, 'utf-8') + AUS.html).match(/plv\.[a-z_]+/g))), fehlt = [];
    ['en', 'de'].forEach(l => { s.w.setLang(l); schl.forEach(k => { if (s.w.t(k) === k) fehlt.push(l + ':' + k); }); });
    check('alle Texte in DE und EN', schl.length > 40 && !fehlt.length, fehlt.join(', '));
    s = await seite(stand());
    check('aus: Schalter bedienbar, Text nennt die Folge', !s.$('plv-an').checked && !s.$('plv-an').disabled && /^Nicht verschlüsselt/.test(s.status()), s.status());
    s = await seite(stand({ platte: false }));
    check('keine Datenplatte: gesagt, Schalter gesperrt, keine Warnung', /keine eigene Datenplatte/.test(s.status()) && s.$('plv-an').disabled && !s.sicht('plv-warnung'));
    s = await seite(stand({ an: true, modus: 'tpm', tpm: MIT, seit: 1.7e9 }));
    check('an mit TPM: entsperrt selbst', s.$('plv-an').checked && /entsperrt die Platte beim Start selbst/.test(s.status()), s.status());
    s = await seite(stand({ an: true, modus: 'passphrase', seit: 1.7e9 }));
    check('an ohne TPM: von Hand', /von Hand entsperrt/.test(s.status()) && !/\{datum\}/.test(s.status()), s.status());
    s = await seite({ ok: false });
    check('nicht abfragbar: eigener Text, Schalter gesperrt', /nicht abfragen/.test(s.status()) && s.$('plv-an').disabled, s.status());

    console.log('2. Warnung ohne TPM');
    s = await seite(stand());
    check('steht schon VOR dem Einschalten da, mit Folge und Befehl', s.sicht('plv-warnung') && /kein TPM/.test(s.$('plv-warnung').textContent)
          && /nach jedem Neustart aus.*per SSH/.test(s.$('plv-warnung').textContent) && s.$('plv-befehl').textContent === BEFEHL && s.$('plv-warnung').className.indexOf('warn') > 0, s.$('plv-warnung').textContent);
    check('… und kein Platzhalter bleibt stehen', !/\{marke\}/.test(s.$('plv-warnung').textContent));
    const texte = new Set(); for (const g of ['keins', 'version', 'unbrauchbar']) texte.add(s.w.PlattenSchutz.tpmWarnung({ da: false, grund: g }));
    check('jeder Grund hat einen eigenen Text', texte.size === 3);
    s = await seite(stand({ an: true, modus: 'passphrase' }));
    check('auch im eingeschalteten Zustand', s.sicht('plv-warnung'));
    s = await seite(stand({ tpm: MIT }));
    check('mit TPM keine Warnung', !s.sicht('plv-warnung'));

    console.log('3. Einschalten');
    s = await seite(stand()); s.pruef.hinweise = ['auslagerung']; await s.schalte();
    check('erst pruefen, dann Passphrase holen; noch nichts gestartet', s.posts().join() === 'pruefen,vorbereiten' && s.w.__codes === 0, s.posts().join());
    check('Passphrase sichtbar, Folge, Ablauf und Hinweis genannt', s.sicht('plv-wert') && s.$('plv-wert').textContent === PP && /alle Daten verloren/.test(s.$('plv-wofuer').textContent)
          && /Backup/.test(s.$('plv-hinweise').textContent) && /getrennt/.test(s.$('plv-hinweise').textContent) && /lagert Arbeitsspeicher/.test(s.$('plv-hinweise').textContent), s.$('plv-hinweise').textContent);
    check('ohne TPM: weiter erst nach dem Haekchen', s.sicht('plv-verstanden') && s.$('plv-weiter').disabled);
    s.$('plv-verstanden').checked = true; s.$('plv-verstanden').dispatchEvent(new s.w.Event('change')); await warte();
    check('… dann frei', !s.$('plv-weiter').disabled);
    await s.klick('plv-weiter');
    check('danach steht die Passphrase nirgends mehr', s.w.document.body.innerHTML.indexOf(PP) < 0 && !s.sicht('plv-ablegen') && s.sicht('plv-eingabe') && s.$('plv-feld').type === 'password' && s.$('plv-feld').value === '');
    await s.klick('plv-los');
    check('leeres Feld startet nichts', s.posts().length === 2 && s.w.__codes === 0);
    s.$('plv-feld').value = 'falsch'; s.antwort = { ok: false, kennwort: true, meldung: 'x' }; await s.klick('plv-los');
    check('Vertipper: gesagt, der Dialog bleibt offen', /Passphrase stimmt nicht/.test(s.text()) && s.sicht('plv-eingabe') && !s.$('plv-los').disabled, s.text());
    s.antwort = { ok: false, grund: 'falsch', error: 'Code falsch' }; s.$('plv-feld').value = PP; await s.klick('plv-los');
    check('falscher Code: gesagt, der Dialog bleibt offen', /^Nicht gestartet: ./.test(s.text()) && s.sicht('plv-eingabe'), s.text());
    s.antwort = { ok: true, kennung: 'k1', art: 'an' }; await s.klick('plv-los');
    check('gestartet mit Passphrase, Code und dem zugestimmten Weg', (b => b.aktion === 'an' && b.passphrase === PP && b.modus === 'passphrase' && b.nachweis.replace(/\s/g, '') === '123456')(s.letzter()), JSON.stringify(s.letzter()));
    check('Dialog zu, es wird beobachtet, Schalter an und gesperrt', !s.sicht('plv-eingabe') && s.$('plv-feld').value === '' && s.wecker.length === 1 && s.$('plv-an').checked && s.$('plv-an').disabled);

    s = await seite(stand({ tpm: MIT })); await s.schalte();
    check('mit TPM: kein Haekchen, gleich weiter', !s.sicht('plv-verstanden') && !s.$('plv-weiter').disabled && /nur wenn das TPM ausfällt/.test(s.$('plv-wofuer').textContent));
    await s.klick('plv-weiter'); s.$('plv-feld').value = PP; await s.klick('plv-los');
    check('… zugestimmt wird dem TPM', s.letzter().modus === 'tpm');
    s = await seite(stand()); s.pruef = { ok: true, moeglich: false, gruende: ['startvorbehalt', 'voll'], hinweise: [], modus: 'passphrase' }; await s.schalte();
    check('nicht moeglich: alle Gruende als Text, keine Passphrase, Schalter zurueck', /neue Schlüssel anlegen/.test(s.text()) && /zu wenig Platz/.test(s.text()) && s.posts().join() === 'pruefen' && !s.$('plv-an').checked && !s.$('plv-an').disabled, s.text());
    const gruende = ['keine_platte', 'schon_an', 'aufbau', 'fstab', 'startvorbehalt', 'voll'].map(g => s.w.PlattenSchutz.grundText(g));
    check('jeder Grund des Brokers hat einen Text', new Set(gruende).size === 6 && gruende.every(g => g.length > 20), gruende.join('|'));
    s = await seite(stand()); await s.schalte(); s.w.document.querySelector('#plv-ablegen .plv-abbrechen').click(); await warte();
    check('Abbrechen: nichts gestartet, Passphrase weg, Schalter zurueck', s.posts().length === 2 && !s.$('plv-an').checked && !s.$('plv-an').disabled && s.$('plv-wert').textContent === '');

    console.log('4. Vorgang');
    s = await seite(stand({ an: true, modus: 'passphrase', umstellung: 'an', lauf: vorgang() }));
    const balken = () => s.$('plv-result').querySelector('[role=progressbar]');
    check('Schritt mit drehendem Kreis, Balken, Restzeit', !!s.$('plv-result').querySelector('.jv-pkg-spin') && /wird verschlüsselt/.test(s.text()) && /40 %.*noch etwa 10 min/.test(s.text()) && balken().firstChild.style.width === '40%', s.text());
    check('laufend ist nicht unterbrochen', !s.sicht('plv-fortsetzen') && /läuft eine Umstellung/.test(s.status()));
    const schritte = ['pakete', 'probe', 'anhalten', 'verschluesseln', 'entschluesseln', 'umstellen', 'abschluss', ''];
    check('jeder Schritt des Brokers hat einen eigenen Text', new Set(schritte.map(x => s.w.PlattenSchutz.schrittText({ schritt: x }))).size === schritte.length);
    const kreis = s.$('plv-result').querySelector('.jv-pkg-spin');
    s.stand = 'weg'; await s.takt();
    check('Dienste stehen still: die Anzeige bleibt, gefragt wird weiter', /wird verschlüsselt/.test(s.text()) && s.wecker.length === 1 && s.$('plv-result').querySelector('.jv-pkg-spin') === kreis, s.text());
    s.stand = stand({ an: true, modus: 'passphrase', lauf: vorgang({ laeuft: false, erfolg: true, schritt: '' }) }); await s.takt();
    check('Ende: gemeldet mit dem Rat zu alten Backups', /ist verschlüsselt.*Backups und Snapshots/.test(s.text()) && !s.wecker.length && !s.$('plv-an').disabled, s.text());
    s = await seite(stand({ an: true, lauf: vorgang() })); s.stand = stand({ an: true, modus: 'passphrase', lauf: vorgang({ laeuft: false, erfolg: true, warnung: 'tpm' }) }); await s.takt();
    check('TPM liess sich nicht verbinden: als Warnung, nicht als Erfolg', /TPM ließ sich aber nicht verbinden/.test(s.text()) && s.$('plv-result').className.indexOf('fehler') > 0, s.text());
    s = await seite(stand({ lauf: vorgang() })); s.stand = stand({ lauf: vorgang({ laeuft: false, erfolg: false, fehler: 'Probe kaputt' }) }); await s.takt();
    check('gescheitert: mit Grund', /Nicht beendet: Probe kaputt/.test(s.text()) && !s.$('plv-an').checked, s.text());
    s = await seite(stand({ lauf: vorgang({ laeuft: false, erfolg: false, fehler: 'alt' }) }));
    check('ein frueherer Vorgang wird beim Laden nicht gemeldet', s.text() === '', s.text());

    console.log('5. Ausschalten und Fortsetzen');
    s = await seite(stand({ an: true, modus: 'tpm', tpm: MIT })); await s.schalte();
    check('Ausschalten fragt nach der Passphrase und nennt die Folge', s.sicht('plv-eingabe') && /lesbar auf der Platte/.test(s.$('plv-frage').textContent) && /ausschalten/.test(s.$('plv-los').textContent) && !s.posts().length);
    s.$('plv-feld').value = PP; s.w.__prompt = null; await s.klick('plv-los');
    check('Code abgebrochen: nichts gestartet', !s.posts().length && s.w.__codes === 1);
    s.w.__prompt = '123456'; s.antwort = { ok: true, kennung: 'k2', art: 'aus' }; await s.klick('plv-los');
    check('mit Passphrase und Code', s.letzter().aktion === 'aus' && s.letzter().passphrase === PP && s.letzter().nachweis === '123456' && !s.$('plv-an').checked && s.$('plv-an').disabled);
    for (const [u, an] of [['an', true], ['aus', false]]) {
        s = await seite(stand({ an, umstellung: u, modus: 'passphrase' }));
        check(`Umstellung "${u}" unterbrochen: gesagt, Fortsetzen angeboten, Schalter gesperrt`, /unterbrochen/.test(s.status()) && s.sicht('plv-fortsetzen') && s.$('plv-an').disabled, s.status());
    }
    const n = await seite(stand({ an: true, umstellung: 'an', neustart: true, modus: 'passphrase' }));
    check('abgeschossen: Neustart statt Fortsetzen', /jarvis-datendisk neustart/.test(n.status()) && !n.sicht('plv-fortsetzen') && n.$('plv-an').disabled, n.status());
    await s.klick('plv-fortsetzen'); s.$('plv-feld').value = PP; s.antwort = { ok: true, kennung: 'k3', art: 'aus' }; await s.klick('plv-los');
    check('Fortsetzen nur mit Passphrase, ohne Code', s.letzter().aktion === 'fortsetzen' && s.w.__codes === 0 && s.wecker.length === 1);

    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    fertig();
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH:', e && e.stack || e); process.exit(2); });
