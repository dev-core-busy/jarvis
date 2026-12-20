/* Waechter: Denktiefe im Chat (denktiefe_chat.js + Anbindung in chat.js),
 * am ECHTEN Code in jsdom mit dem ECHTEN i18n.js.
 *
 *  [1] Markup: Pulldown steht in der Kontextzeile direkt hinter dem
 *      Anonymisieren-Schalter; Modul vor chat.js eingebunden; Abschnitt im
 *      Einstellungsdialog.
 *  [2] Aufloesung: ohne alles Auto; Vorgabe des Benutzers gilt, solange der
 *      Chat nicht verstellt ist; Wahl je Chat; ausdrueckliches "Auto" im Chat
 *      schlaegt eine Vorgabe "Hoch"; Auto = KEIN Feld im Auftrag.
 *  [3] Speichern: Wahl geht als PUT an GENAU die Sitzung; sensibler Chat
 *      schickt nichts und behaelt die Wahl im Tab.
 *  [4] chat.js: _auswahlMitgeben haengt die Stufe an (AUSGEFUEHRT, nicht
 *      gelesen); _restoreHistory reicht die Sitzung weiter, und zwar VOR dem
 *      fruehen Ausstieg fuer leere Chats.
 *  [4b] Wettlauf beim Chatwechsel (Befund 10): _restoreHistory AUSGEFUEHRT,
 *      A antwortet nach B – B behaelt Denktiefe, Auswahl und Transkript.
 *  [5] i18n: jeder dt.-Schluessel in DE und EN.
 *
 *   node tests/test_denktiefe_chat_ui.js
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
require('./lib/bilanz')();

let ok = 0, fail = 0, _bilanz = false;
function check(name, cond, detail) {
    if (cond) { ok++; console.log('  OK   ' + name); }
    else { fail++; console.log('  FAIL ' + name + (detail !== undefined ? ' – ' + detail : '')); }
}
function section(t) { console.log('\n── ' + t); }
function bilanz() { _bilanz = true; console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL'); }
function abbruch(grund) {
    _bilanz = true;
    console.log('\nABBRUCH (konnte nicht laufen): ' + grund);
    process.exit(2);
}
process.on('exit', function (code) {
    if (!_bilanz) {
        console.log('\nABBRUCH ohne Bilanz – ' + ok + ' OK, ' + fail + ' FAIL');
        if (code === 0) process.exitCode = 1;
    }
});

function lies(p) { return fs.readFileSync(path.join(ROOT, p), 'utf8'); }
const I18N = lies('frontend/js/i18n.js');
const MODUL = lies('frontend/js/denktiefe_chat.js');
const CHATJS = lies('frontend/js/chat.js');
const CHATHTML = lies('frontend/chat.html');

function warte(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }

function seite(body, antworten) {
    const dom = new JSDOM('<!doctype html><html><body>' + body + '</body></html>',
                          { runScripts: 'outside-only', url: 'https://beispiel.de/chat' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_lang', 'de');
    w.eval(I18N);
    w._lang = 'de';
    w.__abrufe = [];
    w.fetch = function (url, opt) {
        w.__abrufe.push({ url: url, opt: opt || {} });
        const pfad = String(url).split('?')[0];
        const a = (antworten || {})[pfad + ' ' + ((opt && opt.method) || 'GET')];
        const b = a === undefined ? { ok: true } : a;
        return Promise.resolve({ ok: b.__http === undefined ? true : b.__http, status: b.__status || 200,
            json: function () { return Promise.resolve(b); } });
    };
    global.fetch = w.fetch;
    return w;
}

// Funktion aus chat.js per Syntaxbaum schneiden (Name exakt, nie Teilstring).
let BAUM = null;
try { BAUM = acorn.parse(CHATJS, { ecmaVersion: 'latest', sourceType: 'script' }); }
catch (e) { abbruch('chat.js nicht parsebar: ' + e.message); }
function funktion(name) {
    let treffer = null;
    (function lauf(n) {
        if (!n || typeof n !== 'object' || treffer) return;
        if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) { treffer = n; return; }
        for (const k in n) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach(lauf);
            else if (v && typeof v.type === 'string') lauf(v);
        }
    })(BAUM);
    return treffer;
}
function aufrufe(knoten, objekt, methode) {
    const raus = [];
    (function lauf(n) {
        if (!n || typeof n !== 'object') return;
        if (n.type === 'CallExpression' && n.callee.type === 'MemberExpression'
            && !n.callee.computed && n.callee.property.name === methode) {
            const o = n.callee.object;
            const name = o.type === 'MemberExpression' ? o.property.name : (o.name || '');
            if (name === objekt) raus.push(n);
        }
        for (const k in n) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach(lauf);
            else if (v && typeof v.type === 'string') lauf(v);
        }
    })(knoten);
    return raus;
}

async function main() {
    // ── [1] Markup ───────────────────────────────────────────────────────
    section('[1] Markup und Einbindung');
    const vorlage = new JSDOM(CHATHTML).window.document;
    const sel0 = vorlage.getElementById('dt-wahl');
    if (!sel0) abbruch('#dt-wahl fehlt in chat.html');
    const box0 = vorlage.getElementById('dt-wahl-box');
    check('Pulldown ist ein <select> in einer <label>-Zeile', sel0.tagName === 'SELECT' && box0 && box0.tagName === 'LABEL'
          && box0.contains(sel0));
    check('steht in der Kontextzeile ueber der Eingabe', !!(box0 && box0.closest('#ctx-indicator')));
    const anon0 = vorlage.getElementById('anon-schalter');
    check('steht DIREKT hinter dem Anonymisieren-Schalter',
          anon0 && box0 && anon0.nextElementSibling === box0,
          anon0 && anon0.nextElementSibling ? anon0.nextElementSibling.id : 'kein Nachbar');
    check('Beschriftung ueber i18n (dt.label)',
          !!(box0 && box0.querySelector('[data-i18n="dt.label"]')));
    const iModul = CHATHTML.indexOf('/static/js/denktiefe_chat.js?v=');
    const iChat = CHATHTML.indexOf('/static/js/chat.js?v=');
    check('Modul eingebunden (mit Cache-Buster) und VOR chat.js', iModul > 0 && iChat > iModul,
          iModul + ' / ' + iChat);
    const sect = vorlage.querySelector('#chat-settings-modal .chs-sect[data-chs="denktiefe"]');
    check('Einstellungsdialog hat den Abschnitt Denktiefe mit eigenem Feld',
          !!(sect && sect.querySelector('#chs-dt') && sect.querySelector('[data-i18n="dt.heading"]')));

    const zeile = box0.outerHTML;

    // ── [2] Aufloesung ───────────────────────────────────────────────────
    section('[2] Aufloesung');
    async function chat(vorgabe, sid, sens) {
        const w = seite(zeile, { '/api/chat/denktiefe GET': { ok: true, wert: vorgabe } });
        w.eval(MODUL);
        const umg = { sid: sid, sens: sens || {} };
        await w.JarvisDenktiefe.init({ token: function () { return 'tok'; },
            aktiveSid: function () { return umg.sid; },
            sensibel: function (s) { return !!umg.sens[s]; } });
        return { w: w, umg: umg, sel: w.document.getElementById('dt-wahl'), D: w.JarvisDenktiefe };
    }
    let c = await chat('', 'c1');
    check('Positivkontrolle: Vorgabe abgefragt',
          c.w.__abrufe.some(function (a) { return a.url === '/api/chat/denktiefe'; }));
    const werte = Array.from(c.sel.options).map(function (o) { return o.value; });
    check('sechs Stufen in fester Folge (Auto zuerst)',
          JSON.stringify(werte) === JSON.stringify(['', 'off', 'low', 'medium', 'high', 'max']), JSON.stringify(werte));
    check('Optionen tragen Text (nicht den Schluessel)',
          Array.from(c.sel.options).every(function (o) { return o.textContent && o.textContent.indexOf('dt.') !== 0; }),
          Array.from(c.sel.options).map(function (o) { return o.textContent; }).join('|'));
    check('ohne Vorgabe: Auto angezeigt', c.sel.value === '' && c.D.wert() === '');
    let m = c.D.auftrag({ type: 'task' });
    check('Auto: KEIN reasoning_effort im Auftrag', !('reasoning_effort' in m), JSON.stringify(m));

    c = await chat('high', 'c1');
    c.D.sitzung('c1', { denktiefe: '', denktiefe_set: false });
    check('Vorgabe "high" gilt im unverstellten Chat', c.D.wert() === 'high' && c.sel.value === 'high');
    m = c.D.auftrag({ type: 'task' });
    check('... und geht als reasoning_effort mit', m.reasoning_effort === 'high', JSON.stringify(m));
    check('Tooltip nennt die Herkunft (Vorgabe)', /Vorgabe/.test(c.sel.title), c.sel.title);

    c.sel.value = 'low'; c.sel.dispatchEvent(new c.w.Event('change'));
    check('Wahl "low" gilt fuer diesen Chat', c.D.wert() === 'low');
    check('Tooltip nennt "dieses Chats"', /dieses Chats/.test(c.sel.title), c.sel.title);
    c.umg.sid = 'c2'; c.D.sitzung('c2', { denktiefe: '', denktiefe_set: false });
    check('anderer Chat: wieder die Vorgabe', c.D.wert() === 'high' && c.sel.value === 'high');
    c.umg.sid = 'c1'; c.D.sitzung('c1', { denktiefe: 'low', denktiefe_set: true });
    check('zurueck: gespeicherte Wahl des ersten Chats', c.D.wert() === 'low' && c.sel.value === 'low');

    c.umg.sid = 'c3'; c.D.sitzung('c3', { denktiefe: '', denktiefe_set: true });
    check('⚠ ausdrueckliches "Auto" im Chat schlaegt die Vorgabe "high"', c.D.wert() === '' && c.sel.value === '');
    m = c.D.auftrag({ type: 'task' });
    check('⚠ ... und schickt dann KEIN Feld', !('reasoning_effort' in m), JSON.stringify(m));

    c.D.vorgabeSetzen('max');
    c.umg.sid = 'c2'; c.D.zeigen();
    check('neue Vorgabe greift sofort im unverstellten Chat', c.D.wert() === 'max' && c.sel.value === 'max');
    c.D.vorgabeSetzen('quatsch');
    check('ungueltige Vorgabe -> Auto (kein Wurf)', c.D.wert() === '');

    // Serverwert, der keine Stufe ist, darf den Pulldown nicht verstellen.
    c = await chat('ganz-tief', 'c1');
    check('unbekannte Vorgabe vom Server -> Auto', c.D.wert() === '');

    // ── [3] Speichern ────────────────────────────────────────────────────
    section('[3] Speichern je Chat');
    c = await chat('', 'abc123');
    c.D.sitzung('abc123', { denktiefe: '', denktiefe_set: false });
    c.w.__abrufe.length = 0;
    c.sel.value = 'medium'; c.sel.dispatchEvent(new c.w.Event('change'));
    await warte(5);
    const put = c.w.__abrufe.filter(function (a) { return a.opt.method === 'PUT'; });
    check('genau EIN PUT', put.length === 1, JSON.stringify(c.w.__abrufe.map(function (a) { return a.url; })));
    check('an GENAU diese Sitzung', put[0] && put[0].url === '/api/chat/sessions/abc123/denktiefe',
          put[0] && put[0].url);
    let rumpf = null; try { rumpf = JSON.parse(put[0].opt.body); } catch (e) { rumpf = null; }
    check('Rumpf ist {wert}', rumpf && rumpf.wert === 'medium' && Object.keys(rumpf).length === 1,
          put[0] && put[0].opt.body);
    check('mit Anmeldung', put[0] && /Bearer tok/.test(put[0].opt.headers.Authorization || ''));

    c = await chat('high', 'sens-1', { 'sens-1': true });
    c.D.sitzung('sens-1', null);
    c.w.__abrufe.length = 0;
    c.sel.value = 'off'; c.sel.dispatchEvent(new c.w.Event('change'));
    await warte(5);
    check('sensibler Chat: KEIN Abruf an den Server', c.w.__abrufe.length === 0,
          JSON.stringify(c.w.__abrufe.map(function (a) { return a.url; })));
    c.D.sitzung('sens-1', null);
    check('sensibler Chat: Wahl bleibt im Tab (auch nach Neuzeichnen)', c.D.wert() === 'off');

    c = await chat('', null);
    c.sel.value = 'high'; c.sel.dispatchEvent(new c.w.Event('change'));
    check('Wahl vor der ersten Sitzung gilt vorlaeufig', c.D.wert() === 'high');
    c.umg.sid = 'neu1'; c.w.__abrufe.length = 0;
    c.D.sitzung('neu1', { denktiefe: '', denktiefe_set: false });
    await warte(5);
    check('... und wird der ersten Sitzung zugeschlagen und gespeichert',
          c.D.wert() === 'high' && c.w.__abrufe.some(function (a) { return a.url === '/api/chat/sessions/neu1/denktiefe'; }));

    // ── [3b] Speichern scheitert ─────────────────────────────────────────
    // Vorfall ECHT 2026-12-13: Seite mit neuem Stand, Backend noch alt – das
    // PUT lief ins 404, gemeldet nur in der Konsole, und der naechste Wechsel
    // holte "nicht gesetzt" vom Server: die Wahl sprang still auf die Vorgabe.
    section('[3b] Speichern scheitert: Wahl bleibt, wird gezeigt und nachgespeichert');
    const PUT_A = '/api/chat/sessions/cA/denktiefe PUT';
    const antw = { '/api/chat/denktiefe GET': { ok: true, wert: 'low' } };
    antw[PUT_A] = { __http: false, __status: 404, detail: 'Not Found' };
    const wf = seite(zeile + '<div id="dummy"></div>', antw);
    wf.eval(MODUL);
    const umgF = { sid: 'cA' };
    const hinweise = [];
    await wf.JarvisDenktiefe.init({ token: function () { return 'tok'; },
        aktiveSid: function () { return umgF.sid; }, sensibel: function () { return false; },
        hinweis: function (t) { hinweise.push(t); } });
    const DF = wf.JarvisDenktiefe;
    const selF = wf.document.getElementById('dt-wahl');
    const boxF = wf.document.getElementById('dt-wahl-box');
    const hwF = wf.document.getElementById('dt-wahl-hinweis');
    check('Positivkontrolle: Hinweis-Element steht in der Zeile (chat.html)', !!hwF && boxF.contains(hwF));
    check('Positivkontrolle: Hinweis ist im Ruhezustand verborgen', !!hwF && hwF.hidden === true);
    DF.sitzung('cA', { denktiefe: '', denktiefe_set: false });
    selF.value = 'high'; selF.dispatchEvent(new wf.Event('change'));
    await warte(10);
    check('PUT wurde versucht', wf.__abrufe.some(function (a) { return a.url === '/api/chat/sessions/cA/denktiefe'; }));
    check('fehlgeschlagen: Wahl gilt als offen', DF.offen('cA') === true);
    check('fehlgeschlagen: Zeile sagt „nicht gespeichert“ (Text, nicht nur Farbe)',
          !!hwF && hwF.hidden === false && boxF.classList.contains('ist-ungespeichert'),
          'hidden=' + (hwF && hwF.hidden) + ' klasse=' + boxF.className);
    check('fehlgeschlagen: Meldung an die Oberflaeche (hinweis)', hinweise.length === 1, hinweise.length);
    umgF.sid = 'cB'; DF.sitzung('cB', { denktiefe: '', denktiefe_set: false });
    check('anderer Chat zeigt die Vorgabe, ohne Hinweis',
          selF.value === 'low' && hwF.hidden === true, selF.value + ' / ' + hwF.hidden);
    // Rueckweg: Server meldet "nicht gesetzt" – das darf die offene Wahl NICHT loeschen.
    antw[PUT_A] = { ok: true, wert: 'high' };
    wf.__abrufe.length = 0;
    umgF.sid = 'cA'; DF.sitzung('cA', { denktiefe: '', denktiefe_set: false });
    check('⚠ zurueck in A: Wahl "Hoch" bleibt trotz Serverstand "nicht gesetzt"',
          DF.wert() === 'high' && selF.value === 'high', DF.wert() + ' / ' + selF.value);
    m = DF.auftrag({ type: 'task' });
    check('⚠ ... und geht weiter als reasoning_effort mit', m.reasoning_effort === 'high', JSON.stringify(m));
    await warte(10);
    check('beim Rueckwechsel nachgespeichert', wf.__abrufe.some(function (a) {
        return a.url === '/api/chat/sessions/cA/denktiefe' && a.opt.method === 'PUT'; }));
    check('nach Bestaetigung: nichts mehr offen, Hinweis weg',
          DF.offen('cA') === false && hwF.hidden === true && !boxF.classList.contains('ist-ungespeichert'));
    DF.sitzung('cA', { denktiefe: 'high', denktiefe_set: true });
    check('danach gilt wieder der Serverstand', DF.wert() === 'high');

    // Reihenfolge: zwei schnelle Wahlen – es geht immer nur EIN PUT je Chat
    // gleichzeitig, und der letzte Wunsch kommt als letzter an.
    let loesen = [];
    const wr = seite(zeile, { '/api/chat/denktiefe GET': { ok: true, wert: '' } });
    wr.eval(MODUL);
    const reihe = [];
    wr.fetch = function (url, opt) {
        if (!opt || opt.method !== 'PUT') return Promise.resolve({ ok: true, status: 200,
            json: function () { return Promise.resolve({ ok: true, wert: '' }); } });
        reihe.push(JSON.parse(opt.body).wert);
        return new Promise(function (r) { loesen.push(function () {
            r({ ok: true, status: 200, json: function () { return Promise.resolve({ ok: true }); } }); }); });
    };
    global.fetch = wr.fetch;
    await wr.JarvisDenktiefe.init({ token: function () { return 't'; }, aktiveSid: function () { return 'cR'; },
        sensibel: function () { return false; } });
    wr.JarvisDenktiefe.sitzung('cR', { denktiefe: '', denktiefe_set: false });
    const selR = wr.document.getElementById('dt-wahl');
    selR.value = 'high'; selR.dispatchEvent(new wr.Event('change'));
    await warte(10);
    check('Positivkontrolle: erstes PUT ist unterwegs', reihe.length === 1 && loesen.length === 1,
          JSON.stringify(reihe));
    selR.value = 'max'; selR.dispatchEvent(new wr.Event('change'));
    await warte(10);
    check('zweite Wahl waehrend das erste PUT laeuft: KEIN zweites gleichzeitig', reihe.length === 1,
          JSON.stringify(reihe));
    if (loesen.length) loesen.shift()();
    await warte(10);
    check('... der zweite folgt erst danach, mit dem letzten Wunsch', reihe.length === 2 && reihe[1] === 'max',
          JSON.stringify(reihe));
    check('... bis zu dessen Bestaetigung bleibt die Wahl offen', wr.JarvisDenktiefe.offen('cR') === true);
    if (loesen.length) loesen.shift()();
    await warte(10);
    check('... danach nichts mehr offen', wr.JarvisDenktiefe.offen('cR') === false);

    // ── [4] chat.js ──────────────────────────────────────────────────────
    section('[4] Anbindung in chat.js');
    const fAus = funktion('_auswahlMitgeben');
    if (!fAus) abbruch('_auswahlMitgeben nicht gefunden');
    const quelle = CHATJS.slice(fAus.start, fAus.end);
    const w4 = seite('', { '/api/chat/denktiefe GET': { ok: true, wert: 'medium' } });
    w4.eval(MODUL);
    await w4.JarvisDenktiefe.init({ token: function () { return 't'; }, aktiveSid: function () { return 'x'; },
        sensibel: function () { return false; } });
    const run = new Function('window', '_istSensibel', '_activeSid', '_kbFilter', '_sqlFilter',
                             quelle + '\nreturn _auswahlMitgeben;');
    const aus = run(w4, function () { return false; }, 'x', null, null);
    m = aus({ type: 'task' });
    check('⚠ _auswahlMitgeben haengt die Stufe an (ausgefuehrt)', m.reasoning_effort === 'medium', JSON.stringify(m));
    w4.JarvisDenktiefe.vorgabeSetzen('');
    m = aus({ type: 'task' });
    check('_auswahlMitgeben ohne Feld bei Auto', !('reasoning_effort' in m), JSON.stringify(m));
    const ohne = run({}, function () { return false; }, 'x', null, null)({ type: 'task' });
    check('ohne Modul: kein Wurf, kein Feld', !('reasoning_effort' in ohne));

    const fRest = funktion('_restoreHistory');
    if (!fRest) abbruch('_restoreHistory nicht gefunden');
    const sitz = aufrufe(fRest, 'JarvisDenktiefe', 'sitzung');
    check('_restoreHistory reicht die Sitzung an das Modul weiter', sitz.length === 1, 'Aufrufe: ' + sitz.length);
    let ersterAusstieg = Infinity;
    (function lauf(n) {
        if (!n || typeof n !== 'object') return;
        if (n.type === 'ReturnStatement' && n.start < ersterAusstieg) ersterAusstieg = n.start;
        if (n !== fRest && /Function/.test(n.type)) return;
        // Ausstieg eines UEBERHOLTEN Laufs (Generationsschutz, Befund 10) zaehlt
        // nicht: dort setzt der neuere Lauf die Denktiefe.
        if (n.type === 'IfStatement' && n.consequent.type === 'ReturnStatement'
            && /\b_restoreGen\b/.test(CHATJS.slice(n.test.start, n.test.end))) return;
        for (const k in n) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach(lauf);
            else if (v && typeof v.type === 'string') lauf(v);
        }
    })(fRest.body);
    check('⚠ ... und zwar VOR dem ersten return (leere Chats steigen frueh aus)',
          sitz.length === 1 && sitz[0].start < ersterAusstieg, sitz.length ? sitz[0].start + ' / ' + ersterAusstieg : '-');
    const argQ = sitz.length ? CHATJS.slice(sitz[0].arguments[0].start, sitz[0].arguments[sitz[0].arguments.length - 1].end) : '';
    check('mit der beim Start gemerkten Sitzung und ihren Daten', argQ.replace(/\s/g, '') === 'sid,_sdata', argQ);

    // ── [4b] Wettlauf beim Chatwechsel (Befund 10) ──────────────────────
    // _restoreHistory AUSGEFUEHRT: A antwortet verzoegert, B ist schneller.
    // Ohne Generationsschutz gab A dem dann aktiven B Denktiefe, Wissens-/
    // SQL-Auswahl und Transkript.
    section('[4b] Wettlauf beim Chatwechsel (ausgefuehrt)');
    const QREST = CHATJS.slice(fRest.start, fRest.end);
    async function rennbahn(daten, verz) {
        // verz: Menge der Abrufe, die fuer Sitzung 'A' von Hand geloest werden
        // ('csGet' | 'kbDef' | 'sqlDef').
        const w = seite('<div id="msgs"></div>' + zeile, { '/api/chat/denktiefe GET': { ok: true, wert: '' } });
        w.eval(MODUL);
        const st = { kb: 'unberuehrt', sql: 'unberuehrt', offen: [] };
        let H = null;
        await w.JarvisDenktiefe.init({ token: function () { return 't'; },
            aktiveSid: function () { return H ? H.sid() : null; }, sensibel: function () { return false; } });
        function warteAuf(art, wert) {
            if (H.sid() === 'A' && verz.indexOf(art) >= 0) {
                return new Promise(function (r) { st.offen.push(function () { r(wert); }); });
            }
            return Promise.resolve(wert);
        }
        const bau = new Function('window', 'document', 'st', 'daten', 'warteAuf',
            'var messagesEl = document.getElementById("msgs"), currentBotBubble = null, lastDate = "";\n' +
            'var _chatHistory = [], _activeSid = null, _restoreGen = 0, _sensChats = new Map(), _profSel = null;\n' +
            'function _sensBandZeigen() {} function _istSensibel() { return false; }\n' +
            'function _csGet(s) { return warteAuf("csGet", JSON.parse(JSON.stringify(daten[s]))); }\n' +
            'function _kbDefAlsAuswahl() { return warteAuf("kbDef", ["vorgabe-" + _activeSid]); }\n' +
            'function _sqlDefLaden() { return warteAuf("sqlDef", ["schema-" + _activeSid]); }\n' +
            'var _kbFilter = { setSelection: function (v) { st.kb = v; } };\n' +
            'var _sqlFilter = { setSelection: function (v) { st.sql = v; } };\n' +
            'function removeWelcome() {} function _dateLabel(d) { return d; } function scrollToBottom() {}\n' +
            'function _renderWelcomeCard() { return document.createElement("div"); }\n' +
            'function _addHistoryBubble() { var d = document.createElement("div"); d.className = "blase";\n' +
            '  messagesEl.appendChild(d); }\n' +
            'function escapeHtml(t) { return String(t); }\n' +
            QREST + '\nreturn { lauf: _restoreHistory, sid: function () { return _activeSid; },\n' +
            '  wechsel: function (s) { _activeSid = s; }, verlauf: function () { return _chatHistory; } };');
        H = bau(w, w.document, st, daten, warteAuf);
        return { w: w, H: H, st: st, D: w.JarvisDenktiefe };
    }
    // A: gespeicherte Stufe max + eigene Auswahl; B: Stufe low + eigene Auswahl.
    const DAT = {
        A: { transcript: [{ role: 'user', text: 'a' }], denktiefe: 'max', denktiefe_set: true,
             kb_groups: ['gA'], kb_groups_set: true, sql_schemata: ['sA'], sql_schemata_set: true },
        B: { transcript: [{ role: 'user', text: 'b' }], denktiefe: 'low', denktiefe_set: true,
             kb_groups: ['gB'], kb_groups_set: true, sql_schemata: ['sB'], sql_schemata_set: true },
    };
    let r = await rennbahn(DAT, []);
    r.H.wechsel('A');
    await r.H.lauf();
    check('Positivkontrolle: ohne Wettlauf bekommt A seine Daten',
          r.D.wert() === 'max' && JSON.stringify(r.st.kb) === '["gA"]' && JSON.stringify(r.st.sql) === '["sA"]'
          && r.H.verlauf().length === 1 && r.H.verlauf()[0].text === 'a',
          r.D.wert() + ' ' + JSON.stringify(r.st));

    async function wettlauf(daten, verz) {
        const r = await rennbahn(daten, verz);
        r.H.wechsel('A');
        const pA = r.H.lauf();
        await warte(5);
        if (!r.st.offen.length) abbruch('Rennbahn: Abruf fuer A wurde nicht angehalten (' + verz + ')');
        r.H.wechsel('B');
        await r.H.lauf();
        r.st.offen.splice(0).forEach(function (f) { f(); });
        await pA;
        await warte(5);
        return r;
    }
    r = await wettlauf(DAT, ['csGet']);
    check('⚠ A antwortet nach B: B behaelt seine Denktiefe', r.D.wert() === 'low', r.D.wert());
    check('⚠ ... seine Wissens- und SQL-Auswahl',
          JSON.stringify(r.st.kb) === '["gB"]' && JSON.stringify(r.st.sql) === '["sB"]', JSON.stringify(r.st));
    check('⚠ ... und sein Transkript', r.H.verlauf().length === 1 && r.H.verlauf()[0].text === 'b',
          JSON.stringify(r.H.verlauf()));
    // A -> B -> A: der erste (ueberholte) Lauf von A antwortet zuletzt. Die
    // Kennung stimmt wieder – nur die Generation erkennt ihn; sonst zeichnet
    // er das Transkript ein zweites Mal.
    r = await rennbahn(DAT, ['csGet']);
    r.H.wechsel('A'); const pA1 = r.H.lauf(); await warte(5);
    r.H.wechsel('B'); await r.H.lauf();
    r.H.wechsel('A'); const pA2 = r.H.lauf(); await warte(5);
    if (r.st.offen.length !== 2) abbruch('Rennbahn A->B->A: erwartet 2 angehaltene Abrufe, ' + r.st.offen.length);
    r.st.offen.pop()();  await pA2; await warte(5);
    r.st.offen.pop()();  await pA1; await warte(5);
    const blasen = r.w.document.querySelectorAll('#msgs .blase').length;
    check('⚠ A -> B -> A: der ueberholte erste Lauf zeichnet nicht ein zweites Mal', blasen === 1, blasen + ' Blasen');
    // A ist ein FRISCHER Chat (Vorauswahl wird nachgeladen), B hat Gespeichertes.
    const FRISCH = { A: { transcript: [], denktiefe: 'max', denktiefe_set: true }, B: DAT.B };
    r = await wettlauf(FRISCH, ['kbDef']);
    check('⚠ Vorauswahl Wissen fuer A kommt nach B: B behaelt seine Auswahl',
          JSON.stringify(r.st.kb) === '["gB"]' && r.D.wert() === 'low', r.D.wert() + ' ' + JSON.stringify(r.st));
    r = await wettlauf(FRISCH, ['sqlDef']);
    check('⚠ Vorauswahl SQL fuer A kommt nach B: B behaelt seine Schemata',
          JSON.stringify(r.st.sql) === '["sB"]' && r.D.wert() === 'low', r.D.wert() + ' ' + JSON.stringify(r.st));

    // _switchSession: nach dem await nur weiter, wenn der Chat noch aktiv ist
    // (sonst landete die Streaming-Bubble von A im Chat B).
    const fSw = funktion('_switchSession');
    let swSchutz = false;
    if (fSw) {
        const k = fSw.body.body;
        k.forEach(function (st2, i) {
            const t = CHATJS.slice(st2.start, st2.end);
            if (/^await _restoreHistory\(\)/.test(t) && k[i + 1] && k[i + 1].type === 'IfStatement'
                && CHATJS.slice(k[i + 1].test.start, k[i + 1].test.end).replace(/\s/g, '') === 'sid!==_activeSid'
                && k[i + 1].consequent.type === 'ReturnStatement') swSchutz = true;
        });
    }
    check('_switchSession bricht nach dem Laden ab, wenn inzwischen gewechselt wurde', swSchutz);

    const inits = aufrufe(BAUM, 'JarvisDenktiefe', 'init');
    const initArg = inits.length === 1 ? inits[0].arguments[0] : null;
    const initKeys = initArg && initArg.type === 'ObjectExpression'
        ? initArg.properties.map(function (pr) { return pr.key && (pr.key.name || pr.key.value); }) : [];
    check('chat.js gibt dem Modul einen Meldeweg (hinweis) mit', initKeys.indexOf('hinweis') >= 0,
          JSON.stringify(initKeys));

    const fSave = funktion('_saveChatSettings');
    const vs = fSave ? aufrufe(fSave, 'JarvisDenktiefe', 'vorgabeSetzen') : [];
    check('Speichern der Einstellungen setzt die Vorgabe im Pulldown', vs.length === 1, 'Aufrufe: ' + vs.length);

    // ── [5] i18n ─────────────────────────────────────────────────────────
    section('[5] i18n');
    const benutzt = new Set();
    (MODUL + CHATJS + CHATHTML).replace(/['"](dt\.[a-z_]+)['"]/g, function (_, k) { benutzt.add(k); return _; });
    check('Positivkontrolle: Schluessel gefunden', benutzt.size >= 10, benutzt.size);
    // `_I18N` ist eine const aus einem eval und ausserhalb nicht sichtbar –
    // gemessen wird ueber t() in je einer Seite pro Sprache. t() faellt fuer EN
    // auf DE zurueck; deshalb zaehlt EN nur, wenn der Text vom DE-Text abweicht
    // oder ausdruecklich gleich sein darf ("Auto").
    const wi = seite('');
    wi._lang = 'de';
    const we = seite('');
    we._lang = 'en';
    check('Positivkontrolle: t() liefert in DE und EN verschiedene Texte',
          wi.t('anon.schalter') === 'Anonymisieren' && we.t('anon.schalter') === 'Anonymise',
          wi.t('anon.schalter') + ' / ' + we.t('anon.schalter'));
    const GLEICH_ERLAUBT = new Set(['dt.auto']);
    const fehlt = [];
    benutzt.forEach(function (k) {
        const de = wi.t(k), en = we.t(k);
        if (!de || de === k) fehlt.push('de:' + k);
        if (!en || en === k || (en === de && !GLEICH_ERLAUBT.has(k))) fehlt.push('en:' + k);
    });
    check('jeder dt.-Schluessel in DE und EN', fehlt.length === 0, fehlt.join(', '));

    bilanz();
    process.exit(fail ? 1 : 0);
}

main().catch(function (e) { console.log('  FAIL unbehandelter Fehler: ' + (e && e.stack || e)); fail++; bilanz(); process.exit(1); });
