#!/usr/bin/env python3
"""Gegenprobe zu test_agent_api_quelle.py (Mythos P5): beisst der Waechter?

Laeuft in einer WEGWERF-KOPIE von ``backend/`` und dem Waechter – der
Arbeitsbaum wird nie sabotiert. Jede Probe dreht EINE Zusage zurueck; gezaehlt
wird nur Exit 1 MIT Bilanzzeile, ein Absturz ist kein Biss.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST = "tests/test_agent_api_quelle.py"
MA, DO, LT, WR = "backend/main.py", "backend/documents.py", "backend/lauf_tmp.py", "backend/wissen_rechte.py"

PROBEN = [
    ("Quelle mit Backslash erlaubt", MA, r'r"[^0-9A-Za-zÄÖÜäöüß ._-]+"', r'r"[^0-9A-Za-zÄÖÜäöüß ._\\-]+"'),
    ("Quelle mit @ und Doppelpunkt erlaubt", MA, r'r"[^0-9A-Za-zÄÖÜäöüß ._-]+"', r'r"[^0-9A-Za-zÄÖÜäöüß ._@:-]+"'),
    ("Quelle ohne Laengengrenze", MA, '    s = " ".join(s.split())[:64].strip()', '    s = " ".join(s.split()).strip()'),
    ("Endpunkt nimmt die Quelle roh", MA, '    source = _agent_quelle(body.get("source"))',
     '    source = body.get("source", "Externes System").strip()'),
    ("documents: Kanal am Backslash zerlegt", DO, "    if s.lower().startswith(_KANAL_PRAEFIXE):\n", "    if False:\n"),
    ("lauf_tmp: Kanal am Backslash zerlegt", LT, '    if s.startswith(("wa:", "tg:", "api:")):\n        return s\n', ""),
    ("wissen_rechte: Kanal durch Login-Normierung", WR, "    if _ist_kanal(roh):\n        return roh.lower()\n", ""),
    ("wissen_rechte: DN-Abfrage fuer Kanal", WR, "    if _gruppen_dns is None or _ist_kanal(user):", "    if _gruppen_dns is None:"),
]


def lauf(baum: Path) -> tuple[int, int]:
    r = subprocess.run([sys.executable, str(baum / TEST)], cwd=baum, capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    m = re.search(r"(\d+) ok, (\d+) fehlgeschlagen", r.stdout)
    return r.returncode, (int(m.group(2)) if m else -1)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-agentquelle-") as tmp:
        baum = Path(tmp)
        shutil.copytree(ROOT / "backend", baum / "backend", ignore=shutil.ignore_patterns("__pycache__"))
        (baum / "tests").mkdir()
        shutil.copy2(ROOT / TEST, baum / TEST)
        if lauf(baum) != (0, 0):
            print(f"Basislauf nicht gruen: {lauf(baum)} – keine Probe deutbar.")
            return 2
        print("Basislauf gruen\n")
        stumm = []
        for name, datei, alt, neu in PROBEN:
            p = baum / datei
            text = p.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print(f"  ✗ Anker nicht eindeutig ({text.count(alt)}x): {name}")
                return 2
            p.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, fail = lauf(baum)
            p.write_text(text, encoding="utf-8")
            biss = rc == 1 and fail > 0
            print(f"  {'✓' if biss else '✗'} {name}: Exit {rc}, {fail} FAIL")
            if not biss:
                stumm.append(name)
    print(f"\nGegenprobe: {len(PROBEN) - len(stumm)}/{len(PROBEN)} beissen" + (f" – stumm: {stumm}" if stumm else ""))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
