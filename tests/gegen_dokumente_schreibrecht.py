#!/usr/bin/env python3
"""Gegenprobe zu tests/test_dokumente_schreibrecht.py (Mythos P10): beisst der Waechter?

Jede Probe baut EINE Rueckentwicklung in eine KOPIE von backend/sandbox.py bzw.
backend/tools/filesystem.py (der Arbeitsbaum wird nicht angefasst – parallel wird
darin gearbeitet) und laesst den Waechter ueber JARVIS_PRUEFLING_SANDBOX /
JARVIS_PRUEFLING_FS gegen sie laufen; erwartet wird mindestens ein FAIL (Exit 1).
Vorher gruener Basislauf gegen die Originale.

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
WAECHTER = ROOT / "tests" / "test_dokumente_schreibrecht.py"
DATEIEN = {
    "sandbox": (ROOT / "backend" / "sandbox.py", "JARVIS_PRUEFLING_SANDBOX"),
    "fs": (ROOT / "backend" / "tools" / "filesystem.py", "JARVIS_PRUEFLING_FS"),
}

PROBEN = [
    ("Schranke im Schreibzweig fehlt (Stand vor dem Fix)", "sandbox",
     "        if rp != DOCS_ROOT and _under(rp, [DOCS_ROOT]) and not _docs_schreibbar(rp, benutzer):",
     "        if False:"),
    ("vorhandene Datei ohne Eintrag gilt als frei", "sandbox",
     "        if os.path.lexists(rp):\n            return False",
     "        if False:\n            return False"),
    ("fremder Eintrag ohne Datei gilt als frei", "sandbox",
     "        return not documents.owner_of(rp.name)",
     "        return True"),
    ("eigene Datei nicht mehr beschreibbar (Funktionssperre)", "sandbox",
     "    if may_see_document(rp.name, benutzer):\n        return True",
     "    if False:\n        return True"),
    ("copy prueft das endgueltige Ziel nicht", "fs",
     "                    if _sbx.tool_user():\n                        _ok, _warum = _sbx.authorize_fs(\"write\", str(ziel))",
     "                    if False:\n                        _ok, _warum = _sbx.authorize_fs(\"write\", str(ziel))"),
]


def lauf(umgebung=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.update(umgebung or {})
    r = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True,
                       timeout=300, env=env)
    return r.returncode, r.stdout


def main():
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe zielt auf unbekannte Datei")
        return 2
    rc, aus = lauf()
    if rc != 0:
        print("ABBRUCH: Basislauf nicht gruen (rc=%d)\n%s" % (rc, aus[-600:]))
        return 2
    print("Basislauf gruen.\n")
    beissen = 0
    with tempfile.TemporaryDirectory(prefix="gegen_dokumente_schreibrecht_") as d:
        for name, ziel, alt, neu in PROBEN:
            orig, var = DATEIEN[ziel]
            text = orig.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            kopie = Path(d) / orig.name
            kopie.write_text(text.replace(alt, neu, 1), encoding="utf-8")
            rc, aus = lauf({var: str(kopie)})
            fails = aus.count("  FAIL ")
            if rc == 1 and fails:
                beissen += 1
                print("  BISS %-58s %d FAIL" % (name, fails))
            else:
                print("  ---- %-58s beisst NICHT (rc=%d)" % (name, rc))
    print("\n%d/%d Proben beissen" % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
