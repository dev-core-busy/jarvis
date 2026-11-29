#!/usr/bin/env node
/**
 * Waechter: Reiter "Fehleranalyse" (frontend/js/fehleranalyse.js).
 *
 * Gemessen gegen die ECHTE settings.html mit echtem i18n.js und echtem Modul;
 * fetch ist eine Attrappe, die ueber den PFAD routet (Register) und jeden
 * Aufruf aufzeichnet. Geprueft wird die WIRKUNG am DOM:
 *   - Benutzer -> Laeufe -> Knoepfe (gesperrt, bis ein Lauf gewaehlt ist)
 *   - "Analysieren" gesperrt, wenn das Admin-Profil kein Modell hat
 *   - Dossier-Knopf sendet Lauf + Beschreibung; eine Markup-Nutzlast im
 *     Dossier erzeugt KEIN Element
 *   - Analyse zeigt Text + Meta; scheitert sie, bleibt das Dossier stehen
 *   - Markdown wird als DOM gezeichnet (fett, Ueberschrift, Liste, Code …),
 *     eingerueckte Dossier-Zeilen bleiben Text, kopiert wird der ROHTEXT
 *   - das Modul setzt nirgends innerHTML (Syntaxbaum, mit Positivkontrolle)
 *   - Verdrahtung in app.js am Syntaxbaum (acorn)
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const sitzungLaden = require('./lib/sitzung_laden');

// ⚠ AUSSCHNITT DER settings.html (2026-11-23, Laufzeit): alles ausser den Inhalten fremder Reiter.
// Die volle Seite (690 KB, ~5700 Elemente) kostete je Aufbau ~0,9 s plus
// applyLang ueber alle Reiter; gelesen wird hier nur der genannte Teil
// (tests/lib/seite_ausschnitt.js). Fehlt er, ist das ein Abbruch, kein
// leerer und damit trivial gruener Lauf.
const _SEITE_VOLL = require('fs').readFileSync(require('path').join(__dirname, '..', 'frontend', 'settings.html'), 'utf8');
const _SEITE_AUS = require('./lib/seite_ausschnitt').ohneReiter(_SEITE_VOLL, ['settings-tab-fehleranalyse']);
if (_SEITE_AUS.fehlend.length) {
    console.log('ABBRUCH: settings.html ohne ' + _SEITE_AUS.fehlend.join(', ') + ' - Messaufbau defekt (Exit 2)');
    process.exit(2);
}

const ROOT = path.resolve(__dirname, '..');
const lies = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

let ok = 0, fail = 0;
function pruefe(text, bedingung, zusatz) {
    if (typeof text !== 'string' || typeof bedingung === 'string') {
        console.error('TESTFEHLER: pruefe(Text, Bedingung) vertauscht:', text);
        process.exit(2);
    }
    if (bedingung) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
process.on('unhandledRejection', (e) => {
    fail++; console.log('  FAIL unbehandelte Zurueckweisung: ' + (e && e.message || e));
});
const warte = (ms) => new Promise(r => setTimeout(r, ms || 0));

const LAEUFE = [
    { id: '1792993217000-1', ts: 1792993217, task: 'liefere eine Befundliste als csv', steps: 4,
      duration_ms: 40000, error: null, model: 'm', client_type: 'browser', username: 'firma\\m.mustermann' },
    { id: '1792990000000-1', ts: 1792990000, task: 'zweiter Lauf', steps: 1,
      duration_ms: 2000, error: 'x', model: 'm', client_type: 'browser', username: 'firma\\m.mustermann' },
];
const NUTZLAST = '<img src=x onerror="window.__xss=1">';

async function aufbau(opts) {
    opts = opts || {};
    const dom = new JSDOM(_SEITE_AUS.html, {
        url: 'https://localhost/settings', runScripts: 'outside-only', pretendToBeVisual: true,
    });
    const w = dom.window;
    w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() {}, removeListener() {},
                                             addEventListener() {}, removeEventListener() {} }));
    w.authToken = 'tok';
    const aufrufe = [];
    const profil = opts.profil !== undefined ? opts.profil
        : { name: 'Admin-Profil', provider: 'openai_compatible', model: 'qwen' };
    w.fetch = async (url, init) => {
        const pfad = String(url).split('?')[0];
        aufrufe.push({ url: String(url), pfad, init: init || {} });
        const antwort = (status, daten) => ({ ok: status < 400, status, json: async () => daten });
        if (pfad === '/api/conv_log/users') return antwort(200, ['firma\\m.mustermann', 'firma\\e.beispiel']);
        if (pfad === '/api/fehleranalyse/laeufe') {
            const ben = new URL(String(url), 'https://localhost').searchParams.get('benutzer');
            return antwort(200, { ok: true, profil, laeufe: ben === 'firma\\m.mustermann' ? LAEUFE : [] });
        }
        if (pfad === '/api/fehleranalyse/dossier') {
            return antwort(200, { ok: true, dossier: opts.dossier !== undefined ? opts.dossier : '# Dossier\n' + NUTZLAST,
                                  kennzahlen: { journal: 7, sicherheit: 1, fundstellen: 2, abgeschnitten: 1 } });
        }
        if (pfad === '/api/fehleranalyse/analyse') {
            if (opts.analyseKaputt) {
                return antwort(200, { ok: true, dossier: '# Dossier B', kennzahlen: {},
                                      analyse_ok: false, analyse_fehler: 'Modell nicht erreichbar' });
            }
            return antwort(200, { ok: true, dossier: '# Dossier A', kennzahlen: {},
                                  analyse_ok: true,
                                  analyse: opts.analyse !== undefined ? opts.analyse : '### Ursache\n' + NUTZLAST,
                                  modell: 'qwen', profil: 'Admin-Profil', analyse_abgeschnitten: true });
        }
        return antwort(404, { error: 'unbekannt ' + pfad });
    };
    // Im Browser ist sitzung.js das erste Skript jeder Seite (tests/lib/sitzung_laden.js).
    sitzungLaden(w, { token: 'tok' });
    w.eval(lies('frontend/js/icons.js'));
    w.eval(lies('frontend/js/i18n.js'));
    w.eval(lies('frontend/js/fehleranalyse.js'));
    await warte(10);
    return { dom, w, d: w.document, aufrufe };
}

function waehle(w, sel, wert) {
    if (!Array.prototype.some.call(sel.options, o => o.value === wert)) {
        throw new Error('Option fehlt: ' + wert);      // sonst verpufft der Wert still (Register)
    }
    sel.value = wert;
    sel.dispatchEvent(new w.Event('change'));
}

(async () => {
    console.log('\n1. Aufbau und Laden');
    let { w, d, aufrufe } = await aufbau();
    pruefe('Positivkontrolle: Reiter und Modul vorhanden',
           !!d.getElementById('settings-tab-fehleranalyse') && !!w.Fehleranalyse);
    pruefe('Knopf in der Reiterleiste', !!d.querySelector('.settings-tab-btn[data-settings-tab="fehleranalyse"]'));
    await w.Fehleranalyse.onShow();
    await warte(10);
    const ben = d.getElementById('fa-benutzer'), lauf = d.getElementById('fa-lauf');
    const bD = d.getElementById('fa-dossier-btn'), bA = d.getElementById('fa-analyse-btn');
    pruefe('Benutzerliste gefuellt', ben.options.length === 3, ben.options.length);
    pruefe('ohne Benutzer: Lauf-Auswahl gesperrt', lauf.disabled === true);
    pruefe('ohne Lauf: beide Knoepfe gesperrt', bD.disabled && bA.disabled);
    pruefe('Profilhinweis nennt Profil, Anbieter und Modell',
           /Admin-Profil/.test(d.getElementById('fa-profil').textContent)
           && /openai_compatible/.test(d.getElementById('fa-profil').textContent)
           && /qwen/.test(d.getElementById('fa-profil').textContent),
           d.getElementById('fa-profil').textContent);

    console.log('\n2. Benutzer -> Laeufe -> Knoepfe');
    waehle(w, ben, 'firma\\m.mustermann');
    await warte(20);
    pruefe('Laeufe geladen (Platzhalter + 2)', lauf.options.length === 3, lauf.options.length);
    pruefe('der Benutzer geht kodiert in die Abfrage',
           aufrufe.some(a => a.pfad === '/api/fehleranalyse/laeufe'
                        && a.url.includes('benutzer=firma%5Cm.mustermann')));
    pruefe('ein Lauf mit Fehler ist im Text gekennzeichnet (nicht nur per Farbe)',
           /Fehler/.test(lauf.options[2].textContent), lauf.options[2].textContent);
    pruefe('noch kein Lauf gewaehlt: Knoepfe weiter gesperrt', bD.disabled && bA.disabled);
    waehle(w, lauf, '1792993217000-1');
    pruefe('⚠ mit Lauf: beide Knoepfe frei', !bD.disabled && !bA.disabled);
    waehle(w, ben, 'firma\\e.beispiel');
    await warte(20);
    pruefe('Benutzer ohne Laeufe: Auswahl gesperrt, Knoepfe gesperrt',
           lauf.disabled && bD.disabled && bA.disabled, lauf.options[0] && lauf.options[0].textContent);

    console.log('\n2b. Sprachwechsel ueber den echten Weg (setLang -> Ereignis am window)');
    // Bis 2026-11-22 hoerte das Modul am DOCUMENT, i18n.js sendet am window –
    // Optionen und Profilhinweis blieben in der alten Sprache. Als der Zuhoerer
    // griff, zeigte sich der zweite Fehler: laeufeZeichnen() verwarf die
    // Auswahl, und beide Knoepfe waren gesperrt.
    waehle(w, ben, 'firma\\m.mustermann');
    await warte(20);
    waehle(w, lauf, '1792993217000-1');
    const profilDe = d.getElementById('fa-profil').textContent;
    pruefe('Positivkontrolle: Lauf gewaehlt, Profilhinweis deutsch',
           lauf.value === '1792993217000-1' && /Die Analyse läuft/.test(profilDe), profilDe);
    Array.from(lauf.options).forEach(o => { o.__marke = 1; });
    let feuer = 0;
    w.addEventListener('jarvis-lang-changed', () => { feuer++; });
    w.applyLang();
    await warte(10);
    pruefe('Positivkontrolle: applyLang() feuert das Ereignis am window', feuer === 1, feuer);
    pruefe('applyLang() OHNE Sprachwechsel baut die Laufliste nicht neu',
           Array.from(lauf.options).every(o => o.__marke === 1));
    w.setLang('en');
    await warte(10);
    pruefe('Positivkontrolle: setLang("en") hat umgestellt und gefeuert', w._lang === 'en' && feuer === 2);
    pruefe('⚠ Profilhinweis auf Englisch', /The analysis uses/.test(d.getElementById('fa-profil').textContent),
           d.getElementById('fa-profil').textContent);
    pruefe('⚠ Laufliste auf Englisch', /choose run \(2\)/.test(lauf.options[0].textContent)
           && /· error$/.test(lauf.options[2].textContent), lauf.options[0].textContent + ' | ' + lauf.options[2].textContent);
    pruefe('⚠ gewaehlter Lauf bleibt gewaehlt, Knoepfe bleiben frei',
           lauf.value === '1792993217000-1' && !bD.disabled && !bA.disabled, lauf.value);
    w.setLang('de');
    await warte(10);
    pruefe('zurueck auf Deutsch', /Die Analyse läuft/.test(d.getElementById('fa-profil').textContent)
           && /· Fehler$/.test(lauf.options[2].textContent), lauf.options[2].textContent);

    console.log('\n3. Dossier');
    waehle(w, ben, 'firma\\m.mustermann');
    await warte(20);
    waehle(w, lauf, '1792993217000-1');
    d.getElementById('fa-beschreibung').value = 'bekommt Zugriff verweigert';
    bD.click();
    await warte(20);
    const post = aufrufe.filter(a => a.pfad === '/api/fehleranalyse/dossier');
    let koerper = {};
    try { koerper = JSON.parse(post.length ? post[0].init.body : '{}'); } catch (e) { koerper = {}; }
    pruefe('⚠ POST mit Lauf und Beschreibung', post.length === 1 && post[0].init.method === 'POST'
           && koerper.id === '1792993217000-1' && koerper.beschreibung === 'bekommt Zugriff verweigert',
           JSON.stringify(koerper));
    const box = d.getElementById('fa-dossier-box');
    pruefe('Dossier-Box sichtbar', box.hidden === false);
    pruefe('⚠ Dossier als Text: die Nutzlast steht als Zeichen da',
           d.getElementById('fa-dossier').textContent.includes(NUTZLAST));
    pruefe('⚠ und erzeugt KEIN Element', d.querySelectorAll('#fa-dossier img').length === 0 && !w.__xss);
    pruefe('Kennzahlen stehen darin', /7 Journalzeilen/.test(d.getElementById('fa-kennzahlen').textContent)
           && /1 am Längenlimit/.test(d.getElementById('fa-kennzahlen').textContent),
           d.getElementById('fa-kennzahlen').textContent);
    pruefe('Analyse-Box bleibt beim reinen Dossier zu', d.getElementById('fa-analyse-box').hidden === true);
    pruefe('nach dem Lauf sind die Knoepfe wieder frei', !bD.disabled && !bA.disabled);

    console.log('\n4. Analyse');
    bA.click();
    await warte(20);
    const ana = aufrufe.filter(a => a.pfad === '/api/fehleranalyse/analyse');
    pruefe('POST an /analyse', ana.length === 1 && ana[0].init.method === 'POST');
    const anaKopf = d.querySelector('#fa-analyse h6');
    pruefe('Analyse-Box sichtbar, "### Ursache" als Ueberschrift', d.getElementById('fa-analyse-box').hidden === false
           && !!anaKopf && anaKopf.textContent === 'Ursache', d.getElementById('fa-analyse').innerHTML);
    pruefe('⚠ die Nutzlast steht in der Analyse als Zeichen da',
           d.getElementById('fa-analyse').textContent.includes(NUTZLAST));
    pruefe('⚠ Analyse als Text, kein Element', d.querySelectorAll('#fa-analyse img').length === 0);
    pruefe('Meta nennt Modell, Profil und den Abbruch',
           /qwen/.test(d.getElementById('fa-analyse-meta').textContent)
           && /Admin-Profil/.test(d.getElementById('fa-analyse-meta').textContent)
           && /abgeschnitten/.test(d.getElementById('fa-analyse-meta').textContent),
           d.getElementById('fa-analyse-meta').textContent);
    pruefe('das Dossier steht auch nach der Analyse', d.getElementById('fa-dossier').textContent === 'Dossier A',
           d.getElementById('fa-dossier').textContent);

    console.log('\n5. Analyse scheitert: Fehler sichtbar, Dossier bleibt');
    ({ w, d, aufrufe } = await aufbau({ analyseKaputt: true }));
    await w.Fehleranalyse.onShow(); await warte(10);
    waehle(w, d.getElementById('fa-benutzer'), 'firma\\m.mustermann'); await warte(20);
    waehle(w, d.getElementById('fa-lauf'), '1792993217000-1');
    d.getElementById('fa-analyse-btn').click(); await warte(20);
    const fe = d.getElementById('fa-fehler');
    pruefe('⚠ Fehlerzeile sichtbar mit Grund', fe.style.display === 'block' && /Modell nicht erreichbar/.test(fe.textContent),
           fe.textContent);
    pruefe('Analyse-Box zu', d.getElementById('fa-analyse-box').hidden === true);
    pruefe('⚠ Dossier trotzdem sichtbar', d.getElementById('fa-dossier-box').hidden === false
           && d.getElementById('fa-dossier').textContent === 'Dossier B', d.getElementById('fa-dossier').textContent);

    console.log('\n6. Ohne Profil-Modell kein Analysieren');
    ({ w, d } = await aufbau({ profil: { name: '', provider: '', model: '' } }));
    await w.Fehleranalyse.onShow(); await warte(10);
    waehle(w, d.getElementById('fa-benutzer'), 'firma\\m.mustermann'); await warte(20);
    waehle(w, d.getElementById('fa-lauf'), '1792993217000-1');
    pruefe('⚠ Analysieren gesperrt, Dossier frei',
           d.getElementById('fa-analyse-btn').disabled && !d.getElementById('fa-dossier-btn').disabled);
    pruefe('der Hinweis sagt warum', /kein Profil/.test(d.getElementById('fa-profil').textContent),
           d.getElementById('fa-profil').textContent);

    console.log('\n6b. Markdown als DOM, Rohtext beim Kopieren');
    const MD_DOSSIER = [
        '# Fehleranalyse-Dossier',
        'Benutzer: x · **wichtig** und `code_wert` und *kursiv*',
        '',
        '## Ablauf (2 Eintraege)',
        '[1] Werkzeug shell',
        '    Argumente: {"cmd": "ls /data/*.csv"}',
        '    - kein Listenpunkt, eingerueckt',
        // a*b*c faengt schon der Blick NACH dem schliessenden Stern ab;
        // foo*bar* baz misst den Blick DAVOR (Wortzeichen vor dem oeffnenden).
        '    snake_case_name und a*b*c und foo*bar* baz bleiben so',
        '',
        '## Sicherheitsprotokoll',
        '- erster Eintrag',
        '- zweiter **' + NUTZLAST + '**',
        '',
        '1. eins',
        '2. zwei',
        '',
        '> ein Zitat',
        '',
        '| Spalte A | Spalte B |',
        '|---|---|',
        '| 1 | 2 |',
        '',
        '```python',
        'x = "**nicht fett**"  # ' + NUTZLAST,
        '```',
    ].join('\n');
    ({ w, d } = await aufbau({ dossier: MD_DOSSIER }));
    let kopiert = null;
    Object.defineProperty(w.navigator, 'clipboard', { configurable: true,
        value: { writeText: async (t) => { kopiert = t; } } });
    await w.Fehleranalyse.onShow(); await warte(10);
    waehle(w, d.getElementById('fa-benutzer'), 'firma\\m.mustermann'); await warte(20);
    waehle(w, d.getElementById('fa-lauf'), '1792993217000-1');
    d.getElementById('fa-dossier-btn').click(); await warte(20);
    const dos = d.getElementById('fa-dossier');
    const txt = (sel) => Array.prototype.map.call(dos.querySelectorAll(sel), e => e.textContent);
    pruefe('Positivkontrolle: das Dossier ist gezeichnet', dos.childNodes.length > 5, dos.childNodes.length);
    pruefe('⚠ "# …" wird Ueberschrift ohne Rautenzeichen',
           txt('h4').join('|') === 'Fehleranalyse-Dossier', txt('h4').join('|'));
    pruefe('"## …" wird Unterueberschrift', txt('h5').join('|') === 'Ablauf (2 Eintraege)|Sicherheitsprotokoll',
           txt('h5').join('|'));
    pruefe('⚠ **…** wird fett, ohne Sterne', txt('strong').indexOf('wichtig') >= 0 && !/\*\*wichtig/.test(dos.textContent),
           txt('strong').join('|'));
    pruefe('`…` wird Code', txt('p code').indexOf('code_wert') >= 0, txt('p code').join('|'));
    pruefe('*…* wird kursiv', txt('em').indexOf('kursiv') >= 0, txt('em').join('|'));
    pruefe('⚠ snake_case, a*b*c und foo*bar* bleiben Text (kein Kursiv daraus)',
           txt('em').length === 1 && dos.textContent.includes('snake_case_name und a*b*c und foo*bar* baz'),
           txt('em').join('|'));
    pruefe('"- …" am Zeilenanfang wird Listenpunkt', txt('ul > li').length === 2, txt('ul > li').join('|'));
    pruefe('⚠ ein eingeruecktes "- …" im Werkzeug-Ergebnis bleibt Text',
           !txt('li').some(t => /kein Listenpunkt/.test(t)) && dos.textContent.includes('    - kein Listenpunkt'),
           txt('li').join('|'));
    const ablauf = Array.prototype.find.call(dos.querySelectorAll('p'), p => /Werkzeug shell/.test(p.textContent));
    pruefe('⚠ Zeilen und Einrueckung eines Absatzes bleiben erhalten',
           !!ablauf && ablauf.textContent.includes('\n    Argumente: '), ablauf && JSON.stringify(ablauf.textContent));
    pruefe('nummerierte Liste', txt('ol > li').join('|') === 'eins|zwei', txt('ol > li').join('|'));
    pruefe('Zitat', txt('blockquote').join('|') === 'ein Zitat', txt('blockquote').join('|'));
    pruefe('Tabelle mit Kopf und Zeile', txt('th').join('|') === 'Spalte A|Spalte B' && txt('td').join('|') === '1|2',
           txt('th').join('|') + ' / ' + txt('td').join('|'));
    const codeBl = dos.querySelector('pre > code');
    pruefe('⚠ Code-Block woertlich, ohne Formatierung darin',
           !!codeBl && codeBl.textContent === 'x = "**nicht fett**"  # ' + NUTZLAST
           && codeBl.querySelectorAll('*').length === 0, codeBl && codeBl.textContent);
    pruefe('⚠ die Nutzlast erzeugt nirgends ein Element (auch nicht in fett/Code)',
           dos.querySelectorAll('img').length === 0 && !w.__xss
           && txt('strong').some(t => t === NUTZLAST));
    d.getElementById('fa-dossier-kopieren').click(); await warte(20);
    pruefe('⚠ Kopieren liefert den ROHTEXT (mit ** und ```), nicht die Anzeige',
           kopiert === MD_DOSSIER, kopiert && kopiert.slice(0, 60));

    console.log('\n6c. Das Modul setzt nirgends Markup (Syntaxbaum)');
    const acornR = require('./lib/acorn_laden')();   // eine Quelle, auch auf dem Server
    function markupStellen(code) {
        const baum = acornR.parse(code, { ecmaVersion: 'latest', sourceType: 'script' });
        const funde = [];
        (function lauf(n) {
            if (!n || typeof n.type !== 'string') return;
            const name = (m) => m && m.type === 'MemberExpression'
                ? (m.computed ? (m.property.type === 'Literal' ? m.property.value : '?') : m.property.name) : null;
            if (n.type === 'AssignmentExpression' && /^(innerHTML|outerHTML)$/.test(String(name(n.left)))) {
                funde.push(name(n.left));
            }
            if (n.type === 'CallExpression' && /^(insertAdjacentHTML|write|writeln|createContextualFragment)$/.test(String(name(n.callee)))) {
                funde.push(name(n.callee));
            }
            for (const k of Object.keys(n)) {
                const v = n[k];
                if (Array.isArray(v)) v.forEach(lauf);
                else if (v && typeof v.type === 'string') lauf(v);
            }
        })(baum);
        return funde;
    }
    const kontrolle = markupStellen("a.innerHTML = x; b['outerHTML'] = y; c.insertAdjacentHTML('x', z);");
    if (kontrolle.length !== 3) {
        console.log('  ABBRUCH: die Markup-Sonde erkennt ihre Kontrollfaelle nicht (' + kontrolle.join(',') + ')');
        process.exit(2);
    }
    const funde = markupStellen(lies('frontend/js/fehleranalyse.js'));
    pruefe('⚠ fehleranalyse.js setzt kein innerHTML/outerHTML/insertAdjacentHTML', funde.length === 0, funde.join(','));

    console.log('\n7. Verdrahtung in app.js (Syntaxbaum) und i18n');
    const acorn = require('./lib/acorn_laden')();
    const app = lies('frontend/js/app.js');
    const baum = acorn.parse(app, { ecmaVersion: 'latest', sourceType: 'script', allowHashBang: true });
    let inListe = false, zweig = false;
    (function lauf(n) {
        if (!n || typeof n.type !== 'string') return;
        if (n.type === 'VariableDeclarator' && n.id && n.id.name === 'allSettingsTabs') {
            const t = app.slice(n.init.start, n.init.end);
            inListe = /\btabFehleranalyse\b/.test(t);
        }
        if (n.type === 'IfStatement' && n.test) {
            const bed = app.slice(n.test.start, n.test.end);
            if (/target === 'fehleranalyse'/.test(bed)) {
                zweig = /Fehleranalyse\.onShow\(\)/.test(app.slice(n.consequent.start, n.consequent.end));
            }
        }
        for (const k of Object.keys(n)) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach(lauf);
            else if (v && typeof v.type === 'string') lauf(v);
        }
    })(baum);
    pruefe('⚠ der Reiter steht in allSettingsTabs (sonst bleibt er beim Wechsel offen)', inListe);
    pruefe('⚠ der Zweig ruft Fehleranalyse.onShow()', zweig);
    const i18n = lies('frontend/js/i18n.js');
    const deStart = i18n.indexOf('    de: {'), enStart = i18n.indexOf('    en: {');
    pruefe('Positivkontrolle: beide Sprachbloecke gefunden', deStart > 0 && enStart > deStart);
    const keys = new Set();
    const html = lies('frontend/settings.html') + lies('frontend/js/fehleranalyse.js');
    (html.match(/\bfa\.[a-z_]+/g) || []).forEach(k => keys.add(k));
    keys.add('settings.tab.fehleranalyse');
    const de = i18n.slice(deStart, enStart), en = i18n.slice(enStart);
    const fehlt = [...keys].filter(k => !de.includes("'" + k + "'") || !en.includes("'" + k + "'"));
    pruefe('Positivkontrolle: Schluessel gefunden', keys.size >= 20, keys.size);
    pruefe('⚠ jeder fa.*-Schluessel steht in DE und EN', fehlt.length === 0, fehlt.join(', '));

    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})();
