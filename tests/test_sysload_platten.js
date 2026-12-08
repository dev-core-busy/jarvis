#!/usr/bin/env node
/**
 * /portal → Systemauslastung, Kachel „Festplatte“: die Dateisysteme stehen
 * nach LAUFWERK geordnet (Meldung des Betreibers 2026-12-08: „man kann nicht
 * erkennen, wie viele Festplatten ein System hat“ – die Kachel listete nur
 * Einhaengepunkte).
 *
 * GEMESSEN WIRD AM ECHTEN MODUL: `sysload.js` geladen, Kasten ueber die
 * oeffentliche Schnittstelle geoeffnet, `/api/system/load` liefert eine
 * Attrappe in der ECHTEN Antwortform (Felder aus backend/system_load.py:
 * `platte.laufwerke`, je Dateisystem `laufwerke` und `geraet`).
 *
 *   1. je Laufwerk genau ein Kasten, mit Name, Modell, Groesse, eigener Rate
 *   2. jedes Dateisystem steht unter SEINEM Laufwerk
 *   3. eine Platte ohne Dateisystem erscheint trotzdem (sonst stimmt die Zahl nicht)
 *   4. Dateisystem ueber zwei Platten (RAID/LVM) unter gemeinsamem Kopf,
 *      unbekanntes unter „nicht ermittelbar“ – nie stillschweigend verloren
 *   5. Zahl der Laufwerke steht als Text in der Kachel
 *   6. alte Antwort ohne `laufwerke` -> flache Liste wie bisher
 *
 *   node tests/test_sysload_platten.js
 */
require('./lib/bilanz')();   // Absturz -> Exit 2, nicht 1 (test_waechter_bilanz.js)
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');

let ok = 0, fail = 0;
const pruefe = (b, t, d) => { if (b) { ok++; console.log('  ✓ ' + t); }
                              else { fail++; console.log('  ✗ ' + t + (d ? ' – ' + d : '')); } };
const abschnitt = (t) => console.log('\n=== ' + t + ' ===');
process.on('unhandledRejection', e => { fail++; console.log('  ✗ unbehandelte Zurueckweisung: ' + (e && e.message)); });
let _bilanz = false;
process.on('exit', (c) => { if (!_bilanz && c === 0) {
    console.log('  ✗ ABBRUCH: keine Bilanzzeile – der Lauf ist vorzeitig beendet'); process.exitCode = 1; } });
require('./lib/wachhund')(() => { console.log('  ✗ ABBRUCH: der Lauf haengt (kein Ergebnis nach 30 s)'); process.exit(1); }, 30000);

const { JSDOM } = require('./lib/jsdom_laden')();
const SRC = fs.readFileSync(path.join(ROOT, 'frontend/js/sysload.js'), 'utf8');
const SITZUNG = fs.readFileSync(path.join(ROOT, 'frontend/js/sitzung.js'), 'utf8');

const GIB = 1024 ** 3;
const fsEintrag = (mount, geraet, laufwerke) => ({ mount, geraet, laufwerke, fstype: 'ext4',
    gesamt: 10 * GIB, belegt: 2 * GIB, frei: 8 * GIB, prozent: 20 });
const MIT = {
    io: { lesen_rate: 0, schreiben_rate: 651 * 1024 },
    laufwerke: [
        { name: 'sda', modell: 'Virtual disk', groesse: 100 * GIB, lesen_rate: 0, schreiben_rate: 1024 },
        { name: 'sdb', modell: 'Datenplatte', groesse: 50 * GIB, lesen_rate: 2048, schreiben_rate: 0 },
        { name: 'sdc', modell: 'Leer', groesse: 20 * GIB, lesen_rate: 0, schreiben_rate: 0 },
        { name: 'sdd', modell: '', groesse: 20 * GIB, lesen_rate: null, schreiben_rate: null },
        { name: 'sde', modell: '', groesse: 20 * GIB, lesen_rate: 0, schreiben_rate: 0 },
    ],
    partitionen: [
        fsEintrag('/', 'sda1', ['sda']),
        fsEintrag('/boot', 'sda2', ['sda']),
        fsEintrag('/srv/jarvis', 'sdb1', ['sdb']),
        fsEintrag('/daten', 'md0', ['sdd', 'sde']),
        fsEintrag('/raetsel', 'xyz', []),
    ],
};
const OHNE = { io: { lesen_rate: 1, schreiben_rate: 1 },
               partitionen: [fsEintrag('/', 'sda1', ['sda']), fsEintrag('/boot', 'sda2', ['sda'])] };

const antwort = (platte) => ({
    host: 'dev', erzeugt_am: '2026-12-08T10:00:00', fenster_s: 0.5, prozesse_gesamt: 1,
    cpu: { prozent: 30, kerne: 2, je_kern: [10, 20], last: [1, 1, 1] },
    speicher: { prozent: 50, belegt: 4e9, gesamt: 8e9, swap_gesamt: 0 },
    netz: { rx_rate: 1, tx_rate: 2, rx_gesamt: 3, tx_gesamt: 4 },
    platte, prozesse: [{ pid: 1, name: 'init', user: 'root', cpu: 1, rss: 1, threads: 1, cmd: '' }],
});

const warte = (ms) => new Promise(r => setTimeout(r, ms));

async function kachel(platte) {
    const dom = new JSDOM('<!doctype html><body><div id="cpu-bar"></div></body>',
                          { url: 'https://h/portal', runScripts: 'outside-only' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_token', 'x');
    // Node hat ein eigenes globales fetch – das Modul laeuft im Fenster (Register).
    w.fetch = (url) => {
        const pfad = String(url).split('?')[0];
        if (pfad === '/api/me') return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ is_admin: true }) });
        if (pfad === '/api/system/load') return Promise.resolve({ ok: true, status: 200,
            json: () => Promise.resolve(JSON.parse(JSON.stringify(antwort(platte)))) });
        return Promise.reject(new Error('unerwartet: ' + pfad));
    };
    w.eval(SITZUNG);
    w.eval(SRC);
    await warte(50);
    if (!w.JarvisSysLoad) { console.log('ABBRUCH: Modul nicht geladen'); process.exit(2); }
    w.JarvisSysLoad.oeffnen();
    await warte(80);
    const tiles = Array.from(w.document.querySelectorAll('.jv-load-tile'));
    const t = tiles.find(x => /Festplatte/.test((x.querySelector('.jv-load-tile-h span') || {}).textContent || ''));
    return { w, t, dom };
}

(async () => {
    const { w, t, dom } = await kachel(MIT);

    abschnitt('0. Positivkontrolle');
    pruefe(!!t, 'Kachel „Festplatte“ gezeichnet');
    if (!t) { console.log('ABBRUCH: keine Festplatten-Kachel – Messung ohne Aussage'); process.exit(2); }
    const kaesten = Array.from(t.querySelectorAll('.jv-load-dev'));
    const kopf = (k) => (k.querySelector('.jv-load-dev-name') || {}).textContent || '';
    const mounts = (k) => Array.from(k.querySelectorAll('.jv-load-part .jv-load-mono'))
        .map(e => (e.firstChild && e.firstChild.nodeType === 3 ? e.firstChild.textContent : e.textContent).trim());
    const kastenVon = (name) => kaesten.find(k => {
        const b = k.querySelector('.jv-load-dev-name b');
        return b && b.textContent.trim() === name;
    });

    abschnitt('1. Je Laufwerk ein Kasten mit Name, Modell, Groesse, Rate');
    for (const n of ['sda', 'sdb', 'sdc', 'sdd', 'sde']) pruefe(!!kastenVon(n), `Kasten fuer ${n}`);
    const sda = kastenVon('sda');
    pruefe(sda && /Virtual disk/.test(kopf(sda)), 'Modell im Kopf von sda', sda && kopf(sda));
    pruefe(sda && /100 GiB/.test(sda.querySelector('.jv-load-dev-h').textContent), 'Groesse im Kopf von sda');
    const sdb = kastenVon('sdb');
    pruefe(sdb && /2,0 KiB\/s/.test((sdb.querySelector('.jv-load-dev-sub') || {}).textContent || ''),
        'eigene Leserate von sdb', sdb && (sdb.querySelector('.jv-load-dev-sub') || {}).textContent);
    const sdd = kastenVon('sdd');
    pruefe(sdd && !sdd.querySelector('.jv-load-dev-sub'), 'ohne Messwert keine erfundene Rate (sdd)');

    abschnitt('2. Jedes Dateisystem unter SEINEM Laufwerk');
    pruefe(sda && JSON.stringify(mounts(sda)) === '["/","/boot"]', '/ und /boot unter sda', sda && JSON.stringify(mounts(sda)));
    pruefe(sdb && JSON.stringify(mounts(sdb)) === '["/srv/jarvis"]', '/srv/jarvis unter sdb', sdb && JSON.stringify(mounts(sdb)));
    pruefe(sda && /sda1/.test(sda.textContent), 'Geraetename (sda1) steht an der Zeile');

    abschnitt('3. Platte ohne Dateisystem erscheint');
    const sdc = kastenVon('sdc');
    pruefe(sdc && mounts(sdc).length === 0 && !!sdc.querySelector('.jv-load-dev-leer'),
        'sdc mit Hinweis „kein eingehängtes Dateisystem“');

    abschnitt('4. Mehrere Platten / unbekannt – nichts geht verloren');
    const raid = kastenVon('sdd + sde');
    pruefe(raid && JSON.stringify(mounts(raid)) === '["/daten"]', '/daten unter „sdd + sde“', raid && JSON.stringify(mounts(raid)));
    const sonst = kaesten.find(k => /nicht ermittelbar/.test(kopf(k)));
    pruefe(sonst && JSON.stringify(mounts(sonst)) === '["/raetsel"]', '/raetsel unter „nicht ermittelbar“');
    const alle = kaesten.reduce((a, k) => a.concat(mounts(k)), []).sort();
    pruefe(JSON.stringify(alle) === JSON.stringify(MIT.partitionen.map(p => p.mount).sort()),
        'jedes Dateisystem genau einmal', JSON.stringify(alle));

    abschnitt('5. Zahl der Laufwerke als Text');
    pruefe(/5 Laufwerke/.test(t.textContent), '„5 Laufwerke“ steht in der Kachel');
    pruefe(/210 GiB/.test(t.textContent), 'Gesamtgroesse 210 GiB steht in der Kachel');
    w.close(); dom.window.close();

    abschnitt('6. Alte Antwort ohne Laufwerke -> flache Liste');
    const alt = await kachel(OHNE);
    pruefe(alt.t && alt.t.querySelectorAll('.jv-load-dev').length === 0
        && alt.t.querySelectorAll('.jv-load-part').length === 2, 'zwei Zeilen, keine Kaesten');
    alt.w.close();

    _bilanz = true;
    console.log(`\nErgebnis: ${ok}/${ok + fail}`);
    process.exit(fail ? 1 : 0);
})();
