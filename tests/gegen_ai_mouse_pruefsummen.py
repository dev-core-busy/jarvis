#!/usr/bin/env python3
"""Gegenprobe zu tests/test_ai_mouse_pruefsummen.py: beisst der Waechter?

Jede Probe sabotiert eine KOPIE von deploy/ai_mouse_build.sh; der Waechter faehrt
sie ueber JARVIS_TEST_BAUSKRIPT. Die Repo-Datei wird nie angefasst.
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
WAECHTER = REPO / "tests" / "test_ai_mouse_pruefsummen.py"

# (Name, alt, neu)
PROBEN = [
    ("SDK-Summe wird nicht verglichen", '[ "$(sha512sum "$archiv" | cut -d\' \' -f1)" != "$SDK_SUMME" ]', "false"),
    ("SDK ohne hinterlegte Summe erlaubt", '|| [ "${#SDK_SUMME}" -ne 128 ]; then', '&& false; then'),
    ("jedes vorhandene SDK genuegt", '[ "$("$1" --version 2>/dev/null)" = "$SDK_SOLL" ]', "true"),
    ("neues SDK ungeprobt eingewechselt", 'elif ! sdk_passt "$ablage/sdk/dotnet"; then', "elif false; then"),
    ("altes SDK geht vor dem Ersatz verloren", '    archiv="$ablage/sdk.tar.gz"\n', '    archiv="$ablage/sdk.tar.gz"; rm -rf "$DOTNET_EIGEN"\n'),
    ("fremdes XDG_RUNTIME_DIR bleibt", '[ ! -w "$XDG_RUNTIME_DIR" ]; then\n    unset XDG_RUNTIME_DIR', '[ ! -w "$XDG_RUNTIME_DIR" ]; then\n    :'),
    ("gesperrtes vendor/ nicht erkannt", '[ -d "$WURZEL/vendor" ] && [ ! -w "$WURZEL/vendor" ]', "false"),
    ("verworfenes SDK bleibt liegen", '    rm -rf "$ablage"\n    return 1\n}', "    return 1\n}"),
    ("Paketfehler haelt den Bau nicht auf", "if fehler:\n", "if False:\n"),
    ("Paket ohne Eintrag erlaubt", '        fehler.append("%s: keine Pruefsumme hinterlegt" % datei)', "        pass"),
    ("Summe der Pakete wird nicht verglichen", "if hashlib.sha256(p.read_bytes()).hexdigest() != soll[datei]:", "if False:"),
    ("Laufzeitpakete werden uebergangen", 'for x in rahmen.get("downloadDependencies", []):', "for x in []:"),
    ("Bibliotheken werden uebergangen", 'for n, x in d["libraries"].items()', "for n, x in ()"),
    ("leere Paketliste gilt als geprueft", "if not brauch:", "if False:"),
    ("verworfenes Paket bleibt im Zwischenspeicher", "shutil.rmtree(p.parent, ignore_errors=True)", "pass"),
]


def waechter(skript):
    env = dict(os.environ, JARVIS_TEST_BAUSKRIPT=str(skript), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, str(WAECHTER)], env=env, capture_output=True, text=True, timeout=300)
    return p.returncode, sum(1 for z in p.stdout.splitlines() if z.startswith("  FAIL"))


def main():
    original = SKRIPT.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="gegen_aimouse_pruefsummen_"))
    stumm = 0
    try:
        kopie = tmp / "bau.sh"
        kopie.write_text(original, encoding="utf-8")
        if waechter(kopie)[0] != 0:
            print("ABBRUCH: kein gruener Basislauf")
            return 2
        for name, alt, neu in PROBEN:
            if original.count(alt) != 1:
                print("ABBRUCH: Anker nicht genau einmal da: %s (%d)" % (name, original.count(alt)))
                return 2
            kopie.write_text(original.replace(alt, neu), encoding="utf-8")
            rc, f = waechter(kopie)
            biss = rc == 1 and f > 0
            stumm += not biss
            print("  %s %s (Exit %d, %d FAIL)" % ("beisst" if biss else "STUMM ", name, rc, f))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ERGEBNIS: %d/%d beissen" % (len(PROBEN) - stumm, len(PROBEN)))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
