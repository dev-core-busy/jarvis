/* Waechter: Mustererkennung (/muster, muster.js) – am ECHTEN Markup.
 *
 * Die ECHTE muster.html mit den echten Modulen (sitzung.js, icons.js, i18n.js,
 * muster.js), fetch als Attrappe mit der Antwortform der Endpunkte in main.py.
 * Dass die Seite muster.js einbindet, prueft test_mustererkennung.py als
 * REGEL – ein UI-Waechter, der seine Skripte selbst laedt, kann das nicht.
 *
 * Geprueft wird die EIGENSCHAFT:
 *   1. ohne permissions.muster bleibt die App verborgen (zurueck ins Portal)
 *   2. ohne Analyse: Hinweis sichtbar, Karten verborgen
 *   3. Drop-Zonen je Quelle, alles vom Server MASKIERT, Symbole aus icons.js
 *      (Muelleimer = Loeschen, Stift = Umbenennen), Zone „Quelle hinzufuegen"
 *   4. Ablegen per Ziehen: POST multipart an GENAU diese Quelle, mit allen
 *      Dateien; waehrend des Lesens ein drehender Kreis; Ergebnis sichtbar
 *   5. Wissensgruppen: Auswahl aus /api/muster/gruppen, Uebernehmen schickt
 *      die angehakten Kennungen (PATCH gruppen)
 *   6. Lauf: erst Einstellungen speichern, dann starten; laufend -> Kreis +
 *      Abbrechen, Start gesperrt
 *   7. Befunde: Hypothesen, Zeit, Welle, Begriffe, Cluster – maskiert; Klick
 *      auf einen Beleg holt GENAU dieses Dokument; das Fenster schliesst NICHT
 *      beim Klick auf den Hintergrund, wohl aber mit × und Escape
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
    else { fail++; console.log('  \x1b[31m✗\x1b[0m ' + name + (detail ? ' – ' + String(detail).slice(0, 300) : '')); }
}
function abbruch(t) { console.log('\x1b[31mABBRUCH: ' + t + '\x1b[0m'); process.exit(2); }
process.on('exit', function (code) {
    if (!bilanz && code === 0) { console.log('ABBRUCH: ohne Bilanzzeile'); process.exitCode = 1; }
});
const WACHHUND = require('./lib/wachhund')(function () {
    bilanz = true;
    console.log('✗ Wachhund: der Lauf haengt (>40 s)');
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
}, 40000);
WACHHUND.unref && WACHHUND.unref();

const lies = function (p) { return fs.readFileSync(path.join(ROOT, p), 'utf8'); };
const HTML = lies('frontend/muster.html');
const JS = { sitzung: lies('frontend/js/sitzung.js'), icons: lies('frontend/js/icons.js'),
             i18n: lies('frontend/js/i18n.js'), muster: lies('frontend/js/muster.js') };
const BOESE = '<img src=x onerror="window.__xss=1">';
function schlaf(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

const AID = 'a1b2c3d4e5f6', Q1 = '111111111111', Q2 = '222222222222';
function meta(lauf) {
    return { id: AID, name: 'Release ' + BOESE, besitzer: 'anna', einstellungen: { fenster_tage: 14, min_treffer: 3, min_cluster: 3 },
             lauf: lauf || {}, quellen: [
                 { id: Q1, name: 'Tickets ' + BOESE, dokumente: 120, gruppen: [], inhalte: [{ name: 'jira' + BOESE + '.zip', dokumente: 120 }] },
                 { id: Q2, name: 'Code', dokumente: 0, gruppen: ['g1'], inhalte: [] }] };
}
const BELEG_T = { q: Q1, d: 'd00007', titel: 'PRJA-7 ' + BOESE, datum: '2026-03-23' };
const BELEG_C = { q: Q2, d: 'd00040', titel: 'Rundung umgestellt', datum: '2026-03-22' };
const ERGEBNIS = {
    statistik: [{ q: Q1, name: 'Tickets', dokumente: 120, datiert: 120, von: '2026-01-01', bis: '2026-05-30' }],
    hinweise: ['Hinweis ' + BOESE],
    deutung: { hypothesen: [{ titel: 'Rundung ' + BOESE, aussage: 'Tickets nach Commit', sicherheit: 'mittel', befunde: ['z1', 'w1'], pruefen: 'Diff ansehen' }] },
    befunde: {
        zeit: [{ art: 'zeit', begriff: 'rechnungsbetrag' + BOESE, p: 1e-9, faktor: 11.2, fenster: 14, gleich: ['invoice'],
                 ereignis: { q: Q2, datum: '2026-03-22', belege: [BELEG_C] },
                 wirkung: { q: Q1, vorher: 0, nachher: 42, gesamt_vorher: 7, gesamt_nachher: 53, belege: [BELEG_T] },
                 reihe: { start: '2026-01-25', wochen: [0, 0, 1, 0, 0, 0, 0, 0, 21, 21, 0, 0] } }],
        cluster: [{ art: 'cluster', q: Q1, nr: 1, groesse: 42, name: 'Rundungsfehler ' + BOESE, begriffe: ['rechnung', 'cent'],
                    von: '2026-03-22', bis: '2026-04-04', belege: [BELEG_T], reihe: { start: '2026-03-08', wochen: [0, 0, 21, 21] } }],
        welle: [{ art: 'welle', cluster: 1, q: Q1, p: 1e-8, start: '2026-03-22', vorher: 0, nachher: 42, fenster: 14,
                  ausloeser: [Object.assign({ gemeinsam: ['rechnungsbetrag'] }, BELEG_C)] }],
        quer: [{ art: 'quer', begriff: 'invoiceservice', score: 3, quellen: [
            { q: Q1, anzahl: 42, von: 120, belege: [BELEG_T] }, { q: Q2, anzahl: 1, von: 60, belege: [BELEG_C] }] }]
    }
};

async function seite(cfg) {
    cfg = cfg || {};
    const vc = new (require('./lib/jsdom_laden')().VirtualConsole)();
    vc.on('jsdomError', function (e) { if (!/navigation/.test(String(e && e.message))) console.log('jsdom: ' + e); });
    const dom = new JSDOM(HTML, { url: 'https://localhost/muster', runScripts: 'outside-only', virtualConsole: vc });
    const win = dom.window;
    win.localStorage.setItem('jarvis_token', 'test-token');
    win.localStorage.setItem('jarvis_user', 'anna');
    win.matchMedia = win.matchMedia || function () {
        return { matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} };
    };
    win.confirm = function () { return true; };
    win.prompt = function () { return null; };
    const gerufen = [];
    const zustand = { meta: cfg.meta || meta(), analysen: cfg.analysen };
    function antwort(koerper, status) {
        status = status || 200;
        return Promise.resolve({ ok: status < 400, status: status, json: function () { return Promise.resolve(koerper); } });
    }
    const attrappe = function (url, o) {
        o = o || {};
        const voll = String(url), p = voll.split('?')[0], m = (o.method || 'GET').toUpperCase();
        gerufen.push({ pfad: p, url: voll, methode: m, opt: o });
        if (p === '/api/me') return antwort({ username: 'anna', permissions: cfg.perm === false ? {} : { muster: true } });
        if (p === '/api/muster/gruppen') return antwort({ ok: true, gruppen: [{ id: 'g1', name: 'Handbuch ' + BOESE, anzahl: 5 },
                                                                            { id: 'g2', name: 'FAQ', anzahl: 2 }] });
        if (p === '/api/muster/analysen' && m === 'GET') return antwort({ ok: true, analysen: zustand.analysen !== undefined ? zustand.analysen : [zustand.meta] });
        if (p === '/api/muster/analysen/' + AID && m === 'GET') return antwort({ ok: true, analyse: zustand.meta });
        if (p === '/api/muster/analysen/' + AID && m === 'PATCH') return antwort({ ok: true, analyse: zustand.meta });
        if (p === '/api/muster/analysen/' + AID + '/ergebnis') return antwort({ ok: true, ergebnis: cfg.ergebnis === undefined ? ERGEBNIS : cfg.ergebnis });
        if (/\/dateien$/.test(p) && m === 'POST') {
            return new Promise(function (r) { zustand.uploadFreigabe = r; }).then(function () {
                return antwort({ ok: true, dateien: [{ name: 'x.zip', neu: 120, ersetzt: 3, gesamt: 123, gekappt: 0 }],
                                 abgelehnt: [{ name: 'x.zip: prog' + BOESE + '.exe', grund: 'Format' }], abgelehnt_gesamt: 1, analyse: zustand.meta });
            });
        }
        if (p === '/api/muster/analysen/' + AID + '/lauf' && m === 'POST') {
            zustand.meta = meta({ laeuft: true, phase: 'zeit' });
            return antwort({ ok: true, gestartet: true });
        }
        if (p === '/api/muster/analysen/' + AID + '/dokument') return antwort({ ok: true, dokument: { titel: 'PRJA-7 ' + BOESE,
            text: 'Volltext ' + BOESE, datum: '2026-03-23', datum_quelle: 'Erstellt', herkunft: 'jira.csv' } });
        return antwort({ ok: true, analyse: zustand.meta });
    };
    win.fetch = attrappe;
    global.fetch = attrappe;
    win.eval(JS.sitzung);
    win.eval(JS.icons);
    win.eval(JS.i18n);
    win.eval(JS.muster);
    for (let i = 0; i < 80; i++) {
        await schlaf(5);
        if (gerufen.some(function (g) { return /\/ergebnis$/.test(g.pfad); }) || (cfg.perm === false && i > 20)
            || (cfg.analysen && !cfg.analysen.length && i > 30)) break;
    }
    await schlaf(30);
    return { win: win, doc: win.document, gerufen: gerufen, zustand: zustand };
}
function klick(s, el) {
    if (!el) throw new Error('Element fehlt');
    el.dispatchEvent(new s.win.MouseEvent('click', { bubbles: true }));
}
function sichtbar(s, id) { const e = s.doc.getElementById(id); return !!e && !e.classList.contains('hidden'); }

(async function () {
    abschnitt('1. ohne Freigabe');
    let s = await seite({ perm: false });
    check('App bleibt verborgen', !sichtbar(s, 'mu-app'));
    check('keine Datenabfrage ohne Freigabe', !s.gerufen.some(function (g) { return /\/api\/muster\//.test(g.pfad); }),
          s.gerufen.map(function (g) { return g.pfad; }));
    s.win.close();

    abschnitt('2. ohne Analyse');
    s = await seite({ analysen: [] });
    check('Positivkontrolle: App sichtbar', sichtbar(s, 'mu-app'));
    check('Hinweis „noch keine Analyse“ sichtbar', sichtbar(s, 'mu-keine'));
    check('Quellen- und Lauf-Karte verborgen', !sichtbar(s, 'mu-quellen-karte') && !sichtbar(s, 'mu-lauf-karte'));
    s.win.close();

    abschnitt('3. Drop-Zonen');
    s = await seite();
    const zonen = s.doc.querySelectorAll('#mu-zonen [data-zone]');
    check('Positivkontrolle: zwei Zonen gezeichnet', zonen.length === 2, zonen.length);
    check('Zone je Quelle mit Kennung', zonen[0] && zonen[0].getAttribute('data-zone') === Q1 && zonen[1].getAttribute('data-zone') === Q2);
    check('nichts vom Server ausgefuehrt (maskiert)', !s.win.__xss && !s.doc.querySelector('#mu-app img'),
          s.doc.querySelector('#mu-app img') && s.doc.querySelector('#mu-app img').outerHTML);
    check('Name der Quelle als Text sichtbar', /Tickets <img/.test(zonen[0].textContent));
    const loesch = zonen[0].querySelector('[data-aktion="q-loeschen"]');
    check('Loeschen traegt den Muelleimer', !!(loesch && loesch.querySelector('.jv-ico-trash, svg')) && !/[🗑✖❌]/u.test(loesch.textContent));
    const ren = zonen[0].querySelector('[data-aktion="q-umbenennen"]');
    check('Umbenennen traegt den Stift', !!(ren && ren.querySelector('svg')));
    check('Wissensgruppe der zweiten Quelle als Chip (Name aufgeloest, maskiert)',
          /Handbuch <img/.test(zonen[1].querySelector('.mu-chips') ? zonen[1].querySelector('.mu-chips').textContent : ''));
    check('Zone „Quelle hinzufuegen“ vorhanden', !!s.doc.querySelector('#mu-zonen [data-aktion="q-neu"]'));
    check('Einstellungen aus der Analyse vorbelegt', s.doc.getElementById('mu-fenster').value === '14');

    abschnitt('4. Ablegen per Ziehen');
    const f1 = new s.win.File(['a'], 'tickets.zip'), f2 = new s.win.File(['b'], 'git.log');
    const ev = new s.win.Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(ev, 'dataTransfer', { value: { files: [f1, f2] } });
    s.doc.querySelector('#mu-zonen [data-zone="' + Q2 + '"] .mu-zone-ziel').dispatchEvent(ev);
    await schlaf(20);
    const up = s.gerufen.filter(function (g) { return /\/dateien$/.test(g.pfad); });
    check('genau EIN Upload an genau diese Quelle', up.length === 1 && up[0].pfad === '/api/muster/analysen/' + AID + '/quellen/' + Q2 + '/dateien',
          up.map(function (g) { return g.pfad; }));
    const fd = up[0] && up[0].opt.body;
    check('beide Dateien im Feld „files“', !!(fd && fd.getAll && fd.getAll('files').length === 2), fd && fd.getAll && fd.getAll('files').length);
    check('waehrend des Lesens: drehender Kreis in der Zone',
          !!s.doc.querySelector('#mu-zonen [data-zone="' + Q2 + '"] .jv-pkg-spin'));
    check('Ablegen wurde nicht vom Browser uebernommen (preventDefault)', ev.defaultPrevented);
    s.zustand.uploadFreigabe();
    await schlaf(30);
    const st = s.doc.getElementById('mu-quellen-status').textContent;
    check('Ergebnis sichtbar (Anzahl + Ablehnung maskiert)', /120/.test(st) && /prog<img/.test(st) && !s.win.__xss, st);
    check('Kreis nach dem Lesen weg', !s.doc.querySelector('#mu-zonen .jv-pkg-spin'));

    abschnitt('5. Wissensgruppen');
    klick(s, s.doc.querySelector('#mu-zonen [data-zone="' + Q1 + '"] [data-aktion="gruppen"]'));
    await schlaf(30);
    const kaesten = s.doc.querySelectorAll('[data-gruppen-fuer="' + Q1 + '"] input[type=checkbox]');
    check('Auswahl mit allen Gruppen', kaesten.length === 2, kaesten.length);
    if (kaesten[1]) kaesten[1].checked = true;
    klick(s, s.doc.querySelector('[data-aktion="gruppen-speichern"][data-q="' + Q1 + '"]'));
    await schlaf(30);
    const pg = s.gerufen.filter(function (g) { return g.methode === 'PATCH' && /\/quellen\//.test(g.pfad); });
    check('PATCH mit genau den angehakten Gruppen', pg.length === 1 && pg[0].pfad.endsWith('/quellen/' + Q1)
          && JSON.parse(pg[0].opt.body).gruppen.join() === 'g2', pg.map(function (g) { return g.opt.body; }));

    abschnitt('6. Lauf');
    s.doc.getElementById('mu-fenster').value = '21';
    klick(s, s.doc.getElementById('mu-start'));
    await schlaf(40);
    const folge = s.gerufen.filter(function (g) { return (g.methode === 'PATCH' && g.pfad === '/api/muster/analysen/' + AID)
                                                      || (g.methode === 'POST' && /\/lauf$/.test(g.pfad)); });
    check('erst Einstellungen (Fenster 21), dann Start', folge.length === 2 && folge[0].methode === 'PATCH'
          && JSON.parse(folge[0].opt.body).einstellungen.fenster_tage === 21 && folge[1].methode === 'POST',
          folge.map(function (g) { return g.methode + ' ' + g.pfad + ' ' + (g.opt.body || ''); }));
    check('laufend: Kreis + Abbrechen sichtbar, Start gesperrt', sichtbar(s, 'mu-spin') && sichtbar(s, 'mu-abbrechen')
          && s.doc.getElementById('mu-start').disabled);
    check('laufend: Phase als Text', /Zeitliche/.test(s.doc.getElementById('mu-lauf-status').textContent),
          s.doc.getElementById('mu-lauf-status').textContent);
    s.win.close();

    abschnitt('7. Befunde und Belege');
    s = await seite();
    const karte = s.doc.getElementById('mu-ergebnis-karte');
    check('Ergebniskarte sichtbar', sichtbar(s, 'mu-ergebnis-karte'));
    check('alle fuenf Arten gezeichnet', ['mu-hypothesen', 'mu-zeit', 'mu-welle', 'mu-quer', 'mu-cluster'].every(function (id) {
        return s.doc.getElementById(id).querySelector('.mu-befund'); }));
    check('Befunde maskiert', !karte.querySelector('img') && !s.win.__xss && /rechnungsbetrag<img/.test(karte.textContent));
    check('Zeit-Befund nennt 0 davor / 42 danach', /0 Dokumente in den 14 Tagen davor, 42 danach/.test(s.doc.getElementById('mu-zeit').textContent),
          s.doc.getElementById('mu-zeit').textContent.slice(0, 200));
    check('Zeit-Befund mit Wochenbalken und Ereignismarke', !!s.doc.querySelector('#mu-zeit .mu-reihe rect.is-balken')
          && !!s.doc.querySelector('#mu-zeit .mu-reihe line.is-marke'));
    check('Welle nennt den Ausloeser samt gemeinsamem Begriff', /Rundung umgestellt/.test(s.doc.getElementById('mu-welle').textContent)
          && /rechnungsbetrag/.test(s.doc.getElementById('mu-welle').textContent));
    const beleg = s.doc.querySelector('#mu-zeit .mu-beleg[data-d="d00007"]');
    klick(s, beleg);
    await schlaf(30);
    const dok = s.gerufen.filter(function (g) { return /\/dokument$/.test(g.pfad); });
    check('Klick holt GENAU diesen Beleg', dok.length === 1 && /q=111111111111&d=d00007$/.test(dok[0].url), dok.map(function (g) { return g.url; }));
    check('Fenster offen, Volltext maskiert', sichtbar(s, 'mu-dialog') && /Volltext <img/.test(s.doc.getElementById('mu-dialog-text').textContent)
          && !s.doc.querySelector('#mu-dialog img'));
    klick(s, s.doc.getElementById('mu-dialog'));
    check('Klick auf den Hintergrund schliesst NICHT', sichtbar(s, 'mu-dialog'));
    check('Schliessen-Knopf traegt das ×-Symbol', !!s.doc.querySelector('#mu-dialog-zu svg'));
    s.doc.dispatchEvent(new s.win.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    check('Escape schliesst', !sichtbar(s, 'mu-dialog'));
    klick(s, beleg);
    await schlaf(30);
    klick(s, s.doc.getElementById('mu-dialog-zu'));
    check('× schliesst', !sichtbar(s, 'mu-dialog'));
    s.win.close();

    bilanz = true;
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch(function (e) {
    bilanz = true;
    console.log('ABBRUCH: ' + (e && e.stack || e));
    console.log('\nErgebnis: ' + ok + ' OK, ' + (fail + 1) + ' FAIL');
    process.exit(1);
});
