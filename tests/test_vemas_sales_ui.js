/* Waechter: Container "Sales-Assistent" auf /vemas (frontend/js/vemas_sales.js).
 *
 * jsdom gegen die ECHTEN Dateien (frontend/vemas.html, js/sitzung.js, js/i18n.js,
 * js/vemas_sales.js). Der Katalog der Attrappe kommt aus dem ECHTEN Python-Modul
 * (backend/vemas_sales.py, per Unterprozess) – keine abgetippte Antwortform.
 *   1. Felder je Funktion: was die Funktion nicht nimmt, ist verborgen und wird
 *      nicht gesendet; optional steht dran
 *   2. Pflichtangaben: ohne sie geht keine Anfrage hinaus, der Grund steht da
 *   3. Laufender Vorgang: drehender Kreis + Abbrechen, danach weg
 *   4. Lead: Tabelle mit allen Feldern, "unsicher" als Text, CSV-Knopf
 *   5. CSV: Formelschutz, Trenner, BOM, uebersetzte Kopfzeile
 *   6. kein Lead / Fehler: Hinweis bzw. Fehler bleiben stehen
 *   7. Gleichstand: Lead-Felder JS == Python, jeder Textschluessel in DE und EN
 *
 * VEMAS_SALES_JS legt eine sabotierte KOPIE vor (Gegenprobe gegen_vemas_sales.py).
 * Aufruf: node tests/test_vemas_sales_ui.js
 */
'use strict';
require('./lib/bilanz')();   // Absturz -> Exit 2, nicht 1
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');
const { JSDOM, VirtualConsole } = require('./lib/jsdom_laden')();

const ROOT = path.resolve(__dirname, '..');
const SALES_JS = process.env.VEMAS_SALES_JS || path.join(ROOT, 'frontend', 'js', 'vemas_sales.js');
const SITZUNG = fs.readFileSync(path.join(ROOT, 'frontend/js/sitzung.js'), 'utf8');
const I18N = fs.readFileSync(path.join(ROOT, 'frontend/js/i18n.js'), 'utf8');
const HTML = fs.readFileSync(path.join(ROOT, 'frontend', 'vemas.html'), 'utf8');
let ok = 0, fail = 0;
function check(b, t, d) {
    if (b) { ok++; console.log('  OK   ' + t); }
    else { fail++; console.log('  FAIL ' + t + (d ? ' – ' + d : '')); }
}
function abbruch(t) { console.log('ABBRUCH: ' + t); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Katalog und Feldliste aus dem echten Modul.
const py = spawnSync('python3', ['-I', '-c',
    'import importlib.util,json,sys\n'
    + 's=importlib.util.spec_from_file_location("vs",sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\n'
    + 'print(json.dumps({"de":m.katalog("de"),"felder":[n for n,_ in m.LEAD_FELDER],"arten":list(m.KONTAKTARTEN)}))',
    path.join(ROOT, 'backend', 'vemas_sales.py')], { encoding: 'utf8' });
if (py.status !== 0) abbruch('Katalog aus backend/vemas_sales.py nicht lesbar: ' + py.stderr);
const PY = JSON.parse(py.stdout);

async function seite(antwort, katalog) {
    const posts = [];
    let freigabe = null;
    const vc = new VirtualConsole();
    const dom = new JSDOM(HTML, {
        url: 'https://localhost/vemas', runScripts: 'outside-only', virtualConsole: vc,
        beforeParse(win) {
            win.localStorage.setItem('jarvis_token', 'testtoken');
            win.fetch = (url, init) => {
                const u = String(url).split('?')[0];
                const json = (data) => Promise.resolve({ ok: true, status: 200,
                    json: () => Promise.resolve(data), text: () => Promise.resolve(JSON.stringify(data)) });
                if (u === '/api/vemas/sales/katalog') {
                    if (katalog) return katalog();
                    return json(PY.de);
                }
                if (u === '/api/vemas/sales') {
                    posts.push(JSON.parse(init.body));
                    if (antwort === 'warten') return new Promise((r) => { freigabe = () => r(json({ ok: true, answer: 'fertig' })); });
                    return json(antwort);
                }
                return json({ ok: true });
            };
            win.URL.createObjectURL = () => 'blob:x';
            win.URL.revokeObjectURL = () => {};
        },
    });
    dom.window.eval(SITZUNG);
    dom.window.eval(I18N);
    dom.window.eval(fs.readFileSync(SALES_JS, 'utf8'));
    const $ = (id) => dom.window.document.getElementById(id);
    const sect = $('vm-sect-sales');
    if (!sect) abbruch('#vm-sect-sales fehlt im Markup');
    sect.open = true;
    sect.dispatchEvent(new dom.window.Event('toggle'));
    await sleep(80);
    return { dom, $, posts, frei: () => freigabe && freigabe() };
}
function waehle(k, id) {
    const sel = k.$('vm-sales-fn');
    if (![...sel.options].some((o) => o.value === id)) throw new Error('Option fehlt: ' + id);
    sel.value = id;
    sel.dispatchEvent(new k.dom.window.Event('change'));
}

(async () => {
    console.log('\n0. Positivkontrolle');
    {
        const k = await seite({ ok: true, answer: '' });
        const n = k.$('vm-sales-fn').options.length;
        if (n !== PY.de.funktionen.length) abbruch('Funktionsliste nicht gefuellt (' + n + ' Optionen)');
        check(true, 'Funktionsliste aus dem Katalog gefuellt (' + n + ')');
        k.dom.window.close();
    }

    console.log('\n0b. Katalog nicht ladbar (ECHT 12.12.2026: Dienst noch auf altem Stand)');
    {
        // jsdom feuert beim Setzen von `open` selbst ein toggle – die Zahl der
        // Abrufe ist deshalb nicht fest; die Attrappe scheitert, bis umgeschaltet wird.
        let n = 0, kaputt = true;
        const k = await seite({ ok: true, answer: '' }, () => {
            n++;
            if (kaputt) return Promise.resolve({ ok: false, status: 404,
                json: () => Promise.resolve({ detail: 'Not Found' }), text: () => Promise.resolve('') });
            return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(PY.de),
                text: () => Promise.resolve(JSON.stringify(PY.de)) });
        });
        const note = k.$('vm-sales-note');
        check(k.$('vm-sales-fn').options.length === 0 && /is-error/.test(note.className)
              && /Not Found/.test(note.textContent) && /nicht geladen/.test(note.textContent),
              'Fehlschlag: Grund steht als Fehler am Feld (nicht still leer)', note.className + ' | ' + note.textContent);
        const sect = k.$('vm-sect-sales');
        const vorher = n;
        kaputt = false;
        sect.open = false; sect.dispatchEvent(new k.dom.window.Event('toggle'));
        sect.open = true; sect.dispatchEvent(new k.dom.window.Event('toggle'));
        await sleep(80);
        check(n > vorher && k.$('vm-sales-fn').options.length === PY.de.funktionen.length,
              'erneutes Aufklappen laedt neu und fuellt die Liste', 'Abrufe ' + vorher + ' -> ' + n);
        check(note.textContent === '' && !/is-error/.test(note.className), 'danach ist der Fehler weg');
        k.dom.window.close();
    }

    console.log('\n0c. Langsamer Katalog: schnelles Auf-/Zuklappen laedt nur einmal');
    {
        let n = 0;
        const offen = [];
        const k = await seite({ ok: true, answer: '' }, () => {
            n++;
            return new Promise((r) => offen.push(() => r({ ok: true, status: 200, json: () => Promise.resolve(PY.de),
                text: () => Promise.resolve(JSON.stringify(PY.de)) })));
        });
        const sect = k.$('vm-sect-sales');
        check(n >= 1 && offen.length >= 1, 'Positivkontrolle: Katalog wird beim Aufklappen abgerufen', 'Abrufe ' + n);
        const erst = n;
        for (let i = 0; i < 3; i++) {
            sect.open = false; sect.dispatchEvent(new k.dom.window.Event('toggle'));
            sect.open = true; sect.dispatchEvent(new k.dom.window.Event('toggle'));
        }
        await sleep(30);
        check(n === erst, 'waehrend der Abruf laeuft, startet Auf-/Zuklappen keinen weiteren', 'Abrufe ' + erst + ' -> ' + n);
        offen.splice(0).forEach((f) => f());
        await sleep(80);
        check(k.$('vm-sales-fn').options.length === PY.de.funktionen.length, 'Liste ist danach gefuellt');
        k.dom.window.close();
    }

    console.log('\n1. Felder je Funktion');
    {
        const k = await seite({ ok: true, answer: 'ok' });
        waehle(k, 'lead');
        check(k.$('vm-sales-kunde-feld').hidden === true, 'Lead: Kundenfeld verborgen');
        check(k.$('vm-sales-text').hidden === false && k.$('vm-sales-text-label').textContent
              === PY.de.funktionen[0].text_label, 'Lead: Textfeld mit Beschriftung aus dem Katalog');
        waehle(k, 'white_space');
        check(k.$('vm-sales-text').hidden === true && k.$('vm-sales-text-label').hidden === true,
              'White Space: Textfeld samt Beschriftung verborgen');
        check(k.$('vm-sales-kunde-feld').hidden === false && k.$('vm-sales-kunde-opt').textContent === '',
              'White Space: Kunde sichtbar, ohne "(optional)"');
        waehle(k, 'zusammenfassung');
        check(k.$('vm-sales-kunde-opt').textContent === '(optional)' && k.$('vm-sales-text').hidden === false,
              'Zusammenfassung: Kunde "(optional)", Textfeld sichtbar');
        check(k.$('vm-sales-desc-title').textContent === PY.de.funktionen[5].title, 'Beschreibung folgt der Wahl');
        // Verborgenes Feld wird nicht gesendet
        waehle(k, 'white_space');
        k.$('vm-sales-kunde').value = 'Contoso';
        k.$('vm-sales-text').value = 'darf nicht mit';
        k.$('vm-sales-run').click();
        await sleep(60);
        check(k.posts.length === 1 && k.posts[0].text === '' && k.posts[0].kunde === 'Contoso'
              && k.posts[0].funktion === 'white_space' && k.posts[0].lang === 'de',
              'gesendet: Funktion, Kunde, Sprache – das verborgene Textfeld nicht', JSON.stringify(k.posts));
        k.dom.window.close();
    }

    console.log('\n2. Pflichtangaben');
    {
        const k = await seite({ ok: true, answer: 'ok' });
        waehle(k, 'lead');
        k.$('vm-sales-run').click();
        await sleep(40);
        check(k.posts.length === 0 && /Text/.test(k.$('vm-sales-note').textContent)
              && /is-error/.test(k.$('vm-sales-note').className), 'Lead ohne Text: keine Anfrage, Grund steht da');
        waehle(k, 'besuch');
        k.$('vm-sales-run').click();
        await sleep(40);
        check(k.posts.length === 0 && /Kunden/.test(k.$('vm-sales-note').textContent), 'Besuch ohne Kunde: keine Anfrage');
        waehle(k, 'zusammenfassung');
        k.$('vm-sales-run').click();
        await sleep(40);
        check(k.posts.length === 0 && /oder/.test(k.$('vm-sales-note').textContent),
              'Zusammenfassung ohne beides: keine Anfrage');
        k.dom.window.close();
    }

    console.log('\n3. Laufender Vorgang');
    {
        const k = await seite('warten');
        waehle(k, 'forecast');
        k.$('vm-sales-run').click();
        await sleep(40);
        check(!!k.$('vm-sales-body').querySelector('.jv-pkg-spin'), 'drehender Kreis waehrend des Laufs');
        check(!k.$('vm-sales-cancel').classList.contains('hidden') && k.$('vm-sales-run').disabled,
              'Abbrechen sichtbar, Ausfuehren gesperrt');
        k.frei();
        await sleep(60);
        check(!k.$('vm-sales-body').querySelector('.jv-pkg-spin') && k.$('vm-sales-cancel').classList.contains('hidden')
              && !k.$('vm-sales-run').disabled, 'danach: Kreis weg, Abbrechen weg, Knopf frei');
        k.dom.window.close();
    }

    console.log('\n4./5. Lead und CSV');
    const LEAD = { kunde: '=HYPERLINK("x")', kundennummer: 'CRM-12345', ansprechpartner: '<img src=x onerror=1>Ansprechpartnerin A',
        funktion: 'Laborleitung', kontaktdaten: '', kontaktart: 'telefon', produkte: ['Archiv', 'Befundung'],
        wert_eur: 50000, naechster_schritt: 'Angebot "Basis"', faellig: '2027-01-31', in_vemas: true,
        unsicher: ['wert_eur'] };
    {
        const k = await seite({ ok: true, funktion: 'lead', answer: 'Kunde gefunden.', lead: LEAD, quelle: 'persoenlich' });
        waehle(k, 'lead');
        k.$('vm-sales-text').value = 'Anruf';
        k.$('vm-sales-run').click();
        await sleep(80);
        const rows = [...k.$('vm-sales-body').querySelectorAll('table.vm-sales-lead tr')];
        check(rows.length === PY.felder.length - 1, 'Tabelle mit allen Feldern ausser "unsicher"', String(rows.length));
        const zeile = (lbl) => rows.find((r) => r.querySelector('th').textContent === lbl);
        const wert = zeile('Wert (EUR)');
        check(!!wert && /50\.000/.test(wert.textContent) && !!wert.querySelector('.vm-sales-unsicher')
              && /unsicher/.test(wert.textContent), 'Betrag formatiert, "unsicher" als TEXT daneben');
        const art = zeile('Kontaktart');
        check(!!art && art.querySelector('td').textContent === 'Telefon', 'Kontaktart uebersetzt');
        const leer = zeile('Kontaktdaten');
        check(!!leer && leer.querySelector('td').classList.contains('is-leer'), 'leeres Feld als leer markiert');
        check(k.$('vm-sales-result-title').textContent.indexOf('bitte prüfen') >= 0, 'Titel fordert zum Pruefen auf');
        check(k.$('vm-sales-csv').hidden === false, 'CSV-Knopf sichtbar');
        check(k.$('vm-sales-body').textContent.indexOf('[[LEAD') < 0 && /Kunde gefunden/.test(k.$('vm-sales-body').textContent),
              'Antworttext steht darunter');
        const ap = zeile('Ansprechpartner');
        check(!k.$('vm-sales-body').querySelector('table img') && !!ap && /<img src=x/.test(ap.textContent),
              'Feldinhalt als Text, nicht als Markup');
        const csv = k.dom.window.VemasSales.csvText(LEAD);
        const z = csv.split('\r\n');
        check(csv.charCodeAt(0) === 0xfeff, 'CSV beginnt mit BOM (Umlaute in Excel)');
        check(z[0].replace('﻿', '').split(';')[0] === '"Kunde"', 'Kopfzeile uebersetzt, Trenner ;', z[0]);
        check(z[1].indexOf('"\'=HYPERLINK(""x"")"') === 0, 'Formelschutz: = wird entschaerft, " verdoppelt', z[1]);
        check(z[1].indexOf('"Angebot ""Basis"""') >= 0, 'Anfuehrungszeichen verdoppelt');
        k.$('vm-sales-csv').click();
        await sleep(20);
        check(/CSV/.test(k.$('vm-sales-note').textContent), 'CSV-Erstellung wird bestaetigt');
        k.dom.window.close();
    }

    console.log('\n6. kein Lead / Fehler');
    {
        const k = await seite({ ok: true, funktion: 'lead', answer: 'Nur Text.', lead: null });
        waehle(k, 'lead');
        k.$('vm-sales-text').value = 'Anruf';
        k.$('vm-sales-run').click();
        await sleep(80);
        check(/kein strukturierter Lead/.test(k.$('vm-sales-body').textContent) && k.$('vm-sales-csv').hidden === true,
              'kein Lead: Hinweis, kein CSV-Knopf');
        k.dom.window.close();
    }
    {
        const msg = 'Für den Sales-Assistenten ist kein internes KI-Modell verfügbar.';
        const k = await seite({ ok: false, kein_internes: true, error: msg });
        waehle(k, 'forecast');
        k.$('vm-sales-run').click();
        await sleep(80);
        check(k.$('vm-sales-body').textContent.indexOf(msg) >= 0 && k.$('vm-sales-result').hidden === false,
              'Fehler des Servers steht im Ergebnis');
        await sleep(400);
        check(k.$('vm-sales-body').textContent.indexOf(msg) >= 0, 'Fehler verschwindet nicht von selbst');
        k.dom.window.close();
    }

    console.log('\n7. Gleichstand und Texte');
    {
        const k = await seite({ ok: true, answer: '' });
        const js = k.dom.window.VemasSales.LEAD_FELDER;
        check(JSON.stringify(js) === JSON.stringify(PY.felder), 'Lead-Felder JS == Python', JSON.stringify(js));
        // _I18N ist eine const in i18n.js und von aussen nicht greifbar: gezaehlt
        // wird die Definition als Schluessel in BEIDEN Bloecken (DE und EN).
        const zaehl = (x) => (I18N.match(new RegExp("^\\s*'" + x.replace(/\./g, '\\.') + "'\\s*:", 'gm')) || []).length;
        const src = fs.readFileSync(SALES_JS, 'utf8');
        const keys = new Set();
        // Nur feste Schluessel (`'…'` gefolgt von , oder )) – zusammengesetzte
        // (`'vemas.sales_f_' + n`) deckt die Feldliste darunter ab.
        for (const m of src.matchAll(/T\('(vemas\.[a-z_]+)'\s*[,)]/g)) keys.add(m[1]);
        PY.felder.forEach((n) => keys.add('vemas.sales_f_' + n));
        PY.arten.forEach((a) => keys.add('vemas.sales_art_' + a));
        const sect = k.$('vm-sect-sales');
        sect.querySelectorAll('[data-i18n],[data-i18n-placeholder]').forEach((el) => {
            keys.add(el.getAttribute('data-i18n') || el.getAttribute('data-i18n-placeholder'));
        });
        const fehlt = [...keys].filter((x) => zaehl(x) !== 2);
        check(keys.size > 30 && fehlt.length === 0, 'jeder Textschluessel in DE und EN (' + keys.size + ')', fehlt.join(', '));
        k.dom.window.close();
    }

    console.log('\nERGEBNIS: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
