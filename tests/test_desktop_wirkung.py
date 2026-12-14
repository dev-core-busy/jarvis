#!/usr/bin/env python3
"""Waechter: desktop_control fragt vor Programmstart und Tippen, browser_control
nimmt keine Option als Adresse an (Befund Mythos 5.2 Q12, Rest von P14).

Befund (2026-12-14): ``desktop_control`` mit ``open_app`` startete jedes Programm
(auch ``sh -c '…'``) als Dienstbenutzer, ohne Sandbox und ohne
Bestaetigungskarte – ``wirkung.einstufen('desktop_control', …)`` war ``None``,
waehrend ``windows_desktop``/``open_app`` laengst als SHELL galt. ``type_text``
und ``key_press`` tippen in jedes offene Fenster, auch in ein Terminal.
``skills/browser_control`` nahm eine "URL" mit fuehrendem ``-`` als
Browser-Option an (``--renderer-cmd-prefix=…`` fuehrt einen Befehl aus).
(Die Tastennamen-Pruefung von ``key_press`` misst ``test_screenshot_shell.py``.)

Gemessen am ECHTEN Modul:
  0. Positivkontrolle: die Einstufung kennt SHELL (shell_execute ohne Sandbox,
     windows_desktop/open_app); die browser_control-Attrappe zeichnet einen
     gueltigen Start wirklich auf – Exit 2, wenn nicht;
  1. desktop_control: open_app, type_text, key_press = SHELL, auch mit dem
     Werkzeugobjekt und mit anders geschriebener Aktion; lesende/zeigende
     Aktionen ohne Karte;
  2. browser_control open: Adresse mit fuehrendem '-' (auch nach Leerraum)
     abgewiesen OHNE Programmstart; gueltige Adresse genau EIN Shell-Wort.

Pruefling umlenkbar fuer die Gegenprobe: JARVIS_PRUEFLING_WIRKUNG,
JARVIS_PRUEFLING_BROWSER (Kopien von backend/wirkung.py bzw.
skills/browser_control/main.py).

    python3 tests/test_desktop_wirkung.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import importlib.util
import os
import shlex
import sys
from pathlib import Path

os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
P_WIRKUNG = Path(os.environ.get("JARVIS_PRUEFLING_WIRKUNG", ROOT / "backend" / "wirkung.py"))
P_BROWSER = Path(os.environ.get("JARVIS_PRUEFLING_BROWSER",
                                ROOT / "skills" / "browser_control" / "main.py"))
P_DESK = ROOT / "backend" / "tools" / "desktop.py"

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


def laden(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    W = laden("pruefling_wirkung", P_WIRKUNG)
    D = laden("pruefling_desktop", P_DESK)
    B = laden("pruefling_browser", P_BROWSER)
except Exception as e:  # noqa: BLE001
    abbruch(f"Pruefling nicht ladbar: {e!r}")

# ── Attrappe fuer den Browserstart ─────────────────────────────────────────
STARTS: list = []


async def _shell_attrappe(cmd, *a, **k):
    STARTS.append(cmd)

    class _P:
        returncode = 0

        async def communicate(self):
            return b"", b""
    return _P()


async def _schlaf_attrappe(*a, **k):
    return None


def browser(**kw):
    STARTS.clear()
    alt_shell, alt_sleep = asyncio.create_subprocess_shell, asyncio.sleep
    asyncio.create_subprocess_shell, asyncio.sleep = _shell_attrappe, _schlaf_attrappe
    try:
        tool = B.BrowserControlTool()

        async def _lauf():
            return await tool.execute(**kw)
        return str(alt_run(_lauf()))
    finally:
        asyncio.create_subprocess_shell, asyncio.sleep = alt_shell, alt_sleep


alt_run = asyncio.run

# ── 0. Positivkontrolle ────────────────────────────────────────────────────
print("=== 0. Positivkontrolle ===")
if getattr(W, "SHELL", None) != "shell":
    abbruch("wirkung.SHELL fehlt oder hat eine andere Form")
if W.einstufen("shell_execute", {"command": "id"}, sandbox=False) != W.SHELL:
    abbruch("shell_execute ohne Sandbox gilt nicht als SHELL – Einstufung nicht messbar")
if W.einstufen("windows_desktop", {"action": "open_app"}) != W.SHELL:
    abbruch("windows_desktop/open_app gilt nicht als SHELL – Tabelle nicht messbar")
r = browser(action="open", url="https://beispiel.de/a?b=1")
if len(STARTS) != 1:
    abbruch(f"Browser-Attrappe zeichnet keinen Start auf ({r!r}, {STARTS})")
print("  OK   Einstufung und Attrappe messen")

# ── 1. desktop_control ─────────────────────────────────────────────────────
print("\n=== 1. desktop_control ===")
werkzeug = D.DesktopTool() if hasattr(D, "DesktopTool") else None
if werkzeug is None:
    abbruch("DesktopTool nicht gefunden")
check("Werkzeugname ist desktop_control", werkzeug.name == "desktop_control", werkzeug.name)
for aktion in ("open_app", "type_text", "key_press"):
    args = {"action": aktion, "text": "sh -c 'id'", "keys": "ctrl+c"}
    check(f"{aktion}: SHELL (Tabelle)",
          W.einstufen("desktop_control", args) == W.SHELL,
          repr(W.einstufen("desktop_control", args)))
    check(f"{aktion}: SHELL (mit Werkzeugobjekt)",
          W.einstufen("desktop_control", args, tool=werkzeug) == W.SHELL,
          repr(W.einstufen("desktop_control", args, tool=werkzeug)))
check("anders geschriebene Aktion ('\"Open_App\" ') ebenfalls SHELL",
      W.einstufen("desktop_control", {"action": '"Open_App" '}) == W.SHELL,
      repr(W.einstufen("desktop_control", {"action": '"Open_App" '})))
for aktion in ("click", "move_mouse", "scroll", "get_active_window", "list_windows",
               "focus_window", "clipboard_get"):
    check(f"{aktion}: keine Karte",
          W.einstufen("desktop_control", {"action": aktion}) is None,
          repr(W.einstufen("desktop_control", {"action": aktion})))

# ── 2. browser_control ─────────────────────────────────────────────────────
print("\n=== 2. browser_control open ===")
for url in ("--renderer-cmd-prefix=touch /tmp/x", "-x", "  --gpu-launcher=id"):
    r = browser(action="open", url=url)
    check(f"abgewiesen ohne Start: {url!r}",
          r.startswith("Fehler") and not STARTS, f"{r!r} starts={STARTS}")
url = "https://beispiel.de/a?b=1&c='d'"
r = browser(action="open", url=url)
teile = shlex.split(STARTS[0]) if len(STARTS) == 1 else []
check("gueltige Adresse: genau EIN Wort, unveraendert",
      len(STARTS) == 1 and url in teile and not r.startswith("Fehler"), f"{r!r} {STARTS}")
r = browser(action="open")
check("ohne Adresse: Browser startet", len(STARTS) == 1 and not r.startswith("Fehler"),
      f"{r!r} {STARTS}")

print(f"\nBilanz: {ok} OK, {fail} FAIL")
sys.exit(1 if fail else 0)
