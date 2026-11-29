/* Waechter: abschaltbare Funktionen haben EINEN Schalter wie "RDP erlauben"
 * (2026-11-29, Wunsch des Betreibers: „ich möchte EINHEITLICHKEIT !").
 *
 * Bis dahin hatte nur RDP einen Schalter; Internet-Sperre, Ausgangsfilter,
 * automatische Sicherheitsupdates und der getrennte Betrieb (Root-Broker)
 * hatten je ein Knopfpaar "Einrichten/Einschalten/Aktivieren" plus
 * "Deaktivieren/Ausschalten/Entfernen" – jedes anders beschriftet.
 *
 * Gemessen werden Eigenschaften:
 *   1. Markup (echte settings.html): jede der fuenf Funktionen hat in ihrem
 *      Container genau einen .toggle-switch mit Checkbox, daneben eine
 *      Beschriftung mit i18n-Schluessel (DE/EN/FR/NL), in derselben Zeile wie
 *      bei RDP. Kein Aus-Knopf mehr (keine id auf "-teardown", kein
 *      "af-entfernen", keiner der alten Knopf-Schluessel an einem <button>).
 *   2. Verhalten (jsdom, echte security_incidents.js) fuer Internet-Sperre,
 *      Sicherheitsupdates und Root-Broker: der Schalter zeigt den Stand des
 *      Servers; abgelehnte Rueckfrage -> kein Aufruf, Schalter springt
 *      zurueck; bestaetigt -> der richtige Endpunkt, danach wird der Stand
 *      neu geladen und der Schalter steht wieder auf dem Server-Stand
 *      (auch wenn die Aktion scheitert).
 *   RDP und Ausgangsfilter verhalten sich gleich und sind in
 *   test_fernzugang_ui.js bzw. test_ausgangsfilter_ui.js gemessen.
 *   1b. Regel ueber ALLE Kaestchen der Seite (2026-11-29, zweiter Schritt):
 *      jede Ein/Aus-Einstellung ist ein Schalter in der Zeile
 *      .jv-schalter-zeile mit Beschriftung .jv-schalter-text daneben, ohne
 *      Inline-Groesse am Kaestchen. Ausnahmen stehen mit GRUND in AUSNAHMEN.
 *
 * Lauf:  timeout 90 node tests/test_schalter_einheitlich.js
 * Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });

const WURZEL = path.resolve(__dirname, '..');
const lies = (p) => fs.readFileSync(path.join(WURZEL, p), 'utf8');
// Gegenprobe (tests/gegen_schalter_einheitlich.py) schiebt sabotierte KOPIEN unter
const quelle = (env, f) => (process.env[env] ? fs.readFileSync(process.env[env], 'utf8') : lies(f));
const HTML = quelle('JARVIS_SETTINGS_PRUEFLING', 'frontend/settings.html');
const JS = quelle('JARVIS_SECINC_PRUEFLING', 'frontend/js/security_incidents.js');
const I18N = lies('frontend/js/i18n.js');
const FR = lies('frontend/js/i18n_fr.js');
const NL = lies('frontend/js/i18n_nl.js');

let ok = 0, fail = 0;
function check(text, bed, zusatz) {
    if (bed) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  -> ' + zusatz : '')); }
}
const warte = (ms) => new Promise(r => setTimeout(r, ms || 0));

// [Container-id (oder id eines Elements darin, dessen .tuning-group zaehlt), Schalter-id, Schluessel]
const SCHALTER = [
    ['rdp-schalter', 'rdp-erlaubt', 'rdp.schalter'],
    ['fw-egress', 'sec-egress-an', 'security.eg_schalter'],
    ['ausgangsfilter', 'af-an', 'af.schalter'],
    ['sec-unatt-status', 'sec-unatt-an', 'security.ua_schalter'],
    ['sec-sect-broker-body', 'sec-broker-an', 'security.broker_schalter'],
    // E-Mail-Versand (2026-11-29): aus = keine Meldung per E-Mail
    // Hauptschalter UEBER Unteroptionen (die vier Meldungsarten): er steht zuerst
    ['mv-block', 'mv-an', 'mv.schalter', 'zuerst'],
];
// Knopf-Schluessel der alten Aus-/Ein-Knoepfe, die es nicht mehr geben darf
// Kaestchen, die bewusst KEIN Schalter sind – je mit Grund
const AUSNAHMEN = {
    'idp-auto': 'Anmeldemaske, keine Einstellung der Seite (dieselbe Maske wie auf den Bereichsseiten)',
    'sup-cf-personal': 'Filter einer Bereichsliste neben dem Suchfeld, keine Einstellung',
    'sec-viol-onlyhard': 'Filter der Verstossliste neben der Auswahl, keine Einstellung',
};
const ALTE_KNOEPFE = ['security.egress_teardown', 'security.unattended_teardown', 'security.broker_teardown',
                      'security.broker_setup', 'af.entfernen', 'security.unattended_setup', 'security.egress_setup'];

(async function () {
    console.log('── 1. Markup (echte settings.html)');
    const doc = new JSDOM(HTML).window.document;
    // Positivkontrolle: das Vorbild RDP steht da, sonst ist jeder Vergleich leer
    const vorbild = doc.getElementById('rdp-erlaubt');
    if (!vorbild || !vorbild.closest('label.toggle-switch')) {
        console.log('ABBRUCH: Vorbild "RDP erlauben" (#rdp-erlaubt in label.toggle-switch) nicht gefunden');
        process.exit(2);
    }
    for (const [cid, sid, key, art] of SCHALTER) {
        let c = doc.getElementById(cid);
        if (c && !c.classList.contains('tuning-group') && !c.classList.contains('kb-collapse-body')) c = c.closest('.tuning-group');
        const cb = doc.getElementById(sid);
        const label = cb ? cb.parentElement : null;
        check(sid + ': Checkbox im Container ' + cid, !!c && !!cb && c.contains(cb) && cb.type === 'checkbox');
        check(sid + ': in label.toggle-switch mit Schieber', !!label && label.matches('label.toggle-switch')
              && !!label.querySelector('span.toggle-slider'));
        const n = c ? c.querySelectorAll('label.toggle-switch').length : 0;
        if (art === 'zuerst') {
            const erster = c ? c.querySelector('label.toggle-switch input') : null;
            check(sid + ': Hauptschalter steht als ERSTER Schalter im Container (vor ' + (n - 1) + ' Unteroptionen)',
                  !!cb && erster === cb, erster && (erster.id || erster.outerHTML.slice(0, 60)));
        } else {
            check(sid + ': genau EIN Schalter im Container', n === 1, n);
        }
        const besch = label ? label.nextElementSibling : null;
        check(sid + ': Beschriftung daneben mit Schluessel ' + key, !!besch && besch.getAttribute('data-i18n') === key
              && besch.textContent.trim().length > 0, besch && besch.outerHTML);
        check(sid + ': in der Schalterzeile wie RDP (.jv-schalter-zeile, .jv-schalter-text)',
              !!label && !!label.parentElement && label.parentElement.classList.contains('jv-schalter-zeile')
              && !!besch && besch.classList.contains('jv-schalter-text'));
        const de_en = (I18N.match(new RegExp("'" + key.replace('.', '\\.') + "'\\s*:", 'g')) || []).length;
        check(sid + ': Schluessel in DE, EN, FR und NL', de_en === 2 && FR.indexOf('"' + key + '"') >= 0
              && NL.indexOf('"' + key + '"') >= 0, de_en);
        check(sid + ': startet nicht bedienbar (erst der Server-Stand gibt ihn frei)', !!cb && cb.hasAttribute('disabled'));
    }
    const teardown = Array.from(doc.querySelectorAll('[id]')).filter(e => /-teardown$/.test(e.id) || e.id === 'af-entfernen');
    check('kein Aus-Knopf mehr auf der Seite (id *-teardown / af-entfernen)', teardown.length === 0,
          teardown.map(e => e.id).join(', '));
    const alt = Array.from(doc.querySelectorAll('button[data-i18n]')).filter(b => ALTE_KNOEPFE.indexOf(b.getAttribute('data-i18n')) >= 0);
    check('kein Knopf mit den alten Ein-/Aus-Beschriftungen', alt.length === 0, alt.map(b => b.id).join(', '));

    console.log('\n── 1b. Regel ueber alle Kaestchen der Seite');
    const alle = Array.from(doc.querySelectorAll('input[type="checkbox"]'));
    // Positivkontrolle: die Seite hat ihre Einstellungs-Kaestchen (sonst ist "keines verletzt" trivial)
    if (alle.length < 40) { console.log('ABBRUCH: nur ' + alle.length + ' Kaestchen gefunden – falsche Seite?'); process.exit(2); }
    const nackt = [], ohneText = [], inline = [], unbekannt = [];
    for (const i of alle) {
        const name = i.id || i.getAttribute('data-quelle') || i.getAttribute('data-wg-einstellung') || i.outerHTML.slice(0, 60);
        if (AUSNAHMEN[i.id]) continue;
        const lab = i.parentElement;
        const zeile = lab && lab.parentElement;
        if (!lab || !lab.matches('label.toggle-switch') || !lab.querySelector(':scope > span.toggle-slider')
            || !zeile || !zeile.classList.contains('jv-schalter-zeile')) { nackt.push(name); continue; }
        const t = lab.nextElementSibling;
        if (!t || !t.classList.contains('jv-schalter-text') || !(t.textContent || '').trim()) ohneText.push(name);
        if (/width|height|accent-color/.test(i.getAttribute('style') || '')) inline.push(name);
    }
    for (const id of Object.keys(AUSNAHMEN)) if (!doc.getElementById(id)) unbekannt.push(id);
    const schalterZahl = alle.length - Object.keys(AUSNAHMEN).length + unbekannt.length;
    check('Positivkontrolle: mindestens 50 Schalter gezaehlt', schalterZahl >= 50, schalterZahl);
    check('jedes Kaestchen ist ein Schalter in einer Schalterzeile', nackt.length === 0, nackt.join(', '));
    check('jeder Schalter hat seine Beschriftung daneben', ohneText.length === 0, ohneText.join(', '));
    check('kein Schalter mit Inline-Groesse am Kaestchen (gewaenne gegen das Schalter-CSS)', inline.length === 0, inline.join(', '));
    check('jede Ausnahme gibt es noch (sonst ist sie eine tote Freikarte)', unbekannt.length === 0, unbekannt.join(', '));

    console.log('\n── 2. Verhalten (jsdom, echte security_incidents.js)');
    function welt(server) {
        const ids = ['sec-egress-an', 'sec-egress-setup', 'sec-egress-status', 'sec-egress-result',
                     'sec-unatt-an', 'sec-unatt-setup', 'sec-unatt-status', 'sec-unatt-result',
                     'sec-broker-an', 'sec-broker-status', 'sec-broker-mode-result'];
        const body = ids.map(id => /-an$/.test(id) ? '<input type="checkbox" id="' + id + '" disabled>'
            : (/-setup$/.test(id) ? '<button id="' + id + '">Reparieren</button>' : '<div id="' + id + '"></div>')).join('');
        const dom = new JSDOM('<!doctype html><html><body>' + body + '</body></html>',
            { url: 'https://example.invalid/settings', runScripts: 'outside-only' });
        const w = dom.window;
        w.localStorage.setItem('jarvis_token', 'tok');
        const aufrufe = [];
        const f = (url, opt) => {
            const u = String(url).split('?')[0];
            const methode = (opt && opt.method) || 'GET';
            aufrufe.push({ u, methode });
            const antw = server(u, methode);
            return Promise.resolve({ ok: antw !== null, json: () => Promise.resolve(antw) });
        };
        w.fetch = f; global.fetch = f;
        w.__confirm = true;
        w.confirm = () => w.__confirm;
        w.eval(lies('frontend/js/sitzung.js')); w.eval(lies('frontend/js/icons.js'));
        w.eval(I18N); w.eval(JS);
        w.SecurityIncidents._bind();
        return { w, aufrufe, M: w.SecurityIncidents };
    }
    const schalte = (w, id, an) => { const cb = w.document.getElementById(id); cb.checked = an; cb.dispatchEvent(new w.Event('change')); };
    const cb = (w, id) => w.document.getElementById(id);
    const posts = (s) => s.aufrufe.filter(a => a.methode === 'POST').map(a => a.u);
    const gets = (s, u) => s.aufrufe.filter(a => a.methode === 'GET' && a.u === u).length;

    // Internet-Sperre
    let eg = { ok: true, configured: true, nft_active: true };
    let s = welt((u, m) => {
        if (u === '/api/security/egress') return eg;
        if (u === '/api/security/egress/teardown') { eg = { ok: false, configured: false, nft_active: false }; return { ok: true, steps: [] }; }
        if (u === '/api/security/egress/setup') return { ok: false, steps: [{ ok: false, name: 'nft', detail: 'x' }] };
        return null;
    });
    if (!s.M || !s.M.renderEgress || !s.M.schaltenEgress) { console.log('ABBRUCH: SecurityIncidents ohne Schalter-Funktionen'); process.exit(2); }
    s.M.renderEgress(eg);
    check('Internet-Sperre: an laut Server -> Schalter an und bedienbar', cb(s.w, 'sec-egress-an').checked && !cb(s.w, 'sec-egress-an').disabled);
    s.w.__confirm = false; schalte(s.w, 'sec-egress-an', false); await warte(10);
    check('Internet-Sperre: Rueckfrage abgelehnt -> kein Aufruf, springt zurueck', posts(s).length === 0 && cb(s.w, 'sec-egress-an').checked);
    s.w.__confirm = true; schalte(s.w, 'sec-egress-an', false); await warte(20);
    check('Internet-Sperre: aus -> POST teardown', posts(s).join() === '/api/security/egress/teardown', posts(s).join());
    check('Internet-Sperre: danach Stand neu geladen, Schalter aus und bedienbar',
          gets(s, '/api/security/egress') >= 1 && !cb(s.w, 'sec-egress-an').checked && !cb(s.w, 'sec-egress-an').disabled);
    schalte(s.w, 'sec-egress-an', true); await warte(20);
    check('Internet-Sperre: an -> POST setup', posts(s).slice(-1)[0] === '/api/security/egress/setup');
    check('Internet-Sperre: gescheitertes Einschalten -> Schalter wieder aus (Server-Stand)', !cb(s.w, 'sec-egress-an').checked);
    s.M.renderEgress(null);
    check('Internet-Sperre: Stand nicht abfragbar -> Schalter nicht bedienbar', cb(s.w, 'sec-egress-an').disabled === true);
    s.w.close();

    // Automatische Sicherheitsupdates
    let ua = { ok: false, enabled: false, timers: {} };
    s = welt((u) => {
        if (u === '/api/security/unattended') return ua;
        if (u === '/api/security/unattended/setup') { ua = { ok: true, enabled: true, timers: {} }; return { ok: true, steps: [], status: ua }; }
        if (u === '/api/security/unattended/teardown') return { ok: false, pending: true, error: 'Root-Freigabe' };
        return null;
    });
    s.M.renderUnattended(ua);
    check('Sicherheitsupdates: aus laut Server -> Schalter aus', !cb(s.w, 'sec-unatt-an').checked && !cb(s.w, 'sec-unatt-an').disabled);
    s.w.__confirm = false; schalte(s.w, 'sec-unatt-an', true); await warte(10);
    check('Sicherheitsupdates: Rueckfrage abgelehnt -> kein Aufruf, springt zurueck', posts(s).length === 0 && !cb(s.w, 'sec-unatt-an').checked);
    s.w.__confirm = true; schalte(s.w, 'sec-unatt-an', true); await warte(20);
    check('Sicherheitsupdates: an -> POST setup, danach an', posts(s).join() === '/api/security/unattended/setup'
          && cb(s.w, 'sec-unatt-an').checked && gets(s, '/api/security/unattended') >= 1, posts(s).join());
    schalte(s.w, 'sec-unatt-an', false); await warte(20);
    check('Sicherheitsupdates: aus wartet auf Freigabe -> Schalter bleibt an (Server-Stand)',
          posts(s).slice(-1)[0] === '/api/security/unattended/teardown' && cb(s.w, 'sec-unatt-an').checked
          && /Root-Freigabe/.test(cb(s.w, 'sec-unatt-result').textContent));
    s.w.close();

    // Root-Broker (getrennter Betrieb)
    const br = { ok: true, mode: 'local-root', separated: false, pending: 0 };
    s = welt((u) => {
        if (u === '/api/broker/status') return br;
        if (u === '/api/broker/ops') return { ops: [] };
        if (u === '/api/broker/setup' || u === '/api/broker/teardown') return { ok: false, error: 'Skript fehlt' };
        return null;
    });
    s.M.renderBrokerStatus(br);
    check('Broker: Alt-Betrieb -> Schalter aus, bedienbar', !cb(s.w, 'sec-broker-an').checked && !cb(s.w, 'sec-broker-an').disabled);
    s.w.__confirm = false; schalte(s.w, 'sec-broker-an', true); await warte(10);
    check('Broker: Rueckfrage abgelehnt -> kein Aufruf, springt zurueck', posts(s).length === 0 && !cb(s.w, 'sec-broker-an').checked);
    s.w.__confirm = true; schalte(s.w, 'sec-broker-an', true); await warte(20);
    check('Broker: an -> POST setup', posts(s).join() === '/api/broker/setup', posts(s).join());
    check('Broker: gescheitert -> Meldung, Stand neu geladen, Schalter aus und bedienbar',
          /Skript fehlt/.test(cb(s.w, 'sec-broker-mode-result').textContent) && gets(s, '/api/broker/status') >= 1
          && !cb(s.w, 'sec-broker-an').checked && !cb(s.w, 'sec-broker-an').disabled);
    s.M.renderBrokerStatus({ ok: true, mode: 'broker', separated: true, pending: 0 });
    check('Broker: getrennter Betrieb -> Schalter an', cb(s.w, 'sec-broker-an').checked);
    schalte(s.w, 'sec-broker-an', false); await warte(20);
    check('Broker: aus -> POST teardown', posts(s).slice(-1)[0] === '/api/broker/teardown');
    s.w.close();

    fertig();
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
