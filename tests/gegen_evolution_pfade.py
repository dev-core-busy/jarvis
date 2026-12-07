#!/usr/bin/env python3
"""Gegenprobe zu test_evolution_pfade.py (Mythos P6): beisst der Waechter?

Laeuft in einer WEGWERF-KOPIE von ``backend/``, ``skills/cognitive_evolution``
und dem Waechter – der Arbeitsbaum wird nie sabotiert. Jede Probe dreht EINE
Zusage zurueck; gezaehlt wird nur Exit 1 MIT Bilanzzeile.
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
TEST = "tests/test_evolution_pfade.py"
EN, MN, AG = "skills/cognitive_evolution/engine.py", "skills/cognitive_evolution/main.py", "backend/agent.py"

PROBEN = [
    ("Kennung beim Speichern beliebig", EN, '_ID_RE = re.compile(r"[0-9a-f]{12}")', '_ID_RE = re.compile(r"(?s).+")'),
    ("Teilkennung beim Laden beliebig", EN, '_TEIL_ID_RE = re.compile(r"[0-9a-f]{4,12}")', '_TEIL_ID_RE = re.compile(r"(?s).+")'),
    ("id im Inhalt ungeprueft", EN, 'if not isinstance(daten, dict) or daten.get("id") != pid:', "if not isinstance(daten, dict):"),
    ("Verweis in der Ablage erlaubt", EN, "    if pfad.is_symlink():\n", "    if False:\n"),
    ("validate prueft Ziele nicht", EN, "    ziel_fehler = ziele_pruefen(proposal)\n    if ziel_fehler:\n        validation",
     "    ziel_fehler = ziele_pruefen(proposal)\n    if False:\n        validation"),
    ("apply prueft Ziele nicht (force)", EN, "    ziel_fehler = ziele_pruefen(proposal)\n    if ziel_fehler:\n        return",
     "    ziel_fehler = ziele_pruefen(proposal)\n    if False:\n        return"),
    ("Skill-Name beliebig", EN, '_SKILL_NAME_RE = re.compile(r"[a-z0-9_]{1,64}")', '_SKILL_NAME_RE = re.compile(r"(?s).{1,64}")'),
    ("new_skill ueberall im Projekt", EN, "            teile = _unter(rel, SKILLS_DIR / name)", "            teile = _unter(rel, PROJECT_ROOT)"),
    ("self_patch beliebige Datei", EN, "            if rel != _SELF_PATCH_ZIEL:", "            if False:"),
    ("Instruktion in Unterordner/beliebiger Endung", EN,
     'if teile is None or len(teile) != 1 or not teile[0].endswith(".md"):', "if teile is None:"),
    ("Instruktion ausserhalb", EN, '            teile = _unter(rel, PROJECT_ROOT / "data" / "instructions")',
     "            teile = _unter(rel, PROJECT_ROOT)"),
    ("code_fix ohne Bereichspruefung", EN, "if not isinstance(rel, str) or _code_fix_pfad(rel) is None:", "if not isinstance(rel, str):"),
    ("code_fix mit mehreren Dateien", EN, "        if len(ziele) != 1:\n", "        if False:\n"),
    ("propose(code_fix) liest jedes Ziel", EN, "        if _code_fix_pfad(target_file) is None:\n", "        if False:\n"),
    ("unbekannter Typ zulaessig", EN, '        fehler.append(f"Unbekannter Typ: {str(typ)[:40]!r}")', "        pass"),
    ("validate nicht gesperrt", AG, '    "evolution_validate", "evolution_analyze",\n', '    "evolution_analyze",\n'),
    ("analyze nicht gesperrt", AG, '    "evolution_validate", "evolution_analyze",\n', '    "evolution_validate",\n'),
    ("force ohne Bestaetigung", MN, 'return _wirkung.SHELL if (args or {}).get("force") is True else None', "return None"),
    ("Bestaetigung schon bei truthy force", MN, '(args or {}).get("force") is True else None', '(args or {}).get("force") else None'),
]


def lauf(baum: Path) -> tuple[int, int]:
    r = subprocess.run([sys.executable, str(baum / TEST)], cwd=baum, capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    m = re.search(r"Bilanz: (\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else -1)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-evolution-") as tmp:
        baum = Path(tmp)
        shutil.copytree(ROOT / "backend", baum / "backend", ignore=shutil.ignore_patterns("__pycache__"))
        (baum / "skills").mkdir()
        shutil.copy2(ROOT / "skills" / "__init__.py", baum / "skills" / "__init__.py") \
            if (ROOT / "skills" / "__init__.py").exists() else None
        shutil.copytree(ROOT / "skills" / "cognitive_evolution", baum / "skills" / "cognitive_evolution",
                        ignore=shutil.ignore_patterns("__pycache__"))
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
