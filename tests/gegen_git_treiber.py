#!/usr/bin/env python3
"""Gegenprobe zu test_git_treiber.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von ``backend/`` in einem Wegwerf-Ordner; der
Waechter laeuft gegen diese Kopie (JARVIS_GIT_TREIBER_WURZEL) und muss mit Exit 1 und
mindestens einer FAIL-Zeile rot werden – ein Absturz zaehlt nicht als Biss. Vorher muss
der Basislauf gruen sein. Der Arbeitsbaum wird nie angefasst.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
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

REPO = Path(__file__).resolve().parent.parent
WAECHTER = REPO / "tests" / "test_git_treiber.py"
CS = "backend/broker/code_schutz.py"
RW = "backend/broker/rueckweg.py"

PROBEN = [
    (CS, "_git ohne Abschaltung", '    return _befehl(["git", *GIT_SICHER, *treiber_aus(w), "-C", w, *args]',
     '    return _befehl(["git", *GIT_SICHER, "-C", w, *args]'),
    (RW, "alte Fassung ohne Abschaltung", '["git", *cs.GIT_SICHER, *cs.treiber_aus(PROJECT_ROOT), "-C", str(PROJECT_ROOT), "archive"',
     '["git", *cs.GIT_SICHER, "-C", str(PROJECT_ROOT), "archive"'),
    (CS, "process bleibt an", '        for schluessel in ("clean", "smudge", "process"):', '        for schluessel in ("clean", "smudge"):'),
    (CS, "smudge bleibt an", '        for schluessel in ("clean", "smudge", "process"):', '        for schluessel in ("clean", "process"):'),
    (CS, "eingebundene Dateien uebersehen", '"config", "--null", "--name-only",', '"config", "--no-includes", "--null", "--name-only",'),
    (CS, "Schluessel statt Treiber genommen", '    treiber = sorted({n.rsplit(".", 1)[0] for n in', '    treiber = sorted({n for n in'),
    (CS, "Fehler beim Lesen wirft roh", "    except (OSError, subprocess.SubprocessError) as e:\n        raise Fehler(",
     "    except () as e:\n        raise Fehler("),
    (CS, "unlesbare Konfiguration gilt als 'kein Treiber' (fail-open)",
     "    except (OSError, subprocess.SubprocessError) as e:\n        raise Fehler(",
     "    except (OSError, subprocess.SubprocessError) as e:\n        return []\n        raise Fehler("),
]


def lauf(wurzel: Path) -> tuple[int | None, int, str]:
    env = dict(os.environ, JARVIS_GIT_TREIBER_WURZEL=str(wurzel), PYTHONDONTWRITEBYTECODE="1")
    try:
        r = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=300, env=env)
    except subprocess.TimeoutExpired:
        return None, 0, "Zeitgrenze"
    return r.returncode, r.stdout.count("  FAIL "), (r.stdout + r.stderr)[-400:]


def kopie(ziel: Path) -> None:
    shutil.copytree(REPO / "backend", ziel / "backend",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"))


def main() -> int:
    for datei, name, alt, _ in PROBEN:
        n = (REPO / datei).read_text(encoding="utf-8").count(alt)
        if n != 1:
            print(f"ABBRUCH: Anker der Probe '{name}' steht {n}x in {datei} (erwartet 1)")
            return 2
    with tempfile.TemporaryDirectory(prefix="gegen-git-treiber-") as d:
        basis = Path(d) / "basis"
        kopie(basis)
        rc, fails, rest = lauf(basis)
        if rc != 0:
            print(f"ABBRUCH: Basislauf nicht gruen (rc={rc}, {fails} FAIL)\n{rest}")
            return 2
        print("Basislauf gruen.")
        stumm = []
        for i, (datei, name, alt, neu) in enumerate(PROBEN, 1):
            w = Path(d) / f"probe{i}"
            kopie(w)
            p = w / datei
            p.write_text(p.read_text(encoding="utf-8").replace(alt, neu, 1), encoding="utf-8")
            rc, fails, rest = lauf(w)
            gut = rc == 1 and fails > 0
            print(f"  {'✓' if gut else '✗'} {name}: " + (f"erkannt ({fails} FAIL)" if gut else f"NICHT erkannt (rc={rc})"))
            if not gut:
                stumm.append(name)
                print("    " + rest.replace("\n", "\n    ")[-300:])
            shutil.rmtree(w, ignore_errors=True)
    print(f"\n{len(PROBEN) - len(stumm)}/{len(PROBEN)} erkannt")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
