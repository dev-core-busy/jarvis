/* UI-Test: Paket-Updates und AIDE-Abgleich (jsdom, Ausschnitt der echten
 * settings.html, echte i18n.js / icons.js / security_incidents.js).
 *
 * Getrieben ueber den ECHTEN Einstieg des Reiters (SecurityIncidents.onShowUnattended),
 * gefragt wird GET /api/security/updates (Attrappe mit der Antwortform aus main.py).
 *
 * Gemessen werden Eigenschaften:
 *   1. Liste: jedes Paket mit alter/neuer Fassung, Sicherheitsquelle markiert,
 *      "Alle einspielen" nur aktiv, wenn etwas offen ist.
 *   2. Neustart: ein Knopf NUR fuer neustartbare Dienste, mit dem Dienstnamen;
 *      der Klick schickt genau diesen Namen per POST.
 *   3. AIDE offen: Liste mit Grund, Knopf "uebernehmen" sichtbar und mit DER
 *      Kennung, die der Server geliefert hat; der Klick schickt sie.
 *      AIDE uebernommen: kein Knopf.
 *   4. Pfade aus dem Bericht bleiben TEXT (eingeschleustes HTML wirkt nicht).
 *   4a. Offene Eintraege als Tabelle Datei | Aenderung | Einschaetzung der KI,
 *      je Zeile EIN Knopf mit dem Abdruck GENAU dieser Zeile; der Klick schickt
 *      Kennung + Abdruck (2026-12-08).
 *   5. Ein Ladefehler bleibt als Meldung stehen, "Alle einspielen" ist dann aus.
 *
 * Lauf:  timeout 60 node tests/test_paket_updates_ui.js
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
require('./lib/bilanz')();

const ROOT = path.resolve(__dirname, '..');
const lies = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
let ok = 0, fail = 0;

function pruefe(bed, text, detail) {
    if (bed) { ok++; console.log('  ✓ ' + text); }
    else { fail++; console.log('  ✗ ' + text + (detail ? ' – ' + detail : '')); }
}
function abschnitt(t) { console.log('\n' + t); }
function bilanz(code) {
    console.log('\n' + '='.repeat(62));
    console.log('  ' + ok + ' OK, ' + fail + ' FAIL');
    console.log('='.repeat(62));
    process.exit(code === undefined ? (fail ? 1 : 0) : code);
}
const wachhund = require('./lib/wachhund')(() => { console.log('  ✗ ABBRUCH: Wachhund nach 40 s'); bilanz(2); }, 40000);
wachhund.unref && wachhund.unref();

// Gegenprobe (tests/gegen_paket_updates_ui.py) kann eine sabotierte KOPIE unterschieben
const HTML = process.env.JARVIS_SETTINGS_PRUEFLING ? fs.readFileSync(process.env.JARVIS_SETTINGS_PRUEFLING, 'utf8')
                                                   : lies('frontend/settings.html');
const { ausschnitt } = require('./lib/seite_ausschnitt');
const AUSSCHNITT = ausschnitt(HTML, ['prof-sect-pakete-body'], {});
pruefe(AUSSCHNITT.fehlend.length === 0, 'Ausschnitt: Container #prof-sect-pakete-body in der echten settings.html (Positivkontrolle)',
       AUSSCHNITT.fehlend.join(', '));
if (AUSSCHNITT.fehlend.length) bilanz(2);

// Lage (2026-11-24, Wunsch des Betreibers): eigener Container "Paket-Updates und
// Integritaet" in KI & System, zwischen System-Einstellungen und Agent API Key,
// mit den drei Gruppen darin - gemessen an der ECHTEN Seite, nicht am Ausschnitt.
{
    const echt = new JSDOM(HTML).window.document;
    const reiter = echt.getElementById('settings-tab-profiles');
    const kopf = (id) => { const h = echt.getElementById(id); return h ? h.closest('.kb-section') : null; };
    const tuning = kopf('prof-sect-tuning-hdr'), pakete = kopf('prof-sect-pakete-hdr'), api = kopf('prof-sect-api-hdr');
    pruefe(!!pakete && !!reiter && reiter.contains(pakete), 'Container steht im Reiter KI & System');
    const sektionen = reiter ? Array.from(reiter.querySelectorAll('.kb-section')) : [];
    const i = (x) => sektionen.indexOf(x);
    // Seit 2026-11-24 darf zwischen ihm und Agent API Key der Container
    // "E-Mail-Versand" stehen (mailversand.js), seit 2026-11-28 auch "Firewall"
    // – sonst nichts.
    const mail = kopf('prof-sect-mail-hdr'), fw = kopf('prof-sect-fw-hdr');
    const dazwischen = sektionen.slice(i(pakete) + 1, i(api)).filter((x) => x !== mail && x !== fw);
    pruefe(!!tuning && !!api && i(pakete) === i(tuning) + 1 && i(api) > i(pakete) && dazwischen.length === 0,
           'Container liegt zwischen System-Einstellungen und Agent API Key (dazwischen hoechstens Firewall und E-Mail-Versand)',
           [i(tuning), i(pakete), i(api)].join(','));
    const titel = pakete ? pakete.querySelector('.kb-section-header h3') : null;
    pruefe(!!titel && titel.getAttribute('data-i18n') === 'profile.section_pakete'
           && titel.textContent.trim() === 'Paket-Updates und Integrität', 'Titel "Paket-Updates und Integrität" mit i18n-Schluessel');
    const body = echt.getElementById('prof-sect-pakete-body');
    // Seit 2026-12-11 je Gruppe ein eigener, einzeln klappbarer Unter-Container
    // (.kb-unterabschnitt wie in den System-Einstellungen).
    const unter = body ? Array.from(body.querySelectorAll(':scope > .kb-unterabschnitt')) : [];
    const gruppen = unter.map((u) => { const h = u.querySelector(':scope > .kb-collapse-header h4'); return h ? h.getAttribute('data-i18n') : '?'; });
    // Seit 2026-12-07 steht die Gruppe "Paketquelle" (paketquelle.js) VOR den
    // dreien: woher die Pakete kommen, wird vor dem Einspielen festgelegt.
    pruefe(gruppen.join(',') === 'pq.titel,security.section_unattended,security.section_updates,dv.titel,security.section_aide',
           'fuenf Unter-Container in dieser Reihenfolge: Paketquelle, Sicherheitsupdates, Paket-Updates, Debian-Version, Integritaetspruefung', gruppen.join(','));
    pruefe(!!body && body.querySelectorAll(':scope > .tuning-group').length === 0,
           'keine Gruppe steht mehr lose im Container');
    const appRoh = lies('frontend/js/app.js');
    const inhalt = { pq: 'paketquelle', unatt: 'sec-unatt-status', upd: 'sec-upd', dv: 'debian-version', aide: 'sec-aide' };
    Object.keys(inhalt).forEach((k) => {
        const h = echt.getElementById('prof-sub-' + k + '-hdr'), b = echt.getElementById('prof-sub-' + k + '-body');
        const el = echt.getElementById(inhalt[k]);
        pruefe(!!h && !!b && !!el && b.contains(el) && b.style.display === 'none' && h.classList.contains('is-collapsed')
               && unter.indexOf(h.parentElement) >= 0
               && !b.querySelector('.tuning-group-title'),
               'Unter-Container ' + k + ': enthaelt #' + inhalt[k] + ', startet zu, kein doppelter Titel');
        pruefe(new RegExp("hdr:\\s*'prof-sub-" + k + "-hdr',\\s*body:\\s*'prof-sub-" + k + "-body',\\s*tog:\\s*'prof-sub-" + k + "-tog'").test(appRoh)
               && !!echt.getElementById('prof-sub-' + k + '-tog'),
               'Unter-Container ' + k + ' klappt (Eintrag in app.js _collapseInit)');
    });
    const sys = echt.getElementById('prof-sect-tuning-body');
    pruefe(!!sys && !['sec-unatt-status', 'sec-upd-einspielen', 'sec-aide-status'].some((id) => sys.contains(echt.getElementById(id))),
           'nichts davon steht mehr in den System-Einstellungen');
    const appJs = lies('frontend/js/app.js');
    pruefe(/hdr:\s*'prof-sect-pakete-hdr',\s*body:\s*'prof-sect-pakete-body'/.test(appJs),
           'app.js klappt den Container ueber _collapseInit (gemerkter Zustand wie die anderen)');
}
pruefe(/\/static\/js\/security_incidents\.js\?v=\d+/.test(HTML), 'security_incidents.js ist in settings.html eingebunden');

const KENNUNG = 'a1b2c3d4e5f60718';
function antwort(aide) {
    return {
        ok: true, fehler: '', index_alter: 1795480000,
        pakete: [
            { name: 'libssl3t64', von: '3.5.7-1~deb13u3', nach: '3.5.9-1~deb13u1', quelle: 'Debian:13.8/stable, Debian-Security:13/stable-security', sicherheit: true },
            { name: 'base-files', von: '13.8+deb13u7', nach: '13.8+deb13u8', quelle: 'Debian:13.8/stable', sicherheit: false },
        ],
        entfernt: [], zurueckgehalten: ['linux-image-amd64'],
        neustart: { verfuegbar: true, kernel_neustart: true, kernel_aktuell: '6.12.117', kernel_neu: '6.12.118',
                    dienste: [{ name: 'cron.service', neustartbar: true, grund: '' },
                              { name: 'dbus.service', neustartbar: false, grund: 'nur mit einem Neustart des Servers' }] },
        server_neustart: false,
        aide: aide,
    };
}
const AIDE_OFFEN = { eingerichtet: true, laeuft: '', naechste_pruefung: 1795574191, db: true,
    zustand: { zustand: 'offen', zeit: 1795484000, offen_anzahl: 2, kennung: KENNUNG,
               erklaert: { Paket: 120, 'Verzeichnisinhalt': 8 }, quelle: '94acc89dfbce',
               offen: [{ art: 'geaendert', attrs: 'f >b... mc..H.. .', pfad: '/usr/bin/<img src=x onerror="window.__xss=1">', warum: 'Inhalt weicht von Paket foo ab', id: '00000000000000a1' },
                       { art: 'neu', attrs: 'f+++', pfad: '/usr/local/bin/fremd', warum: 'gehoert keinem Paket', id: '00000000000000b2',
                         ki: 'Fremdes Programm, passt zu keinem Vorgang' }] } };
const AIDE_GUT = { eingerichtet: true, laeuft: '', db: true,
    zustand: { zustand: 'uebernommen', zeit: 1795484000, offen_anzahl: 0, uebernommen_von: 'automatisch', erklaert: { Paket: 3 } } };

function baue(daten, status, haengt) {
    const dom = new JSDOM(AUSSCHNITT.html, { url: 'https://x/settings', runScripts: 'outside-only' });
    const w = dom.window;
    const rufe = [];
    w.fetch = (url, o) => {
        const pfad = String(url).split('?')[0];
        rufe.push({ pfad: pfad, methode: (o && o.method) || 'GET', rumpf: o && o.body });
        // Ein Abruf, der nie antwortet: misst den Zustand WAEHREND der Aktion
        if (haengt && pfad === haengt) return new Promise(() => {});
        if (pfad === '/api/security/updates') {
            const s = status || 200;
            return Promise.resolve({ ok: s < 400, status: s, json: () => Promise.resolve(daten) });
        }
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) });
    };
    w.confirm = () => true;
    // Freigabe-Code (Befund Q6): der Broker prueft ihn, die Seite fragt ihn ab
    w.prompt = () => '123456';
    w.authToken = 'T';
    w.eval(lies('frontend/js/sitzung.js'));
    w.eval(lies('frontend/js/i18n.js'));
    w.eval(lies('frontend/js/icons.js'));
    // Gegenprobe (tests/gegen_paket_updates_ui.py) laedt eine sabotierte KOPIE
    w.eval(process.env.JARVIS_SECINC_PRUEFLING ? fs.readFileSync(process.env.JARVIS_SECINC_PRUEFLING, 'utf8')
                                               : lies('frontend/js/security_incidents.js'));
    return { w, d: w.document, rufe };
}
const warte = (ms) => new Promise((r) => setTimeout(r, ms || 80));

(async () => {
    abschnitt('1. Liste der offenen Updates');
    let { w, d, rufe } = baue(antwort(AIDE_OFFEN));
    pruefe(!!w.SecurityIncidents && typeof w.SecurityIncidents.onShowUnattended === 'function',
           'Modul geladen, Einstieg des Reiters vorhanden (Positivkontrolle)');
    if (!w.SecurityIncidents) bilanz(2);
    w.SecurityIncidents.onShowUnattended();
    await warte();
    pruefe(rufe.some((r) => r.pfad === '/api/security/updates' && r.methode === 'GET'), 'laedt GET /api/security/updates');
    const liste = d.getElementById('sec-upd-liste').textContent;
    pruefe(/libssl3t64/.test(liste) && /3\.5\.7-1~deb13u3/.test(liste) && /3\.5\.9-1~deb13u1/.test(liste),
           'Paket mit alter und neuer Fassung gelistet');
    pruefe(/base-files/.test(liste), 'auch das Paket der Punktausgabe');
    pruefe(/Sicherheit/.test(liste), 'Sicherheitsquelle markiert');
    pruefe(/linux-image-amd64/.test(liste), 'zurueckgehaltene Pakete genannt');
    pruefe(/2 offene Updates/.test(d.getElementById('sec-upd-status').textContent), 'Kopf nennt die Zahl');
    pruefe(!d.getElementById('sec-upd-einspielen').disabled, '"Alle einspielen" aktiv, wenn etwas offen ist');

    abschnitt('2. Dienste mit altem Programmstand');
    const ns = d.getElementById('sec-upd-neustart');
    const knoepfe = Array.from(ns.querySelectorAll('button[data-dienst]'));
    pruefe(knoepfe.length === 1 && knoepfe[0].getAttribute('data-dienst') === 'cron.service',
           'genau EIN Neustart-Knopf, nur fuer den neustartbaren Dienst', knoepfe.map((b) => b.getAttribute('data-dienst')).join(','));
    pruefe(/dbus\.service/.test(ns.textContent) && /Neustart des Servers/.test(ns.textContent),
           'gesperrter Dienst steht da, mit dem Grund statt eines Knopfs');
    pruefe(/6\.12\.118/.test(ns.textContent), 'neuer Kernel wird genannt');
    knoepfe[0] && knoepfe[0].click();
    await warte();
    const nsRuf = rufe.find((r) => r.pfad === '/api/security/updates/neustart');
    pruefe(nsRuf && nsRuf.methode === 'POST' && JSON.parse(nsRuf.rumpf || '{}').dienst === 'cron.service',
           'Klick schickt POST mit genau diesem Dienst', nsRuf && nsRuf.rumpf);

    abschnitt('3. AIDE: offener Abgleich');
    const ue = d.getElementById('sec-aide-uebernehmen');
    pruefe(ue.style.display !== 'none', 'Knopf "uebernehmen" sichtbar');
    pruefe(ue.getAttribute('data-kennung') === KENNUNG, 'Knopf traegt die gelieferte Kennung');
    const al = d.getElementById('sec-aide-liste');
    pruefe(/Inhalt weicht von Paket foo ab/.test(al.textContent) && /\/usr\/local\/bin\/fremd/.test(al.textContent),
           'Liste nennt Pfad und Grund');
    pruefe(/2 Änderungen nicht erklärt/.test(d.getElementById('sec-aide-status').textContent), 'Kopf nennt die Zahl');

    abschnitt('4. Eingeschleustes HTML bleibt Text');
    pruefe(!al.querySelector('img') && w.__xss === undefined, 'Pfad aus dem Bericht erzeugt kein Element');
    ue.click();
    await warte();
    const ueRuf = rufe.find((r) => r.pfad === '/api/security/aide/uebernehmen');
    pruefe(ueRuf && JSON.parse(ueRuf.rumpf || '{}').kennung === KENNUNG, 'Klick schickt die gesehene Kennung', ueRuf && ueRuf.rumpf);
    pruefe(ueRuf && JSON.parse(ueRuf.rumpf || '{}').nachweis === '123456',
           'Klick schickt den abgefragten Freigabe-Code mit (Befund Q6)', ueRuf && ueRuf.rumpf);
    {
        const vorher = rufe.filter((r) => r.pfad === '/api/security/aide/uebernehmen').length;
        w.prompt = () => null;
        ue.click();
        await warte();
        pruefe(rufe.filter((r) => r.pfad === '/api/security/aide/uebernehmen').length === vorher,
               'Freigabe-Code abgebrochen: kein Aufruf');
        w.prompt = () => '123456';
    }

    abschnitt('4a. Tabelle und Einzeluebernahme');
    const tab = al.querySelector('table');
    const kopf = tab ? Array.from(tab.querySelectorAll('thead th')).map((th) => th.textContent.trim()) : [];
    pruefe(kopf.join('|') === 'Datei|Änderung|Einschätzung der KI', 'Tabelle mit genau drei Spalten: Datei | Änderung | Einschätzung der KI', kopf.join('|'));
    const zeilen = tab ? Array.from(tab.querySelectorAll('tbody tr')) : [];
    pruefe(zeilen.length === AIDE_OFFEN.zustand.offen.length, 'eine Zeile je offenem Eintrag', String(zeilen.length));
    AIDE_OFFEN.zustand.offen.forEach((e, i) => {
        const z = zeilen[i], td = z ? Array.from(z.children) : [];
        pruefe(td.length === 3, 'Zeile ' + (i + 1) + ': drei Zellen', String(td.length));
        pruefe(!!td[0] && td[0].textContent === e.pfad, 'Zeile ' + (i + 1) + ': Spalte 1 ist der Pfad', td[0] && td[0].textContent);
        pruefe(!!td[1] && td[1].textContent.indexOf(e.warum) >= 0 && td[1].textContent.indexOf(e.art === 'neu' ? 'neu' : 'geändert') === 0,
               'Zeile ' + (i + 1) + ': Spalte 2 nennt Art und Grund', td[1] && td[1].textContent);
        pruefe(!!td[2] && td[2].textContent.indexOf(e.ki || 'keine Einschätzung') >= 0,
               'Zeile ' + (i + 1) + ': Spalte 3 nennt die KI-Einschätzung (oder dass es keine gibt)', td[2] && td[2].textContent);
        const kn = z ? z.querySelectorAll('button[data-aide-eintrag]') : [];
        pruefe(kn.length === 1 && kn[0].getAttribute('data-aide-eintrag') === e.id && /Übernehmen/.test(kn[0].textContent),
               'Zeile ' + (i + 1) + ': genau EIN Knopf "Übernehmen" mit dem Abdruck dieser Zeile');
    });
    let gefragt = '';
    w.confirm = (txt) => { gefragt = txt; return false; };
    zeilen[1] && zeilen[1].querySelector('button[data-aide-eintrag]').click();
    await warte();
    pruefe(/\/usr\/local\/bin\/fremd/.test(gefragt), 'Rückfrage nennt den Pfad der Zeile', gefragt);
    pruefe(!rufe.some((r) => r.pfad === '/api/security/aide/eintrag-uebernehmen'), 'Rückfrage abgelehnt: kein Aufruf');
    w.confirm = () => true;
    zeilen[1] && zeilen[1].querySelector('button[data-aide-eintrag]').click();
    await warte();
    const einzelRufe = rufe.filter((r) => r.pfad === '/api/security/aide/eintrag-uebernehmen');
    const er = einzelRufe.length ? JSON.parse(einzelRufe[0].rumpf || '{}') : {};
    pruefe(einzelRufe.length === 1 && einzelRufe[0].methode === 'POST' && er.kennung === KENNUNG && er.eintrag === '00000000000000b2',
           'Klick schickt POST mit Kennung und dem Abdruck GENAU dieser Zeile', einzelRufe.map((r) => r.rumpf).join(' '));
    pruefe(er.nachweis === '123456', 'Einzeluebernahme schickt den Freigabe-Code mit (Befund Q6)', einzelRufe.map((r) => r.rumpf).join(' '));
    {
        w.prompt = () => null;
        zeilen[1] && zeilen[1].querySelector('button[data-aide-eintrag]').click();
        await warte();
        pruefe(rufe.filter((r) => r.pfad === '/api/security/aide/eintrag-uebernehmen').length === 1,
               'Einzeluebernahme: Freigabe-Code abgebrochen, kein Aufruf');
        w.prompt = () => '123456';
    }
    // Alter Zustand ohne Abdruck: keine Zeile darf einen Knopf ohne Ziel tragen
    const OHNE_ID = JSON.parse(JSON.stringify(AIDE_OFFEN));
    OHNE_ID.zustand.offen.forEach((e) => { delete e.id; });
    Object.assign(OHNE_ID.zustand, { angenommen: [{ pfad: '/usr/bin/<s>vorhin</s>', art: 'neu', wer: 'pruefer', zeit: 1795484000 }] });
    w.SecurityIncidents.renderAide(OHNE_ID);
    const al2 = d.getElementById('sec-aide-liste');
    pruefe(al2.querySelectorAll('tbody tr').length === 2 && !al2.querySelector('button[data-aide-eintrag]'),
           'Eintraege ohne Abdruck: Zeilen ja, Knopf nein');
    pruefe(/Einzeln übernommen \(1\)/.test(al2.textContent) && /\/usr\/bin\/<s>vorhin<\/s>/.test(al2.textContent) && !al2.querySelector('s'),
           'einzeln uebernommene stehen eingeklappt unter "Einzeln übernommen", als Text');

    abschnitt('3a. Wechsel offen -> uebernommen im SELBEN Dokument (Weg nach dem Klick)');
    w.SecurityIncidents.renderAide(AIDE_GUT);
    pruefe(d.getElementById('sec-aide-uebernehmen').style.display === 'none',
           'nach der Uebernahme verschwindet der Knopf wieder');
    pruefe(d.getElementById('sec-aide-liste').textContent === '', 'und die Liste der offenen Eintraege');

    abschnitt('3s. Schalter "Integritätsprüfung aktiv" (2026-12-14)');
    {
        const b = baue(antwort(AIDE_OFFEN));
        b.w.SecurityIncidents.onShowUnattended();
        await warte();
        const cb = b.d.getElementById('sec-aide-an');
        pruefe(!!cb && cb.type === 'checkbox', 'Schalter im Markup (Positivkontrolle)');
        if (!cb) bilanz(2);
        pruefe(cb.checked && !cb.disabled, 'Vorgabe: eingeschaltet und bedienbar (Feld "aktiv" fehlt = an)');
        const zahl = (pfad) => b.rufe.filter((r) => r.pfad === pfad).length;
        // Ausschalten: Rueckfrage abgelehnt -> kein Aufruf, Schalter zurueck
        b.w.confirm = () => false;
        cb.checked = false; cb.dispatchEvent(new b.w.Event('change'));
        await warte();
        pruefe(zahl('/api/security/aide/schalten') === 0 && cb.checked, 'Rückfrage abgelehnt: kein Aufruf, Schalter wieder an');
        // Code abgebrochen -> ebenso
        b.w.confirm = () => true; b.w.prompt = () => null;
        cb.checked = false; cb.dispatchEvent(new b.w.Event('change'));
        await warte();
        pruefe(zahl('/api/security/aide/schalten') === 0 && cb.checked, 'Freigabe-Code abgebrochen: kein Aufruf, Schalter wieder an');
        // Mit Code: POST {an:false, nachweis}
        b.w.prompt = () => '123456';
        cb.checked = false; cb.dispatchEvent(new b.w.Event('change'));
        await warte();
        const aus = b.rufe.filter((r) => r.pfad === '/api/security/aide/schalten');
        const ra = aus.length ? JSON.parse(aus[0].rumpf || '{}') : {};
        pruefe(aus.length === 1 && aus[0].methode === 'POST' && ra.an === false && ra.nachweis === '123456',
               'Ausschalten schickt an:false mit Freigabe-Code', aus.map((r) => r.rumpf).join(' '));
        // Ausgeschaltet dargestellt: Zustand, kein "Prüfung starten", keine Liste/Übernahme
        b.w.SecurityIncidents.renderAide(Object.assign({}, AIDE_OFFEN, { aktiv: false }));
        const st = b.d.getElementById('sec-aide-status').textContent;
        pruefe(!cb.checked && /Ausgeschaltet/.test(st), 'ausgeschaltet: Schalter aus, Status sagt es', st);
        pruefe(b.d.getElementById('sec-aide-pruefen').style.display === 'none'
               && b.d.getElementById('sec-aide-uebernehmen').style.display === 'none'
               && b.d.getElementById('sec-aide-liste').textContent === '',
               'ausgeschaltet: kein "Prüfung starten", keine Liste, keine Übernahme');
        // Einschalten: OHNE Code
        let gefragt = 0;
        b.w.prompt = () => { gefragt++; return '123456'; };
        cb.checked = true; cb.dispatchEvent(new b.w.Event('change'));
        await warte();
        const ein = b.rufe.filter((r) => r.pfad === '/api/security/aide/schalten').slice(1);
        const re_ = ein.length ? JSON.parse(ein[0].rumpf || '{}') : {};
        pruefe(ein.length === 1 && re_.an === true && !('nachweis' in re_) && gefragt === 0,
               'Einschalten schickt an:true, ohne Code-Abfrage', ein.map((r) => r.rumpf).join(' '));
        b.w.SecurityIncidents.renderAide(AIDE_OFFEN);
        pruefe(cb.checked && b.d.getElementById('sec-aide-pruefen').style.display !== 'none',
               'wieder eingeschaltet: Schalter an, "Prüfung starten" sichtbar');
        b.w.SecurityIncidents.renderAide(Object.assign({}, AIDE_OFFEN, { eingerichtet: false }));
        pruefe(cb.disabled, 'nicht eingerichtet: Schalter nicht bedienbar');
        b.w.close();
    }

    abschnitt('3b. AIDE: uebernommen');
    ({ w, d, rufe } = baue(antwort(AIDE_GUT)));
    w.SecurityIncidents.onShowUnattended();
    await warte();
    pruefe(d.getElementById('sec-aide-uebernehmen').style.display === 'none', 'uebernommen: kein Knopf');
    pruefe(/neuer Vergleichsstand übernommen/.test(d.getElementById('sec-aide-status').textContent), 'uebernommen: Zustand genannt');

    abschnitt('3c. AIDE: KI-Pruefung und vermerkte Eingriffe (ECHT 2026-12-04)');
    const KI_WARTET = JSON.parse(JSON.stringify(AIDE_OFFEN));
    KI_WARTET.zustand.ki = { stand: 'wartet', n: 2 };
    w.SecurityIncidents.renderAide(KI_WARTET);
    const kst = d.getElementById('sec-aide-status'), kli = d.getElementById('sec-aide-liste');
    pruefe(/KI-Prüfung sieht 2 Änderungen durch/.test(kst.textContent) && !!kst.querySelector('.jv-pkg-spin'),
           'KI-Pruefung laeuft: Text mit drehendem Kreis', kst.innerHTML.slice(0, 160));
    pruefe(!/bitte durchsehen/.test(kst.textContent) && kli.textContent === ''
           && d.getElementById('sec-aide-uebernehmen').style.display === 'none', '…keine Liste, kein Knopf: es gibt nichts zu tun');
    const KI_FERTIG = JSON.parse(JSON.stringify(AIDE_OFFEN));
    Object.assign(KI_FERTIG.zustand, { ki: { stand: 'fertig' },
        ki_frei: [{ pfad: '/var/lib/x/<b>1</b>', ki: 'Zustandsdatei <i>des Dienstes</i>', art: 'neu' }],
        vermerkt: [{ grund: 'Umzug <u>D4</u>', wer: 'admin ip=192.0.2.1', zeit: 1795484000, n: 25, heikel: true,
                     heikle_pfade: ['/etc/fstab'], pfade: ['/srv/a', '/srv/b'] }] });
    KI_FERTIG.zustand.offen[1].ki = 'Programm <s>ohne</s> Beleg';
    w.SecurityIncidents.renderAide(KI_FERTIG);
    const kiZelle = (kli.querySelectorAll('tbody tr')[1] || { children: [] }).children[2];
    pruefe(!!kiZelle && /Programm <s>ohne<\/s> Beleg/.test(kiZelle.textContent) && !kiZelle.querySelector('s'),
           'Einschaetzung steht am offenen Eintrag, in der KI-Spalte, als Text', kiZelle && kiZelle.innerHTML.slice(0, 120));
    const det = Array.from(kli.querySelectorAll('details'));
    pruefe(det.length === 2 && det.every((x) => !x.open), 'Erledigtes steht eingeklappt darunter', String(det.length));
    pruefe(/Vermerkte Eingriffe \(1\)/.test(kli.textContent) && /Umzug <u>D4<\/u>/.test(kli.textContent) && /\/etc\/fstab/.test(kli.textContent)
           && /22 weitere/.test(kli.textContent), 'vermerkter Eingriff: Grund, Pfade, Rest gezaehlt');
    pruefe(/Von der KI-Prüfung erledigt \(1\)/.test(kli.textContent), 'Freigaben der KI-Pruefung sind nachlesbar');
    pruefe(!kli.querySelector('b b, i, u, s'), 'Texte aus Bericht, Vermerk und Modell erzeugen kein Element');
    KI_FERTIG.zustand = Object.assign({}, KI_FERTIG.zustand, { zustand: 'uebernommen', uebernommen_von: 'KI-Prüfung', offen: [], offen_anzahl: 0 });
    w.SecurityIncidents.renderAide(KI_FERTIG);
    pruefe(/übernommen \(von KI-Prüfung\)/.test(kst.textContent) && kli.querySelectorAll('details').length === 2,
           'uebernommen durch die KI-Pruefung: benannt, Erledigtes bleibt nachlesbar', kst.textContent.slice(0, 120));

    abschnitt('4b. Nichts offen');
    ({ w, d, rufe } = baue(Object.assign(antwort(AIDE_GUT), { pakete: [], zurueckgehalten: [] })));
    w.SecurityIncidents.onShowUnattended();
    await warte();
    pruefe(d.getElementById('sec-upd-einspielen').disabled, 'nichts offen: "Alle einspielen" ist aus');
    pruefe(/Keine offenen Updates/.test(d.getElementById('sec-upd-status').textContent), 'nichts offen: so benannt');

    abschnitt('4c. Laufende Vorgaenge: drehender Kreis, kein Statuspunkt (gemeldet 2026-11-25)');
    // Positivkontrolle: die Gestalt gibt es auf jeder Seite (theme.css) und sie dreht
    const THEME = lies('frontend/css/theme.css');
    pruefe(/\.jv-pkg-spin\s*\{[^}]*animation:\s*jv-pkg-spin/.test(THEME) && /@keyframes jv-pkg-spin/.test(THEME),
           'Positivkontrolle: .jv-pkg-spin dreht (theme.css)');
    ({ w, d, rufe } = baue(antwort(AIDE_GUT)));
    w.SecurityIncidents.renderAide({ eingerichtet: true, laeuft: 'dailyaidecheck.service', db: true, zustand: {} });
    const st = d.getElementById('sec-aide-status');
    pruefe(/läuft gerade/.test(st.textContent), 'AIDE laeuft: Text "Die Prüfung läuft gerade" steht da (Positivkontrolle)');
    pruefe(!!st.querySelector('.jv-pkg-spin') && !st.querySelector('.jv-punkt'),
           'AIDE laeuft: drehender Kreis davor, kein Statuspunkt', st.innerHTML.slice(0, 160));
    ({ w, d, rufe } = baue(antwort(AIDE_GUT), 200, '/api/security/unattended'));
    w.SecurityIncidents.loadUnattended(true);   // Knopf "Status prüfen (Trockenlauf)"
    await warte();
    const tl = d.getElementById('sec-unatt-status');
    if (!/Trockenlauf läuft/.test(tl.textContent)) {
        pruefe(false, 'Trockenlauf: Laufmeldung erscheint (Positivkontrolle)', tl.textContent.slice(0, 120));
    } else {
        pruefe(!!tl.querySelector('.jv-pkg-spin'), 'Trockenlauf laeuft: drehender Kreis davor', tl.innerHTML.slice(0, 160));
    }
    ({ w, d, rufe } = baue(antwort(AIDE_OFFEN), 200, '/api/security/updates/einspielen'));
    w.SecurityIncidents.onShowUnattended();
    await warte();
    w.SecurityIncidents.einspielenUpdates();
    await warte();
    const knopf = d.getElementById('sec-upd-einspielen');
    pruefe(knopf.disabled && /werden eingespielt/.test(knopf.textContent) && !!knopf.querySelector('.jv-pkg-spin'),
           'waehrend "Alle einspielen": Knopf gesperrt, Laufmeldung MIT drehendem Kreis', knopf.innerHTML.slice(0, 160));
    ({ w, d, rufe } = baue(antwort(AIDE_GUT), 200, '/api/security/unattended/jetzt'));
    w.SecurityIncidents.jetztUnattended();
    await warte();
    const kasten = d.getElementById('sec-unatt-result');
    pruefe(/werden eingespielt/.test(kasten.textContent) && !!kasten.querySelector('.jv-pkg-spin'),
           'Symbol-Knopf: Laufmeldung im Ergebniskasten MIT drehendem Kreis', kasten.innerHTML.slice(0, 160));
    pruefe(!!d.querySelector('#sec-unatt-jetzt svg, #sec-unatt-jetzt .jv-ico') || d.getElementById('sec-unatt-jetzt').textContent === '',
           'der Symbol-Knopf behaelt sein Symbol (kein Text hineingeschrieben)');

    abschnitt('4d. "Prüfung jetzt starten": Kreis, obwohl systemd den Start noch nicht meldet (ECHT 2026-11-25)');
    // Der Status direkt nach dem Start sagt noch laeuft:'' (start --no-block) –
    // genau dieser Wettlauf zeigte den alten Bericht ohne Kreis.
    ({ w, d, rufe } = baue(antwort(AIDE_OFFEN)));
    const aKnopf = d.getElementById('sec-aide-pruefen'), aMeld = d.getElementById('sec-aide-result');
    pruefe(!!aKnopf && !!aMeld, 'Knopf und Meldungskasten der AIDE-Pruefung im Ausschnitt (Positivkontrolle)');
    if (aKnopf && aMeld) {
        w.SecurityIncidents.aidePruefen();
        await warte();
        pruefe(rufe.some((r) => r.pfad === '/api/security/aide/pruefen' && r.methode === 'POST'), 'Start schickt POST');
        pruefe(/Prüfung gestartet/.test(aMeld.textContent) && !!aMeld.querySelector('.jv-pkg-spin'),
               'Startmeldung MIT drehendem Kreis', aMeld.innerHTML.slice(0, 160));
        const ast = d.getElementById('sec-aide-status');
        pruefe(/läuft gerade/.test(ast.textContent) && !!ast.querySelector('.jv-pkg-spin'),
               'Zustand zeigt "läuft" mit Kreis, obwohl der Status noch keinen Lauf meldet', ast.innerHTML.slice(0, 160));
        pruefe(aKnopf.disabled, 'Knopf waehrend des Laufs gesperrt');
        // Frist abgelaufen, kein Lauf mehr: Startmeldung verschwindet, Knopf wieder frei
        w.SecurityIncidents._aideStart = Date.now() - 10 * 60 * 1000;
        w.SecurityIncidents.renderAide(AIDE_OFFEN);
        pruefe(aMeld.style.display === 'none' && !aMeld.querySelector('.jv-pkg-spin'),
               'nach dem Lauf: Startmeldung weg', aMeld.innerHTML.slice(0, 120));
        pruefe(!aKnopf.disabled && !/läuft gerade/.test(ast.textContent), 'nach dem Lauf: Knopf frei, Bericht steht da');
    }

    abschnitt('5. Ladefehler');
    ({ w, d, rufe } = baue({ ok: false, fehler: 'Broker nicht erreichbar' }, 502));
    w.SecurityIncidents.onShowUnattended();
    await warte();
    pruefe(/nicht ermittelbar/.test(d.getElementById('sec-upd-status').textContent), 'Fehler bleibt als Meldung stehen');
    pruefe(d.getElementById('sec-upd-einspielen').disabled, '"Alle einspielen" ist dann aus');
    const badgeNachFehler = (() => { let n = 0; w.JarvisSettingsBtn = { aktualisiere: () => { n++; } };
        return () => n; })();
    w.SecurityIncidents.loadUpdates();
    await warte();
    pruefe(badgeNachFehler() === 0, 'Ladefehler: Zahnrad-Badge wird NICHT neu abgefragt (nichts Neues belegt)');

    abschnitt('6. Zahnrad-Badge folgt jedem Knopf des Abschnitts (gemeldet 2026-11-26)');
    // Die Badge zaehlt den AIDE-Befund der Serverueberwachung; der Server zieht
    // ihn beim Laden des Abschnitts nach (main._badge_aide_nachziehen). Die
    // Seite muss danach die Badge neu abfragen – sonst steht die alte Zahl bis
    // zum naechsten 60-s-Takt da.
    ({ w, d, rufe } = baue(antwort(AIDE_OFFEN)));
    let badgeRufe = 0;
    w.JarvisSettingsBtn = { aktualisiere: () => { badgeRufe++; } };
    const neuKnopf = d.getElementById('sec-upd-neu');
    pruefe(!!neuKnopf && /Liste aktualisieren/.test(neuKnopf.textContent), 'Knopf "Liste aktualisieren" im Ausschnitt (Positivkontrolle)');
    w.SecurityIncidents.onShowUnattended();
    await warte();
    const nachAnzeige = badgeRufe;
    pruefe(nachAnzeige >= 1, 'Abschnitt geladen: Badge neu abgefragt', 'Aufrufe: ' + nachAnzeige);
    if (neuKnopf) {
        neuKnopf.click();
        await warte();
        pruefe(rufe.filter((r) => r.pfad === '/api/security/updates').length >= 2, '"Liste aktualisieren" laedt neu (Positivkontrolle)');
        pruefe(badgeRufe === nachAnzeige + 1, '"Liste aktualisieren": Badge danach neu abgefragt', 'Aufrufe: ' + badgeRufe);
    }
    const vorUe = badgeRufe;
    d.getElementById('sec-aide-uebernehmen').click();
    await warte();
    pruefe(rufe.some((r) => r.pfad === '/api/security/aide/uebernehmen'), '"Nach Durchsicht übernehmen" schickt POST (Positivkontrolle)');
    pruefe(badgeRufe === vorUe + 1, '"Nach Durchsicht übernehmen": Badge danach neu abgefragt', 'Aufrufe: ' + badgeRufe);
    // Reihenfolge: erst die neue Antwort, dann die Badge – sonst fragte sie,
    // bevor der Server die Ueberwachung nachgezogen hat.
    {
        ({ w, d, rufe } = baue(antwort(AIDE_GUT), 200, '/api/security/updates'));
        let frueh = 0;
        w.JarvisSettingsBtn = { aktualisiere: () => { frueh++; } };
        w.SecurityIncidents.loadUpdates();
        await warte();
        pruefe(frueh === 0, 'solange die Antwort aussteht, wird die Badge NICHT gefragt');
    }

    w.close();
    bilanz();
})().catch((e) => { console.log('  ✗ ABBRUCH: ' + (e && e.stack || e)); bilanz(2); });
