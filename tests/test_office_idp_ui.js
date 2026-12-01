#!/usr/bin/env node
/**
 * Office-Add-ins (Outlook, Excel): Anmeldung ueber das Firmenkonto (IdP).
 *
 * Gemessen wird der ABLAUF, nicht der Quelltext: die ECHTE taskpane.html, die
 * ECHTEN Module (sitzung.js, i18n.js, office_idp.js, addin.js bzw. excel.js)
 * laufen in jsdom gegen eine Office-Attrappe mit Dialog-API und eine
 * fetch-Attrappe, die ueber den PFAD routet.
 *
 * Zusagen:
 *   - Knopf nur bei {aktiv:true} UND Dialog-API; sonst Maske exakt wie bisher.
 *   - ad_modus "fallback": Kennwortmaske eingeklappt, Link klappt auf;
 *     "zusaetzlich": Maske offen, kein Link.
 *   - Klick oeffnet den Dialog auf /api/login/oidc/start mit app, challenge,
 *     zustand; challenge == SHA-256(verifier) (nachgerechnet beim Einloesen).
 *   - Eine Nachricht mit fremdem zustand wird verworfen (kein Einloesen).
 *   - fehler -> uebersetzter Text, Kennwortmaske offen.
 *   - Erfolg -> app-einloesen {code, verifier} -> Token gespeichert -> derselbe
 *     Folgeweg wie nach der Kennwortanmeldung (/api/me -> Anwendung).
 *   - Einloesen scheitert -> Text, Maske offen, Knopf wieder frei.
 *   - Fenster selbst geschlossen (12006) -> kein Fehlertext, Knopf frei.
 *   - Outlook (seit 2026-12-01): scheitert die kennwortlose Anmeldung, oeffnet
 *     sich der Dialog OHNE Klick – einmal je Lauf, nicht nach Abmeldung, nicht
 *     bei gesetztem Merker (selbst geschlossen/abgelehnt/dauerhafter Fehler);
 *     im Browser mit Rueckfrage (promptBeforeOpen), am PC ohne. Excel nie.
 *   - Outlook schickt beim Einloesen sein Exchange-Token mit (addin_token),
 *     Excel nicht.
 *
 *   node tests/test_office_idp_ui.js        Exit 0 gruen, 1 Befund, 2 konnte nicht laufen
 *
 * Fuer die Gegenprobe lassen sich die Quellen umlenken (OFFICE_IDP_JS,
 * ADDIN_JS, EXCEL_JS, ADDIN_HTML, EXCEL_HTML) – sabotiert werden KOPIEN.
 */
require('./lib/bilanz')();

const fs = require('fs');
const path = require('path');
const nodeCrypto = require('crypto');
const { TextEncoder } = require('util');

let ok = 0, fail = 0;
const pruefe = (b, t, d) => {
    if (b) { ok++; console.log('  ✓ ' + t); }
    else { fail++; console.log('  ✗ ' + t + (d !== undefined ? ' – ' + d : '')); }
};
const abschnitt = (t) => console.log('\n=== ' + t + ' ===');
const abbruch = (t) => { console.log('ABBRUCH (konnte nicht laufen): ' + t); process.exit(2); };

const ROOT = path.resolve(__dirname, '..');
const lies = (umg, rel) => fs.readFileSync(process.env[umg] || path.join(ROOT, rel), 'utf8');
const { JSDOM } = require('./lib/jsdom_laden')();

const QUELLEN = {
    sitzung: lies('SITZUNG_JS', 'frontend/js/sitzung.js'),
    icons: lies('ICONS_JS', 'frontend/js/icons.js'),
    i18n: lies('I18N_JS', 'frontend/js/i18n.js'),
    idp: lies('OFFICE_IDP_JS', 'frontend/js/office_idp.js'),
};
const ADDINS = {
    outlook: { p: 'ad', html: lies('ADDIN_HTML', 'frontend/addin/taskpane.html'),
               js: lies('ADDIN_JS', 'frontend/addin/addin.js'),
               url: 'https://jarvis.test/addin/taskpane.html', app: 'ad-app',
               recht: 'email', host: {} },
    excel: { p: 'xl', html: lies('EXCEL_HTML', 'frontend/excel-addin/taskpane.html'),
             js: lies('EXCEL_JS', 'frontend/excel-addin/excel.js'),
             url: 'https://jarvis.test/excel-addin/taskpane.html', app: 'xl-app',
             recht: 'excel', host: { host: 'Excel' } },
};

const warte = (ms) => new Promise(r => setTimeout(r, ms));
const b64url = (buf) => Buffer.from(buf).toString('base64')
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const sha = (s) => b64url(nodeCrypto.createHash('sha256').update(s, 'ascii').digest());

const AUTO_AUS = 'jarvis_idp_auto_aus_outlook';

/* opt: status ({aktiv, ad_modus} | 'fehler'), ui (Dialog-API da), dialogFehlt
   (displayDialogAsync meldet Fehlschlag; Code = dialogFehlt, wenn Zahl),
   einloesen ({st, d}), auto (Autostart NICHT per Merker abschalten),
   platform (Office.context.platform), vorab ({Schluessel: Wert} im
   localStorage), exToken (Exchange-Identity-Token des Postfachs).
   Ohne opt.auto wird der Autostart per Merker abgeschaltet: die Abschnitte
   zum Klickweg messen den Klick, nicht den Autostart. */
function baue(name, opt) {
    const A = ADDINS[name];
    const dom = new JSDOM(A.html, { url: A.url, runScripts: 'outside-only' });
    const w = dom.window;
    if (!opt.auto) w.localStorage.setItem(AUTO_AUS, '1');
    Object.keys(opt.vorab || {}).forEach((k) => w.localStorage.setItem(k, opt.vorab[k]));
    const rufe = [];
    const dialoge = [];
    // WebCrypto + TextEncoder wie im Browser (jsdom bringt subtle nicht mit).
    Object.defineProperty(w, 'crypto', { value: nodeCrypto.webcrypto, configurable: true });
    w.TextEncoder = TextEncoder;
    w.fetch = (u, o) => {
        o = o || {};
        const pfad = String(u).split('?')[0];
        let rumpf = null;
        try { rumpf = o.body ? JSON.parse(o.body) : null; } catch (e) { rumpf = o.body; }
        rufe.push({ pfad, methode: o.method || 'GET', rumpf, kopf: o.headers || {} });
        const gib = (d, st) => Promise.resolve({
            ok: (st || 200) < 400, status: st || 200, json: () => Promise.resolve(d)
        });
        if (pfad === '/api/login/oidc/status') {
            if (opt.status === 'fehler') return Promise.reject(new Error('offline'));
            return gib(opt.status || { aktiv: false });
        }
        if (pfad === '/api/login/oidc/app-einloesen') {
            const e = opt.einloesen || { st: 200, d: { success: true, token: 'TOK-IDP',
                                                       username: 'm.mustermann', is_admin: false } };
            return gib(e.d, e.st);
        }
        if (pfad === '/api/addin/sso') {
            return gib({ ok: false, unbekannt: true, error: 'nicht verknuepft' });
        }
        if (pfad === '/api/login' && opt.loginOk) {
            return gib({ success: true, token: 'TOK-PW', username: 'm.mustermann' });
        }
        if (pfad === '/api/me') {
            if (opt.me401) return gib({ detail: 'abgelaufen' }, 401);
            const perm = {}; perm[A.recht] = true;
            return gib({ username: 'm.mustermann', is_admin: false, permissions: perm });
        }
        if (pfad === '/api/addin/version' || pfad === '/api/excel-addin/version') {
            return gib({ ok: true, version: '1.0.0.0' });
        }
        if (pfad === '/api/email/status') {
            return gib({ ok: true, konto: { vorhanden: false }, bereiche: [], server: {},
                         regeln: 0, grenzen: {} });
        }
        if (pfad === '/api/email/rules') return gib({ ok: true, regeln: [], bereiche: [] });
        if (pfad === '/api/email/log') return gib({ ok: true, eintraege: [] });
        if (pfad === '/api/email/vorlagen') return gib({ ok: true, eigene: [], global: [] });
        return gib({ ok: true });
    };
    const ui = {
        displayDialogAsync: (url, o, cb) => {
            if (opt.dialogFehlt) {
                cb({ status: 'failed',
                     error: { code: typeof opt.dialogFehlt === 'number' ? opt.dialogFehlt : 12007 } });
                return;
            }
            const d = { url, o, handler: {}, zu: 0,
                        addEventHandler: (t, f) => { d.handler[t] = f; },
                        close: () => { d.zu++; } };
            dialoge.push(d);
            cb({ status: 'succeeded', value: d });
        }
    };
    const ctx = { requirements: { isSetSupported: () => false } };
    if (name === 'outlook') {
        ctx.mailbox = {};
        if (opt.exToken) {
            ctx.mailbox.getUserIdentityTokenAsync = (cb) =>
                cb({ status: 'succeeded', value: opt.exToken });
        }
    }
    if (opt.platform) ctx.platform = opt.platform;
    if (opt.ui !== false) ctx.ui = ui;
    w.Office = {
        onReady: (cb) => cb(A.host),
        context: ctx,
        HostType: { Excel: 'Excel' },
        EventType: { DialogMessageReceived: 'dialogMessageReceived',
                     DialogEventReceived: 'dialogEventReceived' },
        AsyncResultStatus: { Succeeded: 'succeeded', Failed: 'failed' },
    };
    w.eval(QUELLEN.sitzung);
    w.eval(QUELLEN.icons);
    w.eval(QUELLEN.i18n);
    w.eval(QUELLEN.idp);
    w.eval(A.js);
    const $ = (id) => w.document.getElementById(id);
    const sicht = (id) => { const e = $(id); return !!e && !e.classList.contains('hidden'); };
    // Sichtbar heisst: weder das Element noch ein Vorfahr traegt "hidden".
    const wirklich = (id) => {
        let e = $(id);
        if (!e) return false;
        for (; e && e.classList; e = e.parentElement) if (e.classList.contains('hidden')) return false;
        return true;
    };
    const tokens = () => {
        const v = [];
        for (let i = 0; i < w.localStorage.length; i++) v.push(w.localStorage.getItem(w.localStorage.key(i)));
        return v;
    };
    return { w, A, rufe, dialoge, $, sicht, wirklich, tokens, p: A.p };
}

// Fehlt der Dialog (Produktaenderung), schlagen die Pruefungen fehl – die
// Hilfen werfen nicht, sonst wuerde aus einem Befund "konnte nicht laufen".
function nachricht(d, m) {
    if (!d || !d.handler.dialogMessageReceived) return;
    d.handler.dialogMessageReceived({ message: typeof m === 'string' ? m : JSON.stringify(m) });
}
function schliesse(d, code) {
    if (d && d.handler.dialogEventReceived) d.handler.dialogEventReceived({ error: code });
}
function startParam(d) {
    if (!d) return { pfad: null, app: null, challenge: null, zustand: null, rueck: null, origin: null };
    const u = new URL(d.url);
    return { pfad: u.pathname, app: u.searchParams.get('app'),
             challenge: u.searchParams.get('challenge'), zustand: u.searchParams.get('zustand'),
             rueck: u.searchParams.get('rueck'), origin: u.origin };
}

(async function () {
    // ── Positivkontrolle: Messaufbau traegt ueberhaupt ──────────────────
    abschnitt('0. Positivkontrolle');
    for (const name of Object.keys(ADDINS)) {
        const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
        await warte(80);
        // Nur der MESSAUFBAU bricht ab (Modul nicht ausgewertet, Maske nie
        // gezeigt). Fehlendes Markup oder eine fehlende Statusabfrage sind
        // PRODUKTAENDERUNGEN und werden als FAIL gemeldet – ein Guard, der sie
        // zu Exit 2 macht, verwandelt einen Befund in "konnte nicht laufen"
        // (Register, dreimal an einem Tag).
        if (!f.w.OfficeIdp) abbruch(name + ': office_idp.js nicht ausgewertet');
        if (!f.sicht(f.p + '-login')) abbruch(name + ': Anmeldemaske nicht gezeigt');
        pruefe(true, name + ': Modul geladen, Anmeldemaske steht');
        pruefe(!!(f.$(f.p + '-idp') && f.$(f.p + '-idp-btn') && f.$(f.p + '-idp-status') &&
                  f.$(f.p + '-idp-kennwort') && f.$(f.p + '-kennwort')),
               name + ': IdP-Markup vollstaendig in taskpane.html');
        pruefe(f.rufe.some(r => r.pfad === '/api/login/oidc/status'),
               name + ': Anmeldemaske fragt den IdP-Status ab');
    }

    for (const name of Object.keys(ADDINS)) {
        const P = (id) => ADDINS[name].p + id;

        abschnitt(name + ': ohne IdP / ohne Dialog – Maske wie bisher');
        for (const [titel, opt] of [['aktiv:false', { status: { aktiv: false } }],
                                    ['Status nicht erreichbar', { status: 'fehler' }],
                                    ['ohne Dialog-API', { status: { aktiv: true, ad_modus: 'fallback' }, ui: false }]]) {
            const f = baue(name, opt);
            await warte(80);
            pruefe(!f.wirklich(P('-idp-btn')), titel + ': kein Firmenkonto-Knopf');
            pruefe(f.wirklich(P('-user')) && f.wirklich(P('-pass')) && f.wirklich(P('-do-login')),
                   titel + ': Kennwortmaske sichtbar');
            pruefe(!f.wirklich(P('-idp-kennwort')), titel + ': kein Aufklapp-Link');
        }

        abschnitt(name + ': ad_modus');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            pruefe(f.wirklich(P('-idp-btn')), 'fallback: Knopf sichtbar');
            pruefe(!f.wirklich(P('-user')) && !f.wirklich(P('-do-login')), 'fallback: Kennwortmaske eingeklappt');
            pruefe(f.wirklich(P('-idp-kennwort')), 'fallback: Link sichtbar');
            // Knopf steht OBEN: vor dem Benutzerfeld im Dokument.
            const pos = f.$(P('-idp-btn')).compareDocumentPosition(f.$(P('-user')));
            pruefe(!!(pos & f.w.Node.DOCUMENT_POSITION_FOLLOWING), 'Knopf steht vor der Kennwortmaske');
            f.$(P('-idp-kennwort')).click();
            pruefe(f.wirklich(P('-user')) && f.wirklich(P('-do-login')), 'Link klappt die Kennwortmaske auf');
            pruefe(!f.wirklich(P('-idp-kennwort')), 'Link danach weg');
        }
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'zusaetzlich' } });
            await warte(80);
            pruefe(f.wirklich(P('-idp-btn')) && f.wirklich(P('-user')), 'zusaetzlich: Knopf UND Maske sichtbar');
            pruefe(!f.wirklich(P('-idp-kennwort')), 'zusaetzlich: kein Link');
        }

        abschnitt(name + ': Dialog oeffnen, Erfolg');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            f.$(P('-idp-btn')).click();
            await warte(50);
            pruefe(f.dialoge.length === 1, 'Klick oeffnet genau einen Dialog', f.dialoge.length);
            const d = f.dialoge[0];
            if (!d) { pruefe(false, 'ohne Dialog keine Folgepruefungen moeglich'); continue; }
            const sp = startParam(d);
            pruefe(sp.origin === 'https://jarvis.test' && sp.pfad === '/api/login/oidc/start',
                   'Dialog auf eigenem Ursprung /api/login/oidc/start', d.url);
            pruefe(sp.app === name, 'app=' + name, sp.app);
            pruefe(/^[A-Za-z0-9_-]{43}$/.test(sp.challenge || ''), 'challenge: 43 Zeichen base64url', sp.challenge);
            pruefe(/^[A-Za-z0-9_-]{22}$/.test(sp.zustand || ''), 'zustand: 16 Bytes base64url', sp.zustand);
            pruefe(sp.rueck === null, 'kein rueck-Parameter (Server setzt ihn)');
            pruefe(f.$(P('-idp-btn')).disabled, 'Knopf waehrend des Laufs gesperrt');
            pruefe(!!f.$(P('-idp-status')).querySelector('.jv-pkg-spin'), 'laufender Vorgang: drehender Kreis');
            pruefe(f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen').length === 0,
                   'vor der Nachricht kein Einloesen');
            nachricht(d, { code: 'CODE-1', fehler: '', zustand: sp.zustand });
            await warte(120);
            const e = f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen');
            pruefe(e.length === 1 && e[0].methode === 'POST', 'app-einloesen genau einmal per POST', e.length);
            const r = (e[0] && e[0].rumpf) || {};
            pruefe(r.code === 'CODE-1', 'Code geht mit', r.code);
            pruefe(typeof r.verifier === 'string' && /^[A-Za-z0-9_-]{43}$/.test(r.verifier),
                   'verifier: 43 Zeichen base64url', r.verifier);
            pruefe(sha(r.verifier || '') === sp.challenge, 'challenge == SHA-256(verifier) nachgerechnet');
            pruefe(d.zu >= 1, 'Dialog geschlossen');
            pruefe(f.tokens().indexOf('TOK-IDP') !== -1, 'Token gespeichert');
            const meNach = f.rufe.findIndex((x, i) => x.pfad === '/api/me' &&
                i > f.rufe.indexOf(e[0]));
            pruefe(meNach !== -1, 'danach derselbe Folgeweg: /api/me');
            pruefe(f.sicht(ADDINS[name].app) && !f.sicht(P('-login')), 'Anwendung sichtbar, Anmeldung weg');
        }

        abschnitt(name + ': fremder zustand wird verworfen');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            f.$(P('-idp-btn')).click();
            await warte(50);
            const d = f.dialoge[0];
            nachricht(d, { code: 'CODE-X', fehler: '', zustand: 'fremd-fremd-fremd-fremd' });
            await warte(80);
            pruefe(f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen').length === 0,
                   'kein Einloesen mit fremdem zustand');
            pruefe(/gehört nicht zu dieser Anmeldung/.test(f.$(P('-idp-status')).textContent),
                   'Fehlertext genannt', f.$(P('-idp-status')).textContent);
            pruefe(f.wirklich(P('-user')), 'Kennwortmaske aufgeklappt');
            pruefe(!f.$(P('-idp-btn')).disabled, 'Knopf wieder frei');
            pruefe(f.tokens().indexOf('TOK-IDP') === -1, 'kein Token');
            // Unlesbare Nachricht ebenso.
            const g = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            g.$(P('-idp-btn')).click();
            await warte(50);
            nachricht(g.dialoge[0], 'kein json');
            await warte(50);
            pruefe(g.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen').length === 0,
                   'unlesbare Nachricht: kein Einloesen');
        }

        abschnitt(name + ': fehler aus dem Dialog');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            f.$(P('-idp-btn')).click();
            await warte(50);
            const sp = startParam(f.dialoge[0]);
            nachricht(f.dialoge[0], { code: '', fehler: 'keine_freigabe', zustand: sp.zustand });
            await warte(80);
            pruefe(f.$(P('-idp-status')).textContent.trim() === 'Keine Anmeldeberechtigung.',
                   'Kennung uebersetzt (login.idp_err.keine_freigabe)', f.$(P('-idp-status')).textContent);
            pruefe(f.wirklich(P('-user')), 'Kennwortmaske aufgeklappt');
            pruefe(f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen').length === 0,
                   'kein Einloesen');
            pruefe(f.dialoge[0].zu >= 1, 'Dialog geschlossen');
        }

        abschnitt(name + ': Einloesen scheitert');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' },
                                   einloesen: { st: 401, d: { success: false, abgelaufen: true,
                                                              error: 'Schein abgelaufen XYZ' } } });
            await warte(80);
            f.$(P('-idp-btn')).click();
            await warte(50);
            const sp = startParam(f.dialoge[0]);
            nachricht(f.dialoge[0], { code: 'C', fehler: '', zustand: sp.zustand });
            await warte(120);
            pruefe(/Schein abgelaufen XYZ/.test(f.$(P('-idp-status')).textContent),
                   'Fehlertext des Servers steht da', f.$(P('-idp-status')).textContent);
            pruefe(f.wirklich(P('-user')), 'Kennwortmaske aufgeklappt');
            pruefe(!f.$(P('-idp-btn')).disabled, 'Knopf wieder frei');
            pruefe(f.tokens().indexOf('TOK-IDP') === -1, 'kein Token');
        }

        abschnitt(name + ': Fenster selbst geschlossen / Dialog nicht oeffenbar');
        {
            const f = baue(name, { status: { aktiv: true, ad_modus: 'fallback' } });
            await warte(80);
            f.$(P('-idp-btn')).click();
            await warte(50);
            f.dialoge[0].handler.dialogEventReceived({ error: 12006 });
            await warte(30);
            pruefe(!f.$(P('-idp-btn')).disabled, '12006: Knopf wieder frei');
            pruefe(f.$(P('-idp-status')).textContent.trim() === '', '12006: kein Fehlertext');
            pruefe(!f.wirklich(P('-user')), '12006: Maske bleibt eingeklappt');
            // Ein spaeter noch eintreffendes Ergebnis wird nicht mehr verarbeitet.
            nachricht(f.dialoge[0], { code: 'SPAET', fehler: '', zustand: startParam(f.dialoge[0]).zustand });
            await warte(80);
            pruefe(f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen').length === 0,
                   'nach dem Schliessen kein Einloesen mehr');

            const g = baue(name, { status: { aktiv: true, ad_modus: 'fallback' }, dialogFehlt: true });
            await warte(80);
            g.$(P('-idp-btn')).click();
            await warte(50);
            pruefe(/Anmeldefenster ließ sich nicht öffnen/.test(g.$(P('-idp-status')).textContent),
                   'Dialog scheitert: Text genannt', g.$(P('-idp-status')).textContent);
            pruefe(g.wirklich(P('-user')) && !g.$(P('-idp-btn')).disabled,
                   'Dialog scheitert: Maske offen, Knopf frei');
        }
    }

    // ── Outlook: Autostart und Postfach-Verknuepfung (2026-12-01) ────────
    const OK_STATUS = { aktiv: true, ad_modus: 'fallback' };
    const einl = (f) => f.rufe.filter(r => r.pfad === '/api/login/oidc/app-einloesen');
    const merker = (f) => f.w.localStorage.getItem(AUTO_AUS);

    abschnitt('Outlook: Autostart am PC, Erfolg verknuepft das Postfach');
    {
        const f = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC', exToken: 'EX-TOK' });
        await warte(120);
        pruefe(f.rufe.some(r => r.pfad === '/api/addin/sso'),
               'zuerst die kennwortlose Exchange-Anmeldung');
        pruefe(f.dialoge.length === 1, 'Dialog oeffnet sich OHNE Klick', f.dialoge.length);
        const d = f.dialoge[0];
        if (d) {
            const iSso = f.rufe.findIndex(r => r.pfad === '/api/addin/sso');
            const iSt = f.rufe.findIndex(r => r.pfad === '/api/login/oidc/status');
            pruefe(iSso !== -1 && iSso < iSt, 'Exchange-Versuch VOR der Firmenkonto-Abfrage');
            pruefe(d.o && d.o.promptBeforeOpen === false, 'am PC ohne Rueckfrage', JSON.stringify(d.o));
            const sp = startParam(d);
            pruefe(sp.app === 'outlook', 'app=outlook', sp.app);
            pruefe(!!f.$('ad-idp-status').querySelector('.jv-pkg-spin'), 'laufender Vorgang: drehender Kreis');
            nachricht(d, { code: 'CODE-A', fehler: '', zustand: sp.zustand });
            await warte(150);
            const e = einl(f);
            const r = (e[0] && e[0].rumpf) || {};
            pruefe(e.length === 1 && r.code === 'CODE-A' && sha(r.verifier || '') === sp.challenge,
                   'Einloesen mit code und passendem verifier');
            pruefe(r.addin_token === 'EX-TOK', 'Exchange-Token geht zum Verknuepfen mit', r.addin_token);
            pruefe(f.tokens().indexOf('TOK-IDP') !== -1, 'Token gespeichert');
            pruefe(f.sicht('ad-app') && !f.sicht('ad-login'), 'Anwendung sichtbar');
        }
    }

    abschnitt('Outlook: Autostart im Browser fragt ueber Office nach');
    for (const pf of ['OfficeOnline', '']) {
        const f = baue('outlook', { status: OK_STATUS, auto: true, platform: pf || undefined });
        await warte(120);
        const d = f.dialoge[0];
        pruefe(f.dialoge.length === 1 && d.o && d.o.promptBeforeOpen === true,
               'Plattform ' + (pf || 'unbekannt') + ': Dialog mit Rueckfrage',
               d && JSON.stringify(d.o));
        // Klick nach einem Autostart: wieder ohne Rueckfrage (Geste vorhanden).
        schliesse(d, 12006);
        await warte(30);
        f.$('ad-idp-btn').click();
        await warte(50);
        const d2 = f.dialoge[1];
        pruefe(!!d2 && d2.o.promptBeforeOpen === false, 'Klick danach: ohne Rueckfrage',
               d2 && JSON.stringify(d2.o));
    }

    abschnitt('Outlook: kein Autostart, wo er nicht hingehoert');
    {
        const f = baue('outlook', { status: { aktiv: false }, auto: true, platform: 'PC' });
        await warte(120);
        pruefe(f.dialoge.length === 0, 'IdP aus: kein Dialog');
        pruefe(f.wirklich('ad-user'), 'IdP aus: Kennwortmaske wie bisher');
        const g = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC', ui: false });
        await warte(120);
        pruefe(g.dialoge.length === 0 && g.wirklich('ad-user'), 'ohne Dialog-API: kein Versuch, Maske offen');
        const h = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC',
                                    vorab: { [AUTO_AUS]: '1' } });
        await warte(120);
        pruefe(h.dialoge.length === 0, 'Merker gesetzt: kein Autostart');
        pruefe(h.wirklich('ad-idp-btn'), 'Merker gesetzt: Knopf bleibt');
        h.$('ad-idp-btn').click();
        await warte(50);
        pruefe(h.dialoge.length === 1, 'Merker gesetzt: Klick oeffnet trotzdem');
        const sp = startParam(h.dialoge[0]);
        nachricht(h.dialoge[0], { code: 'C', fehler: '', zustand: sp.zustand });
        await warte(150);
        pruefe(merker(h) === null, 'erfolgreiche Firmenkonto-Anmeldung hebt den Merker auf', merker(h));
        const x = baue('excel', { status: OK_STATUS, auto: true, platform: 'PC' });
        await warte(120);
        pruefe(x.dialoge.length === 0, 'Excel: kein Autostart');
    }

    abschnitt('Outlook: Autostart hoechstens einmal, nicht nach Abmeldung');
    {
        // Mit gueltiger Sitzung startet das Fenster direkt in der Anwendung;
        // die Abmeldung zeigt die Maske zum ERSTEN Mal – ein Autostart haette
        // hier noch nicht stattgefunden und muss trotzdem ausbleiben.
        const f = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC',
                                    vorab: { jarvis_token: 'TOK-ALT' } });
        await warte(150);
        pruefe(f.sicht('ad-app'), 'mit Sitzung: Anwendung steht');
        f.$('ad-logout').click();
        await warte(150);
        pruefe(f.sicht('ad-login'), 'nach Abmeldung: Anmeldemaske');
        pruefe(f.dialoge.length === 0, 'nach Abmeldung: KEIN automatischer Dialog', f.dialoge.length);
        pruefe(f.wirklich('ad-idp-btn'), 'nach Abmeldung: Knopf da');

        // Zweite Anmeldemaske im selben Lauf: Kennwortanmeldung gelingt, die
        // Sitzung gilt aber nicht (/api/me 401) -> start() zeigt die Maske erneut.
        const g = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC',
                                    loginOk: true, me401: true });
        await warte(120);
        pruefe(g.dialoge.length === 1, 'erster Autostart');
        const sp = startParam(g.dialoge[0]);
        nachricht(g.dialoge[0], { code: '', fehler: 'nicht_erreichbar', zustand: sp.zustand });
        await warte(80);
        const vorher = g.rufe.filter(r => r.pfad === '/api/me').length;
        g.$('ad-user').value = 'x'; g.$('ad-pass').value = 'y';
        g.$('ad-do-login').click();
        await warte(200);
        pruefe(g.rufe.filter(r => r.pfad === '/api/me').length > vorher && g.sicht('ad-login'),
               'Messaufbau: die Maske wurde ein zweites Mal gezeigt');
        pruefe(g.dialoge.length === 1, 'kein zweiter Autostart im selben Lauf', g.dialoge.length);
        pruefe(merker(g) === null, 'voruebergehender Fehler setzt keinen Merker', merker(g));
    }

    abschnitt('Outlook: Merker nach Ablehnung durch den Benutzer');
    {
        const f = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC' });
        await warte(120);
        schliesse(f.dialoge[0], 12006);
        await warte(30);
        pruefe(merker(f) === '1', 'automatisch geoeffnet und selbst geschlossen: Merker gesetzt');
        pruefe(f.$('ad-idp-status').textContent.trim() === '', 'kein Fehlertext');
        pruefe(!f.$('ad-idp-btn').disabled, 'Knopf frei');

        const g = baue('outlook', { status: OK_STATUS, auto: true, platform: 'PC' });
        await warte(120);
        const sp = startParam(g.dialoge[0]);
        nachricht(g.dialoge[0], { code: '', fehler: 'zwei_faktor', zustand: sp.zustand });
        await warte(80);
        pruefe(merker(g) === '1', 'dauerhafter Fehler (zwei_faktor): Merker gesetzt');
        pruefe(g.wirklich('ad-user'), 'Kennwortmaske offen');

        const h = baue('outlook', { status: OK_STATUS, auto: true, platform: 'OfficeOnline',
                                    dialogFehlt: 12009 });
        await warte(120);
        pruefe(merker(h) === '1', 'Rueckfrage abgelehnt (12009): Merker gesetzt');
        pruefe(h.$('ad-idp-status').textContent.trim() === '' && !h.$('ad-idp-btn').disabled,
               '12009: kein Fehlertext, Knopf frei', h.$('ad-idp-status').textContent);

        // Gegenstueck: nach einem KLICK geschlossen setzt keinen Merker.
        const k = baue('outlook', { status: OK_STATUS });
        await warte(80);
        k.w.localStorage.removeItem(AUTO_AUS);
        k.$('ad-idp-btn').click();
        await warte(50);
        schliesse(k.dialoge[0], 12006);
        await warte(30);
        pruefe(merker(k) === null, 'nach Klick selbst geschlossen: kein Merker', merker(k));
    }

    abschnitt('Excel: kein Exchange-Token beim Einloesen');
    {
        const f = baue('excel', { status: OK_STATUS });
        await warte(80);
        f.$('xl-idp-btn').click();
        await warte(50);
        const sp = startParam(f.dialoge[0]);
        nachricht(f.dialoge[0], { code: 'C', fehler: '', zustand: sp.zustand });
        await warte(120);
        const r = (einl(f)[0] || {}).rumpf || {};
        pruefe(r.code === 'C' && !('addin_token' in r), 'Excel: nur code und verifier', JSON.stringify(Object.keys(r)));
    }

    // ── Regeln: Einbindung und Sprachen ─────────────────────────────────
    abschnitt('Einbindung und Uebersetzungen');
    for (const name of Object.keys(ADDINS)) {
        const h = ADDINS[name].html;
        const iI = h.indexOf('/static/js/office_idp.js?v=');
        const iA = h.indexOf(name === 'outlook' ? '/static/addin/addin.js?v=' : '/static/excel-addin/excel.js?v=');
        pruefe(iI !== -1 && iA !== -1 && iI < iA, name + ': office_idp.js vor dem Add-in-Modul eingebunden');
    }
    const I18N_FR = lies('I18N_FR_JS', 'frontend/js/i18n_fr.js');
    const I18N_NL = lies('I18N_NL_JS', 'frontend/js/i18n_nl.js');
    for (const k of ['login.idp_laeuft', 'login.idp_err.allgemein', 'login.idp_err.dialog',
                     'login.idp_err.zustand', 'addin.idp_fertig_laeuft', 'addin.idp_fertig_ohne_office']) {
        const n = QUELLEN.i18n.split("'" + k + "'").length - 1;
        pruefe(n === 2, k + ': DE und EN in i18n.js', n);
        pruefe(I18N_FR.indexOf('"' + k + '"') !== -1 && I18N_NL.indexOf('"' + k + '"') !== -1,
               k + ': FR und NL');
    }

    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
