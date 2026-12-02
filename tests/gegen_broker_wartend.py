#!/usr/bin/env python3
"""Gegenprobe zu test_broker_wartend.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/broker_client.py bzw. main.py
(JARVIS_BC_PRUEFLING / JARVIS_MAIN_PRUEFLING). Die Repo-Dateien werden nie angefasst.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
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

REPO = Path(__file__).resolve().parent.parent
BC = REPO / "backend" / "broker_client.py"
MAIN = REPO / "backend" / "main.py"
WAECHTER = REPO / "tests" / "test_broker_wartend.py"

VERFAELSCHUNGEN = [
    (MAIN, "Haken versucht es wieder nur einmal", 'await broker_client.call_wartend("mount_share", {', 'await broker_client.call("mount_share", {'),
    (MAIN, "Haken wartet je Freigabe erneut", '                          f"({source} und folgende nicht eingehaengt)", flush=True)\n                    break\n',
     '                          f"({source} und folgende nicht eingehaengt)", flush=True)\n                    continue\n'),
    (BC, "wartet gar nicht", 'if res.get("decision") != "unreachable" or time.monotonic() >= ende:', 'if True:'),
    (BC, "wiederholt jede Ablehnung", 'if res.get("decision") != "unreachable" or time.monotonic() >= ende:',
     'if res.get("ok") or time.monotonic() >= ende:'),
    (BC, "wiederholt auch Abbrueche mitten im Auftrag", 'if res.get("decision") != "unreachable" or',
     'if res.get("decision") not in ("unreachable", "error") or'),
    (BC, "wartet endlos", 'or time.monotonic() >= ende:', 'or False:'),
    (BC, "Socket ohne Lauscher gilt als Fehler", '(FileNotFoundError, ConnectionRefusedError, PermissionError)', '(FileNotFoundError, PermissionError)'),
    (BC, "Socket ohne Rechte gilt als Fehler", '(FileNotFoundError, ConnectionRefusedError, PermissionError)', '(FileNotFoundError, ConnectionRefusedError)'),
]


def lauf(**extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra)
    try:
        p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=60, env=env)
    except subprocess.TimeoutExpired:
        return "haengt", ""
    return p.returncode, p.stdout


def main():
    rc, aus = lauf()
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.")
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for datei, name, alt, neu in VERFAELSCHUNGEN:
            text = datei.read_text()
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf(**{"JARVIS_BC_PRUEFLING" if datei == BC else "JARVIS_MAIN_PRUEFLING": str(kopie)})
            # "haengt" gilt nur bei der Probe, deren Aussage genau das ist
            gut = (rc == 1 and "ERGEBNIS" in aus) or (rc == "haengt" and name == "wartet endlos")
            nicht += not gut
            print(f"  {'✓' if gut else '✗'} {name}: {'erkannt' if gut else 'NICHT erkannt'} (rc={rc}, {aus.count('  FAIL ')} FAIL)")
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
