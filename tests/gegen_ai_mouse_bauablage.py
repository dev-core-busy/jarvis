#!/usr/bin/env python3
"""Gegenprobe zu tests/test_ai_mouse_bauablage.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von deploy/ai_mouse_build.sh in einem
Wegwerf-Verzeichnis; der Waechter faehrt sie ueber JARVIS_TEST_BAUSKRIPT. Die
Repo-Datei wird nie angefasst.

Erwartet je Probe: Waechter Exit 1 mit mindestens einer FAIL-Zeile. Exit 0 =
Probe beisst NICHT, Exit 2 = Waechter konnte nicht laufen (zaehlt nicht als
Biss). Vorab muss der Basislauf gegen die unveraenderte Kopie gruen sein.

Exit 0 = alle Proben beissen, 1 = mindestens eine stumm, 2 = konnte nicht laufen.
"""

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

REPO = Path(__file__).resolve().parent.parent
SKRIPT = REPO / "deploy" / "ai_mouse_build.sh"
WAECHTER = REPO / "tests" / "test_ai_mouse_bauablage.py"

# (Name, alt, neu, erwartete Trefferzahl von 'alt')
PROBEN = [
    ("Zwischenstaende wieder neben dem Projekt", '"$TMP/zwischen"', '"$PROJEKT_ORDNER"', 2),
    ("Zwischenstaende unter der Wurzel", '"$TMP/zwischen"', '"$WURZEL/ai-mouse/zwischen"', 2),
    ("Reste frueherer Baue bleiben liegen", 'rm -rf "$PROJEKT_ORDNER/obj" "$PROJEKT_ORDNER/bin"', ":", 1),
    ("nur obj/ wird geraeumt", 'rm -rf "$PROJEKT_ORDNER/obj" "$PROJEKT_ORDNER/bin"', 'rm -rf "$PROJEKT_ORDNER/obj"', 1),
    ("Arbeitsordner bleibt liegen", "trap 'rm -rf \"$TMP\"' EXIT", ":", 1),
    # Telemetrie (2026-12-06): Schalter fehlt bzw. nur als Vorgabe (geerbte 0 gewinnt)
    ("Telemetrie nicht abgeschaltet", "export DOTNET_CLI_TELEMETRY_OPTOUT=1\n", "\n", 1),
    ("Telemetrie nur als Vorgabe", "export DOTNET_CLI_TELEMETRY_OPTOUT=1\n",
     'export DOTNET_CLI_TELEMETRY_OPTOUT="${DOTNET_CLI_TELEMETRY_OPTOUT:-1}"\n', 1),
]


def waechter(skript):
    env = dict(os.environ, JARVIS_TEST_BAUSKRIPT=str(skript), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=300)
    fails = sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))
    return p.returncode, fails


def main():
    if not SKRIPT.is_file() or not WAECHTER.is_file():
        print("ABBRUCH: Skript oder Waechter fehlt")
        return 2
    original = SKRIPT.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="gegen_aimouse_bauablage_"))
    try:
        basis = tmp / "basis.sh"
        basis.write_text(original, encoding="utf-8")
        rc, f = waechter(basis)
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %d, %d FAIL) – keine Probe deutbar" % (rc, f))
            return 2
        print("Basislauf gruen")
        stumm = 0
        for name, alt, neu, n in PROBEN:
            treffer = original.count(alt)
            if treffer != n:
                print("  PROBE KAPUTT  %-42s Anker %d statt %d Treffer" % (name, treffer, n))
                stumm += 1
                continue
            kopie = tmp / "probe.sh"
            kopie.write_text(original.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(kopie)
            if rc == 1 and f > 0:
                print("  beisst        %-42s %d FAIL" % (name, f))
            else:
                print("  STUMM         %-42s Exit %d, %d FAIL" % (name, rc, f))
                stumm += 1
        print("ERGEBNIS: %d von %d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
        return 0 if stumm == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
