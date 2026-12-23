#!/usr/bin/env python3
"""Gegenprobe zu test_verdeckt.py: jede Zusage einzeln verfaelscht (nur Kopien)."""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import pathlib
import subprocess
import sys
import tempfile

HIER = pathlib.Path(__file__).resolve().parent
QUELLE = (HIER.parent / "deploy/security/verdeckt.sh").read_text()
PROBEN = [
    ("Wert als Argument", '"$@" < <(printf \'%s\\n\' "$wert")', '"$@" "$wert" < <(printf \'%s\\n\' "$wert")'),
    ("Wert in der Umgebung", '"$@" < <(printf \'%s\\n\' "$wert")', 'W="$wert" "$@" < <(printf \'%s\\n\' "$wert")'),
    ("Umgebung auch mit --datei", '"${befehl[@]}" || rc=$?', 'W="$(cat "$ordner/geheimnis")" "${befehl[@]}" || rc=$?'),
    ("Datei bleibt liegen", "trap 'rm -rf -- \"$ordner\"' EXIT", ":"),
    ("Datei fuer andere lesbar", "umask 077", "umask 022"),
    ("Exit-Code verschluckt", 'exit "$rc"', "exit 0"),
    ("bash -x offen", "set +x ", "true "),
    ("leere Eingabe erlaubt", '[[ -n "$wert" ]] ||', "true ||"),
    ("Abbruch ignoriert", '|| { echo "FEHLER: keine Eingabe" >&2; exit 3; }', "|| wert=x"),
    ("{} nicht verlangt", '(( platz )) ||', "true ||"),
    ("Aufruf ungeprueft", '&& "$2" == "--" ]]', "]]"),
]


def lauf(text):
    with tempfile.TemporaryDirectory() as t:
        p = pathlib.Path(t) / "verdeckt.sh"
        p.write_text(text)
        r = subprocess.run([sys.executable, str(HIER / "test_verdeckt.py")], capture_output=True, text=True,
                           env={**os.environ, "VERDECKT_SKRIPT": str(p)}, timeout=120)
        return r.returncode, r.stdout.count("  FAIL")


rc, _ = lauf(QUELLE)
if rc:
    print("Basislauf nicht gruen – keine Gegenprobe deutbar")
    sys.exit(2)
biss = 0
for name, alt, neu in PROBEN:
    if QUELLE.count(alt) != 1:
        print(f"  ANKER {name}: {QUELLE.count(alt)}x")
        continue
    rc, n = lauf(QUELLE.replace(alt, neu))
    gut = rc == 1 and n > 0          # Exit 2 (nicht gelaufen) ist KEIN Biss
    biss += gut
    print("  beisst " if gut else "  STUMM  ", name, f"rc={rc} FAIL={n}")
print(f"\n{biss}/{len(PROBEN)}")
sys.exit(0 if biss == len(PROBEN) else 1)
