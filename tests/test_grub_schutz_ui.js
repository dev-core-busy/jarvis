/* Waechter: Gruppe "Startschutz (GRUB)" unter KI & System – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#grub-schutz), die ECHTEN icons.js,
 * i18n.js, fernzugang.js (Code-Abfrage) und grub_schutz.js in jsdom; der Server ist eine
 * fetch-Attrappe mit der Antwortform von backend/broker/grub.py bzw. main.py::broker_grub.
 *
 *   0. Einbindung: im Container "Paket-Updates und Integritaet", Skript-Tag, JEDE Stelle
 *      in app.js, die den Ausgangsfilter laedt, laedt auch den Startschutz; Texte DE/EN.
 *   1. Status je Zustand als TEXT, Schalter und Knopf dazu passend.
 *   2. Einschalten: Rueckfrage + Code; abgelehnt/abgebrochen -> kein Aufruf, Schalter
 *      steht wieder wie vorher. Sonst ein POST ohne Kennwort; die Antwort zeigt es EINMAL.
 *   3. Das Kennwort verschwindet aus dem Dokument (ausblenden, naechster Vorgang), steht
 *      nie in localStorage/Adresse und bleibt bei Sprachwechsel und Neuladen des Status.
 *   4. Kopieren mit und ohne Zwischenablage-Recht.
 *   5. Neues Kennwort / Ausschalten; Fehler im Klartext am Schalter; drehender Kreis.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_GRUBUI_PRUEFLING || path.join(FE, 'js', 'grub_schutz.js');
let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
const lies = (rel) => fs.readFileSync(path.join(FE, rel), 'utf-8');
const warte = (ms) => new Promise(r => setTimeout(r, ms || 5));
const html = lies('settings.html');
const AUS = ausschnitt(html, ['grub-schutz'], {});
if (AUS.fehlend.length) { console.log('ABBRUCH: #grub-schutz fehlt in settings.html'); process.exit(2); }
const PW = 'Ab3dEf7hKm9pQr5tVwX2';
const stand = (t) => Object.assign({ ok: true, verfuegbar: true, eingerichtet: false, geschuetzt: false, hinweise: [], seit: null, benutzer: 'grubadmin' }, t || {});
const AN = { eingerichtet: true, geschuetzt: true, seit: 1796200000 };

async function seite(status, antwort) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
    w.eval(lies('js/icons.js')); w.eval(lies('js/i18n.js'));
    await warte();
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const s = { w, aufrufe: [], stand: status, antwort: antwort || { ok: true, benutzer: 'grubadmin', kennwort: PW }, halten: null };
    const f = function (url, opt) {
        const a = { url: String(url), methode: (opt && opt.method) || 'GET', body: opt && opt.body ? JSON.parse(opt.body) : null };
        s.aufrufe.push(a);
        const inhalt = a.methode === 'GET' ? s.stand : s.antwort;
        const r = { ok: true, json: () => Promise.resolve(inhalt) };
        return a.methode === 'POST' && s.halten ? new Promise(x => { s.halten.los = () => x(r); }) : Promise.resolve(r);
    };
    w.fetch = f; global.fetch = f;
    w.__confirm = true; w.__prompt = '12 34 56'; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.prompt = () => w.__prompt;
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.GrubSchutz.onShow(); await warte();
    s.el = (id) => w.document.getElementById(id);
    s.text = (id) => s.el(id).textContent.replace(/\s+/g, ' ').trim();
    s.posts = () => s.aufrufe.filter(a => a.methode === 'POST');
    s.sichtbar = (id) => s.el(id).style.display !== 'none';
    s.schalte = async (an) => { const c = s.el('gs-an'); c.checked = an; c.dispatchEvent(new w.Event('change')); await warte(15); };
    s.klick = async (id) => { s.el(id).click(); await warte(15); };
    return s;
}

(async function () {
    console.log('── 0. Einbindung');
    const voll = new JSDOM(html).window.document;
    const g = voll.getElementById('grub-schutz');
    // Seit 2026-12-02 eigener Unter-Container in den System-Einstellungen
    // (vorher neben AIDE in "Paket-Updates und Integritaet").
    const sub = voll.getElementById('prof-sub-grub-body'), sys = voll.getElementById('prof-sect-tuning-body');
    check('steht im Unter-Container "Startschutz (GRUB)" der System-Einstellungen',
          !!g && !!sub && !!sys && g.parentElement === sub && sys.contains(sub));
    check('und nicht mehr im Container Paket-Updates', !!g && !voll.getElementById('prof-sect-pakete-body').contains(g));
    check('genau ein Skript-Tag, nach fernzugang.js', (html.match(/grub_schutz\.js\?v=\d+/g) || []).length === 1
          && html.indexOf('/static/js/fernzugang.js') < html.indexOf('/static/js/grub_schutz.js'));
    const rufe = (name) => {
        const zeilen = [];
        (function geh(n) {
            if (!n || typeof n.type !== 'string') return;
            if (n.type === 'CallExpression' && n.callee.type === 'MemberExpression' && n.callee.property.name === 'onShow'
                && n.callee.object.type === 'MemberExpression' && n.callee.object.property.name === name) zeilen.push(n.start);
            for (const k of Object.keys(n)) { const v = n[k]; if (Array.isArray(v)) v.forEach(geh); else if (v && typeof v === 'object') geh(v); }
        })(acorn.parse(lies('js/app.js'), { ecmaVersion: 'latest', sourceType: 'script' }));
        return zeilen.length;
    };
    check('app.js laedt ihn an jeder Stelle, an der es den Ausgangsfilter laedt', rufe('GrubSchutz') === rufe('Ausgangsfilter') && rufe('GrubSchutz') >= 2, rufe('GrubSchutz'));
    const schluessel = new Set([...fs.readFileSync(MODUL, 'utf-8').matchAll(/T\('(gs\.[a-z_]+)'/g), ...html.matchAll(/data-i18n="(gs\.[a-z_]+)"/g)].map(m => m[1]));
    const i18n = lies('js/i18n.js');
    const fehlt = [...schluessel].filter(k => i18n.split("'" + k + "'").length - 1 < 2);
    check('alle Texte in DE und EN', schluessel.size > 20 && fehlt.length === 0, schluessel.size + ' ' + fehlt.join(', '));

    // .sec-ssh-result traegt pre-wrap (fuer mehrzeilige Meldungen); geerbt machte es die
    // Einrueckung dieses Markups als grosse Luecken sichtbar (2026-12-02 am Bild gesehen)
    check('Kennwort-Kasten hebt das geerbte pre-wrap auf', voll.getElementById('gs-kennwort').style.whiteSpace === 'normal');

    console.log('── 1. Status');
    for (const [name, st, muster, an, gesperrt, knopf] of [
        ['aus', stand(), /Nicht geschützt/, false, false, false],
        ['geschuetzt', stand(AN), /Geschützt seit .*\d{4}.*ohne Abfrage/, true, false, true],
        ['eingerichtet, unwirksam', stand({ eingerichtet: true, hinweise: ['kein Kennwort in grub.cfg'] }), /nicht wirksam: kein Kennwort in grub\.cfg/, true, false, true],
        ['kein GRUB', stand({ verfuegbar: false }), /kein GRUB-Startmenü/, false, true, false],
        ['nicht abfragbar', { ok: false }, /ließ sich nicht abfragen/, false, true, false]]) {
        const s = await seite(st);
        check(name, muster.test(s.text('gs-status')) && s.el('gs-an').checked === an && s.el('gs-an').disabled === gesperrt && s.sichtbar('gs-neu') === knopf,
              [s.text('gs-status'), s.el('gs-an').checked, s.el('gs-an').disabled, s.sichtbar('gs-neu')].join(' | '));
        s.w.close();
    }

    console.log('── 2. Einschalten');
    let s = await seite(stand());
    check('kein Eingabefeld fuer ein Kennwort', s.w.document.querySelectorAll('#grub-schutz input:not([type=checkbox]), #grub-schutz textarea').length === 0);
    s.w.__confirm = false; await s.schalte(true);
    check('Rueckfrage abgelehnt: kein Aufruf, Schalter zurueck', s.posts().length === 0 && s.el('gs-an').checked === false);
    s.w.__confirm = true; s.w.__prompt = null; await s.schalte(true);
    check('Code abgebrochen: kein Aufruf, Schalter zurueck', s.posts().length === 0 && s.el('gs-an').checked === false);
    s.w.__prompt = '12 34 56'; s.stand = stand(AN); await s.schalte(true);
    check('ein POST: nur Aktion und Code', JSON.stringify(s.posts().map(a => a.body)) === JSON.stringify([{ aktion: 'setzen', nachweis: '123456' }]), JSON.stringify(s.posts()));
    check('Kennwort und Benutzer werden angezeigt', s.sichtbar('gs-kennwort') && s.text('gs-kw-wert') === PW && s.text('gs-kw-benutzer') === 'grubadmin');
    check('mit dem Hinweis "nur dieses eine Mal"', /nur dieses eine Mal/.test(s.text('gs-kennwort')) && /Tresor/.test(s.text('gs-kennwort')));
    check('Status und Schalter danach: geschuetzt', s.el('gs-an').checked && /Geschützt seit/.test(s.text('gs-status')) && s.el('gs-an').disabled === false);

    console.log('── 3. Lebensdauer des Kennworts');
    const irgendwo = () => s.w.document.documentElement.outerHTML + JSON.stringify(Object.entries(s.w.localStorage)) + JSON.stringify(Object.entries(s.w.sessionStorage)) + s.w.location.href
        + s.aufrufe.map(a => a.url).join();
    check('nur im Dokument, nicht in Speicher oder Adresse', irgendwo().split(PW).length - 1 === 1, irgendwo().split(PW).length - 1);
    s.w._lang = 'en'; s.w.dispatchEvent(new s.w.Event('jarvis-lang-changed')); await warte();
    await s.w.GrubSchutz.laden(); await warte();
    check('bleibt bei Sprachwechsel und neuem Status stehen', s.sichtbar('gs-kennwort') && s.text('gs-kw-wert') === PW);
    await s.klick('gs-fertig');
    check('ausblenden entfernt es aus dem Dokument', !s.sichtbar('gs-kennwort') && irgendwo().indexOf(PW) < 0);
    s.w.close();

    console.log('── 4. Kopieren');
    s = await seite(stand());
    await s.schalte(true);
    let kopiert = null;
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: { writeText: (t) => { kopiert = t; return Promise.resolve(); } } });
    Object.defineProperty(global, 'navigator', { configurable: true, value: s.w.navigator });
    await s.klick('gs-kopieren');
    check('kopiert genau das Kennwort', kopiert === PW && s.text('gs-kopieren') === 'Kopiert', kopiert);
    Object.defineProperty(s.w.navigator, 'clipboard', { configurable: true, value: { writeText: () => Promise.reject(new Error('nein')) } });
    await s.klick('gs-kopieren');
    check('ohne Recht: markiert und sagt, wie es weitergeht', s.w.getSelection().toString() === PW && /Strg\+C/.test(s.text('gs-kopieren')), s.text('gs-kopieren'));
    s.w.close();

    console.log('── 5. Neu, Aus, Fehler');
    s = await seite(stand(AN));
    await s.klick('gs-neu');
    check('Neues Kennwort: eigene Rueckfrage, setzen', /bisherige gilt danach nicht mehr/.test(s.w.__fragen[0]) && s.posts()[0].body.aktion === 'setzen' && s.text('gs-kw-wert') === PW);
    s.antwort = { ok: true, meldung: 'weg' }; s.stand = stand(); await s.schalte(false);
    check('Ausschalten: Warnung, entfernen, Kennwort weg', /ohne Anmeldung übernehmen/.test(s.w.__fragen[1]) && s.posts()[1].body.aktion === 'entfernen'
          && !s.sichtbar('gs-kennwort') && s.text('gs-kw-wert') === '' && /Startschutz ist entfernt/.test(s.text('gs-result')), s.text('gs-result'));
    s.w.close();
    s = await seite(stand(), { ok: false, grund: 'nachweis_falsch' });
    await s.schalte(true);
    check('falscher Code: Klartext, Schalter zurueck, kein Kennwort', /Freigabe-Code ist falsch/.test(s.text('gs-result')) && !s.el('gs-an').checked && !s.sichtbar('gs-kennwort'), s.text('gs-result'));
    s.antwort = { ok: false, meldung: '10_linux sieht anders aus' }; await s.schalte(true);
    check('Grund des Servers am Schalter', /Fehlgeschlagen: 10_linux sieht anders aus/.test(s.text('gs-result')), s.text('gs-result'));
    s.halten = {}; s.antwort = { ok: true, benutzer: 'grubadmin', kennwort: PW }; await s.schalte(true);
    check('waehrenddessen: drehender Kreis, Schalter gesperrt', !!s.w.document.querySelector('#gs-result .jv-pkg-spin') && s.el('gs-an').disabled);
    s.halten.los(); await warte(15);
    check('danach frei', s.el('gs-an').disabled === false && !s.w.document.querySelector('#gs-result .jv-pkg-spin'));
    s.w.close();

    fertig();
    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    process.exit(fail ? 1 : 0);
})();
