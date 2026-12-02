#!/usr/bin/env python3
"""Gegenprobe zu tests/test_system_packages.py: Textschluessel des Paketberichts.

Anlass 2026-12-02: ein zusammengesetzter Schluessel (``'pkg.cve_hier_' + stufe``)
machte den Waechter rot, obwohl alle Texte da waren. Seitdem loest er ihn ueber
die Vorgabe-Tabelle auf. Hier wird belegt, dass er dabei nicht zahnlos wurde.

Dreht je EINE Zusage zurueck, erwartet FAILs mit Bilanzzeile und stellt danach
byte-gleich wieder her (md5).
Exit 0 = alle beissen, 1 = mindestens eine zahnlos, 2 = Basis nicht gruen.
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import hashlib, os, re, subprocess, sys  # noqa: E401,E402
from pathlib import Path  # noqa: E402

W = Path(__file__).resolve().parent.parent
TEST = W / "tests/test_system_packages.py"
SP = W / "frontend/js/syspackages.js"
I18N = W / "frontend/js/i18n.js"
DATEIEN = [SP, I18N]
md5 = lambda p: hashlib.md5(p.read_bytes()).hexdigest()  # noqa: E731
vorher = {p: md5(p) for p in DATEIEN}
sich = {p: p.read_bytes() for p in DATEIEN}
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf():
    r = subprocess.run([sys.executable, str(TEST)], capture_output=True, text=True, env=env, timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None)


# (Name, Datei, Muster, Ersatz, erwartete Trefferzahl). Ein Text faellt in DE UND
# EN weg – sonst bisse schon der Vergleich der beiden Sprachen.
PROBEN = [
    ("Text einer Stufe fehlt in DE und EN", I18N, r"(?m)^\s*'pkg\.cve_hier_ruht':.*\n", "", 2),
    ("Text eines festen Schluessels fehlt in DE und EN", I18N, r"(?m)^\s*'pkg\.cve_hier_weitere':.*\n", "", 2),
    ("neue Stufe in der Vorgabe-Tabelle ohne Text", SP,
     r"(?m)^(\s*)kernel: 'Hier:", r"\1neustufe: 'Hier: neu.',\n\1kernel: 'Hier:", 1),
    ("zusammengesetzter Schluessel ohne Vorgabe-Tabelle", SP,
     r"T\('pkg\.cve_hier_' \+ h\.stufe, HIER_VORGABE\[h\.stufe\]\)", "T('pkg.cve_hier_' + h.stufe, '')", 1),
]
assert {p[1] for p in PROBEN} <= set(DATEIEN), "Probe auf ungesicherte Datei"
rc_ende = 1
try:
    rc, f = lauf()
    if rc != 0 or f != 0:
        print(f"ABBRUCH: Basis nicht gruen (rc={rc}, fail={f})")
        sys.exit(2)
    print("Basis gruen.")
    gut = 0
    for name, datei, muster, ersatz, treffer in PROBEN:
        neu, n = re.subn(muster, ersatz, sich[datei].decode())
        if n != treffer:
            print(f"  VERFEHLT {name}: Anker {n}x statt {treffer}x")
            continue
        datei.write_text(neu)
        try:
            rc, f = lauf()
        finally:
            datei.write_bytes(sich[datei])
        biss = rc == 1 and (f or 0) > 0
        gut += biss
        print(f"  {'OK     ' if biss else 'ZAHNLOS'} {name}: rc={rc} FAIL={f}")
    print(f"{gut} von {len(PROBEN)} beissen.")
    rc_ende = 0 if gut == len(PROBEN) else 1
finally:
    for p in DATEIEN:
        p.write_bytes(sich[p])
    print("byte-gleich:", all(md5(p) == vorher[p] for p in DATEIEN))
sys.exit(rc_ende)
