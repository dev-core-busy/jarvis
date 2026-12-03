/* Waechter: was JEDE Bereichsseite und jeder Skill-Reiter zusagt
 * ───────────────────────────────────────────────────────────────────────────
 * Regeln ueber ALLE Seiten, nicht ueber eine Liste: eine neue Seite faellt auf,
 * ohne dass jemand sie hier eintraegt. Entstanden in test_claude_subagent_ui.js
 * und beim Entfernen des Skills (2026-12-02) hierher uebernommen.
 *
 *  1. Skill-Reiter: Knopf und Container aus skillcfg.js stehen im Markup
 *  2. {marke} und {adresse} werden eingesetzt, auch nach einem Sprachwechsel
 *  3. Titelleiste: Zahnrad, Issues, CPU-Anzeige und EINE Reihenfolge
 *
 * Lauf:  node tests/test_bereichsseiten_ui.js
 */
'use strict';

require('./lib/bilanz')();   // Absturz -> Exit 2, nicht 1 (test_waechter_bilanz.js)
const fs = require('fs');
const path = require('path');

const JSDOM = require('./lib/jsdom_laden')().JSDOM;

const ROOT = path.resolve(__dirname, '..');
let ok = 0, fail = 0;

function check(cond, label, detail) {
    if (cond) { ok++; console.log('  OK   ' + label); }
    else { fail++; console.log('  FAIL ' + label + (detail ? ' – ' + detail : '')); }
}
function section(t) { console.log('\n' + t); }
const schlaf = (ms) => new Promise(r => setTimeout(r, ms));

(async () => {
    section('1. Skill-Reiter: Knopf und Container stehen im Markup');
    {
        const settings = fs.readFileSync(path.join(ROOT, 'frontend/settings.html'), 'utf8');
        const skillcfg = fs.readFileSync(path.join(ROOT, 'frontend/js/skillcfg.js'), 'utf8');
        const knopfIds = [...skillcfg.matchAll(/'(settings-tab-btn-[a-z0-9-]+)'/g)].map(m => m[1]);
        const fehlendeKnoepfe = knopfIds.filter(id => settings.indexOf('id="' + id + '"') < 0);
        check(fehlendeKnoepfe.length === 0,
              `Alle ${knopfIds.length} TAB_BUTTONS-Knoepfe existieren im Markup`,
              fehlendeKnoepfe.join(', '));

        const container = [...skillcfg.matchAll(/container:\s*'(skcfg-[a-z0-9_-]+)'/g)].map(m => m[1]);
        const fehlendeCont = container.filter(id => settings.indexOf('id="' + id + '"') < 0);
        check(fehlendeCont.length === 0,
              `Alle ${container.length} TARGETS-Container existieren im Markup`,
              fehlendeCont.join(', '));
        check(knopfIds.length >= 5 && container.length >= 5,
              'Positivkontrolle: skillcfg.js nennt Knoepfe und Container',
              `${knopfIds.length}/${container.length}`);
    }

    section('2. Marke und Adresse im Text');
    {
        // ── VERHALTEN, nicht Schreibweise: loest branding.js den Platzhalter? ──
        for (const fall of [
            { label: 'ohne Branding', b: { active: false }, erwartet: 'Jarvis' },
            // NUR Firmenname -> weiterhin "Jarvis". KEIN Rueckfall auf den
            // Firmennamen (Vorgabe des Nutzers): das Feld heisst "Name des
            // Assistenten" und ist genau dafuer da; der Firmenname ist das
            // Unternehmen, nicht der Assistent.
            { label: 'nur Firmenname', b: { active: true, company_name: 'Contoso AG' },
              erwartet: 'Jarvis' },
            { label: 'mit Assistenten-Name', b: { active: true, company_name: 'Contoso AG',
              assistant_name: 'Nexi' }, erwartet: 'Nexi' },
        ]) {
            const dom3 = new JSDOM(
                '<body><p data-i18n-html="x">Codeaufgaben an {marke} abgeben</p>' +
                '<button title="an {marke} senden">k</button>' +
                '<div class="log-welcome"><p id="gruss">Hallo, ich bin Jarvis</p></div></body>',
                { url: 'https://jarvis.test/tracks', runScripts: 'outside-only' });
            const w3 = dom3.window;
            w3.fetch = () => Promise.resolve({ ok: true, status: 200,
                                               json: () => Promise.resolve(fall.b) });
            w3.eval(require('fs').readFileSync(require('path').join(__dirname, '..', 'frontend/js/sitzung.js'), 'utf8'));
            w3.eval(fs.readFileSync(path.join(ROOT, 'frontend/js/branding.js'), 'utf8'));
            await schlaf(120);
            const p3 = w3.document.querySelector('p');
            check(p3.textContent.indexOf('{marke}') < 0,
                  `[${fall.label}] Platzhalter ist aufgeloest`, p3.textContent);
            check(p3.textContent.indexOf(fall.erwartet) >= 0,
                  `[${fall.label}] "${fall.erwartet}" steht im Text`, p3.textContent);
            const b3 = w3.document.querySelector('button');
            check(b3.getAttribute('title').indexOf(fall.erwartet) >= 0,
                  `[${fall.label}] auch im title-Attribut`, b3.getAttribute('title'));
            // {adresse} muss die ECHTE Adresse zeigen, nicht "file://" oder
            // "null" – ein Beispiel waere Arbeit fuer den Benutzer.
            const pa = w3.document.createElement('p');
            pa.textContent = 'url {adresse} ende';
            w3.document.body.appendChild(pa);
            if (w3.applyLang) { /* nur der Vollstaendigkeit halber */ }
            w3.dispatchEvent(new w3.Event('jarvis-lang-changed'));
            await schlaf(40);
            check(/https:\/\/jarvis\.test/.test(pa.textContent),
                  `[${fall.label}] {adresse} wird zur echten Adresse`, pa.textContent);
            check(typeof w3.jarvisMarke === 'function' && w3.jarvisMarke() === fall.erwartet,
                  `[${fall.label}] window.jarvisMarke() liefert den Namen`,
                  typeof w3.jarvisMarke === 'function' ? w3.jarvisMarke() : 'fehlt');
            // Die Begruessung folgt DERSELBEN Regel (Vorgabe 2026-11-02): ohne
            // Assistenten-Name bleibt "Jarvis" stehen, der Firmenname ersetzt ihn nie.
            const g3 = w3.document.getElementById('gruss');
            check(g3.textContent === 'Hallo, ich bin ' + fall.erwartet,
                  `[${fall.label}] Begruessung nennt "${fall.erwartet}"`, g3.textContent);
            check(String(w3.brandAssistantName || 'Jarvis') === fall.erwartet,
                  `[${fall.label}] brandAssistantName (Sprachvorschau) passt`, String(w3.brandAssistantName));
            dom3.window.close();
        }

        // applyLang() bringt den Platzhalter zurueck -> muss erneut greifen.
        {
            const dom4 = new JSDOM('<body><p id="z">an {marke} abgeben</p></body>',
                { url: 'https://jarvis.test/tracks', runScripts: 'outside-only' });
            const w4 = dom4.window;
            w4.fetch = () => Promise.resolve({ ok: true, status: 200,
                json: () => Promise.resolve({ active: true, company_name: 'Contoso AG',
                                             assistant_name: 'Nexi' }) });
            w4.eval(require('fs').readFileSync(require('path').join(__dirname, '..', 'frontend/js/sitzung.js'), 'utf8'));
            w4.eval(fs.readFileSync(path.join(ROOT, 'frontend/js/branding.js'), 'utf8'));
            await schlaf(120);
            // So verhaelt sich applyLang: es setzt den i18n-Text NEU.
            w4.document.getElementById('z').textContent = 'an {marke} abgeben';
            w4.dispatchEvent(new w4.Event('jarvis-lang-changed'));
            await schlaf(60);
            check(w4.document.getElementById('z').textContent.indexOf('Nexi') >= 0,
                  'Nach einem Sprachwechsel wird erneut eingesetzt',
                  w4.document.getElementById('z').textContent);
            dom4.window.close();
        }
    }

    section('3. Titelleiste auf allen Bereichsseiten');
    {
        // ── DAS ZAHNRAD, AUF JEDER BEREICHSSEITE ───────────────────────────
        // Fehlte auf /tracks, /email und /excel, waehrend /chat,
        // /portal, /sap, /support, /userchat und /wissen es hatten. Wer aus
        // einem Bereich in die Einstellungen will, musste dort ueber das
        // Portal – auf jeder zweiten Seite anders. Zweimal vom Nutzer gemeldet.
        //
        // GENERISCH statt Aufzaehlung: JEDE Seite mit Titelleiste UND
        // Abmelden-Knopf ist eine Bereichsseite und braucht das Zahnrad. Damit
        // faellt auch eine KUENFTIGE Seite auf, ohne dass jemand diese Liste
        // pflegt (Doku-Seiten wie api.html haben keine Titelleiste und fallen
        // von selbst heraus).
        {
            const seiten = fs.readdirSync(path.join(ROOT, 'frontend'))
                .filter(f => f.endsWith('.html') && f !== 'settings.html');
            const bereiche = [];
            for (const f of seiten) {
                const q = fs.readFileSync(path.join(ROOT, 'frontend', f), 'utf8');
                const lo = q.match(/id="([a-z-]*logout[a-z-]*)"/);
                if (!/topbar-right/.test(q) || !lo) continue;
                bereiche.push(f);
                check(/id="[a-z-]*settings[a-z-]*"[^>]*data-i18n-title="nav\.settings"/.test(q)
                      || /data-i18n-title="nav\.settings"/.test(q),
                      `${f}: hat ein Zahnrad in der Titelleiste`);
                // Issues/Feedback gehoert genauso auf JEDE Bereichsseite –
                // es fehlte auf denselben vier Seiten wie das Zahnrad.
                check(/data-i18n-title="sup\.issues"/.test(q),
                      `${f}: hat den Issues-Knopf`);
                check(/js\/issues\.js/.test(q),
                      `${f}: bindet issues.js ein (sonst tut der Knopf nichts)`);
                // Gleiche Reihenfolge wie ueberall: Issues -> Thema -> Home
                // -> Zahnrad -> Abmelden (Vorgabe des Nutzers 2026-08-22).
                const pIss = q.search(/data-i18n-title="sup\.issues"/);
                const pSet = q.search(/data-i18n-title="nav\.settings"/);
                check(pIss >= 0 && pSet >= 0 && pIss < pSet,
                      `${f}: Issues steht vor den Einstellungen`);
                // Der Avatar-Schalter haengt sich zur Laufzeit VOR den
                // Issues-Knopf (avatar.js). Ohne diese Klasse landet er am
                // Theme-Knopf und damit an der falschen Stelle – oder, auf
                // einer Seite ohne beides, frei schwebend ueber dem Inhalt.
                check(/class="[^"]*jv-issues-btn/.test(q),
                      `${f}: Issues-Knopf traegt .jv-issues-btn (Anker fuer den Avatar)`);
                // Die CPU-Anzeige gehoert auf JEDE Bereichsseite. Sie fehlte
                // auf der Haelfte davon (gemeldet 2026-08-22); cpubar.js baut
                // sie selbst auf, muss dafuer aber geladen werden.
                check(/js\/cpubar\.js/.test(q),
                      `${f}: bindet cpubar.js ein (CPU-Anzeige)`);
            }
            check(bereiche.length >= 6,
                  `Bereichsseiten erkannt (${bereiche.length})`, bereiche.join(', '));

            // ── EINE Reihenfolge fuer ALLE Seiten ──────────────────────────
            // Es gab zwei: /chat, /sap, /support, /userchat hatten
            // "Thema -> Home", /email, /excel, /tracks umgekehrt. Wer
            // zwischen den Bereichen wechselt, greift dann jedes zweite Mal
            // daneben. Mehrfach gemeldet.
            //
            // Die Folge steht seit 2026-08-22 fest (Vorgabe des Nutzers), von
            // RECHTS nach links gelesen: Abmelden, Einstellungen, Startseite,
            // Hell/Dunkel, Issues, Avatar, Sprachausgabe, Dokumente. Hier steht
            // sie von links nach rechts, also genau andersherum.
            //
            // Der Avatar-Schalter fehlt in dieser Liste mit Absicht: er
            // entsteht erst zur Laufzeit (avatar.js) und haengt sich vor
            // `.jv-issues-btn` – geprueft wird dafuer die Klasse am Anker.
            const ROLLE = [
                [/lang-toggle/, 'Sprache'],
                [/data-i18n-title="sup\.issues"|title="Issues \/ Feedback"/, 'Issues'],
                [/id="btn-theme-toggle"|id="btn-theme"|theme-icon-|data-i18n-title="chat\.theme"/, 'Thema'],
                [/data-i18n-title="nav\.home"|title="Zum Portal"|href="\/portal"/, 'Home'],
                [/data-i18n-title="nav\.settings"/, 'Zahnrad'],
                [/data-i18n-title="chat\.logout"|title="Abmelden"/, 'Abmelden'],
            ];
            const SOLL = ROLLE.map(r => r[1]);          // die kanonische Folge
            const folgen = {};
            for (const f of seiten) {
                const q = fs.readFileSync(path.join(ROOT, 'frontend', f), 'utf8');
                let m = q.match(/<div class="topbar-right">([\s\S]*?)<\/header>/);
                // /portal und /wissen bauen ihre Leiste flach (kein
                // `topbar-right`): dort ist der Abstandhalter der Anfang der
                // Symbolgruppe und der Abmelden-Knopf ihr Ende. Ohne diesen
                // Zweig fielen ausgerechnet die zwei Seiten heraus, die eine
                // eigene Bauform haben – also die, bei denen ein Umbau am
                // ehesten danebengeht.
                if (!m) m = q.match(/<div class="(?:pt-spacer|wi-spacer)"><\/div>([\s\S]*?id="(?:pt-logout|wi-logout)"[\s\S]*?<\/button>)/);
                if (!m) m = q.match(/<(?:header|div)[^>]*class="[^"]*topbar[^"]*"[^>]*>([\s\S]*?)<\/(?:header|div)>/);
                if (!m) continue;
                const tr = [];
                for (const el of m[1].matchAll(/<(?:button|a|div)\b[^>]*>/g)) {
                    for (const [re_, name] of ROLLE) {
                        if (re_.test(el[0])) { if (!tr.includes(name)) tr.push(name); break; }
                    }
                }
                if (tr.length < 3) continue;
                folgen[f] = tr;
                // Jede VORHANDENE Rolle muss in der kanonischen Reihenfolge
                // stehen – fehlende Symbole sind erlaubt, Vertauschen nicht.
                const erwartet = SOLL.filter(r => tr.includes(r));
                check(tr.join(' → ') === erwartet.join(' → '),
                      `${f}: Symbole in der kanonischen Reihenfolge`,
                      `${tr.join(' → ')}  statt  ${erwartet.join(' → ')}`);
            }
            // Die Gleichheitspruefung gilt nur fuer UNTERSEITEN – erkennbar am
            // Haus-Symbol. /portal ist die Startseite und hat es folgerichtig
            // nicht; es mitzuzaehlen wuerde eine Abweichung melden, die keine
            // ist. Die Reihenfolge selbst wurde oben trotzdem geprueft.
            const unter = Object.fromEntries(
                Object.entries(folgen).filter(([, v]) => v.includes('Home')));
            const eindeutig = new Set(Object.values(unter).map(v => v.join('|')));
            check(eindeutig.size === 1,
                  `Alle ${Object.keys(unter).length} Unterseiten haben DIESELBE Reihenfolge`,
                  [...eindeutig].join('   ///   '));
            check(Object.keys(folgen).includes('portal.html')
                  && Object.keys(folgen).includes('wissen.html'),
                  'auch /portal und /wissen wurden geprueft (flache Leiste)',
                  Object.keys(folgen).join(', '));

            // ── Das SSL-Zertifikat gibt es NUR auf der Startseite ──────────
            // Auf jeder Unterseite war es reine Wiederholung und stand an dem
            // Platz, an dem dort das Haus-Symbol steht (Vorgabe 2026-08-22).
            // Der Dialog #cert-modal in chat.html bleibt: ihn oeffnet das
            // Sicherheits-Banner bei unverschluesselter Verbindung.
            //
            // Geprueft wird die GANZE Datei, nicht ein herausgeschnittener
            // Leisten-Ausschnitt: ein Schnitt, der ins Leere greift, macht die
            // Pruefung trivial gruen (dieselbe Falle wie beim Waechter am
            // 2026-08-18). Der Schluessel steht projektweit nur am Symbol.
            const mitZert = [];
            for (const f of seiten) {
                const q = fs.readFileSync(path.join(ROOT, 'frontend', f), 'utf8');
                if (/data-i18n-title="chat\.ssl_cert"/.test(q)) mitZert.push(f);
            }
            // Seit 2026-11-16 (Vorgabe): "das rechte Schild 'SSL-Zertifikat'
            // download entfernen, das linke Schild 'Sicherheitsstatus' dafuer
            // ueberall" – das Symbol steht auf KEINER Seite mehr. Der Download
            // bleibt im Zertifikat-Dialog des Portals, den das Schild oeffnet;
            // ohne ihn gaebe es keinen Weg mehr zum Zertifikat.
            check(seiten.length >= 10, 'Positivkontrolle: Seiten fuer die Zertifikat-Pruefung', String(seiten.length));
            check(mitZert.length === 0,
                  'Zertifikat-Download-Symbol auf keiner Seite mehr',
                  `gefunden auf: ${mitZert.join(', ')}`);
            {
                const pq = fs.readFileSync(path.join(ROOT, 'frontend', 'portal.html'), 'utf8');
                const dlg = (pq.split('id="cert-modal"')[1] || '').split('<script')[0];
                check(dlg.length > 200 && /href="\/api\/cert"/.test(dlg),
                      'Download des Zertifikats bleibt im Dialog des Portals');
            }

            // ── Die zwei Symbole, die es nur auf EINER Seite gibt ──────────
            // Sie stehen links von Issues und damit vom Avatar-Schalter.
            const chatQ = fs.readFileSync(path.join(ROOT, 'frontend', 'chat.html'), 'utf8');
            check(chatQ.indexOf('id="btn-tts-chat"') >= 0
                  && chatQ.indexOf('id="btn-tts-chat"') < chatQ.indexOf('id="btn-chat-issues"'),
                  'chat.html: Sprachausgabe steht links von Issues');
            const ptQ = fs.readFileSync(path.join(ROOT, 'frontend', 'portal.html'), 'utf8');
            check(ptQ.indexOf('id="pt-info-btn"') >= 0
                  && ptQ.indexOf('id="pt-info-btn"') < ptQ.indexOf('id="pt-issues-btn"'),
                  'portal.html: Dokumente steht links von Issues');
        }
    }

    console.log('\n' + '='.repeat(62));
    console.log(`  ${ok} OK, ${fail} FAIL`);
    console.log('='.repeat(62));
    process.exit(fail ? 1 : 0);
})();
