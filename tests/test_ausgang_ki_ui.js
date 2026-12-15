/* Waechter: KI-Analyse im Container "Ausgangsfilter" (frontend/js/ausgangsfilter.js,
 * seit 2026-12-09) – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (#ausgangsfilter), die ECHTEN
 * icons.js, i18n.js, fernzugang.js und ausgangsfilter.js in jsdom. Der Server ist
 * eine fetch-Attrappe mit der Antwortform von backend/ausgang_ki.py::analyse.
 *
 * Geprueft:
 *   0. Einbindung: Knopf im Markup mit Text-Schluessel; JEDER af.ki-Schluessel – auch
 *      die zusammengesetzten (Befundarten, Fehlerkennungen, Risiken, Aktionen aus
 *      backend/ausgang_ki.py gelesen) – steht in DE, EN, FR und NL.
 *   1. Klick: POST an /api/broker/ausgang/ki-analyse, waehrenddessen drehender Kreis
 *      und gesperrter Knopf; kein zweiter Aufruf bei Doppelklick.
 *   2. Ergebnis: Befunde mit Zeile und Text, Vorschlaege mit Risiko (Klasse je Stufe),
 *      verworfene ausgegraut mit Grund; Modelltext ist TEXT (kein Markup).
 *   3. Uebernehmen (alle angehakt): nur bei gueltigem Gesamttext; ersetzt die Tabelle,
 *      ruft den Server NICHT (gespeichert wird nur mit Freigabe-Code); ungespeicherte
 *      Eingaben -> Rueckfrage, Abbruch laesst die Tabelle stehen.
 *  3b. Kaestchen je Vorschlag (seit 2026-12-09): nur gueltige haben eines, vorbelegt an;
 *      eine Teilauswahl schickt NUR die Nummern an /api/broker/ausgang/ki-auswahl und
 *      uebernimmt den dort geprueften Text; ungueltige Teilauswahl / fehlende Analyse
 *      -> Meldung, Tabelle bleibt; nichts angehakt -> Knopf gesperrt, kein Aufruf;
 *      die Auswahl ueberlebt den Sprachwechsel.
 *   4. Fehler: ohne internes Modell Meldung UND Befunde; ohne Status nur die Meldung;
 *      ungueltiger Gesamttext: Meldung, Uebernehmen aller greift nicht.
 *   5. Zaehler unbekannt: eigener Hinweis statt Laufzeit.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_AUSGANGSFILTER_PRUEFLING || path.join(FE, 'js', 'ausgangsfilter.js');
const KI_PY = path.resolve(__dirname, '..', 'backend', 'ausgang_ki.py');
let ok = 0, fail = 0;
function check(text, bedingung, zusatz) {
    if (bedingung) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
function lies(rel) { return fs.readFileSync(path.join(FE, rel), 'utf-8'); }
const warte = (ms) => new Promise(r => setTimeout(r, ms || 0));

const KONF = 'MODUS=sperre\nerlaube alle udp 53 192.0.2.53\nerlaube _apt tcp 443 *\nerlaube root tcp 22 *\n';
const NEU = 'MODUS=sperre\nerlaube alle udp 53 192.0.2.53\nerlaube root tcp 22 *\nerlaube jarvis tcp 8443 dienst.beispiel.de\n';
// Teilauswahl nur Nr. 2: die _apt-Zeile bleibt, die neue kommt dazu
const NEU_TEIL = 'MODUS=sperre\nerlaube alle udp 53 192.0.2.53\nerlaube _apt tcp 443 *\nerlaube root tcp 22 *\nerlaube jarvis tcp 8443 dienst.beispiel.de\n';
function stand() {
    return { ok: true, konfiguration: true, text: KONF, gueltig: true, fehler: '', unit: 'enabled', stunden: 24,
             protokoll_lesbar: true, skript: true, geladen: true, policy: 'drop', modus: 'sperre', freigaben: [{}, {}, {}],
             treffer: [] };
}
function analyse(teil) {
    return Object.assign({
        ok: true, zaehler_zur_konf: true, laufzeit_stunden: 50.2, zaehler_seit: 1795600000, modell: 'haus-modell',
        bewertung: 'Zu breit <img src=x onerror="window.__xss=1">.',
        befunde: [{ art: 'ungenutzt', zeile: 3, wert: 50, text: 'erlaube _apt tcp 443 *' },
                  { art: 'verwurf', zeile: null, wert: 12, text: 'jarvis tcp 8443 → 1 dienst.beispiel.de' }],
        vorschlaege: [
            { nr: 1, aktion: 'entfernen', zeile: 3, alt: 'erlaube _apt tcp 443 *', neu: '', grund: 'ungenutzt', gueltig: true, fehler: '', risiko: 'niedrig', oeffnet: false },
            { nr: 2, aktion: 'hinzufuegen', zeile: null, alt: '', neu: 'erlaube jarvis tcp 8443 dienst.beispiel.de', grund: '<b>Verwurf</b>', gueltig: true, fehler: '', risiko: 'mittel', oeffnet: false },
            { nr: 3, aktion: 'hinzufuegen', zeile: null, alt: '', neu: 'erlaube nix tcp 1 a.de', grund: 'x', gueltig: false, fehler: 'skript', meldung: 'Benutzer unbekannt', risiko: 'hoch' }],
        neu_text: NEU, neu_gueltig: true, neu_fehler: '', ki_fehler: ''
    }, teil || {});
}

const AUS = ausschnitt(lies('settings.html'), ['ausgangsfilter'], {});

async function seite(antwort, langsam, auswahlAntwort) {
    const dom = new JSDOM(AUS.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
    const w = dom.window;
    w.matchMedia = w.matchMedia || function () {
        return { matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} };
    };
    w.eval(lies('js/icons.js'));
    w.eval(lies('js/i18n.js'));
    await warte(5);
    w.JarvisSitzung = { token: () => 'TOKEN' };
    const aufrufe = [];
    const ctl = { loese: null };
    const attrappe = function (url, opt) {
        const pfad = String(url).split('?')[0];
        aufrufe.push({ pfad, methode: (opt && opt.method) || 'GET', body: opt && opt.body });
        if (pfad === '/api/broker/ausgang/status') return Promise.resolve({ ok: true, json: () => Promise.resolve(stand()) });
        if (pfad === '/api/broker/ausgang/ki-auswahl') {
            const a = auswahlAntwort || { ok: true, nr: [2], neu_text: NEU_TEIL, neu_gueltig: true, neu_fehler: '' };
            return Promise.resolve({ ok: !!a.ok, json: () => Promise.resolve(a) });
        }
        if (pfad === '/api/broker/ausgang/ki-analyse') {
            const r = { ok: true, json: () => Promise.resolve(antwort) };
            if (langsam) return new Promise(res => { ctl.loese = () => res(r); });
            return Promise.resolve(r);
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: true, namen: {} }) });
    };
    w.fetch = attrappe;
    global.fetch = attrappe;
    w.__confirm = true; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.prompt = () => null;
    w.alert = () => {};
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.Ausgangsfilter.onShow();
    await warte(5);
    return { w, aufrufe, ctl };
}
const box = (w) => w.document.getElementById('af-ki-ergebnis');
const zeilenText = (w) => w.Ausgangsfilter._rechnen.zusammensetzen(w.Ausgangsfilter._stand);

(async function () {
    console.log('── 0. Einbindung und Texte');
    const html = lies('settings.html');
    if (!AUS.fehlend || AUS.fehlend.length) { console.log('ABBRUCH: Container #ausgangsfilter fehlt'); process.exit(2); }
    check('Knopf KI-Analyse im Markup mit Text-Schluessel', /id="af-ki-start"[^>]*data-i18n="af\.ki\.start"/.test(html));
    check('Ergebnisbereich im Markup', /id="af-ki-ergebnis"/.test(html));
    const modul = fs.readFileSync(MODUL, 'utf-8');
    const py = fs.readFileSync(KI_PY, 'utf-8');
    const sch = new Set();
    // Ein Praefix ('af.ki.r_' + …) ist kein Schluessel – die Werte dazu kommen unten
    for (const m of modul.matchAll(/T\('(af\.ki\.[a-z0-9_]*[a-z0-9])'/g)) sch.add(m[1]);
    for (const m of html.matchAll(/data-i18n="(af\.ki\.[a-z0-9_]+)"/g)) sch.add(m[1]);
    // Zusammengesetzte Schluessel: die Werte kommen vom Server – aus dem Python-Quelltext gelesen
    for (const m of py.matchAll(/"art": "([a-z_0-9]+)"/g)) sch.add('af.ki.b_' + m[1]);
    for (const m of py.matchAll(/(?:fehler"\] = |fehler=|"fehler": )"([a-z_]+)"/g)) { sch.add('af.ki.f_' + m[1]); sch.add('af.ki.v_' + m[1]); }
    const statt = (name) => { const m = py.match(new RegExp(name + ' = \\(([^)]*)\\)')); return m ? (m[1].match(/"([a-z_]+)"/g) || []).map(x => x.slice(1, -1)) : []; };
    statt('RISIKEN').forEach(r => sch.add('af.ki.r_' + r));
    statt('AKTIONEN').forEach(a => sch.add('af.ki.a_' + a));
    ['antwort', 'netz'].forEach(f => sch.add('af.ki.f_' + f));   // nur im Browser entstehende Kennungen
    // v_ entsteht nur fuer Kennungen eines Vorschlags; die Analysefehler sind keine
    const VORSCHLAG = new Set(['format', 'schon_vorhanden', 'zeile_unbekannt', 'zeile_doppelt', 'skript']);
    const ANALYSE = new Set(['status_fehlt', 'keine_konfiguration', 'kein_internes_modell', 'modell_zeit', 'modell_antwort', 'modell_fehler', 'antwort', 'netz',
                             'analyse_fehlt', 'keine_auswahl']);
    const liste = [...sch].filter(k => !(k.startsWith('af.ki.v_') && !VORSCHLAG.has(k.slice(8)))
                                    && !(k.startsWith('af.ki.f_') && !ANALYSE.has(k.slice(8))));
    check('Positivkontrolle: Befundarten, Risiken und Aktionen aus dem Server gelesen',
          ['af.ki.b_ungenutzt', 'af.ki.b_verwurf', 'af.ki.r_hoch', 'af.ki.a_hinzufuegen', 'af.ki.f_kein_internes_modell']
              .every(k => liste.includes(k)) && liste.length > 40, liste.length);
    check('Positivkontrolle: jede Vorschlags- und Analysekennung gefunden',
          [...VORSCHLAG].every(k => sch.has('af.ki.v_' + k)) && [...ANALYSE].every(k => sch.has('af.ki.f_' + k)),
          [...VORSCHLAG].filter(k => !sch.has('af.ki.v_' + k)).concat([...ANALYSE].filter(k => !sch.has('af.ki.f_' + k))).join(','));
    const de = lies('js/i18n.js'), fr = lies('js/i18n_fr.js'), nl = lies('js/i18n_nl.js');
    const zahl = (t, k, q) => (t.match(new RegExp(q + k.replace(/\./g, '\\.') + q + '\\s*:', 'g')) || []).length;
    check('jeder Schluessel in DE und EN', liste.filter(k => zahl(de, k, "'") < 2).length === 0, liste.filter(k => zahl(de, k, "'") < 2).join(', '));
    check('jeder Schluessel in FR', liste.filter(k => zahl(fr, k, '"') < 1).length === 0, liste.filter(k => zahl(fr, k, '"') < 1).join(', '));
    check('jeder Schluessel in NL', liste.filter(k => zahl(nl, k, '"') < 1).length === 0, liste.filter(k => zahl(nl, k, '"') < 1).join(', '));

    console.log('\n── 1. Klick, Kreis, kein Doppelaufruf');
    let s = await seite(analyse(), true);
    check('Positivkontrolle: Tabelle aus dem Status geladen', zeilenText(s.w).indexOf('erlaube _apt tcp 443 *') >= 0);
    check('Ergebnisbereich anfangs verborgen', box(s.w).style.display === 'none');
    s.w.document.getElementById('af-ki-start').click();
    s.w.document.getElementById('af-ki-start').click();
    await warte(5);
    const kiAufrufe = s.aufrufe.filter(a => a.pfad === '/api/broker/ausgang/ki-analyse');
    check('genau ein POST an /api/broker/ausgang/ki-analyse', kiAufrufe.length === 1 && kiAufrufe[0].methode === 'POST', JSON.stringify(kiAufrufe));
    check('drehender Kreis waehrend der Analyse', !!box(s.w).querySelector('.jv-pkg-spin'));
    check('Knopf waehrenddessen gesperrt', s.w.document.getElementById('af-ki-start').disabled === true);
    s.ctl.loese(); await warte(10);
    check('danach Knopf frei, Kreis weg', s.w.document.getElementById('af-ki-start').disabled === false && !box(s.w).querySelector('.jv-pkg-spin'));

    console.log('\n── 2. Ergebnis');
    const t = box(s.w).textContent.replace(/\s+/g, ' ');
    check('Laufzeit der Zaehler genannt', t.indexOf('50 Stunden') >= 0, t.slice(0, 120));
    check('Befund mit Text aus i18n und Wert', t.indexOf('Seit 50 Stunden keine neue Verbindung') >= 0);
    check('Befundtabelle hat zwei Zeilen', box(s.w).querySelectorAll('table')[0].querySelectorAll('tbody tr').length === 2);
    check('Bewertung als TEXT, kein Markup aus der Modellantwort',
          !box(s.w).querySelector('img') && !box(s.w).querySelector('b') && t.indexOf('<img src=x') >= 0 && !s.w.__xss);
    check('Modellname steht dabei', t.indexOf('haus-modell') >= 0);
    const vz = box(s.w).querySelectorAll('table')[1] ? box(s.w).querySelectorAll('table')[1].querySelectorAll('tbody tr') : [];
    check('drei Vorschlagszeilen', vz.length === 3, vz.length);
    check('Risiko als Marke je Stufe', vz.length === 3 && !!vz[0].querySelector('.af-ki-risiko.af-ki-niedrig')
          && !!vz[1].querySelector('.af-ki-risiko.af-ki-mittel'));
    check('verworfener Vorschlag ausgegraut, mit Grund und Meldung, ohne Risikomarke',
          vz.length === 3 && vz[2].classList.contains('af-ruht') && !vz[2].querySelector('.af-ki-risiko')
          && vz[2].textContent.indexOf('vom Filter abgelehnt') >= 0 && vz[2].textContent.indexOf('Benutzer unbekannt') >= 0,
          vz[2] && vz[2].textContent);
    check('Uebernehmen-Knopf vorhanden', !!s.w.document.getElementById('af-ki-uebernehmen'));
    const cbs = (tr) => tr.querySelectorAll('input[type=checkbox].af-ki-wahl');
    check('je gueltigem Vorschlag ein Kaestchen, vorbelegt angehakt, mit Nummer',
          vz.length === 3 && cbs(vz[0]).length === 1 && cbs(vz[0])[0].checked && cbs(vz[0])[0].getAttribute('data-af-ki-nr') === '1'
          && cbs(vz[1]).length === 1 && cbs(vz[1])[0].checked && cbs(vz[1])[0].getAttribute('data-af-ki-nr') === '2');
    check('verworfener Vorschlag ohne Kaestchen', vz.length === 3 && cbs(vz[2]).length === 0);
    check('Kaestchen mit Beschriftung fuer Vorlesegeraete', vz.length === 3 && (cbs(vz[0])[0].getAttribute('aria-label') || '').length > 5);

    console.log('\n── 3. Uebernehmen');
    const vorher = s.aufrufe.length;
    s.w.document.getElementById('af-ki-uebernehmen').click();
    await warte(5);
    check('Tabelle traegt jetzt den Vorschlag', zeilenText(s.w).indexOf('erlaube jarvis tcp 8443 dienst.beispiel.de') >= 0
          && zeilenText(s.w).indexOf('erlaube _apt tcp 443 *') < 0, zeilenText(s.w));
    check('keine Rueckfrage ohne eigene Eingaben', s.w.__fragen.length === 0, s.w.__fragen.join('|'));
    check('NICHTS an den Server geschickt (gespeichert wird nur mit Code)', s.aufrufe.length === vorher,
          JSON.stringify(s.aufrufe.slice(vorher)));
    check('Hinweis: noch nicht gespeichert', box(s.w).textContent.indexOf('noch nicht gespeichert') >= 0);
    s.w.close();

    s = await seite(analyse());
    s.w.Ausgangsfilter._stand.zeilen.push({ benutzer: 'postfix', proto: 'tcp', ports: '25', ziele: '192.0.2.25', notiz: '' });
    s.w.Ausgangsfilter._tabelle();
    await s.w.Ausgangsfilter.kiAnalyse();
    s.w.__confirm = false;
    s.w.document.getElementById('af-ki-uebernehmen').click();
    await warte(5);
    check('eigene Eingaben: Rueckfrage', s.w.__fragen.length === 1, s.w.__fragen.length);
    check('Abbruch laesst die Tabelle stehen', zeilenText(s.w).indexOf('postfix tcp 25') >= 0
          && zeilenText(s.w).indexOf('8443') < 0, zeilenText(s.w));
    s.w.__confirm = true;
    s.w.document.getElementById('af-ki-uebernehmen').click();
    await warte(5);
    check('Ja ersetzt sie', zeilenText(s.w).indexOf('8443') >= 0 && zeilenText(s.w).indexOf('postfix tcp 25') < 0);
    s.w.close();

    console.log('\n── 3b. Kaestchen: Teilauswahl');
    s = await seite(analyse());
    await s.w.Ausgangsfilter.kiAnalyse();
    const k1 = () => box(s.w).querySelector('input.af-ki-wahl[data-af-ki-nr="1"]');
    const k2 = () => box(s.w).querySelector('input.af-ki-wahl[data-af-ki-nr="2"]');
    const knopf = () => s.w.document.getElementById('af-ki-uebernehmen');
    k1().click();
    check('Positivkontrolle: Abhaken wirkt', k1().checked === false && k2().checked === true);
    // Sprachwechsel baut die Ansicht neu – die Auswahl bleibt
    s.w.Ausgangsfilter._kiZeigen(s.w.Ausgangsfilter._ki);
    check('Auswahl ueberlebt das Neuzeichnen', k1().checked === false && k2().checked === true);
    let n0 = s.aufrufe.length;
    knopf().click();
    await warte(10);
    let neu = s.aufrufe.slice(n0).filter(a => a.pfad === '/api/broker/ausgang/ki-auswahl');
    let rumpf = {};
    try { rumpf = JSON.parse((neu[0] && neu[0].body) || '{}'); } catch (e) { rumpf = {}; }
    check('Teilauswahl: genau ein POST an ki-auswahl', neu.length === 1 && neu[0].methode === 'POST', JSON.stringify(s.aufrufe.slice(n0)));
    check('Rumpf traegt NUR die angehakten Nummern (kein Text)', JSON.stringify(rumpf) === JSON.stringify({ nr: [2] }), JSON.stringify(rumpf));
    check('kein anderer Aufruf (nichts gespeichert)', s.aufrufe.slice(n0).every(a => a.pfad === '/api/broker/ausgang/ki-auswahl'));
    check('Tabelle traegt den Text des Servers: _apt bleibt, neue Zeile dabei',
          zeilenText(s.w).indexOf('erlaube _apt tcp 443 *') >= 0 && zeilenText(s.w).indexOf('8443 dienst.beispiel.de') >= 0, zeilenText(s.w));
    check('Hinweis: noch nicht gespeichert', box(s.w).textContent.indexOf('noch nicht gespeichert') >= 0);
    k2().click();
    check('nichts angehakt: Knopf gesperrt', knopf().disabled === true);
    n0 = s.aufrufe.length;
    const r0 = await s.w.Ausgangsfilter.kiUebernehmen();
    check('nichts angehakt: Aufruf greift nicht, kein Server', r0 === false && s.aufrufe.length === n0);
    k2().click();
    check('wieder angehakt: Knopf frei', knopf().disabled === false);
    s.w.close();

    s = await seite(analyse(), false, { ok: true, nr: [2], neu_text: NEU_TEIL, neu_gueltig: false, neu_fehler: 'Zeile 5: doppelt' });
    await s.w.Ausgangsfilter.kiAnalyse();
    k1().click();
    let r1 = await s.w.Ausgangsfilter.kiUebernehmen();
    check('ungueltige Teilauswahl: Meldung mit Grund, Tabelle bleibt',
          r1 === false && box(s.w).textContent.indexOf('ausgewählten Vorschläge') >= 0 && box(s.w).textContent.indexOf('Zeile 5: doppelt') >= 0
          && zeilenText(s.w).indexOf('8443') < 0, box(s.w).textContent.slice(-200));
    s.w.close();
    s = await seite(analyse(), false, { ok: false, fehler: 'analyse_fehlt' });
    await s.w.Ausgangsfilter.kiAnalyse();
    k1().click();
    r1 = await s.w.Ausgangsfilter.kiUebernehmen();
    check('Analyse dem Server unbekannt: Meldung, Tabelle bleibt',
          r1 === false && box(s.w).textContent.indexOf('neu analysieren') >= 0 && zeilenText(s.w).indexOf('8443') < 0);
    check('danach Knopf wieder frei', knopf().disabled === false);
    s.w.close();

    console.log('\n── 3c. Vorauswahl: was etwas oeffnet, ist nicht angehakt (Befund Q14)');
    const vs3c = analyse().vorschlaege.map(v => Object.assign({}, v));
    vs3c[1].oeffnet = true;
    s = await seite(analyse({ vorschlaege: vs3c }));
    await s.w.Ausgangsfilter.kiAnalyse();
    check('Positivkontrolle: oeffnet nichts -> vorab angehakt', !!k1() && k1().checked === true);
    check('neue Freigabe (oeffnet) -> NICHT vorab angehakt', !!k2() && k2().checked === false);
    check('… Uebernehmen nimmt nur das Angehakte', JSON.stringify(s.w.Ausgangsfilter._kiGewaehlt()) === '[1]',
          JSON.stringify(s.w.Ausgangsfilter._kiGewaehlt()));
    k2().click();
    check('… von Hand anhakbar', k2().checked === true && JSON.stringify(s.w.Ausgangsfilter._kiGewaehlt()) === '[1,2]');
    s.w.close();
    const vsAlt = analyse().vorschlaege.map(v => { const c = Object.assign({}, v); delete c.oeffnet; return c; });
    s = await seite(analyse({ vorschlaege: vsAlt }));
    await s.w.Ausgangsfilter.kiAnalyse();
    check('Angabe fehlt (alter Server): nichts vorab angehakt', !!k1() && k1().checked === false && k2().checked === false
          && knopf().disabled === true);
    s.w.close();

    console.log('\n── 4. Fehler');
    s = await seite(analyse({ ki_fehler: 'kein_internes_modell', bewertung: '', vorschlaege: [], neu_text: '', neu_gueltig: null }));
    await s.w.Ausgangsfilter.kiAnalyse();
    let tt = box(s.w).textContent;
    check('ohne internes Modell: Meldung', tt.indexOf('Kein internes Modell') >= 0, tt.slice(0, 200));
    check('und die Befunde stehen trotzdem da', box(s.w).querySelectorAll('tbody tr').length === 2);
    check('kein Uebernehmen-Knopf', !s.w.document.getElementById('af-ki-uebernehmen'));
    s.w.close();
    s = await seite({ ok: false, fehler: 'status_fehlt' });
    await s.w.Ausgangsfilter.kiAnalyse();
    check('ohne Status: Meldung, keine Tabelle', box(s.w).textContent.indexOf('ließ sich nicht abfragen') >= 0 && !box(s.w).querySelector('table'));
    s.w.close();
    s = await seite(analyse({ neu_gueltig: false, neu_fehler: 'Zeile 4: kaputt' }));
    await s.w.Ausgangsfilter.kiAnalyse();
    tt = box(s.w).textContent;
    check('ungueltiger Gesamttext: Meldung mit Grund, Knopf bleibt fuer eine Teilauswahl',
          tt.indexOf('keine gültige Konfiguration') >= 0 && tt.indexOf('Zeile 4: kaputt') >= 0 && !!s.w.document.getElementById('af-ki-uebernehmen'));
    let n4 = s.aufrufe.length;
    const r4 = await s.w.Ausgangsfilter.kiUebernehmen();
    check('alle angehakt: Uebernehmen greift nicht, kein Server', r4 === false && zeilenText(s.w).indexOf('8443') < 0
          && s.aufrufe.length === n4);
    s.w.close();

    console.log('\n── 5. Zaehler unbekannt');
    s = await seite(analyse({ zaehler_zur_konf: false }));
    await s.w.Ausgangsfilter.kiAnalyse();
    check('eigener Hinweis statt Laufzeit', box(s.w).textContent.indexOf('noch unbekannt') >= 0
          && box(s.w).textContent.indexOf('Stunden.') < 0);
    s.w.close();
    s = await seite(analyse({ laufzeit_stunden: 0.4 }));
    await s.w.Ausgangsfilter.kiAnalyse();
    check('unter einer Stunde: eigener Satz statt "seit 0 Stunden"', box(s.w).textContent.indexOf('weniger als einer Stunde') >= 0
          && box(s.w).textContent.indexOf('seit 0 Stunden') < 0);
    check('Begruendung in eigener Spaltenklasse (Mindestbreite)', box(s.w).querySelectorAll('td.af-ki-grund').length === 3
          && /\.af-ki-grund\s*\{[^}]*min-width/.test(lies('css/style.css')));
    s.w.close();

    fertig();
    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    process.exit(fail ? 1 : 0);
})();
