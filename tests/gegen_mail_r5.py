#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_mail_r5.py bei den offenen Nachrichten (A1–A7)?

Review 2026-12-22: eine offene Nachricht, die nicht mehr in der Liste steht,
hielt den Regelstempel fuer immer fest.

DER ARBEITSBAUM WIRD NIE ANGEFASST – sabotiert wird eine Kopie von ``backend/``
im Wegwerf-Verzeichnis. Eine Probe beisst nur mit Exit 1 UND Bilanz mit FAIL.
Exit 0 = alle beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / "venv/bin/python") if (ROOT / "venv/bin/python").exists() else sys.executable
R, L = "backend/mail_rules.py", "backend/mail_runner.py"

PROBEN = [
    ("offene werden nie abgeglichen", L,
     '        weg = mail_rules.offene_abgleichen(regel["id"], mails, len(mails) >= limit)\n', "        weg = []\n"),
    ("volle Liste gilt als vollstaendig", L, "mails, len(mails) >= limit)", "mails, False)"),
    ("schon beim ersten Fehlen verworfen", R, "        if fehlt[schl] >= OFFEN_FEHLT_MAX:\n", "        if True:\n"),
    ("Zaehlung beginnt nach Wiederkehr nicht neu", R,
     "        if schl in da:\n            continue\n",
     "        if schl in da:\n            fehlt[schl] = int(fehlt_alt.get(schl, 0))\n            continue\n"),
    ("Altersgrenze fehlt", R, " and t - float(stempel) < OFFEN_ALTER_S:\n", ":\n"),
    ("Stempel rueckt nicht vor", R,
     '    e["offen"], e["offen_fehlt"] = offen, fehlt\n    _stempel_neu(e)\n',
     '    e["offen"], e["offen_fehlt"] = offen, fehlt\n'),
    ("Zaehler der verworfenen bleiben", R,
     "            if schl in (e.get(feld) or {}):\n", "            if False:\n"),
]


def lauf(wurzel: Path) -> tuple:
    r = subprocess.run([PY, str(wurzel / "tests/test_mail_r5.py")], capture_output=True, text=True,
                       timeout=120, cwd=str(wurzel), env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    m = re.search(r"Bilanz: \d+ OK, (\d+) FAIL", r.stdout)
    return r.returncode, int(m.group(1)) if m else None


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen_mail_r5_") as tmp:
        basis = Path(tmp) / "basis"
        shutil.copytree(ROOT / "backend", basis / "backend",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (basis / "tests").mkdir()
        shutil.copy2(ROOT / "tests/test_mail_r5.py", basis / "tests")
        rc, fails = lauf(basis)
        if rc != 0 or fails != 0:
            print(f"ABBRUCH: Basislauf nicht gruen (Exit {rc}, FAIL {fails})")
            return 2
        print("Basislauf gruen.")

        def probe(x) -> bool:
            nr, (name, rel, alt, neu) = x
            text = (basis / rel).read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print(f"  ???  {name} – Anker {text.count(alt)}x gefunden")
                return False
            wurzel = Path(tmp) / f"probe{nr}"
            shutil.copytree(basis, wurzel)
            (wurzel / rel).write_text(text.replace(alt, neu), encoding="utf-8")
            rc, fails = lauf(wurzel)
            biss = rc == 1 and bool(fails)
            print(f"  {'OK  ' if biss else 'ZAHN'} {name}: Exit {rc}, FAIL {fails}")
            return biss

        with ThreadPoolExecutor(4) as pool:
            gut = sum(pool.map(probe, enumerate(PROBEN)))
    print(f"{gut}/{len(PROBEN)} Proben beissen")
    return 0 if gut == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
