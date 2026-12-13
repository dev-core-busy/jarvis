#!/usr/bin/env python3
"""
Optische Abnahme "Wissensquellen" in /chat (2026-12-13), hell und dunkel.

Gemessen im ECHTEN Chrome gegen das ECHTE CSS (theme.css + chat.css) und die
ECHTEN Module (kbgroupfilter.js, sqlschemafilter.js, wissensquellen.js) –
jsdom rechnet kein Layout; ob das Fenster deckend ist, im Bild bleibt und die
Listen nicht abschneidet, sieht nur ein Browser. Dazu der Zahnrad-Block
"SQL-Schemata" mit dem Markup, das chat.html ausliefert (zur Laufzeit aus der
Datei geschnitten, nicht abgetippt).

⚠ Die Probeseite liegt NICHT unter frontend/ (Register: test_theme_default
laeuft ueber jede HTML-Datei dort), sondern in einem Wegwerf-Ordner mit
Verweisen auf css/ und js/. Bilder: ~/.cache/jarvis/live_wissensquellen/.
"""
import base64, json, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BILDER = Path.home() / '.cache' / 'jarvis' / 'live_wissensquellen'
OK = FAIL = 0


def check(name, bed, info=''):
    global OK, FAIL
    if bed:
        print(f'  \033[32m✓\033[0m {name}'); OK += 1
    else:
        print(f'  \033[31m✗\033[0m {name}' + (f'  [{info}]' if info else '')); FAIL += 1


def freier_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def zahnrad_markup():
    html = (REPO / 'frontend/chat.html').read_text(encoding='utf-8')
    m = re.search(r'<div id="chat-settings-modal".*?\n</div>\n', html, re.S)
    if not m:
        return None
    # Sichtbar machen und den Wissensquellen-Abschnitt aufklappen.
    return (m.group(0).replace('class="modal-overlay hidden"', 'class="modal-overlay"')
            .replace('<details class="chs-sect" data-chs="kb">', '<details class="chs-sect" data-chs="kb" open>'))


SEITE = """<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<link rel="stylesheet" href="css/theme.css"><link rel="stylesheet" href="css/chat.css">
</head><body>
<script src="js/theme_frueh.js"></script>
<div class="app" style="height:100vh;display:flex;flex-direction:column;justify-content:flex-end">
  <div class="input-bar">
    <div id="kb-filter-slot" style="padding:0 10px 4px;"></div>
    <div class="input-row"><textarea style="flex:1" rows="1">Frage …</textarea></div>
  </div>
</div>
__ZAHNRAD__
<script src="js/icons.js"></script>
<script src="js/sitzung.js"></script>
<script src="js/i18n.js"></script>
<script>
localStorage.setItem('jarvis_token','pruef:tok');
const GRUPPEN=[{id:'g1',name:'Vertrieb',color:'#3b82f6'},{id:'g2',name:'Recht und Verträge',color:'#10b981'},
  {id:'g3',name:'Technik',color:'#f59e0b'},{id:'g4',name:'Handbücher Außendienst 2026 (sehr langer Name)',color:'#ef4444'}];
const SCHEMATA=[{id:'erp',name:'ERP Produktion'},{id:'crm',name:'CRM'}];
window.fetch=async(u)=>{const p=String(u).split('?')[0];
  const a=(b)=>({ok:true,status:200,json:async()=>b});
  if(p==='/api/knowledge/groups')return a({groups:GRUPPEN,darf_ungruppiert:false});
  if(p==='/api/sql/status')return a({ok:true,schemata:SCHEMATA});
  return a({ok:true});};
</script>
<script src="js/kbgroupfilter.js"></script>
<script src="js/sqlschemafilter.js"></script>
<script src="js/wissensquellen.js"></script>
<script>
window.addEventListener('load',()=>{
  window.__wq=window.Wissensquellen.mount({anchor:document.getElementById('kb-filter-slot'),direction:'up',key:'probe'});
  const zeile=(e,an)=>'<label class="chs-kb-row"><input type="checkbox" value="'+e.id+'"'+(an?' checked':'')+'>'+
    '<span class="chs-kb-name">'+e.name+'</span></label>';
  document.getElementById('chs-kb-list').innerHTML=GRUPPEN.map(g=>zeile(g,true)).join('');
  document.getElementById('chs-sql-list').innerHTML=SCHEMATA.map((s,i)=>zeile(s,i===0)).join('');
  document.getElementById('chs-sql-block').hidden=false;
  if(window.applyLang)applyLang();
});
</script>
</body></html>"""


def main():
    global FAIL
    zr = zahnrad_markup()
    if not zr:
        print('\033[31mExit 2: Zahnrad-Dialog in chat.html nicht gefunden\033[0m'); sys.exit(2)
    arbeit = Path(tempfile.mkdtemp(prefix='wqprobe-'))
    (arbeit / 'css').symlink_to(REPO / 'frontend/css')
    (arbeit / 'js').symlink_to(REPO / 'frontend/js')
    BILDER.mkdir(parents=True, exist_ok=True)
    port = freier_port()
    srv = subprocess.Popen([sys.executable, '-m', 'http.server', str(port), '-b', '127.0.0.1'],
                           cwd=arbeit, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    profil = Path(tempfile.mkdtemp(prefix='wqprobe-chrome-'))
    dport = freier_port()
    chrome = subprocess.Popen([
        'google-chrome', '--headless=new', '--no-sandbox', '--disable-gpu',
        f'--remote-debugging-port={dport}', f'--user-data-dir={profil}',
        '--remote-allow-origins=*', '--window-size=1280,860', 'about:blank'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(2.5)
        for _ in range(40):
            try:
                seiten = json.load(urllib.request.urlopen(f'http://127.0.0.1:{dport}/json/list'))
                ziel = [s for s in seiten if s.get('type') == 'page']
                if ziel:
                    break
            except Exception:
                pass
            time.sleep(0.4)
        else:
            print('\033[31mExit 2: kein CDP-Ziel\033[0m'); sys.exit(2)

        import websockets.sync.client as wsc
        ws = wsc.connect(ziel[0]['webSocketDebuggerUrl'], max_size=40 * 1024 * 1024)
        n = [0]

        def ruf(m, p=None):
            n[0] += 1
            ws.send(json.dumps({'id': n[0], 'method': m, 'params': p or {}}))
            while True:
                a = json.loads(ws.recv())
                if a.get('id') == n[0]:
                    return a.get('result', {})

        def js(ausdruck):
            r = ruf('Runtime.evaluate', {'expression': ausdruck, 'returnByValue': True, 'awaitPromise': True})
            return r.get('result', {}).get('value')

        def bild(name):
            d = ruf('Page.captureScreenshot', {'format': 'png'})
            (BILDER / name).write_bytes(base64.b64decode(d.get('data', '')))
            print(f'     Bild: {BILDER / name}')

        (arbeit / 'probe.html').write_text(SEITE.replace('__ZAHNRAD__', ''), encoding='utf-8')
        (arbeit / 'zahnrad.html').write_text(SEITE.replace('__ZAHNRAD__', zr), encoding='utf-8')
        ruf('Page.enable')
        grund = {}
        for thema, dunkel in (('dunkel', True), ('hell', False)):
            print(f'\n\033[1m{thema}\033[0m')
            ruf('Page.addScriptToEvaluateOnNewDocument', {'source':
                f"try{{localStorage.setItem('jarvis_theme','{'dark' if dunkel else 'light'}')}}catch(e){{}}"})
            ruf('Page.navigate', {'url': f'http://127.0.0.1:{port}/probe.html'})
            time.sleep(1.0)
            ruf('Page.reload', {'ignoreCache': True})
            time.sleep(1.8)
            klasse = js('document.body.className') or ''
            check('Thema gesetzt', ('light' not in klasse) if dunkel else ('light' in klasse), klasse)
            bereit = js("!!document.querySelector('.wq-btn') && document.querySelector('.wq-btn').getBoundingClientRect().width")
            if not bereit:
                print('\033[31mExit 2: Knopf nicht aufgebaut (CSS/JS 404?)\033[0m'); sys.exit(2)
            js("document.querySelector('.wq-btn').click()")
            time.sleep(0.4)
            m = js("""(() => {
                const r = e => { if (!e) return null; const b = e.getBoundingClientRect();
                    return { l:b.left, r:b.right, t:b.top, b:b.bottom, w:b.width, h:b.height }; };
                const p = document.querySelector('.wq-panel');
                const cs = getComputedStyle(p);
                const kb = document.querySelector('[data-wq="kb"]'), sq = document.querySelector('[data-wq="sql"]');
                const zeilen = [...p.querySelectorAll('label')].map(r);
                return { btn: r(document.querySelector('.wq-btn')), panel: r(p), offen: !p.hidden,
                    kb: r(kb), sql: r(sq), sqlVerborgen: sq.hidden, grund: cs.backgroundColor,
                    vw: innerWidth, vh: innerHeight, zeilen: zeilen,
                    kbKaesten: kb.querySelectorAll('input[type=checkbox]').length,
                    sqlKaesten: sq.querySelectorAll('input[type=checkbox]').length,
                    badge: document.querySelector('.wq-badge').textContent,
                    trenner: getComputedStyle(sq).borderTopColor,
                    knopfRand: getComputedStyle(document.querySelector('.wq-panel .kbgf-a')).borderTopColor,
                    scrollW: document.documentElement.scrollWidth };
            })()""")
            grund[thema] = m['grund']
            check('Fenster offen', m['offen'])
            check('Fenster deckend', not m['grund'].startswith('rgba') or m['grund'].endswith(', 1)'), m['grund'])
            check('Fenster vollstaendig im Bild', m['panel']['t'] >= 0 and m['panel']['l'] >= 0
                  and m['panel']['r'] <= m['vw'] and m['panel']['b'] <= m['vh'], m['panel'])
            check('Fenster oeffnet nach oben (ueber dem Knopf)', m['panel']['b'] <= m['btn']['t'] + 2,
                  (m['panel']['b'], m['btn']['t']))
            check('beide Abschnitte sichtbar, Gruppen oben', not m['sqlVerborgen'] and m['kb']['h'] > 0
                  and m['sql']['h'] > 0 and m['kb']['b'] <= m['sql']['t'] + 1)
            check('4 Gruppen + 2 Schemata gezeichnet', m['kbKaesten'] == 4 and m['sqlKaesten'] == 2,
                  (m['kbKaesten'], m['sqlKaesten']))
            check('keine Zeile ragt aus dem Fenster', all(z['r'] <= m['panel']['r'] + 1 for z in m['zeilen'] if z))
            # ⚠ Auf /chat ist --fg-rgb auch hell weiss: ein Rand aus --border waere
            # dort weiss auf weiss (gesehen im ersten Screenshot). Gemessen wird,
            # dass Trennlinie und Knopfrand DECKEND und vom Fenstergrund verschieden sind.
            for was, f in (('Trennlinie', m['trenner']), ('Knopfrand "Alle"', m['knopfRand'])):
                check(f'{was} sichtbar (deckend, nicht Fenstergrund)', f.startswith('rgb(') and f != m['grund'],
                      (f, m['grund']))
            check('kein waagerechter Ueberlauf der Seite', m['scrollW'] <= m['vw'], m['scrollW'])
            bild(f'wq_{thema}.png')
            # Teilauswahl + Schema: Abzeichen im Bild
            js("""(() => { const h = (s, an) => { const e = document.querySelector(s); e.checked = an;
                e.dispatchEvent(new Event('change', { bubbles: true })); };
                h('[data-wq="kb"] input[value="g2"]', false); h('[data-wq="sql"] input[value="erp"]', true); })()""")
            time.sleep(0.3)
            b = js("document.querySelector('.wq-badge').textContent")
            check('Abzeichen "3/4 · 1 SQL"', b == '3/4 · 1 SQL', b)
            js("document.body.click()")
            time.sleep(0.2)
            bild(f'wq_abzeichen_{thema}.png')

            # Zahnrad-Block
            ruf('Page.navigate', {'url': f'http://127.0.0.1:{port}/zahnrad.html'})
            time.sleep(2.0)
            z = js("""(() => { const r = e => { const b = e.getBoundingClientRect(); return { t:b.top, b:b.bottom, h:b.height, l:b.left, r:b.right }; };
                const blk = document.getElementById('chs-sql-block');
                const card = document.querySelector('#chat-settings-modal .modal-card');
                if (!blk || !card) return null;
                blk.scrollIntoView({ block: 'center' });
                return { blk: r(blk), card: r(card), kopf: blk.querySelector('h3').textContent,
                         zeilen: blk.querySelectorAll('.chs-kb-row').length,
                         sub: getComputedStyle(blk.querySelector('h3')).display };
            })()""")
            if not z:
                print('\033[31mExit 2: Zahnrad-Dialog nicht aufgebaut\033[0m'); sys.exit(2)
            check('Zahnrad: SQL-Block sichtbar mit Ueberschrift', z['blk']['h'] > 0 and z['kopf'] == 'SQL-Schemata', z['kopf'])
            check('Zahnrad: 2 Schemata-Zeilen', z['zeilen'] == 2, z['zeilen'])
            check('Zahnrad: Block innerhalb der Karte', z['blk']['l'] >= z['card']['l'] and z['blk']['r'] <= z['card']['r'] + 1)
            time.sleep(0.3)
            bild(f'wq_zahnrad_{thema}.png')
        check('hell und dunkel waren zwei Messungen (Fenstergrund verschieden)', grund.get('hell') != grund.get('dunkel'),
              grund)
    finally:
        chrome.kill(); srv.kill()
        shutil.rmtree(arbeit, ignore_errors=True)
        shutil.rmtree(profil, ignore_errors=True)
    print(f'\nErgebnis: {OK} OK, {FAIL} FAIL')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
