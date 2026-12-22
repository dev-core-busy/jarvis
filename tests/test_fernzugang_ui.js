/* Waechter: Abschnitt "Fernzugang (SSH)" im Sicherheits-Reiter – GEKLICKT, nicht gelesen.
 *
 * Laedt die ECHTE settings.html, die ECHTEN icons.js/i18n.js und fernzugang.js
 * in jsdom. Der Server ist eine fetch-Attrappe mit der ECHTEN Antwortform von
 * GET /api/broker/ssh/status (backend/broker/fernzugang.py::status) und der
 * POST-Endpunkte (backend/main.py::_broker_ssh_aktion).
 *
 * Geprueft:
 *   1. Status: Zeilen als TEXT (nicht nur Farbe), Konten mit Fingerabdruck,
 *      "kommt herein"/"kommt nicht herein", Abzeichen.
 *   2. Anleitung: klappt von selbst auf, wenn niemand herein kaeme; sonst zu.
 *   3. Knoepfe je Zustand: kein Test / Test laeuft (mit Restfrist) / aktiv.
 *   4. Test: Rueckfrage abgelehnt -> KEIN Aufruf; Code-Abfrage abgebrochen ->
 *      KEIN Aufruf; sonst POST mit root_modus aus der Auswahl und dem Code.
 *   5. Verwerfen: ohne Code-Abfrage.
 *   6. Abgewiesener Code: Klartext AM Knopf (kein alert, bleibt stehen).
 *   7. Netze: Wert aus dem Feld, Paketfilter fehlt -> Knopf aus + Hinweis.
 *   8. Schluessel hinterlegen/entfernen (seit 2026-10-20): Kontowahl, Vorschau
 *      mit Fingerabdruck (gegen das ECHTE ssh-keygen gerechnet), Rueckfrage
 *      und Code vor jedem POST, privater/mehrzeiliger Schluessel ohne POST,
 *      Muelleimer je Schluessel; keine Handbefehle mehr in der Anleitung.
 *  12. Dienst-Netze 80/443 (seit 2026-12-10): Feld und Wirkung aus dem Stand,
 *      fremde Quellen als Knopf (abgedeckte gesperrt), Warnungen nur beim
 *      Sperren, POST mit genau aktion/netze/modus/sperren/nachweis – die eigene
 *      Adresse setzt der SERVER, nie die Seite.
 *  13. Gesperrte Netze und Zahnrad-Warnung zu 80/443 (seit 2026-12-17): Knopf
 *      "Sperren" an fremden Netzen und an der Eingabe, Pills mit Muelleimer,
 *      Warnung zuruecksetzen ohne Code (Betreiberentscheid 2026-12-17).
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const fertig = require('./lib/bilanz')({ stumm: true });

const FE = path.resolve(__dirname, '..', 'frontend');
let ok = 0, fail = 0;
function check(text, bedingung, zusatz) {
    if (bedingung) { ok++; console.log('  OK   ' + text); }
    else { fail++; console.log('  FAIL ' + text + (zusatz !== undefined ? '  → ' + zusatz : '')); }
}
function lies(rel) { return fs.readFileSync(path.join(FE, rel), 'utf-8'); }
const warte = (ms) => new Promise(r => setTimeout(r, ms || 0));

function stand(teil) {
    const basis = {
        ok: true,
        sshd: { passwordauthentication: 'yes', kbdinteractiveauthentication: 'no',
                permitrootlogin: 'without-password', permitemptypasswords: 'no', pubkeyauthentication: 'yes' },
        haertung: '', root_modus: 'nein', netze: '',
        konten: [
            { name: 'root', art: 'root', anzahl: 1, zaehlt: false,
              schluessel: [{ bits: 256, fingerabdruck: 'SHA256:rootFP', kommentar: 'root@x', typ: 'ED25519' }] },
            { name: 'admin', art: 'sudo', anzahl: 1, zaehlt: true,
              schluessel: [{ bits: 256, fingerabdruck: 'SHA256:adminFP', kommentar: 'admin@x', typ: 'ED25519' }] },
            { name: 'anna', art: 'sudo', anzahl: 0, zaehlt: false, schluessel: [] },
        ],
        zugang_moeglich: { nein: true, schluessel: true },
        test: { haertung: { laeuft: false, rest_s: null }, netze: { laeuft: false, rest_s: null } },
        firewall_eingerichtet: true, frist_s: 300,
    };
    return Object.assign(basis, teil || {});
}

// Ausschnitt statt der VOLLEN settings.html: SSH-Abschnitt im Sicherheits-Reiter
// und der RDP-Schalter im Profile-Reiter - 24 Aufbauten der ganzen Seite
// kosteten 25 der 36 s (2026-11-22). Der Markup-Abschnitt (Teil 6) liest weiter
// den vollen Text. skripte: true, weil die volle Seite ihre <script>-Tags im DOM
// traegt. Regeln: tests/lib/seite_ausschnitt.js.
const { ausschnitt } = require('./lib/seite_ausschnitt');
const AUSSCHNITT = ausschnitt(lies('settings.html'), ['settings-tab-security', 'settings-tab-profiles'], { skripte: true });

async function seite(status, antworten) {
    const dom = new JSDOM(AUSSCHNITT.html, { url: 'https://localhost/settings', runScripts: 'outside-only' });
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
    const fetchAttrappe = function (url, opt) {
        const pfad = String(url).split('?')[0];
        const methode = (opt && opt.method) || 'GET';
        let body = null;
        try { body = opt && opt.body ? JSON.parse(opt.body) : null; } catch (e) { /* bleibt null */ }
        aufrufe.push({ pfad, methode, body, auth: opt && opt.headers && opt.headers.Authorization });
        let antwort;
        if (pfad === '/api/broker/ssh/status') antwort = aktuell;
        else antwort = (antworten && antworten[pfad]) || { ok: true, meldung: 'erledigt' };
        return Promise.resolve({ ok: true, json: () => Promise.resolve(antwort) });
    };
    w.fetch = fetchAttrappe;
    global.fetch = fetchAttrappe;
    w.__confirm = true; w.__prompt = '123456'; w.__alerts = [];
    w.confirm = () => w.__confirm;
    w.prompt = () => w.__prompt;
    w.alert = (t) => { w.__alerts.push(t); };
    w.eval(lies('js/fernzugang.js'));
    await w.Fernzugang.onShow();
    await warte(5);
    return { dom, w, aufrufe, setzeStatus: (s) => { aktuell = s; } };
}

function sichtbar(w, id) { const el = w.document.getElementById(id); return !!el && el.style.display !== 'none'; }
function text(w, id) { const el = w.document.getElementById(id); return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''; }

(async function () {
    // Positivkontrolle: Abschnitt im echten Markup
    const html = lies('settings.html');
    if (html.indexOf('id="sec-sect-ssh-body"') < 0 || html.indexOf('/static/js/fernzugang.js?v=') < 0) {
        console.log('ABBRUCH: Abschnitt oder Einbindung in settings.html fehlt');
        process.exit(2);
    }

    check('Ausschnitt der Proben: Sicherheits- und Profile-Reiter gefunden (Positivkontrolle)',
          AUSSCHNITT.fehlend.length === 0, AUSSCHNITT.fehlend.join(', '));
    console.log('\n── 1. Status');
    let s = await seite(stand());
    const st = text(s.w, 'sec-ssh-status');
    check('Positivkontrolle: Status gerendert', st.length > 0, st);
    check('Kennwort-Anmeldung als TEXT "erlaubt"', /Anmeldung per Kennwort\s*erlaubt/.test(st), st);
    check('root "nur per Schlüssel"', /Anmeldung als root\s*nur per Schlüssel/.test(st), st);
    check('Netze "aus allen Netzen"', /aus allen Netzen/.test(st), st);
    const kt = text(s.w, 'sec-ssh-konten');
    check('Fingerabdruck admin sichtbar', kt.indexOf('SHA256:adminFP') >= 0, kt);
    check('anna: "kein Schlüssel hinterlegt"', /anna.*kein Schlüssel hinterlegt/.test(kt), kt);
    check('admin "kommt nach der Umstellung herein"', /admin.*kommt nach der Umstellung herein/.test(kt), kt);
    check('root: nur mit root-per-Schlüssel', /root.*nur wenn root per Schlüssel erlaubt ist/.test(kt), kt);
    check('Abzeichen "Kennwort erlaubt"', text(s.w, 'sec-ssh-badge') === 'Kennwort erlaubt', text(s.w, 'sec-ssh-badge'));
    check('Anleitung zu (es kaeme jemand herein)', s.w.document.getElementById('sec-ssh-anleitung').open === false);
    check('Aufruf mit Sitzungstoken', s.aufrufe[0] && s.aufrufe[0].auth === 'Bearer TOKEN');
    s.w.close();

    console.log('\n── 2. Anleitung');
    s = await seite(stand({ zugang_moeglich: { nein: false, schluessel: false },
                             konten: [{ name: 'root', art: 'root', anzahl: 0, zaehlt: false, schluessel: [] }] }));
    check('niemand kaeme herein -> Anleitung offen', s.w.document.getElementById('sec-ssh-anleitung').open === true);
    const anl = text(s.w, 'sec-ssh-anleitung');
    check('Anleitung nennt ssh-keygen und die .pub-Datei', /ssh-keygen -t ed25519/.test(anl) && /id_ed25519\.pub/.test(anl), anl);
    check('Anleitung verlangt keine Handarbeit auf dem Server mehr (ssh-copy-id, chmod, authorized_keys)',
          !/ssh-copy-id|chmod|authorized_keys/.test(anl), anl);
    check('Anleitung warnt vor dem privaten Schlüssel', /privaten/.test(anl), anl);
    s.w.close();

    console.log('\n── 3. Knoepfe je Zustand');
    s = await seite(stand());
    check('kein Test: "abschalten (Test)" sichtbar', sichtbar(s.w, 'sec-ssh-h-test'));
    check('kein Test: Bestaetigen/Verwerfen/Aus verborgen',
          !sichtbar(s.w, 'sec-ssh-h-ok') && !sichtbar(s.w, 'sec-ssh-h-weg') && !sichtbar(s.w, 'sec-ssh-h-aus'));
    s.w.close();
    s = await seite(stand({ test: { haertung: { laeuft: true, rest_s: 200 }, netze: { laeuft: false, rest_s: null } } }));
    check('Test laeuft: Bestaetigen + Verwerfen sichtbar, Test verborgen',
          sichtbar(s.w, 'sec-ssh-h-ok') && sichtbar(s.w, 'sec-ssh-h-weg') && !sichtbar(s.w, 'sec-ssh-h-test'));
    check('Restfrist als Text (3:20)', /Rücknahme in 3:[12]\d/.test(text(s.w, 'sec-ssh-h-frist')), text(s.w, 'sec-ssh-h-frist'));
    check('Abzeichen fordert zum Bestaetigen auf', /bestätigen/.test(text(s.w, 'sec-ssh-badge')));
    check('Auswahl root gesperrt waehrend des Tests',
          [].every.call(s.w.document.querySelectorAll('input[name="sec-ssh-root"]'), i => i.disabled));
    s.w.close();
    s = await seite(stand({ haertung: 'an', root_modus: 'schluessel',
                            sshd: { passwordauthentication: 'no', kbdinteractiveauthentication: 'no', permitrootlogin: 'prohibit-password' } }));
    check('aktiv: nur "wieder erlauben" sichtbar',
          sichtbar(s.w, 'sec-ssh-h-aus') && !sichtbar(s.w, 'sec-ssh-h-test') && !sichtbar(s.w, 'sec-ssh-h-ok'));
    check('aktiv: gespeicherter root-Modus ausgewaehlt',
          s.w.document.querySelector('input[name="sec-ssh-root"]:checked').value === 'schluessel');
    check('aktiv: Abzeichen "nur Schlüssel"', text(s.w, 'sec-ssh-badge') === 'nur Schlüssel');
    s.w.close();

    console.log('\n── 4. Test starten');
    s = await seite(stand());
    s.w.__confirm = false;
    s.w.document.getElementById('sec-ssh-h-test').click();
    await warte(10);
    check('Rueckfrage abgelehnt -> kein POST', !s.aufrufe.some(a => a.methode === 'POST'));
    s.w.__confirm = true; s.w.__prompt = null;
    s.w.document.getElementById('sec-ssh-h-test').click();
    await warte(10);
    check('Code-Abfrage abgebrochen -> kein POST', !s.aufrufe.some(a => a.methode === 'POST'));
    s.w.__prompt = '12 34 56';
    s.w.document.querySelector('input[name="sec-ssh-root"][value="schluessel"]').checked = true;
    s.w.document.getElementById('sec-ssh-h-test').click();
    await warte(20);
    const p = s.aufrufe.find(a => a.methode === 'POST');
    check('POST an /api/broker/ssh/haertung', p && p.pfad === '/api/broker/ssh/haertung', p && p.pfad);
    check('…mit aktion=test, root_modus aus der Auswahl, Code nur Ziffern',
          p && p.body.aktion === 'test' && p.body.root_modus === 'schluessel' && p.body.nachweis === '123456',
          p && JSON.stringify(p.body));
    check('…danach Zustand neu geholt', s.aufrufe.filter(a => a.pfad === '/api/broker/ssh/status').length >= 2);
    s.w.close();

    console.log('\n── 5. Verwerfen ohne Code');
    s = await seite(stand({ test: { haertung: { laeuft: true, rest_s: 100 }, netze: { laeuft: false, rest_s: null } } }));
    let gefragt = false;
    s.w.prompt = () => { gefragt = true; return '111111'; };
    s.w.document.getElementById('sec-ssh-h-weg').click();
    await warte(20);
    const pv = s.aufrufe.find(a => a.methode === 'POST');
    check('verwerfen: POST ohne Code-Abfrage', pv && pv.body.aktion === 'verwerfen' && !gefragt && !('nachweis' in pv.body),
          pv && JSON.stringify(pv.body));
    s.w.close();

    console.log('\n── 6. Abgewiesener Code');
    s = await seite(stand(), { '/api/broker/ssh/haertung': { ok: false, grund: 'nachweis_falsch', error: 'x' } });
    s.w.document.getElementById('sec-ssh-h-test').click();
    await warte(20);
    const res = s.w.document.getElementById('sec-ssh-h-result');
    check('Klartext am Knopf', res.style.display !== 'none' && /falsch oder abgelaufen/.test(res.textContent), res.textContent);
    check('…als Fehler gekennzeichnet', res.classList.contains('fehler'));
    check('…kein alert', s.w.__alerts.length === 0);
    await warte(50);
    check('…bleibt stehen (verschwindet nicht von selbst)', res.style.display !== 'none' && res.textContent.length > 0);
    s.w.close();

    console.log('\n── 7. Netze');
    s = await seite(stand({ netze: '198.51.100.0/24' }));
    const feld = s.w.document.getElementById('sec-ssh-netze');
    check('gespeicherte Netze im (versteckten) Wert', feld.value === '198.51.100.0/24', feld.value);
    check('…und als Eintrag in der Liste', /198\.51\.100\.0\/24/.test(text(s.w, 'sec-ssh-netze-liste')));
    const neu = s.w.document.getElementById('sec-ssh-netz-neu');
    neu.value = '192.0.2.0/24'; s.w.document.getElementById('sec-ssh-netz-add').click();
    neu.value = '10.0.0.0/8'; s.w.document.getElementById('sec-ssh-netz-add').click();
    s.w.document.getElementById('sec-ssh-n-test').click();
    await warte(20);
    const pn = s.aufrufe.find(a => a.methode === 'POST');
    check('POST /api/broker/ssh/netze mit der Liste des Helfers und Code',
          pn && pn.pfad === '/api/broker/ssh/netze'
          && pn.body.netze === '198.51.100.0/24 192.0.2.0/24 10.0.0.0/8'
          && pn.body.nachweis === '123456', pn && JSON.stringify(pn));
    s.w.close();
    s = await seite(stand({ firewall_eingerichtet: false }));
    check('Paketfilter fehlt: Knopf gesperrt', s.w.document.getElementById('sec-ssh-n-test').disabled === true);
    check('…mit Hinweis auf die Konsole', /Konsole/.test(text(s.w, 'sec-ssh-n-result')), text(s.w, 'sec-ssh-n-result'));
    s.w.close();
    s = await seite(stand({ test: { haertung: { laeuft: false, rest_s: null }, netze: { laeuft: true, rest_s: 250 } } }));
    check('Netze-Test laeuft: Bestaetigen + Verwerfen sichtbar',
          sichtbar(s.w, 'sec-ssh-n-ok') && sichtbar(s.w, 'sec-ssh-n-weg') && !sichtbar(s.w, 'sec-ssh-n-test'));
    s.w.close();

    console.log('\n── 9. Maus-Helfer "Erlaubte Netze"');
    const vsStand = () => stand({
        netze: '', deine_adresse: '203.0.113.7',
        vorschlaege: {
            lokal: [{ netz: '198.51.100.0/22', schnittstelle: 'ens192' }],
            tailscale: true,
            anmeldungen: [
                { ip: '203.0.113.7', anzahl: 12, zuletzt: '2026-10-06T14:58:30+02:00', konten: ['root'] },
                { ip: '192.0.2.44', anzahl: 3, zuletzt: '2026-10-01T09:00:00+02:00', konten: ['kollege'] },
            ],
        },
    });
    s = await seite(vsStand());
    const W = s.w, D = W.document;
    const liste = () => text(W, 'sec-ssh-netze-liste');
    const wert = () => D.getElementById('sec-ssh-netze').value;
    const knopfFuer = (netz) => D.querySelector('#sec-ssh-netze-vorschlaege [data-netz-dazu="' + netz + '"]');
    check('leer: "Keine Einschränkung" sichtbar', /Keine Einschränkung/.test(liste()), liste());
    check('keine Warnung, solange nichts eingeschraenkt ist', !sichtbar(W, 'sec-ssh-netze-warnung'));
    const vs = D.querySelectorAll('#sec-ssh-netze-vorschlaege [data-netz-dazu]');
    check('Vorschlaege: eigene Adresse (= SSH-Herkunft zusammengefasst), zweite SSH-Herkunft, Tailscale, Server-Netz',
          vs.length === 4 && !!knopfFuer('203.0.113.7/32') && !!knopfFuer('192.0.2.44/32')
          && !!knopfFuer('100.64.0.0/10') && !!knopfFuer('198.51.100.0/22'),
          [].map.call(vs, b => b.getAttribute('data-netz-dazu')).join(' '));
    const deinKnopf = knopfFuer('203.0.113.7/32');
    check('…eigene Adresse nennt beide Gruende (Weboberflaeche + 12× SSH, Konto)',
          /deine aktuelle Adresse/.test(deinKnopf.textContent) && /12× per SSH angemeldet \(root\)/.test(deinKnopf.textContent),
          deinKnopf.textContent);
    deinKnopf.click();
    check('Klick auf Vorschlag: Eintrag erscheint', /203\.0\.113\.7\/32/.test(liste()) && wert() === '203.0.113.7/32', wert());
    check('…Vorschlag ist danach "enthalten" und gesperrt',
          knopfFuer('203.0.113.7/32').disabled && /enthalten/.test(knopfFuer('203.0.113.7/32').textContent));
    check('…Hinweis "noch nicht übernommen"', /Noch nicht übernommen/.test(text(W, 'sec-ssh-netze-warnung')));
    check('…Warnung nennt die zweite SSH-Herkunft, die jetzt ausgesperrt waere',
          /192\.0\.2\.44/.test(text(W, 'sec-ssh-netze-warnung')) && !/Deine aktuelle Adresse/.test(text(W, 'sec-ssh-netze-warnung')),
          text(W, 'sec-ssh-netze-warnung'));
    knopfFuer('198.51.100.0/22').click();
    check('Server-Netz hinzugefuegt', wert() === '203.0.113.7/32 198.51.100.0/22', wert());

    const neuF = D.getElementById('sec-ssh-netz-neu'), umf = D.getElementById('sec-ssh-netz-praefix');
    neuF.value = '192.0.2.77'; umf.value = 'klein';
    D.getElementById('sec-ssh-netz-add').click();
    check('eingetippt + "ihr Netz": 192.0.2.77 -> 192.0.2.0/24', / 192\.0\.2\.0\/24$/.test(wert()) && neuF.value === '', wert());
    check('…deckt die zweite SSH-Herkunft ab: Vorschlag "enthalten", Warnung weg',
          knopfFuer('192.0.2.44/32').disabled && !/192\.0\.2\.44/.test(text(W, 'sec-ssh-netze-warnung')));
    neuF.value = '2001:db8:0:0:0:0:0:1'; umf.value = 'gross';
    neuF.dispatchEvent(new W.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    check('IPv6 wird abgewiesen: Meldung "Keine gültige IPv4-Adresse", kein Eintrag',
          /Keine gültige IPv4-Adresse/.test(text(W, 'sec-ssh-netz-fehler')) && !/:/.test(wert()), text(W, 'sec-ssh-netz-fehler') + ' | ' + wert());
    neuF.value = '10.20.30.40'; umf.value = 'gross';
    neuF.dispatchEvent(new W.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    check('per Enter, "großes Netz" -> 10.20.0.0/16', / 10\.20\.0\.0\/16$/.test(wert()), wert());
    neuF.value = '300.1.1.1'; umf.value = 'einzeln';
    D.getElementById('sec-ssh-netz-add').click();
    check('ungueltige Adresse: Meldung, kein Eintrag',
          /Keine gültige/.test(text(W, 'sec-ssh-netz-fehler')) && !/300\.1\.1\.1/.test(wert()), text(W, 'sec-ssh-netz-fehler'));
    check('…und die Eingabe bleibt zum Korrigieren stehen', neuF.value === '300.1.1.1');
    neuF.value = '198.51.100.5/22';
    D.getElementById('sec-ssh-netz-add').click();
    check('doppelt (nach Normierung): "Schon enthalten"', /Schon enthalten: 198\.51\.100\.0\/22/.test(text(W, 'sec-ssh-netz-fehler')),
          text(W, 'sec-ssh-netz-fehler'));
    const weg = D.querySelector('#sec-ssh-netze-liste [data-netz-weg="203.0.113.7/32"]');
    check('Entfernen-Knopf traegt das Muelleimer-Symbol (SVG, kein Emoji)',
          weg && !!weg.querySelector('svg') && !/[\u{1F300}-\u{1FAFF}]/u.test(weg.textContent));
    weg.click();
    check('Mülleimer entfernt den Eintrag', !/203\.0\.113\.7/.test(wert()), wert());
    check('…und jetzt warnt der Helfer: eigene Adresse nicht enthalten',
          /Deine aktuelle Adresse 203\.0\.113\.7 ist nicht enthalten/.test(text(W, 'sec-ssh-netze-warnung')));

    // Ein Nachladen des Zustands (Aktualisieren) verwirft die angefangene Liste NICHT
    await W.Fernzugang.laden();
    check('Aktualisieren behaelt die noch nicht übernommene Liste', / 10\.20\.0\.0\/16$/.test(wert()), wert());
    // Nach erfolgreichem Test zeigt die Liste den Stand des Servers
    s.setzeStatus(stand({ netze: '192.0.2.0/24', deine_adresse: '203.0.113.7',
                          vorschlaege: { lokal: [], tailscale: false, anmeldungen: [] } }));
    D.getElementById('sec-ssh-n-test').click();
    await warte(30);
    check('nach dem Test: Liste = Stand des Servers', wert() === '192.0.2.0/24', wert());
    check('…und kein "noch nicht übernommen" mehr', !/Noch nicht übernommen/.test(text(W, 'sec-ssh-netze-warnung')));
    s.w.close();

    // Rechenhelfer direkt
    s = await seite(stand());
    const R = s.w.Fernzugang._rechnen;
    check('normieren: 10.1.2.3/8 -> 10.0.0.0/8', R.netzNormieren('10.1.2.3/8').text === '10.0.0.0/8');
    check('normieren: einzeln -> /32', R.netzNormieren('192.0.2.9').text === '192.0.2.9/32');
    check('normieren: IPv6 gilt als ungueltig (::1, 2001:db8::/48)', !R.netzNormieren('::1') && !R.netzNormieren('2001:db8::/48'));
    check('enthaelt: Tailscale-Adresse im CGNAT-Netz', R.enthaelt('100.64.0.0/10', '100.64.12.34'));
    check('enthaelt nicht: Nachbarnetz', !R.enthaelt('192.0.2.0/24', '192.0.3.1'));
    check('enthaelt: IPv6 nie', !R.enthaelt('2001:db8::/48', '2001:db8:0:ffff::1') && !R.enthaelt('0.0.0.0/0', '::ffff:1.2.3.4'));
    check('ungueltig: 1.2.3, 1.2.3.4/33, a::b::c', !R.netzNormieren('1.2.3') && !R.netzNormieren('1.2.3.4/33') && !R.netzNormieren('a::b::c'));
    s.w.close();

    console.log('\n── 8. Schluessel hinterlegen / entfernen');
    const sek = html.slice(html.indexOf('id="sec-sect-ssh-hdr"'), html.indexOf('id="sec-sect-rem-box"'));
    check('Positivkontrolle: Abschnitt geschnitten', sek.length > 1000 && sek.indexOf('sec-ssh-netze') > 0);
    check('Eingabefeld und Datei-Feld im Abschnitt', /<textarea[^>]*id="sec-ssh-schl-text"/.test(sek) && /type="file"[^>]*id="sec-ssh-schl-datei"|id="sec-ssh-schl-datei"[^>]*type="file"/.test(sek));
    const js = lies('js/fernzugang.js').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    const ziele = js.match(/['"]\/api\/[^'"]+['"]/g) || [];
    // Seit 2026-11-17 zusaetzlich der RDP-Schalter (window.RdpSchalter, Abschnitt 10),
    // seit 2026-11-29 die Fehlanmeldungen (Zustand der Ueberwachung + Zuruecksetzen, Abschnitt 11),
    // seit 2026-12-10 die Dienst-Netze (Abschnitt 12)
    check('fernzugang.js ruft nur ssh/(status|haertung|netze|schluessel|fehlversuche-zuruecksetzen), dienst/(netze|warnung-zuruecksetzen), rdp(/status) und den Ueberwachungszustand',
          ziele.length > 0 && ziele.every(z => /\/api\/(broker\/(ssh\/(status|haertung|netze|schluessel|fehlversuche-zuruecksetzen)|dienst\/(netze|warnung-zuruecksetzen)|rdp(\/status)?)|system\/ueberwachung)['"]/.test(z)), ziele.join(' '));

    // Testschluessel: ECHTES ed25519-Paar, Fingerabdruck vom ECHTEN ssh-keygen
    const cp = require('child_process'), os = require('os'), nc = require('crypto');
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'jv_fz_ui_'));
    let pub = '', fpEcht = '', privat = '';
    try {
        cp.execFileSync('ssh-keygen', ['-q', '-t', 'ed25519', '-N', '', '-C', 'ich@rechner', '-f', path.join(tmp, 'k')]);
        pub = fs.readFileSync(path.join(tmp, 'k.pub'), 'utf-8').trim();
        privat = fs.readFileSync(path.join(tmp, 'k'), 'utf-8');
        fpEcht = cp.execFileSync('ssh-keygen', ['-lf', path.join(tmp, 'k.pub')]).toString().split(/\s+/)[1] || '';
    } catch (e) { /* unten als Abbruch */ }
    fs.rmSync(tmp, { recursive: true, force: true });
    if (!/^SHA256:/.test(fpEcht) || !pub) { console.log('ABBRUCH: ssh-keygen nicht nutzbar (Messaufbau)'); process.exit(2); }

    s = await seite(stand());
    const W8 = s.w, D8 = W8.document;
    // jsdom bringt kein WebCrypto mit – die ECHTE Implementierung aus Node einsetzen
    if (!(W8.crypto && W8.crypto.subtle)) Object.defineProperty(W8, 'crypto', { value: nc.webcrypto, configurable: true });
    const schlWahl = D8.getElementById('sec-ssh-schl-konto');
    check('Kontowahl: die angezeigten Konten', schlWahl && Array.from(schlWahl.options).map(o => o.value).join(',') === 'root,admin,anna',
          schlWahl && Array.from(schlWahl.options).map(o => o.value).join(','));
    check('Kontowahl: vorbelegt mit dem ersten Nicht-root-Konto', schlWahl && schlWahl.value === 'admin', schlWahl && schlWahl.value);
    const muell = D8.querySelectorAll('#sec-ssh-konten [data-schl-weg]');
    check('Muelleimer je Schluessel (2), mit Symbol statt Emoji',
          muell.length === 2 && Array.from(muell).every(b => b.querySelector('.jv-ico-trash')), muell.length);

    const schlFeld = D8.getElementById('sec-ssh-schl-text');
    schlFeld.value = pub;
    await W8.Fernzugang.schluesselVorschau();
    const vor = text(W8, 'sec-ssh-schl-vorschau');
    const fpVor = (/SHA256:[A-Za-z0-9+/=]+/.exec(vor) || [''])[0];
    check('Vorschau: Fingerabdruck = ssh-keygen -lf (gleich, nicht nur enthalten)', fpVor === fpEcht, fpVor + ' / ' + fpEcht);

    const bestaetigt = [];
    W8.confirm = (t) => { bestaetigt.push(t); return W8.__confirm; };
    const posts = () => s.aufrufe.filter(a => a.pfad === '/api/broker/ssh/schluessel');
    W8.__confirm = false;
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('Rueckfrage abgelehnt -> KEIN Aufruf', posts().length === 0);
    check('Rueckfrage nennt Konto und Fingerabdruck', /als admin anmelden/.test(bestaetigt[0] || '') && (bestaetigt[0] || '').indexOf(fpEcht) >= 0, bestaetigt[0]);
    W8.__confirm = true; W8.__prompt = null;
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('Code-Abfrage abgebrochen -> KEIN Aufruf', posts().length === 0);
    W8.__prompt = '123456';
    schlWahl.value = 'anna';
    await W8.Fernzugang.schluesselHinzu(); await warte(30);
    const p1 = posts()[0] || {};
    check('POST hinzufuegen mit Konto, Schluessel und Code',
          p1.body && p1.body.aktion === 'hinzufuegen' && p1.body.konto === 'anna' && p1.body.schluessel === pub && p1.body.nachweis === '123456',
          JSON.stringify(p1.body));
    check('nach Erfolg: Feld geleert, Ergebnis am Knopf', schlFeld.value === '' && sichtbar(W8, 'sec-ssh-schl-result'), schlFeld.value);

    const vorher = posts().length;
    schlFeld.value = privat;
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('privater Schluessel: Warnung, KEIN Aufruf', /PRIVATER/.test(text(W8, 'sec-ssh-schl-vorschau')) && posts().length === vorher,
          text(W8, 'sec-ssh-schl-vorschau'));
    schlFeld.value = pub + '\n' + pub;
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('zwei Zeilen: Warnung, KEIN Aufruf', /genau einen/.test(text(W8, 'sec-ssh-schl-vorschau')) && posts().length === vorher);
    schlFeld.value = 'command="/bin/sh" ' + pub;
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('Optionen vor dem Schluessel: Warnung, KEIN Aufruf', /Kein unterstützter/.test(text(W8, 'sec-ssh-schl-vorschau')) && posts().length === vorher);
    schlFeld.value = '';
    await W8.Fernzugang.schluesselHinzu(); await warte(10);
    check('leer: Hinweis am Knopf, KEIN Aufruf', /zuerst einen öffentlichen Schlüssel/.test(text(W8, 'sec-ssh-schl-result')) && posts().length === vorher);

    // Entfernen per Muelleimer
    W8.__confirm = false;
    D8.querySelector('#sec-ssh-konten [data-schl-weg="SHA256:adminFP"]').click(); await warte(10);
    check('Entfernen abgelehnt -> KEIN Aufruf', posts().length === vorher);
    W8.__confirm = true;
    D8.querySelector('#sec-ssh-konten [data-schl-weg="SHA256:adminFP"]').click(); await warte(30);
    const p2 = posts()[vorher] || {};
    check('POST entfernen mit Konto, Fingerabdruck und Code',
          p2.body && p2.body.aktion === 'entfernen' && p2.body.konto === 'admin' && p2.body.fingerabdruck === 'SHA256:adminFP' && p2.body.nachweis === '123456',
          JSON.stringify(p2.body));
    check('Ergebnis des Entfernens direkt unter der Liste', sichtbar(W8, 'sec-ssh-konten-result'));
    s.w.close();

    // Abgewiesener Code: Klartext am Knopf
    s = await seite(stand(), { '/api/broker/ssh/schluessel': { ok: false, grund: 'nachweis_falsch', error: 'x' } });
    if (!(s.w.crypto && s.w.crypto.subtle)) Object.defineProperty(s.w, 'crypto', { value: nc.webcrypto, configurable: true });
    s.w.document.getElementById('sec-ssh-schl-text').value = pub;
    await s.w.Fernzugang.schluesselHinzu(); await warte(30);
    check('abgewiesener Code: Klartext am Knopf', /Freigabe-Code ist falsch/.test(text(s.w, 'sec-ssh-schl-result')), text(s.w, 'sec-ssh-schl-result'));
    s.w.close();

    // ════════════════════════════════════════════════════════════════════
    // Seit 2026-11-28 im Container "Firewall" (vorher System-Einstellungen).
    // Geschnitten vom Koerper des Containers bis zum Kopf des naechsten.
    console.log('\n── 10. RDP erlauben (KI & System → Firewall)');
    const _fwA = html.indexOf('id="prof-sect-fw-body"'), _fwE = html.indexOf('id="prof-sect-mail-hdr"');
    const tun = (_fwA > 0 && _fwE > _fwA) ? html.slice(_fwA, _fwE) : '';
    check('Positivkontrolle: Container Firewall geschnitten', tun.length > 1000 && tun.indexOf('sec-egress-setup') > 0 && tun.indexOf('af-status') > 0);
    check('Schalter liegt in KI & System → Firewall', /<input[^>]*id="rdp-erlaubt"/.test(tun));
    check('Schalter im Markup NICHT vorbelegt (Vorgabe aus)', !/<input[^>]*id="rdp-erlaubt"[^>]*\bchecked\b/.test(tun));
    check('Beschriftung "RDP erlauben" mit i18n-Key', /data-i18n="rdp.schalter">RDP erlauben</.test(tun));
    const appJs = lies('js/app.js').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    check('app.js verdrahtet den Schalter beim Klick UND beim Standard-Reiter',
          (appJs.match(/window\.RdpSchalter\.onShow\(\)/g) || []).length === 2);

    function rdpStand(teil) {
        return Object.assign({ ok: true, erlaubt: false, installiert: true, aktiv: false,
                               freigegeben: false, firewall_eingerichtet: true, port: 3389 }, teil || {});
    }
    async function rdpSeite(st, post) {
        const antw = { '/api/broker/rdp/status': st };
        if (post) antw['/api/broker/rdp'] = post;
        const r = await seite(stand(), antw);
        r.w.__prompts = 0;
        const altPrompt = r.w.prompt;
        r.w.prompt = function () { r.w.__prompts++; return altPrompt(); };
        await r.w.RdpSchalter.onShow(); await warte(10);
        r.cb = r.w.document.getElementById('rdp-erlaubt');
        r.rposts = () => r.aufrufe.filter(a => a.pfad === '/api/broker/rdp' && a.methode === 'POST');
        r.klick = async (wert) => { r.cb.checked = wert; r.cb.dispatchEvent(new r.w.Event('change')); await warte(30); };
        return r;
    }

    s = await rdpSeite(rdpStand());
    check('Positivkontrolle: Status abgefragt', s.aufrufe.some(a => a.pfad === '/api/broker/rdp/status'));
    check('aus: Schalter aus und bedienbar', s.cb.checked === false && s.cb.disabled === false);
    check('aus: Text "Nicht erlaubt"', /^Nicht erlaubt – der Dienst ist angehalten/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    check('aus: kein "Jetzt schließen"', !sichtbar(s.w, 'rdp-schliessen'));
    // Einschalten: Rueckfrage abgelehnt
    s.w.__confirm = false;
    await s.klick(true);
    check('an, Rückfrage abgelehnt -> KEIN Aufruf, Schalter zurück', s.rposts().length === 0 && s.cb.checked === false);
    // Code-Abfrage abgebrochen
    s.w.__confirm = true; s.w.__prompt = null;
    await s.klick(true);
    check('an, Code abgebrochen -> KEIN Aufruf, Schalter zurück', s.rposts().length === 0 && s.cb.checked === false);
    // Mit Code
    s.w.__prompt = '123456';
    await s.klick(true);
    const pa = s.rposts()[0] || {};
    check('an -> POST {aktion:an, nachweis}', pa.body && pa.body.aktion === 'an' && pa.body.nachweis === '123456', JSON.stringify(pa.body));
    check('nach dem POST Zustand neu geladen', s.aufrufe.filter(a => a.pfad === '/api/broker/rdp/status').length >= 2);
    check('Ergebnis am Schalter', /RDP ist erlaubt/.test(text(s.w, 'rdp-result')), text(s.w, 'rdp-result'));
    s.w.close();

    // Ausschalten ohne Code
    s = await rdpSeite(rdpStand({ erlaubt: true, aktiv: true, freigegeben: true }));
    check('an: Schalter an', s.cb.checked === true);
    check('an: Text "Erlaubt – der Dienst läuft, Port 3389"', /^Erlaubt – der Dienst läuft, Port 3389/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    const promptsVorher = s.w.__prompts;
    await s.klick(false);
    const pb = s.rposts()[0] || {};
    check('aus -> POST {aktion:aus} OHNE Code-Abfrage',
          pb.body && pb.body.aktion === 'aus' && !('nachweis' in pb.body) && s.w.__prompts === promptsVorher, JSON.stringify(pb.body));
    s.w.close();

    // Nicht erlaubt, aber noch erreichbar (Altstand) -> Knopf "Jetzt schließen"
    s = await rdpSeite(rdpStand({ aktiv: true, freigegeben: true }));
    check('Altstand: Hinweis "noch erreichbar"', /noch erreichbar/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    check('Altstand: "Jetzt schließen" sichtbar', sichtbar(s.w, 'rdp-schliessen'));
    s.w.document.getElementById('rdp-schliessen').click(); await warte(30);
    check('"Jetzt schließen" -> POST aus', (s.rposts()[0] || {}).body && s.rposts()[0].body.aktion === 'aus');
    s.w.close();

    // Ohne xrdp: Schalter gesperrt
    s = await rdpSeite(rdpStand({ installiert: false }));
    check('ohne xrdp: Schalter gesperrt + Grund', s.cb.disabled === true && /nicht installiert|kein Remote-Desktop-Dienst/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    s.w.close();

    // Filter nicht eingerichtet: "unbekannt" wird nicht zu "geschlossen"
    s = await rdpSeite(rdpStand({ erlaubt: true, aktiv: true, freigegeben: null, firewall_eingerichtet: false }));
    check('ohne Filter: kein "geschlossen", sondern "keine Firewall"', /keine Firewall eingerichtet/.test(text(s.w, 'rdp-status')) && !/geschlossen/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    s.w.close();

    // Filter eingerichtet, Regelsatz aber nicht lesbar: weder "geschlossen" noch "erreichbar"
    s = await rdpSeite(rdpStand({ erlaubt: true, aktiv: true, freigegeben: null, firewall_eingerichtet: true }));
    check('Regelsatz unlesbar: "ließ sich nicht prüfen", nichts behauptet',
          /ließ sich nicht prüfen/.test(text(s.w, 'rdp-status')) && !/geschlossen|erreichbar/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    s.w.close();

    // Erlaubt, aber Filter hält zu
    s = await rdpSeite(rdpStand({ erlaubt: true, aktiv: true, freigegeben: false }));
    check('erlaubt, Filter zu: eigener Hinweis', /hält Port 3389 noch geschlossen/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    s.w.close();

    // Abgewiesener Code: Klartext am Schalter, Schalter zeigt wieder den Serverstand
    s = await rdpSeite(rdpStand(), { ok: false, grund: 'nachweis_falsch', error: 'x' });
    await s.klick(true);
    check('abgewiesener Code: Klartext am Schalter', /Freigabe-Code ist falsch/.test(text(s.w, 'rdp-result')), text(s.w, 'rdp-result'));
    check('abgewiesener Code: Schalter wieder aus (Serverstand)', s.cb.checked === false);
    check('kein alert', s.w.__alerts.length === 0);
    s.w.close();

    // Statusfehler
    s = await rdpSeite({ ok: false, error: 'Broker nicht erreichbar' });
    check('Status nicht abfragbar: Schalter gesperrt + Text', s.cb.disabled === true && /ließ sich nicht abfragen/.test(text(s.w, 'rdp-status')), text(s.w, 'rdp-status'));
    s.w.close();

    console.log('\n── 11. Fehlgeschlagene Anmeldungen zuruecksetzen (2026-11-29)');
    const UE_URL = '/api/system/ueberwachung', ZURUECK = '/api/broker/ssh/fehlversuche-zuruecksetzen';
    const ueMit = (werte, extra) => Object.assign({ ok: true, eingerichtet: true, stufe: 'warnung', befunde: [
        { id: 'in_drop', art: 'in_drop', stufe: 'info', text: 'x', werte: { anzahl: 3 } },
        { id: 'ssh', art: 'ssh_fehl', stufe: 'warnung', text: 'roh', seit: 1800000000,
          werte: Object.assign({ anzahl: 8, ip: '198.51.100.15', user: 'admin', zuletzt: 1800000000 }, werte || {}) }] }, extra || {});
    const markup = sek.indexOf('id="sec-ssh-fehl"') > 0 && /id="sec-ssh-fehl-weg"[^>]*data-i18n="security\.ssh_fehl_weg"/.test(sek);
    check('Markup: Anzeige und Knopf "Warnung zurücksetzen" im Abschnitt Fernzugang (SSH)', markup);
    // Positivkontrolle: ohne Befund steht "keine", der Knopf fehlt
    s = await seite(stand(), { [UE_URL]: { ok: true, eingerichtet: true, stufe: 'ok', befunde: [] } });
    check('Positivkontrolle: Zustand der Ueberwachung abgerufen', s.aufrufe.some(a => a.pfad === UE_URL && a.auth === 'Bearer TOKEN'));
    check('ohne Befund: "Keine fehlgeschlagenen Anmeldungen", kein Knopf',
          /Keine fehlgeschlagenen Anmeldungen/.test(text(s.w, 'sec-ssh-fehl')) && !sichtbar(s.w, 'sec-ssh-fehl-weg'), text(s.w, 'sec-ssh-fehl'));
    s.w.close();
    s = await seite(stand(), { [UE_URL]: { ok: true, eingerichtet: false, stufe: 'ok', befunde: [] } });
    check('nicht eingerichtet: gesagt, kein Knopf',
          /nicht eingerichtet/.test(text(s.w, 'sec-ssh-fehl')) && !sichtbar(s.w, 'sec-ssh-fehl-weg'), text(s.w, 'sec-ssh-fehl'));
    s.w.close();
    s = await seite(stand(), { [UE_URL]: { ok: false, error: 'x' } });
    check('Zustand nicht abrufbar: gesagt (keine Entwarnung), kein Knopf',
          /nicht abrufbar/.test(text(s.w, 'sec-ssh-fehl')) && !/Keine/.test(text(s.w, 'sec-ssh-fehl')) && !sichtbar(s.w, 'sec-ssh-fehl-weg'), text(s.w, 'sec-ssh-fehl'));
    s.w.close();
    // Mit Befund: Anzahl, Adresse, Benutzer (maskiert), Knopf, letzte Ruecksetzung
    s = await seite(stand(), { [UE_URL]: ueMit({ user: '<b>gast</b>' },
        { quittiert: { ssh: { zeit: 1799990000, wer: 'admin', anzahl: 3 } } }),
        [ZURUECK]: { ok: true, entfernt: 8, meldung: 'deutsch vom Broker' } });
    const ft = text(s.w, 'sec-ssh-fehl');
    check('mit Befund: Anzahl und Quelladresse', /8 fehlgeschlagene Anmeldungen in 24 Stunden/.test(ft) && /198\.51\.100\.15/.test(ft), ft);
    check('Benutzer aus dem Journal maskiert', /<b>gast<\/b>/.test(ft) && !s.w.document.querySelector('#sec-ssh-fehl b'), ft);
    check('Knopf sichtbar', sichtbar(s.w, 'sec-ssh-fehl-weg'));
    check('letzte Ruecksetzung genannt (wer, wie viele)', /Zuletzt zurückgesetzt am .* von admin \(3 Fehlanmeldungen\)/.test(text(s.w, 'sec-ssh-fehl-quittung')),
          text(s.w, 'sec-ssh-fehl-quittung'));
    let badgeNeu = 0;
    s.w.JarvisSettingsBtn = { aktualisiere: () => { badgeNeu++; return Promise.resolve(null); } };
    s.w.__confirm = false;
    s.w.document.getElementById('sec-ssh-fehl-weg').click();
    await warte(10);
    check('Rueckfrage abgelehnt -> kein POST', !s.aufrufe.some(a => a.pfad === ZURUECK));
    s.w.__confirm = true; s.w.__prompt = null;
    s.w.document.getElementById('sec-ssh-fehl-weg').click();
    await warte(10);
    check('Code-Abfrage abgebrochen -> kein POST', !s.aufrufe.some(a => a.pfad === ZURUECK));
    const ueVorher = s.aufrufe.filter(a => a.pfad === UE_URL).length;
    s.w.__prompt = '65 43 21';
    s.w.document.getElementById('sec-ssh-fehl-weg').click();
    await warte(20);
    const pz = s.aufrufe.find(a => a.pfad === ZURUECK);
    check('POST an ' + ZURUECK + ' mit Code (nur Ziffern)', pz && pz.methode === 'POST' && pz.body && pz.body.nachweis === '654321'
          && Object.keys(pz.body).length === 1, pz && JSON.stringify(pz.body));
    check('Erfolg in der Oberflaechensprache, nicht der Brokertext', /8 Fehlanmeldungen zurückgesetzt/.test(text(s.w, 'sec-ssh-fehl-result'))
          && !/deutsch vom Broker/.test(text(s.w, 'sec-ssh-fehl-result')), text(s.w, 'sec-ssh-fehl-result'));
    check('Zahnrad-Badge sofort nachgezogen', badgeNeu === 1, String(badgeNeu));
    check('Zustand danach neu geholt', s.aufrufe.filter(a => a.pfad === UE_URL).length > ueVorher);
    s.w.close();
    s = await seite(stand(), { [UE_URL]: ueMit(), [ZURUECK]: { ok: false, grund: 'nachweis_falsch', error: 'x' } });
    badgeNeu = 0;
    s.w.JarvisSettingsBtn = { aktualisiere: () => { badgeNeu++; } };
    s.w.document.getElementById('sec-ssh-fehl-weg').click();
    await warte(20);
    check('abgewiesener Code: Klartext, Badge unberuehrt', /Freigabe-Code ist falsch/.test(text(s.w, 'sec-ssh-fehl-result')) && badgeNeu === 0,
          text(s.w, 'sec-ssh-fehl-result'));
    s.w.close();

    console.log('\n── 12. Dienst-Netze (Ports 80/443)');
    const DN = '/api/broker/dienst/netze';
    const dStand = (teil) => stand(Object.assign({
        netze: '192.0.2.0/24', deine_adresse: '203.0.113.7',
        dienst_netze: '198.51.100.0/24', dienst_modus: 'mitschreiben',
        dienst_fremd: [
            { netz: '203.0.113.0/24', anzahl: 5, zuletzt: 1765360000 },
            { netz: '192.0.2.0/24', anzahl: 2, zuletzt: 1765350000 },
            { netz: '2001:db8:1::/64', anzahl: 9, zuletzt: 1765340000 },
        ],
        vorschlaege: {
            lokal: [{ netz: '192.0.2.128/25', schnittstelle: 'ens192' }, { netz: '2001:db8:5::/64', schnittstelle: 'ens192' }],
            tailscale: false, anmeldungen: [],
        },
        // je /24 zusammengefasst (zugriffs_log.web_anmeldungen); IPv6 darf nicht erscheinen
        web_anmeldungen: [
            { netz: '198.51.100.0/24', adressen: 4, anzahl: 9, konten_zahl: 7,
              konten: ['anna', 'bert', 'carl', 'dora', 'emil'], zuletzt: 1765360000 },
            { netz: '203.0.113.0/24', adressen: 2, anzahl: 3, konten_zahl: 2, konten: ['fritz', 'gert'], zuletzt: 1765355000 },
            { netz: '192.0.2.0/24', adressen: 1, anzahl: 4, konten_zahl: 1, konten: ['hans'], zuletzt: 1765350000 },
            { netz: '2001:db8::/64', adressen: 1, anzahl: 1, konten_zahl: 1, konten: ['ida'], zuletzt: 1765340000 },
        ],
        test: { haertung: { laeuft: false, rest_s: null }, netze: { laeuft: false, rest_s: null },
                dienst: { laeuft: false, rest_s: null } },
    }, teil || {}));
    s = await seite(stand());
    check('Positivkontrolle: Block im Markup (Pills, Vorschlaege, Eingabe, Wirkung, Knopf)',
          ['sec-dienst-netze-liste', 'sec-dienst-vorschlaege', 'sec-dienst-fremd', 'sec-dienst-netz-neu',
           'sec-dienst-netz-praefix', 'sec-dienst-netz-add', 'sec-dienst-netze', 'sec-dienst-modus',
           'sec-dienst-test', 'sec-dienst-result'].every(id => !!s.w.document.getElementById(id)));
    check('Bauform wie bei SSH: die Liste ist KEIN Textfeld mehr (verstecktes Feld)',
          s.w.document.getElementById('sec-dienst-netze').type === 'hidden');
    check('ohne Liste: "Keine Einschränkung", keine SSH-Pills (ohne Liste ist nichts begrenzt)',
          /Keine Einschränkung/.test(text(s.w, 'sec-dienst-netze-liste'))
          && !s.w.document.querySelector('#sec-dienst-netze-liste .sec-ssh-chip'), text(s.w, 'sec-dienst-netze-liste'));
    check('ohne Liste: Status "Weboberfläche erreichbar – aus allen Netzen"',
          /Weboberfläche erreichbar\s*aus allen Netzen/.test(text(s.w, 'sec-ssh-status')), text(s.w, 'sec-ssh-status'));
    check('…Hinweis: solange wird nichts mitgeschrieben', /nichts mitgeschrieben/.test(text(s.w, 'sec-dienst-fremd')),
          text(s.w, 'sec-dienst-fremd'));
    s.w.close();

    s = await seite(dStand());
    let D2 = s.w.document;
    check('Liste und Wirkung aus dem Stand', D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24'
          && D2.getElementById('sec-dienst-modus').value === 'mitschreiben');
    const dWeg = (n) => D2.querySelector('#sec-dienst-netze-liste [data-dienst-weg="' + n + '"]');
    check('eigener Eintrag als Pill mit Muelleimer (Symbol, kein Emoji)',
          !!dWeg('198.51.100.0/24') && !!dWeg('198.51.100.0/24').querySelector('.jv-ico-trash'));
    const fest = D2.querySelectorAll('#sec-dienst-netze-liste .sec-ssh-chip-fest');
    check('SSH-Netz als feste Pill OHNE Muelleimer, mit Hinweis',
          fest.length === 1 && /192\.0\.2\.0\/24/.test(fest[0].textContent) && /über SSH freigegeben/.test(fest[0].textContent)
          && !fest[0].querySelector('[data-dienst-weg]'), fest.length && fest[0].textContent);
    const vk = (n) => D2.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu="' + n + '"]');
    const klickWennV = (el) => { if (el) el.click(); };
    check('Vorschlag: eigene Adresse als Einzeladresse', !!vk('203.0.113.7/32') && !vk('203.0.113.7/32').disabled,
          text(s.w, 'sec-dienst-vorschlaege'));
    check('Vorschlaege sind NETZE: Anmeldungen an der Weboberflaeche je /24 mit Adressen, Zahl und Konten',
          !!vk('203.0.113.0/24') && !vk('203.0.113.0/24').disabled
          && /3× aus 2 Adressen an der Weboberfläche angemeldet \(fritz, gert\)/.test(vk('203.0.113.0/24').textContent),
          text(s.w, 'sec-dienst-vorschlaege'));
    check('…mehr als fuenf Konten: "+N"; in der eigenen Liste gesperrt, "enthalten"',
          !!vk('198.51.100.0/24') && /\(anna, bert, carl, dora, emil \+2\)/.test(vk('198.51.100.0/24').textContent)
          && vk('198.51.100.0/24').disabled && /enthalten/.test(vk('198.51.100.0/24').textContent),
          vk('198.51.100.0/24') && vk('198.51.100.0/24').textContent);
    check('SSH-Netz als Vorschlag, mit den Anmeldungen desselben Netzes zusammengefasst, anklickbar',
          !!vk('192.0.2.0/24') && !vk('192.0.2.0/24').disabled && /SSH-Netz/.test(vk('192.0.2.0/24').textContent)
          && /4× aus 1 Adresse an der/.test(vk('192.0.2.0/24').textContent) && !/liegt in den SSH-Netzen/.test(vk('192.0.2.0/24').textContent),
          vk('192.0.2.0/24') && vk('192.0.2.0/24').textContent);
    check('…nur die eigene Adresse ist eine Einzeladresse (keine /32 aus Anmeldungen)',
          D2.querySelectorAll('#sec-dienst-vorschlaege [data-dienst-dazu$="/32"]').length === 1, text(s.w, 'sec-dienst-vorschlaege'));
    check('kein IPv6: weder unter den Vorschlaegen noch bei den fremden Zugriffen',
          !D2.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu*=":"]') && !D2.querySelector('#sec-dienst-fremd [data-dienst-dazu*=":"]')
          && !/2001:db8/.test(text(s.w, 'sec-dienst-vorschlaege') + text(s.w, 'sec-dienst-fremd')));
    // mit eigener Liste gelten die SSH-Netze auch fuer 80/443: was darin liegt, ist
    // schon frei und wird grau wie "enthalten" (Betreiber 2026-12-10)
    check('mit Liste: Netz in den SSH-Netzen grau, "über SSH freigegeben", ohne "+"',
          !!vk('192.0.2.128/25') && vk('192.0.2.128/25').disabled && /über SSH freigegeben/.test(vk('192.0.2.128/25').textContent)
          && !/liegt in den SSH-Netzen/.test(vk('192.0.2.128/25').textContent) && !/^\s*\+/.test(vk('192.0.2.128/25').textContent),
          vk('192.0.2.128/25') && vk('192.0.2.128/25').textContent);
    check('…das SSH-Netz selbst bleibt anklickbar (Uebernahme unabhaengig von SSH)',
          !!vk('192.0.2.0/24') && !vk('192.0.2.0/24').disabled);
    check('Warnung wie bei SSH: Netze mit Web-Anmeldungen ausserhalb von Liste und SSH-Netzen',
          /Nicht enthalten sind Netze, aus denen sich .* angemeldet hat: 203\.0\.113\.0\/24$/.test(text(s.w, 'sec-dienst-warnung'))
          && !/198\.51\.100|192\.0\.2\.0/.test(text(s.w, 'sec-dienst-warnung')), text(s.w, 'sec-dienst-warnung'));
    klickWennV(vk('192.0.2.128/25'));
    check('…ein Klick darauf aendert die Liste nicht',
          D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24', D2.getElementById('sec-dienst-netze').value);
    check('Status: mitschreiben ist ausdruecklich "aus allen Netzen"',
          /Weboberfläche erreichbar\s*aus allen Netzen – fremde Zugriffe werden mitgeschrieben/.test(text(s.w, 'sec-ssh-status')));
    const fk = (n) => D2.querySelector('#sec-dienst-fremd [data-dienst-dazu="' + n + '"]');
    check('fremde Quelle als Knopf mit Anzahl', !!fk('203.0.113.0/24') && !fk('203.0.113.0/24').disabled
          && /5 Zugriffe/.test(fk('203.0.113.0/24').textContent), text(s.w, 'sec-dienst-fremd'));
    // ECHT 2026-12-10: alle Vorschlaege lagen in den SSH-Netzen und waren grau –
    // gesperrt wird wie beim SSH-Helfer nur, was in der EIGENEN Liste steht
    check('…Quelle in den SSH-Netzen bleibt anklickbar', !!fk('192.0.2.0/24') && !fk('192.0.2.0/24').disabled);
    check('mitschreiben: keine Warnung vor dem Sperren (eigene Adresse, fremde Zugriffe)',
          !/ausgesperrt|Aus \d+ Netzen/.test(text(s.w, 'sec-dienst-warnung')), text(s.w, 'sec-dienst-warnung'));
    // Klicks nullsicher: fehlt ein Element, soll die Pruefung FAIL melden, nicht werfen
    const klickWenn = (el) => { if (el) el.click(); };
    klickWenn(fk('203.0.113.0/24'));
    check('Klick fuegt das Netz in die Liste', D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24 203.0.113.0/24',
          D2.getElementById('sec-dienst-netze').value);
    check('…als Pill mit Muelleimer', !!dWeg('203.0.113.0/24'));
    check('…die Warnung zu den Web-Anmeldungen ist damit weg', !/Nicht enthalten sind Netze/.test(text(s.w, 'sec-dienst-warnung')),
          text(s.w, 'sec-dienst-warnung'));
    check('…danach enthalten (auch der Vorschlag der eigenen Adresse darin) und "noch nicht übernommen"',
          !!fk('203.0.113.0/24') && fk('203.0.113.0/24').disabled && !!vk('203.0.113.7/32') && vk('203.0.113.7/32').disabled
          && /Noch nicht übernommen/.test(text(s.w, 'sec-dienst-warnung')));
    klickWenn(dWeg('203.0.113.0/24'));
    check('Muelleimer entfernt den Eintrag', D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24' && !dWeg('203.0.113.0/24'),
          D2.getElementById('sec-dienst-netze').value);
    check('…wieder wie gespeichert: kein "noch nicht übernommen"', !/Noch nicht übernommen/.test(text(s.w, 'sec-dienst-warnung')),
          text(s.w, 'sec-dienst-warnung'));
    // Eingabezeile mit Umfang
    const dNeu = D2.getElementById('sec-dienst-netz-neu'), dUmf = D2.getElementById('sec-dienst-netz-praefix');
    check('Umfang vorbelegt mit "ihr Netz" (Arbeitsplaetze wechseln die Adresse)', dUmf.value === 'klein', dUmf.value);
    dNeu.value = '198.51.100.77'; dUmf.value = 'klein';
    D2.getElementById('sec-dienst-netz-add').click();
    check('Eingabe schon enthalten: Fehler, Liste unveraendert',
          /Schon enthalten: 198\.51\.100\.0\/24/.test(text(s.w, 'sec-dienst-netz-fehler'))
          && D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24', text(s.w, 'sec-dienst-netz-fehler'));
    dNeu.value = 'kein.netz';
    D2.getElementById('sec-dienst-netz-add').click();
    check('ungueltige Eingabe: Fehler, Liste unveraendert', /Keine gültige/.test(text(s.w, 'sec-dienst-netz-fehler'))
          && D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24');
    dNeu.value = '203.0.113.99'; dUmf.value = 'einzeln';
    dNeu.dispatchEvent(new s.w.KeyboardEvent('keydown', { key: 'Enter' }));
    check('Enter fuegt hinzu (Umfang "nur diese Adresse"), Feld geleert, Fehler weg',
          D2.getElementById('sec-dienst-netze').value === '198.51.100.0/24 203.0.113.99/32' && dNeu.value === ''
          && !sichtbar(s.w, 'sec-dienst-netz-fehler'), D2.getElementById('sec-dienst-netze').value);
    s.w.close();

    // Sperren: Warnungen fuer die eigene Adresse und fremde Quellen
    s = await seite(dStand());
    D2 = s.w.document;
    D2.getElementById('sec-dienst-modus').value = 'sperren';
    D2.getElementById('sec-dienst-modus').dispatchEvent(new s.w.Event('change'));
    const dw = text(s.w, 'sec-dienst-warnung');
    check('sperren: Warnung nennt die eigene Adresse', /203\.0\.113\.7.*ausgesperrt/.test(dw), dw);
    check('…und die Zahl der fremden Netze ausserhalb (1, die SSH-Quelle zaehlt nicht)', /Aus 1 Netzen/.test(dw), dw);
    s.w.__confirm = false;
    D2.getElementById('sec-dienst-test').click();
    await warte(10);
    check('Rueckfrage abgelehnt -> kein POST', !s.aufrufe.some(a => a.pfad === DN));
    s.w.__confirm = true; s.w.__prompt = null;
    D2.getElementById('sec-dienst-test').click();
    await warte(10);
    check('Code-Abfrage abgebrochen -> kein POST', !s.aufrufe.some(a => a.pfad === DN));
    s.w.__prompt = '123456';
    D2.getElementById('sec-dienst-test').click();
    await warte(20);
    const pd = s.aufrufe.find(a => a.pfad === DN);
    check('POST mit genau aktion/netze/modus/sperren/nachweis (keine eigene Adresse von der Seite)',
          pd && pd.methode === 'POST' && pd.body.aktion === 'test' && pd.body.netze === '198.51.100.0/24'
          && pd.body.modus === 'sperren' && pd.body.nachweis === '123456' && pd.body.sperren === ''
          && Object.keys(pd.body).sort().join(',') === 'aktion,modus,nachweis,netze,sperren', pd && JSON.stringify(pd.body));
    s.w.close();

    // ohne eigene Liste ist nichts begrenzt: keine Warnung zu den Web-Anmeldungen
    s = await seite(dStand({ dienst_netze: '' }));
    check('ohne Liste: keine Warnung zu den Web-Anmeldungen', !/Nicht enthalten sind Netze/.test(text(s.w, 'sec-dienst-warnung')),
          text(s.w, 'sec-dienst-warnung'));
    check('…und kein Vorschlag gesperrt', !s.w.document.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu][disabled]'));
    {
        const v0 = s.w.document.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu="192.0.2.128/25"]');
        check('ohne Liste: Netz in den SSH-Netzen anklickbar, Hinweis "liegt in den SSH-Netzen"',
              !!v0 && !v0.disabled && /liegt in den SSH-Netzen/.test(v0.textContent) && !/über SSH freigegeben/.test(v0.textContent),
              v0 && v0.textContent);
        if (v0) v0.click();
        const v1 = s.w.document.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu="192.0.2.128/25"]');
        check('…Klick nimmt es auf; danach steht es in der Liste und ist "enthalten"',
              s.w.document.getElementById('sec-dienst-netze').value === '192.0.2.128/25' && !!v1 && v1.disabled
              && /enthalten/.test(v1.textContent), s.w.document.getElementById('sec-dienst-netze').value);
    }
    s.w.close();

    // eigene Adresse in den SSH-Netzen: keine Aussperr-Warnung
    s = await seite(dStand({ deine_adresse: '192.0.2.9', dienst_fremd: [] }));
    s.w.document.getElementById('sec-dienst-modus').value = 'sperren';
    s.w.document.getElementById('sec-dienst-modus').dispatchEvent(new s.w.Event('change'));
    check('eigene Adresse ueber SSH-Netze abgedeckt: keine Aussperr-Warnung',
          !/ausgesperrt/.test(text(s.w, 'sec-dienst-warnung')), text(s.w, 'sec-dienst-warnung'));
    s.w.close();

    s = await seite(dStand({ test: { haertung: { laeuft: false }, netze: { laeuft: false }, dienst: { laeuft: true, rest_s: 240 } } }));
    check('Test laeuft: Bestaetigen + Zuruecknehmen sichtbar, Uebernehmen nicht',
          sichtbar(s.w, 'sec-dienst-ok') && sichtbar(s.w, 'sec-dienst-weg') && !sichtbar(s.w, 'sec-dienst-test'));
    check('…Restfrist an der Zeile', /4:0\d|3:5\d/.test(text(s.w, 'sec-dienst-frist')), text(s.w, 'sec-dienst-frist'));
    s.w.__prompt = null;
    s.w.document.getElementById('sec-dienst-weg').click();
    await warte(20);
    const pw = s.aufrufe.find(a => a.pfad === DN);
    check('Zuruecknehmen ohne Code', pw && pw.body.aktion === 'verwerfen' && !('nachweis' in pw.body), pw && JSON.stringify(pw.body));
    s.w.close();

    s = await seite(dStand({ firewall_eingerichtet: false }));
    check('Paketfilter fehlt: Uebernehmen gesperrt', s.w.document.getElementById('sec-dienst-test').disabled === true);
    s.w.close();

    console.log('\n── 13. Gesperrte Netze und Zahnrad-Warnung (80/443)');
    s = await seite(dStand({ dienst_sperren: '' }));
    let D3 = s.w.document;
    check('Positivkontrolle: Sperrliste, Sperrknopf an der Eingabe, Warnungsblock im Markup',
          ['sec-dienst-sperren-liste', 'sec-dienst-netz-sperren', 'sec-dienst-zahnrad', 'sec-dienst-warn-weg',
           'sec-dienst-warn-result'].every(id => !!D3.getElementById(id)));
    check('leere Sperrliste: "Kein Netz gesperrt."', /Kein Netz gesperrt/.test(text(s.w, 'sec-dienst-sperren-liste')),
          text(s.w, 'sec-dienst-sperren-liste'));
    const sk = (n) => D3.querySelector('#sec-dienst-fremd [data-dienst-sperren="' + n + '"]');
    const fk3 = (n) => D3.querySelector('#sec-dienst-fremd [data-dienst-dazu="' + n + '"]');
    check('fremdes Netz hat neben "+" einen Knopf "Sperren"', !!sk('203.0.113.0/24') && /Sperren/.test(sk('203.0.113.0/24').textContent),
          text(s.w, 'sec-dienst-fremd'));
    const sweg = (n) => D3.querySelector('#sec-dienst-sperren-liste [data-dienst-sperr-weg="' + n + '"]');
    if (sk('203.0.113.0/24')) sk('203.0.113.0/24').click();
    check('Klick auf "Sperren": Netz als rote Pill mit Muelleimer, NICHT in der Freigabe',
          !!sweg('203.0.113.0/24') && !!sweg('203.0.113.0/24').querySelector('.jv-ico-trash')
          && D3.getElementById('sec-dienst-netze').value === '198.51.100.0/24', text(s.w, 'sec-dienst-sperren-liste'));
    check('…der Eintrag in der Liste der fremden Zugriffe ist jetzt grau, "gesperrt", ohne Sperrknopf',
          !!fk3('203.0.113.0/24') && fk3('203.0.113.0/24').disabled && /gesperrt/.test(fk3('203.0.113.0/24').textContent)
          && !sk('203.0.113.0/24'), text(s.w, 'sec-dienst-fremd'));
    check('…eigene Adresse liegt im gesperrten Netz: Warnung vor dem Aussperren',
          /203\.0\.113\.7 liegt in einem gesperrten Netz/.test(text(s.w, 'sec-dienst-warnung')), text(s.w, 'sec-dienst-warnung'));
    check('…und "noch nicht übernommen"', /Noch nicht übernommen/.test(text(s.w, 'sec-dienst-warnung')));
    // Freigeben nimmt es aus der Sperrliste (beides zugleich waere ein Widerspruch)
    const vk3 = D3.querySelector('#sec-dienst-vorschlaege [data-dienst-dazu="203.0.113.0/24"]');
    if (vk3) vk3.click();
    check('Freigeben eines gesperrten Netzes nimmt es aus der Sperrliste',
          !sweg('203.0.113.0/24') && D3.getElementById('sec-dienst-netze').value === '198.51.100.0/24 203.0.113.0/24',
          D3.getElementById('sec-dienst-netze').value + ' | ' + text(s.w, 'sec-dienst-sperren-liste'));
    // Eingabezeile: "Sperren" statt "Hinzufügen"
    D3.getElementById('sec-dienst-netz-neu').value = '203.0.113.50';
    D3.getElementById('sec-dienst-netz-praefix').value = 'klein';
    D3.getElementById('sec-dienst-netz-sperren').click();
    check('Eingabe + "Sperren": in die Sperrliste, aus der Freigabe heraus',
          !!sweg('203.0.113.0/24') && D3.getElementById('sec-dienst-netze').value === '198.51.100.0/24'
          && D3.getElementById('sec-dienst-netz-neu').value === '', text(s.w, 'sec-dienst-sperren-liste'));
    s.w.__prompt = '123456'; s.w.__confirm = true;
    D3.getElementById('sec-dienst-test').click();
    await warte(20);
    const ps = s.aufrufe.find(a => a.pfad === DN);
    check('POST traegt die Sperrliste', ps && ps.body.sperren === '203.0.113.0/24' && ps.body.netze === '198.51.100.0/24',
          ps && JSON.stringify(ps.body));
    s.w.close();

    // Stand mit Sperrliste: Pill aus dem Stand, Muelleimer entfernt
    s = await seite(dStand({ dienst_sperren: '203.0.113.0/24' }));
    D3 = s.w.document;
    check('Sperrliste aus dem Stand als Pill', !!sweg('203.0.113.0/24'), text(s.w, 'sec-dienst-sperren-liste'));
    check('…ohne Aenderung kein "noch nicht übernommen"', !/Noch nicht übernommen/.test(text(s.w, 'sec-dienst-warnung')),
          text(s.w, 'sec-dienst-warnung'));
    if (sweg('203.0.113.0/24')) sweg('203.0.113.0/24').click();
    check('Muelleimer entfernt die Sperre, danach "noch nicht übernommen"',
          !sweg('203.0.113.0/24') && /Noch nicht übernommen/.test(text(s.w, 'sec-dienst-warnung')));
    s.w.close();

    // Zahnrad-Warnung zuruecksetzen
    const UE3 = '/api/system/ueberwachung', DWZ = '/api/broker/dienst/warnung-zuruecksetzen';
    const ueStand = {
        ok: true, eingerichtet: true,
        befunde: [{ id: 'dienst_fremd', art: 'dienst_fremd', stufe: 'warnung',
                    werte: { anzahl: 7, netze: ['203.0.113.0/24', '198.51.100.0/24'], netze_gesamt: 3, zuletzt: 1765360000 } },
                  { id: 'ssh', art: 'ssh_fehl', stufe: 'warnung', werte: { anzahl: 2, ip: '192.0.2.5', zuletzt: 1765360000 } }],
        quittiert: { dienst_fremd: { zeit: 1765300000, wer: 'admin', anzahl: 3 } },
    };
    s = await seite(dStand(), { [UE3]: ueStand, [DWZ]: { ok: true, entfernt: 7, meldung: 'x' } });
    D3 = s.w.document;
    check('Befund dienst_fremd steht im Block mit Anzahl und Netzen (+Rest)',
          /7 Zugriffe von außerhalb der Liste/.test(text(s.w, 'sec-dienst-zahnrad'))
          && /203\.0\.113\.0\/24, 198\.51\.100\.0\/24 \+1/.test(text(s.w, 'sec-dienst-zahnrad')), text(s.w, 'sec-dienst-zahnrad'));
    check('…SSH-Befund erscheint dort NICHT', !/192\.0\.2\.5/.test(text(s.w, 'sec-dienst-zahnrad')));
    check('…Knopf sichtbar, letzte Ruecksetzung genannt',
          sichtbar(s.w, 'sec-dienst-warn-weg') && /admin/.test(text(s.w, 'sec-dienst-warn-quittung')), text(s.w, 'sec-dienst-warn-quittung'));
    s.w.__confirm = false;
    D3.getElementById('sec-dienst-warn-weg').click();
    await warte(10);
    check('Rueckfrage abgelehnt -> kein POST', !s.aufrufe.some(a => a.pfad === DWZ));
    s.w.__confirm = true; s.w.__prompt = null;      // eine Code-Abfrage wuerde hier abbrechen
    badgeNeu = 0;
    s.w.JarvisSettingsBtn = { aktualisiere: () => { badgeNeu++; return Promise.resolve(null); } };
    D3.getElementById('sec-dienst-warn-weg').click();
    await warte(20);
    const pdw = s.aufrufe.find(a => a.pfad === DWZ);
    check('POST ohne Code (keine Code-Abfrage)', pdw && pdw.methode === 'POST'
          && Object.keys(pdw.body || {}).length === 0, pdw && JSON.stringify(pdw.body));
    check('…Erfolgsmeldung mit Anzahl', /Warnung zurückgesetzt \(7 Zugriffe\)/.test(text(s.w, 'sec-dienst-warn-result')),
          text(s.w, 'sec-dienst-warn-result'));
    check('…Zahnrad-Badge sofort nachgezogen', badgeNeu === 1, String(badgeNeu));
    s.w.close();

    s = await seite(dStand(), { [UE3]: { ok: true, eingerichtet: true, befunde: [], quittiert: {} } });
    check('ohne Befund: "Keine Warnung", Knopf verborgen',
          /Keine Warnung am Zahnrad/.test(text(s.w, 'sec-dienst-zahnrad')) && !sichtbar(s.w, 'sec-dienst-warn-weg'),
          text(s.w, 'sec-dienst-zahnrad'));
    s.w.close();

    fertig();
    console.log(`\nErgebnis: ${ok} OK, ${fail} FAIL`);
    process.exit(fail ? 1 : 0);
})();
