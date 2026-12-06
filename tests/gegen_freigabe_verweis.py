#!/usr/bin/env python3
"""Gegenprobe zu tests/test_freigabe_verweis.py: beisst der Waechter?

Jede Probe baut EINE Rueckentwicklung in eine KOPIE von backend/broker/freigabe.py
(der Arbeitsbaum wird nicht angefasst) und laesst den Waechter ueber
JARVIS_PRUEFLING_FREIGABE gegen sie laufen; erwartet wird mindestens ein FAIL
(Exit 1). Vorher gruener Basislauf gegen das Original.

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
ORIG = ROOT / "backend" / "broker" / "freigabe.py"
WAECHTER = ROOT / "tests" / "test_freigabe_verweis.py"

PROBEN = [
    ("Verweis wird ersetzt (Stand vor dem Fix)",
     "    if p.is_symlink():\n        ziel = Path(os.path.realpath(p))",
     "    if False:\n        ziel = Path(os.path.realpath(p))"),
    ("Hilfsdatei neben dem Verweis statt neben dem Ziel",
     '    tmp = ziel.with_name(ziel.name + ".tmp")',
     '    tmp = p.with_name(p.name + ".tmp")'),
    ("Ordner des Ziels wird angelegt",
     "        if not ziel.parent.is_dir():\n            raise OSError(",
     "        if not ziel.parent.is_dir():\n            ziel.parent.mkdir(parents=True)\n        if False:\n            raise OSError("),
    ("Ziel ohne 0600",
     "    os.chmod(tmp, 0o600)\n    os.replace(tmp, ziel)",
     "    os.chmod(tmp, 0o644)\n    os.replace(tmp, ziel)"),
]


def lauf(pfad):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", JARVIS_PRUEFLING_FREIGABE=str(pfad))
    r = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True,
                       timeout=300, env=env)
    return r.returncode, r.stdout


def main():
    rc, aus = lauf(ORIG)
    if rc != 0:
        print("ABBRUCH: Basislauf nicht gruen (rc=%d)\n%s" % (rc, aus[-600:]))
        return 2
    print("Basislauf gruen.\n")
    text = ORIG.read_text(encoding="utf-8")
    beissen = 0
    with tempfile.TemporaryDirectory(prefix="gegen_freigabe_verweis_") as d:
        for name, alt, neu in PROBEN:
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            kopie = Path(d) / "freigabe.py"
            kopie.write_text(text.replace(alt, neu, 1), encoding="utf-8")
            rc, aus = lauf(kopie)
            fails = aus.count("  FAIL ")
            if rc == 1 and fails:
                beissen += 1
                print("  BISS %-52s %d FAIL" % (name, fails))
            else:
                print("  ---- %-52s beisst NICHT (rc=%d)" % (name, rc))
    print("\n%d/%d Proben beissen" % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
