#!/usr/bin/env python3
"""Gegenprobe zu tests/test_browser_control_fenster.py: beisst der Waechter?

Jede Probe baut EINE Rueckentwicklung in eine KOPIE von backend/wirkung.py bzw.
skills/browser_control/main.py (der Arbeitsbaum wird nicht angefasst) und laesst
den Waechter ueber JARVIS_PRUEFLING_WIRKUNG / JARVIS_PRUEFLING_BROWSER gegen sie
laufen; erwartet wird Exit 1 mit mindestens einem FAIL. Vorher gruener Basislauf
gegen unveraenderte Kopien.

Bewusst OHNE Probe: ``_focus_browser`` ohne eigene Pruefung – die Pruefung IST
``_browser_fenster`` (eine Stelle), und ``_senden`` misst vor jedem Schritt
erneut; eine Probe dort waere eine zweite Schranke fuer dieselbe Frage.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIRK = ROOT / "backend" / "wirkung.py"
BROW = ROOT / "skills" / "browser_control" / "main.py"
WAECHTER = ROOT / "tests" / "test_browser_control_fenster.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Stand vor dem Fix: keine Fensterpruefung", "brow",
     "        rc, wid = await self._lesen(\"xdotool getactivewindow\")\n",
     "        return \"0\"\n"),
    ("Befehl, den die Server nicht kennen", "brow",
     'self._lesen(f"xprop -id {shlex.quote(wid)} WM_CLASS")',
     'self._lesen(f"xdotool getwindowclassname {shlex.quote(wid)}")'),
    ("Instanzname statt Klasse", "brow",
     """r'WM_CLASS\\([A-Z0-9_]+\\) = "(?:[^"\\\\]|\\\\.)*", "((?:[^"\\\\]|\\\\.)*)"')""",
     """r'WM_CLASS\\([A-Z0-9_]+\\) = "((?:[^"\\\\]|\\\\.)*)", "(?:[^"\\\\]|\\\\.)*"')"""),
    ("_senden misst vor dem Schritt nicht erneut", "brow",
     "        if await self._browser_fenster() != wid:\n",
     "        if False:\n"),
    ("Klassenpruefung aus (jedes Fenster gilt als Browser)", "brow",
     "        if rc != 0 or klasse.strip().lower() not in BROWSER_KLASSEN:\n",
     "        if rc != 0:\n"),
    ("Klasse ohne Kleinschreibung verglichen", "brow",
     "klasse.strip().lower() not in BROWSER_KLASSEN",
     "klasse.strip() not in BROWSER_KLASSEN"),
    ("_senden prueft nur die Klasse, nicht dasselbe Fenster", "brow",
     "        if await self._browser_fenster() != wid:\n",
     "        if not await self._browser_fenster():\n"),
    ("navigate tippt die Adresse direkt", "brow",
     "                await self._senden(wid, f\"xdotool type --clearmodifiers --delay 10 -- {shlex.quote(url)}\")\n"
     "                await asyncio.sleep(0.1)\n"
     "                await self._senden(wid, \"xdotool key --clearmodifiers Return\")\n"
     "                return f\"Navigation zu: {url}\"",
     "                await self._run(f\"xdotool type --clearmodifiers --delay 10 -- {shlex.quote(url)}\")\n"
     "                await asyncio.sleep(0.1)\n"
     "                await self._senden(wid, \"xdotool key --clearmodifiers Return\")\n"
     "                return f\"Navigation zu: {url}\""),
    ("find_text tippt den Text direkt", "brow",
     "                await self._senden(wid, f\"xdotool type --clearmodifiers --delay 10 -- {shlex.quote(text)}\")",
     "                await self._run(f\"xdotool type --clearmodifiers --delay 10 -- {shlex.quote(text)}\")"),
    ("Fehler beim Fokus still verschluckt", "brow",
     "        except KeinBrowserFenster as e:\n            return f\"Fehler: {e}\"\n",
     "        except KeinBrowserFenster:\n            return \"Navigation zu: (OK)\"\n"),
    ("browser_control fehlt in der Tabelle", "wirk",
     '    "browser_control": _browser_control,\n', ""),
    ("navigate ohne Karte", "wirk", '    if aktion in ("navigate", "find_text"):',
     '    if aktion in ("find_text",):'),
    ("find_text ohne Karte", "wirk", '    if aktion in ("navigate", "find_text"):',
     '    if aktion in ("navigate",):'),
    ("new_tab mit Adresse ohne Karte", "wirk",
     '    if aktion == "new_tab" and (args or {}).get("url"):',
     '    if False:'),
    ("new_tab fragt auch ohne Adresse", "wirk",
     '    if aktion == "new_tab" and (args or {}).get("url"):',
     '    if aktion == "new_tab":'),
    ("browser_control fragt bei JEDER Aktion", "wirk",
     '    "browser_control": _browser_control,\n', '    "browser_control": SHELL,\n'),
    ("clipboard_set ohne Karte", "wirk", "key_press=SHELL, clipboard_set=SHELL),",
     "key_press=SHELL),"),
    ("write_clipboard ohne Karte", "wirk", '    "write_clipboard": SHELL,\n', ""),
]


def lauf(wirk, brow):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               JARVIS_PRUEFLING_WIRKUNG=str(wirk), JARVIS_PRUEFLING_BROWSER=str(brow))
    r = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True,
                       timeout=300, env=env)
    return r.returncode, r.stdout


def main():
    texte = {"wirk": WIRK.read_text(encoding="utf-8"), "brow": BROW.read_text(encoding="utf-8")}
    beissen = gesamt = 0
    with tempfile.TemporaryDirectory(prefix="gegen_browser_control_fenster_") as d:
        kopie = {"wirk": Path(d) / "wirkung.py", "brow": Path(d) / "browser_main.py"}

        def schreiben(t):
            kopie["wirk"].write_text(t["wirk"], encoding="utf-8")
            kopie["brow"].write_text(t["brow"], encoding="utf-8")

        schreiben(texte)
        rc, aus = lauf(kopie["wirk"], kopie["brow"])
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (rc=%d)\n%s" % (rc, aus[-800:]))
            return 2
        print("Basislauf gruen.\n")

        for name, datei, alt, neu in PROBEN:
            gesamt += 1
            n = texte[datei].count(alt)
            if n != 1:
                print("  ???  %-56s Anker %dx gefunden" % (name, n))
                continue
            t = dict(texte)
            t[datei] = t[datei].replace(alt, neu, 1)
            schreiben(t)
            rc, aus = lauf(kopie["wirk"], kopie["brow"])
            fails = aus.count("  FAIL ")
            if rc == 1 and fails and "Bilanz:" in aus:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            else:
                print("  ---- %-56s beisst NICHT (rc=%d)" % (name, rc))
                print("       " + aus[-300:].replace("\n", "\n       "))
    print("\n%d/%d Proben beissen" % (beissen, gesamt))
    return 0 if gesamt and beissen == gesamt else 1


if __name__ == "__main__":
    sys.exit(main())
