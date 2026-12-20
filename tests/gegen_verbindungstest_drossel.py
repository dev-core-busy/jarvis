#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_verbindungstest_drossel.py?

Befund 12 (2026-12-20): Formular-Verbindungstests (E-Mail, SAP, VEMAS) waren
ein Kennwort-Orakel ohne Drossel und ohne Spur.

Sabotierte KOPIEN von backend/main.py in einem Wegwerf-Verzeichnis, uebergeben ueber
VERBINDUNGSTEST_MAIN – die echte Datei wird nie angefasst. Vorher ein gruener Basislauf; eine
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
WAECHTER = [PY, str(HIER / "test_verbindungstest_drossel.py")]
QUELLE = ROOT / "backend/main.py"
VAR = "VERBINDUNGSTEST_MAIN"

# (Name, [(alt, neu), …])
PROBEN = [
    ("keine Drossel", [
        ("    if len(liste) >= grenze:\n        _formular_tests[wer] = liste\n",
         "    if False:\n        _formular_tests[wer] = liste\n")]),
    ("Admin-Grenze fuer alle", [
        ("    grenze = _FORMULAR_TEST_MAX_ADMIN if _is_admin_user(user) else _FORMULAR_TEST_MAX\n",
         "    grenze = _FORMULAR_TEST_MAX_ADMIN\n")]),
    ("Zaehler je Bereich", [
        ("    wer = _norm_login(user)\n    grenze = ", "    wer = _norm_login(user) + bereich\n    grenze = ")]),
    ("Zaehler ohne Normalisierung des Anmeldenamens", [
        ("    wer = _norm_login(user)\n    grenze = ", "    wer = user\n    grenze = ")]),
    ("Fenster laeuft nie ab", [
        ("if jetzt - z < _FORMULAR_TEST_FENSTER_S]", "if True]")]),
    ("kein Deckel", [
        ("    if len(_formular_tests) > _FORMULAR_TEST_DECKEL:\n", "    if False:\n")]),
    ("Fehlschlag ohne Spur", [
        ('    if ergebnis == "ok" and not fremd:\n', "    if not fremd:\n")]),
    ("fremdes Konto ohne Normalisierung", [
        ('    ziel = _norm_login(ziel_konto) if ziel_konto else ""\n', '    ziel = ziel_konto or ""\n')]),
    ("Kennwort im Ereignis", [
        ('    kennwort = bool(str((formular or {}).get("passwort") or "").strip())\n',
         '    kennwort = str((formular or {}).get("passwort") or "").strip()\n'),
        ("            kennwort_eingegeben=bool(kennwort), **details)\n",
         "            kennwort_eingegeben=kennwort, **details)\n")]),
    ("gedrosselter E-Mail-Test geht trotzdem hinaus", [
        ("            return gebremst\n\n    def _tun():\n", "            pass\n\n    def _tun():\n")]),
    ("gespeicherter Stand wird gedrosselt", [
        ("    if formular and abweichend:\n", "    if formular:\n")]),
    ("SAP ohne Drossel", [
        ('    if abweichend:\n        gebremst = _formular_test_bremse(request, user, "sap"',
         '    if False:\n        gebremst = _formular_test_bremse(request, user, "sap"')]),
    ("VEMAS-Fehlschlag ohne Spur", [
        ('        _formular_test_spur(request, user, "vemas", ziel, "fehlgeschlagen", kennwort,\n'
         '                            status=getattr(e, "status", 0))\n', "")]),
    ("SAP-Zielkonto immer username", [
        ('    feld = {"hana": "hana_user", "rfc": "rfc_user"}.get(ct, "username")\n',
         '    feld = "username"\n')]),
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
    with tempfile.TemporaryDirectory(prefix="gegen_verbindungstest_") as tmp:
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
