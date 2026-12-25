#!/usr/bin/env node
/*
 * "Hilfe"-Knopf jeder Portal-Kachel: fuehrt zum Kapitel im Benutzerhandbuch.
 *
 * Geprueft an den ECHTEN Seiten mit dem ECHTEN branding.js (jsdom, ohne Layout):
 *   1. jede Seite der Liste traegt den Knopf mit ihrer Ueberschrift, und JEDE
 *      Kachel in portal.html fuehrt auf eine solche Seite
 *   2. REGEL ueber alle Seiten: der Knopf steht unmittelbar vor #jv-max – ohne
 *      Maximieren-Knopf (/chat, /userchat) in der Titelleiste direkt hinter der
 *      Sprachwahl –, startet verborgen, ist uebersetzbar und oeffnet sicher
 *   3. mit Handbuch-Adresse zeigt er auf die Sprungmarke, ohne bleibt er verborgen
 *
 * Ob es die Ueberschriften im Handbuch gibt, prueft der Handbuch-Pruefer (nicht
 * im Repo). Aufruf: node tests/test_hilfe_knopf_ui.js – Exit 0 gruen, 1 Fehler,
 * 2 konnte nicht laufen.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const ROOT = path.resolve(__dirname, '..');
const lies = r => fs.readFileSync(path.join(ROOT, r), 'utf8');

const SEITEN = {
    chat: '4. Chat mit der KI',
    userchat: 'Benutzer-Chat',
    wissen: '6. Wissen pflegen',
    support: '7. Support-Assistent',
    sap: '8. SAP-Analysen',
    vemas: '9. VEMAS-Auswertungen',
    sql: '10. SQL-Assistent – Fragen an die Datenbank in Alltagssprache',
    email: '11. E-Mail-Regeln',
    tracks: '12. Short Tracks – Ablagen mit hinterlegter Aufgabe',
    muster: '13. Mustererkennung – Zusammenhänge über mehrere Quellen',
    excel: '14. Excel-Assistent',
    jira_addon: '15. Jira im Browser',
    confluence_addon: 'Mein Confluence-Zugang',
    feedback: '16. Feedback & Issues melden',
    supportagent: '18. Support-Agent (Windows-Anwendung)',
    ai_mouse: '19. AI-Maus – Bildschirmausschnitt auswerten',
    api: '23. API-Dokumentation',
    wissensgraph: 'Wissensgraph',
};
let ok = 0, fail = 0;
function c(name, bed, info) {
    if (bed) { ok++; console.log('  ✓ ' + name); }
    else { fail++; console.log('  ✗ ' + name + (info ? '  [' + info + ']' : '')); }
}

async function lade(html, adresse) {
    // Fremde Stile/Skripte bleiben weg – gemessen werden nur Attribute.
    const d = new JSDOM(html.replace(/<style[\s\S]*?<\/style>|<link [^>]*>/g, ''),
        { url: 'https://localhost/x', runScripts: 'outside-only' });
    const w = d.window;
    let geholt = 0;
    w.fetch = u => { if (String(u) === '/api/branding') geholt++;
        return Promise.resolve({ ok: true, status: 200,
            json: () => Promise.resolve({ active: false, manual_url: adresse }) }); };
    require('./lib/sitzung_laden')(w);
    w.eval(lies('frontend/js/branding.js'));
    for (let i = 0; i < 40 && !geholt; i++) await new Promise(r => setTimeout(r, 5));
    await new Promise(r => setTimeout(r, 10));
    return { w, geholt };
}

(async () => {
    const dateien = fs.readdirSync(path.join(ROOT, 'frontend')).filter(f => f.endsWith('.html'));
    const html = {};
    dateien.forEach(f => { html[f.slice(0, -5)] = lies('frontend/' + f); });
    const fehlt = Object.keys(SEITEN).filter(s => !html[s]);
    if (fehlt.length || !/data-handbuch/.test(lies('frontend/js/branding.js'))) {
        console.log('ABBRUCH: Grundlage fehlt ' + fehlt); process.exit(2);
    }

    console.log('\n1. Seiten mit Hilfe-Knopf');
    for (const s of Object.keys(SEITEN)) {
        const a = new JSDOM(html[s]).window.document.querySelectorAll('a[data-handbuch]');
        c('/' + s + ': genau ein Knopf zu „' + SEITEN[s] + '“',
          a.length === 1 && a[0].getAttribute('data-handbuch') === SEITEN[s], a.length + 'x');
    }

    const kacheln = [...new JSDOM(html.portal || '').window.document.querySelectorAll('a.pt-card')]
        .map(k => (k.getAttribute('href') || '').replace(/^\//, '').replace(/-/g, '_'));
    if (kacheln.length < 10) { console.log('ABBRUCH: Kacheln in portal.html nicht gefunden'); process.exit(2); }
    const ohne = kacheln.filter(k => !SEITEN[k]);
    c('jede der ' + kacheln.length + ' Portal-Kacheln fuehrt auf eine Seite mit Hilfe-Knopf',
      ohne.length === 0, ohne.join(', '));

    console.log('\n2. Regel ueber alle Seiten, Ziel und Sichtbarkeit');
    const traeger = Object.keys(html).filter(s => /<a[^>]*data-handbuch/.test(html[s]));
    await Promise.all(traeger.map(async s => {
        const basis = 'https://wiki.beispiel.de/spaces/X/pages/1/Mein+Handbuch';
        const mit = await lade(html[s], basis), ohne = await lade(html[s], '');
        const a = mit.w.document.querySelector('a[data-handbuch]');
        const b = ohne.w.document.querySelector('a[data-handbuch]');
        const roh = new JSDOM(html[s]).window.document.querySelector('a[data-handbuch]');
        c('/' + s + ': Positivkontrolle – Branding geholt', mit.geholt > 0 && ohne.geholt > 0);
        const vor = roh.previousElementSibling, nach = roh.nextElementSibling;
        if (roh.ownerDocument.getElementById('jv-max')) {
            c('/' + s + ': unmittelbar links vom Maximieren-Knopf', !!nach && nach.id === 'jv-max');
        } else {
            c('/' + s + ': in der Titelleiste direkt hinter der Sprachwahl',
              !!roh.closest('header .topbar-right') && !!vor && vor.classList.contains('lang-toggle'));
        }
        c('/' + s + ': startet verborgen und ohne Ziel', roh.classList.contains('hidden')
          && roh.classList.contains('jv-hilfe-btn') && !roh.hasAttribute('href'));
        c('/' + s + ': uebersetzbar', roh.getAttribute('data-i18n') === 'common.help'
          && roh.getAttribute('data-i18n-title') === 'common.help_tip');
        c('/' + s + ': neuer Tab ohne Rueckgriff', roh.target === '_blank' && /noopener/.test(roh.rel));
        c('/' + s + ': bindet branding.js ein', /src="\/static\/js\/branding\.js\?v=\d+"/.test(html[s]));
        // Browser vergleichen die Marke auch prozent-dekodiert (Umlaute, Gedankenstrich).
        const soll = basis + '#MeinHandbuch-' + roh.getAttribute('data-handbuch').replace(/\s/g, '');
        let ist = '';
        try { ist = decodeURIComponent(a.getAttribute('href') || ''); } catch (e) { /* bleibt leer */ }
        c('/' + s + ': sichtbar und auf die Sprungmarke gerichtet',
          !a.classList.contains('hidden') && ist === soll, ist);
        c('/' + s + ': ohne Handbuch-Adresse verborgen',
          b.classList.contains('hidden') && !b.hasAttribute('href'));
        mit.w.close(); ohne.w.close();
    }));
    console.log('\nErgebnis: ' + ok + ' OK, ' + fail + ' FAIL');
    process.exit(fail ? 1 : 0);
})().catch(e => { console.log('ABBRUCH: ' + (e && e.stack || e)); process.exit(2); });
