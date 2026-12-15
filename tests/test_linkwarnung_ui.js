#!/usr/bin/env node
/**
 * Waechter: externe Adressen in KI-Antworten oeffnen erst nach einer Rueckfrage.
 *
 * Empfehlung 2 aus dem Test der E-Mail-Funktion mit Mythos 5.2 (2026-12-03): der
 * Antworttext kann aus einer fremden Mail stammen, seine Links waren mit EINEM
 * Klick offen.
 *
 * Gemessen am DOM mit den ECHTEN Modulen (sitzung, i18n, chatlib, linkwarnung):
 * Renderer erzeugt den Link, ein echter Klick trifft ihn, gezaehlt wird
 * window.open und das verhinderte Standardverhalten. Dazu die Einbindung auf
 * jeder Seite, die solche Links erzeugt.
 *
 * Aufruf: node tests/test_linkwarnung_ui.js (Exit 0 gruen, 1 FAIL, 2 Abbruch)
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const W = path.resolve(__dirname, '..');
const { JSDOM } = require('./lib/jsdom_laden')();
const lies = (p) => fs.readFileSync(W + '/frontend/' + p, 'utf8');

let OK = 0, FAIL = 0;
function check(b, t, info) {
    if (b === true) { OK++; console.log('  OK   ' + t); }
    else { FAIL++; console.log('  FAIL ' + t + (info !== undefined ? '  [' + info + ']' : '')); }
}

const ORT = 'https://jarvis.beispiel.test';
function seite(lang, hosts) {
    const dom = new JSDOM('<!doctype html><html><body><div id="m"></div></body></html>',
        { url: ORT + '/chat', runScripts: 'outside-only' });
    const w = dom.window;
    w.localStorage.setItem('jarvis_lang', lang || 'de');
    w.localStorage.setItem('jarvis_chat_token', 'm.mustermann:1790000000:abcdef');
    w.localStorage.setItem('jarvis_token', 'm.mustermann:1790000000:abcdef');
    w.__auf = []; w.__abrufe = [];
    w.open = (u, ziel, merk) => { w.__auf.push([u, ziel, merk]); return null; };
    w.fetch = (u) => { w.__abrufe.push(String(u)); return hosts === undefined ? Promise.reject(new Error('weg'))
        : Promise.resolve({ ok: true, json: () => Promise.resolve({ link_hosts: hosts }) }); };
    w.eval(lies('js/sitzung.js')); w.eval(lies('js/i18n.js')); w._lang = lang || 'de';
    w.eval(lies('js/chatlib.js')); w.eval(lies('js/linkwarnung.js'));
    return w;
}
function zeige(w, md) {
    w.document.getElementById('m').innerHTML = w.JarvisChatLib.renderMarkdown(md);
    return w.document.querySelector('#m a');
}
/** Klick; Rueckgabe: wurde das Oeffnen durch den Browser verhindert? */
function klick(w, a, art, taste) {
    const ev = new w.MouseEvent(art || 'click', { bubbles: true, cancelable: true, button: taste || 0 });
    // jsdom kennt keine Navigation in neue Fenster und meldet sie nur
    return !a.dispatchEvent(ev);
}
const dlg = (w) => w.document.querySelector('.jv-linkw');
/** Text des Dialogs – leer, wenn keiner steht (dann FAIL statt Absturz). */
const text = (w) => (dlg(w) || { textContent: '' }).textContent;
const druecke = (w, t) => { const b = knopf(w, t); if (b) b.click(); };
const knopf = (w, t) => Array.from(w.document.querySelectorAll('.jv-linkw button')).find((b) => b.textContent === t);
const warte = (ms) => new Promise((r) => setTimeout(r, ms));

(async function () {
    let w = seite('de', ['jira.beispiel.test', 'wiki.beispiel.test:8443']);
    console.log('\n1. Fremde Adresse: Rueckfrage statt Oeffnen');
    const FORMEN = {
        'Markdown-Link': '[Rechnung](https://boese.example/a?d=geheim)',
        'nackte Adresse': 'siehe https://boese.example/a?d=geheim',
        'www ohne Schema': 'siehe www.boese.example/a?d=geheim',
        'fremdes Bild': '![x](https://boese.example/a?d=geheim)',
        'ohne Schema (//)': '[x](//boese.example/a?d=geheim)',
        'in einer Liste': '- [x](https://boese.example/a?d=geheim)',
        // Mythos P16 (2026-12-07): der Browser macht aus "/\\host" einen fremden Server
        'Rueckstrich nach /': '[x](/\\boese.example/a?d=geheim)',
        'Rueckstrich doppelt': '[x](/\\\\boese.example/a?d=geheim)',
    };
    for (const [name, md] of Object.entries(FORMEN)) {
        const a = zeige(w, md);
        if (!a) { check(false, name + ': es entsteht ein Link'); continue; }
        const zu = klick(w, a);
        check(zu && !!dlg(w) && w.__auf.length === 0, name + ': Klick fragt, nichts oeffnet', 'verhindert=' + zu);
        check(!!dlg(w) && dlg(w).querySelector('.jv-linkw-host').textContent === (name.startsWith('www') ? 'www.boese.example' : 'boese.example'),
            name + ': das Ziel steht als Rechnername da');
        w.JarvisLinks.schliessen();
    }

    console.log('\n1b. Kein Link fuehrt ungekennzeichnet zu einem fremden Server (Mythos P16)');
    // Positivkontrolle: die Messung (aufgeloeste Herkunft) erkennt die Schreibweise als fremd
    check(new w.URL('/\\boese.example/a', ORT + '/chat').origin === 'https://boese.example',
        'Positivkontrolle: "/\\host" loest der Browser zu einem fremden Server auf');
    check(new w.URL('/\t/boese.example/a', ORT + '/chat').origin === 'https://boese.example',
        'Positivkontrolle: ein Tab nach "/" wird vor dem Aufloesen gestrichen');
    const TUECKISCH = ['/\\boese.example/a', '/\t/boese.example/a', '/\r/boese.example/a', '/\t\\boese.example/a',
        '\\/boese.example/a', '/\u0001/boese.example/a', '//boese.example/a', 'https://boese.example/a',
        ORT + '/wissen', '/wissen', '/api/documents/x.zip',
        // Befund Q14 (Rest von P16): Zeichenreferenzen loest der Browser im Attribut auf
        '/&#92;boese.example/a', '/&#47;boese.example/a?d=geheim', '/&#x5C;boese.example/a', '&#47;/boese.example/a',
        '/&bsol;boese.example/a', '/&sol;boese.example/a', '/&#9;/boese.example/a', '/&Tab;/boese.example/a',
        '/&#0092;boese.example/a'];
    let geprueft = 0;
    for (const z of TUECKISCH) {
        for (const md of ['[x](' + z + ')', '![x](' + z + ')']) {
            w.document.getElementById('m').innerHTML = w.JarvisChatLib.renderMarkdown(md);
            for (const el of w.document.querySelectorAll('#m a[href], #m img[src]')) {
                const ziel = el.getAttribute(el.tagName === 'A' ? 'href' : 'src');
                let fremd;
                try { fremd = new w.URL(ziel, ORT + '/chat').origin !== ORT; } catch (e) { fremd = true; }
                geprueft++;
                if (el.tagName === 'IMG') check(!fremd, JSON.stringify(md) + ': kein fremdes Bild wird geladen', ziel);
                else check(!fremd || el.classList.contains('jv-ext'), JSON.stringify(md) + ': fremdes Ziel traegt die Kennzeichnung', ziel);
            }
        }
    }
    check(geprueft >= TUECKISCH.length, 'Positivkontrolle: es entstanden Links/Bilder (' + geprueft + ')');
    // Q14: eine Zeichenreferenz bleibt Text – der Browser sieht genau die geprueften Zeichen
    w.document.getElementById('m').innerHTML = w.JarvisChatLib.renderMarkdown('![x](/&#47;boese.example/p.png?d=1)');
    const q14bild = w.document.querySelector('#m img');
    check(!q14bild || q14bild.getAttribute('src').indexOf('/&#47;boese.example') === 0,
        'Q14: "/&#47;host" als Bild wird nicht zu "//host"', q14bild && q14bild.getAttribute('src'));
    const q14link = zeige(w, '[x](/&#92;boese.example/a)');
    check(!!q14link && q14link.getAttribute('href') === '/&#92;boese.example/a',
        'Q14: "/&#92;host" als Link bleibt Text, kein Rueckstrich', q14link && q14link.getAttribute('href'));
    const und = zeige(w, '[x](/wissen?a=1&b=2)');
    check(!!und && und.getAttribute('href') === '/wissen?a=1&b=2' && !und.classList.contains('jv-ext'),
        'Q14: ein "&" in einer eigenen Adresse kommt unveraendert an', und && und.getAttribute('href'));
    const eigen = zeige(w, '[x](/wissen)');
    check(!!eigen && eigen.getAttribute('href') === '/wissen' && !eigen.classList.contains('jv-ext'),
        'eigener relativer Pfad bleibt ein Link ohne Rueckfrage');
    const tot = zeige(w, '[x](/\t/boese.example/a)');
    check(!!tot && tot.getAttribute('href') === '#', 'Steuerzeichen im Ziel machen den Link tot', tot && tot.getAttribute('href'));

    let a = zeige(w, '[x](https://boese.example/a?d=geheim)');
    check(klick(w, a, 'auxclick', 1) && !!dlg(w), 'mittlere Maustaste fragt auch');
    w.JarvisLinks.schliessen();
    check(!klick(w, a, 'auxclick', 2) && !dlg(w), 'rechte Maustaste bleibt dem Browser');

    console.log('\n2. Der Dialog');
    klick(w, a);
    check(!!dlg(w) && w.document.activeElement === knopf(w, 'Abbrechen'), 'vorbelegt ist "Abbrechen"');
    check(text(w).indexOf('https://boese.example/a?d=geheim') >= 0, 'die ganze Adresse ist zu lesen');
    check(text(w).indexOf('zusätzliche Angaben') >= 0, 'Angaben in der Adresse werden benannt');
    druecke(w, 'Abbrechen');
    check(!dlg(w) && w.__auf.length === 0, 'Abbrechen oeffnet nichts');
    klick(w, a);
    w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    check(!dlg(w) && w.__auf.length === 0, 'Escape schliesst, ohne zu oeffnen');
    klick(w, a); druecke(w, 'Öffnen');
    check(w.__auf.length === 1 && w.__auf[0][0] === 'https://boese.example/a?d=geheim' && /noopener/.test(w.__auf[0][2])
        && /noreferrer/.test(w.__auf[0][2]), 'Öffnen oeffnet genau diese Adresse ohne Rueckbezug', JSON.stringify(w.__auf));
    klick(w, zeige(w, '[https://bank.example/login](https://boese.example/)'));
    check(text(w).indexOf('andere Adresse') >= 0, 'ein Linktext mit anderer Adresse wird benannt');
    check(!!dlg(w) && text(w).indexOf('zusätzliche Angaben') < 0, 'ohne Angaben in der Adresse kein Hinweis darauf');
    w.JarvisLinks.schliessen();
    klick(w, zeige(w, '[boese.example](https://www.boese.example/)'));
    check(!!dlg(w) && text(w).indexOf('andere Adresse') < 0, 'www davor ist keine andere Adresse');
    w.JarvisLinks.schliessen();
    const boese = w.document.createElement('a');
    boese.className = 'jv-ext'; boese.href = 'https://boese.example/%3Cimg%20src=x%3E'; boese.textContent = '<img src=x onerror=1>';
    w.document.getElementById('m').appendChild(boese);
    klick(w, boese);
    check(!!dlg(w) && !dlg(w).querySelector('img'), 'Adresse und Text gelangen nie als Markup in den Dialog');
    w.JarvisLinks.schliessen();

    console.log('\n3. Ohne Rueckfrage: eigener Server und eingerichtete Server');
    const oeffnetSelbst = (md) => { const l = zeige(w, md); const zu = klick(w, l); const d = !!dlg(w); w.JarvisLinks.schliessen(); return !zu && !d; };
    check(oeffnetSelbst('[x](' + ORT + '/wissen)'), 'eigener Server');
    check(!oeffnetSelbst('[x](https://jira.beispiel.test/browse/PRJA-1)'), 'vor dem Laden der Liste wird gefragt');
    zeige(w, '[x](https://jira.beispiel.test/browse/PRJA-1)')
        .dispatchEvent(new w.MouseEvent('pointerover', { bubbles: true }));
    await warte(20);
    const me = () => w.__abrufe.filter((u) => u === '/api/me').length;
    check(me() === 1, 'die Liste kommt beim Naehern, einmal', w.__abrufe.join());
    check(oeffnetSelbst('[x](https://jira.beispiel.test/browse/PRJA-1)'), 'eingerichteter Jira-Server');
    check(oeffnetSelbst('[x](https://wiki.beispiel.test:8443/x)'), 'eingerichteter Server mit Port');
    for (const [name, u] of Object.entries({
        'anderer Port': 'https://jira.beispiel.test:9000/x',
        'Name nur als Anfang': 'https://jira.beispiel.test.boese.example/x',
        'Name als Benutzerangabe': 'https://jira.beispiel.test@boese.example/x',
        'Zugangsdaten davor': 'https://a:b@jira.beispiel.test/x',
        'Untername': 'https://x.jira.beispiel.test/x' })) {
        check(!oeffnetSelbst('[x](' + u + ')'), name + ' wird gefragt');
    }
    w = seite('de');           // /api/me nicht erreichbar
    w.JarvisLinks.laden(); await warte(20);
    check(klick(w, zeige(w, '[x](https://jira.beispiel.test/a)')) && !!dlg(w), 'Liste nicht ladbar: es wird gefragt');

    console.log('\n4. Sprachen');
    w = seite('en');
    klick(w, zeige(w, '[x](https://boese.example/a)'));
    check(text(w).indexOf('Open external address?') >= 0, 'englisch');

    console.log('\n5. Einbindung und Renderer');
    const seiten = fs.readdirSync(W + '/frontend').filter((f) => f.endsWith('.html'));
    const erzeuger = ['chatlib.js', 'avatar.js', 'wissen_destillat.js'];
    let gezaehlt = 0;
    for (const s of seiten) {
        const t = lies(s);
        if (!erzeuger.some((e) => t.includes('/js/' + e + '?v='))) continue;
        gezaehlt++;
        if (!/<script src="\/static\/js\/linkwarnung\.js\?v=\d+"><\/script>/.test(t)) check(false, s + ' laedt linkwarnung.js');
    }
    check(gezaehlt >= 15, 'Positivkontrolle: genug Seiten mit Antwort-Renderern (' + gezaehlt + '), alle laden den Riegel');
    // Jeder Link, den ein Renderer aus Antworttext baut, traegt die Klasse:
    // erkannt an einem Ziel aus einer Variablen UND target=_blank.
    for (const e of erzeuger) {
        const stellen = lies('js/' + e).split('\n').map((z, i) => [z, i]).filter(([z]) => /<a href=/.test(z) && !/^\s*(\*|\/\/)/.test(z));
        check(stellen.length > 0, 'Positivkontrolle: ' + e + ' baut Links (' + stellen.length + ')');
        for (const [z, i] of stellen) {
            const umfeld = lies('js/' + e).split('\n').slice(i, i + 3).join(' ');
            // Eigener Server bzw. die vom Server genannte Confluence-Seite (d.link)
            if (/download class=|jv-netzquelle|esc\(d\.link\)/.test(umfeld)) continue;
            check(/jv-ext/.test(umfeld), e + ':' + (i + 1) + ' kennzeichnet fremde Ziele');
        }
    }
    const css = lies('css/theme.css');
    check(/\.jv-linkw-host\s*\{/.test(css) && /\.jv-erh-overlay\s*\{/.test(css), 'der Dialog hat seine Regeln in theme.css');

    console.log('\nErgebnis: ' + OK + ' OK, ' + FAIL + ' FAIL');
    process.exit(FAIL ? 1 : 0);
})().catch((e) => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
