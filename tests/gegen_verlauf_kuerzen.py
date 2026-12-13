#!/usr/bin/env python3
"""Gegenprobe zu tests/test_verlauf_kuerzen.py: beisst der Waechter?

Jede Probe dreht EINE Zusage der Verlaufskuerzung zurueck, laesst den
Waechter laufen und erwartet mindestens einen FAIL. Vorher gruener Basislauf,
danach Byte-Gleichheit per md5. Ohne Bytecode (Register: eine .pyc aus
derselben Sekunde laedt sonst die Sabotage nach).

NIE in einem Sammellauf mitlaufen lassen – sie patcht Produktdateien.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_verlauf_kuerzen.py"
VK = "backend/verlauf_kuerzen.py"
AG = "backend/agent.py"

PROBEN = [
    ("Aufruf im Agenten fehlt", AG,
     "            _vorrunden_kuerzen(chat_history)\n", ""),
    ("Agent kuerzt einen leeren Verlauf statt chat_history", AG,
     "            _vorrunden_kuerzen(chat_history)\n", "            _vorrunden_kuerzen([])\n"),
    ("Fehler im Kuerzen bricht den Lauf ab", AG,
     "    except Exception as e:  # noqa: BLE001\n        _log(f\"Verlauf: Kuerzen frueherer Runden",
     "    except ZeroDivisionError as e:  # noqa: BLE001\n        _log(f\"Verlauf: Kuerzen frueherer Runden"),
    ("Ende wird nicht behalten", VK,
     "            + inhalt[len(inhalt) - ENDE:] + schluss)\n", "            + schluss)\n"),
    ("Hinweis am Ende statt vorn", VK,
     "    return (hinweis + \"]\\n\" + kopf + inhalt[:ANFANG]\n",
     "    return (kopf + inhalt[:ANFANG] + hinweis + \"]\\n\"\n"),
    ("Rahmen wird nicht erkannt (Schluss im Inhalt gekappt)", VK,
     "    teile = _rahmen_teilen(text)\n", "    teile = None\n"),
    ("Mailinhalt wird mitgekuerzt", VK,
     "        if wirkung.VERLAUF_MARKE in text:\n", "        if False:\n"),
    ("Jira-Schluessel der Mitte fehlen im Hinweis", VK,
     "            hinweis += f\" Im fehlenden Teil genannte Tickets: {liste}.\"\n", "            pass\n"),
    ("Schluesselliste bei jedem Werkzeug", VK,
     "    if str(name or \"\").startswith(\"jira_\"):\n", "    if True:\n"),
    ("schon Gekuerztes wird erneut gekuerzt", VK,
     "    if not isinstance(text, str) or text.startswith(MARKE):\n",
     "    if not isinstance(text, str):\n"),
    ("Mindestgewinn ignoriert", VK,
     "    if weg < MIN_GEWINN:\n", "    if weg < 0:\n"),
    ("fremde Antwortform wird ueberschrieben", VK,
     "            if not isinstance(inhalt, dict) or set(inhalt) != {\"result\"}:\n",
     "            if not isinstance(inhalt, dict):\n"),
    ("Mitte bleibt drin (nur Hinweis davor)", VK,
     "            + f\"\\n[… {_zahl(weg)} Zeichen ausgelassen …]\\n\"\n",
     "            + mitte + f\"\\n[… {_zahl(weg)} Zeichen ausgelassen …]\\n\"\n"),
]

DATEIEN = [VK, AG, "tests/test_verlauf_kuerzen.py"]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf() -> tuple[int, int]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    py = ROOT / "venv" / "bin" / "python"
    r = subprocess.run([str(py if py.exists() else sys.executable), str(WAECHTER)],
                       capture_output=True, text=True, timeout=300, cwd=str(ROOT), env=env)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an")
        return 2
    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}

    fails, rc = lauf()
    if fails != 0:
        print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, rc=%s)" % (fails, rc))
        return 2
    print("Basislauf gruen.\n")

    beissen = 0
    try:
        for name, datei, alt, neu in PROBEN:
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                fails, rc = lauf()
            finally:
                pfad.write_bytes(sicherung[datei])
            if fails > 0:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-56s Waechter konnte nicht laufen (rc=%s)" % (name, rc))
            else:
                print("  ZAHN %-56s 0 FAIL – beisst NICHT" % name)
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (Dateien byte-gleich wiederhergestellt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
