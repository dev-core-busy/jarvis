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
 *   6f. DNS-Namen: der GEFRAGTE Name steht sichtbar am Ziel, "Freigeben" bietet Name,
 *      Muster darueber und Adresse; abgedeckt ist nur, was der Filter auch oeffnet
 *      (gefragter Name, nie der aus der Rueckwaertsaufloesung). Unter dem Feld steht, was
 *      ein Name gerade oeffnet. Benutzermuster ebenso.
 *   6g. Freigaben nach jeder Spalte sortierbar, ohne die Datei umzuordnen; Eingeben und
 *      Loeschen treffen in der sortierten Ansicht die richtige Zeile.
 *   6h. Blockiert (seit 2026-12-06): "blockiere"-Zeilen stehen in einer eigenen
 *      Tabelle und ueberstehen Zerlegen + Zusammensetzen; was eine Blockade abdeckt,
 *      faellt aus der Liste; "Blockieren" uebernimmt einen Eintrag dorthin, Loeschen
 *      holt ihn zurueck; Speichern im Protokollmodus sagt in der Rueckfrage, dass
 *      verworfen wird; Statuszeile nennt die Blockaden; leeres Feld mit eigener Nummer.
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
    check('kein Eintrag: eigener Text', /kein bestätigter Name eingetragen/.test(ziel(s.w, '224.0.0.22').title), ziel(s.w, '224.0.0.22').title);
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
    check('Freigabe ohne DNS-Eintrag: eigener Text, keine Kennzeichnung', /kein bestätigter Name eingetragen/.test(zt(3).title) && !/af-mit-name/.test(zt(3).className), zt(3).title);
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

    console.log('\n── 6f. DNS-Namen');
    for (const [muster, name, soll] of [
        ['api.beispiel.de', 'api.beispiel.de', true], ['api.beispiel.de', 'apixbeispiel.de', false], ['*.beispiel.de', 'a.beispiel.de', true], ['*.beispiel.de', 'a.b.beispiel.de', false], ['*.azure.com', 'vm.westeurope.cloudapp.azure.com', false],
        ['*.beispiel.de', 'beispiel.de', false], ['*.beispiel.de', 'a.beispiel.de.boese.test', false], ['jarvis*', 'jarvis_sandbox', true], ['jarvis*', 'xjarvis', false],
    ]) check('Muster ' + muster + ' / ' + name + ' -> ' + soll, R.musterTrifft(muster, name) === soll);
    const TN = Object.assign({}, T0, { namen: ['api.beispiel.de', 'cdn.anderswo.test'] });
    for (const [regel, soll, t] of [
        ['_apt tcp 80 api.beispiel.de', true], ['_apt tcp 80 *.Beispiel.de.', true], ['_apt tcp 80 192.0.2.1,*.anderswo.test', true],
        ['_apt tcp 80 *.firma.local', false], ['_apt tcp 443 *.beispiel.de', false], ['_apt tcp 80 *.beispiel.de', false, T0],
        ['_a* tcp 80 *', true], ['* tcp 80 198.51.100.7', true], ['x* tcp 80 *', false], ['_a* tcp - *', false, kernel], ['* tcp - 198.51.100.7', true, kernel],
    ]) check('abgedeckt: "' + regel + '"' + (t ? (t === T0 ? ' (Name nicht gefragt)' : ' (Kernel)') : '') + ' -> ' + soll, R.abgedeckt(t || TN, R.zerlegen('erlaube ' + regel).zeilen) === soll);
    check('Auswahl: Namen, Muster darueber, Adresse', JSON.stringify(R.zielWahl(TN)) === JSON.stringify(['api.beispiel.de', 'cdn.anderswo.test', '*.beispiel.de', '*.anderswo.test', '198.51.100.7']), JSON.stringify(R.zielWahl(TN)));
    check('kein Muster ueber eine ganze Endung ("*.de")', JSON.stringify(R.zielWahl({ ziel: '192.0.2.1', namen: ['beispiel.de'] })) === '["beispiel.de","192.0.2.1"]');

    const BN = '"><img src=x>';
    const MITNAMEN = [Object.assign({}, stand().treffer[0], { anzahl: 9, namen: ['api.beispiel.de', 'alt.beispiel.de', BN] }),
        Object.assign({}, stand().treffer[0], { ziel: '198.51.100.8', anzahl: 5, namen: ['web.beispiel.de'] }),
        Object.assign({}, stand().treffer[0], { ziel: '198.51.100.9', anzahl: 2, namen: [] })];
    const antN = { [NAMEN]: { ok: true, namen: { '198.51.100.7': 'server-7.wolke.test', '198.51.100.8': '', '198.51.100.9': 'server-9.wolke.test', '192.0.2.53': 'dns.beispiel.de' } } };
    s = await seite(stand({ treffer: MITNAMEN }), antN);
    const zelle = (i) => ((trZeilen(s.w)[i] || { cells: [] }).cells[3] || { textContent: '(fehlt)' });
    check('gefragter Name steht sichtbar ueber der Adresse, weitere sind beziffert', /^api\.beispiel\.de … und 2 weitere198\.51\.100\.7$/.test(zelle(0).textContent), zelle(0).textContent);
    check('Name ist nie Markup', !s.w.document.querySelector('#af-treffer img'));
    check('mit gefragtem Namen steht die Rueckwaertsaufloesung nicht daneben', !/wolke/.test(zelle(0).textContent));
    check('ohne gefragten Namen: Rueckwaertsaufloesung, als Vermutung gekennzeichnet', zelle(2).textContent === 'vermutlich server-9.wolke.test198.51.100.9', zelle(2).textContent);
    check('… und nur die Adresse ist freigebbar (keine Auswahl)', !!trZeilen(s.w)[2] && !trZeilen(s.w)[2].querySelector('[data-af-wahl]') && !!trZeilen(s.w)[2].querySelector('[data-af-frei]'));
    const waehle = (i, wert) => {
        const z = trZeilen(s.w)[i], sel = z && z.querySelector('[data-af-wahl]');
        if (sel && wert) sel.value = wert;
        const ist = sel ? sel.value : '(keine Auswahl)';
        const b = z && z.querySelector('[data-af-frei]'); if (b) b.click();
        return ist;
    };
    check('Vorgabe der Auswahl ist der zuletzt gefragte Name', waehle(0) === 'api.beispiel.de');
    let nz = zeilen(s.w); nz = nz[nz.length - 1];
    check('Freigeben uebernimmt den Namen', feld(nz, 'ziele').value === 'api.beispiel.de' && feld(nz, 'ports').value === '80' && feld(nz, 'benutzer').value === '_apt', feld(nz, 'ziele').value);
    check('die freigegebene Zeile verschwindet, die anderen Namen bleiben', trZeilen(s.w).length === 2);
    check('Auswahl Muster', waehle(0, '*.beispiel.de') === '*.beispiel.de');
    nz = zeilen(s.w); nz = nz[nz.length - 1];
    check('Freigeben uebernimmt das Muster', feld(nz, 'ziele').value === '*.beispiel.de', feld(nz, 'ziele').value);
    klick(s.w, 'af-pruefen'); await warte(10);
    check('… und es geht so an den Server', /\nerlaube _apt tcp 80 \*\.beispiel\.de\n/.test((posts(s)[0] || { body: { text: '' } }).body.text), JSON.stringify(posts(s)));
    s.w.close();
    s = await seite(stand({ treffer: MITNAMEN }), antN);
    waehle(1, '198.51.100.8');
    nz = zeilen(s.w); nz = nz[nz.length - 1];
    check('Auswahl Adresse gibt nur die Adresse frei', feld(nz, 'ziele').value === '198.51.100.8');
    s.w.close();
    const NT = 'MODUS=sperre\nerlaube root tcp 443 *.Beispiel.de,192.0.2.53,srv.firma.local,neu.beispiel.de\nerlaube root tcp 80 a1.x.de,a2.x.de,a3.x.de,a4.x.de,a5.x.de\n';
    const fuenf = {}; for (let i = 1; i <= 5; i++) fuenf['a' + i + '.x.de'] = { anzahl: i, adressen: ['192.0.2.' + i] };
    s = await seite(stand({ treffer: [], text: NT, aufgeloest: Object.assign({ '*.beispiel.de': { anzahl: 2, adressen: ['203.0.113.5', '203.0.113.7'] }, 'srv.firma.local': { anzahl: 0, adressen: [] } }, fuenf) }), antN);
    const unter = (i) => Array.from(zeilen(s.w)[i].querySelectorAll('[data-af-unter] > div'));
    check('unter dem Feld: was der Name oeffnet, was noch fehlt, Name zur Adresse; Nicht-Angewandtes ohne Behauptung',
          JSON.stringify(unter(0).map(e => e.textContent)) === JSON.stringify(['*.beispiel.de: zurzeit 2 Adressen offen', 'srv.firma.local: noch nicht nachgeschlagen', '192.0.2.53 = vermutlich dns.beispiel.de']),
          JSON.stringify(unter(0).map(e => e.textContent)));
    check('Adressen im Tooltip', unter(0)[0] && unter(0)[0].title === '203.0.113.5\n203.0.113.7');
    check('viele Namen: gekuerzt und beziffert, der Rest im Tooltip', unter(1).length === 4 && /und 2 weitere/.test(unter(1)[3].textContent) && /a5\.x\.de/.test(unter(1)[3].title), unter(1).map(e => e.textContent).join(' | '));
    check('Dienst fuer Namen unbekannt: kein Hinweis', !/DNS-Namen werden nicht erfasst/.test(text(s.w, 'af-status')));
    s.w.close();
    for (const [teil, soll] of [[{ namen_dienst: false }, true], [{ namen_dienst: true }, false], [{ namen_dienst: false, geladen: false, unit: 'fehlt' }, false]]) {
        s = await seite(stand(teil));
        check('Status ' + JSON.stringify(teil) + ': Hinweis auf fehlende Namen = ' + soll, /DNS-Namen werden nicht erfasst/.test(text(s.w, 'af-status')) === soll, text(s.w, 'af-status'));
        s.w.close();
    }

    console.log('\n── 6g. Freigaben sortieren');
    const SF = 'MODUS=protokoll\n# zwei\nerlaube root tcp 8080 192.0.2.100\n# drei\nerlaube alle udp 53 192.0.2.9\nverbiete x\n# eins\nerlaube jarvis tcp 443 *.beispiel.de\n';
    s = await seite(stand({ treffer: [], text: SF }));
    const wer = () => zeilen(s.w).map(z => feld(z, 'benutzer').value).join(',');
    const fk = (n) => s.w.document.querySelector('#af-freigaben [data-af-fsort="' + n + '"]');
    const fd = (n) => { const k = fk(n); if (k) k.click(); };
    check('Vorgabe: Reihenfolge der Datei, kein Kopf markiert', wer() === 'root,alle,jarvis' && s.w.document.querySelectorAll('#af-freigaben th[aria-sort="none"]').length === 5, wer());
    check('jeder ruhende Kopf zeigt, dass er sortierbar ist', s.w.document.querySelectorAll('#af-freigaben th .af-ruht').length === 5);
    for (const [n, auf, ab] of [['benutzer', 'alle,jarvis,root', 'root,jarvis,alle'], ['proto', 'root,jarvis,alle', 'alle,root,jarvis'], ['ports', 'alle,jarvis,root', 'root,jarvis,alle'],
        ['ziele', 'jarvis,alle,root', 'root,alle,jarvis'], ['notiz', 'alle,jarvis,root', 'root,jarvis,alle']]) {
        fd(n); const a1 = wer(); const r1 = fk(n) && fk(n).closest('th').getAttribute('aria-sort');
        fd(n); check('nach ' + n + ', erneut umgekehrt', a1 === auf && r1 === 'ascending' && wer() === ab && fk(n).closest('th').getAttribute('aria-sort') === 'descending', a1 + ' / ' + wer());
    }
    check('Fokus bleibt auf dem Spaltenkopf', s.w.document.activeElement === fk('notiz'));
    check('unlesbare Zeile steht unten', /verbiete x/.test(s.w.document.querySelector('#af-freigaben tbody tr:last-child').textContent));
    fd('benutzer');
    feld(zeilen(s.w)[0], 'ports').value = '5353';
    fd('ziele');
    check('Eingabe ueberlebt das Sortieren, an der richtigen Zeile', feld(zeilen(s.w)[1], 'benutzer').value === 'alle' && feld(zeilen(s.w)[1], 'ports').value === '5353');
    feld(zeilen(s.w)[0], 'ports').value = '';
    klick(s.w, 'af-speichern'); await warte(10);
    check('leeres Feld: Nummer wie angezeigt, nicht wie in der Datei', /Freigabe 1:/.test(text(s.w, 'af-result')) && posts(s).length === 0, text(s.w, 'af-result'));
    feld(zeilen(s.w)[0], 'ports').value = '443';
    klick(s.w, 'af-neu');
    check('neue Freigabe steht unten, nicht irgendwo einsortiert', wer() === 'jarvis,alle,root,');
    zeilen(s.w)[3].querySelector('[data-af-weg]').click();
    zeilen(s.w)[0].querySelector('[data-af-weg]').click();
    check('Loeschen trifft die angezeigte Zeile', wer() === 'alle,root', wer());
    klick(s.w, 'af-pruefen'); await warte(10);
    check('die Datei behaelt ihre Reihenfolge samt Notizen', /MODUS=protokoll\n# zwei\nerlaube root tcp 8080 192\.0\.2\.100\n# drei\nerlaube alle udp 5353 192\.0\.2\.9\nverbiete x\n$/.test((posts(s)[0] || { body: { text: '' } }).body.text),
          (posts(s)[0] || { body: {} }).body.text);
    await s.w.Ausgangsfilter.laden(); await warte(5);
    check('Neu laden behaelt die Sortierung', wer() === 'jarvis,alle,root', wer());
    s.w.close();

    console.log('\n── 6h. Blockiert');
    const KB = KONF + '# bewusst nicht\nblockiere _apt tcp 80 198.51.100.7\n';
    s = await seite(stand({ text: KB }));
    const RB = s.w.Ausgangsfilter._rechnen;
    const zb = RB.zerlegen(KB);
    const bz = zb.zeilen.filter(r => r.block);
    check('Zerlegen: blockiere -> Zeile mit Merkmal block und Notiz', bz.length === 1 && bz[0].benutzer === '_apt'
          && bz[0].ziele === '198.51.100.7' && bz[0].notiz === 'bewusst nicht' && zb.zeilen.length === 4, JSON.stringify(zb.zeilen));
    const wiederB = RB.zusammensetzen(zb);
    check('Zusammensetzen schreibt blockiere zurueck, erneut zerlegt derselbe Stand',
          /\n# bewusst nicht\nblockiere _apt tcp 80 198\.51\.100\.7\n/.test(wiederB)
          && JSON.stringify(RB.zerlegen(wiederB)) === JSON.stringify(zb), wiederB);
    check('Zusammenfassen legt Freigabe und Blockade NIE zusammen',
          RB.zusammenfassen([{ benutzer: 'root', proto: 'tcp', ports: '22', ziele: '*', notiz: '' },
                             { benutzer: 'root', proto: 'tcp', ports: '443', ziele: '*', notiz: '', block: true }]).length === 2);
    const zwei = RB.zusammenfassen([{ benutzer: 'root', proto: 'tcp', ports: '22', ziele: '198.51.100.7', notiz: '', block: true },
                                    { benutzer: 'root', proto: 'tcp', ports: '443', ziele: '198.51.100.7', notiz: '', block: true }]);
    check('… zwei Blockaden zum selben Ziel aber schon (Portliste)', zwei.length === 1 && zwei[0].ports === '22,443' && zwei[0].block === true, JSON.stringify(zwei));
    check('Vorschlag als Blockade traegt das Merkmal', (RB.vorschlag({ proto: 'TCP', port: '80', ziel: '198.51.100.7' }, '', true) || {}).block === true);
    const blZ = () => Array.from(s.w.document.querySelectorAll('#af-blockaden tr[data-af-zeile]'));
    check('Markup: Tabelle "Blockiert" vorhanden (Positivkontrolle)', !!s.w.document.getElementById('af-blockaden'));
    check('eine Zeile in "Blockiert" mit den Werten', blZ().length === 1 && feld(blZ()[0], 'benutzer').value === '_apt'
          && feld(blZ()[0], 'ports').value === '80' && feld(blZ()[0], 'notiz').value === 'bewusst nicht', blZ().length);
    check('… und NICHT bei den Freigaben', zeilen(s.w).length === 3, zeilen(s.w).length);
    const stB = text(s.w, 'af-status');
    check('Status nennt die Blockade und sagt, dass im Protokollmodus verworfen wird',
          /3 Freigaben\. 1 blockiert\./.test(stB) && /blockierte Einträge verworfen/.test(stB) && !/nichts wird gesperrt/.test(stB), stB);
    const inL = (ip) => trZeilen(s.w).filter(z => z.textContent.indexOf(ip) >= 0);
    check('Blockiertes steht nicht mehr in der Liste, das andere schon', inL('198.51.100.7').length === 0 && inL('192.0.2.9').length === 1);
    check('… mit Hinweis, dass Blockaden ausblenden', /Freigabe oder Blockade/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
    // Loeschen der Blockade holt den Eintrag zurueck
    const wegB = blZ().length ? blZ()[0].querySelector('[data-af-weg]') : null;
    check('Loeschknopf in der Blockade-Zeile', !!wegB);
    if (wegB) wegB.click(); await warte(5);
    check('nach dem Loeschen: Tabelle leer mit Hinweis, Eintrag wieder in der Liste',
          blZ().length === 0 && /Nichts blockiert/.test(text(s.w, 'af-blockaden')) && inL('198.51.100.7').length === 1 && zeilen(s.w).length === 3);
    s.w.close();

    s = await seite(stand());
    check('Gegenkontrolle: ohne Blockade kein "blockiert" im Status, alter Satz', !/blockiert/.test(text(s.w, 'af-status'))
          && /nichts wird gesperrt/.test(text(s.w, 'af-status')), text(s.w, 'af-status'));
    const kb = trZeilen(s.w).length ? trZeilen(s.w)[0].querySelector('[data-af-block]') : null;
    check('Knopf "Blockieren" am TCP-Eintrag', !!kb && /Blockieren/.test(kb.textContent));
    check('kein "Blockieren" ohne Vorschlag (IGMP)', !Array.from(s.w.document.querySelectorAll('#af-treffer tbody tr'))
          .some(z => /224\.0\.0\.22/.test(z.textContent) && z.querySelector('[data-af-block]')));
    if (kb) kb.click(); await warte(5);
    check('Blockieren: Zeile in "Blockiert", nicht bei den Freigaben', blZ().length === 1 && zeilen(s.w).length === 3
          && feld(blZ()[0], 'benutzer').value === '_apt' && feld(blZ()[0], 'proto').value === 'tcp'
          && feld(blZ()[0], 'ports').value === '80' && feld(blZ()[0], 'ziele').value === '198.51.100.7');
    check('… und der Eintrag verschwindet aus der Liste', inL('198.51.100.7').length === 0);
    s.w.__fragen = [];
    klick(s.w, 'af-speichern'); await warte(20);
    p = posts(s);
    check('Speichern: blockiere im Text, die drei Freigaben unveraendert',
          p.length === 1 && /\nblockiere _apt tcp 80 198\.51\.100\.7\n/.test(p[0].body.text)
          && (p[0].body.text.match(/^erlaube /mg) || []).length === 3, p.length ? p[0].body.text : '');
    check('Rueckfrage im Protokollmodus: Blockiertes wird ab sofort verworfen',
          /1 blockierte Einträge werden ab sofort verworfen/.test(s.w.__fragen.join(' | ')), s.w.__fragen.join(' | '));
    s.w.close();

    s = await seite(stand({ text: KB }));
    s.w.document.getElementById('af-modus').value = 'sperre';
    klick(s.w, 'af-speichern'); await warte(20);
    check('Sperrmodus: kein Zusatz zur Rueckfrage (dort wird ohnehin verworfen)',
          !/blockierte Einträge/.test(s.w.__fragen.join(' | ')) && /Sperrmodus/.test(s.w.__fragen.join(' | ')), s.w.__fragen.join(' | '));
    s.w.close();

    s = await seite(stand({ text: KB }));
    // Ohne Zeile ein FAIL statt eines Wurfs (Register: nie [0] ungeprueft)
    const leerB = blZ().length === 1;
    if (leerB) feld(blZ()[0], 'ziele').value = '';
    klick(s.w, 'af-speichern'); await warte(10);
    check('leeres Feld in einer Blockade: kein Aufruf, "Blockade 1:" am Knopf',
          leerB && posts(s).length === 0 && /Blockade 1:/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
    s.w.close();

    s = await seite(stand(), { '/api/broker/ausgang': { ok: true, regeln: 3, blockaden: 2 } });
    klick(s.w, 'af-neu-block'); await warte(5);
    check('"+ Blockade" legt eine leere Zeile in "Blockiert" an', blZ().length === 1 && feld(blZ()[0], 'benutzer').value === '' && zeilen(s.w).length === 3);
    const handB = blZ()[0] || null;
    if (handB) { feld(handB, 'benutzer').value = 'root'; feld(handB, 'ports').value = '25'; feld(handB, 'ziele').value = '203.0.113.25'; }
    klick(s.w, 'af-pruefen'); await warte(20);
    p = posts(s);
    check('Pruefen schickt die von Hand angelegte Blockade', p.length === 1 && /\nblockiere root tcp 25 203\.0\.113\.25\n/.test(p[0].body.text));
    check('Pruefen nennt die Zahl der Blockaderegeln', /Dazu 2 Blockaderegeln/.test(text(s.w, 'af-result')), text(s.w, 'af-result'));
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

    console.log('\n── 7c. udp/tcp als viertes Protokoll');
    {
        const R = s.w.Ausgangsfilter._rechnen;
        const konf = 'MODUS=protokoll\nerlaube _apt tcp/udp 80 198.51.100.7\nerlaube root sctp 9 192.0.2.1\n';
        s.w.close();
        s = await seite(stand({ text: konf }));
        const zz = zeilen(s.w);
        // An einer Zeile mit ANDEREM Protokoll gemessen: an der udp/tcp-Zeile stuende die
        // Option auch ueber den Rueckfall fuer unbekannte Werte (Gegenprobe biss dort nicht)
        const optionen = zz.length > 1 ? Array.from(feld(zz[1], 'proto').options).map(o => o.value) : [];
        check('Klappmenue bietet tcp, udp, udp/tcp, icmp (an einer Zeile mit anderem Protokoll)', ['tcp', 'udp', 'udp/tcp', 'icmp'].every(p => optionen.indexOf(p) >= 0), optionen.join(','));
        check('"tcp/udp" aus der Datei steht als udp/tcp gewaehlt', zz.length === 2 && feld(zz[0], 'proto').value === 'udp/tcp', zz.length && feld(zz[0], 'proto').value);
        check('unbekanntes Protokoll bleibt gewaehlt (wird nicht still zu tcp)', zz.length === 2 && feld(zz[1], 'proto').value === 'sctp', zz.length > 1 && feld(zz[1], 'proto').value);
        s.w.__confirm = true;
        klick(s.w, 'af-pruefen'); await warte(15);
        const gesendet = (posts(s).pop() || {}).body || {};
        check('Pruefen schickt udp/tcp und das unbekannte Protokoll unveraendert',
            /erlaube _apt udp\/tcp 80 198\.51\.100\.7/.test(gesendet.text || '') && /erlaube root sctp 9/.test(gesendet.text || ''), gesendet.text);
        const ziele = trZeilen(s.w).map(tr => tr.textContent);
        check('Liste: TCP-Eintrag von _apt ist durch udp/tcp abgedeckt', !ziele.some(t => /198\.51\.100\.7/.test(t)), ziele.join(' | '));
        const fr = { benutzer: '_apt', proto: 'udp/tcp', ports: '80', ziele: '198.51.100.7' };
        const tr = { uid: '42', benutzer: '_apt', ziel: '198.51.100.7', port: '80' };
        check('udp/tcp deckt UDP ab', R.abgedeckt(Object.assign({ proto: 'UDP' }, tr), [fr]));
        check('udp/tcp deckt ICMP NICHT ab', !R.abgedeckt(Object.assign({ proto: 'ICMP', port: '' }, tr), [Object.assign({}, fr, { ports: '-' })]));
        check('tcp allein deckt UDP NICHT ab (Gegenkontrolle)', !R.abgedeckt(Object.assign({ proto: 'UDP' }, tr), [Object.assign({}, fr, { proto: 'tcp' })]));
        check('udp/tcp mit anderem Port deckt nicht ab', !R.abgedeckt(Object.assign({ proto: 'TCP' }, tr), [Object.assign({}, fr, { ports: '443' })]));
    }
    s.w.close();

    console.log('\n── 7d. Liste leeren');
    {
        const LE = '/api/broker/ausgang/leeren';
        const UEB = '/api/system/ueberwachung';
        const geleert = { ts: Math.floor(Date.now() / 1000) - 60, wer: 'admin.test' };
        const mitWarnung = { ok: true, eingerichtet: true, befunde: [
            { id: 'aus_drop', art: 'aus_drop', stufe: 'warnung', werte: { anzahl: 42 } }] };
        const leeAntw = { [LE]: { ok: true, geleert, warnung: { ok: true, entfernt: 42 } }, [UEB]: mitWarnung };
        s = await seite(stand(), leeAntw);
        let badgeLe = 0;
        s.w.JarvisSettingsBtn = { aktualisiere: () => { badgeLe++; } };
        check('Knopf "Liste leeren" sichtbar, noch kein "geleert"-Vermerk', sichtbar(s.w, 'af-leeren') && text(s.w, 'af-geleert') === '', text(s.w, 'af-geleert'));
        s.w.__confirm = false;
        klick(s.w, 'af-leeren'); await warte(15);
        check('Rueckfrage abgelehnt: kein Aufruf', s.w.__fragen.some(f => /Liste leeren\?/.test(f)) && !posts(s).some(a => a.pfad === LE), s.w.__fragen.join(' | '));
        s.w.__confirm = true;
        const vorher = s.aufrufe.filter(a => a.pfad === '/api/broker/ausgang/status').length;
        s.setze(stand({ treffer: [], geleert }));
        check('(Positivkontrolle) vor dem Leeren steht die Warnung', sichtbar(s.w, 'af-warnung-weg'), text(s.w, 'af-warnung'));
        const ueVor = s.aufrufe.filter(a => a.pfad === UEB).length;
        leeAntw[UEB] = { ok: true, eingerichtet: true, befunde: [] };   // der Server hat sie zurueckgesetzt
        klick(s.w, 'af-leeren'); await warte(20);
        const p = posts(s).filter(a => a.pfad === LE);
        check('⚠ Zahnrad nach dem Leeren sofort nachgezogen (gemeldet 2026-12-10)', badgeLe === 1, badgeLe);
        check('⚠ Warnungszeile neu geladen und weg', s.aufrufe.filter(a => a.pfad === UEB).length > ueVor
            && !sichtbar(s.w, 'af-warnung-weg'), text(s.w, 'af-warnung'));
        check('bestaetigt: genau ein POST, ohne Freigabe-Code', p.length === 1 && !(p[0].body || {}).nachweis, JSON.stringify(p));
        check('danach neu geladen', s.aufrufe.filter(a => a.pfad === '/api/broker/ausgang/status').length > vorher);
        check('Erfolg am Knopf', /Liste ist geleert/.test(text(s.w, 'af-leeren-result')), text(s.w, 'af-leeren-result'));
        check('Vermerk nennt Admin, ältere Einträge ausgeblendet', /admin\.test/.test(text(s.w, 'af-geleert')) && /ausgeblendet/.test(text(s.w, 'af-geleert')), text(s.w, 'af-geleert'));
        check('Liste leer: "seit dem Leeren", nicht "in den letzten 24 Stunden"', /Seit dem Leeren/.test(text(s.w, 'af-treffer')) && !/24 Stunden/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
        check('Knopf wieder frei', s.w.document.getElementById('af-leeren').disabled === false);
        s.w.close();

        // Lange vor dem Zeitraum geleert: dann gilt wieder der Zeitraum
        s = await seite(stand({ treffer: [], geleert: { ts: 1000, wer: 'x' } }));
        check('vor dem Zeitraum geleert: Leertext nennt die Stunden', /24 Stunden/.test(text(s.w, 'af-treffer')), text(s.w, 'af-treffer'));
        s.w.close();

        s = await seite(stand(), { [LE]: { ok: false, error: 'Platte voll' } });
        s.w.__confirm = true;
        klick(s.w, 'af-leeren'); await warte(20);
        check('Fehlschlag: Grund am Knopf', /Fehlgeschlagen: Platte voll/.test(text(s.w, 'af-leeren-result')), text(s.w, 'af-leeren-result'));
        s.w.close();

        s = await seite(stand({ protokoll_lesbar: false }));
        check('Protokoll nicht lesbar: kein Knopf', !sichtbar(s.w, 'af-leeren'));
        s.w.close();
        s = await seite(null);
        check('kein Stand: kein Knopf', !sichtbar(s.w, 'af-leeren'));
    }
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
