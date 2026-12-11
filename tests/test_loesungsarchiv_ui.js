#!/usr/bin/env node
/* UI-Waechter: Loesungsarchiv – Mehrfachauswahl der Jira-Bereiche und der
 * Wissensgruppen (2026-11-02, Bauform wie "Erlaubte Netze fuer SSH").
 *
 * Gemessen wird WIRKLICH: echte settings.html, echtes jira.js/icons.js/
 * i18n.js in jsdom, geklickt wird auf die gezeichneten Knoepfe, und der
 * abgeschickte Rumpf von "Speichern" wird eingefangen. Ein Quelltext-Test
 * belegte nichts – die Auswahl lebt in Arbeitskopien, und der haeufigste
 * Fehler ist ein Knopf, der zeichnet, aber nichts in den Rumpf bringt.
 *
 * Lauf:  timeout 90 node tests/test_loesungsarchiv_ui.js
 */
'use strict';

require('./lib/bilanz')();   // Absturz -> Exit 2, nicht 1
const fs = require('fs');
const path = require('path');
// settings.html in jsdom ohne die Inhalte fremder Reiter (2026-11-23, Laufzeit;
// tests/lib/seite_ausschnitt.js, mitReitern). Textpruefungen lesen weiter die volle Seite.
const { JSDOM } = require('./lib/seite_ausschnitt')
    .mitReitern(require('./lib/jsdom_laden')(), ['settings-tab-jira']);

const ROOT = path.resolve(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
let ok = 0, fail = 0;
function check(name, cond, detail) {
    if (cond) ok++; else fail++;
    console.log((cond ? '  \x1b[32m✓\x1b[0m ' : '  \x1b[31m✗\x1b[0m ') + name
        + (!cond && detail ? ' – ' + detail : ''));
}
function section(t) { console.log('\n\x1b[1m' + t + '\x1b[0m'); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const JIRA = [{ key: 'PRJA', name: 'Projekt A' }, { key: 'PRJB', name: 'Projekt B' },
              { key: 'PRJC', name: 'Contoso Service' }];
// Mehr Bereiche als der Vorschlags-Deckel, um "… und N weitere" zu messen.
for (let i = 0; i < 60; i++) JIRA.push({ key: 'X' + i, name: 'Extra ' + i });

function mkFetch(state) {
    return function (url, opts) {
        const u = String(url).split('?')[0];
        const method = (opts && opts.method) || 'GET';
        let body = null;
        try { body = opts && opts.body ? JSON.parse(opts.body) : null; } catch (e) { body = null; }
        state.calls.push({ method, url: u, body });
        const j = (data) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(data),
                                              text: () => Promise.resolve('') });
        if (u === '/api/jira/admin/loesungsarchiv/bereiche') return j({ ok: true, bereiche: JIRA });
        if (u === '/api/jira/admin/loesungsarchiv' && method === 'GET') {
            return j({ ok: true, einstellungen: state.einst, gruppen: state.gruppen,
                       tickets_verarbeitet: 0, eintraege: 0, veroeffentlicht: 0,
                       letzter_lauf: state.letzter || null, naechster_lauf: null, laeuft: state.laeuft || null,
                       ablage: state.ablage });
        }
        if (u === '/api/jira/admin/loesungsarchiv/stopp' && method === 'POST') {
            // Antwortform wie main.jira_loesungsarchiv_stopp
            if (!state.laeuft) return j({ ok: false, error: 'Es läuft gerade keine Auswertung.' });
            state.laeuft = Object.assign({}, state.laeuft, { stopp: true });
            return j({ ok: true, stopp: true });
        }
        if (u === '/api/jira/admin/loesungsarchiv' && method === 'POST') {
            state.gespeichert = body;
            state.einst = Object.assign({}, state.einst, body);
            return j({ ok: true });
        }
        return j({ ok: true, global: [], eigene: [] });
    };
}

function makeDom(state) {
    const dom = new JSDOM(read('frontend/settings.html'),
        { runScripts: 'outside-only', url: 'https://localhost/settings' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_token', 'tok');
    w.confirm = () => true; w.alert = () => {}; w.scrollTo = () => {};
    w.fetch = mkFetch(state);
    w.eval(read('frontend/js/sitzung.js'));
    w.eval(read('frontend/js/icons.js'));
    w.eval(read('frontend/js/i18n.js'));
    w.eval(read('frontend/js/jira.js'));
    return dom;
}

const chips = (d, id) => Array.from(d.querySelectorAll('#' + id + ' .sec-ssh-chip code')).map((c) => c.textContent);
const vorschlag = (d, id, wert) => Array.from(d.querySelectorAll('#' + id + ' [data-larch-dazu]'))
    .find((b) => b.getAttribute('data-wert') === wert) || null;
const weg = (d, id, wert) => Array.from(d.querySelectorAll('#' + id + ' [data-larch-weg]'))
    .find((b) => b.getAttribute('data-wert') === wert) || null;
function klick(w, el, was) {
    if (!el) { check('Bedienelement vorhanden: ' + was, false); return false; }
    el.dispatchEvent(new w.Event('click', { bubbles: true }));
    return true;
}

(async () => {
    const state = { calls: [], gespeichert: null,
                    einst: { aktiv: true, bereiche: ['PRJA'], start: '2026-09-01', schwelle: 5,
                             cron: '30 2 * * *', gruppen: ['g1'] },
                    gruppen: [{ id: 'g1', name: 'Technik' }, { id: 'g2', name: 'Vertrieb' },
                              { id: 'g3', name: 'Leitung' }],
                    ablage: { privat: 'data/loesungsarchiv', entwuerfe: 150, ziel: 'data/rag/technik/loesungsarchiv',
                              veroeffentlicht: [{ ordner: 'data/rag/technik/loesungsarchiv/PRJA', dateien: 3 }] } };
    const dom = makeDom(state);
    const w = dom.window, d = w.document;

    section('0. Positivkontrolle');
    if (!w.JiraManager) { console.log('JiraManager fehlt – NICHT PRUEFBAR'); process.exit(2); }
    w.JiraManager.onShow();
    await sleep(150);
    const geladen = state.calls.some((c) => c.url === '/api/jira/admin/loesungsarchiv/bereiche');
    check('(Positivkontrolle) Einstellungen und Jira-Bereiche wurden geholt', geladen
          && state.calls.some((c) => c.url === '/api/jira/admin/loesungsarchiv' && c.method === 'GET'));
    if (!d.getElementById('jlarch-bereiche-liste')) { console.log('Markup fehlt – NICHT PRUEFBAR'); process.exit(2); }

    section('0b. Ablageorte in der Uebersicht');
    const zt = (d.getElementById('jlarch-zustand') || {}).textContent || '';
    check('Zwischenablage mit Pfad und Zahl', /data\/loesungsarchiv\/entwuerfe/.test(zt) && /150 Entwürfe/.test(zt), zt);
    check('veroeffentlichter Ordner mit Pfad und Zahl',
          /data\/rag\/technik\/loesungsarchiv\/PRJA/.test(zt) && /3 Dateien/.test(zt), zt);

    section('1. Gespeicherter Stand wird als Liste gezeigt');
    check('gewaehlter Bereich steht als Eintrag mit Muelleimer',
          chips(d, 'jlarch-bereiche-liste').join(',') === 'PRJA' && !!weg(d, 'jlarch-bereiche-liste', 'PRJA')
          && !!d.querySelector('#jlarch-bereiche-liste .jv-ico-trash'), chips(d, 'jlarch-bereiche-liste'));
    check('gewaehlter Bereich steht NICHT mehr unter den Vorschlaegen',
          !vorschlag(d, 'jlarch-bereiche-vorschlaege', 'PRJA'));
    check('andere Bereiche sind Vorschlaege', !!vorschlag(d, 'jlarch-bereiche-vorschlaege', 'PRJB'));
    const vsZahl = d.querySelectorAll('#jlarch-bereiche-vorschlaege [data-larch-dazu]').length;
    check('Vorschlaege sind gedeckelt, der Rest wird beziffert',
          vsZahl === 40 && /weitere/.test(d.getElementById('jlarch-bereiche-vorschlaege').textContent),
          String(vsZahl));
    check('gewaehlte Wissensgruppe als Eintrag', chips(d, 'jlarch-gruppen-liste').join(',') === 'Technik',
          chips(d, 'jlarch-gruppen-liste'));
    check('uebrige Gruppen als Vorschlaege',
          !!vorschlag(d, 'jlarch-gruppen-vorschlaege', 'g2') && !vorschlag(d, 'jlarch-gruppen-vorschlaege', 'g1'));
    const kopf = (id) => ((d.getElementById(id) || {}).textContent || '').trim();
    const inSummary = (id) => { const e = d.getElementById(id); return !!(e && e.closest('summary')); };
    check('Kopfzeile "Jira-Bereiche" nennt die Auswahl (auch zugeklappt, in der summary)',
          inSummary('jlarch-bereiche-kopf') && kopf('jlarch-bereiche-kopf') === '– PRJA', kopf('jlarch-bereiche-kopf'));
    check('Kopfzeile "Wissensgruppen" nennt die Gruppe mit Namen, nicht mit Kennung',
          inSummary('jlarch-gruppen-kopf') && kopf('jlarch-gruppen-kopf') === '– Technik', kopf('jlarch-gruppen-kopf'));
    check('kein Hinweis "ungespeichert" im Ausgangszustand',
          d.getElementById('jlarch-ungespeichert').style.display === 'none');

    section('2. Hinzufuegen und Entfernen per Klick');
    klick(w, vorschlag(d, 'jlarch-bereiche-vorschlaege', 'PRJB'), 'Vorschlag PRJB');
    check('Klick auf Vorschlag nimmt den Bereich auf', chips(d, 'jlarch-bereiche-liste').join(',') === 'PRJA,PRJB',
          chips(d, 'jlarch-bereiche-liste'));
    klick(w, vorschlag(d, 'jlarch-gruppen-vorschlaege', 'g3'), 'Vorschlag g3');
    klick(w, weg(d, 'jlarch-gruppen-liste', 'g1'), 'Muelleimer g1');
    check('Gruppe dazu und andere entfernt', chips(d, 'jlarch-gruppen-liste').join(',') === 'Leitung',
          chips(d, 'jlarch-gruppen-liste'));
    check('Kopfzeilen folgen der Auswahl sofort',
          kopf('jlarch-bereiche-kopf') === '– PRJA, PRJB' && kopf('jlarch-gruppen-kopf') === '– Leitung',
          kopf('jlarch-bereiche-kopf') + ' | ' + kopf('jlarch-gruppen-kopf'));
    klick(w, weg(d, 'jlarch-gruppen-liste', 'g3'), 'Muelleimer g3');
    check('leere Gruppenauswahl steht als Warnung im Kopf', /draußen/.test(kopf('jlarch-gruppen-kopf')),
          kopf('jlarch-gruppen-kopf'));
    klick(w, vorschlag(d, 'jlarch-gruppen-vorschlaege', 'g3'), 'Vorschlag g3 erneut');
    check('⚠ geaenderte Auswahl wird als ungespeichert gemeldet',
          d.getElementById('jlarch-ungespeichert').style.display !== 'none');

    section('3. Suchfeld');
    const feld = d.getElementById('jlarch-bereich-neu');
    feld.value = 'contoso';
    feld.dispatchEvent(new w.Event('input', { bubbles: true }));
    const gefiltert = Array.from(d.querySelectorAll('#jlarch-bereiche-vorschlaege [data-larch-dazu]'))
        .map((b) => b.getAttribute('data-wert'));
    check('Suche filtert die Vorschlaege (auch ueber den Namen)', gefiltert.join(',') === 'PRJC', gefiltert);
    klick(w, d.getElementById('jlarch-bereich-add'), 'Hinzufuegen');
    check('"Hinzufuegen" nimmt den EINEN passenden Bereich', chips(d, 'jlarch-bereiche-liste').includes('PRJC')
          && feld.value === '', chips(d, 'jlarch-bereiche-liste'));
    feld.value = 'Extra';
    klick(w, d.getElementById('jlarch-bereich-add'), 'Hinzufuegen mehrdeutig');
    const fehler = d.getElementById('jlarch-bereich-fehler');
    check('⚠ mehrdeutige Suche raet NICHT, sondern meldet', fehler.style.display !== 'none'
          && /passt auf/.test(fehler.textContent) && chips(d, 'jlarch-bereiche-liste').length === 3,
          fehler.textContent);
    feld.value = 'gibtsnicht';
    klick(w, d.getElementById('jlarch-bereich-add'), 'Hinzufuegen unbekannt');
    check('unbekannter Bereich wird gemeldet', /kein bekannter/.test(fehler.textContent), fehler.textContent);
    feld.value = 'prjb';
    feld.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    check('exakt getippter Schluessel (schon gewaehlt) wird nicht doppelt aufgenommen',
          chips(d, 'jlarch-bereiche-liste').filter((k) => k === 'PRJB').length === 1);

    section('4. Speichern schickt die Auswahl');
    klick(w, d.getElementById('jlarch-save'), 'Speichern');
    await sleep(150);
    const g = state.gespeichert || {};
    check('⚠ Rumpf traegt ALLE gewaehlten Bereiche in Reihenfolge',
          JSON.stringify(g.bereiche) === JSON.stringify(['PRJA', 'PRJB', 'PRJC']), JSON.stringify(g.bereiche));
    check('⚠ Rumpf traegt die gewaehlten Gruppen', JSON.stringify(g.gruppen) === JSON.stringify(['g3']),
          JSON.stringify(g.gruppen));
    check('kein Einzelfeld "bereich" mehr im Rumpf', !('bereich' in g));
    check('nach dem Speichern verschwindet der Hinweis',
          d.getElementById('jlarch-ungespeichert').style.display === 'none');

    section('4b. Noch nichts veroeffentlicht: der Zielordner wird genannt');
    state.ablage = Object.assign({}, state.ablage, { veroeffentlicht: [] });
    w.JiraManager.loadArchiv();
    await sleep(150);
    const zt2 = d.getElementById('jlarch-zustand').textContent;
    check('Zielordner und "noch keine Lösung" stehen da',
          /data\/rag\/technik\/loesungsarchiv/.test(zt2) && /noch keine Lösung/.test(zt2), zt2);

    section('5. Nachladen waehrend eines Laufs verwirft keine offene Auswahl');
    klick(w, weg(d, 'jlarch-bereiche-liste', 'PRJC'), 'Muelleimer PRJC');
    w.JiraManager.loadArchiv();
    await sleep(150);
    check('⚠ ungespeicherte Auswahl ueberlebt das Nachladen',
          chips(d, 'jlarch-bereiche-liste').join(',') === 'PRJA,PRJB', chips(d, 'jlarch-bereiche-liste'));

    section('6. Lauf beenden (2026-11-02)');
    const run = d.getElementById('jlarch-run'), stop = d.getElementById('jlarch-stop');
    if (!run || !stop) { console.log('Knoepfe fehlen im Markup – NICHT PRUEFBAR'); process.exit(2); }
    const sichtbar = (el) => el.style.display !== 'none';
    check('ohne Lauf: "Lauf beenden" ist ausgeblendet, "Jetzt auswerten" bedienbar',
          !sichtbar(stop) && !run.disabled, stop.style.display + '/' + run.disabled);
    // Betreiber 2026-12-11: der Knopf wertet NUR die gewaehlte Konfiguration aus,
    // die uebrigen laufen zum gemeinsamen Zeitplan – das muss die BESCHRIFTUNG sagen,
    // in jeder Sprache (Wert gelesen, gerendert in DE).
    const _runTexte = {
        de: /'jlarch\.run': '([^']*)'/.exec(read('frontend/js/i18n.js')),
        en: [...read('frontend/js/i18n.js').matchAll(/'jlarch\.run': '([^']*)'/g)][1],
        fr: /"jlarch\.run": "([^"]*)"/.exec(read('frontend/js/i18n_fr.js')),
        nl: /"jlarch\.run": "([^"]*)"/.exec(read('frontend/js/i18n_nl.js')),
    };
    const _nur = { de: /nur diese konfiguration/i, en: /only this configuration/i,
                   fr: /uniquement cette configuration/i, nl: /alleen deze configuratie/i };
    check('⚠ "Auswerten" nennt in jeder Sprache, dass NUR diese Konfiguration laeuft',
          Object.keys(_nur).every((l) => _runTexte[l] && _nur[l].test(_runTexte[l][1])),
          JSON.stringify(Object.fromEntries(Object.entries(_runTexte).map(([l, m]) => [l, m && m[1]]))));
    check('... auch gerendert, mit erklaerendem Tooltip',
          /nur diese Konfiguration/i.test(run.textContent) && run.getAttribute('data-i18n-title') === 'jlarch.run_title'
          && /gemeinsamen Zeitplan/.test(run.getAttribute('title') || ''), run.textContent + ' | ' + run.getAttribute('title'));
    check('der Knopf traegt einen DE/EN-Schluessel', stop.getAttribute('data-i18n') === 'jlarch.stop'
          && /'jlarch\.stop': 'Stop run'/.test(read('frontend/js/i18n.js')));
    state.laeuft = { seit: 1, ausloeser: 'manuell', fertig: 12, gesamt: 300 };
    w.JiraManager.loadArchiv();
    await sleep(150);
    check('⚠ waehrend eines Laufs: "Lauf beenden" sichtbar und bedienbar',
          sichtbar(stop) && !stop.disabled, stop.style.display + '/' + stop.disabled);
    check('und "Jetzt auswerten" gesperrt', run.disabled === true);
    // Gesamtzahl der offenen Tickets in Klammern (2026-11-06) – nur wenn sie
    // ueber den Lauf hinausgeht; ohne Feld (aelterer Dienst) bleibt es beim Alten.
    const lauftext = () => d.getElementById('jlarch-zustand').textContent;
    check('(Positivkontrolle) die Laufzeile steht da', /Lauf aktiv: 12 von 300 Tickets/.test(lauftext()), lauftext());
    check('ohne Gesamtzahl keine Klammer', !/Gesamt/.test(lauftext()), lauftext());
    state.laeuft = { seit: 1, ausloeser: 'manuell', fertig: 138, gesamt: 5000, offen_gesamt: 64932 };
    w.JiraManager.loadArchiv();
    await sleep(150);
    check('⚠ mit Gesamtzahl: "138 von 5000 Tickets (von 64932 Gesamt)"',
          /Lauf aktiv: 138 von 5000 Tickets \(von 64932 Gesamt\)/.test(lauftext()), lauftext());
    state.laeuft = { seit: 1, ausloeser: 'manuell', fertig: 3, gesamt: 40, offen_gesamt: 40 };
    w.JiraManager.loadArchiv();
    await sleep(150);
    check('passt alles in den Lauf, steht keine doppelte Zahl in Klammern',
          /Lauf aktiv: 3 von 40 Tickets/.test(lauftext()) && !/Gesamt/.test(lauftext()), lauftext());
    check('der neue Text hat einen DE/EN-Schluessel',
          /'jlarch\.laeuft_gesamt': 'Lauf aktiv: \{f\} von \{g\} Tickets \(von \{o\} Gesamt\)'/.test(read('frontend/js/i18n.js'))
          && /'jlarch\.laeuft_gesamt': 'Run active: \{f\} of \{g\} tickets \(of \{o\} total\)'/.test(read('frontend/js/i18n.js')));
    state.laeuft = { seit: 1, ausloeser: 'manuell', fertig: 12, gesamt: 300 };
    w.JiraManager.loadArchiv();
    await sleep(150);
    const vorher = state.calls.length;
    klick(w, stop, 'Lauf beenden');
    await sleep(200);
    const stoppRufe = state.calls.slice(vorher).filter((c) => c.url === '/api/jira/admin/loesungsarchiv/stopp');
    check('⚠ der Klick schickt POST an /stopp', stoppRufe.length === 1 && stoppRufe[0].method === 'POST',
          JSON.stringify(stoppRufe));
    const zt3 = d.getElementById('jlarch-zustand').textContent;
    check('die Uebersicht sagt, dass nach dem aktuellen Ticket beendet wird',
          /wird nach dem aktuellen Ticket beendet/.test(zt3), zt3);
    check('der Knopf bleibt gesperrt, bis der Lauf zu Ende ist', sichtbar(stop) && stop.disabled === true);
    check('die Rueckmeldung steht am Knopf',
          /endet nach dem aktuellen Ticket/.test(d.getElementById('jlarch-status').textContent));
    state.laeuft = null;
    w.JiraManager.loadArchiv();
    await sleep(150);
    check('Lauf zu Ende: "Lauf beenden" verschwindet, "Jetzt auswerten" wieder bedienbar',
          !sichtbar(stop) && !run.disabled);

    section('8. Fehler des letzten Laufs: Anzahl und was zu tun ist');
    const zustandText = () => d.getElementById('jlarch-zustand').textContent;
    const beispiele = [1, 2, 3, 4, 5].map((i) => 'PRJA-' + i + ': keine gültige Auswertung vom Modell (2 Versuche): JSON ungültig (Invalid \\escape, Zeile 5)');
    state.letzter = { wann: 1700000000, ok: false, grund: '5000 Ticket(s) ausgewertet', fehler: 21, fehler_beispiele: beispiele };
    w.JiraManager.loadArchiv();
    await sleep(150);
    let text = zustandText();
    check('Positivkontrolle: die Fehlerbeispiele sind gezeichnet', text.includes('PRJA-5: keine gültige Auswertung'), text.slice(0, 200));
    check('die Kuerzung ist beziffert', text.includes('5 von 21 Fehlern gezeigt'));
    check('⚠ die Bezifferung steht VOR der Liste',
          text.indexOf('5 von 21 Fehlern gezeigt') >= 0 && text.indexOf('5 von 21 Fehlern gezeigt') < text.indexOf('PRJA-1:'));
    check('der Hinweis sagt, dass kein Eingriff noetig ist', /Kein Eingriff nötig.*erneut ausgewertet/.test(text));
    check('der Grund aus dem Backend ist sichtbar', text.includes('Invalid \\escape'));

    state.letzter = { wann: 1700000000, ok: false, grund: 'x', fehler: 3, fehler_beispiele: beispiele.slice(0, 3) };
    w.JiraManager.loadArchiv();
    await sleep(150);
    text = zustandText();
    check('alle Fehler gezeigt: keine Bezifferung, die eine Kuerzung behauptet',
          text.includes('PRJA-3:') && !text.includes('Fehlern gezeigt'));
    check('der Hinweis bleibt trotzdem stehen', text.includes('Kein Eingriff nötig'));

    state.letzter = { wann: 1700000000, ok: true, grund: 'alles gut', fehler: 0, fehler_beispiele: [] };
    w.JiraManager.loadArchiv();
    await sleep(150);
    text = zustandText();
    check('Lauf ohne Fehler: kein Hinweis auf Fehler',
          text.includes('alles gut') && !text.includes('Kein Eingriff nötig') && !text.includes('Fehlern gezeigt'));
    state.letzter = null;

    // ════════════════════════════════════════════════════════════════════
    section('9. Mehrere Konfigurationen (2026-12-10)');
    // Eigene Attrappe mit der Antwortform von main.jira_loesungsarchiv_lesen
    // (+ la.zustand): konfig, konfigurationen, belegt. Routen ueber den PFAD,
    // die Konfiguration kommt aus ``?konfig=``.
    const k = {
        calls: [], confirm: true,
        konf: {
            standard: { name: '', aktiv: true, bereiche: ['PRJA'], start: '2026-09-01', schwelle: 5, je_lauf: 300,
                        cron: '30 2 * * *', gruppen: ['g1'] },
            abcd1234: { name: 'Team B', aktiv: false, bereiche: ['PRJB'], start: '2026-09-01', schwelle: 2, je_lauf: 300,
                        cron: '0 3 * * *', gruppen: ['g2'] },
        },
        wartet: {},
    };
    const nameVon = (id) => k.konf[id].name || 'Lösungsarchiv';
    function kFetch(url, opts) {
        const voll = String(url);
        const u = voll.split('?')[0];
        const q = new URLSearchParams(voll.split('?')[1] || '');
        const method = (opts && opts.method) || 'GET';
        let body = null;
        try { body = opts && opts.body ? JSON.parse(opts.body) : null; } catch (e) { body = null; }
        k.calls.push({ method, url: u, voll, body });
        const j = (data) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(data),
                                              text: () => Promise.resolve('') });
        if (u === '/api/jira/admin/loesungsarchiv/bereiche') return j({ ok: true, bereiche: JIRA });
        if (u === '/api/jira/admin/loesungsarchiv' && method === 'GET') {
            const kid = k.konf[q.get('konfig')] ? q.get('konfig') : 'standard';
            const belegt = {};
            Object.keys(k.konf).forEach((x) => { if (x !== kid) k.konf[x].bereiche.forEach((b) => { belegt[b] = nameVon(x); }); });
            return j({ ok: true, konfig: kid, einstellungen: k.konf[kid], gruppen: state.gruppen,
                       konfigurationen: Object.keys(k.konf).map((x) => ({ id: x, name: k.konf[x].name, aktiv: k.konf[x].aktiv,
                                                                          bereiche: k.konf[x].bereiche, laeuft: false,
                                                                          wartet: !!k.wartet[x] })),
                       belegt, tickets_verarbeitet: 0, eintraege: 0, veroeffentlicht: 0, letzter_lauf: null,
                       naechster_lauf: null, laeuft: null, wartet: k.wartet[kid] || null, ablage: null });
        }
        if (u === '/api/jira/admin/loesungsarchiv' && method === 'POST') {
            k.konf[body.konfig] = Object.assign({}, k.konf[body.konfig], body);
            return j({ ok: true, einstellungen: k.konf[body.konfig] });
        }
        if (u === '/api/jira/admin/loesungsarchiv/konfig' && method === 'POST') {
            k.konf.ffff0001 = { name: body.name, aktiv: false, bereiche: [], start: '', schwelle: 10, je_lauf: 300,
                                cron: '30 2 * * *', gruppen: [] };
            return j({ ok: true, id: 'ffff0001', einstellungen: k.konf.ffff0001 });
        }
        if (u.indexOf('/api/jira/admin/loesungsarchiv/konfig/') === 0 && method === 'DELETE') {
            delete k.konf[decodeURIComponent(u.split('/').pop())];
            return j({ ok: true, entfernt: 4, papierkorb: 'x' });
        }
        if (u === '/api/jira/admin/loesungsarchiv/start') return j({ ok: true, started: true, wartet: true });
        if (u === '/api/jira/admin/loesungsarchiv/stopp') return j({ ok: true, stopp: true });
        return j({ ok: true, global: [], eigene: [] });
    }
    const dom9 = makeDom(state);
    const w9 = dom9.window, d9 = dom9.window.document;
    w9.fetch = kFetch;
    w9.confirm = () => { k.confirmGefragt = true; return k.confirm; };
    w9.JiraManager.onShow();
    await sleep(200);
    const knoepfe = () => Array.from(d9.querySelectorAll('#jlarch-konfig-liste [data-larch-konfig]'));
    const knopf = (id) => knoepfe().find((b) => b.getAttribute('data-larch-konfig') === id) || null;
    check('(Positivkontrolle) Konfigurationsliste gezeichnet', knoepfe().length === 2,
          String(knoepfe().length));
    if (knoepfe().length !== 2) { console.log('Konfigurationsliste fehlt – NICHT PRUEFBAR'); process.exit(2); }
    check('erste Konfiguration gewaehlt und ohne Namen "Lösungsarchiv" genannt',
          knopf('standard').getAttribute('aria-pressed') === 'true' && /Lösungsarchiv/.test(knopf('standard').textContent),
          knopf('standard').textContent);
    check('Liste nennt Zustand und Bereiche', /ausgeschaltet · PRJB/.test(knopf('abcd1234').textContent),
          knopf('abcd1234').textContent);
    check('die erste hat keinen Loesch-Knopf', d9.getElementById('jlarch-konfig-del').style.display === 'none');
    const vB = vorschlag(d9, 'jlarch-bereiche-vorschlaege', 'PRJB');
    check('⚠ Bereich einer anderen Konfiguration ist gesperrt und nennt sie',
          !!vB && vB.disabled && /gehört zu „Team B“/.test(vB.textContent), vB && vB.outerHTML);
    klick(w9, vB, 'gesperrter Vorschlag PRJB');
    check('⚠ ein Klick darauf uebernimmt ihn nicht', chips(d9, 'jlarch-bereiche-liste').join(',') === 'PRJA',
          chips(d9, 'jlarch-bereiche-liste'));
    d9.getElementById('jlarch-bereich-neu').value = 'PRJB';
    klick(w9, d9.getElementById('jlarch-bereich-add'), 'Hinzufuegen');
    const fe = d9.getElementById('jlarch-bereich-fehler');
    check('⚠ eingetippt: abgewiesen mit Grund', chips(d9, 'jlarch-bereiche-liste').join(',') === 'PRJA'
          && fe.style.display !== 'none' && /Team B/.test(fe.textContent), fe.textContent);

    // Wechsel
    k.calls.length = 0;
    klick(w9, knopf('abcd1234'), 'Konfiguration Team B');
    await sleep(150);
    const gk = k.calls.find((c) => c.method === 'GET' && c.url === '/api/jira/admin/loesungsarchiv');
    check('⚠ Wechsel laedt die gewaehlte Konfiguration (?konfig=)', !!gk && /konfig=abcd1234/.test(gk.voll), gk && gk.voll);
    check('Formular zeigt ihre Einstellungen', d9.getElementById('jlarch-name').value === 'Team B'
          && chips(d9, 'jlarch-bereiche-liste').join(',') === 'PRJB' && d9.getElementById('jlarch-schwelle').value === '2'
          && d9.getElementById('jlarch-aktiv').checked === false,
          [d9.getElementById('jlarch-name').value, chips(d9, 'jlarch-bereiche-liste')].join('|'));
    check('ihr Knopf ist gewaehlt, Loeschen sichtbar',
          knopf('abcd1234').getAttribute('aria-pressed') === 'true' && d9.getElementById('jlarch-konfig-del').style.display === '');
    check('jetzt ist PRJA gesperrt (gehoert zur ersten)', !!vorschlag(d9, 'jlarch-bereiche-vorschlaege', 'PRJA')
          && vorschlag(d9, 'jlarch-bereiche-vorschlaege', 'PRJA').disabled);

    // Speichern, Start, Stopp tragen die Konfiguration
    d9.getElementById('jlarch-name').value = 'Team Bravo';
    d9.getElementById('jlarch-name').dispatchEvent(new w9.Event('input', { bubbles: true }));
    check('geaenderter Name gilt als ungespeichert', d9.getElementById('jlarch-ungespeichert').style.display === '');
    k.calls.length = 0;
    await w9.JiraManager.saveArchiv();
    const ps = k.calls.find((c) => c.method === 'POST' && c.url === '/api/jira/admin/loesungsarchiv');
    check('⚠ Speichern schickt Konfiguration und Namen', !!ps && ps.body.konfig === 'abcd1234' && ps.body.name === 'Team Bravo'
          && JSON.stringify(ps.body.bereiche) === '["PRJB"]', ps && JSON.stringify(ps.body));
    k.calls.length = 0;
    await w9.JiraManager.runArchiv();
    const rs = k.calls.find((c) => c.url === '/api/jira/admin/loesungsarchiv/start');
    check('⚠ Start nennt die Konfiguration', !!rs && /konfig=abcd1234/.test(rs.voll), rs && rs.voll);
    check('eingereiht: Meldung sagt es', /Eingereiht/.test(d9.getElementById('jlarch-status').textContent),
          d9.getElementById('jlarch-status').textContent);

    // wartet
    k.wartet.abcd1234 = { auf: 'Lösungsarchiv' };
    await w9.JiraManager.loadArchiv();
    const zt9 = d9.getElementById('jlarch-zustand');
    check('⚠ wartender Lauf: drehender Kreis und auf wen', !!zt9.querySelector('.jv-pkg-spin')
          && /wartet, bis „Lösungsarchiv“ fertig ist/.test(zt9.textContent), zt9.textContent.slice(0, 160));
    const st9 = d9.getElementById('jlarch-stop');
    check('wartend: Start gesperrt, Absagen angeboten', d9.getElementById('jlarch-run').disabled
          && st9.style.display === '' && /absagen/.test(st9.textContent), st9.textContent);
    k.calls.length = 0;
    await w9.JiraManager.stopArchiv();
    const ss = k.calls.find((c) => c.url === '/api/jira/admin/loesungsarchiv/stopp');
    check('⚠ Absagen nennt die Konfiguration, Meldung passt', !!ss && /konfig=abcd1234/.test(ss.voll)
          && /abgesagt/.test(d9.getElementById('jlarch-status').textContent), ss && ss.voll);
    delete k.wartet.abcd1234;
    clearTimeout(w9.JiraManager._archivTimer);

    // ungespeicherte Aenderung + Wechsel
    await w9.JiraManager.loadArchiv();
    klick(w9, vorschlag(d9, 'jlarch-gruppen-vorschlaege', 'g3'), 'Gruppe g3');
    k.confirm = false; k.confirmGefragt = false;
    klick(w9, knopf('standard'), 'Konfiguration standard');
    await sleep(100);
    check('⚠ ungespeichert: Rueckfrage, und bei Nein bleibt die Auswahl',
          k.confirmGefragt && w9.JiraManager._larchKonfig === 'abcd1234'
          && chips(d9, 'jlarch-gruppen-liste').indexOf('Leitung') >= 0);
    k.confirm = true;

    // neue Konfiguration
    k.calls.length = 0;
    d9.getElementById('jlarch-konfig-name-neu').value = '';
    await w9.JiraManager.neueKonfig();
    check('ohne Namen: kein Abruf, Hinweis', !k.calls.some((c) => c.url === '/api/jira/admin/loesungsarchiv/konfig'));
    d9.getElementById('jlarch-konfig-name-neu').value = 'Team C';
    await w9.JiraManager.neueKonfig();
    const pn = k.calls.find((c) => c.method === 'POST' && c.url === '/api/jira/admin/loesungsarchiv/konfig');
    check('⚠ Neue Konfiguration: Anlegen mit Namen, danach gewaehlt',
          !!pn && pn.body.name === 'Team C' && w9.JiraManager._larchKonfig === 'ffff0001'
          && knopf('ffff0001') && knopf('ffff0001').getAttribute('aria-pressed') === 'true'
          && d9.getElementById('jlarch-name').value === 'Team C', pn && JSON.stringify(pn.body));

    // loeschen
    k.calls.length = 0;
    k.confirm = false;
    await w9.JiraManager.loescheKonfig();
    check('Loeschen fragt nach; bei Nein kein Abruf', !k.calls.some((c) => c.method === 'DELETE'));
    k.confirm = true;
    await w9.JiraManager.loescheKonfig();
    const pd = k.calls.find((c) => c.method === 'DELETE');
    check('⚠ Loeschen trifft die gewaehlte und kehrt zur ersten zurueck',
          !!pd && pd.url === '/api/jira/admin/loesungsarchiv/konfig/ffff0001' && w9.JiraManager._larchKonfig === 'standard'
          && !knopf('ffff0001') && /4 Lösungen/.test(d9.getElementById('jlarch-status').textContent), pd && pd.url);
    check('Loesch-Knopf traegt den Muelleimer', !!d9.querySelector('#jlarch-konfig-del .jv-ico-trash'));
    w9.JiraManager.loescheKonfig();
    check('die erste wird nie geloescht', !k.calls.some((c) => c.url === '/api/jira/admin/loesungsarchiv/konfig/standard'));
    w9.close();

    console.log('\n\x1b[1mErgebnis: ' + ok + '/' + (ok + fail) + '\x1b[0m');
    w.close();
    process.exit(fail ? 1 : 0);
})();
