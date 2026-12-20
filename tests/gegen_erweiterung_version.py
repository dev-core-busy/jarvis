#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_erweiterung_version.py?

Befund Niedrig 1 (2026-12-20): nach ``jarvis-rueckweg zurueck`` sank die Version
der zentral verteilten Browser-Erweiterung.

Sabotierte KOPIEN von backend/broker/erweiterung.py und backend/broker/rueckweg.py
in einem Wegwerf-Verzeichnis, uebergeben ueber JARVIS_ERW_PRUEFLING /
JARVIS_RW_PRUEFLING – die echten Dateien werden nie angefasst. Vorher ein gruener
Basislauf; eine Probe "beisst" nur mit Exit 1 UND mindestens einem FAIL (Exit 2
und Abstuerze zaehlen nicht).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz: dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = [PY, str(HIER / "test_erweiterung_version.py")]
E, RW = "backend/broker/erweiterung.py", "backend/broker/rueckweg.py"
DATEIEN = {E: "JARVIS_ERW_PRUEFLING", RW: "JARVIS_RW_PRUEFLING"}
MAX = "            stamm3 = max(_stamm3(stamm), _stamm3(_stamm_von(d)))\n"
NUMMER = "            nummer = (1 if _stamm3(_stamm_von(d)) < stamm3 else int(d.get(\"nummer\") or 0) + 1)\n"

# (Name, Datei, [(alt, neu), …])
PROBEN = [
    ("alter Fehler: Stamm allein aus der Quelle", E, [(MAX, "            stamm3 = _stamm3(stamm)\n")]),
    ("kleinerer statt groesserer Stamm", E, [(MAX, "            stamm3 = min(_stamm3(stamm), _stamm3(_stamm_von(d)))\n")]),
    ("Quelle wird nie gelesen (hoeherer Stamm geht verloren)", E, [
        (MAX, "            stamm3 = _stamm3(_stamm_von(d)) if d.get(\"version\") else _stamm3(stamm)\n")]),
    ("gleicher Stamm beginnt wieder bei 1", E, [
        (NUMMER, NUMMER.replace("_stamm3(_stamm_von(d)) < stamm3", "_stamm3(_stamm_von(d)) <= stamm3"))]),
    ("Nummer steigt nicht", E, [(NUMMER, NUMMER.replace('int(d.get("nummer") or 0) + 1', 'int(d.get("nummer") or 0)'))]),
    ("Stand liegt unter data/", E, [
        ('ZUSTAND_DIR = "/var/lib/jarvis-erweiterung"\n', 'ZUSTAND_DIR = "/var/lib/jarvis-erweiterung/data/x"\n')]),
    ("Rueckweg legt den Zustand der Erweiterung zurueck", RW, [
        ('STANDARD_ABLAGE = Path(W + "/var/lib/jarvis-rueckweg")\n',
         'STANDARD_ABLAGE = Path(W + "/var/lib/jarvis-rueckweg")\n'
         'ERWEITERUNG_MIT = "/var/lib/jarvis-erweiterung"\n')]),
]


def lauf(umgebung: dict) -> tuple:
    """Waechterlauf; Rueckgabe (Exit, FAIL-Zahl oder None, Ausgabe)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umgebung)
    r = subprocess.run(WAECHTER, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None), r.stdout + r.stderr


def main() -> int:
    if not {p[1] for p in PROBEN} <= set(DATEIEN):
        print("ABBRUCH: Probe auf eine Datei ausserhalb von DATEIEN")
        return 2
    code, fails, aus = lauf({})
    if code != 0 or fails != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (Exit {code}, FAIL {fails})")
        print(aus[-2000:])
        return 2
    print("Basislauf gruen.\n")
    texte = {d: (ROOT / d).read_text(encoding="utf-8") for d in DATEIEN}
    stumm = 0
    with tempfile.TemporaryDirectory(prefix="gegen_erw_version_") as tmp:
        for i, (name, datei, ersetzungen) in enumerate(PROBEN, 1):
            neu_text, kaputt = texte[datei], ""
            for alt, neu in ersetzungen:
                n = neu_text.count(alt)
                if n != 1:
                    kaputt = f"Anker {n}x gefunden (erwartet 1): {alt[:60]!r}"
                    break
                neu_text = neu_text.replace(alt, neu)
            if kaputt:
                print(f"  ??     {i:2d} {name} – {kaputt}")
                stumm += 1
                continue
            ziel = Path(tmp) / f"probe{i}_{Path(datei).name}"
            ziel.write_text(neu_text, encoding="utf-8")
            code, fails, aus = lauf({DATEIEN[datei]: str(ziel)})
            if code == 1 and fails:
                print(f"  BEISST {i:2d} {name} ({fails} FAIL)")
            else:
                stumm += 1
                print(f"  STUMM  {i:2d} {name} (Exit {code}, FAIL {fails})")
    print(f"\nErgebnis: {len(PROBEN) - stumm}/{len(PROBEN)} Proben beissen")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
