#!/usr/bin/env python3
"""Gegenprobe zu test_excel_klapp_ui.js: beisst der Waechter, wenn die Ausnahme fuer
Bedienelemente in der Kopfzeile der Excel-Karten wegfaellt?

Verfaelscht wird eine KOPIE von frontend/js/excel_portal.js (Umlenkung ueber
EXCEL_PORTAL_JS), nie die Repo-Datei. Die Kopie liegt in der Ablage im Home und
wird nach jeder Probe geloescht; ``gegen_ablage`` raeumt die leere Ablage am Ende ab.
Ein Biss ist Exit 1 MIT Bilanzzeile und FAIL > 0 – Exit 2 oder ein Absturz zaehlen nicht.
Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from gegen_ablage import abraeumen_bei_ende  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MODUL = REPO / "frontend/js/excel_portal.js"
WAECHTER = ["node", str(REPO / "tests/test_excel_klapp_ui.js")]
ABLAGE = Path.home() / ".gegen-excel-klapp"
abraeumen_bei_ende(ABLAGE)

PROBEN = [
    ("Tastatur ohne Ausnahme fuer Bedienelemente",
     "                if (imBedienelement(ev)) { return; }\n                if (ev.key === 'Enter'",
     "                if (ev.key === 'Enter'"),
    ("Klick ohne Ausnahme fuer Bedienelemente",
     "                if (imBedienelement(ev)) { return; }\n                klappUmschalten(karte);",
     "                klappUmschalten(karte);"),
    ("Eingabefeld fehlt in der Ausnahme",
     "var BEDIENELEMENTE = 'button, input, label, a, select, textarea';",
     "var BEDIENELEMENTE = 'button, label, a, select, textarea';"),
    ("nur das Element selbst, nicht seine Kinder",
     "return !!(z && z.closest && z.closest(BEDIENELEMENTE));",
     "return !!(z && z.matches && z.matches(BEDIENELEMENTE));"),
]


def lauf(umg=None):
    r = subprocess.run(WAECHTER, capture_output=True, text=True, cwd=str(REPO), timeout=120,
                       env=dict(os.environ, **(umg or {})))
    aus = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    m = re.search(r"Ergebnis: (\d+) OK, (\d+) FAIL", aus)
    return r.returncode, (int(m.group(2)) if m else -1), aus


def main():
    rc, f, aus = lauf()
    if rc != 0 or f != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc}, FAIL={f})\n{aus[-600:]}")
        return 2
    print("Basislauf gruen.")
    text = MODUL.read_text(encoding="utf-8")
    ABLAGE.mkdir(mode=0o700, exist_ok=True)
    kopie = ABLAGE / "excel_portal.js"
    beissen = 0
    try:
        for name, alt, neu in PROBEN:
            if text.count(alt) != 1:
                print(f"  ???  {name}: Anker {text.count(alt)}x gefunden")
                continue
            kopie.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                rc, f, _ = lauf({"EXCEL_PORTAL_JS": str(kopie)})
            finally:
                kopie.unlink(missing_ok=True)
            if rc == 1 and f > 0:
                beissen += 1
                print(f"  BISS {name}: {f} FAIL")
            elif rc == 0:
                print(f"  ZAHN {name}: 0 FAIL – beisst NICHT")
            else:
                print(f"  ABBR {name}: rc={rc} ohne gueltige Bilanz – kein Biss")
    finally:
        kopie.unlink(missing_ok=True)
    print(f"\n{beissen}/{len(PROBEN)} Proben beissen (sabotiert wurde nur die Kopie)")
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
