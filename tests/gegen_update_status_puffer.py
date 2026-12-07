#!/usr/bin/env python3
"""Gegenproben zu tests/test_update_status_puffer.py: beisst der Waechter?

Jede Probe nimmt GENAU EINE Zusage von ``update_manager.status_gepuffert`` bzw.
des Endpunkts ``/api/update/status`` weg und erwartet Exit 1 mit FAIL-Zeile.
Exit 0 (stumm) und Exit 2 (konnte nicht messen) zaehlen NICHT als Biss.

Sabotiert wird eine KOPIE (backend/ und der Waechter in einem Wegwerf-
Verzeichnis); der Arbeitsbaum wird nie beschrieben. Ohne gruenen Basislauf auf
der Kopie ist keine Probe deutbar (Exit 2).

    python3 tests/gegen_update_status_puffer.py
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = "tests/test_update_status_puffer.py"
UM = "backend/update_manager.py"
MP = "backend/main.py"

# (Name, Datei, alt, neu) – Ersetzungen in der KOPIE
PROBEN = [
    ("kein Puffer (jeder Aufruf ein git fetch)", UM,
     '            return dict(p["erg"])\n', "            pass\n"),
    ("neuer HEAD verwirft den Puffer nicht", UM,
     'and head and p["head"] == head\n', "and head\n"),
    ("Frist wird ignoriert", UM,
     '                and 0 <= jetzt - p["zeit"] < frist):', "                and True):"),
    ("frisch (Frist 0) nimmt den Puffer", UM,
     'and 0 <= jetzt - p["zeit"] < frist):', 'and (frist == 0 or 0 <= jetzt - p["zeit"] < frist)):'),
    ("Fehlschlag wird gepuffert", UM,
     'if erg.get("ok") and head:', "if head:"),
    ("Fehlschlag laesst den alten Stand im Puffer", UM,
     '            _puffer.pop("stand", None)\n', "            pass\n"),
    ("Rueckgabe aus dem Puffer ohne Kopie", UM,
     '            return dict(p["erg"])', '            return p["erg"]'),
    ("Puffer haelt das zurueckgegebene Objekt", UM,
     '"erg": dict(erg)}\n        else:\n            _puffer.pop("stand", None)\n        return dict(erg)',
     '"erg": erg}\n        else:\n            _puffer.pop("stand", None)\n        return erg'),
    ("Sperre umfasst den Abruf nicht", UM,
     "    with _PUFFER_SPERRE:\n        _, head, _", "    if True:\n        _, head, _"),
    ("Endpunkt ignoriert frisch", MP,
     "result = await asyncio.to_thread(status_gepuffert, 0 if frisch else None)",
     "result = await asyncio.to_thread(status_gepuffert, None)"),
]


def lauf(kopie: Path) -> subprocess.CompletedProcess:
    umg = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, str(kopie / WAECHTER)], capture_output=True,
                          text=True, env=umg, timeout=300)


def main() -> int:
    fehlend = {p[1] for p in PROBEN} - {UM, MP}
    if fehlend:
        print("ABBRUCH: Probe auf unbekannte Datei: %s" % sorted(fehlend))
        return 2
    kopie = Path(tempfile.mkdtemp(prefix="gegen-update-puffer-"))
    try:
        shutil.copytree(ROOT / "backend", kopie / "backend",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (kopie / "tests").mkdir()
        shutil.copy2(ROOT / WAECHTER, kopie / WAECHTER)

        basis = lauf(kopie)
        if basis.returncode != 0:
            print("ABBRUCH: Basislauf auf der Kopie nicht gruen (Exit %d)" % basis.returncode)
            print(basis.stdout[-2000:])
            return 2
        print("Basislauf gruen\n")

        biss = 0
        for name, rel, alt, neu in PROBEN:
            datei = kopie / rel
            orig = datei.read_text(encoding="utf-8")
            n = orig.count(alt)
            if n != 1:
                print("  ANKER  %s: %dx gefunden" % (name, n))
                continue
            datei.write_text(orig.replace(alt, neu), encoding="utf-8")
            try:
                r = lauf(kopie)
            finally:
                datei.write_text(orig, encoding="utf-8")
            fails = r.stdout.count("  FAIL ")
            ok = r.returncode == 1 and fails > 0
            biss += ok
            print("  %s  %s (Exit %d, %d FAIL)" % ("BEISST" if ok else "STUMM ", name, r.returncode, fails))
        print("\nErgebnis: %d/%d Proben beissen" % (biss, len(PROBEN)))
        return 0 if biss == len(PROBEN) else 1
    finally:
        shutil.rmtree(kopie, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
