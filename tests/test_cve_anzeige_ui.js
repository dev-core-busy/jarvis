/* Detailzeilen der Sicherheitsluecken (syspackages.js, befundZeilen).
 *
 * Geprueft wird die WIRKUNG: die echten Funktionen werden am Syntaxbaum aus
 * der ausgelieferten Datei geschnitten und ausgefuehrt, das erzeugte Markup
 * wird gelesen. Anlass (2026-10-29): 13 offene 7zip-Eintraege standen nur als
 * "ohne Debian-Update" da – dass 11 davon in forky/sid behoben und 10 fuers
 * naechste Zwischenrelease eingeplant sind, sah niemand. Und bei "ignored"
 * stand "Debian behebt ohne Sicherheitsmeldung: ignored", also das Gegenteil.
 *
 *     node tests/test_cve_anzeige_ui.js     Exit 0 gruen, 1 rot, 2 nicht lauffaehig
 */
'use strict';
const fs = require('fs');
const path = require('path');
const fertig = require('./lib/bilanz')({ stumm: true });
const acorn = require('./lib/acorn_laden')();

const QUELLE = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'js', 'syspackages.js'), 'utf8');
let ok = 0, fail = 0;
function check(cond, label, detail) {
    if (cond) { ok++; console.log('  OK   ' + label); }
    else { fail++; console.log('  FAIL ' + label + (detail ? ' - ' + detail : '')); }
}

// Funktionen per Name aus dem Syntaxbaum schneiden (nicht per Text).
const baum = acorn.parse(QUELLE, { ecmaVersion: 'latest', sourceType: 'script' });
const funktionen = {};
let rang = null, hierVorgabe = null;
(function lauf(k) {
    if (!k || typeof k.type !== 'string') return;
    if (k.type === 'FunctionDeclaration' && k.id) funktionen[k.id.name] = QUELLE.slice(k.start, k.end);
    if (k.type === 'VariableDeclarator' && k.id && k.id.name === 'CVE_RANG') rang = QUELLE.slice(k.init.start, k.init.end);
    if (k.type === 'VariableDeclarator' && k.id && k.id.name === 'HIER_VORGABE') hierVorgabe = QUELLE.slice(k.init.start, k.init.end);
    for (const w of Object.values(k)) {
        if (Array.isArray(w)) w.forEach(lauf);
        else if (w && typeof w.type === 'string') lauf(w);
    }
})(baum);

const NOETIG = ['esc', 'klasseText', 'einstufungText', 'trackerLink', 'befundLink', 'nodsaText', 'anderswoText',
                'befundZeilen', 'inPaketliste', 'einzelKnopf', 'quittierbareIds', 'paketGezeigt',
                'andereGezeigt', 'befundTrifft', 'paketTreffer', 'andereTrifft', 'zeichnen', 'cveBlock',
                // Bedrohungslage (CISA KEV / EPSS), seit 2026-11-24
                'kevAktiv', 'prozentText', 'epssHat', 'epssTitel', 'kevText', 'kevChip', 'cveChip',
                // Zusatz "laut Debian unwichtig", seit 2026-11-24
                'kevDebianUnwichtig', 'kevKopf',
                // Tooltip mit den betroffenen Paketen, seit 2026-12-01
                'kevPaketeTitel',
                // EPSS als weltweiter Wert, ausgegraut bei "laut Debian unwichtig", seit 2026-12-02
                'epssKurz', 'epssGedaempft',
                // Betroffenheit HIER (Programme, Ports, Firewall), seit 2026-12-02
                'hierText', 'hierZeile', 'hierUeberBibliothek'];
const fehlt = NOETIG.filter(function (n) { return !funktionen[n]; });
if (fehlt.length || !rang || !hierVorgabe) {
    console.log('ABBRUCH: nicht gefunden: ' + fehlt.concat(rang ? [] : ['CVE_RANG'], hierVorgabe ? [] : ['HIER_VORGABE']).join(', '));
    process.exit(2);
}
// T liefert die deutsche Vorgabe; "gesehen" ist leer.
// Filterzustand als Closure-Variablen (nicht als Parameter – eine Zuweisung
// traefe sonst nur die lokale Kopie), gesetzt ueber setze().
const prolog = 'function T(k, d) { return d; }\nvar _gesehen = {}, _nurLuecken = false, _nurUngesehen = false;\n'
    + 'function cveGesehen() { return _gesehen; }\nvar _cve = { laeuft: false };\n'
    + 'var CVE_RANG = ' + rang + ';\nvar TITEL_MAX_PAKETE = 12;\n'
    + 'var HIER_VORGABE = ' + hierVorgabe + ';\n';
const AUSFUEHREN = NOETIG.filter(function (n) { return n !== 'zeichnen' && n !== 'cveBlock'; });
const api = new Function(prolog + AUSFUEHREN.map(function (n) { return funktionen[n]; }).join('\n')
    + '\nreturn { befundZeilen: befundZeilen, inPaketliste: inPaketliste, einzelKnopf: einzelKnopf,'
    + ' paketGezeigt: paketGezeigt, andereGezeigt: andereGezeigt,'
    + ' befundTrifft: befundTrifft, paketTreffer: paketTreffer, andereTrifft: andereTrifft,'
    + ' cveChip: cveChip, prozentText: prozentText, kevKopf: kevKopf,'
    + ' setze: function (o) { _nurLuecken = !!o.l; _nurUngesehen = !!o.u; _gesehen = o.g || {}; } };')();

function zeile(b) {
    return api.befundZeilen([Object.assign({ id: 'x', bereich: 'debian', cve: 'CVE-2026-1',
                                             klasse: 'offen', einstufung: '' }, b)]);
}
function zusatz(html) {
    const m = /<div class="jv-pkg-cve-z">([^<]*)<\/div>/.exec(html);
    return m ? m[1] : '';
}

// Positivkontrolle: der Schnitt laeuft und rendert eine Zeile mit Kennung.
const basis = zeile({});
if (basis.indexOf('CVE-2026-1') < 0 || basis.indexOf('<li') < 0) {
    console.log('ABBRUCH: befundZeilen rendert keine Zeile: ' + basis.slice(0, 200));
    process.exit(2);
}
check(zusatz(basis) === '', 'ohne Zusatzangaben keine Zusatzzeile', zusatz(basis));

console.log('\n1. Zwischenrelease');
const spu = zusatz(zeile({ zwischenrelease: true }));
check(/Zwischenrelease eingeplant/.test(spu), 'offener Eintrag mit next_point_update nennt das Zwischenrelease', spu);
check(!/Zwischenrelease/.test(zusatz(zeile({ zwischenrelease: false }))), 'ohne Markierung kein Zwischenrelease-Hinweis');

console.log('\n2. In anderen Debian-Versionen behoben');
const aw = zusatz(zeile({ anderswo: [
    { version: '26.03+dfsg-1', releases: ['forky', 'sid'] },
    { version: '22.01+really26.01+dfsg-0+deb12u1', releases: ['bookworm'] }] }));
check(/in anderen Debian-Versionen behoben: forky, sid 26\.03\+dfsg-1/.test(aw),
      'Releases und Version der Behebung stehen da', aw);
check(/bookworm 22\.01\+really26\.01\+dfsg-0\+deb12u1/.test(aw), 'jede Gruppe erscheint', aw);
check(aw.indexOf('26.03') < aw.indexOf('22.01'), 'Reihenfolge wie geliefert (hoechste zuerst)', aw);
check(zusatz(zeile({ anderswo: [] })) === '', 'leere Liste -> kein Hinweis');

console.log('\n3. Art und Begruendung der Nicht-Meldung');
const ign = zusatz(zeile({ nodsa: 'Only affects Windows NTFS', nodsa_grund: 'ignored' }));
check(/Debian behebt das in dieser Version nicht: Only affects Windows NTFS/.test(ign),
      '"ignored" heisst: behebt Debian nicht – samt Begruendung', ign);
check(!/ohne Sicherheitsmeldung/.test(ign), 'und NICHT "behebt ohne Sicherheitsmeldung"', ign);
const post = zusatz(zeile({ nodsa: 'Minor issue', nodsa_grund: 'postponed' }));
check(/Behebung verschoben: Minor issue/.test(post), '"postponed" heisst verschoben', post);
const minor = zusatz(zeile({ nodsa: 'Minor issue', nodsa_grund: '' }));
check(/Debian behebt ohne Sicherheitsmeldung: Minor issue/.test(minor), 'ohne Art: ohne Sicherheitsmeldung + Text', minor);
// Gespeichertes Ergebnis von vor der Umstellung: Art stand im Textfeld.
const alt = zusatz(zeile({ nodsa: 'ignored' }));
check(/Debian behebt das in dieser Version nicht$/.test(alt) && !/: ignored/.test(alt),
      'Altbestand ("ignored" im Textfeld) wird als Art gelesen', alt);

console.log('\n4. Node.js-Laufzeit');
// Anlass (2026-10-29): nodejs aus NodeSource war ungeprueft. Seine Befunde
// stehen an der nodejs-Zeile, verlinken die Meldung von Node.js (nicht den
// Debian-Tracker, der nur Debians nodejs kennt) und tragen ihr Einzel-Update.
const nodeB = { bereich: 'node', quelle: 'nodejs', cve: 'CVE-2026-111497', klasse: 'behebbar',
                pakete: ['nodejs'], beheben_mit: ['nodejs'], aus_fremdquelle: true, fix: '24.22.1',
                einstufung: 'critical', ref: 'https://nodejs.org/en/blog/vulnerability/x' };
const nz = zeile(nodeB);
check(nz.indexOf('href="https://nodejs.org/en/blog/vulnerability/x"') >= 0
      && nz.indexOf('security-tracker.debian.org') < 0,
      'Node-Befund verlinkt die Meldung von Node.js, nicht den Debian-Tracker', nz.slice(0, 200));
check(/Paketquelle außerhalb von Debian/.test(zusatz(nz)) && !/regulären Quelle/.test(zusatz(nz)),
      'behebbar aus Fremdquelle heisst so – nicht "reguläre Quelle"', zusatz(nz));
check(/kritisch/.test(nz), 'Einstufung critical wird als kritisch gezeigt', nz);
const fremdRef = zeile(Object.assign({}, nodeB, { ref: 'javascript:alert(1)' }));
check(fremdRef.indexOf('href=') < 0, 'nur nodejs.org-Verweise werden verlinkt', fremdRef.slice(0, 160));
check(/behoben in anderen Hauptversionen: 26\.12\.1/.test(zusatz(zeile({ bereich: 'node', fix_andere: '26.12.1' }))),
      'Behebung nur in anderen Hauptversionen wird genannt');
check(api.inPaketliste(nodeB) && !api.inPaketliste(Object.assign({}, nodeB, { pakete: [] }))
      && api.inPaketliste({ bereich: 'debian' }) && !api.inPaketliste({ bereich: 'npm', pakete: ['x'] }),
      'Paketzeile: Debian und Node.js als Paket, nicht Node ohne Paket und nicht npm');
check(/data-cve-quelle="nodejs"/.test(api.einzelKnopf([nodeB])),
      'Node.js als Paket bekommt „Jetzt aktualisieren“', api.einzelKnopf([nodeB]));
check(api.einzelKnopf([Object.assign({}, nodeB, { beheben_mit: [] })]) === ''
      && api.einzelKnopf([Object.assign({}, nodeB, { pakete: [], beheben_mit: [] })]) === '',
      'ohne Zielpaket kein Knopf (Node ohne Paketverwaltung)');
// Gegenkontrolle: Debian-Knopf unveraendert.
check(/data-cve-quelle="brotli"/.test(api.einzelKnopf([{ bereich: 'debian', quelle: 'brotli', klasse: 'behebbar',
                                                          beheben_mit: ['libbrotli1'] }])),
      'Debian-Einzelknopf bleibt');

console.log('\n5. Filter "Nur noch nicht gesehene"');
// Wunsch 2026-10-29: "1 noch nicht gesehen" soll sich auch anzeigen lassen.
// "Noch nicht gesehen" heisst dasselbe wie im Zaehler: quittierbar und nicht
// quittiert.
const neu1 = { id: 'a', quittierbar: true, klasse: 'offen' };
const ges1 = { id: 'b', quittierbar: true, klasse: 'offen' };
const beh1 = { id: 'c', quittierbar: false, klasse: 'behebbar' };
const G = { b: true };
api.setze({ g: G });
check(api.paketGezeigt(undefined) && api.paketGezeigt({ befunde: [ges1] }),
      'ohne Filter: jedes Paket sichtbar');
api.setze({ u: true, g: G });
check(api.paketGezeigt({ befunde: [ges1, neu1] }), 'Filter an: Paket mit ungesehenem Befund bleibt');
check(!api.paketGezeigt({ befunde: [ges1] }), 'Filter an: alles gesehen -> Paket faellt weg');
check(!api.paketGezeigt({ befunde: [beh1] }), 'Filter an: nur Behebbares (nicht quittierbar) faellt weg');
check(!api.paketGezeigt(undefined), 'Filter an: Paket ohne Befund faellt weg');
check(JSON.stringify(api.andereGezeigt([neu1, ges1, beh1]).map(function (b) { return b.id; })) === '["a"]',
      'Befunde ohne Paketzeile: nur die ungesehenen', JSON.stringify(api.andereGezeigt([neu1, ges1, beh1])));
api.setze({ l: true, g: G });
check(api.paketGezeigt({ befunde: [ges1] }) && !api.paketGezeigt(undefined), '"Nur betroffene" unveraendert');
check(api.andereGezeigt([ges1]).length === 1, 'ohne den neuen Filter bleiben gesehene Befunde ohne Paket stehen');
api.setze({});
// Regel am Syntaxbaum: Liste und Sammelblock benutzen GENAU diese Filter.
function ruft(fn, name) {
    let ja = false;
    (function lauf(k) {
        if (!k || typeof k.type !== 'string') return;
        if (k.type === 'CallExpression' && k.callee && k.callee.name === name) ja = true;
        for (const w of Object.values(k)) {
            if (Array.isArray(w)) w.forEach(lauf);
            else if (w && typeof w.type === 'string') lauf(w);
        }
    })(acorn.parse(funktionen[fn], { ecmaVersion: 'latest' }));
    return ja;
}
check(ruft('zeichnen', 'paketGezeigt'), 'zeichnen() filtert die Paketliste ueber paketGezeigt');
check(ruft('cveBlock', 'andereGezeigt'), 'cveBlock() filtert die Befunde ohne Paket ueber andereGezeigt');
check(/id="jv-pkg-nurungesehen"/.test(funktionen.cveBlock) && /pkg\.cve_filter_neu/.test(funktionen.cveBlock),
      'cveBlock() bietet das Haekchen an');

console.log('\n6. Suche nach einer Kennung');
// Wunsch 2026-11-12: im Fenster nach "CVE-2026-111497" suchen koennen. Die
// Kennung haengt am Befund, nicht am Paket – die Suche muss durch die
// Befunde des Pakets gehen.
const nodePaket = { package: 'nodejs', version: '24.22.0-1nodesource1', summary: 'Node.js event-based server-side javascript engine' };
const nodeInfo = { befunde: [nodeB] };
// Positivkontrolle: ohne Suchtext ist jedes Paket ein Treffer.
check(api.paketTreffer(nodePaket, nodeInfo, '') === 'paket', 'ohne Suchtext: Treffer');
check(api.paketTreffer(nodePaket, nodeInfo, 'cve-2026-111497') === 'kennung',
      'CVE-Kennung findet das betroffene Paket (als Treffer ueber die Kennung)',
      api.paketTreffer(nodePaket, nodeInfo, 'cve-2026-111497'));
check(api.paketTreffer(nodePaket, nodeInfo, '111497') === 'kennung', 'auch ein Teil der Kennung trifft');
check(api.paketTreffer(nodePaket, nodeInfo, 'nodejs') === 'paket', 'Paketname bleibt ein Paket-Treffer');
check(api.paketTreffer(nodePaket, nodeInfo, 'cve-2026-999999') === '', 'fremde Kennung: kein Treffer');
check(api.paketTreffer(nodePaket, undefined, 'cve-2026-111497') === '', 'Paket ohne Befunde: kein Treffer ueber eine Kennung');
const ghsa = { bereich: 'python', quelle: 'requests', cve: 'GHSA-abcd-1234-wxyz', aliase: ['CVE-2026-4242', 'GHSA-abcd-1234-wxyz'] };
check(api.befundTrifft(ghsa, 'cve-2026-4242'), 'die CVE als ALIAS eines GHSA-Befunds wird gefunden');
check(api.andereTrifft(ghsa, 'cve-2026-4242') && api.andereTrifft(ghsa, 'requests')
      && !api.andereTrifft(ghsa, 'openssl'),
      'Befunde ohne Paketzeile: Kennung, Alias und Paketname treffen, Fremdes nicht');
check(/class="[^"]*ist-treffer/.test(api.befundZeilen([nodeB], 'cve-2026-111497'))
      && !/ist-treffer/.test(api.befundZeilen([nodeB], 'cve-2026-999999'))
      && !/ist-treffer/.test(api.befundZeilen([nodeB])),
      'die gesuchte Kennung ist in der Detailzeile markiert – nur sie');
// Nicht nur DASS, sondern MIT den Befunden des Pakets – ohne sie gibt es
// nichts, wogegen eine Kennung verglichen werden koennte.
function aufrufe(fn, name) {
    const l = [];
    (function lauf(k) {
        if (!k || typeof k.type !== 'string') return;
        if (k.type === 'CallExpression' && k.callee && k.callee.name === name) l.push(k);
        for (const w of Object.values(k)) {
            if (Array.isArray(w)) w.forEach(lauf);
            else if (w && typeof w.type === 'string') lauf(w);
        }
    })(acorn.parse(funktionen[fn], { ecmaVersion: 'latest' }));
    return l;
}
const ptA = aufrufe('zeichnen', 'paketTreffer');
check(ptA.length > 0 && ptA.every(function (c) {
          const a = c.arguments[1];
          return a && a.type === 'MemberExpression' && a.object.type === 'Identifier' && a.object.name === 'jePaket';
      }),
      'zeichnen() sucht ueber paketTreffer – mit den Befunden des Pakets (jePaket[…])');
check(ruft('cveBlock', 'andereTrifft'), 'cveBlock() filtert die Befunde ohne Paket auch nach dem Suchtext');

// Tooltip am Zaehler im Kopfblock (2026-11-15): "Update nur ueber die
// Lock-Datei: 1" muss das PAKET nennen, sonst sucht man es im zugeklappten
// Block. Ausgefuehrt, nicht am Text geprueft; Deckel aus dem Quelltext gelesen.
const titelMax = (function () {
    let w = null;
    (function lauf(k) {
        if (!k || typeof k.type !== 'string') return;
        if (k.type === 'VariableDeclarator' && k.id && k.id.name === 'TITEL_MAX_PAKETE' && k.init) w = k.init.value;
        for (const x of Object.values(k)) {
            if (Array.isArray(x)) x.forEach(lauf);
            else if (x && typeof x.type === 'string') lauf(x);
        }
    })(baum);
    return w;
})();
if (!funktionen.klassePaketeTitel || typeof titelMax !== 'number' || titelMax < 1) {
    console.log('ABBRUCH: klassePaketeTitel/TITEL_MAX_PAKETE nicht gefunden');
    process.exit(2);
}
const titelApi = new Function('function T(k, d) { return d; }\nvar _bef = [];\n'
    + 'function cveBefunde() { return _bef; }\nvar TITEL_MAX_PAKETE = ' + titelMax + ';\n'
    + funktionen.esc + '\n' + funktionen.klassePaketeTitel
    + '\nreturn function (b, k) { _bef = b; return klassePaketeTitel(k); };')();
const dns = { bereich: 'python', quelle: 'dnspython', pakete: ['dnspython'], version: '2.9.0',
              fix: '2.9.2', cve: 'CVE-2026-128089', klasse: 'lock' };
const tt = titelApi([dns, { bereich: 'debian', quelle: 'glibc', version: '2.41', cve: 'CVE-2026-2', klasse: 'offen' }], 'lock');
check(/^ title="/.test(tt), 'Zaehler-Chip bekommt ein title-Attribut', tt);
check(/dnspython 2\.9\.0 → 2\.9\.2 \(CVE-2026-128089\)/.test(tt), 'Tooltip nennt Paket, Version, Behebung und Kennung', tt);
check(tt.indexOf('glibc') < 0, 'Tooltip nennt nur Pakete DIESER Klasse', tt);
check(titelApi([dns], 'offen') === '', 'Klasse ohne Befund: kein title');
const zwei = titelApi([dns, Object.assign({}, dns, { cve: 'CVE-2026-9' })], 'lock');
check((zwei.match(/dnspython/g) || []).length === 1 && /CVE-2026-128089, CVE-2026-9/.test(zwei),
      'zwei Kennungen desselben Pakets: eine Zeile mit beiden', zwei);
const viele = [];
for (let i = 0; i < titelMax + 3; i++) viele.push({ quelle: 'p' + i, version: '1', cve: 'CVE-' + i, klasse: 'offen' });
const tv = titelApi(viele, 'offen');
check((tv.match(/\n/g) || []).length === titelMax + 1 && /und 3 weitere Pakete/.test(tv),
      'gedeckelt auf TITEL_MAX_PAKETE Zeilen, der Rest beziffert', tv.slice(-80));
check(titelApi([Object.assign({}, dns, { quelle: 'a"b' })], 'lock').indexOf('a&quot;b') >= 0,
      'Anfuehrungszeichen im Namen werden maskiert');
check(ruft('cveBlock', 'klassePaketeTitel'), 'cveBlock() setzt den Tooltip ueber klassePaketeTitel');

// ── Bedrohungslage: CISA KEV und EPSS ─────────────────────────────────────
// kev: Objekt = gelistet, false = nicht gelistet, null = Katalog fehlt. Nur
// das Objekt darf "aktiv ausgenutzt" zeigen – null ist unbekannt.
const KEV = { seit: '2026-11-01', frist: '2026-11-22', ransomware: true, name: 'x', kennung: 'CVE-2026-1' };
const mitKev = zeile({ kev: KEV });
check(mitKev.indexOf('jv-pkg-cve-kev') >= 0 && mitKev.indexOf('aktiv ausgenutzt') >= 0,
      'KEV-Befund: Markierung "aktiv ausgenutzt" (Text, nicht nur Farbe)', mitKev.slice(0, 300));
check(/gelistet seit 2026-11-01/.test(zusatz(mitKev)) && /Frist für US-Behörden 2026-11-22/.test(zusatz(mitKev))
      && /Ransomware/.test(zusatz(mitKev)), 'Zusatzzeile nennt Aufnahme, Frist und Ransomware', zusatz(mitKev));
check(zusatz(zeile({ kev: Object.assign({}, KEV, { ransomware: false }) })).indexOf('Ransomware') < 0,
      'ohne Ransomware-Angabe kein Ransomware-Hinweis');
['null', 'false'].forEach(function (w) {
    // Ein Wurf ist hier ein FAIL, kein Abbruch: wer null fuer "gelistet"
    // haelt, stirbt in kevText an null.seit – das ist genau der Befund.
    let h;
    try { h = zeile({ kev: w === 'null' ? null : false }); } catch (e) { h = 'WURF ' + e.message; }
    check(h.indexOf('WURF') !== 0 && h.indexOf('jv-pkg-cve-kev') < 0 && h.indexOf('aktiv ausgenutzt') < 0,
          'kev=' + w + ': keine KEV-Markierung', h.slice(0, 200));
});
const mitEpss = zeile({ epss: 0.4321, epss_perzentil: 0.987 });
check(/weltweit ausgenutzt: 43 % \(EPSS\)/.test(mitEpss), 'EPSS als Prozent in der Zeile, als WELTWEITER Wert benannt', mitEpss.slice(0, 400));
// Der Tooltip muss sagen, was der Wert NICHT aussagt – sonst liest sich
// "90 %" neben "laut Debian unwichtig" als Widerspruch (2026-12-02).
check(/irgendwo auf der Welt/.test(mitEpss) && /Ob gerade dieser Server angreifbar ist, sagt der Wert nicht/.test(mitEpss),
      'Tooltip: weltweit, nicht dieser Server', mitEpss.slice(0, 600));
function epssSpan(h) {
    const m = /<span class="([^"]*jv-pkg-cve-epss[^"]*)" title="([^"]*)"/.exec(h);
    return m ? { kl: m[1].split(/\s+/), titel: m[2] } : null;
}
const unw = epssSpan(zeile({ einstufung: 'unimportant', epss: 0.9 }));
const hoch = epssSpan(zeile({ einstufung: 'high', epss: 0.9 }));
const pyUnw = epssSpan(zeile({ bereich: 'python', einstufung: 'unimportant', epss: 0.9 }));
check(!!unw && !!hoch && !!pyUnw, 'EPSS-Angabe als eigenes Element auffindbar', JSON.stringify([unw, hoch, pyUnw]));
check(!!unw && unw.kl.indexOf('ist-gedaempft') >= 0 && /kaum Aussagekraft/.test(unw.titel),
      'Debian "unwichtig": EPSS ausgegraut, Tooltip begruendet es', JSON.stringify(unw));
check(!!hoch && hoch.kl.indexOf('ist-gedaempft') < 0 && !/kaum Aussagekraft/.test(hoch.titel),
      'Debian "hoch": EPSS NICHT ausgegraut', JSON.stringify(hoch));
check(!!pyUnw && pyUnw.kl.indexOf('ist-gedaempft') < 0,
      'Nicht-Debian-Befund: keine Daempfung (Einstufung gibt es nur vom Debian-Tracker)', JSON.stringify(pyUnw));
check(/höher als bei 98\.7 %|höher als bei 98,7 %/.test(mitEpss), 'Tooltip nennt das Perzentil', mitEpss.slice(0, 500));
check(zeile({ epss: null }).indexOf('EPSS') < 0, 'ohne EPSS-Wert keine EPSS-Angabe');
check(/höher als bei 99[.,]9 %/.test(zeile({ epss: 0.9, epss_perzentil: 0.9996 })),
      'Perzentil wird abgerundet (nie "hoeher als bei 100 %")');
// ── Betroffenheit HIER (Programme, Ports, Firewall), seit 2026-12-02 ────────
function hierDiv(h) {
    const m = /<div class="jv-pkg-cve-hier ([^"]*)" title="([^"]*)">([^<]*)<\/div>/.exec(h);
    return m ? { kl: m[1], titel: m[2], text: m[3] } : null;
}
const hExt = hierDiv(zeile({ hier: { stufe: 'extern', programme: ['sshd (ssh.service)'], ports: ['22/tcp'], weitere: 2 } }));
check(!!hExt && /(^| )ist-extern( |$)/.test(hExt.kl) && /von außen erreichbar/.test(hExt.text)
      && /sshd \(ssh\.service\) nimmt/.test(hExt.text) && /22\/tcp/.test(hExt.text)
      && /Weitere Programme, die das Paket nutzen: 2\.$/.test(hExt.text),
      'extern: Satz nennt Programm und Port; die weiteren als eigener Satz am Ende', JSON.stringify(hExt));
check(!!hExt && /Momentaufnahme/.test(hExt.titel) && /Voraussetzungen der Lücke/.test(hExt.titel),
      'Tooltip: Momentaufnahme, Voraussetzungen werden NICHT geprueft', hExt && hExt.titel);
const hRuht = hierDiv(zeile({ hier: { stufe: 'ruht', programme: [], ports: [], weitere: 0 } }));
check(!!hRuht && /nicht in Gebrauch/.test(hRuht.text) && hRuht.text.indexOf('{') < 0,
      'ruht: eigener Satz ohne offene Platzhalter', JSON.stringify(hRuht));
const hUnb = hierDiv(zeile({ hier: { stufe: 'unbekannt', programme: [], ports: [], weitere: 0 } }));
check(!!hUnb && /nicht ermittelt/.test(hUnb.text), '"unbekannt" wird als solches benannt (keine Entwarnung)', JSON.stringify(hUnb));
// Jede Stufe des Backends hat einen Satz – Liste aus dem Modul GELESEN, nicht abgetippt.
const BT = fs.readFileSync(path.join(__dirname, '..', 'backend', 'betroffenheit.py'), 'utf8');
const stufenM = /^STUFEN = \(([^)]*)\)/m.exec(BT);
const stufen = stufenM ? (stufenM[1].match(/"([a-z_]+)"/g) || []).map(function (x) { return x.slice(1, -1); }).concat(['kernel', 'unbekannt']) : [];
check(stufen.length >= 8, 'Positivkontrolle: Stufen aus betroffenheit.py gelesen', stufen.join(','));
const ohneSatz = stufen.filter(function (st) { return !hierDiv(zeile({ hier: { stufe: st, programme: ['x'], ports: ['1/tcp'], weitere: 0 } })); });
check(stufen.length > 0 && ohneSatz.length === 0, 'jede Stufe des Backends erzeugt eine Zeile', ohneSatz.join(','));
check(!hierDiv(zeile({})), 'Befund ohne Feld (alte Pruefung): keine Zeile');
// Nur eine mitgeladene Bibliothek: der Satz SAGT es (DEV 2026-12-02: libuuid im
// Jarvis-Dienst machte sonst jede util-linux-Luecke "von aussen erreichbar").
const hBib = hierDiv(zeile({ hier: { stufe: 'extern', programme: ['python3.13 (jarvis.service)'], ports: ['443/tcp'], weitere: 0, ueber: 'bibliothek' } }));
check(!!hBib && /mitgeladene Datei/.test(hBib.text) && /ist-bibliothek/.test(hBib.kl),
      'ueber Bibliothek: Zusatzsatz und eigene Klasse', JSON.stringify(hBib));
check(!!hExt && !/mitgeladene Datei/.test(hExt.text) && !/ist-bibliothek/.test(hExt.kl), 'eigenes Programm: kein Zusatzsatz');
const hBibRuht = hierDiv(zeile({ hier: { stufe: 'ruht', programme: [], ports: [], weitere: 0, ueber: 'bibliothek' } }));
check(!!hBibRuht && !/mitgeladene Datei/.test(hBibRuht.text), 'ruht: kein Bibliothekssatz');
check(!hierDiv(zeile({ hier: { stufe: 'erfunden' } })), 'unbekannte Stufe: keine Zeile');
const hEsc = zeile({ hier: { stufe: 'lokal', programme: ['<img src=x>'], ports: [], weitere: 0 } });
check(hEsc.indexOf('<img') < 0 && hEsc.indexOf('&lt;img') >= 0, 'Programmname wird maskiert', hEsc.slice(0, 300));

check(api.prozentText(0.00043).replace(',', '.') === '0.04 %' && api.prozentText(0.0123).replace(',', '.') === '1.2 %'
      && api.prozentText(0.5) === '50 %', 'Prozentformat je Groessenordnung',
      [api.prozentText(0.00043), api.prozentText(0.0123), api.prozentText(0.5)].join(' | '));
// Reihenfolge INNERHALB einer Klasse: KEV vor hohem EPSS vor niedrigem EPSS
// vor ohne Wert; die Klasse bleibt der erste Schluessel.
const reihe = api.befundZeilen([
    { id: 'a', bereich: 'debian', cve: 'CVE-2026-0001', klasse: 'offen', einstufung: '', epss: 0.01 },
    { id: 'b', bereich: 'debian', cve: 'CVE-2026-0002', klasse: 'offen', einstufung: '' },
    { id: 'c', bereich: 'debian', cve: 'CVE-2026-0003', klasse: 'offen', einstufung: '', epss: 0.9 },
    { id: 'd', bereich: 'debian', cve: 'CVE-2026-0004', klasse: 'offen', einstufung: '', kev: KEV, epss: 0.001 },
    { id: 'e', bereich: 'debian', cve: 'CVE-2026-0005', klasse: 'behebbar', einstufung: '' }]);
const folge = (reihe.match(/CVE-2026-000\d/g) || []).filter(function (k, i, a) { return a.indexOf(k) === i; });
check(folge.join(',') === 'CVE-2026-0005,CVE-2026-0004,CVE-2026-0003,CVE-2026-0001,CVE-2026-0002',
      'Reihenfolge: Klasse, dann KEV, dann EPSS absteigend', folge.join(','));
// Spalte "Luecken": ein KEV-Befund bleibt sichtbar, auch wenn alles gesehen ist.
api.setze({ g: { k1: true } });
const chip = api.cveChip('libx', { klasse: 'offen', befunde: [{ id: 'k1', klasse: 'offen', kev: KEV }] });
check(chip.indexOf('jv-pkg-cve-leise') >= 0 && chip.indexOf('jv-pkg-cve-kev') >= 0,
      'Paketspalte: gesehen und leise, die KEV-Markierung bleibt', chip);
check(api.cveChip('libx', { klasse: 'offen', befunde: [{ id: 'k1', klasse: 'offen', kev: null }] })
      .indexOf('jv-pkg-cve-kev') < 0, 'Paketspalte: kev=null ohne Markierung');
api.setze({});
check(ruft('cveBlock', 'kevKopf'), 'cveBlock() baut die KEV-Angabe der Kopfzeile ueber kevKopf');

// ── KEV, aber laut Debian unwichtig ───────────────────────────────────────
// Anlass (ECHT, 2026-11-24): OpenSSH-Luecke, die nur unter musl ohne PAM
// greift. CISA listet sie, Debian stuft sie "unimportant" ein – die Marke
// "aktiv ausgenutzt" stand ohne jeden Hinweis darauf da.
console.log('\nKEV + Debian unwichtig');
const UNW = 'laut Debian unwichtig';
function hatZusatz(html) { return html.indexOf('ist-debian-unwichtig') >= 0 && html.indexOf(UNW) >= 0; }
function istRoteMarke(html) { return html.indexOf('jv-pkg-cve-kev') >= 0 && html.indexOf('ist-debian-unwichtig') < 0; }
const unwZeile = zeile({ kev: KEV, einstufung: 'unimportant' });
check(hatZusatz(unwZeile) && unwZeile.indexOf('aktiv ausgenutzt') >= 0,
      'Befund KEV + unimportant: Marke bleibt, mit Zusatz', unwZeile.slice(0, 400));
check(istRoteMarke(zeile({ kev: KEV, einstufung: 'high' })), 'Befund KEV + high: volle Marke ohne Zusatz');
check(istRoteMarke(zeile({ kev: KEV, einstufung: '' })), 'Befund KEV ohne Einstufung: volle Marke ohne Zusatz');
// Die Einstufung stammt nur bei Debian-Befunden vom Tracker.
check(istRoteMarke(zeile({ kev: KEV, einstufung: 'unimportant', bereich: 'python' })),
      'Python-Befund mit unimportant: kein Zusatz (Einstufung gilt nur fuer Debian)');
// Ein Wurf ist ein FAIL, kein Abbruch (wie oben bei kev=null/false).
let nullUnw;
try { nullUnw = zeile({ kev: null, einstufung: 'unimportant' }); } catch (e) { nullUnw = 'WURF ' + e.message; }
check(nullUnw.indexOf('WURF') !== 0 && nullUnw.indexOf(UNW) < 0 && nullUnw.indexOf('jv-pkg-cve-kev') < 0,
      'kev=null + unimportant: weder Marke noch Zusatz', nullUnw.slice(0, 200));
// Paketspalte: Zusatz nur, wenn ALLE KEV-Befunde des Pakets unwichtig sind.
const bU = { id: 'u1', bereich: 'debian', klasse: 'offen', einstufung: 'unimportant', kev: KEV };
const bH = { id: 'h1', bereich: 'debian', klasse: 'offen', einstufung: 'high', kev: KEV };
const bOhne = { id: 'o1', bereich: 'debian', klasse: 'offen', einstufung: 'high', kev: false };
check(hatZusatz(api.cveChip('openssh', { klasse: 'offen', befunde: [bU, bOhne] })),
      'Paketspalte: einziger KEV-Befund unwichtig -> Zusatz (Nicht-KEV-Befund zaehlt nicht mit)');
check(istRoteMarke(api.cveChip('openssh', { klasse: 'offen', befunde: [bU, bH] })),
      'Paketspalte: ein echter KEV-Befund daneben -> volle Marke');
// Kopfzeile: Zahl bleibt, davon-Angabe nennt den Anteil.
const k1 = api.kevKopf([bU]);
check(/aktiv ausgenutzt: 1 \(davon laut Debian unwichtig: 1\)/.test(k1) && k1.indexOf('ist-debian-unwichtig') >= 0,
      'Kopfzeile, alle unwichtig: Zahl + davon-Angabe, leise', k1);
const k2 = api.kevKopf([bU, bH, bOhne]);
check(/aktiv ausgenutzt: 2 \(davon laut Debian unwichtig: 1\)/.test(k2) && istRoteMarke(k2),
      'Kopfzeile, gemischt: Zahl 2, davon 1, volle Marke', k2);
const k3 = api.kevKopf([bH]);
check(/aktiv ausgenutzt: 1</.test(k3) && k3.indexOf('davon') < 0 && istRoteMarke(k3),
      'Kopfzeile ohne unwichtige: keine davon-Angabe', k3);
check(api.kevKopf([bOhne]) === '' && api.kevKopf([Object.assign({}, bU, { klasse: 'ausgenommen' })]) === '',
      'Kopfzeile ohne KEV bzw. nur ausgenommen: nichts');
// Nur das KEV-OBJEKT zaehlt (kevAktiv) – ein blosser Wahrheitswert ist kein Eintrag.
check(api.kevKopf([Object.assign({}, bH, { kev: true })]) === '',
      'Kopfzeile zaehlt nur KEV-Objekte (kev=true zaehlt nicht)');


// Tooltip der Kopfzeile: nennt die betroffenen Pakete samt Kennung.
function titelVon(html) {
    const m = /title="([^"]*)"/.exec(html);
    return m ? m[1] : '';
}
const pA = Object.assign({}, bH, { id: 'a', cve: 'CVE-2026-11', pakete: ['libfoo1'], quelle: 'foo', version: '1.0-1' });
const pB = Object.assign({}, bU, { id: 'b', cve: 'CVE-2026-22', pakete: ['openssh-server'], quelle: 'openssh', version: '9.9p1-1' });
const pC = Object.assign({}, bH, { id: 'c', cve: 'CVE-2026-33', pakete: ['libfoo1'], quelle: 'foo', version: '1.0-1' });
const tK = titelVon(api.kevKopf([pA, pB, pC, bOhne]));
check(tK.indexOf('Betroffene Pakete') === 0, 'Kopfzeile: Tooltip vorhanden und beginnt mit der Ueberschrift', tK);
check(/foo 1\.0-1 \(CVE-2026-11, CVE-2026-33\)/.test(tK), 'Kopfzeile: je Paket eine Zeile mit allen Kennungen', tK);
check(/openssh 9\.9p1-1 \(CVE-2026-22 – laut Debian unwichtig\)/.test(tK),
      'Kopfzeile: unwichtige Kennung traegt den Zusatz', tK);
check(tK.split('\n').length === 3,
      'Kopfzeile: genau zwei Paketzeilen (Nicht-KEV-Befund fehlt)', tK);
const kevViele = [];
for (let i = 0; i < 15; i++) kevViele.push(Object.assign({}, bH, { id: 'v' + i, cve: 'CVE-2026-9' + i, quelle: 'p' + i, version: '1' }));
const tV = titelVon(api.kevKopf(kevViele));
check(/und 3 weitere Pakete/.test(tV) && tV.indexOf('p12 ') < 0 && tV.indexOf('p11 ') >= 0,
      'Kopfzeile: Tooltip gedeckelt, Rest beziffert', tV);
check(titelVon(api.kevKopf([Object.assign({}, pA, { quelle: 'x"<y' })])).indexOf('"') < 0
      && /x&quot;&lt;y/.test(api.kevKopf([Object.assign({}, pA, { quelle: 'x"<y' })])),
      'Kopfzeile: Tooltip ist maskiert');

// ── Quellen dauerhaft (gemeldet 2026-12-22) ─────────────────────────────────
// Vorher standen Debian-Tracker/NVD/OSV nur im Kasten einer GESUCHTEN Kennung.
// Gemessen: (a) die Zeile liefert genau die drei Startseiten, in neuem Tab;
// (b) zeichnen() ruft sie OHNE Bedingung – kein if/?:/&&/|| darueber.
check(!!funktionen.quellenLinks && !!funktionen.neuerTab,
      'Positivkontrolle: quellenLinks und neuerTab wurden geschnitten');
let ql = '';
try {
    ql = new Function(prolog + funktionen.esc + '\n' + funktionen.neuerTab + '\n'
        + funktionen.quellenLinks + '\nreturn quellenLinks();')();
} catch (e) { ql = 'WURF: ' + e.message; }
const qlZiele = [];
ql.replace(/href="([^"]*)"/g, function (_, u) { qlZiele.push(u); return _; });
check(JSON.stringify(qlZiele) === JSON.stringify(['https://security-tracker.debian.org/tracker/',
                                                  'https://nvd.nist.gov/', 'https://osv.dev/']),
      'Quellenzeile: genau die drei Startseiten (Debian-Tracker, NVD, OSV)', qlZiele.join(' '));
check((ql.match(/target="_blank" rel="noopener noreferrer"/g) || []).length === 3,
      'Quellenzeile: jeder Link im neuen Tab, ohne Opener', ql.slice(0, 200));
check(/class="jv-pkg-quellen"/.test(ql), 'Quellenzeile traegt ihre Klasse (Abstand/Farbe in theme.css)');
let qlAufrufe = 0, qlBedingt = 0;
(function lauf(k, oben) {
    if (!k || typeof k.type !== 'string') return;
    if (k.type === 'CallExpression' && k.callee && k.callee.name === 'quellenLinks') {
        qlAufrufe++;
        if (oben.some(function (t) { return /^(IfStatement|ConditionalExpression|LogicalExpression)$/.test(t); })) qlBedingt++;
    }
    const weiter = oben.concat([k.type]);
    for (const w of Object.values(k)) {
        if (Array.isArray(w)) w.forEach(function (x) { lauf(x, weiter); });
        else if (w && typeof w.type === 'string') lauf(w, weiter);
    }
})(acorn.parse(funktionen.zeichnen, { ecmaVersion: 'latest' }), []);
check(qlAufrufe === 1 && qlBedingt === 0,
      'zeichnen() zeigt die Quellenzeile immer (ein Aufruf, ohne Bedingung)', qlAufrufe + '/' + qlBedingt);

fertig();
console.log('\n' + ok + ' OK, ' + fail + ' FAIL');
process.exit(fail ? 1 : 0);
