#!/usr/bin/env node
/**
 * Aufgabenfenster: Hinweis auf ein VERALTETES MANIFEST.
 *
 * Warum es diese Pruefung gibt: Aufgabenfenster, Logik und CSS liegen auf dem
 * Server und erreichen jedes installierte Add-in beim naechsten Oeffnen – das
 * MANIFEST dagegen wird von Microsoft bei einer Installation aus Datei oder URL
 * NIE aktualisiert. Das Band ist der einzige Weg, das sichtbar zu machen.
 *
 * Gepruest wird gegen die ECHTEN Dateien (taskpane.html, addin.js, i18n.js) –
 * ein Test, der sein Markup selbst baut, prueft nur seine eigene Annahme.
 *
 * DIE KERNREGEL, die hier festgeschrieben wird: NICHTS BEHAUPTEN, WAS WIR NICHT
 * WISSEN. Ohne `mv` und ohne Outlook-Kontext ist es ein Browseraufruf, und dann
 * darf kein Band erscheinen.
 *
 *   node tests/test_addin_update_ui.js
 */

// Abbruchnetz aus EINER Quelle: ein Absturz endet mit Exit 2 statt mit
// Exit 1. Am 2026-10-05 lag diese Datei stumm brach, weil ein TypeError
// wie ein Befund aussah. Begruendung in tests/lib/bilanz.js.
require('./lib/bilanz')();

const fs = require('fs');
const path = require('path');

let ok = 0, fail = 0;
const pruefe = (b, t, d) => {
    if (b) { ok++; console.log('  ✓ ' + t); }
    else { fail++; console.log('  ✗ ' + t + (d ? ' – ' + d : '')); }
};
const abschnitt = (t) => console.log('\n=== ' + t + ' ===');

const ROOT = path.resolve(__dirname, '..');
let JSDOM;
JSDOM = require('./lib/jsdom_laden')().JSDOM;
const sitzungLaden = require('./lib/sitzung_laden');

const HTML = fs.readFileSync(path.join(ROOT, 'frontend/addin/taskpane.html'), 'utf8');
const ADDINJS = fs.readFileSync(path.join(ROOT, 'frontend/addin/addin.js'), 'utf8');
const I18N = fs.readFileSync(path.join(ROOT, 'frontend/js/i18n.js'), 'utf8');
// Sitzungstoken: seit 8d082990 liegt die Schluesselkette an EINER Stelle
// (`window.JarvisSitzung`), und addin.js ruft `tokenSchluessel()` schon beim
// Laden. Das ECHTE Modul, keine Attrappe - es hat keine Abhaengigkeiten, baut
// kein DOM und liest nur localStorage; eine handgebaute `{ token: ... }`
// haette genau den Aufruf nicht, an dem die Datei haengt.
const SITZUNG = fs.readFileSync(path.join(ROOT, 'frontend/js/sitzung.js'), 'utf8');
const ADDINPY = fs.readFileSync(path.join(ROOT, 'backend/addin.py'), 'utf8');
const MAIN = fs.readFileSync(path.join(ROOT, 'backend/main.py'), 'utf8');
const DOKU = fs.readFileSync(path.join(ROOT, 'docs/outlook-addin.md'), 'utf8');

/* Kommentare entfernen, bevor der Waechter im Quelltext sucht. Ein Waechter,
   der seine eigene Begruendung liest, prueft nichts – im Projekt schon
   fuenfmal passiert. */
/* ⚠ ZWEI SPRACHEN BRAUCHEN ZWEI FILTER – gemessen am 2026-10-05.
   Die alte gemeinsame Fassung wandte das JS-Blockkommentar-Muster
   `/* … *` + `/` auch auf PYTHON an. Dort ist das kein Kommentar: in
   `backend/main.py` fand das Muster genau EINEN Treffer und verschluckte damit
   596.313 von 1.185.940 Zeichen – 50,3 % der Datei, darunter die Zeile
   `@app.get("/api/addin/version")`. Die Pruefung „Versions-Endpunkt
   registriert" war deshalb BLIND und meldete einen Fehler, den es nicht gibt:
   der Endpunkt steht unveraendert in main.py (Zeile 11361). Sichtbar wurde das
   erst, als der Waechter nach der sitzung.js-Reparatur ueberhaupt wieder lief –
   vorher starb er vor diesem Abschnitt.
   Ersetzt wird je Kommentar durch GLEICH VIELE Leerzeichen (Zeilenumbrueche
   bleiben): ein Filter, der Bereiche zu einem einzelnen Zeichen zusammenzieht,
   zerlegt mehrteilige Ausdruecke und verschiebt jede Zeilennummer (Register). */
const _leer = (t) => String(t).replace(/[^\n]/g, ' ');

function nurCodeJs(s) {
    return String(s).replace(/\/\*[\s\S]*?\*\//g, _leer)
        .replace(/^[ \t]*\/\/.*$/gm, _leer);
}

function nurCodePy(s) {
    return String(s).replace(/^[ \t]*#.*$/gm, _leer);
}

/** Der Rumpf der Funktion, die bei `von` beginnt – von der ersten `{` bis zu
 *  ihrer passenden `}`, ueber Klammerzaehlung. Ersetzt jedes feste Fenster:
 *  ein `slice(i, i + N)` greift bei zu grossem N in die NACHBARFUNKTION
 *  (falsch gruen) und schneidet bei zu kleinem mitten im Treffer ab (falsch
 *  rot – am 2026-10-05 genau so passiert). Ohne passende Klammer kommt der
 *  REST zurueck, nicht ein leerer String: „nicht gefunden" wuerde sonst wie
 *  „Eigenschaft fehlt" aussehen. */
function block(s, von) {
    const auf = s.indexOf('{', von);
    if (auf < 0) return s.slice(von);
    let tiefe = 0;
    for (let i = auf; i < s.length; i++) {
        if (s[i] === '{') tiefe++;
        else if (s[i] === '}' && --tiefe === 0) return s.slice(von, i + 1);
    }
    return s.slice(von);
}

/* ── Umgebung ────────────────────────────────────────────────────────────
   `office`: null   = office.js kommt nie (echte 4-Sekunden-Grenze)
             'leer' = office.js da, aber kein mailbox-Kontext  → _officeDa false
             'box'  = mailbox erreichbar                       → _officeDa true
   Die Variante 'leer' gibt es, damit der Fall "kein Outlook-Kontext" ohne die
   4 Sekunden Wartezeit pruefbar bleibt – fuer die Weiche ist sie gleichwertig. */
function baue(opt) {
    opt = opt || {};
    const url = 'https://x/addin/taskpane.html' + (opt.mv === undefined ? ''
        : ('?mv=' + encodeURIComponent(opt.mv)));
    const dom = new JSDOM(HTML, { url: url, runScripts: 'outside-only' });
    const w = dom.window;
    const rufe = [];
    if (opt.token) w.localStorage.setItem('jarvis_token', 'T');
    // sitzung.js VOR den Seiten-Modulen – im Browser ist sie das erste Skript.
    // addin.js liest den Token ueber window.JarvisSitzung; ohne das Modul wirft
    // der erste Abruf, und der Lauf endet ohne Bilanzzeile (siehe lib-Kopf).
    sitzungLaden(w);

    // FETCH VOR DEM eval: addin.js laeuft sofort los und ruft fetch. Ist es
    // noch undefined, bricht die Funktion ab, bevor irgendetwas passiert –
    // und man sucht den Fehler im Umbau (Lehre aus test_audit_ctx_ui.js).
    w.fetch = (u, o) => {
        o = o || {};
        rufe.push({ url: String(u), kopf: o.headers || {}, methode: o.method || 'GET' });
        const pfad = String(u).split('?')[0];
        const gib = (d, st) => Promise.resolve({
            ok: (st || 200) < 400, status: st || 200,
            json: () => Promise.resolve(d)
        });
        if (pfad === '/api/addin/version') {
            if (opt.verFehler === 'netz') return Promise.reject(new Error('offline'));
            if (opt.verFehler === 'http') return gib({}, 500);
            if (opt.verFehler === 'leer') return gib({ ok: true, version: '' });
            return gib({ ok: true, version: opt.server || '1.2.0.0' });
        }
        if (pfad === '/api/me') {
            return gib({ username: 'm.mustermann', is_admin: false,
                         permissions: { email: true } });
        }
        if (pfad === '/api/email/status') {
            return gib({ ok: true, konto: { vorhanden: false }, bereiche: [],
                         server: {}, regeln: 0, grenzen: {} });
        }
        if (pfad === '/api/email/rules') return gib({ ok: true, regeln: [], bereiche: [] });
        if (pfad === '/api/email/log') return gib({ ok: true, eintraege: [] });
        return gib({ ok: true });
    };
    if (opt.office === 'box' || opt.office === 'leer') {
        w.Office = {
            onReady: (cb) => cb({}),
            context: opt.office === 'box' ? { mailbox: {} } : undefined
        };
    }
    w.eval(SITZUNG);   // vor allen Modulen - wie das erste <script> der Seite
    /* ⚠ DAS ECHTE icons.js, keine Attrappe - und VOR dem Modul, wie das
     * fruehe <script> jeder Seite. Register 2026-10-06: fuenf Pruefstaende
     * stellten `JarvisIcons = { trash: ... }` von Hand; als `pencil()`
     * dazukam, brachen alle fuenf auf einmal, drei OHNE Bilanzzeile. Hier
     * fehlte es GANZ - gemeldet von tests/test_prolog_vollstaendig.js
     * (17 Referenzen in einem Fenster ohne JarvisIcons). */
    w.eval(fs.readFileSync(path.join(ROOT, 'frontend/js/icons.js'), 'utf8'));
    w.eval(I18N);
    w.eval(ADDINJS);
    return { dom, w, rufe, band: () => w.document.getElementById('ad-upd') };
}
const warte = (ms) => new Promise(r => setTimeout(r, ms));
const sichtbar = (b) => !!b && !b.classList.contains('hidden');

(async function () {

abschnitt('0. Stil-Pulldown: die automatische Wahl wird ECHT ausgefuehrt');
{
    // Die Funktion wird aus der echten Datei geschnitten und ausgefuehrt –
    // eine Quelltext-Suche wuerde nur bestaetigen, dass die Zeile dasteht.
    const dom0 = new JSDOM('', { runScripts: 'outside-only' });
    const w0 = dom0.window;
    const von = ADDINJS.indexOf('function stilOptionen(');
    const src = ADDINJS.slice(von, von + ADDINJS.slice(von).indexOf('\n    }') + 6);
    const opt = (stile, gewaehlt) => {
        w0.eval('var _stile = ' + JSON.stringify(stile) + ';' +
                'function esc(s){return String(s==null?"":s);}' +
                'function T(k,f){return f;}' + src);
        return w0.eval('stilOptionen(' + JSON.stringify(gewaehlt || '') + ')');
    };
    const zwei = [{ id: 'a', name: 'Foermlich', standard: true },
                  { id: 'b', name: 'Locker', standard: false }];
    // KEINE Bedingungen: der Eintrag steht in jedem Stil-Pulldown, unabhaengig
    // von der Anzahl der Stile und unabhaengig davon, wer ihn zeichnet
    // (Antwort-Vorschau wie Regel-Formular).
    pruefe(/value="auto"/.test(opt(zwei, '')), 'der Eintrag "auto" ist da');
    pruefe(/value="auto"/.test(opt([zwei[0]], '')), 'auch bei nur EINEM Stil');
    pruefe(/value="auto"/.test(opt([], '')), 'auch ohne hinterlegte Stile');
    pruefe(/value="auto"[^>]*selected/.test(opt(zwei, 'auto')),
        'eine getroffene Auto-Wahl bleibt beim Neuzeichnen ausgewaehlt');
    pruefe(!/selected/.test(opt(zwei, 'auto').split('value="auto"')[0]),
        'dann ist NICHT zusaetzlich der Standard vorgewaehlt');
    const h = opt(zwei, '');
    pruefe(h.indexOf('value="auto"') > h.indexOf('Foermlich') &&
           h.indexOf('value="auto"') < h.indexOf('Locker'),
        'der Eintrag steht direkt hinter dem Standard, vor den uebrigen Stilen');
    pruefe(!/mitAuto/.test(ADDINJS), 'keine Bedingung mehr im Quelltext');
    w0.close();
}

abschnitt('1. Markup und CSS');
pruefe(/id="ad-upd"[^>]*class="ad-upd hidden"/.test(HTML),
    'Band liegt im Markup und startet verborgen');
pruefe(HTML.indexOf('id="ad-upd"') < HTML.indexOf('id="ad-login"'),
    'Band steht VOR beiden Zustaenden – ein Element fuer Anmeldung und Anwendung');
pruefe((HTML.match(/id="ad-upd"/g) || []).length === 1,
    'genau EIN Band (zwei waeren zwei Zustaende)');
pruefe(/\.ad-upd\s*\{[^}]*background:\s*var\(--bg-secondary\)/.test(HTML),
    'Flaeche ist DECKEND – das Band liegt ueber dem klebenden Kopf');
pruefe(/\.ad-upd a\.ad-btn\s*\{[^}]*text-decoration:\s*none/.test(HTML),
    'der Download-Link ist nicht unterstrichen (a mit Knopf-Klasse)');
pruefe(!/\.ad-upd\s*\{[^}]*var\(--danger\)/.test(HTML),
    'Akzent statt --danger: ein altes Manifest ist kein Fehler');

abschnitt('2. Belegt veraltet: mv kleiner als der Server');
{
    const u = baue({ mv: '1.1.0.0', server: '1.2.0.0', office: 'box', token: true });
    await warte(60);
    const b = u.band();
    pruefe(sichtbar(b), 'Band erscheint');
    pruefe(/1\.1\.0\.0/.test(b.textContent) && /1\.2\.0\.0/.test(b.textContent),
        'nennt BEIDE Versionen', b.textContent);
    pruefe(!/\{alt\}|\{neu\}/.test(b.textContent),
        'kein Platzhalter uebrig (global ersetzt)');
    const a = b.querySelector('a');
    pruefe(!!a && a.getAttribute('href') === '/addin/manifest.xml',
        'Download-Link zeigt auf das Manifest');
    pruefe(!!a && a.getAttribute('target') === '_blank'
        && /noopener/.test(a.getAttribute('rel') || ''),
        'oeffnet im Systembrowser, mit noopener');
    pruefe(/funktioniert alles weiter/i.test(b.textContent),
        'sagt ausdruecklich, dass alles weiterlaeuft');
    const ruf = u.rufe.filter(r => r.url.split('?')[0] === '/api/addin/version');
    pruefe(ruf.length === 1, 'genau EIN Abruf der Serverversion');
    pruefe(!ruf[0].kopf.Authorization,
        'ohne Authorization-Kopf – der Hinweis gilt auch vor der Anmeldung');
    u.w.close();
}

abschnitt('3. Kein Anlass: gleich, neuer, oder Server antwortet nicht');
for (const f of [
    { t: 'gleiche Version', o: { mv: '1.2.0.0', server: '1.2.0.0', office: 'box' } },
    { t: 'installiert ist NEUER', o: { mv: '1.3.0.0', server: '1.2.0.0', office: 'box' } },
    { t: 'HTTP-Fehler', o: { mv: '1.0.0.0', verFehler: 'http', office: 'box' } },
    { t: 'Netzfehler', o: { mv: '1.0.0.0', verFehler: 'netz', office: 'box' } },
    { t: 'Antwort ohne Version', o: { mv: '1.0.0.0', verFehler: 'leer', office: 'box' } }
]) {
    const u = baue(Object.assign({ token: true }, f.o));
    await warte(60);
    pruefe(!sichtbar(u.band()), 'kein Band: ' + f.t);
    u.w.close();
}

abschnitt('4. Numerischer Vergleich (ein String-Vergleich liegt hier falsch)');
{
    const u = baue({ mv: '1.9.0.0', server: '1.10.0.0', office: 'box', token: true });
    await warte(60);
    pruefe(sichtbar(u.band()), '1.9.0.0 gilt als kleiner als 1.10.0.0');
    u.w.close();
}
{
    const u = baue({ mv: '1.10.0.0', server: '1.9.0.0', office: 'box', token: true });
    await warte(60);
    pruefe(!sichtbar(u.band()), '1.10.0.0 gilt NICHT als kleiner als 1.9.0.0');
    u.w.close();
}
{
    // Kurzform gegen Langform: 1.2 und 1.2.0.0 sind dieselbe Fassung.
    const u = baue({ mv: '1.2', server: '1.2.0.0', office: 'box', token: true });
    await warte(60);
    pruefe(!sichtbar(u.band()), '1.2 und 1.2.0.0 gelten als gleich');
    u.w.close();
}

abschnitt('5. Ohne mv – die Aussage haengt am Outlook-Kontext');
{
    const u = baue({ server: '1.2.0.0', office: 'box', token: true });
    await warte(60);
    const b = u.band();
    pruefe(sichtbar(b), 'in Outlook: Band erscheint (Manifest ist aelter als die Pruefung)');
    pruefe(/meldet ihre Version nicht/i.test(b.textContent),
        'und behauptet KEINE installierte Versionsnummer', b.textContent);
    pruefe(/1\.2\.0\.0/.test(b.textContent), 'nennt die Serverversion');
    pruefe(!/\{neu\}/.test(b.textContent), 'kein Platzhalter uebrig');
    u.w.close();
}
{
    const u = baue({ server: '1.2.0.0', office: 'leer', token: true });
    await warte(60);
    pruefe(!sichtbar(u.band()),
        'ohne Outlook-Kontext: KEIN Band – das ist ein Browseraufruf');
    pruefe(u.rufe.filter(r => r.url.indexOf('/api/addin/version') === 0).length === 0,
        'und der Server wird dafuer gar nicht gefragt');
    u.w.close();
}
{
    // Der echte Fall "office.js kommt nie" – mit der vollen Zeitgrenze.
    const u = baue({ server: '1.2.0.0', token: true });
    await warte(4400);
    pruefe(!sichtbar(u.band()), 'office.js unerreichbar und kein mv: kein Band');
    u.w.close();
}

abschnitt('6. mv ist Fremdeingabe');
{
    const u = baue({ mv: '<img src=x onerror=alert(1)>', server: '1.2.0.0',
                     office: 'box', token: true });
    await warte(60);
    const b = u.band();
    pruefe(sichtbar(b), 'Muellwert wird als "unbekannt" behandelt, nicht als Version');
    pruefe(!b.querySelector('img'), 'keine Nutzlast im DOM');
    // Geprueft wird die EIGENSCHAFT (kein Ereignis-Attribut im Band), nicht ein
    // Teilstring: escapter Text darf das Wort ruhig enthalten, gefaehrlich ist
    // nur ein echtes Attribut (Lehre aus den Marken-Waechtern).
    const attr = Array.prototype.some.call(b.querySelectorAll('*'),
        el => Array.prototype.some.call(el.attributes, a => /^on/i.test(a.name)));
    pruefe(!attr, 'kein Ereignis-Attribut im Band');
    pruefe(/meldet ihre Version nicht/i.test(b.textContent),
        'Text ist der ehrliche "unbekannt"-Fall');
    u.w.close();
}
{
    const u = baue({ mv: '1.1.0.0-beta', server: '1.2.0.0', office: 'leer', token: true });
    await warte(60);
    pruefe(!sichtbar(u.band()),
        'Wert mit falscher Form gilt nicht als mv (hier ohne Outlook: kein Band)');
    u.w.close();
}

abschnitt('7. Band gilt auch VOR der Anmeldung');
{
    const u = baue({ mv: '1.1.0.0', server: '1.2.0.0', office: 'box' });   // kein Token
    await warte(120);
    const w = u.w;
    pruefe(!w.document.getElementById('ad-login').classList.contains('hidden'),
        'Anmeldebildschirm steht (kein Token)');
    pruefe(sichtbar(u.band()), 'und das Band steht trotzdem da');
    u.w.close();
}

abschnitt('8. Sprachwechsel uebersetzt das Band ohne zweiten Abruf');
{
    const u = baue({ mv: '1.1.0.0', server: '1.2.0.0', office: 'box', token: true });
    await warte(120);
    const w = u.w;
    const vorher = u.band().textContent;
    const knopf = w.document.getElementById('ad-lang');
    pruefe(!!knopf, 'Sprachknopf vorhanden');
    knopf.click();
    await warte(120);
    const nachher = u.band().textContent;
    pruefe(/newer version|Installed is/i.test(nachher),
        'Band ist englisch', nachher);
    pruefe(nachher !== vorher, 'Text hat sich geaendert');
    pruefe(!/\{alt\}|\{neu\}/.test(nachher), 'auch englisch kein Platzhalter uebrig');
    pruefe(u.rufe.filter(r => r.url.split('?')[0] === '/api/addin/version').length === 1,
        'die Serverversion wurde NICHT erneut abgerufen');
    u.w.close();
}

abschnitt('9. i18n: alle Schluessel in DE und EN');
{
    const keys = ['addin.upd_head', 'addin.upd_text', 'addin.upd_unknown',
                  'addin.upd_how', 'addin.upd_get'];
    keys.forEach(k => {
        pruefe((I18N.match(new RegExp("'" + k.replace('.', '\\.') + "'", 'g')) || []).length === 2,
            k + ' genau zweimal (DE + EN)');
    });
    pruefe(/'addin\.upd_text':\s*'[^']*\{alt\}[^']*\{neu\}/.test(I18N),
        'DE-Text traegt beide Platzhalter');
    // Wer den Text spaeter mit zwei gleichen Platzhaltern versieht, braucht eine
    // globale Ersetzung – die ist hier schon eingebaut, aber der Grund gehoert
    // festgehalten (Lehre aus sessions.hint).
    pruefe(nurCodeJs(ADDINJS).indexOf(".replace(/\\{neu\\}/g,") !== -1,
        'ersetzt {neu} GLOBAL, nicht nur das erste Vorkommen');
    pruefe(nurCodeJs(ADDINJS).indexOf(".replace(/\\{alt\\}/g,") !== -1,
        'ersetzt {alt} GLOBAL');
}

abschnitt('10. Verdrahtung Server-Seite');
{
    const py = nurCodePy(ADDINPY);
    // Formel statt fester Zahl: "erhoeht" heisst groesser als die letzte
    // ausgerollte Fassung 1.2.0.0, segmentweise numerisch.
    const mv = /ADDIN_VERSION\s*=\s*"(\d+(?:\.\d+){3})"/.exec(py);
    const num = function (v) { return v.split('.').map(Number); };
    const groesser = function (a, b) {
        for (let i = 0; i < 4; i++) { if (a[i] !== b[i]) return a[i] > b[i]; }
        return false;
    };
    pruefe(!!mv && groesser(num(mv[1]), [1, 2, 0, 0]),
        'ADDIN_VERSION wurde erhoeht (das Manifest hat sich geaendert)');
    const flach = py.replace(/\n/g, ' ');
    pruefe(/version = manifest_version\(\)\s+tp = "%s\/addin\/taskpane\.html\?mv=%s" % \(basis, version\)/.test(flach),
        'die Taskpane-URL traegt die Manifest-Version');
    const mn = nurCodePy(MAIN);
    pruefe(mn.indexOf('@app.get("/api/addin/version")') !== -1,
        'Versions-Endpunkt registriert');
    const ep = MAIN.split('@app.get("/api/addin/version")')[1] || '';
    const rumpf = ep.split('@app.')[0];
    pruefe(/async def addin_version\(\s*\)/.test(rumpf),
        'ohne Auth-Dependency – der Hinweis gilt vor der Anmeldung');
    pruefe(/no-store/.test(rumpf),
        'no-store: sonst beantwortet der Cache die Frage von gestern');
    pruefe(/addin\.manifest_version\(\)/.test(rumpf),
        'liefert genau die Manifest-Version (je nach Schalter)');
}

abschnitt('11. Doku behauptet nicht mehr das Alte');
{
    pruefe(!/an den Aufgabenfenster-Dateien etwas\s*\n?#?\s*aendert, das ein installiertes/
        .test(ADDINPY), 'der irrefuehrende Kommentar an ADDIN_VERSION ist weg');
    pruefe(/Was sich von selbst aktualisiert/.test(DOKU),
        'Doku trennt "aktualisiert sich" von "muss verteilt werden"');
    pruefe(/Update-App/.test(DOKU),
        'nennt den Grund: es gibt kein Update-App');
    pruefe(/taskpane\.html\?mv=/.test(DOKU),
        'beschreibt den mv-Parameter');
}

abschnitt('X. Bestaetigung ohne window.confirm');
{
    // GEMELDET 2026-08-19: "Regel loeschen" loeschte nichts. In Office-
    // Aufgabenfenstern ist `confirm()` je nach Host unterdrueckt - es liefert
    // keinen Wert, und `if (!confirm(...)) return;` bricht wortlos ab.
    const code = nurCodeJs(ADDINJS);
    pruefe(!/window\.confirm\s*\(/.test(code), 'KEIN window.confirm mehr im Code');
    pruefe(!/[^.\w]alert\s*\(/.test(code) && !/window\.prompt/.test(code),
        'auch kein alert/prompt (im Aufgabenfenster ebenso unzuverlaessig)');
    pruefe(/function frage\(/.test(code), 'es gibt einen eigenen Dialog `frage`');
    pruefe(code.indexOf('askBinden()') >= 0 &&
           code.indexOf('askBinden()') < code.indexOf('function askBinden'),
        'askBinden wird beim Start gerufen, nicht nur definiert');
    // Paare EXPLIZIT, nicht ueber eine Namenskonvention: der erste Anlauf
    // prueste 'starteLauf' – so heisst keine Funktion (sie heisst
    // `verarbeiteNachricht`), und die zweite Haelfte war zufaellig gruen.
    [['loescheRegel', 'loescheRegelJetzt'],
     ['loescheStil', 'loescheStilJetzt'],
     ['loescheKonto', 'loescheKontoJetzt'],
     ['verarbeiteNachricht', 'starteLaufJetzt']].forEach(function (paar) {
        const i = code.indexOf('function ' + paar[0] + '(');
        pruefe(i >= 0, paar[0] + ': Funktion existiert');
        // ⚠ DER EIGENE RUMPF, KEIN FESTES FENSTER. Hier stand `slice(i, i+600)`,
        // und am 2026-10-05 ist genau diese Zeitbombe hochgegangen: nachdem der
        // Kommentarfilter laengentreu wurde, lag `then(function (ja)` bei
        // Abstand 597 – der Treffer BEGINNT also im Fenster und endet bei 615
        // ausserhalb. Gemeldet wurde „ausgefuehrt wird erst nach der Antwort",
        // obwohl der Code unveraendert richtig ist. Drei Zeichen.
        const rumpf = i >= 0 ? block(code, i) : '';
        pruefe(/frage\(/.test(rumpf),
            paar[0] + ': Rueckfrage laeuft ueber den eigenen Dialog');
        pruefe(code.indexOf('function ' + paar[1] + '(') > 0,
            paar[0] + ': ausfuehrender Teil ' + paar[1] + ' abgetrennt');
        pruefe(code.indexOf(paar[1] + '(') > 0 &&
               /then\(function \(ja\)/.test(rumpf),
            paar[0] + ': ausgefuehrt wird erst nach der Antwort');
    });
    // KEIN unaufgeloester Platzhalter im Dialogtext. Der Text
    // `mail.rule_del_confirm` lautet 'Regel „%s" wirklich löschen?' – im Add-in
    // stand er ohne `.replace`, und im Dialog erschien woertlich „%s".
    // Aufgefallen erst, als der Dialog ueberhaupt sichtbar wurde.
    const _iDel = code.indexOf('function loescheRegel(');
    const _blk = code.slice(_iDel, _iDel + 600);
    pruefe(/rule_del_confirm/.test(_blk) && /\.replace\('%s'/.test(_blk),
        'der Platzhalter %s wird durch den Regelnamen ersetzt');
    ['mail.rule_del_confirm', 'mail.style_del_confirm', 'mail.acct_del_confirm']
        .forEach(function (k) {
            const m = new RegExp("'" + k + "':\\s*'([^']*)'").exec(I18N);
            if (m && /%s/.test(m[1])) {
                const i2 = code.indexOf(k);
                pruefe(i2 > 0 && /\.replace\('%s'/.test(code.slice(i2, i2 + 300)),
                    k + ' traegt %s -> wird im Add-in ersetzt');
            }
        });
    pruefe(/id="ad-ask"/.test(HTML), 'Markup fuer den Dialog vorhanden');
    pruefe(/\.ad-ask\s*\{[^}]*position:\s*fixed/.test(HTML), 'liegt ueber der Seite');
    pruefe(/\.ad-ask-box\s*\{[^}]*background:\s*var\(--bg-secondary\)/.test(HTML),
        'DECKENDE Flaeche - er liegt ueber Karteninhalt');
    pruefe(/role="alertdialog"/.test(HTML) && /aria-modal="true"/.test(HTML),
        'als Dialog ausgewiesen');
    pruefe(/id="ad-ask"[^>]*class="ad-ask hidden"/.test(HTML), 'startet verborgen');
    for (const k of ['addin.ask_yes', 'addin.ask_no']) {
        pruefe((I18N.match(new RegExp("'" + k + "'", 'g')) || []).length === 2,
            'i18n ' + k + ' in DE UND EN');
    }
    // Der Dialog muss VOR den Zustaenden liegen - er gilt auch vor der Anmeldung.
    pruefe(HTML.indexOf('id="ad-ask"') < HTML.indexOf('id="ad-login"'),
        'steht im Markup vor Anmeldung und Anwendung');
}

{
    // Im echten DOM: verborgen beim Start, Knoepfe vorhanden und beschriftet.
    const u = baue({ token: true, office: 'box' });
    await warte(60);
    const d = u.w.document;
    const box = d.getElementById('ad-ask');
    pruefe(!!box && box.classList.contains('hidden'), 'im DOM verborgen');
    const ja = d.getElementById('ad-ask-yes'), nein = d.getElementById('ad-ask-no');
    pruefe(!!ja && !!nein, 'beide Knoepfe da');
    // Defensiv: fehlt der Knopf, waere `.textContent` ein TypeError - der Test
    // wuerde ABBRECHEN statt fehlzuschlagen, und ein Abbruch ist von einem
    // bestandenen Lauf nicht zu unterscheiden (drittes Mal in dieser Sitzung).
    pruefe(!!nein && (nein.textContent || '').length > 0,
        'Abbrechen ist beschriftet (i18n-Rueckfall im Markup)');
    u.w.close();
}

console.log('\n' + (fail ? '✗ ' : '✓ ') + ok + ' bestanden, ' + fail + ' fehlgeschlagen');
process.exit(fail ? 1 : 0);
})();
