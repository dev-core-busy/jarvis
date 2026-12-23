/* Waechter: Anonymisierer – Oberflaeche (anonym_chat.js, anonym_rueckfrage.js,
 * bestaetigung.js, anonymisierer_admin.js), am ECHTEN Code in jsdom mit dem
 * ECHTEN i18n.js, icons.js und sitzung.js.
 *
 *  [1] Chat-Schalter: unsichtbar ohne Skill; Pflicht = an UND gesperrt, auch
 *      wenn der Benutzer vorher "aus" gewaehlt hat; Wahl gilt je Chat;
 *      sensibler Chat hat eigene Vorgabe; wert() null bei Skill aus.
 *  [2] Bericht: wieder eingesetzte Werte markiert (laengster zuerst), Inhalt
 *      als TEXT (kein Markup aus Werten), Fusszeile mit Zahl und Luecke.
 *  [3] Bestaetigungskarte: mit Datenschutz-Hinweis dritter Knopf, der
 *      `ausblenden: true` sendet; ohne Hinweis kein Knopf; Pflichtfeld sperrt
 *      auch ihn.
 *  [4] Rueckfrage-Dialog: drei Antworten, Escape = Abbruch.
 *  [5] Admin-Reiter: Laden zeigt den Stand des Servers; jeder Schalter speichert
 *      SOFORT nur sein Feld (Fehlschlag: zurueck + Fehler an der Zeile); Speichern schickt
 *      genau die Felder; Aufdecken schickt den Code.
 *  [6] i18n: jeder benutzte anon./anadm.-Schluessel steht in DE und EN.
 *
 *   node tests/test_anonymisierer_ui.js
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const { JSDOM } = require('./lib/jsdom_laden')();
require('./lib/bilanz')();

let ok = 0, fail = 0, _bilanz = false;
function check(name, cond, detail) {
    if (cond) { ok++; console.log('  OK   ' + name); }
    else { fail++; console.log('  FAIL ' + name + (detail !== undefined ? ' – ' + detail : '')); }
}
function section(t) { console.log('\n── ' + t); }
function bilanz() {
    _bilanz = true;
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
}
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
const ICONS = lies('frontend/js/icons.js');
const SITZUNG = lies('frontend/js/sitzung.js');
const RUECK = lies('frontend/js/anonym_rueckfrage.js');
const CHATMOD = lies('frontend/js/anonym_chat.js');
const BEST = lies('frontend/js/bestaetigung.js');
const ADMIN = lies('frontend/js/anonymisierer_admin.js');
const CHATHTML = lies('frontend/chat.html');
const SETTINGS = lies('frontend/settings.html');

function ausschnitt(html, id) {
    const i = html.indexOf('id="' + id + '"');
    if (i < 0) return null;
    const start = html.lastIndexOf('<', i);
    // Schalter-Markup im Chat: das <label …>…</label> um den Schalter
    const e = html.indexOf('</label>', i);
    return e < 0 ? null : html.slice(start, e + 8);
}

function seite(body, antworten) {
    const dom = new JSDOM('<!doctype html><html><body>' + body + '</body></html>',
                          { runScripts: 'outside-only', url: 'https://beispiel.de/chat' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_lang', 'de');
    w.localStorage.setItem('jarvis_token', 'tok-probe');
    w.eval(I18N);
    w._lang = 'de';
    w.eval(ICONS);
    w.eval(SITZUNG);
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
function warte(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }

async function main() {
    const schalterHtml = ausschnitt(CHATHTML, 'anon-schalter');
    if (!schalterHtml || schalterHtml.indexOf('id="anon-an"') < 0) abbruch('Schalter-Markup in chat.html nicht gefunden');

    // ── [1] Chat-Schalter ────────────────────────────────────────────────
    section('[1] Chat-Schalter');
    async function chatSeite(zustand, sid, sens) {
        const w = seite(schalterHtml, { '/api/anonymisierer/zustand GET': zustand });
        w.eval(RUECK); w.eval(CHATMOD);
        const umg = { sid: sid, sens: sens || {} };
        await w.JarvisAnonym.init({ token: function () { return 'tok'; },
            aktiveSid: function () { return umg.sid; },
            sensibel: function (s) { return !!umg.sens[s]; } });
        return { w: w, umg: umg, box: w.document.getElementById('anon-schalter'),
                 cb: w.document.getElementById('anon-an') };
    }
    let s = await chatSeite({ aktiv: false, pflicht: false, vorgabe_chat: false, vorgabe_sensibel: false }, 'c1');
    check('Positivkontrolle: Zustand abgefragt', s.w.__abrufe.some(function (a) { return a.url === '/api/anonymisierer/zustand'; }));
    check('Skill aus: Schalter unsichtbar, wert() null', s.box.hidden === true && s.w.JarvisAnonym.wert() === null);
    s = await chatSeite({ aktiv: true, pflicht: false, vorgabe_chat: false, vorgabe_sensibel: false }, 'c1', { 's9': true });
    check('Skill an: Schalter sichtbar, Vorgabe aus', s.box.hidden === false && s.cb.checked === false && s.w.JarvisAnonym.wert() === false);
    s.cb.checked = true; s.cb.dispatchEvent(new s.w.Event('change'));
    check('Wahl "an" gilt fuer diesen Chat', s.w.JarvisAnonym.wert() === true);
    s.umg.sid = 'c2'; s.w.JarvisAnonym.zeigen();
    check('anderer Chat: wieder die Vorgabe', s.w.JarvisAnonym.wert() === false && s.cb.checked === false);
    s.umg.sid = 'c1'; s.w.JarvisAnonym.zeigen();
    check('zurueck: Wahl des ersten Chats bleibt', s.cb.checked === true);
    s = await chatSeite({ aktiv: true, pflicht: false, vorgabe_chat: true, vorgabe_sensibel: false }, 's9', { 's9': true });
    check('sensibler Chat: eigene Vorgabe (aus)', s.w.JarvisAnonym.wert() === false);
    s = await chatSeite({ aktiv: true, pflicht: true, vorgabe_chat: false, vorgabe_sensibel: false }, 'c1');
    check('Pflicht: an und gesperrt', s.cb.checked === true && s.cb.disabled === true && s.w.JarvisAnonym.wert() === true);
    s.cb.checked = false; s.cb.dispatchEvent(new s.w.Event('change'));
    check('Pflicht: "aus" ueber das Ereignis bleibt wirkungslos', s.w.JarvisAnonym.wert() === true && s.cb.checked === true);
    check('Pflicht: Tooltip nennt die Vorgabe des Administrators', /Administrator/.test(s.box.title), s.box.title);

    // ── [2] Bericht ──────────────────────────────────────────────────────
    section('[2] Bericht');
    const w2 = seite('<div class="msg-col"><div class="bubble">Hallo Anna Schulz, Frau Schulz und &lt;b&gt;x&lt;/b&gt;</div></div>');
    w2.eval(RUECK); w2.eval(CHATMOD);
    const blase = w2.document.querySelector('.bubble');
    w2.JarvisAnonym.markieren(blase, blase.parentElement, {
        an: true, verborgen: 3, geheim: 1, luecken: ['namen'],
        werte: [{ wert: 'Schulz', art: 'PERSON' }, { wert: 'Anna Schulz', art: 'PERSON' }, { wert: '<b>x</b>', art: 'EMAIL' }]
    });
    const spans = Array.from(blase.querySelectorAll('.anon-wert')).map(function (e) { return e.textContent; });
    check('laengster Wert zuerst, beide Vorkommen markiert', JSON.stringify(spans) === JSON.stringify(['Anna Schulz', 'Schulz', '<b>x</b>']), JSON.stringify(spans));
    check('Wert als TEXT, kein Markup', blase.querySelector('b') === null);
    check('Tooltip nennt die Datenart', /Name/.test(blase.querySelector('.anon-wert').title), blase.querySelector('.anon-wert').title);
    const fuss = blase.parentElement.querySelector('.anon-fuss');
    check('Fusszeile mit Zahl', fuss && /3 Angaben vor dem KI-Modell verborgen/.test(fuss.textContent), fuss && fuss.textContent);
    check('Fusszeile nennt den Ausfall der Namenserkennung', fuss && /Namenserkennung nicht verfügbar/.test(fuss.textContent));
    w2.JarvisAnonym.markieren(blase, blase.parentElement, { an: true, verborgen: 0, werte: [], luecken: [] });
    check('erneuter Bericht ersetzt die Fusszeile', blase.parentElement.querySelectorAll('.anon-fuss').length === 1);
    w2.JarvisAnonym.markieren(blase, blase.parentElement, null);
    check('kein Bericht (aus): nichts geaendert', blase.parentElement.querySelectorAll('.anon-fuss').length === 1);

    // ── [3] Bestaetigungskarte ───────────────────────────────────────────
    section('[3] Bestaetigungskarte');
    function karte(msg) {
        const w = seite('<div id="messages"></div>');
        w.eval(RUECK); w.eval(BEST);
        const gesendet = [];
        w.JarvisBestaetigung.anfrage(msg, { container: w.document.getElementById('messages'),
            senden: function (p) { gesendet.push(p); return true; }, scroll: function () {} });
        return { w: w, gesendet: gesendet };
    }
    const basis = { type: 'bestaetigung_anfrage', id: 'k1', werkzeug: 'jira_add_comment', klasse: 'aussen',
                    argumente: [['key', 'PRJA-1'], ['body', 'Anna Schulz']], aenderbar: [], herkunft: {}, pflicht: [], frist_s: 300 };
    let k = karte(Object.assign({}, basis, { datenschutz: { arten: { PERSON: 1, IBAN: 2 } } }));
    const aus = k.w.document.querySelector('.jv-best-aus');
    const hin = k.w.document.querySelector('.anon-hinweis');
    check('Hinweis mit Arten', hin && /1× Name/.test(hin.textContent) && /2× IBAN/.test(hin.textContent), hin && hin.textContent);
    check('dritter Knopf "Anonymisiert ausführen"', aus && aus.textContent === 'Anonymisiert ausführen', aus && aus.textContent);
    check('ohne Angabe "unveraendert": kein Anhang-Hinweis', !k.w.document.querySelector('.anon-hinweis-anhang'));
    if (aus) aus.click();
    check('Klick sendet erlaubt + ausblenden', k.gesendet.length === 1 && k.gesendet[0].erlaubt === true && k.gesendet[0].ausblenden === true, JSON.stringify(k.gesendet));
    check('danach alle Knoepfe gesperrt', Array.from(k.w.document.querySelectorAll('.jv-best-btn')).every(function (b) { return b.disabled; }));
    k = karte(Object.assign({}, basis, { datenschutz: { arten: { PERSON: 1 } } }));
    k.w.document.querySelector('.jv-best-ja:not(.jv-best-aus)').click();
    check('"Ausführen" sendet KEIN ausblenden', k.gesendet.length === 1 && k.gesendet[0].ausblenden === undefined, JSON.stringify(k.gesendet));
    k = karte(basis);
    check('ohne Hinweis: kein dritter Knopf, kein Hinweis', !k.w.document.querySelector('.jv-best-aus') && !k.w.document.querySelector('.anon-hinweis'));
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden', argumente: [['to', '']], aenderbar: ['to'], pflicht: ['to'],
                                         datenschutz: { arten: { PERSON: 1 } } }));
    const aus2 = k.w.document.querySelector('.jv-best-aus');
    check('Pflichtfeld leer sperrt auch "Anonymisiert ausführen"', aus2 && aus2.disabled === true);
    k = karte(Object.assign({}, basis, { werkzeug: 'email_weiterleiten', datenschutz: { arten: {}, unveraendert: ['weitergeleitet'] } }));
    check('Weiterleitung ohne Fund: Hinweis, kein dritter Knopf',
          k.w.document.querySelectorAll('.anon-hinweis').length === 1 && !k.w.document.querySelector('.jv-best-aus'));
    // Vorgeschrieben: der Server hat ersetzt, es gibt keine Wahl.
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden',
        datenschutz: { arten: { PERSON: 1 }, vorgeschrieben: true } }));
    check('vorgeschrieben: Hinweis, aber kein dritter Knopf',
          /vorgeschrieben/.test(k.w.document.querySelector('.anon-hinweis').textContent) && !k.w.document.querySelector('.jv-best-aus'));
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden', datenschutz: { arten: { PERSON: 1, UNGEPRUEFT: 1 } } }));
    check('nicht pruefbarer Anhang: eigener Hinweis, "Anonymisiert" nicht angeboten',
          k.w.document.querySelectorAll('.anon-hinweis-anhang').length === 1 && !k.w.document.querySelector('.jv-best-aus'));
    // Erzeugte Datei
    const datei = Object.assign({}, basis, { werkzeug: 'datei_export', argumente: [['datei', 'bericht.pdf']] });
    const knoepfe = function (x) { return Array.from(x.w.document.querySelectorAll('.jv-best-btn')).map(function (b) { return b.textContent; }).sort().join('|'); };
    k = karte(Object.assign({}, datei, { datenschutz: { arten: { PERSON: 2 }, vorgeschrieben: false } }));
    check('Datei: drei benannte Knoepfe',
          knoepfe(k) === 'Anonymisiert bereitstellen|Im Klartext bereitstellen|Nicht bereitstellen', knoepfe(k));
    k.w.document.querySelector('.jv-best-aus').click();
    check('Datei anonymisiert: ausblenden geht mit', k.gesendet[0] && k.gesendet[0].erlaubt === true && k.gesendet[0].ausblenden === true);
    k = karte(Object.assign({}, datei, { datenschutz: { arten: { UNGEPRUEFT: 1 }, unveraendert: ['ungeprueft'] } }));
    check('nicht pruefbare Datei: nur Klartext oder nicht',
          knoepfe(k) === 'Im Klartext bereitstellen|Nicht bereitstellen'
          && /nicht auf personenbezogene/.test(k.w.document.querySelector('.anon-hinweis').textContent), knoepfe(k));
    k = karte(Object.assign({}, basis, { werkzeug: 'email_weiterleiten', argumente: [['an', 'a@beispiel.de'], ['text', 'Anna Schulz']],
        datenschutz: { arten: { PERSON: 1 }, unveraendert: ['weitergeleitet'] } }));
    const wl = k.w.document.querySelectorAll('.anon-hinweis-anhang');
    check('Weiterleitung: Hinweis auf die weitergeleitete Nachricht',
          wl.length === 1 && /weitergeleitete Nachricht/.test(wl[0].textContent), wl.length && wl[0].textContent);
    // Ticket nicht frisch aus Jira gelesen (ECHT 2026-12-11).
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden',
        argumente: [['an', 'a@beispiel.de'], ['text', 'Stand zu PRJA-6']], tickets_ungelesen: ['PRJA-6', 'PRJA-7'] }));
    const tk = k.w.document.querySelectorAll('.jv-best-ticket');
    check('Ticket-Hinweis nennt die Tickets', tk.length === 1 && /PRJA-6, PRJA-7/.test(tk[0].textContent)
          && /Nicht frisch aus Jira gelesen/.test(tk[0].textContent), tk.length && tk[0].textContent);
    check('Ticket-Hinweis allein: kein "Anonymisiert ausführen"', !k.w.document.querySelector('.jv-best-aus'));
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden', argumente: [['an', 'a@beispiel.de']] }));
    check('ohne Feld: kein Ticket-Hinweis', !k.w.document.querySelector('.jv-best-ticket'));
    k = karte(Object.assign({}, basis, { werkzeug: 'email_senden', argumente: [['an', 'a@beispiel.de']],
                                         tickets_ungelesen: [] }));
    check('leere Liste: kein Ticket-Hinweis', !k.w.document.querySelector('.jv-best-ticket'));

    // ── [4] Rueckfrage-Dialog ────────────────────────────────────────────
    section('[4] Rueckfrage-Dialog');
    const w4 = seite('');
    w4.eval(RUECK);
    let p = w4.JarvisAnonymText.fragen({ PERSON: 2 });
    const d = w4.document.querySelector('.anon-dialog');
    check('Dialog mit Arten', d && /2× Name/.test(d.textContent));
    w4.document.querySelector('.anon-dialog .anon-haupt').click();
    check('Hauptknopf = ausblenden', (await p) === 'ausblenden' && !w4.document.querySelector('.anon-dialog'));
    p = w4.JarvisAnonymText.fragen({ PERSON: 1 });
    const kn = w4.document.querySelectorAll('.anon-dialog-knoepfe button');
    kn[1].click();
    check('zweiter Knopf = klartext', (await p) === 'klartext');
    p = w4.JarvisAnonymText.fragen({ PERSON: 1 });
    w4.document.dispatchEvent(new w4.KeyboardEvent('keydown', { key: 'Escape' }));
    check('Escape = Abbruch (null)', (await p) === null && !w4.document.querySelector('.anon-dialog'));

    // ── [4b] Chat als PDF ────────────────────────────────────────────────
    section('[4b] Chat als PDF');
    async function pdf(antwort, status, klick, verborgen) {
        const w = seite('<div id="v"><p>Anruf <b>Anna</b> Schulz</p><p class="jv-pdf-kopf">Anna Schulz</p>'
            + '<table><tr><th>Kunde</th></tr><tr><td>Wirth</td></tr></table><a href="mailto:a@beispiel.de">Mail</a></div>');
        w.eval(RUECK);
        let rumpf = null;
        w.fetch = function (u, o) {
            rumpf = JSON.parse(o.body);
            return Promise.resolve({ status: status || 200, json: function () { return Promise.resolve(antwort(rumpf)); } });
        };
        const v = w.document.getElementById('v');
        const p2 = w.JarvisAnonymText.exportSchuetzen(v, { token: 't', titel: 'Fall', anonym: true, getippt: '', verborgen: verborgen });
        await new Promise(function (r) { setTimeout(r, 20); });
        const dialog = w.document.querySelector('.anon-dialog');
        const text = dialog && dialog.textContent;
        if (dialog && klick) dialog.querySelector(klick).click();
        else if (dialog) dialog.querySelector('button').click();
        return { erg: await p2, v: v, dialog: !!dialog, text: text, rumpf: rumpf };
    }
    const ersetzt = function (modus) { return function (r) {
        return { ok: true, modus: modus, arten: { PERSON: 1 },
                 gruppen: r.gruppen.map(function (g) { return g.map(function (t) { return t.replace(/Anna|Schulz|Wirth/g, 'N'); }); }) }; }; };
    let e = await pdf(ersetzt('immer'));
    check('vorgeschrieben: ersetzt ohne Frage', e.erg.ok && !e.dialog && !/Wirth/.test(e.v.textContent), e.v.textContent);
    check('Absatz als EINE Gruppe, Spaltenkopf an der Zelle, Titel zuletzt',
          JSON.stringify(e.rumpf.gruppen[0]) === '["Anruf ","Anna"," Schulz"]'
          && e.rumpf.koepfe[e.rumpf.gruppen.findIndex(function (g) { return g[0] === 'Wirth'; })] === 'Kunde'
          && e.rumpf.gruppen[e.rumpf.gruppen.length - 1][0] === 'Fall', JSON.stringify(e.rumpf));
    check('Absenderzeile des Dokuments bleibt', /Anna Schulz/.test(e.v.querySelector('.jv-pdf-kopf').textContent));
    check('mailto-Ziel faellt weg', !e.v.querySelector('a[href]'));
    e = await pdf(ersetzt('frage'), 200, '.anon-haupt');
    check('Frage, anonymisiert: ersetzt', e.dialog && e.erg.ok && !/Wirth/.test(e.v.textContent));
    e = await pdf(ersetzt('frage'), 200, 'button:nth-child(2)');
    check('Frage, Klartext: unveraendert', e.erg.ok && /Wirth/.test(e.v.textContent) && !!e.v.querySelector('a[href]'));
    e = await pdf(ersetzt('frage'));
    check('Frage, abgebrochen: kein PDF', !e.erg.ok && !!e.erg.hinweis);
    e = await pdf(function () { return { ok: false, modus: 'immer' }; }, 503);
    check('vorgeschrieben, nicht moeglich: kein PDF', !e.erg.ok && !e.dialog);
    e = await pdf(function () { return { detail: 'x' }; }, 500);
    check('ohne Auskunft: kein PDF', !e.erg.ok && !e.dialog);
    e = await pdf(function () { return { modus: 'aus' }; });
    check('Schalter aus: ohne Frage, unveraendert', e.erg.ok && !e.dialog && /Wirth/.test(e.v.textContent));

    check('Unbekanntes geht als null hinaus', e.rumpf.verborgen === null, JSON.stringify(e.rumpf.verborgen));
    e = await pdf(function () { return { modus: 'aus' }; }, 200, '', false);
    check('nichts anonymisiert: wird dem Server gemeldet', e.rumpf.verborgen === false, JSON.stringify(e.rumpf.verborgen));

    // chat.js: jede Antwort merkt sich, ob etwas anonymisiert wurde (Betreiber 2026-12-23).
    section('[4c] Merker je Antwort');
    const CHAT = fs.readFileSync(path.join(ROOT, 'frontend/js/chat.js'), 'utf8');
    const funktion = function (name) {
        const a = CHAT.indexOf('function ' + name + '(');
        if (a < 0) abbruch(name + ' fehlt in chat.js');
        let t = 0;
        for (let i = CHAT.indexOf('{', a); i < CHAT.length; i++) {
            if (CHAT[i] === '{') t++;
            else if (CHAT[i] === '}' && --t === 0) return CHAT.slice(a, i + 1);
        }
        return abbruch(name + ' nicht zu schneiden');
    };
    const zweig = (CHAT.match(/case 'anonym_bericht':([\s\S]*?)break;/) || [])[1];
    if (!zweig) abbruch('Zweig anonym_bericht fehlt');
    const chat = new Function('window', 'let _runSid = null, _activeSid = "a", _lastBotResp = "x", _lastStats = "", _lastAnon = false,'
        + ' currentBotBubble = null, _lastBotCol = null, token = "t"; const _chatHistory = [];'
        + ' const timeStr = () => "", _currentDateStr = () => "", _saveHistory = () => {}, _syncAppend = () => {},'
        + ' _maybeRefreshTitle = () => {}, _istSensibel = () => false, messagesEl = { querySelectorAll: () => [] };'
        + funktion('_persistBotAnswer') + funktion('_pdfSchuetzen')
        + ' return { bericht: function (msg) { ' + zweig + ' }, ende: function (f) { _persistBotAnswer(f); _lastAnon = false; },'
        + ' verlauf: _chatHistory, pdf: function () { return _pdfSchuetzen(null, "", null); } };')
        ({ JarvisAnonymText: { exportSchuetzen: function (w, u) { return u.verborgen; } } });
    check('leerer Verlauf: unbekannt', chat.pdf() === null, chat.pdf());
    chat.ende(true);
    check('Antwort ohne Anonymisiertes: false', chat.verlauf[0].anon === false && chat.pdf() === false, JSON.stringify(chat.verlauf));
    chat.bericht({ verborgen: 0, luecken: ['namen'] }); chat.ende(true);
    check('ausgefallene Erkennung: Frage bleibt', chat.verlauf[1].anon === true && chat.pdf() === null);
    chat.verlauf.length = 1;
    chat.bericht({ verborgen: 2 }); chat.ende(true);
    check('eine Antwort mit Anonymisiertem genuegt', chat.pdf() === null);
    chat.verlauf.length = 1;
    chat.ende(false);
    check('abgebrochener Lauf: unbekannt, nicht "nichts"', !('anon' in chat.verlauf[1]) && chat.pdf() === null);
    check('Merker wird vor jeder Frage zurueckgesetzt',
          (CHAT.match(/_lastStats   = '';\n        _lastAnon    = false;/g) || []).length
          === (CHAT.match(/_lastStats   = '';/g) || []).length);

    // ── [5] Admin-Reiter ─────────────────────────────────────────────────
    section('[5] Admin-Reiter');
    const a0 = SETTINGS.indexOf('<div id="settings-tab-anonym"');
    const a1 = SETTINGS.indexOf('<!-- ═══ Reiter Mustererkennung', a0);
    if (a0 < 0 || a1 < 0) abbruch('Reiter-Markup nicht gefunden');
    const w5 = seite(SETTINGS.slice(a0, a1), {
        '/api/skills/anonymisierer/config GET': { config: { pflicht: true, kategorien: 'person,finanz', geltung: 'extern', ausnahmen: 'Contoso' } },
        '/api/skills GET': { skills: [{ dir_name: 'anonymisierer', enabled: true }] },
        '/api/anonymisierer/status GET': { ok: true, presidio: false, gliner_paket: false },
        '/api/anonymisierer/forensik GET': { ok: true, eintraege: [{ id: 'ab12ab12ab12ab12', ts: 1, benutzer: 'max', kanal: 'chat', arten: { PERSON: 2 } }] },
        '/api/anonymisierer/forensik/ab12ab12ab12ab12/aufdecken POST': { ok: true, zuordnung: [{ platzhalter: '«PERSON_1»', wert: 'Anna Schulz', art: 'PERSON' }] }
    });
    w5.eval(RUECK); w5.eval(ADMIN);
    await w5.AnonymAdmin.onShow();
    await warte(10);
    const $ = function (id) { return w5.document.getElementById(id); };
    check('Positivkontrolle: Formular geladen', $('anadm-pflicht') !== null && $('anadm-pflicht').checked === true);
    check('Vorgaben gesperrt, solange Pflicht an', $('anadm-vorgabe-chat').disabled === true);
    check('fehlende Felder: Vorgabe aus manifest (Forensik an, Jira an)', $('anadm-forensik').checked && $('anadm-jira').checked);
    check('fehlendes Feld: E-Mail-Rueckfrage per Vorgabe an', $('anadm-email') !== null && $('anadm-email').checked === true);
    const kats = Array.from(w5.document.querySelectorAll('.anadm-kat')).filter(function (c) { return c.checked; }).map(function (c) { return c.value; });
    check('Kategorien vom Server', JSON.stringify(kats) === '["person","finanz"]', JSON.stringify(kats));
    check('Geltung vom Server', $('anadm-geltung').value === 'extern');
    check('Erkennung: Ausfall wird genannt', /NICHT verfügbar/.test($('anadm-faehig').textContent), $('anadm-faehig').textContent);
    // Schalter speichern SOFORT, je nur ihr Feld (ECHT 2026-12-03: umgelegt, nie gespeichert).
    function posts() {
        return w5.__abrufe.filter(function (x) { return x.url === '/api/skills/anonymisierer/config' && x.opt.method === 'POST'; })
            .map(function (x) { return JSON.parse(x.opt.body); });
    }
    function umlegen(el) { el.checked = !el.checked; el.dispatchEvent(new w5.Event('change')); }
    umlegen($('anadm-gliner'));
    await warte(20);
    check('Schalter speichert beim Umlegen, nur sein Feld', JSON.stringify(posts()) === '[{"gliner":true}]', JSON.stringify(posts()));
    const zeileG = $('anadm-gliner').closest('.jv-schalter-zeile');
    check('Ergebnis an der Zeile des Schalters', zeileG && /Gespeichert/.test(zeileG.textContent), zeileG && zeileG.textContent);
    umlegen($('anadm-pflicht'));
    await warte(20);
    check('Pflicht aus: gespeichert und Vorgaben wieder bedienbar',
          JSON.stringify(posts()[1]) === '{"pflicht":false}' && $('anadm-vorgabe-chat').disabled === false, JSON.stringify(posts()));
    const katPerson = w5.document.querySelector('.anadm-kat[value="person"]');
    umlegen(katPerson);
    await warte(20);
    check('Datenart umgelegt: das ganze Feld kategorien gespeichert', JSON.stringify(posts()[2]) === '{"kategorien":"finanz"}', JSON.stringify(posts()));
    umlegen($('anadm-email'));
    await warte(20);
    check('E-Mail-Rueckfrage umgelegt: gespeichert, nur ihr Feld', JSON.stringify(posts()[3]) === '{"email_rueckfrage":false}', JSON.stringify(posts()));
    // Fehlschlag: Schalter springt zurueck, Fehler bleibt stehen.
    const echt = w5.fetch;
    w5.fetch = global.fetch = function (url, opt) {
        if (String(url) === '/api/skills/anonymisierer/config' && opt && opt.method === 'POST') {
            w5.__abrufe.push({ url: url, opt: opt });
            return Promise.resolve({ ok: false, status: 500, json: function () { return Promise.resolve({ success: false, error: 'kaputt' }); } });
        }
        return echt(url, opt);
    };
    const vorher = $('anadm-forensik').checked;
    umlegen($('anadm-forensik'));
    await warte(20);
    const zeileF = $('anadm-forensik').closest('.jv-schalter-zeile');
    check('Fehlschlag: Schalter springt auf den Stand des Servers zurueck', $('anadm-forensik').checked === vorher && $('anadm-forensik').disabled === false);
    check('Fehlschlag: Fehler bleibt an der Zeile stehen', zeileF && /fehlgeschlagen: kaputt/.test(zeileF.textContent), zeileF && zeileF.textContent);
    w5.fetch = global.fetch = echt;
    const n0 = posts().length;
    await w5.AnonymAdmin.speichern();
    const knopfBody = posts()[n0] || {};
    check('Speichern schickt nur Geltung und Ausnahmeliste',
          JSON.stringify(Object.keys(knopfBody).sort()) === '["ausnahmen","geltung"]' && knopfBody.geltung === 'extern'
          && knopfBody.ausnahmen === 'Contoso', JSON.stringify(knopfBody));
    await w5.AnonymAdmin.forensik();
    const knopf = w5.document.querySelector('#anadm-forensik-liste button');
    check('Forensik-Liste mit Aufdecken-Knopf', knopf && /max/.test($('anadm-forensik-liste').textContent));
    w5.prompt = function () { return '123 456'; };
    if (knopf) { knopf.click(); await warte(20); }
    const auf = w5.__abrufe.find(function (x) { return /\/aufdecken$/.test(x.url); });
    check('Aufdecken schickt den Code (nur Ziffern)', auf && JSON.parse(auf.opt.body).nachweis === '123456');
    check('Zuordnung in der Zeile darunter', /«PERSON_1» = Anna Schulz/.test($('anadm-forensik-liste').textContent));

    // ── [6] i18n ─────────────────────────────────────────────────────────
    section('[6] i18n');
    const wi = seite('');
    const benutzt = new Set();
    [RUECK, CHATMOD, BEST, ADMIN, lies('frontend/js/wissen_destillat.js'), SETTINGS, CHATHTML].forEach(function (src) {
        const rx = /['"]((?:anon|anadm)\.[a-z_]+)['"]/g; let m;
        while ((m = rx.exec(src))) benutzt.add(m[1]);
    });
    check('Positivkontrolle: Schluessel gefunden', benutzt.size > 50, benutzt.size);
    // Gezaehlt am Quelltext: jeder Schluessel steht als Eintrag im DE- UND im
    // EN-Block von i18n.js (FR/NL pruefen test_i18n_fr.js / test_i18n_nl.js).
    // Die Positivkontrolle stellt sicher, dass die Zaehlung einen bekannten
    // Schluessel in beiden Bloecken findet.
    function eintraege(k2) {
        const rx = new RegExp("^\\s*'" + k2.replace(/\./g, '\\.') + "'\\s*:", 'gm');
        return (I18N.match(rx) || []).length;
    }
    check('Positivkontrolle: Zaehlung findet common.cancel zweimal', eintraege('common.cancel') === 2, eintraege('common.cancel'));
    const fehltDe = [], fehltEn = [];
    benutzt.forEach(function (k2) {
        const n = eintraege(k2);
        if (n < 1) fehltDe.push(k2);
        if (n < 2) fehltEn.push(k2);
    });
    check('jeder Schluessel in DE', fehltDe.length === 0, fehltDe.join(', '));
    check('jeder Schluessel in EN', fehltEn.length === 0, fehltEn.join(', '));

    bilanz();
    process.exit(fail ? 1 : 0);
}

main().catch(function (e) { console.log(e && e.stack); abbruch('Ausnahme: ' + e); });
