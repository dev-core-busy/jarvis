/* Waechter: Postfach-Assistent und Verfassen-Hilfe im Outlook-Add-in (2026-12-03).
 *
 * A. ews.js als REGEL am Syntaxbaum: genau EIN Aufruf von makeEwsRequestAsync
 *    (in `_rufen`), die Vorgangsliste ist genau die vier LESENDEN Vorgaenge,
 *    und keine Vorlage nennt einen schreibenden EWS-Vorgang.
 * B. ews.js in Wirkung gegen eine Postfach-Attrappe: jede Anfrage traegt einen
 *    erlaubten Vorgang, Werte sind XML-maskiert, Papierkorb/Junk/Entwuerfe
 *    fallen heraus, Inhalte kommen in Bloecken, altes Manifest → Klartext.
 * C. Fenster Ende zu Ende (Lesemodus): Weg B schickt INHALTE, Weg A KENNUNGEN,
 *    Rueckfall auf A, kein Weg → Hinweis; Verlauf und Nachverfolgung.
 * D. Fenster Ende zu Ende (Verfassen-Modus): Entwurf, Einfuegen als HTML
 *    (maskiert), Markierung noetig, Betreff uebernehmen.
 * D5. Kein Diktat geht verloren (2026-12-20): Feld weg → Spiegel bzw. Kasten
 *    mit dem Text (bleibt stehen); Reiterwechsel bricht die Aufnahme ab –
 *    mit dem ECHTEN stt.js gegen getUserMedia/MediaRecorder-Attrappen.
 *
 * Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
 */
'use strict';
require('./lib/bilanz')();
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('./lib/jsdom_laden')();
const acorn = require('./lib/acorn_laden')();
const sitzungLaden = require('./lib/sitzung_laden');

const ROOT = path.resolve(__dirname, '..');
const lies = (rel, env) => fs.readFileSync(process.env[env] || path.join(ROOT, rel), 'utf8');
const EWSJS = lies('frontend/addin/ews.js', 'EWS_JS');
const POSTFACHJS = lies('frontend/addin/postfach.js', 'POSTFACH_JS');
const VERFASSENJS = lies('frontend/addin/verfassen.js', 'VERFASSEN_JS');
const MIKROJS = lies('frontend/addin/mikro.js', 'MIKRO_JS');
const STTJS = lies('frontend/js/stt.js', 'STT_JS');
const ADDINJS = lies('frontend/addin/addin.js', 'ADDIN_JS');
const TASKPANE = lies('frontend/addin/taskpane.html', 'TASKPANE_HTML');
const I18N = lies('frontend/js/i18n.js');
const SITZUNG = lies('frontend/js/sitzung.js');
const ICONS = lies('frontend/js/icons.js');

let ok = 0, fail = 0;
function check(b, t, d) {
    if (b) { ok++; console.log('  OK   ' + t); }
    else { fail++; console.log('  FAIL ' + t + (d ? ' – ' + d : '')); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function warte(bed, ms) {
    const ende = Date.now() + (ms || 3000);
    while (Date.now() < ende) { if (bed()) return true; await sleep(20); }
    return bed();
}

function knoten(ast, fn) {
    const raus = [];
    (function lauf(n, eltern) {
        if (!n || typeof n.type !== 'string') return;
        if (fn(n, eltern)) raus.push({ n, eltern: eltern.slice() });
        for (const k of Object.keys(n)) {
            const v = n[k];
            if (Array.isArray(v)) v.forEach((x) => lauf(x, eltern.concat([n])));
            else if (v && typeof v.type === 'string') lauf(v, eltern.concat([n]));
        }
    })(ast, []);
    return raus;
}

/* ═══ A. Regeln am Syntaxbaum ═══════════════════════════════════════════ */
console.log('\nA. ews.js – Regeln am Syntaxbaum');
{
    const ast = acorn.parse(EWSJS, { ecmaVersion: 2020 });
    const aufrufe = knoten(ast, (n) => n.type === 'MemberExpression' && !n.computed &&
        n.property && n.property.name === 'makeEwsRequestAsync');
    const echteAufrufe = aufrufe.filter((a) => {
        const e = a.eltern[a.eltern.length - 1];
        return e && e.type === 'CallExpression' && e.callee === a.n;
    });
    check(echteAufrufe.length === 1, 'genau EIN Aufruf von makeEwsRequestAsync', String(echteAufrufe.length));
    const inRufen = echteAufrufe.every((a) => a.eltern.some((e) =>
        e.type === 'FunctionDeclaration' && e.id && e.id.name === '_rufen'));
    check(echteAufrufe.length > 0 && inRufen, 'der Aufruf steht in _rufen');
    // Kein anderer Zugriff ueber eckige Klammern oder Zeichenkette
    check(!/\[\s*['"]makeEwsRequestAsync['"]\s*\]/.test(EWSJS), 'kein Zugriff per Klammer-Schreibweise');
    const decl = knoten(ast, (n) => n.type === 'VariableDeclarator' && n.id.name === 'VORGAENGE')[0];
    const liste = decl && decl.n.init && decl.n.init.type === 'ArrayExpression'
        ? decl.n.init.elements.map((e) => e.value) : null;
    check(JSON.stringify(liste) === JSON.stringify(['FindFolder', 'GetFolder', 'FindItem', 'GetItem']),
        'VORGAENGE ist genau die Liste der lesenden Vorgaenge', JSON.stringify(liste));
    const schreibend = /<m:(CreateItem|SendItem|DeleteItem|MoveItem|CopyItem|UpdateItem|MarkAsJunk|EmptyFolder|CreateFolder|DeleteFolder|UpdateFolder|MoveFolder|CopyFolder|CreateAttachment|DeleteAttachment|SetUserOofSettings|UpdateInboxRules|ExportItems|UploadItems)\b/;
    const literale = knoten(ast, (n) => n.type === 'Literal' && typeof n.value === 'string')
        .map((x) => x.n.value);
    check(!literale.some((s) => schreibend.test(s)), 'keine Vorlage nennt einen schreibenden EWS-Vorgang');
    // Positivkontrolle der Sonde: sie erkennt einen eingeschmuggelten Vorgang
    check(schreibend.test('<m:SendItem SaveItemToFolder="true">'), 'Positivkontrolle: die Sonde erkennt SendItem');
    // Auch postfach.js / verfassen.js / addin.js rufen EWS nicht selbst
    for (const [name, quelle] of [['postfach.js', POSTFACHJS], ['verfassen.js', VERFASSENJS], ['addin.js', ADDINJS]]) {
        check(quelle.indexOf('makeEwsRequestAsync') < 0, name + ' ruft makeEwsRequestAsync nicht selbst');
    }
}

/* ═══ B. ews.js in Wirkung ══════════════════════════════════════════════ */
const NS = 'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types" xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages"';
function antwort(innen) {
    return '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body ' + NS + '>' + innen + '</s:Body></s:Envelope>';
}
function nachricht(id, o) {
    o = o || {};
    return '<t:Message><t:ItemId Id="' + id + '"/><t:ParentFolderId Id="' + (o.eltern || 'P-INBOX') + '"/>' +
        '<t:Subject>' + (o.betreff || 'Betreff ' + id) + '</t:Subject>' +
        '<t:DateTimeReceived>' + (o.datum || '2026-12-01T10:00:00Z') + '</t:DateTimeReceived>' +
        '<t:ConversationId Id="' + (o.cid || 'CONV1') + '"/>' +
        '<t:From><t:Mailbox><t:Name>' + (o.name || 'Kunde') + '</t:Name><t:EmailAddress>' + (o.von || 'kunde@beispiel.de') +
        '</t:EmailAddress></t:Mailbox></t:From><t:IsRead>' + (o.gelesen ? 'true' : 'false') + '</t:IsRead>' +
        '<t:HasAttachments>false</t:HasAttachments>' +
        (o.body !== undefined ? '<t:Body BodyType="HTML">' + o.body + '</t:Body>' : '') + '</t:Message>';
}
function ewsAttrappe(opt) {
    opt = opt || {};
    const anfragen = [];
    const fn = function (xml, cb) {
        anfragen.push(xml);
        if (opt.fehler) { cb({ status: 'failed', error: { code: 9030, message: 'The operation is not allowed (permission)' } }); return; }
        const op = (/<soap:Body><m:(\w+)/.exec(xml) || [])[1];
        let innen = '<m:ResponseMessages><m:X><m:ResponseCode>NoError</m:ResponseCode>';
        if (op === 'FindFolder') innen += '<t:Folders><t:SearchFolder><t:FolderId Id="F-ALL"/></t:SearchFolder></t:Folders>';
        if (op === 'GetFolder') innen += '<t:Folders><t:Folder><t:FolderId Id="P-TRASH"/></t:Folder><t:Folder><t:FolderId Id="P-JUNK"/></t:Folder><t:Folder><t:FolderId Id="P-DRAFT"/></t:Folder></t:Folders>';
        if (op === 'FindItem') innen += '<m:RootFolder><t:Items>' + (opt.treffer || [
            nachricht('M1', { betreff: 'Angebot Contoso' }),
            nachricht('M2', { eltern: 'P-TRASH', betreff: 'Weggeworfen' }),
            nachricht('M3', { von: 'a@beispiel.de', gelesen: true, betreff: 'Meine Antwort' })]).join('') + '</t:Items></m:RootFolder>';
        if (op === 'GetItem') {
            const ids = []; const re = /<t:ItemId Id="([^"]+)"/g; let m;
            while ((m = re.exec(xml))) ids.push(m[1]);
            innen += '<m:Items>' + ids.map((id) => nachricht(id, { body: '&lt;p&gt;Inhalt ' + id + '&lt;/p&gt;' })).join('') + '</m:Items>';
        }
        innen += '</m:X></m:ResponseMessages>';
        setTimeout(() => cb({ status: 'succeeded', value: antwort(innen) }), 1);
    };
    return { fn, anfragen };
}
function ewsFenster(attrappe) {
    const dom = new JSDOM('<!DOCTYPE html><body></body>', { runScripts: 'outside-only' });
    const w = dom.window;
    w.Office = { context: { mailbox: { makeEwsRequestAsync: attrappe ? attrappe.fn : undefined } } };
    w.eval(EWSJS);
    return w;
}
/* Ein Abschnitt, der an einem fehlenden Element abbricht, ist ein BEFUND (FAIL),
   kein "konnte nicht laufen" – sonst zaehlt eine Sabotage, die ein Bedienelement
   entfernt, als Absturz statt als Biss (Register). */
async function sicher(fn) {
    try { await fn(); } catch (e) { check(false, 'Abschnitt brach ab', String(e && e.message || e).slice(0, 120)); }
}
function vorgangVon(xml) { return (/<soap:Body><m:(\w+)/.exec(xml) || [])[1] || ''; }

(async () => {
    console.log('\nB. ews.js – Wirkung gegen eine Postfach-Attrappe');
    await sicher(async () => {
        const at = ewsAttrappe();
        const w = ewsFenster(at);
        check(!!w.JarvisEws && w.JarvisEws.verfuegbar(), 'Positivkontrolle: JarvisEws geladen und verfuegbar');
        const r = await w.JarvisEws.suchen({ text: 'a"<b>&]]>', von: "o'k", ungelesen: true, ordner: '' }, 10);
        check(at.anfragen.length >= 3, 'Positivkontrolle: Anfragen erreichen die Attrappe', String(at.anfragen.length));
        check(at.anfragen.every((x) => ['FindFolder', 'GetFolder', 'FindItem', 'GetItem'].indexOf(vorgangVon(x)) >= 0),
            'jede Anfrage traegt einen erlaubten Vorgang', at.anfragen.map(vorgangVon).join(','));
        const find = at.anfragen.filter((x) => vorgangVon(x) === 'FindItem')[0] || '';
        check(find.indexOf('a&quot;&lt;b&gt;&amp;]]&gt;') >= 0 && find.indexOf('<b>') < 0,
            'Suchwort XML-maskiert (Anfuehrungszeichen, spitze Klammern, &, ]]>)');
        check(find.indexOf("o&apos;k") >= 0, 'Absender maskiert');
        check(find.indexOf('<t:FolderId Id="F-ALL"/>') >= 0, 'alle Ordner = Suchordner AllItems');
        check(/item:ItemClass"\/><t:Constant Value="IPM.Note"/.test(find), 'eingeschraenkt auf Nachrichten (IPM.Note)');
        check(/message:IsRead"\/><t:FieldURIOrConstant><t:Constant Value="false"/.test(find), 'nur ungelesene als Restriktion');
        const ids = r.treffer.map((k) => k.id);
        check(JSON.stringify(ids) === JSON.stringify(['M1', 'M3']), 'Papierkorb faellt heraus, Reihenfolge bleibt', JSON.stringify(ids));
        const m1 = r.treffer[0] || {};
        check(m1.von === 'kunde@beispiel.de' && m1.betreff === 'Angebot Contoso' && m1.ungelesen === true && m1.gespraech === 'CONV1',
            'Kopf vollstaendig gelesen');

        at.anfragen.length = 0;
        const n = await w.JarvisEws.lesen(['A', 'B', 'C', 'D', 'E']);
        const gets = at.anfragen.filter((x) => vorgangVon(x) === 'GetItem');
        check(gets.length === 2, 'Inhalte in Bloecken zu hoechstens drei', String(gets.length));
        check(n.length === 5 && n[0].html === '<p>Inhalt A</p>' && n[0].text === '', 'HTML-Inhalt kommt als html (Sichtbarkeitspruefung im Server)');
        check(gets[0].indexOf('<t:BodyType>HTML</t:BodyType>') >= 0, 'GetItem verlangt HTML');

        at.anfragen.length = 0;
        const v = await w.JarvisEws.verlauf('CONV-"X"', 40);
        const vf = at.anfragen.filter((x) => vorgangVon(x) === 'FindItem')[0] || '';
        check(vf.indexOf('item:ConversationId"/><t:FieldURIOrConstant><t:Constant Value="CONV-&quot;X&quot;"') >= 0,
            'Verlauf filtert auf die (maskierte) Gespraechskennung');
        check(v.length === 2 && v[0].id === 'M3', 'Verlauf: aelteste zuerst (umgekehrte Trefferfolge)', v.map((x) => x.id).join(','));
    });
    await sicher(async () => {
        const w = ewsFenster(ewsAttrappe({ fehler: true }));
        let fehler = null;
        try { await w.JarvisEws.suchen({ text: 'x' }, 5); } catch (e) { fehler = e; }
        check(!!fehler, 'Positivkontrolle: verweigerter Zugriff wirft');
        const txt = fehler ? w.JarvisEws.fehlerText(fehler, (k, f) => f) : '';
        check(/Manifest-Datei/.test(txt), 'altes Manifest (kein Leserecht) → Klartext mit Handlung', txt);
        const at3 = ewsAttrappe();
        const w3 = ewsFenster(at3);
        let f1 = null, f2 = null;
        try { await w3.JarvisEws._rufen('SendItem', '<m:SendItem SaveItemToFolder="true"></m:SendItem>'); } catch (e) { f1 = e; }
        try { await w3.JarvisEws._rufen('FindItem', '<m:SendItem SaveItemToFolder="true"></m:SendItem>'); } catch (e) { f2 = e; }
        check(!!f1 && !!f2 && at3.anfragen.length === 0,
            'die Schranke weist einen schreibenden Vorgang ab – auch unter erlaubtem Namen', String(at3.anfragen.length));
        const w2 = ewsFenster(null);
        check(!w2.JarvisEws.verfuegbar(), 'ohne makeEwsRequestAsync: nicht verfuegbar');
    });

    /* ═══ C. Fenster, Lesemodus ═══════════════════════════════════════════ */
    async function baueFenster(o) {
        o = o || {};
        const dom = new JSDOM(TASKPANE, { url: 'https://x/addin/taskpane.html', runScripts: 'outside-only' });
        const w = dom.window;
        sitzungLaden(w);
        w.localStorage.setItem('jarvis_token', 'T');
        if (o.klapp !== undefined) w.localStorage.setItem('jarvis_addin_klapp', o.klapp);
        const KONTO = { vorhanden: true, adresse: 'a@beispiel.de', aktiv: true, kanal: 'ews', passwort_gesetzt: true,
            stile: [{ id: 's1', name: 'Förmlich', text: 'x', standard: true }], signaturen: [], server_zugriff: !!(o.wege && o.wege.server),
            antworten: o.antworten || [] };
        const posts = [];
        w.fetch = (u, opt) => {
            const pfad = String(u).split('?')[0];
            const gib = (d, st) => Promise.resolve({ ok: !st, status: st || 200, json: () => Promise.resolve(d) });
            const b = opt && opt.body ? JSON.parse(opt.body) : null;
            if (opt && opt.method === 'POST') posts.push({ pfad, b });
            if (pfad === '/api/me') return gib({ username: 'a', permissions: { email: true } });
            if (pfad === '/api/email/status') return gib({ ok: true, regeln: 0, bereiche: [], server: { ews: true }, grenzen: {},
                konto: KONTO, postfach_wege: o.wege || {} });
            if (pfad === '/api/email/vorlagen') return gib({ ok: true, eigene: [], global: [{ id: 'g1', name: 'Zusammenfassen' }], standard: 'g1' });
            if (pfad === '/api/email/postfach/suche') return gib({ ok: true, beschreibung: 'Text „x“', treffer: [
                { id: 'S1', von: 'k@beispiel.de', betreff: 'Vom Server', datum: '2026-12-01T10:00:00Z' }] });
            if (pfad === '/api/email/postfach/auswerten' || pfad === '/api/email/postfach/verlauf') {
                return gib({ ok: true, text: 'ERGEBNIS [1]', anzahl: 1, weggelassen: 0,
                    zurueckgehalten: pfad === '/api/email/postfach/auswerten' ? (o.zurueck || 0) : 0,
                    quellen: [{ nr: 1, id: 'M1', betreff: 'Angebot Contoso', von: 'k@beispiel.de', datum: '' }] });
            }
            if (pfad === '/api/email/postfach/nachverfolgung') return gib({ ok: true, anzahl: 1, gespraeche: [
                { gespraech: 'CONV1', betreff: 'Offen', anzahl: 2, ungelesen: 1, letzte: { id: 'M1', von: 'k@beispiel.de', datum: '' } }] });
            if (pfad === '/api/email/postfach/filter') return gib({ ok: true, beschreibung: 'Text „Angebot“',
                kriterien: { text: 'Angebot', ordner: '' } });
            if (pfad === '/api/email/answers' && opt && opt.method === 'POST') {
                const neu = { id: 'a' + (KONTO.antworten.length + 1), name: b.name, text: b.text, standard: !!b.standard };
                KONTO.antworten = KONTO.antworten.map((x) => Object.assign({}, x, { standard: neu.standard ? false : x.standard }))
                    .concat([neu]);
                return gib({ ok: true, antworten: KONTO.antworten });
            }
            if (pfad === '/api/email/reply/preview') {
                const a = (KONTO.antworten || []).filter((x) => x.id === b.antwort)[0];
                return gib({ ok: true, text: 'Guten Tag', an: 'x@beispiel.de', stil: '', antwort: a ? a.name : '' });
            }
            if (pfad === '/api/email/entwurf') {
                return gib(o.entwurf || { ok: true, modus: b.modus, text: b.modus === 'betreff' ? 'Neuer Betreff' : 'Hallo <script>x</script>\n\nZweiter Absatz',
                    stil: 'Förmlich', stil_quelle: 'feld', stil_hinweis: '' });
            }
            return gib({ ok: true, eintraege: [], signaturen: [], regeln: [], bereiche: [] });
        };
        w.scrollTo = () => {};
        const geoeffnet = [];
        w.__geoeffnet = geoeffnet;
        w.Office = { onReady: (cb) => cb({}), CoercionType: { Text: 'text', Html: 'html' }, context: { mailbox: {
            userProfile: { emailAddress: 'a@beispiel.de' },
            makeEwsRequestAsync: o.ews ? o.ews.fn : undefined,
            displayMessageForm: (id) => geoeffnet.push(id),
            item: o.item || { itemId: 'AAA', conversationId: 'CONV1', subject: 'Lieferung', from: { emailAddress: 'x@beispiel.de' },
                body: { getAsync: (a, cb) => cb({ status: 'succeeded', value: 'INHALT' }) },
                displayReplyForm: () => {}, displayReplyAllForm: () => {} } } } };
        if (o.stt) w.JarvisSTT = o.stt;   // Attrappe fuer stt.js (Abschnitt D2)
        if (o.medien) o.medien(w);        // getUserMedia/MediaRecorder-Attrappen (D5)
        w.eval(SITZUNG); w.eval(ICONS); w.eval(I18N); w.eval(EWSJS); w.eval(POSTFACHJS);
        if (o.echtStt) w.eval(STTJS);
        w.eval(MIKROJS); w.eval(VERFASSENJS); w.eval(ADDINJS);
        await warte(() => !!w.document.getElementById('ad-msg-box') && w.document.getElementById('ad-msg-box').innerHTML.length > 50);
        await sleep(100);
        return { w, posts, geoeffnet };
    }
    const $ = (w, id) => w.document.getElementById(id);
    const reiter = (w, n) => w.document.querySelector('.ad-tab[data-tab="' + n + '"]').click();

    console.log('\nC1. Weg B (Outlook liest selbst)');
    await sicher(async () => {
        const at = ewsAttrappe();
        const { w, posts, geoeffnet } = await baueFenster({ wege: { client: true, server: false }, ews: at });
        check(!!$(w, 'ad-reply-make'), 'Positivkontrolle: Nachrichten-Reiter gezeichnet');
        reiter(w, 'suche');
        check(!!$(w, 'ad-pf-run'), 'Reiter Suche zeigt die Suche');
        $(w, 'ad-pf-text').value = 'Angebot';
        $(w, 'ad-pf-run').click();
        await warte(() => w.document.querySelectorAll('[data-pf-wahl]').length > 0);
        check(w.document.querySelectorAll('[data-pf-wahl]').length === 2, 'Treffer aus Outlook gelistet (Papierkorb draussen)');
        check(!posts.some((p) => p.pfad === '/api/email/postfach/suche'), 'Weg B: der Server wird NICHT nach dem Postfach gefragt');
        const box = w.document.querySelector('[data-pf-wahl="M3"]');
        box.checked = true; box.dispatchEvent(new w.Event('change'));
        $(w, 'ad-pf-eval').click();
        await warte(() => !!$(w, 'ad-pf-erg-text'));
        const p = posts.filter((x) => x.pfad === '/api/email/postfach/auswerten')[0];
        check(!!p && Array.isArray(p.b.nachrichten) && !p.b.ids, 'Weg B schickt INHALTE (nachrichten), keine Kennungen');
        check(!!p && p.b.nachrichten.length === 1 && p.b.nachrichten[0].id === 'M3', 'nur die Auswahl wird gelesen');
        check(!!p && p.b.art === 'ueberblick', 'Art Überblick als Vorgabe');
        check(($(w, 'ad-pf-erg-text') || {}).value === 'ERGEBNIS [1]', 'Ergebnis steht im Feld');
        check(!/konnten gerade nicht gelesen|could not be read/.test(w.document.body.textContent),
            'ohne zurückgehaltene Nachrichten kein Hinweis darauf');
        const q = w.document.querySelector('[data-pf-open="M1"]');
        if (q) q.click();
        check(geoeffnet.indexOf('M1') >= 0, 'Quelle öffnet die Nachricht in Outlook (displayMessageForm)');

        // Nachverfolgung
        $(w, 'ad-nv-run').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/nachverfolgung'));
        const nv = posts.filter((x) => x.pfad === '/api/email/postfach/nachverfolgung')[0];
        check(!!nv && Array.isArray(nv.b.koepfe) && nv.b.ich[0] === 'a@beispiel.de', 'Nachverfolgung Weg B: Kopfdaten + eigene Adresse');
        await warte(() => !!w.document.querySelector('[data-nv-vl]'));
        check(!!w.document.querySelector('[data-nv-vl]'), 'Gespräch mit Knopf „Verlauf auswerten“ gelistet');

        // Verlauf im Nachrichten-Reiter
        reiter(w, 'mail');
        check(!!$(w, 'ad-vl-run'), 'Block Gesprächsverlauf im Reiter Nachricht');
        $(w, 'ad-vl-run').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/verlauf'));
        const vl = posts.filter((x) => x.pfad === '/api/email/postfach/verlauf')[0];
        check(!!vl && Array.isArray(vl.b.nachrichten) && !vl.b.gespraech, 'Verlauf Weg B: Inhalte statt Kennung');
        await warte(() => !!$(w, 'ad-vl-erg-text'));
        check(($(w, 'ad-vl-erg-text') || {}).value === 'ERGEBNIS [1]', 'Verlauf-Ergebnis im Reiter Nachricht');
        await sleep(250); w.close();
    });

    console.log('\nC2. Weg A (Server liest)');
    await sicher(async () => {
        const { w, posts } = await baueFenster({ wege: { client: false, server: true } });
        reiter(w, 'suche');
        $(w, 'ad-pf-frage').value = 'Was schrieb Contoso?';
        $(w, 'ad-pf-run').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/suche'));
        const f = posts.filter((x) => x.pfad === '/api/email/postfach/filter')[0];
        const s = posts.filter((x) => x.pfad === '/api/email/postfach/suche')[0];
        check(!!f && f.b.frage === 'Was schrieb Contoso?', 'Frage geht zuerst an die Übersetzung');
        check(!!s && s.b.kriterien.text === 'Angebot', 'Suche mit den übersetzten Kriterien');
        await warte(() => w.document.querySelectorAll('[data-pf-wahl]').length > 0);
        check(($(w, 'ad-pf-text') || {}).value === 'Angebot', 'Feld zeigt, wonach gesucht wurde');
        check(($(w, 'ad-pf-art') || {}).value === 'frage', 'mit Frage ist „Frage beantworten“ vorgewählt');
        $(w, 'ad-pf-eval').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/auswerten'));
        const a = posts.filter((x) => x.pfad === '/api/email/postfach/auswerten')[0];
        check(!!a && Array.isArray(a.b.ids) && a.b.ids[0] === 'S1' && !a.b.nachrichten, 'Weg A schickt KENNUNGEN');
        check(!!a && a.b.frage === 'Was schrieb Contoso?' && a.b.art === 'frage', 'Frage geht mit');
        await sleep(250); w.close();
    });

    console.log('\nC2b. Zurückgehaltene Nachrichten werden in der Auswertung genannt');
    await sicher(async () => {
        const { w, posts } = await baueFenster({ wege: { client: false, server: true }, zurueck: 2 });
        reiter(w, 'suche');
        $(w, 'ad-pf-text').value = 'Angebot';
        $(w, 'ad-pf-run').click();
        await warte(() => w.document.querySelectorAll('[data-pf-wahl]').length > 0);
        $(w, 'ad-pf-eval').click();
        await warte(() => !!$(w, 'ad-pf-erg-text'));
        check(posts.some((x) => x.pfad === '/api/email/postfach/auswerten') &&
            ($(w, 'ad-pf-erg-text') || {}).value === 'ERGEBNIS [1]', 'Positivkontrolle: Auswertung angezeigt');
        const hinweise = Array.from(w.document.querySelectorAll('.ad-hint')).map((h) => h.textContent);
        const treffer = hinweise.filter((t) => /\b2\b/.test(t) && /nicht gelesen|could not be read/.test(t));
        check(treffer.length === 1, 'Hinweis nennt die Zahl der zurückgehaltenen Nachrichten (2)', JSON.stringify(hinweise));
        const nachText = Array.from(w.document.querySelectorAll('.ad-hint')).filter((h) => treffer.indexOf(h.textContent) >= 0)[0];
        const feld = $(w, 'ad-pf-erg-text');
        check(!!nachText && !!feld && nachText.parentNode === feld.parentNode &&
            !!(nachText.compareDocumentPosition(feld) & w.Node.DOCUMENT_POSITION_PRECEDING),
            'Hinweis steht beim Ergebnis (hinter dem Ergebnisfeld)');
        await sleep(250); w.close();
    });

    console.log('\nC3. Rückfall und kein Weg');
    await sicher(async () => {
        const { w, posts } = await baueFenster({ wege: { client: true, server: true }, ews: ewsAttrappe({ fehler: true }) });
        reiter(w, 'suche');
        $(w, 'ad-pf-text').value = 'x';
        $(w, 'ad-pf-run').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/suche'));
        check(posts.some((x) => x.pfad === '/api/email/postfach/suche'), 'scheitert Weg B, übernimmt Weg A');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        const { w } = await baueFenster({ wege: { client: false, server: false } });
        reiter(w, 'suche');
        check(!$(w, 'ad-pf-run') && /Serverzugriff/.test($(w, 'ad-suche-box').textContent), 'ohne Weg: Hinweis statt Suche');
        reiter(w, 'mail');
        check(!$(w, 'ad-vl-run') && !!$(w, 'ad-reply-make'), 'ohne Weg: kein Verlauf-Knopf, Antworten bleibt');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        // Schalter an, aber Outlook bietet kein EWS an → Server-Weg, falls erlaubt
        const { w, posts } = await baueFenster({ wege: { client: true, server: true } });
        reiter(w, 'suche');
        $(w, 'ad-pf-text').value = 'x';
        $(w, 'ad-pf-run').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/postfach/suche'));
        check(posts.some((x) => x.pfad === '/api/email/postfach/suche'), 'ohne makeEwsRequestAsync: Server-Weg');
        await sleep(250); w.close();
    });

    /* ═══ D. Verfassen-Modus ══════════════════════════════════════════════ */
    console.log('\nD. Verfassen-Modus');
    function composeItem(o) {
        o = o || {};
        const log = { eingefuegt: [], betreff: [] };
        const item = {
            subject: { getAsync: (cb) => cb({ status: 'succeeded', value: 'Termin' }),
                       setAsync: (v, cb) => { log.betreff.push(v); cb({ status: 'succeeded' }); } },
            to: { getAsync: (cb) => cb({ status: 'succeeded', value: [{ displayName: 'Erika Musterfrau', emailAddress: 'e@beispiel.de' }] }) },
            body: {
                getAsync: (a, cb) => cb({ status: 'succeeded', value: 'ZITAT DER ALTEN MAIL' }),
                getTypeAsync: (cb) => cb({ status: 'succeeded', value: o.typ || 'html' }),
                setSelectedDataAsync: (d, opt, cb) => { log.eingefuegt.push({ d, opt }); cb({ status: 'succeeded' }); }
            },
            getSelectedDataAsync: (art, cb) => cb({ status: 'succeeded', value: { data: o.auswahl || '' } })
        };
        return { item, log };
    }
    await sicher(async () => {
        const { item, log } = composeItem();
        const { w, posts } = await baueFenster({ wege: {}, item });
        const box = $(w, 'ad-msg-box');
        check(!!$(w, 'ad-vf-run'), 'Verfassen-Modus erkannt: Entwurfsfeld steht da');
        check(!$(w, 'ad-reply-make') && box.textContent.indexOf('[object Object]') < 0,
            'kein Antwortvorschlag und kein „[object Object]“');
        check(w.document.querySelector('#ad-vf-stil option[value="auto"]') !== null, 'Stil-Pulldown hat „automatisch“');
        $(w, 'ad-vf-stichworte').value = 'Termin Donnerstag bestätigen';
        $(w, 'ad-vf-stichworte').dispatchEvent(new w.Event('input'));
        $(w, 'ad-vf-run').click();
        await warte(() => !!$(w, 'ad-vf-insert'));
        const p = posts.filter((x) => x.pfad === '/api/email/entwurf')[0];
        check(!!p && p.b.modus === 'entwurf' && p.b.stichworte === 'Termin Donnerstag bestätigen', 'Stichworte gehen an /api/email/entwurf');
        check(!!p && p.b.betreff === 'Termin' && p.b.empfaenger[0] === 'Erika Musterfrau', 'Betreff und Empfänger aus Outlook');
        check(!!p && p.b.zitat === 'ZITAT DER ALTEN MAIL', 'bisheriger Inhalt als Kontext (Haken gesetzt)');
        check(($(w, 'ad-vf-text') || {}).value.indexOf('Hallo') === 0, 'Vorschau zeigt den Text');
        // Breite: width:100% gilt nur im .ad-field (Meldung 2026-12-16: Textfeld
        // passte sich nicht an die Fensterbreite an, es stand ausserhalb).
        check(!!($(w, 'ad-vf-text') && $(w, 'ad-vf-text').closest('.ad-field')), 'Vorschau-Textfeld steht im .ad-field (volle Breite)');
        check(log.eingefuegt.length === 0, 'vor dem Klick wird NICHTS eingefügt');
        $(w, 'ad-vf-insert').click();
        await warte(() => log.eingefuegt.length > 0);
        const e = log.eingefuegt[0] || {};
        check(e.opt && e.opt.coercionType === 'html', 'HTML-Nachricht: Einfügen als HTML');
        check(e.d && e.d.indexOf('&lt;script&gt;') >= 0 && e.d.indexOf('<script>') < 0, 'Text wird beim Umsetzen maskiert');
        check(e.d && (e.d.match(/<p>/g) || []).length === 2, 'Absätze werden zu <p>');

        // Markierung nötig
        const vorher = posts.length;
        w.document.querySelector('[data-vf-modus="kuerzen"]').click();
        await warte(() => /Markiere/.test(($(w, 'ad-vf-status') || {}).textContent || ''));
        check(/Markiere/.test(($(w, 'ad-vf-status') || {}).textContent || '') &&
              !posts.slice(vorher).some((x) => x.pfad === '/api/email/entwurf'), 'ohne Markierung: Hinweis, kein Aufruf');

        // Betreff
        w.document.querySelector('[data-vf-modus="betreff"]').click();
        await warte(() => !!$(w, 'ad-vf-insert'));
        check(!!($(w, 'ad-vf-text') && $(w, 'ad-vf-text').closest('.ad-field')), 'Betreff-Feld steht im .ad-field (volle Breite)');
        $(w, 'ad-vf-insert').click();
        await warte(() => log.betreff.length > 0);
        check(log.betreff[0] === 'Neuer Betreff', 'Betreff wird per subject.setAsync übernommen');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        const { item, log } = composeItem({ typ: 'text', auswahl: 'mein alter Satz' });
        const { w, posts } = await baueFenster({ wege: {}, item });
        w.document.querySelector('[data-vf-modus="foermlicher"]').click();
        await warte(() => !!$(w, 'ad-vf-insert'));
        const p = posts.filter((x) => x.pfad === '/api/email/entwurf')[0];
        check(!!p && p.b.modus === 'foermlicher' && p.b.auswahl === 'mein alter Satz', 'Markierung geht als auswahl mit');
        check(/Markierung ersetzen/.test(($(w, 'ad-vf-insert') || {}).textContent || ''), 'Knopf sagt „Markierung ersetzen“');
        $(w, 'ad-vf-insert').click();
        await warte(() => log.eingefuegt.length > 0);
        const e = log.eingefuegt[0] || {};
        check(e.opt && e.opt.coercionType === 'text' && e.d.indexOf('<p>') < 0, 'Nur-Text-Nachricht: Einfügen als Text, ohne HTML');
        await sleep(250); w.close();
    });

    /* ═══ C4. Klapp-Container im Reiter Nachricht (2026-12-15) ═══════════
       Auswerten, Gespraechsverlauf, Antwort vorschlagen und Mit einer Regel
       verarbeiten sind je ein <details>, Vorgabe ZU; der Zustand bleibt im
       localStorage und ueberlebt das Neuzeichnen des Reiters. */
    console.log('\nC4. Klapp-Container');
    const NAMEN = ['auswerten', 'verlauf', 'antwort', 'regel'];
    const klapp = (w, n) => w.document.querySelector('#ad-msg-box details.ad-klapp[data-klapp="' + n + '"]');
    const gespeichert = (w) => { try { return JSON.parse(w.localStorage.getItem('jarvis_addin_klapp') || '{}'); } catch (e) { return null; } };
    await sicher(async () => {
        const { w } = await baueFenster({ wege: { client: false, server: true } });
        check(!!$(w, 'ad-reply-make') && !!$(w, 'ad-vl-run'), 'Positivkontrolle: Nachrichten-Reiter mit Antwort und Verlauf');
        const alle = Array.from(w.document.querySelectorAll('#ad-msg-box details.ad-klapp')).map((d) => d.getAttribute('data-klapp'));
        check(JSON.stringify(alle) === JSON.stringify(NAMEN), 'vier Klapp-Container in fester Folge', JSON.stringify(alle));
        check(NAMEN.every((n) => klapp(w, n) && !klapp(w, n).open), 'Vorgabe: alle zugeklappt');
        check(NAMEN.every((n) => { const d = klapp(w, n); const s = d && d.querySelector(':scope > summary');
            return !!s && s.textContent.trim().length > 0; }), 'jeder Container hat eine Kopfzeile (summary)');
        const drin = (n, id) => { const d = klapp(w, n); return !!d && !!$(w, id) && d.contains($(w, id)); };
        check(drin('auswerten', 'ad-eval-vorl'), 'Auswerten-Inhalt liegt im Container „auswerten“');
        check(drin('verlauf', 'ad-vl-run'), 'Verlauf-Inhalt liegt im Container „verlauf“');
        check(drin('antwort', 'ad-reply-make') && drin('antwort', 'ad-reply-status'), 'Antwort-Inhalt liegt im Container „antwort“');
        {   // Ohne Regel steht dort der Hinweis „keine aktive Regel“ (bzw. kein Serverzugriff)
            const inh = klapp(w, 'regel') && klapp(w, 'regel').querySelector('.ad-klapp-inhalt');
            check(!!inh && !!inh.querySelector('.ad-empty, .ad-warn, #ad-run-msg') && inh.textContent.trim().length > 20,
                'Regel-Inhalt liegt im Container „regel“', inh ? inh.textContent.slice(0, 80) : 'fehlt');
        }
        check(w.document.querySelectorAll('#ad-msg-box > .ad-h').length === 0, 'keine Ueberschrift mehr ausserhalb eines Containers');

        // Aufklappen wird gespeichert und ueberlebt das Neuzeichnen
        const d = klapp(w, 'antwort');
        d.open = true; d.dispatchEvent(new w.Event('toggle'));
        check((gespeichert(w) || {}).antwort === true, 'Aufklappen wird gespeichert', w.localStorage.getItem('jarvis_addin_klapp'));
        const vlD = klapp(w, 'verlauf'); vlD.open = true;
        $(w, 'ad-vl-run').click();   // Ergebnis zeichnet den Reiter neu
        await warte(() => !!$(w, 'ad-vl-erg-text'));
        check(!!$(w, 'ad-vl-erg-text') && klapp(w, 'antwort') !== d, 'Reiter wurde neu gezeichnet');
        check(klapp(w, 'antwort').open, 'nach dem Neuzeichnen: Antwort bleibt offen');
        check(!klapp(w, 'auswerten').open && !klapp(w, 'regel').open, 'nach dem Neuzeichnen: die anderen bleiben zu');
        // Zuklappen loescht den Eintrag
        const d2 = klapp(w, 'antwort');
        d2.open = false; d2.dispatchEvent(new w.Event('toggle'));
        check(gespeichert(w) && gespeichert(w).antwort === undefined, 'Zuklappen wird gespeichert');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        const { w } = await baueFenster({ wege: { client: false, server: true }, klapp: JSON.stringify({ verlauf: true, regel: true }) });
        check(!!klapp(w, 'verlauf') && klapp(w, 'verlauf').open && klapp(w, 'regel').open, 'gespeicherter Zustand wird beim Start angewandt');
        check(!klapp(w, 'auswerten').open && !klapp(w, 'antwort').open, 'nicht Gespeichertes bleibt zu');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        const { w } = await baueFenster({ wege: { client: false, server: true }, klapp: '[kaputt' });
        check(NAMEN.every((n) => klapp(w, n) && !klapp(w, n).open), 'unlesbarer Speicher: alle zu, kein Absturz');
        await sleep(250); w.close();
    });

    /* ═══ C5. Häufige Antworten im Reiter Nachricht (2026-12-15) ══════════
       Reihenfolge: Häufige Antworten → Stil → Hinweis → Dreieck vor dem Satz
       „Es wird nichts gesendet …“. Gewaehlt wird die KENNUNG, vorausgewaehlt
       die Standard-Antwort; gepflegt im Reiter Vorlagen (bis 2026-12-15 „Antwort-Stil“). */
    console.log('\nC5. Häufige Antworten');
    const ANTW = [{ id: 'a1', name: 'Rückruf', text: 'Wir rufen zurück.', standard: false },
                  { id: 'a2', name: 'Urlaub', text: 'Bin im Urlaub.', standard: true }];
    const vor = (a, b) => !!a && !!b && !!(a.compareDocumentPosition(b) & 4);
    await sicher(async () => {
        const { w, posts } = await baueFenster({ wege: {}, antworten: ANTW });
        const sel = $(w, 'ad-reply-antwort'), stil = $(w, 'ad-reply-stil'), hint = $(w, 'ad-reply-hint'), los = $(w, 'ad-reply-make');
        check(!!los && !!sel && !!stil && !!hint, 'Positivkontrolle: Pulldown, Stil, Hinweis und Dreieck stehen da');
        check(vor(sel, stil) && vor(stil, hint) && vor(hint, los), 'Reihenfolge Häufige Antworten → Stil → Hinweis → Dreieck');
        const lab = sel && w.document.querySelector('label[for="ad-reply-antwort"]');
        check(!!lab && /Häufige Antworten/.test(lab.textContent), 'Beschriftung „Häufige Antworten“');
        const satz = los && los.nextElementSibling;
        check(!!satz && /Es wird nichts gesendet/.test(satz.textContent) && los.parentNode.classList.contains('ad-reply-los'),
            'Dreieck steht direkt vor „Es wird nichts gesendet …“');
        check(!!stil && !stil.parentNode.querySelector('#ad-reply-make'), 'das Dreieck steht nicht mehr am Stil-Pulldown');
        check(!!sel && sel.value === 'a2', 'Standard-Antwort ist vorausgewählt', sel && sel.value);
        check(!!sel && sel.options.length === 3 && sel.options[0].value === '', 'Optionen: frei formulieren + beide Antworten');
        sel.value = 'a1'; sel.dispatchEvent(new w.Event('change'));
        los.click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/reply/preview'));
        const p = posts.filter((x) => x.pfad === '/api/email/reply/preview')[0];
        check(!!p && p.b.antwort === 'a1', 'Vorschlag schickt die gewählte Kennung', p && JSON.stringify(p.b));
        check(!!p && JSON.stringify(p.b).indexOf('Wir rufen zurück') < 0, 'der Antworttext geht NICHT im Rumpf mit');
        await warte(() => !!$(w, 'ad-reply-text'));
        check(/Häufige Antwort: Rückruf/.test(($(w, 'ad-msg-box') || {}).textContent || ''),
            'Vorschlag nennt die verwendete Antwort (vom Server gemeldet)');
        // Verwerfen → Wahl bleibt erhalten
        if ($(w, 'ad-reply-drop')) $(w, 'ad-reply-drop').click();
        await warte(() => !!$(w, 'ad-reply-antwort'));
        check(($(w, 'ad-reply-antwort') || {}).value === 'a1', 'die Wahl überlebt das Neuzeichnen');
        // frei formulieren
        const s2 = $(w, 'ad-reply-antwort'); s2.value = ''; s2.dispatchEvent(new w.Event('change'));
        const n0 = posts.length;
        $(w, 'ad-reply-make').click();
        await warte(() => posts.slice(n0).some((x) => x.pfad === '/api/email/reply/preview'));
        const p2 = posts.slice(n0).filter((x) => x.pfad === '/api/email/reply/preview')[0];
        check(!!p2 && p2.b.antwort === '', '„frei formulieren“ schickt eine leere Kennung');
        await sleep(250); w.close();
    });
    await sicher(async () => {
        const { w, posts } = await baueFenster({ wege: {}, antworten: [] });
        const sel = $(w, 'ad-reply-antwort');
        check(!!sel && sel.options.length === 1 && /Vorlagen/.test(sel.parentNode.textContent),
            'ohne Antworten: Pulldown mit „frei formulieren“ und Hinweis auf den Reiter');
        reiter(w, 'stile');
        check(/Noch keine Antwort/.test(($(w, 'ad-antworten') || {}).textContent || ''), 'Reiter Vorlagen: leere Liste');
        $(w, 'ad-antwort-neu').click();
        check(!!$(w, 'ad-a-name') && !!$(w, 'ad-a-text') && !!$(w, 'ad-a-std'), 'Formular wie bei den Stilen (Name, Text, Standard)');
        $(w, 'ad-a-name').value = 'Zusage'; $(w, 'ad-a-text').value = 'Wir liefern Freitag.'; $(w, 'ad-a-std').checked = true;
        $(w, 'ad-a-save').click();
        await warte(() => posts.some((x) => x.pfad === '/api/email/answers'));
        const p = posts.filter((x) => x.pfad === '/api/email/answers')[0];
        check(!!p && p.b.name === 'Zusage' && p.b.text === 'Wir liefern Freitag.' && p.b.standard === true,
            'Anlegen geht an /api/email/answers mit Name, Text, Standard');
        await warte(() => !!w.document.querySelector('#ad-antworten .ad-card[data-antwort="a1"]'));
        const karte = w.document.querySelector('#ad-antworten .ad-card[data-antwort="a1"]');
        check(!!karte && /Zusage/.test(karte.textContent), 'neue Antwort steht als Karte in der Liste');
        check(!!karte && !!karte.querySelector('[data-act="del"] .jv-ico-trash') && !!karte.querySelector('[data-act="edit"] .jv-ico-pencil'),
            'Karte: Bearbeiten (Stift) und Löschen (Mülleimer)');
        reiter(w, 'mail');
        check(($(w, 'ad-reply-antwort') || {}).value === 'a1', 'neue Standard-Antwort ist im Nachrichten-Reiter vorausgewählt');
        await sleep(250); w.close();
    });

    /* ═══ C6. Reiter Vorlagen: drei Klapp-Container (2026-12-15) ══════════
       Stile, haeufige Antworten und Signaturen stehen fest im HTML als
       <details>, Vorgabe ZU; der Zustand teilt sich den Speicher mit dem
       Reiter Nachricht und wird beim Start wiederhergestellt. */
    console.log('\nC6. Reiter Vorlagen');
    const VNAMEN = ['vorl_stile', 'vorl_antworten', 'vorl_sigs'];
    {   // Rueckfalltext im Markup (sichtbar vor dem ersten applyLang)
        const m = /<button[^>]*data-tab="stile"[^>]*>([^<]*)<\/button>/.exec(TASKPANE);
        check(!!m && m[1].trim() === 'Vorlagen', 'Rueckfalltext im Markup heisst „Vorlagen“', m ? m[1] : 'Knopf fehlt');
    }
    const vk = (w, n) => w.document.querySelector('.ad-pane[data-pane="stile"] details.ad-klapp[data-klapp="' + n + '"]');
    await sicher(async () => {
        const { w } = await baueFenster({ wege: {}, antworten: [] });
        const tab = w.document.querySelector('.ad-tab[data-tab="stile"]');
        check(!!tab && tab.textContent.trim() === 'Vorlagen', 'Reiter heisst „Vorlagen“', tab ? tab.textContent : 'fehlt');
        const pane = w.document.querySelector('.ad-pane[data-pane="stile"]');
        const alle = pane ? Array.from(pane.querySelectorAll('details.ad-klapp')).map((d) => d.getAttribute('data-klapp')) : [];
        check(JSON.stringify(alle) === JSON.stringify(VNAMEN), 'drei Klapp-Container in fester Folge', JSON.stringify(alle));
        check(VNAMEN.every((n) => vk(w, n) && !vk(w, n).open), 'Vorgabe: alle zugeklappt');
        const drin = (n, ids) => { const d = vk(w, n); return !!d && ids.every((id) => !!$(w, id) && d.querySelector('.ad-klapp-inhalt').contains($(w, id))); };
        check(drin('vorl_stile', ['ad-stile', 'ad-stil-neu', 'ad-stil-status', 'ad-help-styles']), 'Stile liegen im Container „vorl_stile“');
        check(drin('vorl_antworten', ['ad-antworten', 'ad-antwort-neu', 'ad-antwort-status', 'ad-help-answers']), 'Häufige Antworten liegen im Container „vorl_antworten“');
        check(drin('vorl_sigs', ['ad-sigs', 'ad-sig-neu', 'ad-sig-import', 'ad-sig-status', 'ad-help-sigs']), 'Signaturen liegen im Container „vorl_sigs“');
        check(pane && pane.querySelectorAll(':scope > .ad-h').length === 0, 'keine Ueberschrift ausserhalb eines Containers');
        const d = vk(w, 'vorl_antworten');
        d.open = true; d.dispatchEvent(new w.Event('toggle'));
        check((gespeichert(w) || {}).vorl_antworten === true, 'Aufklappen wird gespeichert', w.localStorage.getItem('jarvis_addin_klapp'));
        d.open = false; d.dispatchEvent(new w.Event('toggle'));
        check(!('vorl_antworten' in (gespeichert(w) || {})), 'Zuklappen wird gespeichert');
        // ⓘ in einer zugeklappten Kopfzeile oeffnet den Container mit der Erklaerung
        const info = vk(w, 'vorl_sigs').querySelector('summary .ad-info');
        info.click();
        check(vk(w, 'vorl_sigs').open && $(w, 'ad-help-sigs').classList.contains('is-open'),
            'ⓘ im zugeklappten Container klappt ihn auf und zeigt die Erklaerung');
        await sleep(100); w.close();
    });
    await sicher(async () => {
        const { w } = await baueFenster({ wege: {}, antworten: [], klapp: JSON.stringify({ vorl_sigs: true, antwort: true }) });
        check(vk(w, 'vorl_sigs') && vk(w, 'vorl_sigs').open, 'gespeicherter Zustand wird beim Start wiederhergestellt');
        check(vk(w, 'vorl_stile') && !vk(w, 'vorl_stile').open && !vk(w, 'vorl_antworten').open, 'nicht gemerkte Container bleiben zu');
        await sleep(100); w.close();
    });

    /* ═══ D2. Spracheingabe an den Stichworten (2026-12-16) ═══════════════
       stt.js nimmt auf und schickt an /api/stt (eigener Server). Hier eine
       Attrappe mit der ECHTEN Schnittstelle (verfuegbar/starten mit den
       Rueckrufen onStart/onVerarbeitung/onText/onFehler/onEnde -> {stoppen,
       abbrechen}); stt.js selbst ist im Chat im Einsatz. */
    console.log('\nD2. Spracheingabe (Stichworte)');
    {
        // Einbindung: stt.js steht in taskpane.html VOR verfassen.js (sonst ist
        // JarvisSTT beim Zeichnen nicht da und der Knopf fehlt still).
        const srcs = [...TASKPANE.matchAll(/<script[^>]*\ssrc="([^"]+)"/g)].map((m) => m[1].split('?')[0]);
        const iStt = srcs.indexOf('/static/js/stt.js'), iMi = srcs.indexOf('/static/addin/mikro.js'),
            iAd = srcs.indexOf('/static/addin/addin.js');
        check(iStt >= 0 && iMi > iStt && iAd > iMi, 'taskpane.html lädt stt.js, dann mikro.js, dann addin.js');
    }
    function sttAttrappe(verfuegbar) {
        const log = { laeufe: [], gestoppt: 0, abgebrochen: 0 };
        return { log, verfuegbar: () => verfuegbar, starten: (opt) => {
            const lauf = { opt, stoppen: () => { log.gestoppt++; }, abbrechen: () => { log.abgebrochen++; } };
            log.laeufe.push(lauf);
            return lauf;
        } };
    }
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { item } = composeItem({ typ: 'html' });
        const { w } = await baueFenster({ wege: {}, item, stt });
        const mic = $(w, 'ad-vf-stichworte-mic');
        check(!!$(w, 'ad-vf-stichworte'), 'Positivkontrolle: Verfassen-Modus gezeichnet');
        check(!!mic, 'Mikrofon-Knopf steht an den Stichworten');
        check(!!mic && mic.closest('.ad-field') === $(w, 'ad-vf-stichworte').closest('.ad-field'),
            'Knopf sitzt im selben Feld wie die Stichworte');
        check(!!mic && !!mic.getAttribute('aria-label') && !!mic.title, 'Knopf trägt title und aria-label');
        $(w, 'ad-vf-stichworte').value = 'Termin bestätigen';
        $(w, 'ad-vf-stichworte').dispatchEvent(new w.Event('input'));
        mic.click();
        const l = stt.log.laeufe[0];
        check(!!l, 'Klick startet die Aufnahme');
        check(!!l && l.opt.token === 'T', 'Aufnahme bekommt das Anmelde-Token des Fensters');
        check($(w, 'ad-vf-stichworte-mic').classList.contains('is-aufnahme') && $(w, 'ad-vf-stichworte-mic').getAttribute('aria-pressed') === 'true',
            'Knopf zeigt „Aufnahme läuft“');
        if (l) l.opt.onStart();
        check(($(w, 'ad-vf-status').textContent || '').length > 0, 'Hinweis „Ich höre zu“ steht da');
        check(!!l && l.opt.pauseMs === 800, 'Sprech-Ende nach 800 ms Stille (pauseMs an stt.js)');
        const mk = () => $(w, 'ad-vf-stichworte-mic');
        check(!mk().classList.contains('is-pegel'), 'vor dem ersten Pegel: kein Ausschlag');
        if (l && l.opt.onPegel) l.opt.onPegel(0.6, true);
        check(mk().classList.contains('is-pegel') && mk().style.getPropertyValue('--pegel') === '0.6',
            'Pegel erkannt: Symbol schlägt aus (is-pegel, --pegel = Stufe)');
        if (l && l.opt.onPegel) l.opt.onPegel(0.05, false);
        check(!mk().classList.contains('is-pegel') && mk().style.getPropertyValue('--pegel') === '0',
            'unter der Sprachschwelle: Ausschlag weg');
        if (l && l.opt.onPegel) l.opt.onPegel(0.9, true);
        $(w, 'ad-vf-stichworte-mic').click();
        check(stt.log.gestoppt === 1 && stt.log.laeufe.length === 1, 'zweiter Klick beendet die Aufnahme (kein zweiter Lauf)');
        if (l) l.opt.onVerarbeitung();
        check(!!$(w, 'ad-vf-status').querySelector('.jv-pkg-spin'), 'beim Erkennen dreht der Kreis');
        check($(w, 'ad-vf-stichworte-mic').disabled, 'während des Erkennens ist der Knopf gesperrt');
        check(!$(w, 'ad-vf-stichworte-mic').classList.contains('is-pegel'), 'beim Erkennen kein Ausschlag mehr');
        if (l && l.opt.onPegel) l.opt.onPegel(0.9, true);
        check(!$(w, 'ad-vf-stichworte-mic').classList.contains('is-pegel'), 'späte Pegelmeldung nach Aufnahme-Ende wird ignoriert');
        if (l) { l.opt.onText('Unterlagen bis Freitag'); l.opt.onEnde(); }
        check($(w, 'ad-vf-stichworte').value === 'Termin bestätigen, Unterlagen bis Freitag',
            'erkannter Text wird an die Stichworte ANGEHÄNGT');
        check(!$(w, 'ad-vf-insert'), 'nichts wird automatisch entworfen');
        check(!$(w, 'ad-vf-stichworte-mic').disabled && !$(w, 'ad-vf-stichworte-mic').classList.contains('is-aufnahme')
            && !$(w, 'ad-vf-status').querySelector('.jv-pkg-spin'), 'nach dem Ende: Knopf wieder frei, kein Kreis');
        // Gespiegelt: der Entwurf schickt den ergänzten Text
        $(w, 'ad-vf-run').click();
        await warte(() => !!$(w, 'ad-vf-insert'));
        check(($(w, 'ad-vf-stichworte') || {}).value === 'Termin bestätigen, Unterlagen bis Freitag',
            'Stichworte überleben das Neuzeichnen');
        // Freigabe verweigert -> Klartext
        $(w, 'ad-vf-stichworte-mic').click();
        const l2 = stt.log.laeufe[1];
        if (l2) { l2.opt.onFehler('kein_zugriff'); l2.opt.onEnde(); }
        check(/Outlook/.test($(w, 'ad-vf-status').textContent || ''), 'verweigerte Freigabe: Meldung nennt Outlook');
        await sleep(100); w.close();
    });
    await sicher(async () => {
        const { item } = composeItem({ typ: 'html' });
        const { w } = await baueFenster({ wege: {}, item, stt: sttAttrappe(false) });
        check(!!$(w, 'ad-vf-stichworte') && !$(w, 'ad-vf-stichworte-mic'), 'kann das Fenster nicht aufnehmen: kein Knopf');
        await sleep(100); w.close();
    });

    /* ═══ D3. Spracheingabe an Hinweis (Antwort vorschlagen) und Frage (Suche) ═══
       Derselbe Baustein mikro.js; geprueft wird je Feld: Knopf da, Aufnahme
       startet mit Token, Text wird ANGEHAENGT, nichts wird ausgeloest. */
    console.log('\nD3. Spracheingabe (Hinweis, Frage)');
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { w, posts } = await baueFenster({ wege: { server: true }, stt, klapp: JSON.stringify({ antwort: true }) });
        check(!!$(w, 'ad-reply-hint'), 'Positivkontrolle: Feld „Hinweis“ gezeichnet');
        const mic = $(w, 'ad-reply-hint-mic');
        check(!!mic && mic.closest('.ad-field') === $(w, 'ad-reply-hint').closest('.ad-field'), 'Mikrofon am Feld „Hinweis“');
        $(w, 'ad-reply-hint').value = 'freundlich';
        const vorher = posts.length;
        if (mic) mic.click();
        const l = stt.log.laeufe[0];
        check(!!l && l.opt.token === 'T', 'Hinweis: Aufnahme startet mit Token');
        if (l) { l.opt.onVerarbeitung(); }
        check(!!$(w, 'ad-reply-status').querySelector('.jv-pkg-spin'), 'Hinweis: Kreis im Status der Antwort');
        if (l) { l.opt.onText('Termin absagen'); l.opt.onEnde(); }
        check($(w, 'ad-reply-hint').value === 'freundlich, Termin absagen', 'Hinweis: Text wird angehängt');
        check(!posts.slice(vorher).some((x) => x.pfad === '/api/email/reply/preview'), 'Hinweis: kein Vorschlag ausgelöst');
        reiter(w, 'suche');
        check(!!$(w, 'ad-pf-frage'), 'Positivkontrolle: Feld „Frage“ gezeichnet');
        const mic2 = $(w, 'ad-pf-frage-mic');
        check(!!mic2 && mic2.closest('.ad-field') === $(w, 'ad-pf-frage').closest('.ad-field'), 'Mikrofon am Feld „Frage“');
        const vorher2 = posts.length;
        if (mic2) mic2.click();
        const l2 = stt.log.laeufe[1];
        check(!!l2 && l2.opt.token === 'T', 'Frage: Aufnahme startet mit Token');
        if (l2) { l2.opt.onText('Was schrieb Contoso im November?'); l2.opt.onEnde(); }
        check($(w, 'ad-pf-frage').value === 'Was schrieb Contoso im November?', 'Frage: leeres Feld bekommt den Text');
        check(!posts.slice(vorher2).some((x) => /\/api\/email\/postfach\//.test(x.pfad)), 'Frage: keine Suche ausgelöst');
        reiter(w, 'mail'); reiter(w, 'suche');
        check(($(w, 'ad-pf-frage') || {}).value === 'Was schrieb Contoso im November?', 'Frage überlebt den Reiterwechsel');
        if (l2) { $(w, 'ad-pf-frage-mic').click(); const l3 = stt.log.laeufe[2]; if (l3) { l3.opt.onFehler('kein_zugriff'); l3.opt.onEnde(); } }
        check(/Outlook/.test(($(w, 'ad-pf-status') || {}).textContent || ''), 'Frage: verweigerte Freigabe nennt Outlook');
        await sleep(100); w.close();
    });
    await sicher(async () => {
        const { w } = await baueFenster({ wege: { server: true }, stt: sttAttrappe(false), klapp: JSON.stringify({ antwort: true }) });
        reiter(w, 'suche');
        check(!!$(w, 'ad-pf-frage') && !$(w, 'ad-pf-frage-mic'), 'ohne Aufnahme: kein Knopf an der Frage');
        reiter(w, 'mail');
        check(!!$(w, 'ad-reply-hint') && !$(w, 'ad-reply-hint-mic'), 'ohne Aufnahme: kein Knopf am Hinweis');
        await sleep(100); w.close();
    });

    /* ═══ D4. Hinweis zu „Antwort vorschlagen“ ueberlebt das Neuzeichnen (Befund 11, 2026-12-20) ═══
       `zeichneNachricht()` legt das Feld neu an (Statuslauf, Sprachwechsel,
       Vorlagen geladen, Ende einer Auswertung). Ohne Spiegel war Getipptes und
       Diktiertes danach weg. Ausgeloest wird ueber den ECHTEN Sprachknopf. */
    console.log('\nD4. Hinweis ueberlebt das Neuzeichnen');
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { w, posts } = await baueFenster({ wege: { server: true }, stt, klapp: JSON.stringify({ antwort: true }) });
        const neuZeichnen = async () => {
            const alt = $(w, 'ad-reply-hint');
            $(w, 'ad-lang').click();
            await warte(() => !!$(w, 'ad-reply-hint') && $(w, 'ad-reply-hint') !== alt);
            return $(w, 'ad-reply-hint') !== alt;
        };
        check(!!$(w, 'ad-reply-hint') && !!$(w, 'ad-lang'), 'Positivkontrolle: Feld „Hinweis“ und Sprachknopf da');
        const h = $(w, 'ad-reply-hint');
        const GETIPPT = 'bitte "absagen" <freundlich> & kurz';
        h.value = GETIPPT; h.dispatchEvent(new w.Event('input'));
        check(await neuZeichnen(), 'Positivkontrolle: das Feld wurde neu angelegt');
        check(($(w, 'ad-reply-hint') || {}).value === GETIPPT, '⚠ getippter Hinweis überlebt das Neuzeichnen (samt " < &)',
            ($(w, 'ad-reply-hint') || {}).value);
        const mic = $(w, 'ad-reply-hint-mic');
        if (mic) mic.click();
        const l = stt.log.laeufe[0];
        if (l) { l.opt.onText('Termin'); l.opt.onEnde(); }
        check(!!l, 'Positivkontrolle: Diktat gestartet');
        await neuZeichnen();
        check(($(w, 'ad-reply-hint') || {}).value === GETIPPT + ', Termin', '⚠ diktierter Text überlebt das Neuzeichnen',
            ($(w, 'ad-reply-hint') || {}).value);
        const n0 = posts.length;
        $(w, 'ad-reply-make').click();
        await warte(() => posts.slice(n0).some((x) => x.pfad === '/api/email/reply/preview'));
        const p = posts.slice(n0).filter((x) => x.pfad === '/api/email/reply/preview')[0];
        check(!!p && p.b.hinweis === GETIPPT + ', Termin', 'Vorschlag schickt den gespiegelten Hinweis', p && p.b.hinweis);
        // „Neu“ zeichnet ohne eigenes Leeren – leer ist der Hinweis nur, weil der
        // erfolgreiche Vorschlag ihn verbraucht hat.
        await warte(() => !!$(w, 'ad-reply-new'));
        if ($(w, 'ad-reply-new')) $(w, 'ad-reply-new').click();
        await warte(() => !!$(w, 'ad-reply-hint'));
        check(!!$(w, 'ad-reply-hint') && $(w, 'ad-reply-hint').value === '', 'nach dem Vorschlag beginnt der Hinweis leer',
            ($(w, 'ad-reply-hint') || {}).value);
        await sleep(100); w.close();
    });

    /* ═══ D5. Kein Diktat geht verloren (2026-12-20) ═════════════════════
       Endet ein Diktat, waehrend das Feld nicht im DOM ist, stand vorher
       nichts mehr da (anhaengen stieg wortlos aus, die Statuszeile wurde
       geleert). Jetzt: Spiegel des Moduls + Hinweis, sonst Kasten. Und ein
       Reiterwechsel bricht die Aufnahme ab. */
    console.log('\nD5. Diktat ohne Feld, Reiterwechsel');
    const sichtbar = (el) => { for (let e = el; e; e = e.parentElement) { if (e.classList && e.classList.contains('hidden')) return false; } return !!el; };
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { w } = await baueFenster({ wege: { server: true }, stt, klapp: JSON.stringify({ antwort: true }) });
        check(!!$(w, 'ad-reply-hint-mic'), 'Positivkontrolle: Mikrofon am Hinweis');
        $(w, 'ad-reply-hint-mic').click();
        const l = stt.log.laeufe[0];
        check(!!l, 'Positivkontrolle: Diktat gestartet');
        // Vorschlag erzeugen: das Hinweisfeld verschwindet
        $(w, 'ad-reply-make').click();
        await warte(() => !!$(w, 'ad-reply-text'));
        check(!!$(w, 'ad-reply-text') && !$(w, 'ad-reply-hint'), 'Positivkontrolle: Vorschlag steht, Hinweisfeld ist weg');
        if (l) { l.opt.onText('Nachtrag Freitag'); l.opt.onEnde(); }
        const st = ($(w, 'ad-reply-status') || {}).textContent || '';
        check(st.indexOf('Nachtrag Freitag') >= 0, '⚠ Feld weg: Statuszeile nennt den gespeicherten Text', st);
        check(!$(w, 'ad-mic-rest'), 'mit Spiegel und Statuszeile kein zusätzlicher Kasten');
        if ($(w, 'ad-reply-new')) $(w, 'ad-reply-new').click();
        await warte(() => !!$(w, 'ad-reply-hint'));
        check(($(w, 'ad-reply-hint') || {}).value === 'Nachtrag Freitag', '⚠ Text landet im Spiegel und steht danach im Hinweisfeld',
            ($(w, 'ad-reply-hint') || {}).value);

        // Spiegel, aber auch die Statuszeile fehlt → Kasten
        $(w, 'ad-reply-hint-mic').click();
        const l2 = stt.log.laeufe[1];
        $(w, 'ad-reply-hint').remove(); $(w, 'ad-reply-status').remove();
        if (l2) { l2.opt.onText('zweites Stück'); l2.opt.onEnde(); }
        const box = $(w, 'ad-mic-rest');
        check(!!box && sichtbar(box), '⚠ ohne Statuszeile: sichtbarer Kasten mit dem Text');
        check(($(w, 'ad-mic-rest-wert') || {}).value === 'zweites Stück', 'Kasten enthält den erkannten Text', ($(w, 'ad-mic-rest-wert') || {}).value);

        // Modul ohne Spiegel → Kasten; Text bleibt Text, Kasten bleibt stehen
        const pane = w.document.querySelector('[data-pane="mail"]');
        const div = w.document.createElement('div');
        div.innerHTML = '<input id="ad-probe">' + w.JarvisAddinMikro.knopf('ad-probe', 'addin.mic', 'x') + '<p id="ad-probe-status"></p>';
        pane.appendChild(div);
        w.JarvisAddinMikro.binden('ad-probe', 'ad-probe-status', 'addin.mic', 'x');
        check(!!$(w, 'ad-probe-mic'), 'Positivkontrolle: Probefeld mit Mikrofon');
        $(w, 'ad-probe-mic').click();
        const l3 = stt.log.laeufe[2];
        $(w, 'ad-probe').remove();
        if (l3) { l3.opt.onText('Freier <b>Satz</b>'); l3.opt.onEnde(); }
        check(($(w, 'ad-mic-rest-wert') || {}).value === 'zweites Stück\nFreier <b>Satz</b>', '⚠ ohne Spiegel: Text kommt in den Kasten (je Diktat eine Zeile)',
            ($(w, 'ad-mic-rest-wert') || {}).value);
        check(!!$(w, 'ad-mic-rest') && !$(w, 'ad-mic-rest').querySelector('b'), 'erkannter Text wird nie Markup');
        check(w.document.querySelectorAll('#ad-mic-rest').length === 1, 'ein Kasten, nicht einer je Diktat');
        await sleep(4000);
        check(!!$(w, 'ad-mic-rest'), '⚠ Kasten verschwindet nicht von selbst');
        check(!!$(w, 'ad-mic-rest-copy'), 'Kasten hat „Kopieren“');
        if ($(w, 'ad-mic-rest-zu')) $(w, 'ad-mic-rest-zu').click();
        check(!$(w, 'ad-mic-rest'), 'Schließen nimmt den Kasten weg');
        await sleep(100); w.close();
    });
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { w } = await baueFenster({ wege: { server: true }, stt });
        reiter(w, 'suche');
        check(!!$(w, 'ad-pf-frage-mic'), 'Positivkontrolle: Mikrofon an der Frage');
        $(w, 'ad-pf-frage-mic').click();
        const l = stt.log.laeufe[0];
        $(w, 'ad-pf-frage').remove();
        if (l) { l.opt.onText('Wer schrieb zuletzt?'); l.opt.onEnde(); }
        check((($(w, 'ad-pf-status') || {}).textContent || '').indexOf('Wer schrieb zuletzt?') >= 0, 'Frage: Feld weg → Statuszeile nennt den Text');
        reiter(w, 'mail'); reiter(w, 'suche');
        check(($(w, 'ad-pf-frage') || {}).value === 'Wer schrieb zuletzt?', '⚠ Frage: Text im Spiegel, nach dem Neuzeichnen im Feld',
            ($(w, 'ad-pf-frage') || {}).value);
        // Reiterwechsel bricht eine laufende Aufnahme ab, nicht aber das Erkennen
        $(w, 'ad-pf-frage-mic').click();
        const l2 = stt.log.laeufe[1];
        if (l2) l2.opt.onStart();
        check((($(w, 'ad-pf-status') || {}).textContent || '').length > 0, 'Positivkontrolle: „Ich höre zu“ steht da');
        reiter(w, 'mail');
        check(stt.log.abgebrochen === 1, '⚠ Reiterwechsel ruft abbrechen()', String(stt.log.abgebrochen));
        check((($(w, 'ad-pf-status') || {}).textContent || '') === '', 'Reiterwechsel nimmt „Ich höre zu“ weg');
        if (l2) l2.opt.onEnde();
        reiter(w, 'suche');
        $(w, 'ad-pf-frage-mic').click();
        const l3 = stt.log.laeufe[2];
        if (l3) l3.opt.onVerarbeitung();
        reiter(w, 'mail');
        check(stt.log.abgebrochen === 1, 'beim Erkennen kein Abbruch (Mikrofon ist schon frei, Text kommt noch)', String(stt.log.abgebrochen));
        await sleep(100); w.close();
    });
    await sicher(async () => {
        const stt = sttAttrappe(true);
        const { item } = composeItem({ typ: 'html' });
        const { w, posts } = await baueFenster({ wege: {}, item, stt });
        check(!!$(w, 'ad-vf-stichworte-mic'), 'Positivkontrolle: Mikrofon an den Stichworten');
        $(w, 'ad-vf-stichworte-mic').click();
        const l = stt.log.laeufe[0];
        $(w, 'ad-vf-stichworte').remove();
        if (l) { l.opt.onText('Angebot nachfassen'); l.opt.onEnde(); }
        const n0 = posts.length;
        $(w, 'ad-vf-run').click();
        await warte(() => posts.slice(n0).some((x) => x.pfad === '/api/email/entwurf'));
        const e = posts.slice(n0).filter((x) => x.pfad === '/api/email/entwurf')[0];
        check(!!e && e.b.stichworte === 'Angebot nachfassen', '⚠ Stichworte: diktierter Text im Spiegel, der Entwurf schickt ihn', e && e.b.stichworte);
        await sleep(100); w.close();
    });
    await sicher(async () => {
        // ECHTES stt.js: Mikrofon-Stream und MediaRecorder als Attrappen mit echter Form
        const med = { spuren: [], recs: [], stt: 0 };
        const medien = (w) => {
            const spur = { kind: 'audio', readyState: 'live', stop() { this.readyState = 'ended'; } };
            med.spuren.push(spur);
            const strom = { getTracks: () => med.spuren.slice(), getAudioTracks: () => med.spuren.slice() };
            Object.defineProperty(w.navigator, 'mediaDevices', { configurable: true,
                value: { getUserMedia: () => Promise.resolve(strom) } });
            w.MediaRecorder = class {
                constructor(s, o) { this.stream = s; this.state = 'inactive'; this.mimeType = (o && o.mimeType) || 'audio/webm';
                    this.ondataavailable = null; this.onstop = null; med.recs.push(this); }
                static isTypeSupported(t) { return t === 'audio/webm'; }
                start() { this.state = 'recording'; }
                stop() { this.state = 'inactive'; setTimeout(() => { if (this.onstop) this.onstop(); }, 1); }
            };
        };
        const { w } = await baueFenster({ wege: { server: true }, echtStt: true, medien, klapp: JSON.stringify({ antwort: true }) });
        const altFetch = w.fetch;
        w.fetch = (u, opt) => { if (String(u).split('?')[0] === '/api/stt') { med.stt++; return Promise.resolve({ ok: true, json: () => Promise.resolve({ text: 'X' }) }); } return altFetch(u, opt); };
        const echt = w.JarvisSTT.starten;
        let abbr = 0;
        w.JarvisSTT.starten = (opt) => { const h = echt(opt); const a = h.abbrechen; h.abbrechen = () => { abbr++; return a(); }; return h; };
        check(!!w.JarvisSTT.verfuegbar() && !!$(w, 'ad-reply-hint-mic'), 'Positivkontrolle: echtes stt.js verfügbar, Knopf da');
        $(w, 'ad-reply-hint-mic').click();
        await warte(() => med.recs.length > 0 && med.recs[0].state === 'recording');
        check(med.recs.length === 1 && med.recs[0].state === 'recording' && med.spuren[0].readyState === 'live',
            'Positivkontrolle: Aufnahme läuft (MediaRecorder aktiv, Spur offen)');
        reiter(w, 'suche');
        await warte(() => med.spuren.every((s) => s.readyState === 'ended') && !!$(w, 'ad-reply-hint-mic') &&
            !$(w, 'ad-reply-hint-mic').classList.contains('is-aufnahme'));
        check(abbr === 1, '⚠ Reiterwechsel ruft abbrechen() am echten Lauf', String(abbr));
        check(med.spuren.every((s) => s.readyState === 'ended'), '⚠ Mikrofon frei: alle Spuren des Streams gestoppt');
        check(med.recs[0].state === 'inactive', 'MediaRecorder angehalten');
        check(!$(w, 'ad-reply-hint-mic').classList.contains('is-aufnahme') && $(w, 'ad-reply-hint-mic').getAttribute('aria-pressed') === 'false',
            'Knopf zeigt keine Aufnahme mehr');
        await sleep(150);
        check(med.stt === 0, 'abgebrochene Aufnahme wird nicht hochgeladen');
        await sleep(100); w.close();
    });

    console.log('\n' + (fail ? '✗' : '✓') + ' ' + ok + ' bestanden, ' + fail + ' fehlgeschlagen');
    process.exit(fail ? 1 : 0);
})();
