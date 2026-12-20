#!/usr/bin/env python3
"""Gegenprobe zu tests/test_desktop_wirkung.py: beisst der Waechter?

Jede Probe baut EINE Rueckentwicklung in eine KOPIE von backend/wirkung.py bzw.
skills/browser_control/main.py (der Arbeitsbaum wird nicht angefasst) und laesst
den Waechter ueber JARVIS_PRUEFLING_WIRKUNG / JARVIS_PRUEFLING_BROWSER gegen sie
laufen; erwartet wird mindestens ein FAIL (Exit 1). Vorher gruener Basislauf
gegen unveraenderte Kopien.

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
WAECHTER = ROOT / "tests" / "test_desktop_wirkung.py"

_EINTRAG = ('    "desktop_control": _je_aktion(open_app=SHELL, type_text=SHELL,\n'
            '                                  key_press=SHELL, clipboard_set=SHELL),\n')

# (Name, Datei, alt, neu)
PROBEN = [
    ("desktop_control fehlt in der Tabelle (Stand vor Q12)", "wirk", _EINTRAG, ""),
    ("open_app ohne Karte", "wirk",
     "_je_aktion(open_app=SHELL, type_text=SHELL,",
     "_je_aktion(type_text=SHELL,"),
    ("type_text ohne Karte", "wirk",
     "_je_aktion(open_app=SHELL, type_text=SHELL,",
     "_je_aktion(open_app=SHELL,"),
    ("key_press ohne Karte", "wirk",
     "                                  key_press=SHELL, clipboard_set=SHELL),",
     "                                  clipboard_set=SHELL),"),
    ("desktop_control fragt bei JEDER Aktion", "wirk", _EINTRAG,
     '    "desktop_control": SHELL,\n'),
    ("browser_control: Adresse mit '-' angenommen (Stand vor Q12)", "brow",
     "                if str(url).lstrip().startswith(\"-\"):",
     "                if False:"),
    ("browser_control: nur ohne Leerraum geprueft", "brow",
     "                if str(url).lstrip().startswith(\"-\"):",
     "                if str(url).startswith(\"-\"):"),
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
    with tempfile.TemporaryDirectory(prefix="gegen_desktop_wirkung_") as d:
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
            if rc == 1 and fails:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            else:
                print("  ---- %-56s beisst NICHT (rc=%d)" % (name, rc))
                print("       " + aus[-300:].replace("\n", "\n       "))
    print("\n%d/%d Proben beissen" % (beissen, gesamt))
    return 0 if gesamt and beissen == gesamt else 1


if __name__ == "__main__":
    sys.exit(main())
