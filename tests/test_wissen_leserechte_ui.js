/* UI-Waechter: Leserechte je Wissensgruppe (2026-12-01).
 *
 * Vorgabe des Betreibers: je Wissensgruppe "lesen" bzw. "lesen + schreiben"
 * fuer AD-Benutzer/-Gruppen (dazu "alle Angemeldeten"), vergeben NUR vom
 * Administrator; die Vorbelegung der Wissensgruppen im Chat haengt an diesen
 * Rechten; Ungruppiertes lesen nur Administratoren. Die Schranke selbst sitzt
 * im Server (tests/test_wissen_leserechte.py) – hier wird gemessen, was die
 * Oberflaeche daraus macht:
 *   1. Berechtigungsdialog (knowledge.js, ECHTE settings.html): die drei
 *      Leserfelder werden mit dem Bestand gefuellt und beim Speichern gesendet
 *   2. Gruppenfilter (kbgroupfilter.js): "ungruppiert" nur, wenn der Server
 *      es erlaubt; ohne das Feld (aelteres Backend) wie bisher
 *   3. Rechte-Matrix: keine Spalte "Wissen" (globale Editoren) mehr
 *
 * Lauf:  timeout 120 node tests/test_wissen_leserechte_ui.js
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { JSDOM, VirtualConsole } = require('./lib/seite_ausschnitt')
    .mitReitern(require('./lib/jsdom_laden')(), ['settings-tab-knowledge']);

const ROOT = path.resolve(__dirname, '..');
const results = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function check(name, cond, detail) {
    results.push({ name, ok: !!cond });
    console.log((cond ? '  ✅ ' : '  ❌ ') + name + (!cond && detail ? ' – ' + detail : ''));
}
function section(t) { console.log('\n' + t); }

let BILANZ = false;
require('./lib/wachhund')(() => {
    console.log('❌ ABBRUCH: Lauf haengt (Wachhund nach 60 s)');
    process.exit(1);
}, 60000);
process.on('exit', (c) => {
    if (!BILANZ && c === 0) {
        console.log('❌ ABBRUCH: keine Bilanzzeile – der Lauf ist nicht durchgelaufen');
        process.exitCode = 1;
    }
});

function antwort(data, status) {
    const body = JSON.stringify(data);
    return Promise.resolve({
        ok: (status || 200) < 400, status: status || 200,
        clone() { return this; },
        json: () => Promise.resolve(data),
        text: () => Promise.resolve(body),
    });
}

(async () => {

// ── 1. Berechtigungsdialog ─────────────────────────────────────────────────
section('1. Berechtigungsdialog (knowledge.js)');
const html = fs.readFileSync(path.join(ROOT, 'frontend', 'settings.html'), 'utf8');
const dom = new JSDOM(html, {
    url: 'https://localhost/settings', runScripts: 'outside-only',
    pretendToBeVisual: true, virtualConsole: new VirtualConsole(),
});
const w = dom.window, dc = w.document;
w.localStorage.setItem('jarvis_token', 'testtoken');
w.confirm = () => true;
const GRUPPEN = [
    { id: 'vertrieb', name: 'Vertrieb', color: '#3b82f6', order: 0, folders: [],
      editors_users: 'max.mustermann', editors_group: '',
      readers_users: 'lena.musterfrau, tom.leser', readers_group: 'CN=Leser,DC=firma,DC=local',
      readers_alle: false, recht: 'rw' },
    { id: 'offen', name: 'Offen', color: '#a855f7', order: 1, folders: [],
      editors_users: '', editors_group: '', readers_users: '', readers_group: '',
      readers_alle: true, recht: 'rw' },
];
const gesendet = [];
const attrappe = (url, o) => {
    const pfad = String(url).split('?')[0];
    const methode = ((o && o.method) || 'GET').toUpperCase();
    gesendet.push({ pfad, methode, rumpf: o && o.body ? JSON.parse(o.body) : null });
    if (pfad === '/api/knowledge/groups' && methode === 'GET') {
        return antwort({ ok: true, groups: JSON.parse(JSON.stringify(GRUPPEN)),
                         ungrouped_count: 3, darf_ungruppiert: true });
    }
    if (pfad === '/api/knowledge/stats') return antwort({ folders: [] });
    if (pfad.startsWith('/api/knowledge/groups/')) return antwort({ ok: true, group: {} });
    return antwort({ ok: true });
};
w.fetch = attrappe;
global.fetch = attrappe;
for (const f of ['sitzung.js', 'icons.js', 'i18n.js', 'kbgroups.js', 'knowledge.js']) {
    w.eval(fs.readFileSync(path.join(ROOT, 'frontend/js', f), 'utf8'));
}
const km = w.knowledgeManager;
const T = (k) => w.t(k);
if (!km || !w.KbGroups) { console.log('ABBRUCH: Module nicht geladen'); process.exit(2); }
check('Positivkontrolle: i18n kennt die neuen Texte',
      T('kbgroups.perms_r_alle') === 'Lesen: alle angemeldeten Benutzer', T('kbgroups.perms_r_alle'));

await w.KbGroups.load();
await km._editGroupPermissions('vertrieb');
await sleep(20);
let pm = dc.getElementById('kbgrp-perm-modal');
check('Positivkontrolle: Dialog offen', !!pm);
const feld = (id) => pm && pm.querySelector('#' + id);
check('Feld "Nur lesen – AD-Benutzer" mit dem Bestand gefuellt',
      !!feld('kbgrp-perm-r-users') && feld('kbgrp-perm-r-users').value === 'lena.musterfrau, tom.leser',
      feld('kbgrp-perm-r-users') && feld('kbgrp-perm-r-users').value);
check('Feld "Nur lesen – AD-Gruppen" mit dem Bestand gefuellt',
      !!feld('kbgrp-perm-r-groups') && feld('kbgrp-perm-r-groups').value === 'CN=Leser,DC=firma,DC=local');
check('Kaestchen "alle Angemeldeten" spiegelt den Bestand (aus)',
      !!feld('kbgrp-perm-r-alle') && feld('kbgrp-perm-r-alle').checked === false);
check('Lesen-und-Schreiben-Feld traegt die bisherigen Editoren',
      !!feld('kbgrp-perm-users') && feld('kbgrp-perm-users').value === 'max.mustermann');
const text = pm ? pm.textContent : '';
check('Beschriftungen sichtbar (lesen / lesen und schreiben)',
      text.includes(T('kbgroups.perms_r_users')) && text.includes(T('kbgroups.perms_users'))
      && T('kbgroups.perms_users').startsWith('Lesen und Schreiben'));
check('kein Hinweis mehr auf globale Wissens-Editoren', !/global/i.test(text), text.slice(0, 200));

// Haken "alle Angemeldeten" graut die beiden Nur-lesen-Felder aus (Wirkung:
// der Block ist inert, also nicht bedienbar) – und gibt sie beim Entfernen frei.
const rBlock = feld('kbgrp-perm-r-felder');
const gesperrt = (b) => !!b && b.hasAttribute('inert') && b.style.opacity !== '';
check('Positivkontrolle: Block der Nur-lesen-Felder vorhanden und enthaelt beide Felder',
      !!rBlock && rBlock.contains(feld('kbgrp-perm-r-users')) && rBlock.contains(feld('kbgrp-perm-r-groups')));
check('ohne Haken: Nur-lesen-Felder bedienbar', !!rBlock && !gesperrt(rBlock));
check('Lesen-und-Schreiben-Felder liegen NICHT im gesperrten Block',
      !!rBlock && !rBlock.contains(feld('kbgrp-perm-users')) && !rBlock.contains(feld('kbgrp-perm-groups')));
feld('kbgrp-perm-r-alle').click();
check('Haken setzen: Nur-lesen-Felder ausgegraut und gesperrt', gesperrt(rBlock),
      rBlock && rBlock.outerHTML.slice(0, 120));
feld('kbgrp-perm-r-alle').click();
check('Haken entfernen: Nur-lesen-Felder wieder frei', !!rBlock && !gesperrt(rBlock));
feld('kbgrp-perm-r-alle').click();
feld('kbgrp-perm-r-users').value = 'neu.leser';
gesendet.length = 0;
pm.querySelector('#kbgrp-perm-save').click();
await sleep(50);
let patch = gesendet.find((g) => g.methode === 'PATCH');
check('Speichern sendet alle drei Leserfelder',
      !!patch && patch.rumpf.readers_alle === true && patch.rumpf.readers_users === 'neu.leser'
      && patch.rumpf.readers_group === 'CN=Leser,DC=firma,DC=local',
      patch && JSON.stringify(patch.rumpf));
check('… an die Gruppe', !!patch && patch.pfad === '/api/knowledge/groups/vertrieb');

await km._editGroupPermissions('offen');
await sleep(20);
pm = dc.getElementById('kbgrp-perm-modal');
check('Gruppe mit "alle Angemeldeten": Kaestchen gesetzt',
      !!pm && pm.querySelector('#kbgrp-perm-r-alle').checked === true);
check('Gruppe mit "alle Angemeldeten": Nur-lesen-Felder schon beim Oeffnen ausgegraut',
      !!pm && gesperrt(pm.querySelector('#kbgrp-perm-r-felder')));
gesendet.length = 0;
pm.querySelector('#kbgrp-perm-save').click();
await sleep(50);
patch = gesendet.find((g) => g.methode === 'PATCH');
check('unveraendert speichern laesst "alle" an (kein stilles Entziehen)',
      !!patch && patch.rumpf.readers_alle === true, patch && JSON.stringify(patch.rumpf));
w.close();

// ── 2. Gruppenfilter in /chat und /support ─────────────────────────────────
section('2. Gruppenfilter: "ungruppiert" nur mit Recht (kbgroupfilter.js)');
async function eintraege(antwortDaten, mitKbGroups) {
    const d2 = new JSDOM('<!doctype html><body><div id="slot"></div></body>', {
        url: 'https://localhost/chat', runScripts: 'outside-only', pretendToBeVisual: true,
        virtualConsole: new VirtualConsole(),
    });
    const w2 = d2.window;
    w2.localStorage.setItem('jarvis_token', 'testtoken');
    const f2 = (url) => String(url).split('?')[0] === '/api/knowledge/groups'
        ? antwort(antwortDaten) : antwort({ ok: true });
    w2.fetch = f2;
    global.fetch = f2;
    const dateien = ['sitzung.js', 'i18n.js'].concat(mitKbGroups ? ['kbgroups.js'] : []).concat(['kbgroupfilter.js']);
    for (const f of dateien) w2.eval(fs.readFileSync(path.join(ROOT, 'frontend/js', f), 'utf8'));
    const e = await w2.KbGroupFilter.loadEntries();
    w2.close();
    return e.map((x) => x.id);
}
const GR = [{ id: 'a', name: 'A', color: '#111111' }];
for (const mit of [true, false]) {
    const wo = mit ? 'ueber KbGroups' : 'Direktabruf';
    const leser = await eintraege({ ok: true, groups: GR, ungrouped_count: null, darf_ungruppiert: false }, mit);
    const admin = await eintraege({ ok: true, groups: GR, ungrouped_count: 4, darf_ungruppiert: true }, mit);
    const alt = await eintraege({ ok: true, groups: GR, ungrouped_count: 4 }, mit);
    check(`Positivkontrolle (${wo}): Gruppe A wird geladen`, admin.includes('a'), JSON.stringify(admin));
    check(`Leser (${wo}): kein Eintrag "ungruppiert"`, JSON.stringify(leser) === '["a"]', JSON.stringify(leser));
    check(`Admin (${wo}): "ungruppiert" vorhanden`, admin.includes('ungrouped'), JSON.stringify(admin));
    check(`aelteres Backend ohne Feld (${wo}): wie bisher mit "ungruppiert"`,
          alt.includes('ungrouped'), JSON.stringify(alt));
}

// ── 3. Rechte-Matrix ohne Spalte fuer globale Wissenseditoren ──────────────
section('3. Rechte-Matrix (Sicherheit -> Berechtigungen)');
const RMX = fs.readFileSync(path.join(ROOT, 'frontend', 'js', 'rechte_matrix.js'), 'utf8');
const SAD = fs.readFileSync(path.join(ROOT, 'frontend', 'js', 'settings_ad.js'), 'utf8');
const nurCode = (s) => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
check('Positivkontrolle: Matrix kennt die Spalte "login"', /sub:\s*'login'/.test(nurCode(RMX)));
check('keine Spalte "knowledge" mehr', !/sub:\s*'knowledge'/.test(nurCode(RMX)));
check('settings_ad.js liest/schreibt keine globalen Editoren mehr',
      !/ad_knowledge_editors/.test(nurCode(SAD)));

// ── 4. Ort der Gruppenverwaltung (2026-12-01) ─────────────────────────────
// Vorgabe: der Container "Wissensgruppen" zieht von /wissen nach
// Einstellungen -> Wissen; seit 2026-12-02 an 2. Stelle hinter "Statistiken"
// (Reihenfolge aller Container: test_knowledge_sync_ui.js). Gemessen an der
// DOM-Reihenfolge der ECHTEN settings.html (nicht am Markup-Text).
section('4. Wissensgruppen in Einstellungen → Wissen an 2. Stelle');
{
    const html4 = fs.readFileSync(path.join(ROOT, 'frontend', 'settings.html'), 'utf8');
    const d4 = new JSDOM(html4, { url: 'https://localhost/settings', virtualConsole: new VirtualConsole() });
    const reiter = d4.window.document.getElementById('settings-tab-knowledge');
    const kopf = reiter ? [...reiter.querySelectorAll('.kb-section > .kb-section-header h3')]
        .map((h) => h.getAttribute('data-i18n')) : [];
    check('Positivkontrolle: Reiter Wissen mit mindestens 6 Containern', kopf.length >= 6, kopf.join(','));
    const iG = kopf.indexOf('kbgroups.section');
    check('Wissensgruppen stehen an 2. Stelle', iG === 1, kopf.join(','));
    check('… direkt hinter "Statistiken"', iG > 0 && kopf[iG - 1] === 'knowledge.section_stats', kopf[iG - 1]);
    const body = d4.window.document.getElementById('kb-sect-groups-body');
    check('… mit der Gruppenuebersicht im Koerper',
          !!body && !!body.querySelector('#kb-groups-overview') && !!body.querySelector('#kb-groups-files'));
    check('genau EIN #kb-notification auf der Seite (keine doppelte ID)',
          d4.window.document.querySelectorAll('#kb-notification').length === 1);
    const APP = fs.readFileSync(path.join(ROOT, 'frontend', 'js', 'app.js'), 'utf8');
    const kc = APP.slice(APP.indexOf('function _initKbCollapse'), APP.indexOf('function _initSecCollapse'));
    check('Container ist klappbar gebunden (app.js _initKbCollapse)',
          kc.includes("hdr: 'kb-sect-groups-hdr'") && kc.includes("body: 'kb-sect-groups-body'"));
    const WI = fs.readFileSync(path.join(ROOT, 'frontend', 'wissen.html'), 'utf8');
    const dw = new JSDOM(WI, { url: 'https://localhost/wissen', virtualConsole: new VirtualConsole() });
    check('auf /wissen steht kein Gruppen-Container mehr',
          !dw.window.document.getElementById('wi-sec-groups') && !dw.window.document.getElementById('kb-groups-overview'));
    d4.window.close(); dw.window.close();
}

const ok = results.filter((r) => r.ok).length;
const fail = results.length - ok;
BILANZ = true;
console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('❌ ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
