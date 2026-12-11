/* UI-Test: Container "Firewall" unter KI & System (2026-11-28, Wunsch des
 * Betreibers: alle Firewall-Funktionen an einer Stelle).
 *
 * Darin stehen die Internet-Sperre fuer Benutzer ohne Internet-Freigabe
 * (bis dahin Sicherheit -> Berechtigungen), der Ausgangsfilter und der
 * Schalter "RDP erlauben" (bis dahin System-Einstellungen). Die erlaubten
 * Netze fuer SSH bleiben auf Entscheid des Betreibers beim Fernzugang (SSH)
 * im Sicherheits-Reiter – auch das wird gemessen.
 *
 * Gemessen werden Eigenschaften, an der ECHTEN settings.html / app.js:
 *   1. Lage: Container im Reiter KI & System, eigener Kopf mit i18n-Schluessel,
 *      zugeklappt; darin die drei Gruppen mit ihren Bedienelementen; keine
 *      ihrer ids steht noch im Sicherheits-Reiter oder doppelt auf der Seite;
 *      die SSH-Netze stehen weiter im Fernzugang.
 *   2. Verdrahtung (Syntaxbaum von app.js): der Container klappt ueber
 *      _initProfilesCollapse (gemerkter Zustand), und JEDE Stelle, die
 *      onShowUnattended ruft (Klick auf den Reiter UND das voreingestellte
 *      Oeffnen ohne Klick), ruft im selben Block auch onShowFirewall.
 *   3. Wirkung (jsdom, Ausschnitt des Containers, echte security_incidents.js):
 *      onShowFirewall laedt den Status der Internet-Sperre ohne Live-Test,
 *      "Status pruefen" fragt mit Live-Test, ein Sprachwechsel laedt neu;
 *      der Sicherheits-Reiter (onShow) fragt die Sperre nicht mehr ab.
 *   4. Texte: neue Schluessel in DE/EN/FR/NL; der Hinweis verweist nicht mehr
 *      auf eine "Tabelle oben", die es am neuen Ort nicht gibt.
 *
 * Lauf:  timeout 90 node tests/test_firewall_container_ui.js
 * Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
require('./lib/bilanz')();

const ROOT = path.resolve(__dirname, '..');
const lies = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
let ok = 0, fail = 0;

function pruefe(bed, text, detail) {
    if (bed) { ok++; console.log('  ✓ ' + text); }
    else { fail++; console.log('  ✗ ' + text + (detail ? ' – ' + detail : '')); }
}
function abschnitt(t) { console.log('\n' + t); }
function bilanz(code) {
    console.log('\n' + '='.repeat(62));
    console.log('  ' + ok + ' OK, ' + fail + ' FAIL');
    console.log('='.repeat(62));
    process.exit(code === undefined ? (fail ? 1 : 0) : code);
}
const wachhund = require('./lib/wachhund')(() => { console.log('  ✗ ABBRUCH: Wachhund nach 60 s'); bilanz(2); }, 60000);
wachhund.unref && wachhund.unref();

// Gegenprobe (tests/gegen_firewall_container_ui.py) schiebt sabotierte KOPIEN unter
const quelle = (env, f) => (process.env[env] ? fs.readFileSync(process.env[env], 'utf8') : lies(f));
const HTML = quelle('JARVIS_SETTINGS_PRUEFLING', 'frontend/settings.html');
const APP = quelle('JARVIS_APP_PRUEFLING', 'frontend/js/app.js');
const SECINC = quelle('JARVIS_SECINC_PRUEFLING', 'frontend/js/security_incidents.js');
const I18N = quelle('JARVIS_I18N_PRUEFLING', 'frontend/js/i18n.js');

// Die Bedienelemente je Gruppe (ids, die die Module verdrahten)
const GRUPPEN = {
    // Ein/Aus seit 2026-11-29 ueber den Schalter (sec-egress-an, af-an) wie bei RDP
    'fw-egress': ['sec-egress-an', 'sec-egress-status', 'sec-egress-setup', 'sec-egress-verify',
                  'sec-egress-result', 'sec-fwdoc-btn'],
    'ausgangsfilter': ['af-an', 'af-status', 'af-modus', 'af-freigaben', 'af-pruefen', 'af-speichern', 'af-result'],
    'rdp-schalter': ['rdp-erlaubt', 'rdp-status', 'rdp-schliessen', 'rdp-result'],
};

// ── 1. Lage im Markup ──────────────────────────────────────────────────────
abschnitt('1. Lage an der echten settings.html');
const echt = new JSDOM(HTML).window.document;
const reiter = echt.getElementById('settings-tab-profiles');
const sicherheit = echt.getElementById('settings-tab-security');
const hdr = echt.getElementById('prof-sect-fw-hdr');
const body = echt.getElementById('prof-sect-fw-body');
// Positivkontrolle: die beiden Reiter gibt es, sonst ist jede "steht nicht in"-Pruefung trivial wahr
if (!reiter || !sicherheit || !echt.getElementById('sec-sect-ssh-body')) {
    console.log('  ✗ ABBRUCH: Reiter KI & System / Sicherheit / SSH-Container nicht gefunden (Positivkontrolle)');
    bilanz(2);
}
const sektion = hdr ? hdr.closest('.kb-section') : null;
pruefe(!!sektion && !!body && sektion.contains(body) && reiter.contains(sektion),
       'Container "Firewall" mit Kopf und Koerper steht im Reiter KI & System');
const h3 = hdr ? hdr.querySelector('h3') : null;
pruefe(!!h3 && h3.getAttribute('data-i18n') === 'profile.section_firewall' && h3.textContent.trim() === 'Firewall',
       'Kopf heisst "Firewall" und traegt den i18n-Schluessel', h3 && h3.outerHTML);
pruefe(!!hdr && hdr.classList.contains('kb-collapse-header') && hdr.classList.contains('is-collapsed')
       && !!echt.getElementById('prof-sect-fw-tog') && !!body && body.style.display === 'none',
       'Container startet zugeklappt (wie die Nachbarn)');
// Seit 2026-12-11 steht jede Gruppe in einem eigenen, einzeln klappbaren
// Unter-Container (.kb-unterabschnitt wie in den System-Einstellungen); dessen
// Kopf traegt die Ueberschrift, die Gruppe selbst keine zweite.
const UNTER = { 'fw-egress': ['egress', 'fw.egress_titel'], 'rdp-schalter': ['rdp', 'rdp.titel'], 'ausgangsfilter': ['af', 'af.titel'] };
const unterReihe = body ? Array.from(body.querySelectorAll(':scope > .kb-unterabschnitt'))
    .map((u) => { const h = u.querySelector(':scope > .kb-collapse-header'); return h ? h.id : '?'; }) : [];
pruefe(unterReihe.join(',') === 'prof-sub-egress-hdr,prof-sub-rdp-hdr,prof-sub-af-hdr',
       'drei Unter-Container in dieser Reihenfolge: Internet-Sperre, RDP, Ausgangsfilter', unterReihe.join(','));
pruefe(!!body && body.querySelectorAll(':scope > .tuning-group').length === 0, 'keine Gruppe steht mehr lose im Container');
for (const [gid, ids] of Object.entries(GRUPPEN)) {
    const g = echt.getElementById(gid);
    const [k, key] = UNTER[gid];
    const uh = echt.getElementById('prof-sub-' + k + '-hdr'), ub = echt.getElementById('prof-sub-' + k + '-body');
    const h4 = uh ? uh.querySelector('h4') : null;
    pruefe(!!g && !!body && !!ub && body.contains(ub) && ub.contains(g) && g.classList.contains('tuning-group')
           && !!h4 && h4.getAttribute('data-i18n') === key && !g.querySelector('.tuning-group-title')
           && uh.classList.contains('is-collapsed') && ub.style.display === 'none' && !!echt.getElementById('prof-sub-' + k + '-tog'),
           'Gruppe #' + gid + ' steht zugeklappt im Unter-Container mit Ueberschrift ' + key);
    const fehlt = ids.filter((id) => !(g && g.contains(echt.getElementById(id))));
    pruefe(fehlt.length === 0, '  … mit ihren Bedienelementen', fehlt.join(', '));
}
const alleIds = [].concat(Object.keys(GRUPPEN), ...Object.values(GRUPPEN));
const doppelt = alleIds.filter((id) => echt.querySelectorAll('[id="' + id + '"]').length !== 1);
pruefe(doppelt.length === 0, 'jede dieser ids steht GENAU einmal auf der Seite', doppelt.join(', '));
const imSicher = alleIds.filter((id) => sicherheit.contains(echt.getElementById(id)));
pruefe(imSicher.length === 0, 'keine davon steht noch im Sicherheits-Reiter', imSicher.join(', '));
pruefe(!echt.querySelector('details.sec-sub[data-sub="egress"]'),
       'der alte Unter-Container "Internet-Sperre" der Berechtigungen ist weg');
const tuning = echt.getElementById('prof-sect-tuning-body');
pruefe(!!tuning && !tuning.querySelector('#rdp-schalter, #ausgangsfilter'),
       'RDP und Ausgangsfilter stehen nicht mehr in den System-Einstellungen');
// Entscheid des Betreibers 2026-11-28: SSH-Netze bleiben beim Fernzugang (SSH)
const ssh = echt.getElementById('sec-sect-ssh-body');
pruefe(['sec-ssh-netze-liste', 'sec-ssh-n-test', 'sec-ssh-netz-neu'].every((id) => ssh.contains(echt.getElementById(id)))
       && !(body && body.querySelector('[id^="sec-ssh-"]')),
       'die erlaubten Netze fuer SSH bleiben im Fernzugang (SSH)');

// ── 2. Verdrahtung in app.js (Syntaxbaum) ───────────────────────────────────
abschnitt('2. Verdrahtung in app.js (Syntaxbaum)');
let ast;
try { ast = acorn.parse(APP, { ecmaVersion: 'latest', sourceType: 'script' }); }
catch (e) { console.log('  ✗ ABBRUCH: app.js nicht parsebar: ' + e.message); bilanz(2); }
function laufe(n, f, eltern) {
    if (!n || typeof n.type !== 'string') return;
    f(n, eltern);
    const neu = eltern.concat([n]);
    for (const k of Object.keys(n)) {
        const v = n[k];
        if (Array.isArray(v)) v.forEach((x) => laufe(x, f, neu));
        else if (v && typeof v.type === 'string') laufe(v, f, neu);
    }
}
const istAufruf = (n, name) => n.type === 'CallExpression' && n.callee.type === 'MemberExpression'
    && !n.callee.computed && n.callee.property.name === name;
let collapseDrin = false, collapseGefunden = false;
const unterDrin = {};
const unattBloecke = [], fwBloecke = [];
laufe(ast, (n, eltern) => {
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === '_initProfilesCollapse') {
        collapseGefunden = true;
        laufe(n.body, (m) => {
            if (m.type !== 'ObjectExpression') return;
            const w = {};
            m.properties.forEach((p) => { if (p.key && p.value && p.value.type === 'Literal') w[p.key.name] = p.value.value; });
            if (w.hdr === 'prof-sect-fw-hdr' && w.body === 'prof-sect-fw-body' && w.tog === 'prof-sect-fw-tog') collapseDrin = true;
            ['egress', 'rdp', 'af'].forEach((k) => {
                if (w.hdr === 'prof-sub-' + k + '-hdr' && w.body === 'prof-sub-' + k + '-body' && w.tog === 'prof-sub-' + k + '-tog') unterDrin[k] = true;
            });
        }, []);
    }
    // Der Block, in dem ein Aufruf als Anweisung steht (naechster BlockStatement-Vorfahr)
    const block = () => { for (let i = eltern.length - 1; i >= 0; i--) if (eltern[i].type === 'BlockStatement') return eltern[i]; return null; };
    if (istAufruf(n, 'onShowUnattended')) unattBloecke.push(block());
    if (istAufruf(n, 'onShowFirewall')) fwBloecke.push(block());
}, []);
pruefe(collapseGefunden, 'Positivkontrolle: _initProfilesCollapse gefunden');
pruefe(collapseDrin, 'der Container klappt ueber _initProfilesCollapse (gemerkter Zustand)');
pruefe(['egress', 'rdp', 'af'].every((k) => unterDrin[k]), 'jeder Unter-Container klappt ueber _initProfilesCollapse',
       Object.keys(unterDrin).join(','));
pruefe(unattBloecke.length >= 2, 'Positivkontrolle: onShowUnattended an mindestens zwei Stellen (Klick + Oeffnen)',
       String(unattBloecke.length));
const ohne = unattBloecke.filter((b) => !b || fwBloecke.indexOf(b) < 0);
pruefe(ohne.length === 0, 'jede Stelle, die onShowUnattended ruft, ruft im selben Block onShowFirewall',
       ohne.length + ' von ' + unattBloecke.length + ' ohne');

// ── 3. Wirkung: Laden der Internet-Sperre ───────────────────────────────────
abschnitt('3. Wirkung (jsdom, Ausschnitt des Containers)');
const { ausschnitt } = require('./lib/seite_ausschnitt');
const AUS = ausschnitt(HTML, ['prof-sect-fw-body'], {});
if (AUS.fehlend.length) { console.log('  ✗ ABBRUCH: Ausschnitt ohne ' + AUS.fehlend.join(', ')); bilanz(2); }
// Antwortform wie GET /api/security/egress in main.py
const STAND = { ok: true, configured: true, user_exists: true, user: 'jarvis_sandbox_noinet', uid: 1001,
                nft_active: true, service_enabled: true, resolvers: ['192.0.2.53'] };
function baue() {
    const w = new JSDOM(AUS.html, { url: 'https://x.test/settings', runScripts: 'outside-only' }).window;
    const rufe = [];
    w.fetch = (url, o) => {
        rufe.push({ url: String(url), pfad: String(url).split('?')[0], methode: (o && o.method) || 'GET' });
        const rumpf = String(url).split('?')[0] === '/api/security/egress' ? STAND : { ok: true };
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(rumpf) });
    };
    w.confirm = () => true;
    w.eval(lies('frontend/js/sitzung.js'));
    // EIN eval: die const _I18N aus i18n.js gilt sonst nicht in den Folgedateien
    w.eval(I18N + '\n' + lies('frontend/js/i18n_fr.js') + '\n' + lies('frontend/js/i18n_nl.js'));
    w.eval(lies('frontend/js/icons.js'));
    w.eval(SECINC);
    return { w, d: w.document, rufe };
}
const warte = (ms) => new Promise((r) => setTimeout(r, ms || 80));
const egress = (rufe) => rufe.filter((r) => r.pfad === '/api/security/egress');

(async () => {
    let s = baue();
    pruefe(!!s.w.SecurityIncidents && typeof s.w.SecurityIncidents.onShowFirewall === 'function',
           'Modul geladen, Einstieg onShowFirewall vorhanden');
    if (!s.w.SecurityIncidents || typeof s.w.SecurityIncidents.onShowFirewall !== 'function') {
        // ohne Einstieg ist Abschnitt 3 nicht messbar – das ist ein Befund, kein Abbruch
        bilanz(1);
    }
    s.w.SecurityIncidents.onShowFirewall();
    await warte();
    const e1 = egress(s.rufe);
    pruefe(e1.length === 1 && !/live=1/.test(e1[0].url), 'laedt den Status der Internet-Sperre, OHNE Live-Test',
           e1.map((r) => r.url).join(', ') || '(kein Abruf)');
    const st = s.d.getElementById('sec-egress-status').textContent;
    pruefe(/Firewall-Regel aktiv/.test(st) && !/Status wird geladen/.test(st), 'Status steht im Container', st.slice(0, 100));
    s.d.getElementById('sec-egress-verify').click();
    await warte();
    pruefe(egress(s.rufe).some((r) => /live=1/.test(r.url)), '"Status prüfen" fragt mit Live-Test (Knopf verdrahtet)');
    const vorher = egress(s.rufe).length;
    s.w.setLang('en');
    await warte();
    pruefe(egress(s.rufe).length > vorher, 'Sprachwechsel laedt die Internet-Sperre neu',
           (egress(s.rufe).length - vorher) + ' Abrufe');
    pruefe(/Firewall rule active/.test(s.d.getElementById('sec-egress-status').textContent),
           '… und der Status steht danach englisch', s.d.getElementById('sec-egress-status').textContent.slice(0, 80));
    s.w.close();

    // Der Sicherheits-Reiter fragt die Sperre nicht mehr ab (sie steht dort nicht mehr)
    s = baue();
    s.w.SecurityIncidents.onShow();
    await warte();
    pruefe(s.rufe.length > 0, 'Positivkontrolle: onShow des Sicherheits-Reiters ruft ueberhaupt etwas ab',
           String(s.rufe.length));
    pruefe(egress(s.rufe).length === 0, 'onShow des Sicherheits-Reiters fragt die Internet-Sperre NICHT mehr ab',
           egress(s.rufe).map((r) => r.url).join(', '));
    s.w.close();

    // ── 4. Texte ───────────────────────────────────────────────────────────
    abschnitt('4. Texte in DE/EN/FR/NL');
    const w = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://x.test/', runScripts: 'outside-only' }).window;
    w.eval(I18N + '\n' + lies('frontend/js/i18n_fr.js') + '\n' + lies('frontend/js/i18n_nl.js')
           + '\nwindow.__I = _I18N;');
    const I = w.__I;
    pruefe(!!I && !!I.de && !!I.en && !!I.fr && !!I.nl, 'Positivkontrolle: Woerterbuecher DE/EN/FR/NL geladen');
    if (!I || !I.de) bilanz(2);
    const leer = [];
    ['profile.section_firewall', 'fw.egress_titel'].forEach((k) => ['de', 'en', 'fr', 'nl'].forEach((l) => {
        if (!I[l][k]) leer.push(l + ':' + k);
    }));
    pruefe(leer.length === 0, 'neue Schluessel in allen vier Sprachen', leer.join(', '));
    const kopf4 = echt.querySelector('#prof-sub-egress-hdr h4');
    const t4 = kopf4 ? kopf4.getAttribute('data-i18n') : '';
    pruefe(t4 === 'fw.egress_titel', 'Ueberschrift der Internet-Sperre benutzt den neuen Schluessel', t4);
    const alt = ['de', 'en', 'fr', 'nl'].filter((l) => /Tabelle oben|table above|tableau ci-dessus|tabel hierboven/
        .test(I[l]['security.eg_intro'] || ''));
    pruefe(alt.length === 0, 'der Hinweis der Internet-Sperre verweist nicht mehr auf eine "Tabelle oben"', alt.join(', '));
    const b33 = ['de', 'en', 'fr', 'nl'].filter((l) => !/Firewall|Pare-feu/.test(I[l]['secdoc.b33'] || '')
        || /Berechtigungen →|Permissions →|Autorisations →|Rechten →/.test(I[l]['secdoc.b33'] || ''));
    pruefe(b33.length === 0, 'die Funktionsbeschreibung nennt den neuen Ort (KI & System → Firewall)', b33.join(', '));
    w.close();
    bilanz();
})().catch((e) => { console.log('  ✗ ABBRUCH: ' + (e && e.stack || e)); bilanz(2); });
