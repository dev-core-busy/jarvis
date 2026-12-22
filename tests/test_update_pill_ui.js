#!/usr/bin/env node
/**
 * Update-Pill: Aktion und Einstellung stehen FEST, nur die Liste scrollt.
 *
 * GEMELDET 2026-08-23 ("der Button im Popup wieder WIEDER abgeschnitten") und
 * nachgestellt: Knopf und Auto-Update-Zeile standen HINTER der Commit-Liste im
 * selben Scrollbereich (`.update-dropdown-body`, max-height 440px). Bei acht
 * Commits lag der Knopf ausserhalb des Sichtfensters – unerreichbar, ohne dass
 * etwas darauf hinwies.
 *
 * jsdom rechnet KEIN Layout. Geprueft wird deshalb die Eigenschaft, die den
 * Fehler unmoeglich macht: der Knopf ist kein Kind des scrollenden Koerpers.
 * Die Optik ist per Screenshot abgenommen (dunkel, hell, 40 Commits auf 560 px).
 *
 *   node tests/test_update_pill_ui.js
 */
require('./lib/bilanz')();   // Absturz -> Exit 2, nicht 1 (test_waechter_bilanz.js)
const fs = require('fs');
const path = require('path');

let ok = 0, fail = 0;
const pruefe = (b, t, d) => {
    if (b) { ok++; console.log('  OK   ' + t); }
    else { fail++; console.log('  FAIL ' + t + (d ? ' - ' + d : '')); }
};
const abschnitt = (t) => console.log('\n=== ' + t + ' ===');

const ROOT = path.resolve(__dirname, '..');
let JSDOM, VirtualConsole;
({ JSDOM, VirtualConsole } = require('./lib/jsdom_laden')());
const sitzungLaden = require('./lib/sitzung_laden');

const lies = (p) => fs.readFileSync(path.join(ROOT, p), 'utf8');
const CSS = lies('frontend/css/update_widget.css');
const JS  = lies('frontend/js/update_widget.js');
const nurCode = (s) => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');

/* ===================================================================== */
abschnitt('1. CSS: Popup ist eine Flex-Spalte mit fester Fusszeile');
{
    const dd = (CSS.match(/^\.update-dropdown \{[\s\S]*?\}/m) || [''])[0];
    pruefe(/display:\s*flex/.test(dd) && /flex-direction:\s*column/.test(dd),
           '.update-dropdown ist eine Flex-Spalte');
    pruefe(/max-height:\s*calc\(100vh/.test(dd),
           '... und haengt am SICHTFENSTER, nicht an einer festen Zahl', dd.slice(0, 80));

    const bd = (CSS.match(/^\.update-dropdown-body \{[\s\S]*?\}/m) || [''])[0];
    pruefe(/overflow-y:\s*auto/.test(bd), '.update-dropdown-body scrollt');
    pruefe(/min-height:\s*0/.test(bd),
           '... mit min-height:0 (sonst bleibt overflow wirkungslos)');
    pruefe(!/max-height:\s*\d+px/.test(bd),
           '... und ohne feste max-height (die 440px waren die Ursache)', bd.slice(0, 90));

    const ft = (CSS.match(/^\.update-dropdown-foot \{[\s\S]*?\}/m) || [''])[0];
    pruefe(ft.length > 0, '.update-dropdown-foot existiert');
    pruefe(/flex:\s*0 0 auto/.test(ft), '... schrumpft nicht (flex:0 0 auto)');
    pruefe(!/overflow/.test(ft), '... scrollt nicht');
}

/* ===================================================================== */
/* GEMELDET 2026-11-19 ("das update pill popup ist aktuell unlesbar"): auf
   /settings und /wissen stand der Betreff in einer gut 190 px schmalen Spalte
   und brach Buchstabe fuer Buchstabe um. Ursache war KEINE Regel in
   update_widget.css, sondern eine zweite, veraltete Fassung derselben
   Selektoren in style.css - dort als `display:flex` statt des Rasters. Beide
   haben die Spezifitaet 0,1,0, style.css wird spaeter eingebunden, also gewann
   die alte Fassung. Mit ihr war auch die feste Fusszeile aus Abschnitt 1 auf
   diesen beiden Seiten ausgehebelt: Abschnitt 1 liest NUR update_widget.css
   und war die ganze Zeit gruen - er misst ein Vorkommen, keine Wirkung.
   Deshalb hier die Regel darueber: keine Datei, die NACH update_widget.css
   geladen wird, fasst dessen Klassen an. */
abschnitt('1b. CSS: keine zweite Fassung in einem spaeter geladenen Stylesheet');
{
    // Regelkoepfe einer CSS-Datei, Kommentare zuvor entfernt (sonst liest die
    // Sonde die Begruendungen mit - die nennen die Klassen beim Namen).
    const regelkoepfe = (css) => {
        const rein = css.replace(/\/\*[\s\S]*?\*\//g, ' ');
        const koepfe = [];
        const re = /([^{}]+)\{/g;
        let m;
        while ((m = re.exec(rein)) !== null) {
            const kopf = m[1].trim();
            if (kopf && !kopf.startsWith('@')) koepfe.push(kopf);
        }
        return koepfe;
    };
    const WIDGET_KLASSE = /\.(?:upd-[\w-]+|update-[\w-]+|security-badge)\b/;

    // Positivkontrolle der Sonde VOR den inhaltlichen Pruefungen: sie findet
    // die Klassen in der Quelle selbst, und ein Kommentar zaehlt ihr nicht.
    const eigene = regelkoepfe(CSS).filter((k) => WIDGET_KLASSE.test(k));
    const probe = regelkoepfe('/* .upd-commit und .update-dropdown */\n.foo { color: red; }')
        .filter((k) => WIDGET_KLASSE.test(k));
    if (eigene.length < 10 || probe.length !== 0) {
        console.log('  ABBRUCH Sonde misst nicht: ' + eigene.length
                    + ' eigene Regelkoepfe, ' + probe.length + ' aus einem Kommentar');
        process.exit(2);
    }
    pruefe(true, 'Sonde findet ' + eigene.length + ' Regelkoepfe in update_widget.css'
                 + ' und keinen aus einem Kommentar');

    // Je Seite die Einbindungsreihenfolge lesen und nur die Dateien DANACH pruefen.
    const seiten = [];
    const sammle = (dir) => {
        for (const e of fs.readdirSync(path.join(ROOT, dir), { withFileTypes: true })) {
            const rel = dir + '/' + e.name;
            if (e.isDirectory()) sammle(rel);
            else if (e.name.endsWith('.html')) seiten.push(rel);
        }
    };
    sammle('frontend');
    pruefe(seiten.length >= 20, 'HTML-Seiten gefunden', String(seiten.length));

    const cssCache = {};
    const ladeCss = (rel) => {
        if (!(rel in cssCache)) {
            const abs = path.join(ROOT, 'frontend', rel.replace(/^\/static\//, ''));
            cssCache[rel] = fs.existsSync(abs) ? fs.readFileSync(abs, 'utf8') : null;
        }
        return cssCache[rel];
    };

    let mitWidget = 0;
    const verstoesse = [];
    for (const seite of seiten) {
        const html = lies(seite);
        const links = [];
        const re = /<link[^>]+rel=["']stylesheet["'][^>]*href=["']([^"']+)["']/gi;
        let m;
        while ((m = re.exec(html)) !== null) links.push(m[1].split('?')[0]);
        const i = links.findIndex((h) => h.endsWith('/update_widget.css'));
        if (i < 0) continue;
        mitWidget++;
        for (const spaeter of links.slice(i + 1)) {
            const css = ladeCss(spaeter);
            if (css === null) continue;          // Fremddatei (vendor/CDN) - nicht unsere
            for (const kopf of regelkoepfe(css)) {
                if (WIDGET_KLASSE.test(kopf)) verstoesse.push(seite + ' -> ' + spaeter + ': ' + kopf);
            }
        }
    }
    pruefe(mitWidget >= 20, 'Seiten mit update_widget.css', String(mitWidget));
    pruefe(verstoesse.length === 0,
           'kein spaeter geladenes Stylesheet fasst die Popup-Klassen an',
           verstoesse.slice(0, 4).join(' | ') + (verstoesse.length > 4
               ? ' (+' + (verstoesse.length - 4) + ' weitere)' : ''));
}

/* ===================================================================== */
/* Dieselbe Meldung, zweite Haelfte: auch mit nur EINER Fassung stand der
   Betreff in einer Spalte neben Hash und Datum - bei 420 px Popup gut 190 px.
   Breite ist hier knapp, Hoehe nicht: Hash und Datum bilden eine Kopfzeile,
   Betreff und Beschreibung bekommen die volle Breite. jsdom rechnet kein
   Layout, geprueft wird also die Zusage im Regelblock; die Optik ist per
   Screenshot abgenommen (dunkel und hell, langer Betreff ohne Beschreibung). */
abschnitt('1c. CSS: Betreff und Beschreibung ueber die volle Breite');
{
    const block = (sel) => (CSS.match(new RegExp('^\\.' + sel + ' \\{[\\s\\S]*?\\}', 'm')) || [''])[0];
    const raster = block('upd-commit');
    pruefe(/display:\s*grid/.test(raster) && /grid-template-columns:\s*auto 1fr/.test(raster),
           '.upd-commit ist ein Raster aus zwei Spalten', raster.slice(0, 90));

    for (const sel of ['upd-commit-msg', 'upd-commit-desc']) {
        const b = block(sel);
        pruefe(/grid-column:\s*1 \/ -1/.test(b), '.' + sel + ' spannt beide Spalten', b.slice(0, 90));
    }
    pruefe(/grid-row:\s*2/.test(block('upd-commit-msg'))
           && /grid-row:\s*3/.test(block('upd-commit-desc')),
           '... Betreff in Zeile 2, Beschreibung in Zeile 3');

    const datum = block('upd-commit-date');
    pruefe(/grid-row:\s*1/.test(datum) && /justify-self:\s*end/.test(datum),
           '.upd-commit-date steht rechts in der Kopfzeile', datum.slice(0, 90));
    pruefe(/white-space:\s*nowrap/.test(datum), '... und bricht nicht um');

    // `anywhere` trennt auch dann mitten im Wort, wenn Platz waere - genau das
    // sah man im gemeldeten Bild (ein bis zwei Buchstaben je Zeile).
    const umbruch = (CSS.match(/^\.upd-commit-msg, \.upd-commit-desc \{[^}]*\}/m) || [''])[0];
    pruefe(/overflow-wrap:\s*break-word/.test(umbruch) && !/anywhere/.test(umbruch),
           'Umbruch ist break-word, nicht anywhere', umbruch.slice(0, 90));
}

/* ===================================================================== */
abschnitt('2. JS: der Knopf liegt NICHT im scrollenden Koerper');
{
    const code = nurCode(JS);
    // NICHT per Regex bis zum ersten ';' schneiden: die zusammengesetzten
    // Zeichenketten enthalten selbst Semikolons (`font-size:.82rem;`), der
    // Schnitt endet dann mitten im Ausdruck und die Pruefungen sind trivial
    // wahr. Geschnitten wird an der STRUKTUR: alles vor `var f = foot()`
    // gehoert zum Koerper, alles danach zur Fusszeile.
    const fn = (code.match(/function buildBody\([\s\S]*?\n    \}/) || [''])[0];
    pruefe(fn.length > 0, 'buildBody gefunden (Gegenprobe zum Schnitt)');
    const trenn = fn.indexOf('var f = foot()');
    pruefe(trenn > 0, 'die Fusszeile wird in buildBody gefuellt', String(trenn));
    // Ab `body.innerHTML =`, nicht ab Funktionsbeginn: die Variablen (u.a.
    // btnHtml) werden davor DEFINIERT, das ist in Ordnung – es geht darum, was
    // ZUGEWIESEN wird.
    const zuw = fn.indexOf('body.innerHTML');
    pruefe(zuw > 0 && zuw < trenn,
           'der Koerper wird vor der Trennstelle gesetzt (Gegenprobe)');
    const teilKoerper = fn.slice(zuw, trenn);
    const teilFuss = fn.slice(trenn);
    pruefe(/commitsHtml/.test(teilKoerper),
           'die Commit-Liste steht im Koerper (Gegenprobe)');
    pruefe(!/btnHtml/.test(teilKoerper),
           'der Koerper enthaelt den Knopf NICHT');
    pruefe(!/upd-schedule/.test(teilKoerper),
           'und auch die Auto-Update-Zeile nicht');
    pruefe(/btnHtml/.test(teilFuss) && /upd-schedule/.test(teilFuss),
           'beide stehen in der Fusszeile');
}

/* ===================================================================== */
abschnitt('3. Im echten DOM: Struktur nach dem Rendern');

function starte(commits, hasUpdate, applyAntwort, statusExtra) {
    const html = lies('frontend/portal.html');
    const vc = new VirtualConsole(); vc.on('jsdomError', () => {});
    const dom = new JSDOM(html, { url: 'https://x/portal',
                                  runScripts: 'outside-only', virtualConsole: vc });
    const w = dom.window;
    // sitzung.js VOR den Modulen der Seite - im Browser ist sie das ERSTE
    // Skript jeder Seite, und die Module lesen den Token ausschliesslich ueber
    // window.JarvisSitzung. Ohne diese Zeile wirft der erste Abruf und der
    // Lauf endet OHNE Bilanzzeile (Begruendung: tests/lib/sitzung_laden.js).
    sitzungLaden(w);
    w.localStorage.setItem('jarvis_token', 't:1:x');
    // Seit 8d082990 holt das Widget das Token ueber EINE Quelle (sitzung.js),
    // die hier nicht geladen wird.
    w.JarvisSitzung = { token: () => 't:1:x' };
    w.__timer = [];
    w.setTimeout = (fn, ms) => { w.__timer.push(ms); return 0; };
    const liste = [];
    for (let i = 0; i < commits; i++) {
        liste.push({ hash: 'h' + i, message: 'nachricht ' + i, date: '2026-08-01' });
    }
    w.fetch = (u) => {
        u = String(u);
        if (u.indexOf('/api/update/status') === 0) {
            return Promise.resolve({ ok: true, json: () => Promise.resolve({
                ok: true, has_update: hasUpdate, commits_behind: commits,
                jarvis_version: '0.9', current_hash: 'abc1234', branch: 'master',
                recent_commits: liste, ...(statusExtra || {}) }) });
        }
        if (u.indexOf('/api/update/apply') === 0) {
            return Promise.resolve({ ok: true, json: () => Promise.resolve(applyAntwort) });
        }
        if (u.indexOf('/api/update/settings') === 0) {
            return Promise.resolve({ ok: true,
                json: () => Promise.resolve({ auto_update_schedule: 'never' }) });
        }
        return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
    };
    w.t = (k) => k;
    w.eval(JS);
    w.JarvisUpdateWidget.init();
    return w;
}
const gleich = () => new Promise((r) => setImmediate(r));

(async () => {
    {
        const w = starte(8, true);
        for (let i = 0; i < 6; i++) await gleich();
        const d = w.document;
        const body = d.getElementById('upd-body');
        const foot = d.getElementById('upd-foot');
        const btn = d.getElementById('upd-apply-btn');
        const sel = d.getElementById('upd-schedule');
        pruefe(!!foot, 'die Fusszeile entsteht auch ohne Markup in portal.html');
        pruefe(!!btn, 'Aktions-Knopf vorhanden');
        pruefe(btn && !body.contains(btn),
               'der Knopf liegt NICHT im scrollenden Koerper');
        pruefe(btn && foot && foot.contains(btn), '... sondern in der Fusszeile');
        pruefe(sel && foot.contains(sel), 'die Auto-Update-Zeile ebenfalls');
        pruefe(body && body.querySelectorAll('.upd-commit').length === 8,
               'alle acht Commits stehen im scrollenden Teil',
               body && String(body.querySelectorAll('.upd-commit').length));
        pruefe(foot && foot.querySelectorAll('.upd-commit').length === 0,
               'und keiner in der Fusszeile');
        // Die Fusszeile ist ein Geschwister NACH dem Koerper - sonst stuende
        // der Knopf ueber der Liste.
        pruefe(foot && body && foot.previousElementSibling === body,
               'die Fusszeile steht unter dem Koerper');
        w.close();
    }
    {   // Kein Update: statt des Anwenden-Knopfes der Pruef-Knopf, gleiche Stelle
        const w = starte(0, false);
        for (let i = 0; i < 6; i++) await gleich();
        const d = w.document;
        const foot = d.getElementById('upd-foot');
        const chk = d.getElementById('upd-check-btn');
        pruefe(!!chk && foot.contains(chk),
               'ohne Update steht der Pruef-Knopf in der Fusszeile');
        pruefe(!d.getElementById('upd-apply-btn'),
               'und KEIN Anwenden-Knopf');
        w.close();
    }
    {   // Zweimal rendern darf keine zweite Fusszeile erzeugen
        const w = starte(3, true);
        for (let i = 0; i < 6; i++) await gleich();
        w.JarvisUpdateWidget.init();          // idempotent
        const p = w.document.getElementById('version-pill');
        p.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 6; i++) await gleich();
        pruefe(w.document.querySelectorAll('.update-dropdown-foot').length === 1,
               'genau EINE Fusszeile, auch nach erneutem Rendern',
               String(w.document.querySelectorAll('.update-dropdown-foot').length));
        w.close();
    }

    abschnitt('4. Anwenden: Nacharbeit bleibt stehen, Erfolg laedt neu');
    {   // Regelfall: Erfolg -> Neuladen nach 5 s (Positivkontrolle der Messung)
        const w = starte(2, true, { ok: true, output: 'x' });
        for (let i = 0; i < 6; i++) await gleich();
        const btn = w.document.getElementById('upd-apply-btn');
        if (!btn) { console.log('ABBRUCH: kein Anwenden-Knopf'); process.exit(2); }
        btn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 6; i++) await gleich();
        const body = w.document.getElementById('upd-body');
        if (!/update\.success/.test(body.textContent)) {
            console.log('ABBRUCH: Erfolgsmeldung erscheint nicht - Messung blind'); process.exit(2);
        }
        pruefe(w.__timer.indexOf(5000) >= 0, 'Erfolg ohne Nacharbeit: Neuladen nach 5 s geplant',
               JSON.stringify(w.__timer));
        pruefe(!/update\.nacharbeit/.test(body.textContent), '... und kein Nacharbeits-Hinweis');
        w.close();
    }
    {   // Nacharbeit: Hinweis mit Dateien, KEIN automatisches Neuladen
        const w = starte(2, true, { ok: true, output: 'x',
            nacharbeit: { dateien: ['frontend/userchat.html', 'a<b>.js'], gesichert: true, ungeloest: [] } });
        w.t = (k) => (k === 'update.nacharbeit' ? 'NACHARBEIT {dateien}' : k);
        for (let i = 0; i < 6; i++) await gleich();
        w.document.getElementById('upd-apply-btn')
            .dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 6; i++) await gleich();
        const body = w.document.getElementById('upd-body');
        pruefe(/NACHARBEIT/.test(body.textContent), 'Nacharbeit: Hinweis steht im Popup');
        pruefe(body.textContent.indexOf('frontend/userchat.html') >= 0, '... nennt die Datei');
        pruefe(!body.querySelector('b'), '... Dateiname als Text, nicht als Markup');
        pruefe(w.__timer.indexOf(5000) < 0, '... und KEIN automatisches Neuladen (Hinweis verschwaende)',
               JSON.stringify(w.__timer));
        w.close();
    }

    abschnitt('4c. Commit-Liste: je Commit ein Satz, Rest beziffert (2026-10-30)');
    {
        const liste = [
            { hash: 'aaa1111', message: 'feat: mit Satz', date: '2026-10-30',
              beschreibung: 'Admins sehen <b>jetzt</b> einen Satz.' },
            { hash: 'bbb2222', message: 'fix: ohne Satz', date: '2026-10-30', beschreibung: '' },
        ];
        const w = starte(0, true, null, { recent_commits: liste, commits_behind: 9, commits_weitere: 7 });
        w.t = (k) => (k === 'update.weitere' ? 'WEITERE {n}' : k);
        for (let i = 0; i < 6; i++) await gleich();
        const body = w.document.getElementById('upd-body');
        const zeilen = body.querySelectorAll('.upd-commit');
        if (zeilen.length !== 2) {
            console.log('ABBRUCH: Commit-Zeilen nicht gerendert (' + zeilen.length + ') - Messung blind');
            process.exit(2);
        }
        const d0 = zeilen[0].querySelector('.upd-commit-desc');
        pruefe(!!d0 && d0.textContent === 'Admins sehen <b>jetzt</b> einen Satz.',
               'Beschreibung steht unter dem Betreff, als Text (escaped)', d0 && d0.textContent);
        pruefe(!zeilen[0].querySelector('.upd-commit-desc b'), '... kein eingeschleustes Markup');
        const t0 = zeilen[0].querySelector('.upd-commit-text');
        pruefe(!!t0 && !!t0.querySelector('.upd-commit-msg') && t0.contains(d0),
               'Betreff und Beschreibung in derselben Textspalte');
        pruefe(!zeilen[1].querySelector('.upd-commit-desc'),
               'leere Beschreibung -> keine leere Zeile');
        const we = body.querySelector('.upd-commit-weitere');
        pruefe(!!we && we.textContent === 'WEITERE 7', 'Rest beziffert ("WEITERE 7")', we && we.textContent);
        pruefe(!!we && body.querySelector('.upd-commit-list').contains(we), '... am Ende der Liste');
        w.close();
    }
    {   // ohne Rest kein Hinweis
        const w = starte(3, true, null, { commits_weitere: 0 });
        for (let i = 0; i < 6; i++) await gleich();
        pruefe(!w.document.querySelector('.upd-commit-weitere'), 'ohne Rest kein "weitere"-Hinweis');
        w.close();
    }
    {
        const I18N = lies('frontend/js/i18n.js');
        const n = (I18N.match(/^\s*'update\.weitere':\s*'[^']*\{n\}[^']*',$/gm) || []).length;
        pruefe(n === 2, "'update.weitere' genau zweimal (DE+EN) mit {n}", String(n));
        for (const k of ['upd-commit-text', 'upd-commit-desc', 'upd-commit-weitere']) {
            pruefe(new RegExp('^\\.' + k + ' \\{', 'm').test(CSS), 'CSS-Regel .' + k + ' vorhanden');
        }
    }

    abschnitt('5. i18n: Nacharbeits-Text in DE und EN');
    {
        const I18N = lies('frontend/js/i18n.js');
        const n = (I18N.match(/^\s*'update\.nacharbeit':\s*'[^']*\{dateien\}[^']*',$/gm) || []).length;
        pruefe(n === 2, "'update.nacharbeit' genau zweimal (DE+EN) mit {dateien}", String(n));
    }

    abschnitt('6. Laufendes Update: roter Kreis LINKS vom Knopf, keine Sanduhr');
    {
        const w = starte(2, true, { ok: false, error: 'kaputt' });
        // Anwenden haengt, bis der Test die Antwort freigibt - sonst ist der
        // laufende Zustand schon vorbei, bevor er gemessen wird.
        let freigeben = null;
        const roh = w.fetch;
        w.fetch = (u) => (String(u).indexOf('/api/update/apply') === 0
            ? new Promise((r) => { freigeben = r; })
            : roh(u));
        for (let i = 0; i < 6; i++) await gleich();
        const btn = w.document.getElementById('upd-apply-btn');
        if (!btn) { console.log('ABBRUCH: kein Anwenden-Knopf'); process.exit(2); }
        pruefe(!w.document.querySelector('.jv-pkg-spin'), 'vor dem Klick kein Kreis (Positivkontrolle)');
        btn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 3; i++) await gleich();
        if (!freigeben) { console.log('ABBRUCH: Anwenden wurde nicht abgerufen'); process.exit(2); }
        const kreis = w.document.querySelector('.jv-pkg-spin');
        pruefe(!!kreis, 'waehrend des Updates steht ein drehender Kreis');
        pruefe(!!kreis && kreis.classList.contains('ist-rot'), '... in der roten Fassung');
        pruefe(!!kreis && kreis.nextElementSibling === btn, '... unmittelbar LINKS vom Update-Knopf');
        pruefe(btn.textContent.indexOf('⏳') < 0, '... und der Knopf traegt keine Sanduhr');
        freigeben({ ok: true, json: () => Promise.resolve({ ok: false, error: 'kaputt' }) });
        for (let i = 0; i < 6; i++) await gleich();
        pruefe(!w.document.querySelector('.jv-pkg-spin'), 'nach Fehler ist der Kreis wieder weg');
        pruefe(!!w.document.querySelector('#upd-foot > #upd-apply-btn'),
               '... und der Knopf steht wieder direkt in der Fusszeile');
        w.close();
        // Sanduhr in KEINER Sprache (DE/EN in i18n.js, FR, NL)
        for (const p of ['frontend/js/i18n.js', 'frontend/js/i18n_fr.js', 'frontend/js/i18n_nl.js']) {
            const zeilen = lies(p).split('\n').filter((z) => /['"]update\.applying['"]/.test(z));
            pruefe(zeilen.length > 0 && zeilen.every((z) => z.indexOf('⏳') < 0),
                   p + ': update.applying ohne Sanduhr', zeilen.join(' | '));
        }
        pruefe(/^\.jv-pkg-spin\.ist-rot \{[^}]*var\(--danger\)/m.test(lies('frontend/css/theme.css')),
               'theme.css: rote Fassung des Kreises aus --danger');
    }

    abschnitt('7. Frische Antwort waehrend des Updates zeichnet nichts neu (ein Klick genuegt)');
    {
        // Ablauf aus der Meldung: Popup ist vom gepufferten Stand schon gefuellt,
        // Klick auf "Update", DANACH trifft die frische Antwort von open() ein.
        // Vorher stand dann der Knopf wieder aktiv da, ohne Kreis und Hinweis.
        const w = starte(2, true, { ok: false, error: 'kaputt' });
        let freigeben = null, statusAbrufe = 0;
        const roh = w.fetch;
        w.fetch = (u) => {
            if (String(u).indexOf('/api/update/apply') === 0) return new Promise((r) => { freigeben = r; });
            if (String(u).indexOf('/api/update/status') === 0) statusAbrufe++;
            return roh(u);
        };
        for (let i = 0; i < 6; i++) await gleich();
        const d = w.document;
        const btn = d.getElementById('upd-apply-btn');
        if (!btn) { console.log('ABBRUCH: kein Anwenden-Knopf'); process.exit(2); }
        btn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 3; i++) await gleich();
        if (!freigeben) { console.log('ABBRUCH: Anwenden wurde nicht abgerufen'); process.exit(2); }
        const vorher = statusAbrufe;
        d.getElementById('version-pill').dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        for (let i = 0; i < 8; i++) await gleich();
        if (statusAbrufe <= vorher) {
            console.log('ABBRUCH: Oeffnen hat keinen frischen Status abgerufen - Messung blind'); process.exit(2);
        }
        const jetzt = d.getElementById('upd-apply-btn');
        pruefe(jetzt === btn, 'der Knopf wird waehrend des Updates nicht ersetzt');
        pruefe(!!jetzt && jetzt.disabled, '... und bleibt gesperrt');
        pruefe(!!d.querySelector('#upd-apply-zeile .jv-pkg-spin'), '... der Kreis bleibt stehen');
        pruefe(d.getElementById('upd-body').textContent.indexOf('update.in_progress') >= 0,
               '... und der Hinweis "wird eingespielt" auch');
        // Fehler gibt den Knopf frei - danach darf wieder gezeichnet werden.
        freigeben({ ok: true, json: () => Promise.resolve({ ok: false, error: 'kaputt' }) });
        for (let i = 0; i < 6; i++) await gleich();
        pruefe(!!d.getElementById('upd-apply-btn') && !d.getElementById('upd-apply-btn').disabled,
               'nach Fehler ist der Knopf wieder klickbar');
        w.close();
    }

    console.log('\n' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})();
