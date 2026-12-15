#!/usr/bin/env python3
"""Gegenproben zu tests/test_root_python_isoliert.py (Befund Q2).

Jede Probe nimmt GENAU EINE Zusage weg und misst, ob der Waechter mit Exit 1
UND einer FAIL-Zeile antwortet. Exit 2 oder ein Absturz zaehlen NICHT als Biss.

Sabotiert wird eine KOPIE: Waechter und die geprueften Skripte liegen in einem
Wegwerf-Verzeichnis, der Arbeitsbaum wird nie beschrieben. Ohne gruenen
Basislauf auf der Kopie ist keine Probe deutbar (Exit 2). Zusaetzlich laeuft
der Waechter gegen den Stand VOR dem Fix (git HEAD, falls er dort noch alt ist).
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = "tests/test_root_python_isoliert.py"
START = "start_jarvis_root.sh"
INST = "deploy/security/broker_installieren.sh"
FW = "deploy/security/firewall.sh"
SBX = "deploy/sandbox_python.sh"
DK = "deploy/security/deploy_key_einrichten.sh"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Startskript wechselt wieder in den Projektbaum", START,
     "cd / || exit 1\n", 'cd "$JARVIS_DIR"\n'),
    ("Installer-Vermerk ohne -I", START,
     "INST_VERMERK=\"$(/usr/bin/python3 -I -c 'import json", "INST_VERMERK=\"$(python3 -c 'import json"),
    ("code_py ohne -I", START,
     '    /usr/bin/python3 -I -c "$CODE_PY_START" "$CODE_DIR" "$@"',
     '    /usr/bin/python3 -c "$CODE_PY_START" "$CODE_DIR" "$@"'),
    ("code_py ohne Broker-Code im Suchpfad", START,
     "sys.path.insert(0, sys.argv[1]); modul = sys.argv[2]",
     "modul = sys.argv[2]"),
    ("Broker-Daemon ohne -I", START,
     'exec /usr/bin/python3 -I -c "$CODE_PY_START"', 'exec /usr/bin/python3 -c "$CODE_PY_START"'),
    ("Egress-Nachzug ohne -I", START,
     "/usr/bin/python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from backend import egress_guard",
     "/usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from backend import egress_guard"),
    ("Installer: Ladeprobe ohne -I", INST,
     "\"$PY\" -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import backend.broker.daemon, ",
     "\"$PY\" -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import backend.broker.daemon, "),
    ("Installer: STAND-Schreiben ohne -I", INST,
     '"$PY" -I - "$NEU/STAND"', '"$PY" - "$NEU/STAND"'),
    ("Installer: erzeugte Root-Konsole ohne -I", INST,
     "exec $PY -I -c 'import runpy", "exec $PY -c 'import runpy"),
    ("Firewall: Netzpruefung ohne -I", FW,
     "done < <(/usr/bin/python3 -I -c '", "done < <(python3 -c '"),
    ("Sandbox-Python: pip ohne -I", SBX,
     '"$PY" -I -m pip install', '"$PY" -m pip install'),
    ("Deploy-Key: broker.conf ohne -I", DK,
     '/usr/bin/python3 -I - "$KONF"', 'python3 - "$KONF"'),
]

DATEIEN = sorted({WAECHTER, START, INST, FW, SBX, DK} | {
    str(p.relative_to(ROOT)) for p in (ROOT / "deploy/security").glob("*.sh")})


def kopie(ziel: Path, quelle=None):
    for rel in DATEIEN:
        z = ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if quelle and rel in quelle:
            z.write_text(quelle[rel])
        else:
            shutil.copy2(ROOT / rel, z)


def lauf(wurzel: Path):
    r = subprocess.run([sys.executable, str(wurzel / WAECHTER)], capture_output=True,
                       text=True, timeout=120, env={"PATH": "/usr/bin:/bin"})
    return r.returncode, r.stdout + r.stderr


def main():
    fehlend = {p[1] for p in PROBEN} - set(DATEIEN)
    if fehlend:
        print(f"ABBRUCH: Proben-Dateien nicht in der Kopierliste: {fehlend}")
        sys.exit(2)
    with tempfile.TemporaryDirectory(prefix="gegen_rpi_") as tmp:
        tmp = Path(tmp)
        basis = tmp / "basis"
        kopie(basis)
        rc, aus = lauf(basis)
        if rc != 0:
            print(aus[-2000:])
            print("ABBRUCH: Basislauf auf der Kopie nicht gruen")
            sys.exit(2)
        print("Basislauf gruen")
        biss = 0
        for i, (name, rel, alt, neu) in enumerate(PROBEN):
            w = tmp / f"p{i}"
            kopie(w)
            text = (w / rel).read_text()
            if text.count(alt) != 1:
                print(f"  ANKER {name}: {text.count(alt)}x gefunden")
                continue
            (w / rel).write_text(text.replace(alt, neu))
            rc, aus = lauf(w)
            ok = rc == 1 and "FAIL" in aus
            biss += ok
            fails = [z.strip() for z in aus.splitlines() if "FAIL " in z][:2]
            print(f"  {'BEISST' if ok else 'STUMM '} {name} (rc {rc}) {fails}")
        # Stand vor dem Fix: aus git HEAD, nur wenn er dort noch alt ist
        alt_stand = {}
        for rel in (START, INST, FW, SBX, DK):
            r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{rel}"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                alt_stand[rel] = r.stdout
        if "cd \"$JARVIS_DIR\"\n" in alt_stand.get(START, ""):
            w = tmp / "vorher"
            kopie(w, alt_stand)
            rc, aus = lauf(w)
            ok = rc == 1 and "FAIL" in aus
            n = sum(1 for z in aus.splitlines() if "FAIL " in z)
            print(f"  {'BEISST' if ok else 'STUMM '} Stand vor dem Fix (git HEAD): {n} FAIL")
            biss += ok
            gesamt = len(PROBEN) + 1
        else:
            print("  (HEAD traegt den Fix schon – Altstand-Probe entfaellt)")
            gesamt = len(PROBEN)
        print(f"\n{biss}/{gesamt} Proben beissen")
        sys.exit(0 if biss == gesamt else 1)


if __name__ == "__main__":
    main()
