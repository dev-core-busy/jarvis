/* Waechter: Knopf "Wissensquellen" in /chat (wissensquellen.js) und die
 * Modellwahl nur ab zwei Modellen (profile_switcher.js, nurAbZwei) – am
 * ECHTEN Modul.
 *
 * Vorgabe des Betreibers (2026-12-13): die zwei Auswahlknoepfe
 * "Wissensgruppe" und "SQL-Schema" werden zu EINEM Knopf "Wissensquellen";
 * die Modellwahl erscheint nur, wenn der Benutzer mehr als ein Modell sieht.
 *
 * Geprueft wird die EIGENSCHAFT:
 *   1. Positivkontrolle: Module geladen, Gruppen und Schemata geladen
 *   2. genau EIN Knopf – die alten Einzelknoepfe stehen NICHT im Dokument
 *   3. SQL-Abschnitt nur mit Freigabe (Status ok), sonst verborgen
 *   4. Abzeichen als TEXT: "alle", "n/m", "· n SQL"
 *   5. Bedienung im Fenster: Haken melden sich, "Alle"/"Keine"/"Kein Schema"
 *      lassen das Fenster offen (die Liste wird dabei neu gezeichnet!),
 *      Klick daneben und Escape schliessen
 *   6. ProfileSwitcher: mit nurAbZwei bei EINEM Profil verborgen, bei zweien
 *      sichtbar (auch wenn eines gesperrt ist); ohne die Option wie bisher
 *   7. Einbindung: chat.html laedt wissensquellen.js nach beiden Filtern und
 *      vor chat.js; chat.js montiert die Wissensquellen mit nurAbZwei
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();

const ROOT = path.resolve(__dirname, '..');
let ok = 0, fail = 0, bilanz = false;
function abschnitt(t) { console.log('\n\x1b[1m' + t + '\x1b[0m'); }
function check(name, cond, detail) {
    if (cond) { ok++; console.log('  \x1b[32m✓\x1b[0m ' + name); }
    else { fail++; console.log('  \x1b[31m✗\x1b[0m ' + name + (detail !== undefined ? ' – ' + String(detail).slice(0, 300) : '')); }
}
process.on('exit', function (code) {
    if (!bilanz && code === 0) { console.log('ABBRUCH: ohne Bilanzzeile'); process.exitCode = 1; }
});
const WACHHUND = require('./lib/wachhund')(function () {
    bilanz = true;
    console.log('✗ Wachhund (>20 s)');
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
}, 20000);
WACHHUND.unref && WACHHUND.unref();

const lies = function (p) { return fs.readFileSync(path.join(ROOT, p), 'utf8'); };
const JS = {
    sitzung: lies('frontend/js/sitzung.js'), i18n: lies('frontend/js/i18n.js'),
    kb: lies('frontend/js/kbgroupfilter.js'), sql: lies('frontend/js/sqlschemafilter.js'),
    wq: lies('frontend/js/wissensquellen.js'), ps: lies('frontend/js/profile_switcher.js'),
};
function schlaf(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

const GRUPPEN = [{ id: 'g1', name: 'Handbuch', color: '#3b82f6' },
                 { id: 'g2', name: 'Vertrieb', color: '#10b981' }];
const SCHEMATA = [{ id: 'erp', name: 'ERP', tabellen: 12 }, { id: 'hr', name: 'Personal', tabellen: 3 }];

async function seite(opt) {
    opt = opt || {};
    const dom = new JSDOM('<!DOCTYPE html><html><head></head><body><div id="slot"></div><p id="weg">x</p></body></html>',
                          { url: 'https://localhost/chat', runScripts: 'outside-only' });
    const win = dom.window;
    win.localStorage.setItem('jarvis_token', 'test-token');
    const gefragt = [];
    win.fetch = function (url) {
        const u = String(url).split('?')[0];
        gefragt.push(u);
        let st = 200, body = {};
        if (u === '/api/knowledge/groups') body = { groups: GRUPPEN, darf_ungruppiert: false };
        else if (u === '/api/sql/status') {
            // ``sqlHaengt``: die Auskunft kommt nie; ``sqlNetzfehler``: sie scheitert
            if (opt.sqlHaengt) return new Promise(function () {});
            if (opt.sqlNetzfehler) return Promise.reject(new TypeError('Failed to fetch'));
            if (opt.sqlFrei) body = { ok: true, schemata: SCHEMATA };
            else { st = 403; body = { detail: 'Kein Zugriff' }; }
        }
        return Promise.resolve({ ok: st < 400, status: st, json: function () { return Promise.resolve(body); } });
    };
    win.eval(JS.sitzung);
    win.eval(JS.i18n);
    win.eval(JS.kb);
    win.eval(JS.sql);
    win.eval(JS.wq);
    const wq = win.Wissensquellen.mount({ anchor: win.document.getElementById('slot'), direction: 'up', key: 'chat' });
    await schlaf(40);
    return { win: win, doc: win.document, wq: wq, gefragt: gefragt };
}
function klick(s, el) { if (el) el.dispatchEvent(new s.win.MouseEvent('click', { bubbles: true })); return !!el; }
function haken(s, el, an) { el.checked = an; el.dispatchEvent(new s.win.Event('change', { bubbles: true })); }

(async function () {
    abschnitt('1. Positivkontrolle');
    let s = await seite({ sqlFrei: true });
    check('Wissensquellen gemountet, liefert beide Filter', !!(s.wq && s.wq.kb && s.wq.sql));
    // Die Positivkontrolle misst nur den AUFBAU (Attrappe gefragt). Ob die
    // Gruppenliste gezeichnet und sichtbar ist, ist eine Zusage und steht in 3. –
    // hier haette eine Sabotage daran nur "konnte nicht laufen" ergeben.
    check('Attrappe nach Wissensgruppen gefragt', s.gefragt.indexOf('/api/knowledge/groups') >= 0, s.gefragt.join(','));
    const sqlKaesten = s.doc.querySelectorAll('[data-wq="sql"] input[type=checkbox]');
    check('SQL-Schemata geladen (2 Kaestchen)', sqlKaesten.length === 2, sqlKaesten.length);
    if (fail) { bilanz = true; console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL'); process.exit(2); }

    abschnitt('2. Genau EIN Knopf');
    check('ein Knopf .wq-btn', s.doc.querySelectorAll('.wq-btn').length === 1);
    check('kein eigener Wissensgruppen-Knopf im Dokument', s.doc.querySelectorAll('.kbgf-btn').length === 0);
    check('kein eigener SQL-Schema-Knopf im Dokument', s.doc.querySelectorAll('.sqsf-btn').length === 0);
    const btn = s.doc.querySelector('.wq-btn');
    const lbl = btn.querySelector('[data-i18n="wq.btn"]');
    check('Beschriftung "Wissensquellen" (mit data-i18n)', lbl && lbl.textContent === 'Wissensquellen', lbl && lbl.textContent);
    check('Fenster anfangs zu', s.doc.querySelector('.wq-panel').hidden === true);

    abschnitt('3. Beide Listen im Fenster');
    const kbKaesten = s.doc.querySelectorAll('[data-wq="kb"] input[type=checkbox]');
    check('Wissensgruppen gezeichnet (2 Kaestchen)', kbKaesten.length === 2, kbKaesten.length);
    const kbListe = s.doc.querySelector('[data-wq="kb"] .kbgf-panel');
    check('eingebettete Gruppenliste nicht verborgen', !!kbListe && kbListe.hidden === false);
    const sqlSect = s.doc.querySelector('[data-wq="sql"]');
    check('SQL-Abschnitt sichtbar', sqlSect.hidden === false);
    check('Wissensgruppen-Abschnitt steht VOR dem SQL-Abschnitt',
          !!(s.doc.querySelector('[data-wq="kb"]').compareDocumentPosition(sqlSect) & s.win.Node.DOCUMENT_POSITION_FOLLOWING));

    abschnitt('4. Abzeichen');
    const badge = btn.querySelector('.wq-badge');
    check('Vorgabe: "alle" (kein SQL)', badge.textContent === 'alle', badge.textContent);
    klick(s, btn);
    check('Klick oeffnet', s.doc.querySelector('.wq-panel').hidden === false && btn.getAttribute('aria-expanded') === 'true');
    let kbRueck = null, sqlRueck = null;
    s.wq.kb.onChange(function (x) { kbRueck = x; });
    s.wq.sql.onChange(function (x) { sqlRueck = x; });
    haken(s, s.doc.querySelector('[data-wq="kb"] input[value="g2"]'), false);
    check('Gruppe abgewaehlt: Auswahl + Rueckruf', JSON.stringify(s.wq.kb.getSelection()) === '["g1"]'
          && JSON.stringify(kbRueck) === '["g1"]', JSON.stringify([s.wq.kb.getSelection(), kbRueck]));
    check('Abzeichen "1/2" und als teilweise gekennzeichnet', badge.textContent === '1/2'
          && btn.classList.contains('wq-teilweise'), badge.textContent);
    haken(s, s.doc.querySelector('[data-wq="sql"] input[value="erp"]'), true);
    check('Schema gewaehlt: Auswahl + Rueckruf', JSON.stringify(s.wq.sql.getSelection()) === '["erp"]'
          && JSON.stringify(sqlRueck) === '["erp"]');
    check('Abzeichen nennt das Schema ("1/2 · 1 SQL")', badge.textContent === '1/2 · 1 SQL', badge.textContent);

    abschnitt('5. Bedienung im Fenster');
    klick(s, s.doc.querySelector('[data-wq="kb"] .kbgf-a[data-a="all"]'));
    check('"Alle" laesst das Fenster offen', s.doc.querySelector('.wq-panel').hidden === false);
    check('"Alle" waehlt alle (null)', s.wq.kb.getSelection() === null && badge.textContent === 'alle · 1 SQL', badge.textContent);
    klick(s, s.doc.querySelector('[data-wq="kb"] .kbgf-a[data-a="none"]'));
    check('"Keine" laesst das Fenster offen und leert', s.doc.querySelector('.wq-panel').hidden === false
          && JSON.stringify(s.wq.kb.getSelection()) === '[]', JSON.stringify(s.wq.kb.getSelection()));
    klick(s, s.doc.querySelector('[data-wq="sql"] .sqsf-a'));
    check('"Kein Schema" laesst das Fenster offen und leert', s.doc.querySelector('.wq-panel').hidden === false
          && s.wq.sql.getSelection().length === 0 && badge.textContent === '0/2', badge.textContent);
    // Ein Klick im SQL-Abschnitt liegt AUSSERHALB der Gruppenliste – deren eigener
    // Aussenklick darf sie eingebettet nicht zuklappen.
    check('… und die Gruppenliste bleibt dabei offen', s.doc.querySelector('[data-wq="kb"] .kbgf-panel').hidden === false);
    klick(s, s.doc.getElementById('weg'));
    check('Klick daneben schliesst', s.doc.querySelector('.wq-panel').hidden === true
          && btn.getAttribute('aria-expanded') === 'false');
    klick(s, btn);
    s.doc.dispatchEvent(new s.win.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    check('Escape schliesst', s.doc.querySelector('.wq-panel').hidden === true);
    s.wq.sql.setSelection(['hr']);
    check('setSelection einer Sitzung zieht das Abzeichen nach', badge.textContent === '0/2 · 1 SQL', badge.textContent);
    s.win.close();

    abschnitt('3b. Ohne SQL-Freigabe');
    s = await seite({ sqlFrei: false });
    check('SQL-Abschnitt verborgen', s.doc.querySelector('[data-wq="sql"]').hidden === true);
    check('Abzeichen ohne SQL-Teil', s.doc.querySelector('.wq-badge').textContent === 'alle',
          s.doc.querySelector('.wq-badge').textContent);
    s.wq.sql.setSelection(['erp']);
    check('… und eine gemerkte Auswahl erscheint dort nicht', !/SQL/.test(s.doc.querySelector('.wq-badge').textContent));
    s.win.close();

    abschnitt('3c. Waehrend die SQL-Auskunft aussteht (Review 2026-12-18)');
    s = await seite({ sqlHaengt: true });
    check('Positivkontrolle: nach dem SQL-Status gefragt, Wissensgruppen da', s.gefragt.indexOf('/api/sql/status') >= 0
          && s.doc.querySelectorAll('[data-wq="kb"] input[type=checkbox]').length > 0, s.gefragt.join(','));
    klick(s, s.doc.querySelector('.wq-btn'));
    check('Fenster offen, SQL-Abschnitt trotzdem verborgen (keine leere Ueberschrift)',
          s.doc.querySelector('.wq-panel').hidden === false && s.doc.querySelector('[data-wq="sql"]').hidden === true);
    check('… und das SQL-Bedienelement selbst ebenfalls', s.wq.sql.el.hidden === true);
    s.win.close();
    s = await seite({ sqlNetzfehler: true });
    klick(s, s.doc.querySelector('.wq-btn'));
    check('Netzfehler: SQL-Abschnitt bleibt verborgen', s.doc.querySelector('[data-wq="sql"]').hidden === true
          && s.wq.sql.el.hidden === true);
    s.win.close();

    abschnitt('6. Modellwahl nur ab zwei Modellen');
    async function psSeite(profile, mitOption) {
        const dom = new JSDOM('<!DOCTYPE html><html><head></head><body><div id="slot"></div></body></html>',
                              { url: 'https://localhost/chat', runScripts: 'outside-only' });
        const w = dom.window;
        w.fetch = function () {
            return Promise.resolve({ ok: true, status: 200, json: function () {
                return Promise.resolve({ profiles: profile, active_id: profile[0] && profile[0].id }); } });
        };
        w.eval(JS.i18n);
        w.eval(JS.ps);
        const p = w.ProfileSwitcher.mount({ anchor: w.document.getElementById('slot'), nurAbZwei: mitOption });
        await schlaf(30);
        const sichtbar = p.el.style.display !== 'none';
        const n = w.document.querySelectorAll('.llmps-select option').length;
        w.close();
        return { sichtbar: sichtbar, n: n };
    }
    const EINS = [{ id: 'a', name: 'Haus-LLM' }];
    const ZWEI = [{ id: 'a', name: 'Haus-LLM' }, { id: 'b', name: 'Claude' }];
    const ZWEI_GESPERRT = [{ id: 'a', name: 'Haus-LLM' }, { id: 'b', name: 'Claude', locked: true }];
    let r = await psSeite(EINS, true);
    check('Positivkontrolle: Profil wurde geladen (1 Option)', r.n === 1, r.n);
    check('ein Profil + nurAbZwei -> verborgen', r.sichtbar === false);
    r = await psSeite(ZWEI, true);
    check('zwei Profile + nurAbZwei -> sichtbar', r.sichtbar === true && r.n === 2);
    r = await psSeite(ZWEI_GESPERRT, true);
    check('zwei sichtbare (eines gesperrt) -> sichtbar', r.sichtbar === true);
    r = await psSeite(EINS, false);
    check('ohne Option bleibt es wie bisher (ein Profil sichtbar)', r.sichtbar === true);
    r = await psSeite([], false);
    check('ohne Option und ohne Profil verborgen', r.sichtbar === false);

    abschnitt('7. Einbindung in /chat');
    const HTML = lies('frontend/chat.html');
    // Reihenfolge der ECHTEN Einbindungen (<script src=…>), nicht irgendein Vorkommen
    // des Namens im Markup.
    const srcs = [];
    HTML.replace(/<script\b[^>]*?\ssrc="\/static\/js\/([^"?]+)\?v=/g, function (_, n) { srcs.push(n); return _; });
    const pos = function (n) { return srcs.indexOf(n) + 1; };
    check('chat.html laedt wissensquellen.js', pos('wissensquellen.js') > 0);
    check('… nach kbgroupfilter.js und sqlschemafilter.js',
          pos('wissensquellen.js') > pos('kbgroupfilter.js') && pos('wissensquellen.js') > pos('sqlschemafilter.js')
          && pos('kbgroupfilter.js') > 0 && pos('sqlschemafilter.js') > 0);
    check('… und vor chat.js', pos('chat.js') > pos('wissensquellen.js'));
    const CHAT = lies('frontend/js/chat.js');
    const acorn = require('./lib/acorn_laden')();
    const ast = acorn.parse(CHAT, { ecmaVersion: 'latest', sourceType: 'script' });
    // Aufrufe am Syntaxbaum: Wissensquellen.mount und ProfileSwitcher.mount mit nurAbZwei:true
    const aufrufe = [];
    (function lauf(n) {
        if (!n || typeof n.type !== 'string') return;
        if (n.type === 'CallExpression' && n.callee.type === 'MemberExpression' && n.callee.property.name === 'mount'
            && n.callee.object.type === 'MemberExpression') aufrufe.push(n);
        for (const k of Object.keys(n)) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach(lauf); else if (v && typeof v.type === 'string') lauf(v);
        }
    })(ast);
    const name = function (c) { return c.callee.object.property.name; };
    check('chat.js montiert Wissensquellen genau einmal', aufrufe.filter(c => name(c) === 'Wissensquellen').length === 1);
    check('chat.js montiert KbGroupFilter/SqlSchemaFilter NICHT mehr einzeln',
          aufrufe.filter(c => name(c) === 'KbGroupFilter' || name(c) === 'SqlSchemaFilter').length === 0);
    const ps = aufrufe.filter(c => name(c) === 'ProfileSwitcher');
    const nurAbZwei = ps.length === 1 && ps[0].arguments[0] && ps[0].arguments[0].type === 'ObjectExpression'
        && ps[0].arguments[0].properties.some(p => p.key && p.key.name === 'nurAbZwei' && p.value.value === true);
    check('ProfileSwitcher in /chat mit nurAbZwei: true', nurAbZwei);

    bilanz = true;
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch(function (e) {
    bilanz = true;
    console.log('ABBRUCH: ' + (e && e.stack || e));
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
});
