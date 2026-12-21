/* UI-Test: Container "BSI Konformität" unter Einstellungen -> Sicherheit
 * (2026-12-03, Wunsch des Betreibers: eine zentrale Checkliste aller
 * zuschaltbaren Haertungs-Optionen mit Link zum jeweiligen Schalter).
 *
 * Gemessen an der ECHTEN settings.html / app.js / bsi_checkliste.js:
 *   1. Lage und Reihenfolge: Container im Sicherheits-Reiter, die Container
 *      stehen in der Folge Berechtigungen, BSI Konformitaet, Fernzugang,
 *      Root-Freigaben, Angriffspraevention, Zwei-Faktor, Kennwort aendern
 *      (Erinnerungen per Messenger danach, nur bei aktivem Messenger sichtbar).
 *   2. Verdrahtung: Klappen ueber _initSecCollapse (Syntaxbaum von app.js);
 *      jedes Sprungziel jedes Punkts steht genau einmal auf der Seite.
 *   3. Wirkung (jsdom, echtes Modul, Attrappe je Status-Endpunkt mit der
 *      Antwortform des Backends): je Punkt der richtige Zustand; Zustand
 *      "nicht abrufbar" statt "aus", wenn ein Endpunkt scheitert; jede
 *      Adresse wird je Lauf nur einmal gefragt; Zusammenfassung und Badge;
 *      die Festplattenverschluesselung nennt fehlende Platte und Entsperren von Hand
 *      und zaehlt nicht mit; "Öffnen" uebergibt das Zielelement an die
 *      Sprungfunktion der Einstellungssuche.
 *   4. Texte: jeder Punkt hat einen i18n-Schluessel (DE und EN; FR/NL
 *      verlangen test_i18n_fr.js / test_i18n_nl.js).
 *
 * Lauf:  timeout 90 node tests/test_bsi_checkliste_ui.js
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

const quelle = (env, f) => (process.env[env] ? fs.readFileSync(process.env[env], 'utf8') : lies(f));
const HTML = quelle('JARVIS_SETTINGS_PRUEFLING', 'frontend/settings.html');
const APP = quelle('JARVIS_APP_PRUEFLING', 'frontend/js/app.js');
const MODUL = quelle('JARVIS_BSI_PRUEFLING', 'frontend/js/bsi_checkliste.js');
const I18N = quelle('JARVIS_I18N_PRUEFLING', 'frontend/js/i18n.js');

// ── 1. Lage und Reihenfolge ────────────────────────────────────────────────
abschnitt('1. Lage und Reihenfolge an der echten settings.html');
const echt = new JSDOM(HTML).window.document;
const sicherheit = echt.getElementById('settings-tab-security');
if (!sicherheit || !echt.getElementById('sec-sect-ssh-hdr')) {
    console.log('  ✗ ABBRUCH: Sicherheits-Reiter / Fernzugang nicht gefunden (Positivkontrolle)');
    bilanz(2);
}
const hdr = echt.getElementById('sec-sect-bsi-hdr');
pruefe(!!hdr && sicherheit.contains(hdr), 'Kopf #sec-sect-bsi-hdr steht im Sicherheits-Reiter');
const titel = hdr && hdr.querySelector('[data-i18n="bsi.titel"]');
pruefe(!!titel && titel.textContent.trim() === 'BSI Konformität', 'Ueberschrift „BSI Konformität" mit i18n-Schluessel');
pruefe(!!echt.getElementById('bsi-liste') && !!echt.getElementById('bsi-neu'), 'Liste und Knopf „Aktualisieren" vorhanden');
const skript = [...echt.querySelectorAll('script[src]')].filter((s) => /\/static\/js\/bsi_checkliste\.js\?v=\d+/.test(s.getAttribute('src')));
pruefe(skript.length === 1, 'bsi_checkliste.js genau einmal mit Cache-Buster eingebunden', 'gefunden ' + skript.length);

const SOLL = ['sec-sect-ad-hdr', 'sec-sect-bsi-hdr', 'sec-sect-ssh-hdr', 'sec-sect-broker-hdr',
              'sec-sect-incidents-hdr', 'sec-sect-2fa-hdr', 'sec-sect-pw-hdr', 'sec-sect-rem-hdr'];
const ist = [...sicherheit.querySelectorAll('.kb-collapse-header')]
    .filter((h) => h.parentNode && h.parentNode.parentNode && h.parentNode.parentNode.classList.contains('kb-container'))
    .map((h) => h.id);
pruefe(JSON.stringify(ist) === JSON.stringify(SOLL), 'Container-Reihenfolge im Sicherheits-Reiter',
    'ist ' + ist.join(', '));

// ── 2. Verdrahtung ─────────────────────────────────────────────────────────
abschnitt('2. Verdrahtung');
let secCollapse = null;
const ast = acorn.parse(APP, { ecmaVersion: 'latest', sourceType: 'script' });
(function lauf(n) {
    if (!n || typeof n !== 'object') return;
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === '_initSecCollapse') secCollapse = n;
    for (const k of Object.keys(n)) {
        const v = n[k];
        if (Array.isArray(v)) v.forEach(lauf); else if (v && typeof v.type === 'string') lauf(v);
    }
})(ast);
pruefe(!!secCollapse, 'app.js hat _initSecCollapse (Positivkontrolle)');
const hdrLiterale = [];
(function lauf(n) {
    if (!n || typeof n !== 'object') return;
    if (n.type === 'Property' && n.key && (n.key.name === 'hdr' || n.key.value === 'hdr') && n.value.type === 'Literal') hdrLiterale.push(n.value.value);
    for (const k of Object.keys(n)) {
        const v = n[k];
        if (Array.isArray(v)) v.forEach(lauf); else if (v && typeof v.type === 'string') lauf(v);
    }
})(secCollapse);
pruefe(hdrLiterale.includes('sec-sect-bsi-hdr'), 'Container klappt ueber _initSecCollapse');

// ── 3. Wirkung ─────────────────────────────────────────────────────────────
abschnitt('3. Wirkung (jsdom, echtes Modul)');

// Antwortformen wie in backend/main.py bzw. wie die Module sie lesen
function antworten(variante) {
    const v = variante || {};
    return {
        '/api/broker/ssh/status': v.ssh || { ok: true, sshd: { passwordauthentication: 'no', kbdinteractiveauthentication: 'no' }, netze: '192.0.2.0/24' },
        '/api/broker/rdp/status': v.rdp || { ok: true, erlaubt: true },
        '/api/security/egress': v.egress || { ok: true, configured: true, nft_active: true },
        '/api/broker/ausgang/status': v.ausgang || { ok: true, skript: true, konfiguration: 'x', geladen: true, policy: 'accept' },
        '/api/broker/status': v.broker || { ok: true, mode: 'broker', separated: true },
        '/api/security/unattended': v.unatt || { ok: false, enabled: true },
        '/api/security/updates': v.upd || { ok: true, pakete: [], aide: { eingerichtet: true, zustand: { zustand: 'offen', offen_anzahl: 7 } } },
        '/api/broker/grub/status': v.grub || { ok: true, eingerichtet: false },
        '/api/broker/code/status': v.code || { ok: true, an: true, wirksam: true },
        '/api/broker/platte/status': v.platte || { ok: true, platte: true, an: true, umstellung: '', modus: 'passphrase' },
        '/api/security/sandbox': v.sandbox || { ok: true, active: true, h10: { auch_admins: true } },
        '/api/security/incidents': v.guard || { ok: true, enabled: true, heuristic: true, llm: false },
        '/api/broker/mailversand/status': v.mail || { ok: true, installiert: true, versand_an: true, quellen: ['aide', 'system'] },
        '/api/anonymisierer/zustand': v.anonym || { aktiv: true, pflicht: false, vorgabe_chat: true, vorgabe_sensibel: false },
    };
}
const ERWARTET = {
    ssh_schluessel: 'an', ssh_netze: 'an', rdp: 'aus', egress: 'an', ausgang: 'teil', broker: 'an',
    unattended: 'teil', aide: 'teil', grub: 'aus', code: 'an', platte: 'an',
    sandbox: 'an', sandbox_admins: 'an', guard: 'an', mail: 'teil', anonym: 'teil',
};

const { ausschnitt } = require('./lib/seite_ausschnitt');
const ZIELE = ['sec-sect-ssh-hdr', 'rdp-schalter', 'fw-egress', 'ausgangsfilter', 'sec-sect-broker-hdr',
               'prof-sect-pakete-hdr', 'sec-aide', 'prof-sub-grub-hdr', 'prof-sub-code-hdr', 'prof-sub-platte-hdr',
               'sec-sandbox-status', 'sec-sandbox-admins-zeile', 'sec-sect-incidents-hdr', 'prof-sect-mail-hdr',
               'anadm-pflicht'];
const AUS = ausschnitt(HTML, ['sec-sect-bsi-hdr', 'sec-sect-bsi-body'].concat(ZIELE), {});
if (AUS.fehlend && AUS.fehlend.length) {
    // Ein fehlendes Ziel ist ein Befund (Link ins Leere), kein Pruefstandfehler
    pruefe(false, 'alle Sprungziele stehen im Markup', 'fehlend: ' + AUS.fehlend.join(', '));
}

function baue(variante, fetchFehler) {
    const w = new JSDOM(AUS.html, { url: 'https://x.test/settings', runScripts: 'outside-only' }).window;
    const abrufe = [];
    const daten = antworten(variante);
    w.fetch = (url) => {
        const pfad = String(url).split('?')[0];
        abrufe.push(pfad);
        if (fetchFehler && fetchFehler.includes(pfad)) return Promise.reject(new Error('netz'));
        const d = daten[pfad];
        return Promise.resolve({ ok: !!d, status: d ? 200 : 404, json: () => Promise.resolve(d || null) });
    };
    w.eval(lies('frontend/js/sitzung.js'));
    w.eval(I18N + '\n' + lies('frontend/js/i18n_fr.js') + '\n' + lies('frontend/js/i18n_nl.js'));
    w.eval(MODUL);
    return { w, abrufe };
}
const warte = () => new Promise((r) => setTimeout(r, 30));

(async function () {
    const { w, abrufe } = baue();
    await warte();  // jsdom steht direkt nach dem Aufbau auf 'loading', init haengt an DOMContentLoaded
    const B = w.BsiCheckliste;
    if (!B || !w.document.getElementById('bsi-liste')) { console.log('  ✗ ABBRUCH: Modul nicht geladen (Positivkontrolle)'); bilanz(2); }
    const PUNKTE = B.PUNKTE.map((p) => p.id);
    pruefe(JSON.stringify(PUNKTE.slice().sort()) === JSON.stringify(Object.keys(ERWARTET).sort()),
        'Punkte der Liste = erwartete Punkte', PUNKTE.join(','));

    // Vor dem Laden: Kreis statt Punkt ("wird geprueft")
    const zeileVorher = w.document.querySelector('[data-bsi-id="ssh_netze"]');
    pruefe(!!zeileVorher && zeileVorher.getAttribute('data-bsi-z') === 'laeuft' && !!zeileVorher.querySelector('.jv-pkg-spin'),
        'vor dem Ergebnis: drehender Kreis, kein Zustandspunkt');

    B.laden();
    await warte();
    for (const [id, z] of Object.entries(ERWARTET)) {
        const zl = w.document.querySelector('[data-bsi-id="' + id + '"]');
        pruefe(!!zl && zl.getAttribute('data-bsi-z') === z, 'Zustand ' + id + ' = ' + z, zl ? zl.getAttribute('data-bsi-z') : 'Zeile fehlt');
    }
    const aideTxt = w.document.querySelector('[data-bsi-id="aide"] .bsi-zustand');
    pruefe(!!aideTxt && /7/.test(aideTxt.textContent), 'AIDE nennt die Zahl nicht erklaerter Aenderungen', aideTxt && aideTxt.textContent);

    const n = B.PUNKTE.filter((p) => !p.geplant).length;
    const aktiv = Object.values(ERWARTET).filter((z) => z === 'an').length;
    const summe = w.document.getElementById('bsi-summe').textContent;
    pruefe(summe.indexOf(aktiv + ' von ' + n) >= 0, 'Zusammenfassung „' + aktiv + ' von ' + n + ' aktiv"', summe);
    const badge = w.document.getElementById('bsi-badge');
    pruefe(badge.textContent === aktiv + ' / ' + n && badge.classList.contains('warn') && badge.style.display !== 'none',
        'Badge im Kopf zeigt den Stand (warn, solange nicht alles aktiv)', badge.textContent + ' ' + badge.className);

    const urls = [...new Set(B.PUNKTE.filter((p) => !p.geplant).map((p) => p.url))];
    pruefe(abrufe.length === urls.length, 'jede Adresse je Lauf nur einmal gefragt', abrufe.length + ' Abrufe fuer ' + urls.length + ' Adressen');

    const platte = B.PUNKTE.find((p) => p.id === 'platte');
    const wertung = (d) => { const e = platte.werten(d); return e.z + (e.text ? ':' + e.text : ''); };
    pruefe(/^an:aktiv, .*von Hand/.test(wertung({ ok: true, platte: true, an: true, modus: 'passphrase' })), 'Festplattenverschluesselung ohne TPM: aktiv, aber von Hand zu entsperren');
    pruefe(wertung({ ok: true, platte: true, an: true, modus: 'tpm' }) === 'an', '… mit TPM: aktiv');
    pruefe(/^teil/.test(wertung({ ok: true, platte: true, an: true, umstellung: 'an' })), '… mitten in der Umstellung: teilweise');
    pruefe(/^aus:keine eigene/.test(wertung({ ok: true, platte: false })), '… ohne Datenplatte: aus, mit Grund');

    // Jeder andere Punkt hat einen Link, und sein Ziel steht auf der Seite
    for (const p of B.PUNKTE.filter((x) => !x.geplant)) {
        pruefe(echt.querySelectorAll('[id="' + p.ziel + '"]').length === 1, 'Ziel von ' + p.id + ' (#' + p.ziel + ') genau einmal auf der Seite');
    }

    // "Öffnen" uebergibt das Element an die Einstellungssuche
    let erhalten = null;
    w.SettingsSearch = { zumElement: (el) => { erhalten = el; return true; } };
    const knopf = w.document.querySelector('[data-bsi-id="ssh_netze"] [data-bsi-ziel]');
    knopf && knopf.click();
    pruefe(!!erhalten && erhalten.id === 'sec-sect-ssh-hdr', '„Öffnen" springt per SettingsSearch.zumElement zum Fernzugang',
        erhalten ? erhalten.id : 'nicht aufgerufen');
    w.close();

    // Ein scheiternder Endpunkt ist "nicht abrufbar", nie "aus"
    const f = baue(null, ['/api/broker/grub/status', '/api/broker/rdp/status']);
    f.w.BsiCheckliste.laden();
    await warte();
    for (const id of ['grub', 'rdp']) {
        const zl = f.w.document.querySelector('[data-bsi-id="' + id + '"]');
        pruefe(!!zl && zl.getAttribute('data-bsi-z') === 'unbekannt', id + ': gescheiterte Abfrage = „nicht abrufbar"', zl && zl.getAttribute('data-bsi-z'));
    }
    f.w.close();

    // AIDE: der Schalter "Integritaetspruefung aktiv" entscheidet vor dem Zustand
    // (ECHT 2026-12-21: ausgeschaltet, Zeile meldete "an"); fehlt das Feld = an
    for (const [fall, a, z] of [
        ['ausgeschaltet, nichts offen', { eingerichtet: true, aktiv: false, zustand: { zustand: 'unveraendert' } }, 'aus'],
        ['ausgeschaltet, alter Zustand offen', { eingerichtet: true, aktiv: false, zustand: { zustand: 'offen', offen_anzahl: 3 } }, 'aus'],
        ['eingeschaltet, nichts offen', { eingerichtet: true, aktiv: true, zustand: { zustand: 'unveraendert' } }, 'an'],
        ['Feld fehlt (aelterer Broker)', { eingerichtet: true, zustand: { zustand: 'unveraendert' } }, 'an'],
    ]) {
        const b = baue({ upd: { ok: true, pakete: [], aide: a } });
        b.w.BsiCheckliste.laden();
        await warte();
        const zl = b.w.document.querySelector('[data-bsi-id="aide"]');
        pruefe(!!zl && zl.getAttribute('data-bsi-z') === z, 'aide (' + fall + ') = ' + z,
            zl ? zl.getAttribute('data-bsi-z') : 'Zeile fehlt');
        b.w.close();
    }

    // Anonymisierer: Skill aus = "aus" (mit Grund), Vorgabe aus ohne Pflicht = "aus"
    for (const [fall, d, z, muster] of [
        ['Skill aus', { aktiv: false, pflicht: false, vorgabe_chat: false, vorgabe_sensibel: false }, 'aus', /ausgeschaltet/],
        ['weder Pflicht noch Vorgabe', { aktiv: true, pflicht: false, vorgabe_chat: false, vorgabe_sensibel: false }, 'aus', null],
        ['Vorgabe an, keine Pflicht', { aktiv: true, pflicht: false, vorgabe_chat: true, vorgabe_sensibel: true }, 'teil', /Vorgabe/],
        ['Pflicht, aber nur externe Modelle', { aktiv: true, pflicht: true, vorgabe_chat: true, vorgabe_sensibel: true, nur_extern: true }, 'teil', /extern/],
    ]) {
        const a = baue({ anonym: d });
        a.w.BsiCheckliste.laden();
        await warte();
        const zl = a.w.document.querySelector('[data-bsi-id="anonym"]');
        const txt = zl ? zl.querySelector('.bsi-zustand').textContent : '';
        pruefe(!!zl && zl.getAttribute('data-bsi-z') === z && (!muster || muster.test(txt)),
            'anonym (' + fall + ') = ' + z, zl ? zl.getAttribute('data-bsi-z') + ' „' + txt + '"' : 'Zeile fehlt');
        a.w.close();
    }

    // Gegenrichtung: alles gehaertet -> Badge ok, Zaehler voll
    const voll = baue({
        rdp: { ok: true, erlaubt: false },
        ausgang: { ok: true, skript: true, geladen: true, policy: 'drop' },
        unatt: { ok: true, enabled: true },
        upd: { ok: true, aide: { eingerichtet: true, zustand: { zustand: 'unveraendert' } } },
        grub: { ok: true, eingerichtet: true },
        mail: { ok: true, installiert: true, versand_an: true },
        anonym: { aktiv: true, pflicht: true, vorgabe_chat: true, vorgabe_sensibel: true, nur_extern: false },
    });
    voll.w.BsiCheckliste.laden();
    await warte();
    const vb = voll.w.document.getElementById('bsi-badge');
    pruefe(vb.textContent === n + ' / ' + n && vb.classList.contains('ok'), 'alles gehaertet: Badge ' + n + ' / ' + n + ' (ok)', vb.textContent + ' ' + vb.className);
    voll.w.close();

    // ── 4. Texte ───────────────────────────────────────────────────────────
    abschnitt('4. Texte');
    for (const id of PUNKTE) {
        const k = "'bsi.p_" + id + "':";
        const anz = I18N.split(k).length - 1;
        pruefe(anz === 2, 'i18n bsi.p_' + id + ' in DE und EN', anz + 'x');
    }
    bilanz();
})().catch((e) => { console.log('  ✗ ABBRUCH: ' + (e && e.stack || e)); bilanz(2); });
