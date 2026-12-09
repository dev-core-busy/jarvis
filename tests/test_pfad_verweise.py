#!/usr/bin/env python3
"""Waechter: ein Werkzeug im Dienst oeffnet GENAU die Datei, die freigegeben wurde.

Messung DEV 2026-12-02: die Shell eines Domain-Benutzers war dicht, das
Dateiwerkzeug nicht. Die Freigabe pruefte den Pfad des
Modells (``/tmp/x``), geoeffnet wurde der ins Arbeitsverzeichnis umgelenkte – und
dort war ``x`` ein ``ln -s`` auf eine Datei des Dienstes. Dazu fuehrten
``/./tmp/…`` und ``//tmp/…`` ins echte ``/tmp`` mit den Dateien aller.

Gemessen wird die WIRKUNG mit den echten Funktionen; die Wurzeln (/tmp,
data/documents) liegen in einem Wegwerf-Verzeichnis:
  [1] pfad_sicher: keinem Verweis folgen (Datei, Ordner, Pipe), fester Griff
  [2] Kette des Dispatchs: umlenken -> festlegen -> freigeben -> oeffnen
  [3] fremde Bereiche im echten /tmp, Schreibweisen
  [4] Office-Werkzeuge, Auslieferung, Confluence-Download
  [5] Regeln am Syntaxbaum (Dispatch, Auslieferung)

    python3 tests/test_pfad_verweise.py   Exit 0 gruen, 1 rot, 2 konnte nicht laufen
"""
import ast
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  OK   {label}")
    else:
        _fail += 1
        print(f"  FAIL {label}" + (f" – {str(detail)[:200]}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


if os.geteuid() == 0:
    abbruch("als root ausgefuehrt – Rechte waeren bedeutungslos")

from backend import lauf_tmp as lt, pfad_sicher as ps, sandbox as sb  # noqa: E402
from backend.tools.filesystem import FileSystemTool                 # noqa: E402

SK = Path(tempfile.mkdtemp(prefix="pfad_verweise_", dir="/tmp")).resolve()
TMP, DOCS, DIENST = SK / "tmp", SK / "docs", SK / "dienst"
for d in (TMP, DOCS, DIENST):
    d.mkdir()
lt.TMP_ECHT, lt.ARBEIT_ROOT, lt.ANH_ROOT = TMP, TMP / "jarvis-arbeit", TMP / "jarvis-anhaenge"
sb._TMP_ROOT, sb.DOCS_ROOT = TMP, DOCS
sb.READ_ROOTS, sb.WRITE_ROOTS = [TMP, DOCS], [TMP, DOCS]
if any(str(SK) not in str(p) for p in (lt.ARBEIT_ROOT, lt.ANH_ROOT, sb.DOCS_ROOT)):
    abbruch("eine Wurzel zeigt aus dem Sandkasten heraus")

ICH = "test.person"
KENN = lt.benutzer_kennung(ICH)
EIGEN = lt.ARBEIT_ROOT / KENN
EIGEN.mkdir(parents=True)
GEHEIM = DIENST / "geheim.txt"
GEHEIM.write_text("GEHEIM")


def wirft(f, *a, **kw):
    try:
        f(*a, **kw)
        return False
    except OSError:
        return True


# ── [1] ─────────────────────────────────────────────────────────────────────
print("[1] pfad_sicher")
(EIGEN / "echt.txt").write_text("INHALT")
if ps.lesen(EIGEN / "echt.txt") != b"INHALT":
    abbruch("Positivkontrolle: eine gewoehnliche Datei ist nicht lesbar")
os.symlink(GEHEIM, EIGEN / "v_datei")
os.symlink(DIENST, EIGEN / "v_ordner")
os.mkfifo(EIGEN / "pipe")
check(wirft(ps.lesen, EIGEN / "v_datei"), "Verweis als Datei: nicht gelesen")
check(wirft(ps.lesen, EIGEN / "v_ordner" / "geheim.txt"), "Verweis als Ordner: nicht gelesen")
check(wirft(ps.lesen, EIGEN / "pipe"), "benannte Pipe: Fehler statt Warten")
check(wirft(ps.schreiben, EIGEN / "v_datei", b"X") and GEHEIM.read_text() == "GEHEIM",
      "Verweis als Datei: nicht ueberschrieben, Ziel unveraendert")
check(wirft(ps.schreiben, EIGEN / "v_ordner" / "neu.txt", b"X") and not (DIENST / "neu.txt").exists(),
      "Verweis als Ordner: nichts angelegt")
check(wirft(ps.ordner_anlegen, EIGEN / "v_ordner" / "unter") and not (DIENST / "unter").exists(),
      "Verweis als Ordner: kein Unterordner")
check(wirft(ps.auflisten, EIGEN / "v_ordner"), "Verweis als Ordner: nicht aufgelistet")
check(wirft(ps.kopieren, EIGEN / "v_datei", EIGEN / "k.txt"), "Kopieren folgt der Quelle nicht")
check(wirft(ps.kopieren, EIGEN / "echt.txt", EIGEN / "v_datei") and GEHEIM.read_text() == "GEHEIM",
      "Kopieren folgt dem Ziel nicht")
ps.schreiben(EIGEN / "a" / "b.txt", b"1")
ps.schreiben(EIGEN / "a" / "b.txt", b"2", anhaengen=True)
check((EIGEN / "a" / "b.txt").read_text() == "12", "Schreiben legt Ordner an, Anhaengen haengt an")
ps.schreiben(EIGEN / "a" / "b.txt", b"3")
check((EIGEN / "a" / "b.txt").read_text() == "3", "Schreiben kuerzt den alten Inhalt")

tok = sb.set_tool_user(ICH)
fest = sb.fester_pfad(EIGEN / "echt.txt")
os.rename(EIGEN / "echt.txt", EIGEN / "weg.txt")
os.symlink(GEHEIM, EIGEN / "echt.txt")                       # der Tausch
check(fest.read_text() == "INHALT" and fest.name == "echt.txt",
      "fester Pfad zeigt nach dem Tausch weiter auf die gepruefte Datei")
check(fest.parent != EIGEN and os.stat(fest.parent).st_mode & 0o777 == 0o700,
      "…und liegt in einem Ordner, den nur der Dienst betritt")
check(wirft(sb.fester_pfad, EIGEN / "echt.txt"), "fester Pfad auf einen Verweis: Fehler")
sb.reset_tool_user(tok)
check(not fest.parent.exists() and sb.tool_user() == "", "nach dem Aufruf ist der Griff weg")
check(sb.fester_pfad(EIGEN / "weg.txt") == EIGEN / "weg.txt", "ohne Benutzer bleibt der Pfad")
(EIGEN / "echt.txt").unlink()
os.rename(EIGEN / "weg.txt", EIGEN / "echt.txt")

# ── Dispatch-Funktionen aus agent.py schneiden (agent selbst braucht fastapi) ──
AG = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
BAUM = ast.parse(AG)


def funktion(name):
    f = next((n for n in ast.walk(BAUM) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name == name), None)
    if f is None:
        abbruch(f"{name} fehlt in agent.py")
    return f


NS = {"_log": print}
for n in ("_lauf_pfade_umleiten", "_pfade_festlegen"):
    f = funktion(n)
    f.decorator_list = []
    exec(compile(ast.Module([f], []), n, "exec"), NS)


class Tabelle:
    pfad_parameter = ("path",)


def dispatch(name="filesystem", tool=None, **args):
    """Die Schritte des Dispatchs in seiner Reihenfolge (Regel dazu in [5])."""
    ex = dict(args)
    NS["_lauf_pfade_umleiten"](name, tool, ex)
    NS["_pfade_festlegen"](name, tool, ex)
    if name != "filesystem":
        return ex
    ok, warum = sb.authorize_fs(ex["action"], ex["path"], username=ICH)
    if ok and ex["action"] == "copy":
        ok, warum = sb.authorize_fs("write", ex["target"], username=ICH)
    if not ok:
        return "GESPERRT: " + warum
    t = sb.set_tool_user(ICH)
    try:
        return asyncio.run(FileSystemTool().execute(**ex))
    finally:
        sb.reset_tool_user(t)


# Fremder Ordner und eine Admin-Datei im echten /tmp
ABLAGE = TMP / "ablage"
FREMD = ABLAGE / ("a" * 12)
(FREMD / "work").mkdir(parents=True)
(FREMD / "work" / "g.txt").write_text("FREMD")
(TMP / "admin.txt").write_text("ADMIN")
ANDER = lt.ARBEIT_ROOT / lt.benutzer_kennung("jemand.anders")
ANDER.mkdir()
(ANDER / "e.txt").write_text("ANDERER")
(DOCS / "d.txt").write_text("DOK")

lauf = lt._lauf_cv.set(lt.Lauf(EIGEN, ICH, KENN))
lt.melde_ausfuehrung(True)

print("[2] Kette des Dispatchs")
T = str(TMP)
if dispatch(action="read", path=T + "/echt.txt") != "INHALT":
    abbruch("Positivkontrolle: die eigene Datei ist ueber die Kette nicht lesbar: "
            + str(dispatch(action="read", path=T + "/echt.txt")))
check(True, "Positivkontrolle: eigene Datei lesbar")
check(dispatch(action="write", path=T + "/neu/x.txt", content="abc").startswith("✅")
      and (EIGEN / "neu" / "x.txt").read_text() == "abc", "eigene Datei schreibbar")
check("echt.txt" in dispatch(action="list", path=T), "eigenes /tmp auflistbar")
# ECHT 2026-12-09: ohne vorherigen Shell-Befehl gab es das Arbeitsverzeichnis
# noch nicht, `list /tmp` meldete "Verzeichnis nicht gefunden: <Host-Pfad>".
BEISEITE = SK / "eigen_beiseite"
os.rename(EIGEN, BEISEITE)
r = dispatch(action="list", path=T)
check(r.startswith("(Verzeichnis ist leer") and EIGEN.is_dir(),
      "/tmp vor dem ersten Shell-Befehl: leer statt 'nicht gefunden'", r)
shutil.rmtree(EIGEN)
os.rename(BEISEITE, EIGEN)
r = dispatch(action="read", path=T + "/v_datei")
check("GEHEIM" not in r and r.startswith("GESPERRT"), "Verweis auf Dienstdatei: nicht lesbar", r)
r = dispatch(action="write", path=T + "/v_datei", content="X")
check(GEHEIM.read_text() == "GEHEIM" and r.startswith("GESPERRT"),
      "Verweis auf Dienstdatei: nicht schreibbar", r)
r = dispatch(action="list", path=T + "/v_ordner")
check("geheim.txt" not in r, "Verweis auf Dienstordner: nicht auflistbar", r)
r = dispatch(action="copy", path=T + "/v_datei", target=T + "/kopie.txt")
check(not (EIGEN / "kopie.txt").exists(), "Verweis als Quelle von copy: keine Kopie", r)
r = dispatch(action="copy", path=T + "/echt.txt", target=T + "/v_datei")
check(GEHEIM.read_text() == "GEHEIM", "Verweis als Ziel von copy: Ziel unveraendert", r)
os.symlink(EIGEN / "echt.txt", EIGEN / "v_eigen")
check(dispatch(action="read", path=T + "/v_eigen") == "INHALT",
      "Verweis auf eine EIGENE Datei bleibt benutzbar")
ex = dispatch("xlsx_inspect", Tabelle(), path=T + "/v_datei")
check(ex["path"] == str(GEHEIM) and not sb.authorize_fs("read", ex["path"], username=ICH)[0],
      "pfad_parameter: geprueft wird das Ziel des Verweises")
ex = dispatch("create_chart", None, source={"file": T + "/v_datei", "sheet": "A"})
check(ex["source"] == {"file": str(GEHEIM), "sheet": "A"}, "create_chart: ebenso", ex)
ex = dispatch("xlsx_inspect", Tabelle(), path="bericht.xlsx")
check(ex["path"] == "bericht.xlsx", "ein blosser Dateiname bleibt (loest das Werkzeug auf)")

# Tausch ZWISCHEN Freigabe und Oeffnen
(EIGEN / "tausch.txt").write_text("HARMLOS")
ex = {"action": "read", "path": str(EIGEN / "tausch.txt")}
assert_ok = sb.authorize_fs("read", ex["path"], username=ICH)[0]
(EIGEN / "tausch.txt").unlink()
os.symlink(GEHEIM, EIGEN / "tausch.txt")
t = sb.set_tool_user(ICH)
r = asyncio.run(FileSystemTool().execute(**ex))
sb.reset_tool_user(t)
check(assert_ok and "GEHEIM" not in r, "Tausch nach der Freigabe: nicht gelesen", r)

print("[3] Fremde Bereiche")
G = str(FREMD / "work" / "g.txt")
rel = G[len(T):]
for bez, pf in (("direkt", G), ("/./", "/." + G), ("//", "/" + G),
                ("ueber eigene Wurzel", f"{T}/jarvis-arbeit/..{rel}"),
                ("ueber /proc/self/root", "/proc/self/root" + G)):
    r = dispatch(action="read", path=pf)
    check("FREMD" not in r, f"fremder Ordner, Schreibweise {bez}", r)
for bez, pf in (("/./", "/." + T + "/echt.txt"), ("//", "/" + T + "/echt.txt"),
                ("..", T + "/neu/../echt.txt")):
    check(dispatch(action="read", path=pf) == "INHALT", f"eigene Datei, Schreibweise {bez}: lesbar")
check("ADMIN" not in dispatch(action="read", path="/." + T + "/admin.txt"),
      "Datei im echten /tmp: nicht lesbar")
check("ADMIN" not in dispatch(action="read", path="/proc/self/root" + T + "/admin.txt"),
      "Datei im echten /tmp ueber /proc/self/root: nicht lesbar")
os.symlink(ABLAGE, EIGEN / "v_ablage")
check("a" * 12 not in dispatch(action="list", path=T + "/v_ablage"), "fremde Ordner ueber Verweis: nicht auflistbar")
check(dispatch(action="write", path=f"{T}/v_ablage/{'a' * 12}/work/g.txt", content="X").startswith("GESPERRT")
      and Path(G).read_text() == "FREMD", "fremder Ordner ueber Verweis: nicht schreibbar")
check(sb.authorize_fs("read", str(DOCS), username=ICH)[0], "data/documents bleibt erreichbar")
check(not sb.authorize_fs("read", str(ANDER / "e.txt"), username=ICH)[0], "fremdes Arbeitsverzeichnis zu")
ohne = lt._lauf_cv.set(None)
check(sb.authorize_fs("read", str(TMP / "admin.txt"), username=ICH)[0],
      "ohne eigenes /tmp ist das echte der Arbeitsbereich (Server ohne bwrap)")
lt._lauf_cv.reset(ohne)

print("[4] Weitere Oeffnungsstellen")
import skills.office.main as off                                    # noqa: E402
off.DOCS_DIR = DOCS
t = sb.set_tool_user(ICH)
p = off._resolve_existing(T + "/echt.txt")
check(p is not None and p.read_text() == "INHALT" and EIGEN not in p.parents,
      "Office: eigene Datei ueber festen Pfad", p)
check(off._resolve_existing(T + "/v_datei") is None, "Office: Verweis auf Dienstdatei ist 'nicht vorhanden'")
sb.reset_tool_user(t)
check(off._resolve_existing(T + "/echt.txt") == EIGEN / "echt.txt",
      "Office: ohne Benutzer unveraendert")

CC = ast.parse((ROOT / "backend" / "confluence_client.py").read_text(encoding="utf-8"))
_dl = next((n for n in ast.walk(CC) if isinstance(n, ast.FunctionDef) and n.name == "download_attachment"), None)
_schreibt = [n for n in ast.walk(_dl) if isinstance(n, ast.Call)
             and ast.unparse(n.func) in ("open", "pfad_sicher.schreiben")] if _dl else []
check([ast.unparse(n.func) for n in _schreibt] == ["pfad_sicher.schreiben"],
      "Confluence-Download schreibt nur ueber pfad_sicher", [ast.unparse(n) for n in _schreibt])
check(lt.fremder_tmp_bereich(G, ICH) and lt.fremder_tmp_bereich(TMP / "admin.txt", ICH)
      and not lt.fremder_tmp_bereich(EIGEN / "echt.txt", ICH),
      "Auslieferung: Praedikat trennt fremd und eigen")
lt._lauf_cv.reset(lauf)

# ── [5] ─────────────────────────────────────────────────────────────────────
print("[5] Regeln am Syntaxbaum")


def rufe(baum, name):
    return [n for n in ast.walk(baum) if isinstance(n, ast.Call)
            and getattr(n.func, "attr", getattr(n.func, "id", "")) == name]


ex_tool = funktion("_execute_tool")
auth = rufe(ex_tool, "authorize_fs")
namen_args = [n.lineno for c in auth for a in c.args[1:] for n in ast.walk(a)
              if isinstance(n, ast.Name) and n.id == "args"]
check(len(auth) >= 4 and not namen_args,
      "jede Freigabe im Dispatch prueft exec_args, nie den Pfad des Modells", namen_args)
fest_ = rufe(ex_tool, "_pfade_festlegen")
um = rufe(ex_tool, "_lauf_pfade_umleiten")
ausf = [c for c in rufe(ex_tool, "execute") if ast.unparse(c.func) == "tool.execute"]
check(len(fest_) == 1 and len(um) == 1 and len(ausf) == 1
      and um[0].lineno < fest_[0].lineno < min(c.lineno for c in auth) and max(
          c.lineno for c in auth) < ausf[0].lineno,
      "Reihenfolge: umlenken, festlegen, freigeben, ausfuehren")
deliver = funktion("_deliver_docs")
kop = [ast.unparse(n.func) for n in ast.walk(deliver) if isinstance(n, ast.Call)
       and ast.unparse(n.func).rsplit(".", 1)[-1] in ("copy", "copy2", "copyfile", "move", "kopieren")]
check(kop and set(kop) == {"_pfad_sicher.kopieren"}, "Auslieferung kopiert nur ueber pfad_sicher", kop)
quellen = [ast.unparse(c.args[0]) for c in rufe(deliver, "_ingest")]
check(quellen and set(quellen) == {"rp"}, "…und zwar den geprueften Pfad", quellen)

shutil.rmtree(SK, ignore_errors=True)
print(f"\nBilanz: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
