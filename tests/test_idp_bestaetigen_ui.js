#!/usr/bin/env node
/**
 * Bestaetigungsseite der App-Anmeldung (/idp-bestaetigen) – Befund Mythos 5.2, N5.
 *
 * Gemessen wird der ABLAUF: die ECHTE idp-bestaetigen.html und das ECHTE
 * idp_bestaetigen.js laufen in jsdom gegen eine fetch-Attrappe, die ueber den
 * PFAD routet; location.replace ist eine Attrappe (jsdom navigiert nicht).
 *
 * Zusagen:
 *   - Frage erscheint erst nach der Auskunft des Servers, mit Client und Konto.
 *   - Das Konto steht als TEXT da (Markup im Namen wird nicht ausgefuehrt).
 *   - "Anmelden" schickt {bestaetigt: true} – genau einmal – und geht zum Ziel.
 *   - "Abbrechen" schickt {bestaetigt: false} und geht ebenfalls zum Ziel
 *     (der Client erfaehrt fehler=abgebrochen).
 *   - 401 bei der Auskunft -> Hinweis "abgelaufen", keine Knoepfe, kein POST.
 *   - Unbekannte Art -> Fehlerhinweis, keine Frage.
 *   - Antwort ohne Ziel -> Fehlerhinweis, keine Navigation.
 *
 *   node tests/test_idp_bestaetigen_ui.js   Exit 0 gruen, 1 Befund, 2 konnte nicht laufen
 *
 * Fuer Gegenproben lassen sich die Quellen umlenken (IDPOK_HTML, IDPOK_JS).
 */
require('./lib/bilanz')();

const fs = require('fs');
const path = require('path');

let ok = 0, fail = 0;
const pruefe = (b, t, d) => {
    if (b) { ok++; console.log('  ✓ ' + t); }
    else { fail++; console.log('  ✗ ' + t + (d !== undefined ? ' – ' + d : '')); }
};
const abbruch = (t) => { console.log('ABBRUCH (konnte nicht laufen): ' + t); process.exit(2); };

const ROOT = path.resolve(__dirname, '..');
const lies = (umg, rel) => fs.readFileSync(process.env[umg] || path.join(ROOT, rel), 'utf8');
const { JSDOM } = require('./lib/jsdom_laden')();
const HTML = lies('IDPOK_HTML', 'frontend/idp-bestaetigen.html');
const JS = lies('IDPOK_JS', 'frontend/js/idp_bestaetigen.js');

const warte = () => new Promise((r) => setTimeout(r, 20));

async function lauf(auskunft, entscheidung) {
    const dom = new JSDOM(HTML, { url: 'https://jarvis.test/idp-bestaetigen', runScripts: 'outside-only' });
    const w = dom.window;
    const spur = { rufe: [], ziel: null };
    w.fetch = (url, opt) => {
        const pfad = String(url).split('?')[0];
        const methode = (opt && opt.method) || 'GET';
        let rumpf = null;
        try { rumpf = opt && opt.body ? JSON.parse(opt.body) : null; } catch (e) { rumpf = 'kaputt'; }
        spur.rufe.push({ pfad, methode, rumpf, cred: opt && opt.credentials });
        let a = { status: 404, body: {} };
        if (pfad === '/api/login/oidc/app-bestaetigung') a = auskunft;
        if (pfad === '/api/login/oidc/app-bestaetigen') a = entscheidung || { status: 500, body: {} };
        return Promise.resolve({ status: a.status, json: () => Promise.resolve(a.body) });
    };
    const ort = { replace: (z) => { spur.ziel = z; } };
    w.__ort = ort;
    // location wird im Skript als freier Name benutzt – fuer die Messung abgeschattet.
    w.eval('(function (location) {\n' + JS + '\n})(window.__ort);');
    await warte();
    const sicht = (id) => { const e = w.document.getElementById(id); return !!e && !e.classList.contains('hidden'); };
    return { w, spur, sicht, d: w.document };
}

(async () => {
    const JA = { status: 200, body: { success: true, art: 'ai-maus', konto: 'm.muster' } };
    const ZIEL = 'http://127.0.0.1:53111/x/?code=C1&zustand=z';

    // Positivkontrolle: die Seite hat alle Bereiche, die gemessen werden.
    const ids = ['ib-laedt', 'ib-frage', 'ib-weiter', 'ib-abgelaufen', 'ib-fehler', 'ib-ja', 'ib-nein',
                 'ib-konto', 'ib-client-ai-maus', 'ib-client-browser'];
    const roh = new JSDOM(HTML).window.document;
    const fehlt = ids.filter((i) => !roh.getElementById(i));
    if (fehlt.length) abbruch('Seite ohne ' + fehlt.join(', '));
    pruefe(roh.getElementById('ib-frage').classList.contains('hidden'),
        'vor der Auskunft ist die Frage verborgen (Vorgabe im Markup)');

    let u = await lauf(JA, { status: 200, body: { success: true, ziel: ZIEL } });
    pruefe(u.sicht('ib-frage') && !u.sicht('ib-laedt'), 'nach der Auskunft steht die Frage da');
    pruefe(u.sicht('ib-client-ai-maus') && !u.sicht('ib-client-browser'), 'Client: genau AI-Maus genannt');
    pruefe(u.d.getElementById('ib-konto').textContent === 'm.muster', 'Konto genannt');
    pruefe(u.spur.rufe.length === 1 && u.spur.rufe[0].cred === 'same-origin',
        'vor dem Klick genau EINE Abfrage, mit Cookie');
    u.d.getElementById('ib-ja').click();
    u.d.getElementById('ib-ja').click();
    await warte();
    const post = u.spur.rufe.filter((r) => r.pfad === '/api/login/oidc/app-bestaetigen');
    pruefe(post.length === 1 && post[0].methode === 'POST' && post[0].rumpf && post[0].rumpf.bestaetigt === true,
        'Anmelden: genau ein POST mit bestaetigt=true', JSON.stringify(post));
    pruefe(u.spur.ziel === ZIEL, 'Anmelden: Seite geht zum Ziel aus der Antwort', u.spur.ziel);

    u = await lauf(JA, { status: 200, body: { success: true, ziel: 'http://127.0.0.1:53111/x/?fehler=abgebrochen' } });
    u.d.getElementById('ib-nein').click();
    await warte();
    const pn = u.spur.rufe.filter((r) => r.pfad === '/api/login/oidc/app-bestaetigen');
    pruefe(pn.length === 1 && pn[0].rumpf && pn[0].rumpf.bestaetigt === false,
        'Abbrechen: POST mit bestaetigt=false', JSON.stringify(pn));
    pruefe(String(u.spur.ziel).indexOf('fehler=abgebrochen') > 0, 'Abbrechen: Client erfaehrt es');

    u = await lauf({ status: 200, body: { success: true, art: 'browser', konto: '<img src=x onerror=alert(1)>' } });
    pruefe(u.sicht('ib-client-browser') && !u.sicht('ib-client-ai-maus'), 'Client: genau Browser-Erweiterung genannt');
    pruefe(u.d.getElementById('ib-konto').textContent === '<img src=x onerror=alert(1)>'
        && !u.d.querySelector('#ib-konto img'), 'Markup im Kontonamen bleibt Text');

    u = await lauf({ status: 401, body: { success: false, abgelaufen: true } });
    pruefe(u.sicht('ib-abgelaufen') && !u.sicht('ib-frage'), '401: Hinweis abgelaufen, keine Frage');
    pruefe(!u.spur.rufe.some((r) => r.methode === 'POST'), '401: kein POST');

    u = await lauf({ status: 200, body: { success: true, art: 'outlook', konto: 'm.muster' } });
    pruefe(u.sicht('ib-fehler') && !u.sicht('ib-frage'), 'unbekannte Art: Fehlerhinweis, keine Frage');

    u = await lauf(JA, { status: 200, body: { success: true } });
    u.d.getElementById('ib-ja').click();
    await warte();
    pruefe(u.spur.ziel === null && u.sicht('ib-fehler'), 'Antwort ohne Ziel: keine Navigation, Fehlerhinweis');

    u = await lauf(JA, { status: 401, body: { success: false, abgelaufen: true } });
    u.d.getElementById('ib-ja').click();
    await warte();
    pruefe(u.spur.ziel === null && u.sicht('ib-abgelaufen'), 'Bestaetigen 401: Hinweis abgelaufen');

    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch((e) => abbruch(String(e && e.stack || e)));
