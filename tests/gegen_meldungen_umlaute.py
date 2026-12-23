#!/usr/bin/env python3
"""Gegenprobe zu tests/test_meldungen_umlaute.py: beisst der Waechter?

Jede Probe dreht in einer KOPIE eine Meldung auf Umschrift zurueck oder verfaelscht den
Waechter; der Arbeitsbaum wird nur gelesen. Ein Absturz ohne Bilanz zaehlt nicht als Biss.

Exit 0 = alle Proben wie erwartet, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = "tests/test_meldungen_umlaute.py"
# (Name, Datei, alt, neu, erwarteter Exit-Code)
PROBEN = [
    ("raise in Umschrift", "backend/confluence_accounts.py", None,
     '\n\ndef _probe():\n    raise ValueError("Das Postfach ist ungueltig.")\n', 1),
    ("Meldungsfeld in Umschrift", "backend/main.py", None,
     '\n\ndef _probe():\n    return {"ok": False, "error": "Bitte zuerst waehlen."}\n', 1),
    ("zusammengesetzter Text in Umschrift", "backend/issues.py", None,
     '\n\ndef _probe(x):\n    raise ValueError(f"{x} ungueltig")\n', 1),
    ("hinweis= in Umschrift", "skills/email/main.py", None,
     '\n\ndef _probe(g):\n    g(hinweis="Der gewaehlte Stil fehlt.")\n', 1),
    ("Beschriftung eines Skills in Umschrift", "skills/vemas/skill.json",
     '"label": "SSL-Zertifikat prüfen"', '"label": "SSL-Zertifikat pruefen"', 1),
    ("ueberholte Ausnahme faellt auf", W, 'AUSNAHMEN = {',
     'AUSNAHMEN = {\n    "backend/issues.py": "Probe",', 1),
    ("Sonde blind fuer raise", W, "if isinstance(n, ast.Raise) and n.exc is not None:", "if False:", 2),
    ("Sonde haelt Kennungen fuer Meldungen", W, r"""(?<![\w'\"/=|.{\\-])""", "", 2),
    # Positivkontrollen: das darf NICHT anschlagen
    ("Journalzeile in Umschrift bleibt erlaubt", "backend/issues.py", None,
     '\n\ndef _probe():\n    print("wird geprueft, laeuft weiter")\n', 0),
    ("Feldname in Anfuehrung bleibt erlaubt", "backend/issues.py", None,
     '\n\ndef _probe():\n    raise ValueError("\'schluessel\' fehlt in der Anfrage")\n', 0),
]


def lauf(baum: Path):
    r = subprocess.run([sys.executable, "-B", str(baum / W)], capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


def probe(eintrag, vorlage: Path):
    name, datei, alt, neu, soll = eintrag
    with tempfile.TemporaryDirectory(prefix="gegen_umlaute_") as d:
        baum = Path(d) / "baum"
        shutil.copytree(vorlage, baum)
        p = baum / datei
        q = p.read_text(encoding="utf-8")
        if alt is not None and q.count(alt) != 1:
            return name, None, f"Anker {q.count(alt)}x"
        p.write_text(q + neu if alt is None else q.replace(alt, neu), encoding="utf-8")
        rc, aus = lauf(baum)
        bilanz = re.search(r"Ergebnis: \d+ OK, \d+ FAIL|ABBRUCH:", aus)
        return name, rc == soll and bool(bilanz), f"Exit {rc}, erwartet {soll}"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen_umlaute_v_") as d:
        vorlage = Path(d) / "v"
        for p in [*(ROOT / "backend").rglob("*.py"), *(ROOT / "skills").rglob("*.py"),
                  *(ROOT / "skills").glob("*/skill.json"), ROOT / W]:
            if "node_modules" in p.parts:
                continue
            z = vorlage / p.relative_to(ROOT)
            z.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, z)
        rc, aus = lauf(vorlage)
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen\n" + aus[-600:])
            return 2
        with ThreadPoolExecutor(3) as pool:
            erg = list(pool.map(lambda e: probe(e, vorlage), PROBEN))
    gut = 0
    for name, ok, info in erg:
        gut += bool(ok)
        print(f"  {'OK  ' if ok else 'ANKER' if ok is None else 'STUMM'} {name} ({info})")
    print(f"\n{gut}/{len(PROBEN)} Proben wie erwartet")
    return 2 if any(ok is None for _, ok, _ in erg) else int(gut != len(PROBEN))


if __name__ == "__main__":
    sys.exit(main())
