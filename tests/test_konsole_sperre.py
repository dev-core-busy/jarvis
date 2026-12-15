#!/usr/bin/env python3
"""Waechter: die VM-Konsole wird nach dem Hochfahren gesperrt (Betreiberentscheid 2026-12-02).

Anlass: GRUB-Kennwort aktiv, aber DEV fuhr direkt in die angemeldete
Cinnamon-Sitzung von `jarvis` hoch (automatische Anmeldung fuer noVNC, Sperre
per dconf aus) – jeder mit Zugang zur vSphere-Konsole sass im Desktop.

A. lock_desktop_screen() AUSGEFUEHRT (Attrappe fuer subprocess): sperrt als
   Sitzungsbenutzer, meldet Erfolg NUR nach bestaetigter Abfrage, nie fuer
   Greeter/root, nie ohne Sitzung.
B. Kommandozeile `konsole-sperren`: Merker nur bei bestaetigter Sperre (AST).
C. Block 3b in start_jarvis_root.sh AUSGEFUEHRT (bash, Attrappen): ruft die
   Sperre ohne Merker, nicht mit Merker, nicht abgeschaltet, im Hintergrund,
   vor dem exec des Brokers; Merkerpfad = Konstante in Python.
D. Desktop-Werkzeuge des Agenten entsperren VOR der ersten Aktion (AST; davor nur
   reine Argumentpruefungen mit fruehem Abbruch), und
   desktop_bereit() ruft die Broker-Op unlock_screen fuer `jarvis` (ausgefuehrt).
E. Nach dem Desktop-Zugriff wieder sperren (Meldung 2026-12-02: das × im
   VNC-Fenster liess die Konsole offen): der ×-Knopf trennt die Verbindung
   (acorn), /ws/vnc zaehlt Verbindungen in try/finally (AST), mit der LETZTEN
   wird nach einer Frist gesperrt (ausgefuehrt), Broker-Op lock_screen ohne
   Ziel-Argument, und die Entsperr-Bremse gilt nicht ueber eine Sperre hinweg.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(os.environ.get("KONSOLE_SPERRE_WURZEL") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(name, bed, info=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (("  [%s]" % info) if info else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


DC_PFAD = ROOT / "backend" / "desktop_control.py"
SKRIPT = ROOT / "start_jarvis_root.sh"
for _p in (DC_PFAD, SKRIPT, ROOT / "backend/tools/desktop.py", ROOT / "backend/tools/screenshot.py"):
    if not _p.exists():
        abbruch(f"{_p} fehlt")

# desktop_control als eigenes Modul aus der Wurzel laden (kein Backend-Import noetig)
_spec_mod = types.ModuleType("dc_pruefling")
_spec_mod.__file__ = str(DC_PFAD)
exec(compile(DC_PFAD.read_text(encoding="utf-8"), str(DC_PFAD), "exec"), _spec_mod.__dict__)
dc = _spec_mod
if not hasattr(dc, "lock_desktop_screen"):
    abbruch("lock_desktop_screen fehlt in desktop_control.py")


# ── A ──
print("[A] lock_desktop_screen() ausgefuehrt")


class Lauf:
    def __init__(self, sitzungen, lock_rc=0, query="The screensaver is active\n"):
        self.sitzungen, self.lock_rc, self.query = sitzungen, lock_rc, query
        self.aufrufe = []

    def run(self, cmd, **kw):
        self.aufrufe.append(list(cmd))
        r = types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if cmd[:2] == ["loginctl", "list-sessions"]:
            r.stdout = self.sitzungen
        elif "--lock" in cmd:
            r.returncode = self.lock_rc
        elif "--query" in cmd:
            r.stdout = self.query
        return r

    def befehle(self, wort):
        return [c for c in self.aufrufe if wort in c]


class _Pfad:
    def __init__(self, p):
        self.p = str(p)

    def exists(self):
        return self.p.startswith("/run/user/")


def fahre(lauf):
    alt = (dc.subprocess.run, dc.Path, dc.time.sleep)
    dc.subprocess.run, dc.Path = lauf.run, _Pfad
    dc.time.sleep = lambda s: None
    try:
        return dc.lock_desktop_screen(warten_s=0)
    finally:
        dc.subprocess.run, dc.Path, dc.time.sleep = alt


SITZ = " 1 1001 jarvis seat0 1333 user          - no -\n17    0 root   -     5760 user - no -\n"
l1 = Lauf(SITZ)
dc._zuletzt_entsperrt = 12345.0
erg = fahre(l1)
locks = l1.befehle("--lock")
check("(Positivkontrolle) Sperrbefehl wurde abgesetzt", len(locks) == 1, str(l1.aufrufe))
if not locks:
    abbruch("ohne Sperrbefehl sind die Folgepruefungen trivial")
check("bestaetigte Sperre -> True", erg is True)
check("gesperrt wird ALS Sitzungsbenutzer (runuser -u jarvis)",
      "-u" in locks[0] and locks[0][locks[0].index("-u") + 1] == "jarvis" if "-u" in locks[0] else False,
      str(locks[0]))
check("Bestaetigung per --query", len(l1.befehle("--query")) == 1)
check("nach bestaetigter Sperre ist die Entsperr-Bremse zurueckgesetzt",
      dc._zuletzt_entsperrt < 0, dc._zuletzt_entsperrt)
dc._zuletzt_entsperrt = 12345.0
fahre(Lauf(SITZ, query="The screensaver is inactive\n"))
check("ohne Bestaetigung bleibt die Bremse stehen", dc._zuletzt_entsperrt == 12345.0)

l2 = Lauf(SITZ, query="The screensaver is inactive\n")
check("Sperrbefehl ok, Abfrage NICHT aktiv -> False", fahre(l2) is False)
l3 = Lauf(SITZ, lock_rc=1)
check("Sperrbefehl rc!=0 -> False", fahre(l3) is False)
check("rc!=0 -> keine Abfrage als Erfolgsbeleg", not l3.befehle("--query"))
l4 = Lauf("")
check("keine Sitzung -> False", fahre(l4) is False)
check("keine Sitzung -> kein Sperrbefehl", not l4.befehle("--lock"))
# Je Fall genau EINE Schranke erreichbar: Greeter unter fremdem Namen, lightdm
# und root jeweils als gewoehnliche Sitzung.
for zeile, was in ((" 9 113 gruesser seat0 900 greeter - no -\n", "Greeter-Sitzung"),
                   (" 9 113 lightdm seat0 900 user - no -\n", "lightdm"),
                   (" 3 0 root seat0 901 user - no -\n", "root")):
    l5 = Lauf(zeile)
    fahre(l5)
    check(f"{was} auf seat0 -> kein Sperrbefehl", not l5.befehle("--lock"), str(l5.aufrufe))

# ── B ──
print("[B] Kommandozeile konsole-sperren: Merker nur bei Erfolg")
baum = ast.parse(DC_PFAD.read_text(encoding="utf-8"))
zweig = None
for n in ast.walk(baum):
    if isinstance(n, ast.If) and any(isinstance(c, ast.Constant) and c.value == "konsole-sperren"
                                     for c in ast.walk(n.test)):
        zweig = n
check("(Positivkontrolle) Zweig konsole-sperren gefunden", zweig is not None)
if zweig is None:
    abbruch("Zweig fehlt")


def _schreibt_merker(knoten):
    for c in ast.walk(knoten):
        if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                and c.func.attr in ("write_text", "touch")
                and any(isinstance(x, ast.Name) and x.id == "KONSOLE_GESPERRT_MERKER" for x in ast.walk(c.func.value))):
            return True
    return False


bedingt = [n for n in zweig.body if isinstance(n, ast.If)
           and isinstance(n.test, ast.Call) and isinstance(n.test.func, ast.Name)
           and n.test.func.id == "lock_desktop_screen" and any(_schreibt_merker(b) for b in n.body)]
ungeschuetzt = [n for n in zweig.body if not isinstance(n, ast.If) and _schreibt_merker(n)]
check("Merker steht im Erfolgszweig von lock_desktop_screen()", bool(bedingt))
check("kein Merker ausserhalb des Erfolgszweigs", not ungeschuetzt)
check("Merkerpfad liegt in /run (je Boot neu)", str(dc.KONSOLE_GESPERRT_MERKER).startswith("/run/"))

# ── C ──
print("[C] start_jarvis_root.sh Block 3b ausgefuehrt")
skript = SKRIPT.read_text(encoding="utf-8")
zeilen = skript.splitlines()
start = next((i for i, z in enumerate(zeilen) if z.startswith("# 3b.")), None)
if start is None:
    abbruch("Block '# 3b.' fehlt in start_jarvis_root.sh")
ende = next((i for i in range(start, len(zeilen)) if zeilen[i] == "fi"), None)
if ende is None:
    abbruch("Ende von Block 3b nicht gefunden")
block = "\n".join(zeilen[start:ende + 1])
check("(Positivkontrolle) Block enthaelt den Aufruf", "konsole-sperren" in block)
check("Merkerpfad im Skript == KONSOLE_GESPERRT_MERKER", str(dc.KONSOLE_GESPERRT_MERKER) in block)
ex = skript.find('"$CODE_DIR" backend.broker.daemon')
check("Block steht VOR dem exec des Brokers", 0 <= skript.find(block) < ex if ex >= 0 else False)

with tempfile.TemporaryDirectory() as td:
    merker = os.path.join(td, "merker")
    protokoll = os.path.join(td, "aufrufe")
    probe = block.replace(str(dc.KONSOLE_GESPERRT_MERKER), merker)
    kopf = (f'CODE_DIR={td}\n'
            f'systemctl() {{ [ "$1 $2" = "is-enabled lightdm" ] && return ${{LDM:-0}}; return 1; }}\n'
            f'python3() {{ echo "$*" >> {protokoll}; }}\n'
            f'code_py() {{ echo "$*" >> {protokoll}; }}\n')

    def bash(env_extra):
        if os.path.exists(protokoll):
            os.remove(protokoll)
        env = {"PATH": "/usr/bin:/bin", **env_extra}
        r = subprocess.run(["bash", "-c", kopf + probe + "\nwait\n"], env=env,
                           capture_output=True, text=True, timeout=20)
        inhalt = Path(protokoll).read_text() if os.path.exists(protokoll) else ""
        return r.returncode, inhalt

    rc, aus = bash({})
    check("(Positivkontrolle) ohne Merker wird gesperrt", "backend.desktop_control konsole-sperren" in aus,
          f"rc={rc} {aus!r}")
    Path(merker).write_text("x")
    _, aus = bash({})
    check("mit Merker (schon gesperrt in diesem Boot) -> kein Aufruf", aus == "", repr(aus))
    os.remove(merker)
    _, aus = bash({"JARVIS_KONSOLE_SPERREN": "0"})
    check("JARVIS_KONSOLE_SPERREN=0 -> kein Aufruf", aus == "", repr(aus))
    _, aus = bash({"LDM": "1"})
    check("ohne lightdm -> kein Aufruf", aus == "", repr(aus))
letzte = [z.strip() for z in block.splitlines() if "konsole-sperren" in z]
check("laeuft im Hintergrund (Cinnamon steht beim Boot erst spaeter)",
      bool(letzte) and letzte[-1].endswith(") &"), str(letzte))

# ── D ──
print("[D] Desktop-Werkzeuge entsperren vor der ersten Aktion")


def _await_bereit(stmt):
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Await)
            and isinstance(stmt.value.value, ast.Call) and isinstance(stmt.value.value.func, ast.Name)
            and stmt.value.value.func.id == "desktop_bereit")


# Pruefungen ohne Wirkung (Argumente lesen, None bei Fehler) – backend/tools/screenshot.py
REINE_PRUEFUNGEN = {"dateiname_pruefen", "bereich_pruefen"}

for datei, klasse in (("backend/tools/desktop.py", "DesktopTool"),
                      ("backend/tools/screenshot.py", "ScreenshotTool"),
                      ("backend/tools/screenshot.py", "WaitForChangeTool")):
    b = ast.parse((ROOT / datei).read_text(encoding="utf-8"))
    ex = None
    for n in ast.walk(b):
        if isinstance(n, ast.ClassDef) and n.name == klasse:
            ex = next((f for f in n.body if isinstance(f, ast.AsyncFunctionDef) and f.name == "execute"), None)
    if ex is None:
        check(f"(Positivkontrolle) {klasse}.execute gefunden", False)
        continue
    rumpf = [s for s in ex.body
             if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
             and not isinstance(s, (ast.Import, ast.ImportFrom))]
    # Seit 2026-12-07 (Mythos P14) prueft der Screenshot seine Argumente VOR dem
    # Entsperren – ein ungueltiger Aufruf soll den Desktop gar nicht erst oeffnen.
    # Die Zusage ist also nicht "erste Zeile", sondern: das Entsperren steht im
    # Rumpf selbst (in keinem Zweig) und davor geschieht nichts mit Wirkung –
    # kein await, kein Methodenaufruf, nur reine Pruefungen mit fruehem Abbruch.
    stelle = next((i for i, s in enumerate(rumpf) if _await_bereit(s)), None)
    davor = rumpf[:stelle] if stelle is not None else []
    wirkung = [ast.unparse(n)[:60] for s in davor for n in ast.walk(s)
               if isinstance(n, ast.Await) or (isinstance(n, ast.Call) and not (
                   isinstance(n.func, ast.Name) and n.func.id in REINE_PRUEFUNGEN))
               or not isinstance(s, (ast.Assign, ast.If, ast.Return))]
    check(f"{klasse}.execute: 'await desktop_bereit()' im Rumpf, nicht in einem Zweig",
          stelle is not None, ast.unparse(rumpf[0])[:80] if rumpf else "leer")
    check(f"{klasse}.execute: vor dem Entsperren nur reine Pruefungen",
          stelle is not None and not wirkung, wirkung[:3])

# desktop_bereit ausgefuehrt mit Attrappe des Broker-Clients
aufrufe = []


async def _call(op, args=None, *, user="", timeout=0, stream_cb=None):
    aufrufe.append((op, dict(args or {}), user))
    return {"ok": True}


bc = types.ModuleType("backend.broker_client")
bc.call = _call
pkg = sys.modules.setdefault("backend", types.ModuleType("backend"))
pkg.__path__ = [str(ROOT / "backend")]
sys.modules["backend.broker_client"] = bc
pkg.broker_client = bc
base = types.ModuleType("backend.tools.base")
base.BaseTool = type("BaseTool", (), {})
sys.modules["backend.tools.base"] = base
tools_pkg = types.ModuleType("backend.tools")
tools_pkg.__path__ = [str(ROOT / "backend/tools")]
sys.modules["backend.tools"] = tools_pkg
dt = types.ModuleType("dt_pruefling")
exec(compile((ROOT / "backend/tools/desktop.py").read_text(encoding="utf-8"), "desktop.py", "exec"), dt.__dict__)
if not hasattr(dt, "desktop_bereit"):
    check("desktop_bereit existiert", False)
else:
    asyncio.run(dt.desktop_bereit())
    check("desktop_bereit ruft unlock_screen fuer jarvis",
          aufrufe[:1] == [("unlock_screen", {"target_user": "jarvis"}, "system")], str(aufrufe))
    asyncio.run(dt.desktop_bereit())
    check("zweiter Aufruf im Takt -> kein weiterer Broker-Aufruf", len(aufrufe) == 1, str(aufrufe))

# ── E ──
print("[E] Nach dem Desktop-Zugriff wieder sperren")
MAIN = ROOT / "backend" / "main.py"
OPS = ROOT / "backend" / "broker" / "ops.py"
PORTAL_JS = ROOT / "frontend" / "js" / "portal_seite.js"
for _p in (MAIN, OPS, PORTAL_JS):
    if not _p.exists():
        abbruch(f"{_p} fehlt")
main_text = MAIN.read_text(encoding="utf-8")
main_baum = ast.parse(main_text)
fkt = {n.name: n for n in main_baum.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
proxy = fkt.get("vnc_websocket_proxy")
if proxy is None:
    abbruch("vnc_websocket_proxy fehlt in main.py")


def _ruft(knoten, name):
    return any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == name
               for c in ast.walk(knoten))


idx = next((i for i, st in enumerate(proxy.body)
            if isinstance(st, ast.Expr) and _ruft(st, "_vnc_verbunden")), None)
check("(Positivkontrolle) /ws/vnc zaehlt die Verbindung (_vnc_verbunden)", idx is not None)
folge = proxy.body[idx + 1] if idx is not None and idx + 1 < len(proxy.body) else None
check("direkt danach try/finally mit _vnc_getrennt() im finally",
      isinstance(folge, ast.Try) and any(_ruft(f, "_vnc_getrennt") for f in folge.finalbody),
      type(folge).__name__)
check("der Datenweg (asyncio.wait) liegt INNERHALB dieses try",
      isinstance(folge, ast.Try) and any("wait" == getattr(getattr(c, "func", None), "attr", "")
                                         for b in folge.body for c in ast.walk(b)))
vor = proxy.body[:idx] if idx is not None else []
check("gezaehlt wird erst NACH dem Aufbau zu x11vnc (abgewiesene Verbindungen sperren nicht)",
      any("open_connection" in ast.unparse(st) for st in vor))

# Zaehler + Frist ausgefuehrt
namen = ["_vnc_verbunden", "_vnc_getrennt", "_vnc_ende_sperren"]
if not all(n in fkt for n in namen):
    check("Zaehler-Funktionen vorhanden", False, str([n for n in namen if n not in fkt]))
else:
    gesperrt = []
    ns = {"asyncio": asyncio, "_VNC_SPERRE_NACH_S": 0.05, "_vnc_offen": 0,
          "_vnc_sperr_aufgaben": set(), "_lock_desktop_screen": lambda: gesperrt.append(1)}
    modul = ast.Module(body=[fkt[n] for n in namen], type_ignores=[])
    exec(compile(modul, "main.py", "exec"), ns)

    async def szenario():
        ns["_vnc_verbunden"](); ns["_vnc_verbunden"]()
        ns["_vnc_getrennt"](); await asyncio.sleep(0.15)
        a = len(gesperrt)
        ns["_vnc_getrennt"](); await asyncio.sleep(0.15)
        b = len(gesperrt)
        ns["_vnc_getrennt"](); ns["_vnc_verbunden"](); await asyncio.sleep(0.15)
        c = len(gesperrt)
        ns["_vnc_getrennt"](); await asyncio.sleep(0.15)
        return a, b, c, len(gesperrt)
    a, b, c, d = asyncio.run(szenario())
    check("(Positivkontrolle) letzte Verbindung zu -> gesperrt", b == 1, (a, b, c, d))
    check("eine von zwei Verbindungen zu -> NICHT gesperrt", a == 0, (a, b, c, d))
    check("innerhalb der Frist wieder verbunden (Neuladen) -> NICHT gesperrt", c == b, (a, b, c, d))
    check("Zaehler faellt nie unter 0 (sonst sperrte die naechste Verbindung nie)", d == b + 1, (a, b, c, d))
lds = fkt.get("_lock_desktop_screen")
check("_lock_desktop_screen ruft die Broker-Op lock_screen",
      lds is not None and any(isinstance(c, ast.Constant) and c.value == "lock_screen" for c in ast.walk(lds)))
check("_lock_desktop_screen setzt den Takt des Agent-Werkzeugs zurueck",
      lds is not None and "_zuletzt_entsperrt" in ast.unparse(lds))

# Broker-Op
ops_baum = ast.parse(OPS.read_text(encoding="utf-8"))
op_fkt = next((n for n in ops_baum.body if isinstance(n, ast.FunctionDef) and n.name == "_op_lock_screen"), None)
registriert = any(isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "lock_screen"
                                                  and isinstance(v, ast.Tuple) and isinstance(v.elts[0], ast.Name)
                                                  and v.elts[0].id == "_op_lock_screen"
                                                  for k, v in zip(n.keys, n.values))
                  for n in ast.walk(ops_baum))
check("Broker-Op lock_screen ist registriert", registriert)
check("_op_lock_screen liest KEIN Argument (kein frei waehlbares Ziel)",
      op_fkt is not None and not any(isinstance(c, ast.Name) and c.id == "args" and isinstance(c.ctx, ast.Load)
                                     for c in ast.walk(op_fkt)))
if op_fkt is not None:
    dcs = types.ModuleType("backend.desktop_control")
    dcs.lock_desktop_screen = lambda warten_s=0: False
    sys.modules["backend.desktop_control"] = dcs
    pkg.desktop_control = dcs
    nso = {}
    exec(compile(ast.Module(body=[op_fkt], type_ignores=[]), "ops.py", "exec"), nso)
    r = nso["_op_lock_screen"]({}, None)
    check("unbestaetigte Sperre -> ok=False (keine Erfolgsmeldung ins Audit)", r.get("ok") is False, r)
    dcs.lock_desktop_screen = lambda warten_s=0: True
    r = nso["_op_lock_screen"]({}, None)
    check("bestaetigte Sperre -> ok=True", r.get("ok") is True, r)

# ×-Knopf (acorn)
js = r"""
const acorn = require(process.argv[1])();
const src = require('fs').readFileSync(process.argv[2], "utf8");
const ast = acorn.parse(src, {ecmaVersion: 2022});
const fund = {handler: false, disconnect: false, nullen: false};
function lauf(n, f) { if (!n || typeof n.type !== 'string') return; f(n);
  for (const k of Object.keys(n)) { const v = n[k];
    if (Array.isArray(v)) v.forEach(x => lauf(x, f)); else if (v && typeof v.type === 'string') lauf(v, f); } }
lauf(ast, (n) => {
  if (n.type === 'CallExpression' && n.callee.type === 'MemberExpression'
      && n.callee.object.type === 'Identifier' && n.callee.object.name === '_vncClose'
      && n.callee.property.name === 'addEventListener' && n.arguments[0] && n.arguments[0].value === 'click') {
    fund.handler = true;
    lauf(n.arguments[1], (m) => {
      if (m.type === 'CallExpression' && m.callee.type === 'MemberExpression'
          && m.callee.object.name === '_vnc' && m.callee.property.name === 'disconnect') fund.disconnect = true;
      if (m.type === 'AssignmentExpression' && m.left.type === 'Identifier' && m.left.name === '_vnc'
          && m.right.type === 'Literal' && m.right.value === null) fund.nullen = true;
    });
  }
});
console.log(JSON.stringify(fund));
"""
acorn_laden = Path(__file__).resolve().parent / "lib" / "acorn_laden.js"
r = subprocess.run(["node", "-e", js, str(acorn_laden), str(PORTAL_JS)], capture_output=True, text=True, timeout=60)
try:
    import json
    fund = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    abbruch(f"acorn-Auswertung lief nicht: {r.stderr[-300:]}")
check("(Positivkontrolle) Klick-Handler des ×-Knopfs gefunden", fund["handler"])
check("× trennt die VNC-Verbindung (_vnc.disconnect())", fund["disconnect"])
check("× verwirft den Viewer (_vnc = null -> naechstes Oeffnen verbindet neu)", fund["nullen"])

print(f"\nBilanz: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
