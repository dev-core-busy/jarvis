#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_mail_runner_zurueckgehalten.py?

Befund 7 (2026-12-20): der Regel-Lauf hakte Mails ab, deren Text die
Sichtbarkeitspruefung zurueckgehalten hatte.

Sabotierte KOPIEN von backend/mail_runner.py in einem Wegwerf-Verzeichnis, uebergeben ueber
MAIL_RUNNER_PFAD – die echte Datei wird nie angefasst. Vorher ein gruener Basislauf; eine
Probe "beisst" nur mit Exit 1 UND mindestens einem FAIL (Exit 2 und Abstuerze
zaehlen nicht). Jede Probe darf mehrere Ersetzungen tragen (eine Zusage, die an
zwei Stellen haengt, wird in einem Zug sabotiert).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = [PY, str(HIER / "test_mail_runner_zurueckgehalten.py")]
QUELLE = ROOT / "backend/mail_runner.py"
VAR = "MAIL_RUNNER_PFAD"

# (Name, [(alt, neu), …])
PROBEN = [
    ("Lauf trotz zurueckgehaltenem Text", [
        ("        if _text_zurueckgehalten(n):\n", "        if False:\n")]),
    ("Zurueckgehalten zaehlt als Erfolg", [
        ("            ok, ergebnis = False, ZURUECKGEHALTEN_ERGEBNIS\n",
         "            ok, ergebnis = True, ZURUECKGEHALTEN_ERGEBNIS\n")]),
    ("jeder Hinweis gilt als zurueckgehalten", [
        ("    return bool(satz) and satz in hinweis\n", "    return True\n")]),
    ("Pruefung vor dem Nachladen (alte Reihenfolge)", [
        ("        await _rumpf_laden(n, konto)\n        if _text_zurueckgehalten(n):\n",
         "        if _text_zurueckgehalten(n):\n")]),
    ("Nachladen uebernimmt nur Text und Anhaenge", [
        ('        for feld in ("hinweis", "verborgen", "vollstaendig", "roh_html", "roh_text"):\n',
         "        for feld in ():\n")]),
    ("Rumpf wird nie nachgeladen", [
        ("    if (n.text or getattr(n, \"vollstaendig\", False)\n", "    if (True or getattr(n, \"vollstaendig\", False)\n")]),
    ("Satz fest getippt statt aus mail_sichtbar", [
        ("    satz = mail_sichtbar.hinweis(mail_sichtbar.Ergebnis(zurueckgehalten=True))\n",
         "    satz = \"Text zurueckgehalten\"\n")]),
]


def lauf(umgebung: dict) -> tuple:
    """Waechterlauf; Rueckgabe (Exit, FAIL-Zahl oder None, Ausgabe)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umgebung)
    r = subprocess.run(WAECHTER, cwd=str(ROOT), env=env, capture_output=True, text=True,
                       timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None), r.stdout + r.stderr


def main() -> int:
    code, fails, aus = lauf({})
    if code != 0 or fails != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (Exit {code}, FAIL {fails})")
        print(aus[-2000:])
        return 2
    print("Basislauf gruen.\n")
    text = QUELLE.read_text(encoding="utf-8")
    stumm = 0
    with tempfile.TemporaryDirectory(prefix="gegen_mail_runner_zurueck_") as tmp:
        for i, (name, ersetzungen) in enumerate(PROBEN, 1):
            neu_text, kaputt = text, ""
            for alt, neu in ersetzungen:
                n = neu_text.count(alt)
                if n != 1:
                    kaputt = f"Anker {n}x gefunden (erwartet 1): {alt[:60]!r}"
                    break
                neu_text = neu_text.replace(alt, neu)
            if kaputt:
                print(f"  ??     {i:2d} {name} – {kaputt}")
                stumm += 1
                continue
            ziel = Path(tmp) / f"probe{i}_{QUELLE.name}"
            ziel.write_text(neu_text, encoding="utf-8")
            code, fails, aus = lauf({VAR: str(ziel)})
            if code == 1 and fails:
                print(f"  BEISST {i:2d} {name} ({fails} FAIL)")
            else:
                stumm += 1
                print(f"  STUMM  {i:2d} {name} (Exit {code}, FAIL {fails})")
    print(f"\nErgebnis: {len(PROBEN) - stumm}/{len(PROBEN)} Proben beissen")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
