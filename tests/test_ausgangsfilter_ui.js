/* Waechter: Container "Verbindungen nach aussen (Ausgangsfilter)" – GEKLICKT, nicht gelesen.
 *
 * Laedt den ECHTEN Ausschnitt aus settings.html (Container #ausgangsfilter),
 * die ECHTEN icons.js, i18n.js, fernzugang.js (Code-Abfrage) und
 * ausgangsfilter.js in jsdom. Der Server ist eine fetch-Attrappe mit der
 * Antwortform von backend/broker/ausgang.py::status bzw. main.py::broker_ausgang.
 *
 * Geprueft:
 *   0. Einbindung: Skript-Tag in settings.html, onShow-Aufruf in app.js,
 *      jeder Text-Schluessel (af.*) in DE und EN vorhanden.
 *   1. Text <-> Tabelle: Kopf, Modus, Notizen (Kommentar darueber oder am
 *      Zeilenende) und unbekannte Zeilen ueberstehen Zerlegen + Zusammensetzen.
 *   2. Anzeige: Statuszeile als TEXT je Zustand, eine Zeile je Freigabe mit
 *      den Werten, Muelleimer-Symbol, Entfernen-Knopf nur bei geladenem Filter.
 *   3. Pruefen: POST mit dem BEARBEITETEN Text, ohne Code-Abfrage.
 *   4. Speichern: Rueckfrage + Code; abgelehnt/abgebrochen -> kein Aufruf;
 *      sonst POST mit Code und danach neu geladen. Sperrmodus fragt eigens.
 *   5. Leeres Feld: kein Aufruf, Meldung mit Zeilennummer AM Knopf.
 *   6. Verbindungen ohne Freigabe: "Freigeben" uebernimmt die Zeile in die
 *      Tabelle (Kleinschrift, icmp ohne Port), Kernel-Protokolle ohne Knopf.
 *   6b. Freigegebenes verschwindet aus der Liste – auch nach dem Neuladen, denn
 *      das Protokoll liefert es noch bis zu 24 h –, kommt nach dem Loeschen der
 *      Freigabe zurueck; nur abgedeckt ist, was der Regelsatz auch durchliesse.
 *   6c. Gleiches Ziel = eine Zeile mit Portliste, in beiden Tabellen.
 *   6d. Name zur Zieladresse als Tooltip: wird nach der Liste geholt (die nicht darauf
 *      wartet), ersetzt keine Knoepfe, ueberlebt Neuzeichnen; "kein Name" und
 *      "nicht abfragbar" sind zwei Texte; kein Markup aus dem DNS.
 *      Auch im Feld "Ziele" der Freigaben (je Adresse eine Zeile, Netze und "*" nicht).
 *   6e. Liste "ohne Freigabe" nach jeder Spalte sortierbar, Adressen und Ports nach
 *      Zahlenwert; der Knopf "Freigeben" trifft danach weiter seine Zeile.
 *   7. Loeschen entfernt genau die Zeile und behaelt die Eingaben der anderen;
 *      ein Sprachwechsel behaelt sie ebenfalls.
 *   7b. Warnung am Zahnrad: steht mit Anzahl da, "Warnung zuruecksetzen" mit
 *      Rueckfrage, ohne Code; danach neu geladen und Badge nachgezogen. Speichern
 *      zieht beides ebenfalls nach; nicht abrufbar ist nicht "keine Warnung".
 *   8. Laufender Vorgang mit drehendem Kreis; abgewiesener Code im Klartext.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });
const { ausschnitt } = require('./lib/seite_ausschnitt');

const FE = path.resolve(__dirname, '..', 'frontend');
const MODUL = process.env.JARVIS_AUSGANGSFILTER_PRUEFLING || path.join(FE, 'js', 'ausgangsfilter.js');
let ok = 0, fail = 0;
function check(text, bedingung, zusatz) {
    if (bedingung) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
function lies(rel) { return fs.readFileSync(path.join(FE, rel), 'utf-8'); }
const warte = (ms) => new Promise(r => setTimeout(r, ms || 0));

const KONF = '# Kopfzeile\n# zweite\n\nMODUS=protokoll\n'
    + '# DNS intern\nerlaube alle udp 53 192.0.2.53\n'
    + 'erlaube root tcp 22 *   # Git-Update\n'
    + 'erlaube jarvis tcp - 192.0.2.0/24\n';

function stand(teil) {
    return Object.assign({
        ok: true, konfiguration: true, text: KONF, gueltig: true, fehler: '', unit: 'enabled',
        stunden: 24, protokoll_lesbar: true, skript: true, geladen: true, policy: 'accept', modus: 'protokoll',
        freigaben: [{}, {}, {}],
        treffer: [
            { art: 'frei', uid: '42', benutzer: '_apt', proto: 'TCP', ziel: '198.51.100.7', port: '80', anzahl: 5, zuletzt: 1795600000 },
            { art: 'drop', uid: '', benutzer: '', proto: '2', ziel: '224.0.0.22', port: '', anzahl: 2, zuletzt: 1795600000 },
            { art: 'frei', uid: '110', benutzer: 'colord', proto: 'ICMP', ziel: '192.0.2.9', port: '', anzahl: 1, zuletzt: 1795600000 },
        ]
    }, teil || {});
}

const AUS = ausschnitt(lies('settings.html'), ['ausgangsfilter'], {});

async function seite(status, antworten) {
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
    let aktuell = status;
    const attrappe = function (url, opt) {
        const pfad = String(url).split('?')[0];
        let body = null;
        try { body = opt && opt.body ? JSON.parse(opt.body) : null; } catch (e) { /* bleibt null */ }
        aufrufe.push({ pfad, methode: (opt && opt.method) || 'GET', body });
        const antwort = pfad === '/api/broker/ausgang/status' ? aktuell
            : ((antworten && antworten[pfad]) || { ok: true, regeln: 3 });
        return Promise.resolve({ ok: true, json: () => Promise.resolve(antwort) });
    };
    w.fetch = attrappe;
    global.fetch = attrappe;
    w.__confirm = true; w.__prompt = '123456'; w.__fragen = [];
    w.confirm = (t) => { w.__fragen.push(t); return w.__confirm; };
    w.prompt = () => w.__prompt;
    w.alert = () => {};
    w.eval(lies('js/fernzugang.js'));
    w.eval(fs.readFileSync(MODUL, 'utf-8'));
    await w.Ausgangsfilter.onShow();
    await warte(5);
    return { w, aufrufe, setze: (s) => { aktuell = s; } };
}
function text(w, id) { const el = w.document.getElementById(id); return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''; }
function klick(w, id) { w.document.getElementById(id).click(); }
// Schalter "Ausgangsfilter einschalten" wie ein Benutzer umlegen (der Browser
// setzt checked selbst und feuert 'change')
function schalte(w, an) {
    const cb = w.document.getElementById('af-an');
    if (!cb) return false;
    cb.checked = an; cb.dispatchEvent(new w.Event('change'));
    return true;
}
function schalter(w) { return w.document.getElementById('af-an') || { checked: null, disabled: null }; }
function sichtbar(w, id) { const el = w.document.getElementById(id); return !!el && el.style.display !== 'none'; }
function zeilen(w) { return Array.from(w.document.querySelectorAll('#af-freigaben tr[data-af-zeile]')); }
function feld(tr, f) { return tr.querySelector('[data-f="' + f + '"]'); }
function trZeilen(w) { return Array.from(w.document.querySelectorAll('#af-treffer tbody tr')); }
// Die Namensabfrage aendert nichts und zaehlt nicht als Aktion
const NAMEN = '/api/broker/ausgang/namen';
function posts(s) { return s.aufrufe.filter(a => a.methode === 'POST' && a.pfad !== NAMEN); }

(async function () {
    console.log('── 0. Einbindung');
    const html = lies('settings.html');
    if (!AUS.fehlend || AUS.fehlend.length || html.indexOf('id="ausgangsfilter"') < 0) {
        console.log('ABBRUCH: Container #ausgangsfilter fehlt in settings.html'); process.exit(2);
    }
    check('Skript in settings.html eingebunden', /\/static\/js\/ausgangsfilter\.js\?v=\d+/.test(html));
    check('app.js ruft onShow im Reiter', /window\.Ausgangsfilter\.onShow\(\)/.test(lies('js/app.js')));
    const modulText = fs.readFileSync(MODUL, 'utf-8');
    const schluessel = new Set();
    for (const m of modulText.matchAll(/T\('(af\.[a-z_]+)'/g)) schluessel.add(m[1]);
    for (const m of html.matchAll(/data-i18n(?:-html)?="(af\.[a-z_]+)"/g)) schluessel.add(m[1]);
    let s = await seite(stand());
    const i18nText = lies('js/i18n.js');
    const fehltText = [...schluessel].filter(k => (i18nText.match(new RegExp("'" + k.replace('.', '\\.') + "'\\s*:", 'g')) || []).length < 2);
    check('Positivkontrolle: Schluessel gesammelt', schluessel.size > 30, schluessel.size);
    check('jeder af.*-Schluessel steht in DE und EN', fehltText.length === 0, fehltText.join(', '));

    console.log('\n── 1. Text <-> Tabelle');
    const R = s.w.Ausgangsfilter._rechnen;
    const z = R.zerlegen(KONF);
    check('Kopf behalten', z.kopf.join('|') === '# Kopfzeile|# zweite', JSON.stringify(z.kopf));
    check('drei Freigaben, Modus protokoll', z.zeilen.length === 3 && z.modus === 'protokoll');
    check('Notiz aus Kommentar darueber', z.zeilen[0] && z.zeilen[0].notiz === 'DNS intern', JSON.stringify(z.zeilen[0]));
    check('Notiz aus Kommentar am Zeilenende', z.zeilen[1] && z.zeilen[1].notiz === 'Git-Update', JSON.stringify(z.zeilen[1]));
    const wieder = R.zusammensetzen(z);
    const z2 = R.zerlegen(wieder);
    check('Zusammensetzen und erneut Zerlegen ergibt denselben Stand', JSON.stringify(z2) === JSON.stringify(z), wieder);
    check('Ergebnis endet mit Zeilenumbruch und nennt MODUS', /\nMODUS=protokoll\n/.test(wieder) && wieder.endsWith('\n'), wieder);
    const roh = R.zerlegen('MODUS=sperre\nverbiete alle tcp 1 *\n');
    check('unbekannte Zeile bleibt woertlich erhalten', roh.zeilen[0] && roh.zeilen[0].roh === 'verbiete alle tcp 1 *'
          && R.zusammensetzen(roh).indexOf('verbiete alle tcp 1 *') >= 0 && roh.modus === 'sperre');
    check('Vorschlag: TCP -> tcp mit Port', JSON.stringify(R.vorschlag({ proto: 'TCP', port: '80', ziel: '198.51.100.7', benutzer: '_apt' }))
          === JSON.stringify({ benutzer: '_apt', proto: 'tcp', ports: '80', ziele: '198.51.100.7', notiz: '' }));
    check('Vorschlag: ICMP ohne Port', (R.vorschlag({ proto: 'ICMP', ziel: '192.0.2.9', uid: '110' }) || {}).ports === '-');
    check('Vorschlag: ohne Benutzer -> alle', (R.vorschlag({ proto: 'UDP', port: '53', ziel: '192.0.2.53' }) || {}).benutzer === 'alle');
    check('Vorschlag: Protokoll 2 (IGMP) -> keiner', R.vorschlag({ proto: '2', ziel: '224.0.0.22' }) === null);

    console.log('\n── 2. Anzeige');
    const st = text(s.w, 'af-status');
    check('Status: Protokollmodus, Anzahl, Start', /Protokollmodus/.test(st) && /3 Freigaben/.test(st) && /Systemstart geladen/.test(st), st);
    const zs = zeilen(s.w);
    check('drei Tabellenzeilen', zs.length === 3, zs.length);
    check('Werte in den Feldern', zs.length === 3 && feld(zs[1], 'benutzer').value === 'root' && feld(zs[1], 'ports').value === '22'
          && feld(zs[2], 'ziele').value === '192.0.2.0/24' && feld(zs[2], 'ports').value === '-');
    check('Notiz im Feld', zs.length && feld(zs[0], 'notiz').value === 'DNS intern');
    check('Loeschknopf mit Muelleimer', !!s.w.document.querySelector('#af-freigaben [data-af-weg] .jv-ico-trash, #af-freigaben [data-af-weg] svg'));
    check('Modus-Auswahl steht auf protokoll', s.w.document.getElementById('af-modus').value === 'protokoll');
    check('Schalter steht im Markup (Positivkontrolle)', !!s.w.document.getElementById('af-an'));
    check('geladen: Schalter an und bedienbar', schalter(s.w).checked === true && schalter(s.w).disabled === false);
    check('geladen: "Speichern und anwenden" sichtbar', sichtbar(s.w, 'af-speichern'));
    check('kein Knopf "Filter entfernen" mehr (Aus nur ueber den Schalter)', !s.w.document.getElementById('af-entfernen'));
    s.w.close();
    for (const [teil, muster, name] of [
        [{ konfiguration: false, text: '', geladen: false }, /Nicht eingerichtet/, 'nicht eingerichtet'],
        [{ geladen: false }, /nicht geladen/, 'gespeichert, nicht geladen'],
        // Entfernt = AUS, kein Fehlerzustand (ECHT 2026-11-28)
        [{ geladen: false, unit: 'not-found' }, /^Ausgeschaltet/, 'entfernt -> ausgeschaltet'],
        [{ geladen: false, unit: 'fehlt' }, /^Ausgeschaltet/, 'entfernt (Unit fehlt) -> ausgeschaltet'],
        [{ policy: 'drop' }, /Sperrmodus/, 'Sperrmodus'],
        [{ geladen: null }, /ließ sich nicht prüfen/, 'unbekannt'],
        [{ unit: 'disabled' }, /NICHT geladen/, 'nicht beim Start'],
        [{ gueltig: false, fehler: 'Zeile 4: Port ungueltig' }, /fehlerhaft:.*Zeile 4/, 'fehlerhafte Datei'],
        [{ skript: false }, /Update einspielen/, 'ohne Skript'],
    ]) {
        s = await seite(stand(teil));
        check('Status ' + name, muster.test(text(s.w, 'af-status')), text(s.w, 'af-status'));
        if (name === 'gespeichert, nicht geladen' || name.indexOf('entfernt') === 0 || name === 'nicht eingerichtet') {
            check(name + ': Schalter aus, aber bedienbar', schalter(s.w).checked === false && schalter(s.w).disabled === false);
            check(name + ': "Speichern und anwenden" verborgen (schaltete sonst still ein)', !sichtbar(s.w, 'af-speichern'));
        }
        if (name === 'unbekannt' || name === 'ohne Skript') {
            check(name + ': Schalter nicht bedienbar', schalter(s.w).disabled === true);
        }
        s.w.close();
    }
    s = await seite(null);
    s.setze({ ok: false });
    await s.w.Ausgangsfilter.laden(); await warte(5);
    check('Status nicht abfragbar: Klartext', /ließ sich nicht abfragen/.test(text(s.w, 'af-status')), text(s.w, 'af-status'));
    s.w.close();

    console.log('\n── 3. Pruefen');
    s = await seite(stand());
    feld(zeilen(s.w)[1], 'ports').value = '22,443';
    const vorher = s.w.__fragen.length;
    klick(s.w, 'af-pruefen'); await warte(10);
    let p = posts(s);
    check('ein POST pruefen', p.length === 1 && p[0].body.aktion === 'pruefen', JSON.stringify(p));
    check('mit dem bearbeiteten Text', p.length && /erlaube root tcp 22,443 \*/.test(p[0].body.text), p.length && p[0].body.text);
    check('Notiz bleibt im Text', p.length && /# Git-Update\nerlaube root/.test(p[0].body.text));
    check('ohne Rueckfrage und ohne Code', s.w.__fragen.length === vorher && p.length && p[0].body.nachweis === undefined);
    check('Ergebnis am Knopf: gueltig, nichts gespeichert', /gültig \(3 Regeln\).*noch nichts/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    check('Bearbeitung bleibt nach Pruefen stehen', feld(zeilen(s.w)[1], 'ports').value === '22,443');
    s.w.close();

    console.log('\n── 4. Speichern');
    s = await seite(stand());
    s.w.__confirm = false;
    klick(s.w, 'af-speichern'); await warte(10);
    check('Rueckfrage abgelehnt: kein Aufruf', posts(s).length === 0);
    s.w.__confirm = true; s.w.__prompt = null;
    klick(s.w, 'af-speichern'); await warte(10);
    check('Code-Abfrage abgebrochen: kein Aufruf', posts(s).length === 0);
    s.w.__prompt = '12 34 56';
    const getVorher = s.aufrufe.filter(a => a.methode === 'GET' && /ausgang\/status/.test(a.pfad)).length;
    klick(s.w, 'af-speichern'); await warte(20);
    p = posts(s);
    check('POST speichern mit Code (nur Ziffern)', p.length === 1 && p[0].body.aktion === 'speichern' && p[0].body.nachweis === '123456', JSON.stringify(p));
    check('danach neu geladen', s.aufrufe.filter(a => a.methode === 'GET' && /ausgang\/status/.test(a.pfad)).length === getVorher + 1);
    check('Erfolg am Knopf', /Gespeichert und angewendet/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();
    s = await seite(stand());
    s.w.document.getElementById('af-modus').value = 'sperre';
    klick(s.w, 'af-speichern'); await warte(20);
    p = posts(s);
    check('Sperrmodus: eigene Rueckfrage', /Sperrmodus/.test(s.w.__fragen[s.w.__fragen.length - 1] || ''), s.w.__fragen.join(' | '));
    check('Sperrmodus im Text', p.length === 1 && /\nMODUS=sperre\n/.test(p[0].body.text));
    s.w.close();
    s = await seite(stand(), { '/api/broker/ausgang': { ok: false, grund: 'nachweis_falsch' } });
    klick(s.w, 'af-speichern'); await warte(20);
    check('abgewiesener Code: Klartext am Knopf', /Freigabe-Code ist falsch/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();
    s = await seite(stand(), { '/api/broker/ausgang': { ok: false, zurueck: true, meldung: 'nft: Fehler' } });
    klick(s.w, 'af-speichern'); await warte(20);
    check('Fehlschlag mit zurueck: sagt, dass die alten Freigaben gelten', /vorherigen Freigaben gelten weiter: nft: Fehler/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();

    console.log('\n── 4b. Schalter (wie "RDP erlauben")');
    s = await seite(stand());
    schalte(s.w, false); await warte(20);
    p = posts(s);
    check('Ausschalten: Rueckfrage, Code, kein Text', p.length === 1 && p[0].body.aktion === 'entfernen' && p[0].body.nachweis === '123456'
          && p[0].body.text === undefined && /ausschalten\?/.test(s.w.__fragen.join(' ')), JSON.stringify(p));
    s.w.close();
    s = await seite(stand());
    s.w.__confirm = false;
    schalte(s.w, false); await warte(10);
    check('Ausschalten abgelehnt: kein Aufruf, Schalter springt zurueck', posts(s).length === 0 && schalter(s.w).checked === true);
    s.w.__confirm = true; s.w.__prompt = null;
    schalte(s.w, false); await warte(10);
    check('Code abgebrochen: kein Aufruf, Schalter springt zurueck', posts(s).length === 0 && schalter(s.w).checked === true);
    s.w.close();
    s = await seite(stand({ geladen: false, unit: 'not-found' }));
    feld(zeilen(s.w)[1], 'ports').value = '22,443';
    const getVor = s.aufrufe.filter(a => a.methode === 'GET' && /ausgang\/status/.test(a.pfad)).length;
    s.setze(stand());
    schalte(s.w, true); await warte(20);
    p = posts(s);
    check('Einschalten: speichern mit den Freigaben der Tabelle und Code', p.length === 1 && p[0].body.aktion === 'speichern'
          && /erlaube root tcp 22,443 \*/.test(p[0].body.text) && p[0].body.nachweis === '123456', JSON.stringify(p));
    check('Einschalten: eigene Rueckfrage', /einschalten\?/.test(s.w.__fragen[s.w.__fragen.length - 1] || ''), s.w.__fragen.join(' | '));
    check('danach Stand des Servers: neu geladen, Schalter an', s.aufrufe.filter(a => a.methode === 'GET' && /ausgang\/status/.test(a.pfad)).length === getVor + 1
          && schalter(s.w).checked === true && sichtbar(s.w, 'af-speichern'));
    s.w.close();
    s = await seite(stand({ geladen: false, unit: 'not-found' }), { '/api/broker/ausgang': { ok: false, zurueck: true, meldung: 'nft: Fehler' } });
    feld(zeilen(s.w)[1], 'ports').value = '22,443';
    schalte(s.w, true); await warte(20);
    check('Einschalten gescheitert: Schalter springt zurueck, Meldung am Schalter',
          schalter(s.w).checked === false && schalter(s.w).disabled === false && /nft: Fehler/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    check('… und die Eingaben in der Tabelle bleiben stehen', feld(zeilen(s.w)[1], 'ports').value === '22,443');
    s.w.close();
    s = await seite(stand({ geladen: false, unit: 'not-found' }));
    feld(zeilen(s.w)[2], 'ziele').value = '';
    schalte(s.w, true); await warte(10);
    check('Einschalten mit leerem Feld: kein Aufruf, Schalter springt zurueck', posts(s).length === 0 && schalter(s.w).checked === false);
    s.w.close();

    console.log('\n── 5. Leeres Feld');
    s = await seite(stand());
    feld(zeilen(s.w)[2], 'ziele').value = '';
    klick(s.w, 'af-speichern'); await warte(10);
    check('kein Aufruf', posts(s).length === 0);
    check('Meldung mit Zeilennummer am Knopf', /Freigabe 3:/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();

    console.log('\n── 6. Verbindungen ohne Freigabe');
    s = await seite(stand());
    const tr = Array.from(s.w.document.querySelectorAll('#af-treffer tbody tr'));
    check('drei Zeilen', tr.length === 3, tr.length);
    check('Wirkung als Text', tr.length === 3 && /nur aufgezeichnet/.test(tr[0].textContent) && /verworfen/.test(tr[1].textContent));
    check('ohne Benutzer: Kernel genannt', tr.length === 3 && /ohne Benutzer \(Kernel\)/.test(tr[1].textContent));
    check('IGMP ohne Freigeben-Knopf', tr.length === 3 && !tr[1].querySelector('[data-af-frei]'));
    // Ohne Knopf (z. B. Vorschlag kaputt) ein FAIL statt eines Wurfs
    const k0 = tr.length ? tr[0].querySelector('[data-af-frei]') : null;
    check('Freigeben-Knopf bei TCP vorhanden', !!k0);
    if (k0) k0.click(); await warte(5);
    let zs2 = zeilen(s.w);
    const neu = zs2[zs2.length - 1];
    check('Freigeben: neue Tabellenzeile mit den Werten', zs2.length === 4 && feld(neu, 'benutzer').value === '_apt'
          && feld(neu, 'proto').value === 'tcp' && feld(neu, 'ports').value === '80' && feld(neu, 'ziele').value === '198.51.100.7');
    const inListe = (ip) => trZeilen(s.w).filter(z => z.textContent.indexOf(ip) >= 0);
    check('Freigeben: Eintrag verschwindet aus der Liste, die anderen bleiben',
          trZeilen(s.w).length === 2 && inListe('198.51.100.7').length === 0 && inListe('192.0.2.9').length === 1);
    check('… mit Hinweis, dass erst das Speichern wirkt', /erst nach dem Speichern/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    const k2 = inListe('192.0.2.9').length ? inListe('192.0.2.9')[0].querySelector('[data-af-frei]') : null;
    check('Freigeben-Knopf bei ICMP vorhanden', !!k2);
    if (k2) k2.click(); await warte(5);
    zs2 = zeilen(s.w);
    check('ICMP-Vorschlag: Port "-"', zs2.length === 5 && feld(zs2[4], 'proto').value === 'icmp' && feld(zs2[4], 'ports').value === '-');
    s.w.close();
    s = await seite(stand({ treffer: [] }));
    check('keine Treffer: Klartext mit Zeitraum', /letzten 24 Stunden gab es keine/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    s.w.close();
    s = await seite(stand({ protokoll_lesbar: false, treffer: [] }));
    check('Protokoll nicht lesbar: eigener Text', /ließ sich nicht lesen/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    s.w.close();

    console.log('\n── 6b. Freigegebenes bleibt weg');
    const frei = 'erlaube _apt tcp 80 198.51.100.7\n';
    s = await seite(stand());
    check('Positivkontrolle: ohne Freigabe kein Hinweis auf Ausgeblendetes', !s.w.document.querySelector('[data-af-ausgeblendet]') && trZeilen(s.w).length === 3);
    const kf = s.w.document.querySelector('#af-treffer [data-af-frei]');
    if (kf) kf.click();
    s.setze(stand({ text: KONF + frei }));
    klick(s.w, 'af-speichern'); await warte(20);
    check('nach Speichern und Neuladen: Protokoll liefert den Eintrag noch, die Liste nicht',
          posts(s).length === 1 && /erlaube _apt tcp 80 198\.51\.100\.7\n/.test(posts(s)[0].body.text)
          && trZeilen(s.w).length === 2 && !/198\.51\.100\.7/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    const wegs = s.w.document.querySelectorAll('#af-freigaben [data-af-weg]');
    if (wegs.length) wegs[wegs.length - 1].click();
    check('Freigabe geloescht: Eintrag ist wieder da', trZeilen(s.w).length === 3);
    const f0 = zeilen(s.w)[0];
    const knopfVor = s.w.document.querySelector('#af-treffer [data-af-frei]');
    feld(f0, 'notiz').value = 'x'; feld(f0, 'notiz').dispatchEvent(new s.w.Event('change', { bubbles: true }));
    check('Eingabe ohne Wirkung auf die Liste tauscht die Knoepfe nicht aus (Klick ginge verloren)',
          !!knopfVor && s.w.document.querySelector('#af-treffer [data-af-frei]') === knopfVor);
    feld(f0, 'proto').value = 'tcp'; feld(f0, 'ports').value = '-'; feld(f0, 'ziele').value = '198.51.100.0/24';
    feld(f0, 'ziele').dispatchEvent(new s.w.Event('change', { bubbles: true }));
    check('von Hand eingetragene Freigabe blendet ebenfalls aus', trZeilen(s.w).length === 2);
    await warte(5);   // eine Namensabfrage nach der Eingabe darf nicht ins geschlossene Fenster antworten
    s.w.close();
    s = await seite(stand({ treffer: stand().treffer.slice(0, 1), text: KONF + frei }));
    check('alles abgedeckt: nicht "keine Verbindung", sondern der Hinweis',
          !/gab es keine/.test(text(s.w, 'af-treffer')) && /ausgeblendet/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    s.w.close();
    const T0 = { uid: '42', benutzer: '_apt', proto: 'TCP', ziel: '198.51.100.7', port: '80' };
    const kernel = Object.assign({}, T0, { uid: '', benutzer: '' });
    for (const [regel, soll, t] of [
        ['_apt tcp 80 198.51.100.7', true], ['42 tcp 80 198.51.100.7', true], ['alle tcp 80 198.51.100.7', true],
        ['_apt tcp 22,79-81 *', true], ['_apt tcp - 198.51.100.0/24', true], ['_apt tcp 80 192.0.2.1,198.51.100.7', true],
        ['root tcp 80 198.51.100.7', false], ['_apt udp 80 198.51.100.7', false], ['_apt tcp 443 198.51.100.7', false],
        ['_apt tcp 8080,81-90 *', false], ['_apt tcp 80 198.51.101.0/24', false], ['_apt tcp 80 198.51.100.8/29', false],
        ['_apt tcp 80 198.51.100.70', false], ['_apt tcp - 198.51.100.7', false, kernel], ['alle tcp - 198.51.100.7', true, kernel],
    ]) {
        const ist = R.abgedeckt(t || T0, R.zerlegen('erlaube ' + regel).zeilen);
        check('abgedeckt' + (t ? ' (Kernel)' : '') + ': "' + regel + '" -> ' + soll, ist === soll, ist);
    }

    console.log('\n── 6c. Gleiches Ziel = eine Zeile mit Portliste');
    const tf = (teil) => Object.assign({ art: 'drop', uid: '0', benutzer: 'root', proto: 'TCP', ziel: '192.0.2.15', port: '3389', anzahl: 1, zuletzt: 1795600000 }, teil);
    const MEHR = [tf({ ziel: '192.0.2.77', anzahl: 12 }), tf({ port: '8900', anzahl: 2 }), tf({ anzahl: 11 }), tf({ port: '443', anzahl: 7, zuletzt: 1795700000 }),
        tf({ uid: '42', benutzer: '_apt' }), tf({ art: 'frei' }), tf({ proto: 'UDP' })];
    s = await seite(stand({ text: 'MODUS=sperre\nerlaube alle udp 53 192.0.2.53\n', treffer: MEHR }));
    let g = trZeilen(s.w).map(z => Array.from(z.cells).map(c => c.textContent));
    check('drei Ports eines Ziels in einer Zeile, numerisch sortiert, Anzahl summiert und danach geordnet',
          g.length === 5 && g[0][3] === '192.0.2.15' && g[0][4] === '443, 3389, 8900' && g[0][5] === '20', JSON.stringify(g));
    check('juengster Zeitpunkt der Gruppe', g.length > 0 && g[0][6] === new Date(1795700000 * 1000).toLocaleString(), g.length && g[0][6]);
    check('anderer Benutzer, andere Wirkung, anderes Protokoll, anderes Ziel bleiben getrennt', g.filter(z => z[4] === '3389').length === 4, JSON.stringify(g));
    const kg = s.w.document.querySelector('#af-treffer [data-af-frei]');
    if (kg) kg.click();
    let zg = zeilen(s.w);
    check('Freigeben uebernimmt die Portliste ohne Leerzeichen in EINE Freigabe', zg.length === 2 && feld(zg[1], 'ports').value === '443,3389,8900'
          && feld(zg[1], 'ziele').value === '192.0.2.15' && feld(zg[1], 'benutzer').value === 'root', zg.length);
    // Die Zeile "nur aufgezeichnet" desselben Benutzers und Ziels deckt dieselbe Freigabe
    check('alles davon Abgedeckte ist weg', trZeilen(s.w).length === 3, trZeilen(s.w).length);
    s.w.close();
    const DOPPELT = 'MODUS=sperre\nerlaube root tcp 8900 192.0.2.15\nerlaube root tcp 3389 192.0.2.15\nerlaube root tcp 3389 192.0.2.15\n'
        + '# Fernzugriff\nerlaube root tcp 22 192.0.2.15\nerlaube alle tcp 443 192.0.2.15\n';
    s = await seite(stand({ text: DOPPELT, freigaben: [{}, {}, {}, {}, {}], treffer: [tf({ port: '443' })] }));
    zg = zeilen(s.w);
    check('gespeicherte Freigaben: Doppelte und gleiche Ziele in einer Zeile', zg.length === 3 && feld(zg[0], 'ports').value === '3389,8900', zg.length);
    check('abweichende Notiz bleibt eigene Zeile', zg.length === 3 && feld(zg[1], 'ports').value === '22' && feld(zg[1], 'notiz').value === 'Fernzugriff');
    check('Anzahl in der Statuszeile passt zur Tabelle', /3 Freigaben/.test(text(s.w, 'af-status')), text(s.w, 'af-status'));
    s.w.close();
    const V = (a, b) => (R.zusammenfassen([a, b].map(p => ({ benutzer: 'x', proto: 'tcp', ports: p, ziele: '*', notiz: '' }))).map(r => r.ports)).join(' | ');
    check('Ports: alle schluckt einzelne', V('443', '-') === '-', V('443', '-'));
    check('Ports: Ueberlappung wird ein Bereich (nft weist sie sonst ab)', V('8000-8100', '443,8050,8090-8200') === '443,8000-8200', V('8000-8100', '443,8050,8090-8200'));
    check('Ports: Nachbarn bleiben einzeln', V('8899', '8900') === '8899,8900', V('8899', '8900'));
    check('Ports: Unlesbares bleibt stehen (das Skript meldet es)', V('443', 'abc') === '443 | abc', V('443', 'abc'));

    console.log('\n── 6d. Name zur Adresse als Tooltip');
    const BOESE = '"><img src=x>.beispiel.de';
    const ANT = { [NAMEN]: { ok: true, namen: { '198.51.100.7': 'spiegel.beispiel.de', '224.0.0.22': '', '192.0.2.9': null } } };
    const ziel = (w, ip) => w.document.querySelector('#af-treffer [data-af-ip="' + ip + '"]') || { title: '(fehlt)', className: '', textContent: '' };
    s = await seite(stand({ treffer: stand().treffer.concat([Object.assign({}, stand().treffer[0], { port: '443' })]) }), ANT);
    const anf = s.aufrufe.filter(a => a.pfad === NAMEN);
    check('eine Anfrage, jede Adresse einmal', anf.length === 1 && anf[0].methode === 'POST'
          && JSON.stringify(anf[0].body) === JSON.stringify({ ips: ['198.51.100.7', '224.0.0.22', '192.0.2.9', '192.0.2.53'] }), JSON.stringify(anf));
    check('Name steht als Tooltip an der Adresse, die Adresse bleibt stehen', ziel(s.w, '198.51.100.7').title === 'spiegel.beispiel.de'
          && ziel(s.w, '198.51.100.7').textContent === '198.51.100.7', ziel(s.w, '198.51.100.7').title);
    check('nur mit Name gekennzeichnet', /af-mit-name/.test(ziel(s.w, '198.51.100.7').className) && !/af-mit-name/.test(ziel(s.w, '224.0.0.22').className));
    check('kein Eintrag: eigener Text', /kein Name eingetragen/.test(ziel(s.w, '224.0.0.22').title), ziel(s.w, '224.0.0.22').title);
    check('nicht abfragbar: eigener Text', /ließ sich nicht abfragen/.test(ziel(s.w, '192.0.2.9').title), ziel(s.w, '192.0.2.9').title);
    const kn = trZeilen(s.w)[0] && trZeilen(s.w)[0].querySelector('[data-af-frei]');
    if (kn) kn.click();
    s.w.document.querySelector('#af-freigaben tr:last-child [data-af-weg]').click();
    check('nach dem Neuzeichnen ist der Tooltip noch da', trZeilen(s.w).length === 3 && ziel(s.w, '198.51.100.7').title === 'spiegel.beispiel.de', ziel(s.w, '198.51.100.7').title);
    await s.w.Ausgangsfilter.laden(); await warte(5);
    const anf2 = s.aufrufe.filter(a => a.pfad === NAMEN);
    check('Neu laden fragt Bekanntes nicht erneut, den Fehlschlag schon', anf2.length === 2
          && JSON.stringify(anf2[1].body.ips) === JSON.stringify(['224.0.0.22', '192.0.2.9', '192.0.2.53']), JSON.stringify(anf2));
    s.w.close();
    s = await seite(stand({ treffer: [], text: 'MODUS=protokoll\nerlaube root tcp 22 *\nerlaube jarvis tcp - 192.0.2.0/24\n' }));
    check('ohne einzelne Adressen keine Anfrage (Netz und "*" haben keinen Namen)', s.aufrufe.filter(a => a.pfad === NAMEN).length === 0);
    s.w.close();
    // Antwort kommt spaeter: Liste steht schon, die Knoepfe bleiben dieselben
    s = await seite(stand({ treffer: [] }), ANT);
    s.setze(stand());
    let los; const echt = s.w.fetch;
    s.w.fetch = global.fetch = (url, opt) => url === NAMEN ? new Promise(r => { los = () => r({ ok: true, json: () => Promise.resolve({ ok: true, namen: { '198.51.100.7': BOESE } }) }); }) : echt(url, opt);
    const fertigVor = await Promise.race([s.w.Ausgangsfilter.laden().then(() => true), warte(200).then(() => false)]);
    check('laden() wartet nicht auf die Namen', fertigVor === true && trZeilen(s.w).length === 3 && !ziel(s.w, '198.51.100.7').title);
    const vorKnopf = s.w.document.querySelector('#af-treffer [data-af-frei]');
    if (los) los(); await warte(5);
    check('spaete Namen tauschen keine Knoepfe aus', !!vorKnopf && s.w.document.querySelector('#af-treffer [data-af-frei]') === vorKnopf);
    check('Name aus dem DNS wird nie Markup', ziel(s.w, '198.51.100.7').title === BOESE && !s.w.document.querySelector('#af-treffer img'));
    s.w.close();
    s = await seite(stand({ treffer: [] }));
    s.setze(stand());
    s.w.fetch = global.fetch = (url, opt) => url === NAMEN ? Promise.reject(new Error('weg')) : echt(url, opt);
    await s.w.Ausgangsfilter.laden(); await warte(5);
    check('Abruf gescheitert: Liste steht, Tooltip sagt nicht abfragbar', trZeilen(s.w).length === 3 && /ließ sich nicht abfragen/.test(ziel(s.w, '198.51.100.7').title), ziel(s.w, '198.51.100.7').title);
    s.w.close();

    const ZIELE = 'MODUS=protokoll\nerlaube root tcp 22 192.0.2.53\nerlaube root tcp 23 192.0.2.53,192.0.2.0/24,198.51.100.9,192.0.2.60\n'
        + 'erlaube root tcp 24 *\nerlaube root tcp 25 192.0.2.60\n';
    s = await seite(stand({ treffer: [], text: ZIELE }), { [NAMEN]: { ok: true, namen: { '192.0.2.53': 'dns.beispiel.de', '198.51.100.9': 'neun.beispiel.de', '192.0.2.60': '' } } });
    const zt = (i) => (zeilen(s.w)[i] && feld(zeilen(s.w)[i], 'ziele')) || { title: '(fehlt)', className: '' };
    check('Freigabe mit einer Adresse: nur der Name', zt(0).title === 'dns.beispiel.de' && /af-mit-name/.test(zt(0).className), zt(0).title);
    check('Freigabe mit mehreren: je Adresse eine Zeile, das Netz nicht', zt(1).title.split('\n').length === 3
          && zt(1).title.indexOf('192.0.2.53: dns.beispiel.de\n198.51.100.9: neun.beispiel.de\n192.0.2.60: ') === 0, zt(1).title);
    check('Freigabe "*": kein Tooltip, keine Kennzeichnung', zt(2).title === '' && !/af-mit-name/.test(zt(2).className), zt(2).title);
    check('Freigabe ohne DNS-Eintrag: eigener Text, keine Kennzeichnung', /kein Name eingetragen/.test(zt(3).title) && !/af-mit-name/.test(zt(3).className), zt(3).title);
    const anzahlNamen = () => s.aufrufe.filter(a => a.pfad === NAMEN).length;
    klick(s.w, 'af-neu');
    check('neu gezeichnete Freigaben behalten den Tooltip', zt(0).title === 'dns.beispiel.de', zt(0).title);
    const feldAendern = async (i, f, wert) => { const e = feld(zeilen(s.w)[i], f); e.value = wert; e.dispatchEvent(new s.w.Event('change', { bubbles: true })); await warte(5); };
    await feldAendern(0, 'notiz', 'x');
    check('Eingabe ohne neue Adresse fragt nicht', anzahlNamen() === 1, anzahlNamen());
    await feldAendern(0, 'ziele', '*');
    check('Ziel geaendert: der alte Name verschwindet', zt(0).title === '' && !/af-mit-name/.test(zt(0).className), zt(0).title);
    await feldAendern(0, 'ziele', '203.0.113.5, 300.1.1.1');
    const letzte = s.aufrufe.filter(a => a.pfad === NAMEN).pop();
    check('neue Adresse von Hand: nur sie wird gefragt, Ungueltiges nicht', anzahlNamen() === 2 && !!letzte && JSON.stringify(letzte.body.ips) === '["203.0.113.5"]', JSON.stringify(letzte));
    s.w.close();
    const VIELE = Array.from({ length: 250 }, (_, i) => Object.assign({}, stand().treffer[0], { ziel: '198.51.' + (i >> 7) + '.' + (i % 128 + 1) }));
    s = await seite(stand({ treffer: VIELE, text: 'MODUS=protokoll\n' }));
    const grossen = s.aufrufe.filter(a => a.pfad === NAMEN).map(a => a.body.ips.length);
    check('mehr als 200 Adressen: auf mehrere Anfragen verteilt', JSON.stringify(grossen) === '[200,50]', JSON.stringify(grossen));
    s.w.close();

    console.log('\n── 6e. Spalten sortieren');
    const S = (ziel, teil) => Object.assign({ art: 'frei', uid: '0', benutzer: 'root', proto: 'TCP', ziel, port: '443', anzahl: 1, zuletzt: 1795600000 }, teil);
    const SORT = [
        S('192.0.2.100', { anzahl: 9, zuletzt: 1795600300, port: '8080' }),
        S('192.0.2.9', { anzahl: 5, zuletzt: 1795600900, benutzer: '_apt', uid: '42', port: '443' }),
        S('198.51.100.1', { anzahl: 30, zuletzt: 1795600100, art: 'drop', proto: 'UDP', port: '53' }),
        S('192.0.2.20', { anzahl: 2, zuletzt: 1795600500, proto: 'ICMP', port: '', benutzer: 'colord', uid: '110' }),
    ];
    s = await seite(stand({ treffer: SORT, text: 'MODUS=protokoll\n' }));
    const ziele = () => trZeilen(s.w).map(z => z.cells[3].textContent.replace(/^.*\./, '')).join(',');
    const kopf = (nach) => s.w.document.querySelector('#af-treffer [data-af-sort="' + nach + '"]');
    const richtung = (nach) => { const k = kopf(nach); return k ? k.closest('th').getAttribute('aria-sort') : '(fehlt)'; };
    const druecke = (nach) => { const k = kopf(nach); if (k) k.click(); };
    check('Vorgabe: haeufigste zuerst, am Kopf erkennbar', ziele() === '1,100,9,20' && richtung('anzahl') === 'descending' && richtung('ziel') === 'none', ziele());
    check('jede Datenspalte hat einen Sortierknopf', s.w.document.querySelectorAll('#af-treffer th button[data-af-sort]').length === 7);
    for (const [nach, erst, dann, name, start] of [
        ['ziel', '9,20,100,1', '1,100,20,9', 'Ziel nach Zahlenwert', 'ascending'],
        ['ports', '20,1,9,100', '100,9,1,20', 'Ports nach Zahlenwert', 'ascending'],
        ['zuletzt', '9,20,100,1', '1,100,20,9', 'Zuletzt, neueste zuerst', 'descending'],
        ['benutzer', '9,20,1,100', '1,100,20,9', 'Benutzer, Gleichstand nach Anzahl', 'ascending'],
        ['proto', '20,100,9,1', '1,100,9,20', 'Protokoll', 'ascending'],
        ['wirkung', '100,9,20,1', '1,100,9,20', 'Wirkung', 'ascending'],
        ['anzahl', '1,100,9,20', '20,9,100,1', 'Anzahl, groesste zuerst', 'descending'],
    ]) {
        druecke(nach);
        check(name, ziele() === erst && richtung(nach) === start, ziele() + ' ' + richtung(nach));
        druecke(nach);
        check(name + ' – umgekehrt', ziele() === dann && richtung(nach) !== start, ziele() + ' ' + richtung(nach));
    }
    check('Fokus bleibt auf dem Spaltenkopf', !!kopf('anzahl') && s.w.document.activeElement === kopf('anzahl'));
    druecke('ziel');
    await s.w.Ausgangsfilter.laden(); await warte(5);
    check('Neu laden behaelt die Sortierung', ziele() === '9,20,100,1' && richtung('ziel') === 'ascending', ziele());
    const ks = trZeilen(s.w)[0].querySelector('[data-af-frei]');
    if (ks) ks.click();
    const fs0 = zeilen(s.w)[0];
    check('Freigeben uebernimmt die sortierte Zeile, nicht die der Grundordnung', !!fs0 && feld(fs0, 'ziele').value === '192.0.2.9' && feld(fs0, 'benutzer').value === '_apt'
          && ziele() === '20,100,1', fs0 && feld(fs0, 'ziele').value);
    s.w.close();

    console.log('\n── 7. Loeschen und Sprachwechsel');
    s = await seite(stand());
    feld(zeilen(s.w)[2], 'notiz').value = 'geaendert';
    zeilen(s.w)[1].querySelector('[data-af-weg]').click(); await warte(5);
    let zs3 = zeilen(s.w);
    check('genau eine Zeile weniger, die richtige', zs3.length === 2 && feld(zs3[0], 'benutzer').value === 'alle' && feld(zs3[1], 'benutzer').value === 'jarvis');
    check('Eingabe der anderen behalten', zs3.length === 2 && feld(zs3[1], 'notiz').value === 'geaendert');
    s.w._lang = 'en';
    s.w.dispatchEvent(new s.w.Event('jarvis-lang-changed')); await warte(5);
    zs3 = zeilen(s.w);
    check('Sprachwechsel behaelt die Bearbeitung', zs3.length === 2 && feld(zs3[1], 'notiz').value === 'geaendert');
    s.w.close();

    console.log('\n── 7b. Warnung am Zahnrad');
    const UE = '/api/system/ueberwachung', AG = '/api/broker/ausgang';
    const mitW = { ok: true, eingerichtet: true, quittiert: {}, befunde: [
        { id: 'aus_drop', art: 'aus_drop', stufe: 'warnung', werte: { anzahl: 127, zuletzt: 1795600000 } },
        { id: 'aus_dienst', art: 'aus_dienst', stufe: 'alarm', werte: { anzahl: 3, zuletzt: 1795600100 } },
        { id: 'ssh', art: 'ssh_fehl', stufe: 'warnung', werte: { anzahl: 50 } }] };
    const ohneW = { ok: true, eingerichtet: true, befunde: [], quittiert: { aus_drop: { zeit: 1795600200, wer: '<b id=boese>x', anzahl: 127 } } };
    const dieW = (w) => ({ text: text(w, 'af-warnung'), zu: sichtbar(w, 'af-warnung'), knopf: sichtbar(w, 'af-warnung-weg') });
    let antw = { [UE]: mitW, [AG]: { ok: true, entfernt: 130 } };
    s = await seite(stand(), antw);
    let badge = 0;
    s.w.JarvisSettingsBtn = { aktualisiere: () => { badge++; } };
    let dw = dieW(s.w);
    check('Warnung steht mit der Summe beider Befunde da (ohne SSH), Knopf sichtbar', dw.zu && dw.knopf && /\b130 /.test(dw.text), JSON.stringify(dw));
    s.w.__confirm = false; klick(s.w, 'af-warnung-weg'); await warte(5);
    check('Rueckfrage verneint: kein Aufruf', posts(s).length === 0);
    let codeFragen = 0; s.w.prompt = () => { codeFragen++; return null; };
    s.w.__confirm = true; antw[UE] = ohneW; klick(s.w, 'af-warnung-weg'); await warte(15);
    let pw = posts(s);
    check('bestaetigt: genau ein Aufruf, richtige Aktion, keine Code-Abfrage', pw.length === 1 && pw[0].pfad === AG && pw[0].body.aktion === 'warnung_zuruecksetzen' && codeFragen === 0, JSON.stringify(pw) + codeFragen);
    dw = dieW(s.w);
    check('danach: Warnung und Knopf weg, Erfolg am Knopf, Badge nachgezogen', !dw.zu && !dw.knopf && /zurückgesetzt/.test(text(s.w, 'af-warnung-result')) && badge === 1, JSON.stringify(dw) + badge);
    check('letzte Ruecksetzung genannt, Konto als TEXT', /<b id=boese>x/.test(text(s.w, 'af-warnung-quittung')) && !s.w.document.getElementById('boese'), text(s.w, 'af-warnung-quittung'));
    s.w.close();

    antw = { [UE]: mitW, [AG]: { ok: false, meldung: 'Zustand gesperrt' } };
    s = await seite(stand(), antw);
    klick(s.w, 'af-warnung-weg'); await warte(15);
    check('Fehlschlag: Grund am Knopf, Warnung bleibt, Knopf wieder frei', /Fehlgeschlagen: Zustand gesperrt/.test(text(s.w, 'af-warnung-result')) && dieW(s.w).knopf
        && s.w.document.getElementById('af-warnung-weg').disabled === false, text(s.w, 'af-warnung-result'));
    // Speichern nimmt die Warnung serverseitig mit weg – Anzeige und Badge folgen
    badge = 0; s.w.JarvisSettingsBtn = { aktualisiere: () => { badge++; } };
    antw[AG] = { ok: true, entfernt: 130 }; antw[UE] = ohneW;
    klick(s.w, 'af-speichern'); await warte(20);
    check('Speichern: Warnung weg, Meldung nennt es, Badge nachgezogen', !dieW(s.w).knopf && /Zahnrad ist zurückgesetzt/.test(text(s.w, 'af-result')) && badge === 1, text(s.w, 'af-result') + badge);
    antw[AG] = { ok: true, entfernt: 0 };
    klick(s.w, 'af-speichern'); await warte(20);
    check('Speichern ohne Warnung behauptet keine Ruecksetzung', /Gespeichert/.test(text(s.w, 'af-result')) && !/Zahnrad/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();

    s = await seite(stand(), { [UE]: { ok: false } });
    dw = dieW(s.w);
    check('nicht abrufbar: gesagt, nicht als "keine Warnung" gezeigt, kein Knopf', dw.zu && /nicht abfragen/.test(dw.text) && !dw.knopf, JSON.stringify(dw));
    s.w.close();

    console.log('\n── 8. Laufender Vorgang');
    s = await seite(stand());
    let loese;
    const langsam = function (url, opt) {
        if (String(url).indexOf('/api/broker/ausgang/status') >= 0) return Promise.resolve({ ok: true, json: () => Promise.resolve(stand()) });
        return new Promise(r => { loese = () => r({ ok: true, json: () => Promise.resolve({ ok: true, regeln: 3 }) }); });
    };
    s.w.fetch = langsam; global.fetch = langsam;
    klick(s.w, 'af-pruefen'); await warte(5);
    check('drehender Kreis waehrend des Pruefens', !!s.w.document.querySelector('#af-result .jv-pkg-spin'));
    check('Knoepfe waehrenddessen gesperrt', s.w.document.getElementById('af-speichern').disabled === true);
    loese(); await warte(10);
    check('danach wieder frei', s.w.document.getElementById('af-speichern').disabled === false);
    s.w.close();

    fertig();
    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    process.exit(fail ? 1 : 0);
})();
