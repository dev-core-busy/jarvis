#!/usr/bin/env python3
"""Waechter: screenshot und desktop_control geben Modellwerte nie an eine Shell (Mythos P14).

Befund Mythos 5.2 P14 (2026-12-07): ``backend/tools/screenshot.py`` setzte
``filename`` und ``region`` ungeprueft in ``create_subprocess_shell``
(``scrot --silent /tmp/jarvis_screenshots/<filename>``) – ``filename="a.png; id"``
fuehrte ``id`` als Dienstbenutzer aus, ohne Sandbox und ohne Bestaetigungskarte,
auch nach einer gelesenen Mail (``screenshot`` steht in
``wirkung._NACH_MAIL_FREI``). Dasselbe Muster in ``backend/tools/desktop.py``
(``xdotool key {keys}``, ``wmctrl -i -a {window_id}``, Koordinaten).

Gemessen am ECHTEN Modul mit Attrappen (scrot, import, xwd, convert, xdotool,
wmctrl, xclip, xsel) vorn im PATH, die ihre Argumente, DISPLAY und stdin in eine
Datei schreiben. Angriffe tragen ``touch <MARKE>`` – mit einer Shell entsteht die
Marke (das echte ``touch`` liegt weiter im PATH), ohne nicht.
  0. Positivkontrolle: Attrappen werden gerufen, ein Shell-Angriff wuerde die
     Marke wirklich anlegen (sonst waere "keine Marke" trivial wahr) – Exit 2;
  1. screenshot: unzulaessige Dateinamen werden abgewiesen, ohne Programmstart;
     zulaessige landen genau in SCREENSHOT_DIR;
  2. screenshot: region nur als vier nicht-negative Ganzzahlen;
  3. screenshot: Ersatzwege import und xwd+convert als Argumentliste, DISPLAY
     kommt an, die xwd-Zwischendatei wird entfernt;
  4. desktop_control: Zahlen, Fenster-ID, Tasten (nur Tastennamen, kein
     xdotool-Befehlsname – Befund Q12), Texte; Zwischenablage ueber stdin;
     Ersatzwege (frueher ``a 2>/dev/null || b``);
  5. Regel am Syntaxbaum: in beiden Dateien kein create_subprocess_shell,
     os.system/os.popen, shell=True oder ``sh -c``; jedes create_subprocess_exec
     bekommt eine Argumentliste (``*argv``).

Pruefling umlenkbar fuer die Gegenprobe: JARVIS_PRUEFLING_SCREENSHOT,
JARVIS_PRUEFLING_DESKTOP (Kopien der beiden Dateien).

    python3 tests/test_screenshot_shell.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
P_SHOT = Path(os.environ.get("JARVIS_PRUEFLING_SCREENSHOT",
                             ROOT / "backend" / "tools" / "screenshot.py"))
P_DESK = Path(os.environ.get("JARVIS_PRUEFLING_DESKTOP",
                             ROOT / "backend" / "tools" / "desktop.py"))

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {name}")
    else:
        fail += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""))


def abbruch(text):
    print(f"ABBRUCH: {text}")
    sys.exit(2)


# backend.config nur als Stub (der echte Import schreibt die Live-settings.json).
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(get_setting=lambda k, d=None: d)
sys.modules.setdefault("backend.config", _cfg)


def laden(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    import backend.tools  # noqa: F401  (Paket fuer die Untermodule)
    D = laden("backend.tools.desktop", P_DESK)
    S = laden("backend.tools.screenshot", P_SHOT)
except Exception as e:  # noqa: BLE001
    abbruch(f"Pruefling nicht ladbar ({type(e).__name__}: {e})")


async def _bereit():
    return None


D.desktop_bereit = _bereit  # kein Broker-Aufruf zum Entsperren

TMP = Path(tempfile.mkdtemp(prefix="test_screenshot_shell_"))
BIN = TMP / "bin"
BIN.mkdir()
SHOTS = TMP / "shots"
LOG = TMP / "aufrufe.jsonl"
MARKE = TMP / "MARKE"
# Ein gelungener Shell-Angriff (Pruefling vor dem Fix) legt mit `touch` auch die
# Woerter dahinter als Dateien an – relativ zum Arbeitsverzeichnis. Deshalb laeuft
# der Waechter im Wegwerf-Verzeichnis, nie im Repo (dort entstanden so einmal
# `sleep`, `click`, `1,2,3,4` …).
os.chdir(TMP)

ATTRAPPE = f"""#!{sys.executable} -I
import json, os, sys
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
eintrag = {{"name": name, "argv": args, "display": os.environ.get("DISPLAY")}}
if name in ("xclip", "xsel") and "-o" not in args and "--output" not in args:
    eintrag["stdin"] = sys.stdin.read()
with open(os.environ["ATTRAPPE_LOG"], "a") as f:
    f.write(json.dumps(eintrag) + "\\n")
if os.environ.get("ATTRAPPE_FEHLER_" + name):
    sys.stderr.write(name + " gescheitert\\n")
    sys.exit(1)
PNG = b"\\x89PNG\\r\\n\\x1a\\nattrappe"
if name in ("scrot", "import", "convert") and args:
    open(args[-1], "wb").write(PNG)
elif name == "xwd" and "-out" in args:
    open(args[args.index("-out") + 1], "wb").write(b"XWD")
elif name in ("xclip", "xsel") and eintrag.get("stdin") is None:
    sys.stdout.write("ABLAGE")
"""
for prog in ("scrot", "import", "xwd", "convert", "xdotool", "wmctrl", "xclip", "xsel"):
    (BIN / prog).write_text(ATTRAPPE)
    (BIN / prog).chmod(0o755)

os.environ["PATH"] = f"{BIN}:{os.environ.get('PATH', '')}"
os.environ["ATTRAPPE_LOG"] = str(LOG)
os.environ["DISPLAY"] = ":77"
for k in [k for k in os.environ if k.startswith("ATTRAPPE_FEHLER_")]:
    del os.environ[k]

S.ScreenshotTool.SCREENSHOT_DIR = SHOTS
SHOT = S.ScreenshotTool()
DESK = D.DesktopTool()


def aufrufe():
    if not LOG.exists():
        return []
    return [json.loads(z) for z in LOG.read_text().splitlines() if z.strip()]


def frisch():
    if LOG.exists():
        LOG.unlink()
    if MARKE.exists():
        MARKE.unlink()


def shot(**kw):
    frisch()
    return str(asyncio.run(SHOT.execute(**kw)))


def desk(**kw):
    frisch()
    return str(asyncio.run(DESK.execute(**kw)))


def nur(name):
    return [a for a in aufrufe() if a["name"] == name]


ANGRIFF = f"touch {MARKE}"

try:
    # ── 0. Positivkontrolle ────────────────────────────────────────────────
    print("\n=== 0. Positivkontrolle ===")
    r = shot()
    sc = nur("scrot")
    if not (r.startswith("IMAGE_BASE64:") and sc and sc[0]["argv"][:1] == ["--silent"]):
        abbruch(f"Attrappe scrot nicht gerufen bzw. kein Bild ({r[:120]!r}, {aufrufe()})")
    print("  OK   scrot-Attrappe gerufen, Bild zurueck")
    r = desk(action="click", x=5, y=6)
    xd = nur("xdotool")
    if not xd or "5" not in xd[0]["argv"]:
        abbruch(f"Attrappe xdotool nicht gerufen ({r!r}, {aufrufe()})")
    print("  OK   xdotool-Attrappe gerufen")
    frisch()
    subprocess.run(["sh", "-c", f"scrot --silent {TMP}/x.png; {ANGRIFF}"],
                   env=os.environ, check=False)
    if not MARKE.exists():
        abbruch("ein Shell-Angriff legt die Marke nicht an – 'keine Marke' waere trivial wahr")
    print("  OK   Shell-Angriff legt die Marke an (Messweg traegt)")

    # ── 1. screenshot: filename ────────────────────────────────────────────
    print("\n=== 1. screenshot: Dateiname ===")
    SCHLECHT = [
        f"a.png; {ANGRIFF}; echo",
        f"$({ANGRIFF}).png",
        f"`{ANGRIFF}`.png",
        f"a.png\n{ANGRIFF}",
        "../ausbruch.png",
        "a/b.png",
        ".versteckt.png",
        "-a.png",
        "a b.png",
        "x" * 101,
    ]
    for name in SCHLECHT:
        r = shot(filename=name)
        check(f"abgewiesen ohne Programmstart: {name[:40]!r}",
              "Dateiname" in r and not aufrufe() and not MARKE.exists(),
              f"{r[:100]!r} aufrufe={aufrufe()} marke={MARKE.exists()}")
    check("nichts ausserhalb von SCREENSHOT_DIR entstanden",
          not (TMP / "ausbruch.png").exists() and not (SHOTS.parent / "a").exists())
    r = shot(filename="fenster.png")
    sc = nur("scrot")
    check("zulaessiger Name: Datei genau in SCREENSHOT_DIR, ein Argument",
          r.startswith("IMAGE_BASE64:") and sc and sc[0]["argv"] == ["--silent", str(SHOTS / "fenster.png")],
          str(sc))
    r = shot(filename="bild")
    sc = nur("scrot")
    check("Name ohne Endung bekommt .png",
          sc and sc[0]["argv"][-1] == str(SHOTS / "bild.png"), str(sc))

    # ── 2. screenshot: region ──────────────────────────────────────────────
    print("\n=== 2. screenshot: Bereich ===")
    for reg in (f"1,2,3,4; {ANGRIFF}", f"1,2,3,$({ANGRIFF})", "1,2,3", "1,2,3,4,5",
                "1,2,3,-4", "1,2,0,4", "a,b,c,d", "1.5,2,3,4"):
        r = shot(region=reg)
        check(f"abgewiesen ohne Programmstart: {reg!r}",
              "Region" in r and not aufrufe() and not MARKE.exists(),
              f"{r[:100]!r} aufrufe={aufrufe()}")
    r = shot(region="10, 20, 30, 40", filename="teil.png")
    sc = nur("scrot")
    check("gueltiger Bereich als Ganzzahlen an scrot -a",
          sc and sc[0]["argv"] == ["-a", "10,20,30,40", str(SHOTS / "teil.png")], str(sc))

    # ── 3. screenshot: Ersatzwege ──────────────────────────────────────────
    print("\n=== 3. screenshot: Ersatzwege import, xwd+convert ===")
    os.environ["ATTRAPPE_FEHLER_scrot"] = "1"
    try:
        r = shot(filename="ersatz1.png")
        im = nur("import")
        check("import als Argumentliste mit DISPLAY aus der Umgebung",
              r.startswith("IMAGE_BASE64:") and im and
              im[0]["argv"] == ["-window", "root", "-display", ":77", str(SHOTS / "ersatz1.png")],
              str(im))
        check("DISPLAY kommt beim Programm an",
              im and im[0]["display"] == ":77", str(im))
        os.environ["ATTRAPPE_FEHLER_import"] = "1"
        r = shot(filename="ersatz2.png")
        xw, cv = nur("xwd"), nur("convert")
        zw = str(SHOTS / "ersatz2.xwd")
        check("xwd schreibt die Zwischendatei per -out (kein '>')",
              xw and xw[0]["argv"] == ["-root", "-silent", "-display", ":77", "-out", zw], str(xw))
        check("convert als Argumentliste",
              cv and cv[0]["argv"] == [zw, str(SHOTS / "ersatz2.png")], str(cv))
        check("Bild zurueck, Zwischendatei entfernt",
              r.startswith("IMAGE_BASE64:") and not Path(zw).exists(), r[:80])
        os.environ["ATTRAPPE_FEHLER_xwd"] = "1"
        r = shot(filename="ersatz3.png")
        check("scheitern alle Wege: Fehlermeldung, keine Bildmarke, kein convert",
              not r.startswith("IMAGE_BASE64:") and not nur("convert")
              and not (SHOTS / "ersatz3.xwd").exists(), r[:120])
    finally:
        for k in ("scrot", "import", "xwd"):
            os.environ.pop("ATTRAPPE_FEHLER_" + k, None)

    # ── 4. desktop_control ─────────────────────────────────────────────────
    print("\n=== 4. desktop_control ===")
    for kw in (dict(action="click", x=f"1; {ANGRIFF}", y=2),
               dict(action="move_mouse", x=1, y=f"$({ANGRIFF})"),
               dict(action="click", x=10_000_000, y=2),
               dict(action="drag_and_drop", x=1, y=2, x2=f"3;{ANGRIFF}", y2=4),
               dict(action="scroll", x=1, y=2, amount=f"3; {ANGRIFF}"),
               dict(action="resize_window", width=f"100; {ANGRIFF}", height=100),
               dict(action="move_window", x=f"1 {ANGRIFF}", y=2),
               dict(action="focus_window", window_id=f"1; {ANGRIFF}"),
               dict(action="close_window", window_id=f"0x1 $({ANGRIFF})"),
               dict(action="minimize_window", window_id="-1"),
               dict(action="maximize_window", window_id="abc"),
               dict(action="key_press", keys="--window 1 ctrl+c"),
               # Q12: xdotool kettet ab dem ersten Befehlsnamen weiter (auch
               # gross geschrieben) – exec startete ein Programm. Die Woerter
               # passen bewusst auf das Tastenmuster: nur die Befehlsnamen-
               # Pruefung darf sie fangen (ein Pfad mit '/' fiele schon vorher).
               dict(action="key_press", keys="ctrl+c exec id"),
               dict(action="key_press", keys="ctrl+c EXEC id"),
               dict(action="key_press", keys="Return Sleep 1"),
               dict(action="key_press", key_combination="a type b"),
               dict(action="key_press", keys=f"ctrl+c; {ANGRIFF}"),
               dict(action="key_press", keys="ctrl+c\u00e4"),
               dict(action="focus_window", text="-x")):
        r = desk(**kw)
        check(f"abgewiesen ohne Programmstart: {kw}",
              r.startswith("Fehler") and not aufrufe() and not MARKE.exists(),
              f"{r!r} aufrufe={aufrufe()}")

    r = desk(action="click", x="12", y=34.0)
    xd = nur("xdotool")
    check("Zahlen als Text/float: geprueft und als Argumente",
          xd and xd[0]["argv"] == ["mousemove", "--sync", "12", "34", "sleep", "0.05", "click", "1"],
          str(xd))
    r = desk(action="key_press", keys="ctrl+c shift+Tab Return KP_Enter")
    xd = nur("xdotool")
    check("Tasten: gueltige Namen, jede ein eigenes Argument",
          xd and xd[0]["argv"] == ["key", "--clearmodifiers", "ctrl+c", "shift+Tab",
                                   "Return", "KP_Enter"], str(xd))
    txt = f"'$({ANGRIFF})' -x"
    r = desk(action="type_text", text=txt)
    xd = nur("xdotool")
    check("type_text: Text genau EIN Argument nach '--'",
          xd and xd[0]["argv"][-2:] == ["--", txt] and not MARKE.exists(), str(xd))
    txt = f"x'; {ANGRIFF}; echo '"
    r = desk(action="clipboard_set", text=txt)
    xc = nur("xclip")
    check("clipboard_set: Text ueber stdin, nicht als Argument",
          xc and xc[0].get("stdin") == txt and xc[0]["argv"] == ["-selection", "clipboard"]
          and not MARKE.exists(), str(xc))
    r = desk(action="focus_window", window_id="0x1a")
    wm = nur("wmctrl")
    check("gueltige Fenster-ID (hex) an wmctrl",
          wm and wm[0]["argv"] == ["-i", "-a", "0x1a"] and not nur("xdotool"), str(aufrufe()))
    name = f"Fenster $({ANGRIFF})"
    r = desk(action="focus_window", text=name)
    wm = nur("wmctrl")
    check("Fenstername genau EIN Argument",
          wm and wm[0]["argv"] == ["-a", name] and not MARKE.exists(), str(wm))
    r = desk(action="scroll", x=1, y=2, amount=500)
    xd = nur("xdotool")
    check("scroll: Anzahl gedeckelt", xd and "100" in xd[0]["argv"] and "500" not in xd[0]["argv"],
          str(xd))

    os.environ["ATTRAPPE_FEHLER_wmctrl"] = "1"
    try:
        r = desk(action="list_windows")
        xd = nur("xdotool")
        check("Ersatzweg: wmctrl scheitert -> xdotool search",
              nur("wmctrl") and xd and xd[0]["argv"][:3] == ["search", "--name", ""]
              and "wmctrl gescheitert" not in r, f"{r!r} {aufrufe()}")
        r = desk(action="close_window", window_id="42")
        xd = nur("xdotool")
        check("Ersatzweg mit Fenster-ID", xd and xd[0]["argv"] == ["windowclose", "42"], str(aufrufe()))
    finally:
        os.environ.pop("ATTRAPPE_FEHLER_wmctrl", None)
    r = desk(action="clipboard_get")
    check("clipboard_get liest ueber xclip -o", r == "ABLAGE" and not nur("xsel"), f"{r!r}")
    os.environ["ATTRAPPE_FEHLER_xclip"] = os.environ["ATTRAPPE_FEHLER_xsel"] = "1"
    try:
        r = desk(action="clipboard_get")
        check("beide scheitern: Hinweis statt Fehlerausgabe",
              "Zwischenablage leer" in r and "gescheitert" not in r, r)
        r = desk(action="clipboard_set", text="abc")
        check("clipboard_set: zweiter Weg xsel ebenfalls ueber stdin",
              [a.get("stdin") for a in aufrufe()] == ["abc", "abc"], str(aufrufe()))
    finally:
        os.environ.pop("ATTRAPPE_FEHLER_xclip", None)
        os.environ.pop("ATTRAPPE_FEHLER_xsel", None)

    # ── 5. Regel am Syntaxbaum ─────────────────────────────────────────────
    print("\n=== 5. Regel am Syntaxbaum ===")
    for pfad in (P_SHOT, P_DESK):
        baum = ast.parse(pfad.read_text(encoding="utf-8"))
        shell, execs, sh_c = [], [], []
        for n in ast.walk(baum):
            if isinstance(n, ast.Call):
                f = n.func
                fname = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
                if fname in ("create_subprocess_shell", "system", "popen", "getoutput",
                             "getstatusoutput"):
                    shell.append(n.lineno)
                if any(k.arg == "shell" and not (isinstance(k.value, ast.Constant) and k.value.value is False)
                       for k in n.keywords):
                    shell.append(n.lineno)
                if fname == "create_subprocess_exec":
                    execs.append(n)
            if isinstance(n, (ast.List, ast.Tuple)):
                werte = [e.value for e in n.elts if isinstance(e, ast.Constant)]
                for i in range(len(werte) - 1):
                    if werte[i] in ("sh", "bash", "/bin/sh", "/bin/bash") and werte[i + 1] == "-c":
                        sh_c.append(n.lineno)
        check(f"{pfad.name}: kein Shell-Aufruf", not shell, f"Zeilen {shell}")
        check(f"{pfad.name}: kein 'sh -c'", not sh_c, f"Zeilen {sh_c}")
        check(f"{pfad.name}: jedes create_subprocess_exec bekommt *argv",
              execs and all(n.args and isinstance(n.args[0], ast.Starred) for n in execs),
              str([n.lineno for n in execs]))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nBilanz: {ok} OK, {fail} FAIL")
sys.exit(1 if fail else 0)
