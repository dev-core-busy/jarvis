/* Waechter: Rechtsklick auf die Bestaetigungskarte und Loeschen neben ihr (2026-12-23).
 *
 * Gemeldet: auf der Karte kam nur das Browser-Menue – sie ist eine `.msg-row`
 * ohne eigenen Handler. Dabei gefunden: beim Loeschen zaehlte die Karte als
 * Antwort mit, und aus dem gespeicherten Verlauf fiel der FALSCHE Eintrag.
 *
 * Gemessen wird die Wirkung: echte Karte (bestaetigung.js), echtes Menue und
 * echte Auswahl (chatlib.js), die Funktionen und der Zweig der Nachrichtenweiche
 * am Syntaxbaum aus chat.js geschnitten.
 *
 *   node tests/test_bestaetigung_ctx_ui.js
 * CHAT_JS / BEST_JS legen sabotierte KOPIEN vor (Gegenprobe).
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
if (!JSDOM || !acorn) { console.log('ABBRUCH: jsdom oder acorn fehlt'); process.exit(2); }

let ok = 0, fail = 0, fertig = false;
function check(name, cond, detail) {
    if (cond) { ok++; console.log('  OK   ' + name); }
    else { fail++; console.log('  FAIL ' + name + (detail !== undefined ? ' – ' + JSON.stringify(detail) : '')); }
}
function abbruch(t) { console.log('ABBRUCH: ' + t); fertig = true; process.exit(2); }
process.on('exit', (code) => { if (!fertig && code === 0) process.exitCode = 1; });

const lies = (env, rel) => fs.readFileSync(process.env[env] || path.join(ROOT, rel), 'utf8');
const CHAT = lies('CHAT_JS', 'frontend/js/chat.js');

const knoten = [];
(function lauf(n) {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(lauf); return; }
    if (typeof n.type === 'string') knoten.push(n);
    for (const k of Object.keys(n)) if (k !== 'type') lauf(n[k]);
})(acorn.parse(CHAT, { ecmaVersion: 'latest' }));
const text = n => CHAT.slice(n.start, n.end);
const funktion = name => knoten.find(n => n.type === 'FunctionDeclaration' && n.id.name === name);
const konstante = name => knoten.find(n => n.type === 'VariableDeclaration' && n.declarations[0].id.name === name);
const handler = knoten.find(n => n.type === 'ExpressionStatement'
    && text(n).startsWith("messagesEl.addEventListener('contextmenu'"));
const zweig = knoten.find(n => n.type === 'SwitchCase' && n.test && n.test.value === 'bestaetigung_anfrage');
const TEILE = [funktion('_ctxPdfItem'), funktion('_hintergrundCtxItems'), funktion('_karteCtxItems'),
               funktion('_isRowEntry'), funktion('_fragetextVon'), konstante('OHNE_KARTEN'),
               funktion('_deleteBubble'), konstante('_selCtl'), handler];
if (!funktion('_deleteBubble') || !konstante('_selCtl') || !handler || !zweig) abbruch('Teile in chat.js nicht gefunden');

const KARTE = { type: 'bestaetigung_anfrage', id: 'k1', werkzeug: 'email_senden', klasse: 'aussen', frist_s: 300,
    argumente: [['an', 'kunde@beispiel.de'], ['betreff', 'Bericht'], ['cc', 'chef@beispiel.de']],
    werte: { betreff: 'Bericht' }, aenderbar: ['betreff'] };

function seite() {
    const dom = new JSDOM('<!doctype html><html><body><div id="messages"></div></body></html>',
                          { runScripts: 'outside-only', url: 'https://beispiel.de/chat' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_lang', 'de');
    require('./lib/sitzung_laden')(w);
    for (const f of ['i18n', 'icons', 'chatlib']) w.eval(lies('-', 'frontend/js/' + f + '.js'));
    w.eval(lies('BEST_JS', 'frontend/js/bestaetigung.js'));
    w.confirm = () => true;
    w.eval(`
      var messagesEl = document.getElementById('messages');
      var msgSelectBar = document.createElement('div'), msgSelectCount = document.createElement('span'),
          btnMsgDelSel = document.createElement('button'), btnSelectMsgs = document.createElement('button'),
          btnMsgSelCancel = document.createElement('button');
      var _editingRow = null, currentBotBubble = null, _lastBotCol, _lastBotResp, _lastStats, _chatHistory = [];
      function _saveHistory() {} function _syncReplace() {} function _forgetInContext() {} function removeWelcome() {}
      function _exportChatPdf() {} function scrollToBottom() {} function wsSend() { return true; }
      ${TEILE.filter(Boolean).map(text).join('\n').replace('const _selCtl', 'var _selCtl')}
      function weiche(msg) { switch (msg.type) { ${text(zweig)} } }
      window.__t = { weiche: weiche, loesche: _deleteBubble, sel: _selCtl, knopf: btnMsgDelSel,
        verlauf: function (v) { if (v) _chatHistory = v; return _chatHistory.map(function (e) { return e.text; }).join(','); } };
      ['user:f1', 'bot:a1'].forEach(zeile);
      weiche(${JSON.stringify(KARTE)});
      ['user:f2', 'bot:a2', 'user:f3', 'bot:a3'].forEach(zeile);
      function zeile(s) { var t = s.split(':'), r = document.createElement('div');
        r.className = 'msg-row ' + t[0]; r.id = t[1]; r.innerHTML = '<div class="msg-bubble">' + t[1] + '</div>';
        messagesEl.appendChild(r); _chatHistory.push({ role: t[0], text: t[1] }); }
    `);
    return w;
}
function rechtsklick(w, el, shift) {
    const ev = new w.MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 5, clientY: 5, shiftKey: !!shift });
    el.dispatchEvent(ev);
    const menu = w.document.getElementById('jv-bubble-ctx-menu');
    const offen = !!(menu && menu.classList.contains('open'));
    const knoepfe = offen ? Array.from(menu.querySelectorAll('.jv-bubble-ctx-item')) : [];
    const e = { eigenes: ev.defaultPrevented && offen, labels: knoepfe.map(b => b.lastElementChild.textContent), knoepfe };
    return e;
}
const zu = w => w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape' }));

console.log('1. Rechtsklick auf die Karte');
let w = seite();
const karte = w.document.querySelector('.jv-best');
const feld = w.document.querySelector('.jv-best-feld');
if (!karte || !feld) abbruch('Karte oder Eingabefeld entsteht nicht – Messaufbau kaputt');
let m = rechtsklick(w, w.document.getElementById('messages'));
if (!m.eigenes) abbruch('auch der Hintergrund hat kein eigenes Menue – alles Weitere waere trivial');
zu(w);
const SOLL = ['Text kopieren', 'Chat als PDF', 'Nachrichten auswählen'];
for (const [was, el] of [['Überschrift', karte.querySelector('.jv-best-titel')], ['Angabe', karte.querySelector('dd')],
                         ['Knopfleiste', karte.querySelector('.jv-best-knoepfe')]]) {
    m = rechtsklick(w, el);
    check(was + ': eigenes Menü mit ' + SOLL.join(', '), m.eigenes && JSON.stringify(m.labels) === JSON.stringify(SOLL), m.labels);
    zu(w);
}
m = rechtsklick(w, feld);
check('Eingabefeld: Browser-Menü bleibt (Einfügen)', !m.eigenes, m.labels);
zu(w);
m = rechtsklick(w, karte, true);
check('SHIFT: Browser-Menü bleibt', !m.eigenes, m.labels);
zu(w);

console.log('2. Text kopieren');
let kopiert = null;
Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: t => { kopiert = t; return Promise.resolve(); } }, configurable: true });
feld.value = 'Bericht neu';
m = rechtsklick(w, karte);
if (m.knoepfe[0]) m.knoepfe[0].click();
check('Angaben stehen als „Name: Wert“ je Zeile, das Feld mit seinem aktuellen Wert',
      /: kunde@beispiel\.de(\n|$)/.test(kopiert || '') && /: Bericht neu(\n|$)/.test(kopiert || '')
      && /: chef@beispiel\.de(\n|$)/.test(kopiert || ''), kopiert);
check('ohne Beschriftung der Knöpfe', !!kopiert && !/Ablehnen/.test(kopiert), kopiert);

console.log('3. Löschen trifft den richtigen Eintrag');
w.__t.loesche(w.document.getElementById('a2'), 'bot');
check('einzeln: genau die Antwort a2 verlässt den Verlauf', w.__t.verlauf() === 'f1,a1,f2,f3,a3', w.__t.verlauf());
w.close();
w = seite();
w.__t.sel.enter();
check('Auswahl: die Karte bekommt kein Kästchen, die Nachrichten schon',
      !w.document.querySelector('.jv-best-row .msg-check') && w.document.querySelectorAll('.msg-check').length === 6,
      w.document.querySelectorAll('.msg-check').length);
const k = w.document.querySelector('#a2 .msg-check');
if (k) { k.checked = true; k.dispatchEvent(new w.Event('change', { bubbles: true })); }
w.__t.knopf.disabled = false;
w.__t.knopf.click();
check('Mehrfachauswahl: genau die Antwort a2 verlässt den Verlauf', w.__t.verlauf() === 'f1,a1,f2,f3,a3', w.__t.verlauf());
check('die Karte steht danach noch da', !!w.document.querySelector('.jv-best'));
w.close();

console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
fertig = true;
process.exit(fail ? 1 : 0);
