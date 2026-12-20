#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_anonym_regeln_laufzeit.py (Befund Mythos 5.2, Q1)?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
(backend/anonym_regeln.py, backend/dlp.py, der Waechter) in einem
Wegwerf-Verzeichnis; der Waechter leitet seine Wurzel aus dem eigenen Pfad ab.

Je Probe GENAU EINE Ersetzung (Anker genau einmal, sonst "???"). Die meisten
Proben stellen die ALTE, quadratische Form eines Musters wieder her. Erwartet
wird Exit 1 mit Bilanzzeile – ein Absturz zaehlt nicht als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
REGELN = "backend/anonym_regeln.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Schluessel wieder als BEGIN…+?…END im Muster", REGELN,
     '_GEHEIM_PRAEFIX = re.compile(\n    r"\\bAKIA',
     '_GEHEIM_PRAEFIX = re.compile(\n'
     '    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\\s\\S]+?-----END [A-Z ]*PRIVATE KEY-----"\n'
     '    r"|\\bAKIA'),
    ("JWT wieder mit \\b statt Rueckschau", REGELN,
     'r"|(?<![\\w\\-])eyJ[A-Za-z0-9_\\-]{8,}', 'r"|\\beyJ[A-Za-z0-9_\\-]{8,}'),
    ("BIC wieder \\s*[:=]?\\s*", REGELN,
     '(?:[\\s\\-]?code)?\\s*(?:[:=]\\s*)?(?P<w>', '(?:[\\s\\-]?code)?\\s*[:=]?\\s*(?P<w>'),
    ("Ausweis wieder \\s*[:=]?\\s*", REGELN,
     '(?:nr|nummer|no))?\\.?\\s*(?:[:=]\\s*)?"', '(?:nr|nummer|no))?\\.?\\s*[:=]?\\s*"'),
    ("Geburtsdatum wieder \\s*[:=]?\\s*", REGELN,
     'r"\\s*(?:[:=]\\s*)?(?P<w>" + _DATUM', 'r"\\s*[:=]?\\s*(?P<w>" + _DATUM'),
    ("Anrede wieder \\s*:?\\s+", REGELN,
     'Mr\\.|Mrs\\.|Ms\\.)(?:\\s*:)?\\s+"', 'Mr\\.|Mrs\\.|Ms\\.)\\s*:?\\s+"'),
    ("Schluesselbloecke werden nicht gesucht", REGELN,
     "        for a, e in schluesselbloecke(text):\n", "        for a, e in []:\n"),
    ("ohne END nur die Anfangszeile (Rumpf bleibt)", REGELN,
     "                ende = _SCHLUESSEL_RUMPF.match(text, m.end()).end()\n", "                ende = m.end()\n"),
    ("Ende beliebig weit hinten", REGELN,
     "enden[k][0] - m.end() <= SCHLUESSEL_MAX:", "True:"),
    ("Ende je Anfang neu gesucht (quadratisch)", REGELN,
     "            k = bisect.bisect_left(starts, m.end())\n"
     "            if k < len(enden) and enden[k][0] - m.end() <= SCHLUESSEL_MAX:\n"
     "                ende = enden[k][1]\n",
     "            e2 = _SCHLUESSEL_ENDE.search(text, m.end())\n"
     "            if e2 and e2.start() - m.end() <= SCHLUESSEL_MAX:\n"
     "                ende = e2.end()\n"),
    ("JWT-Rueckschau zu streng", REGELN,
     'r"|(?<![\\w\\-])eyJ', 'r"|(?<![\\w\\-=(])eyJ'),
    ("Rueckschau der Anrede verschluckt den Doppelpunkt", REGELN,
     'Mr\\.|Mrs\\.|Ms\\.)(?:\\s*:)?\\s+"', 'Mr\\.|Mrs\\.|Ms\\.)\\s+"'),
    # Befund 8/9 (2026-12-20)
    ("Mindestlaenge groesser als das kuerzeste Muster", REGELN,
     '        return max(0, min(breiten + [len("|") + len("---") + 3, len("-----BEGIN ")]))\n',
     "        return 12\n"),
    ("Mindestlaenge im dlp zu gross", "backend/dlp.py",
     '_MIN_TEXT = min(MIN_LAENGE, FORM_MIN, getattr(_regeln, "GEHEIMNIS_MIN_LAENGE", 0))\n',
     "_MIN_TEXT = 7\n"),
    ("Geheimnis-Muster fehlt in _GEHEIM_RX", REGELN,
     "_GEHEIM_RX = (_GEHEIM_PRAEFIX, _GEHEIM_SCHLUESSEL,", "_GEHEIM_RX = (_GEHEIM_PRAEFIX,"),
    ("Ziffern-Ausnahme fuer jedes Stichwort", REGELN,
     "text[m.start():m.start() + len(_ZAHL_ALS_MENGE)].lower() == _ZAHL_ALS_MENGE\n            and ", ""),
]

KOPIEREN = ["backend/__init__.py", "backend/anonym_regeln.py", "backend/dlp.py",
            "tests/test_anonym_regeln_laufzeit.py"]


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q, z = ROOT / rel, ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.exists():
            shutil.copy2(q, z)
        else:
            z.write_text("", encoding="utf-8")


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / "tests" / "test_anonym_regeln_laufzeit.py")], capture_output=True,
                       text=True, env=env, cwd=str(wurzel))
    return r.returncode, "Ergebnis:" in r.stdout, r.stdout.count("  FAIL ")


def main() -> int:
    fehlt = sorted({p[1] for p in PROBEN if not (ROOT / p[1]).is_file()})
    if fehlt:
        print("ABBRUCH: Dateien der Proben fehlen: %s" % fehlt)
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_anonym_laufzeit_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        rc, bilanz, fails = lauf(basis)
        if rc != 0 or not bilanz:
            print("ABBRUCH: Basislauf nicht gruen (rc=%s, Bilanz=%s, FAIL=%d)" % (rc, bilanz, fails))
            return 2
        print("Basislauf gruen", flush=True)

        def probe(i: int, name: str, datei: str, alt: str, neu: str) -> str:
            w = Path(tmp) / ("p%02d" % i)
            kopie_anlegen(w)
            ziel = w / datei
            text = ziel.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                return "  ??? %-50s Anker %dx" % (name, text.count(alt))
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, bilanz, fails = lauf(w)
            shutil.rmtree(w, ignore_errors=True)
            ok = rc == 1 and bilanz and fails > 0
            return "  %s %-50s rc=%s FAIL=%d%s" % ("BISS " if ok else "ZAHN?", name, rc, fails,
                                                  "" if bilanz else " (ohne Bilanz)")

        # Parallel (Vorgabe 4): der Waechter misst Wachstum statt Zeit und ist
        # lastfest – gleichzeitige Proben sind damit selbst eine Lastprobe.
        # Ausgabe in Probenreihenfolge.
        parallel = max(1, int(os.environ.get("GEGEN_ANONYM_PARALLEL", "4") or 1))
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            zukunft = [pool.submit(probe, i, *p) for i, p in enumerate(PROBEN, 1)]
            gebissen = 0
            for z in zukunft:
                zeile = z.result()
                gebissen += zeile.startswith("  BISS")
                print(zeile, flush=True)
        print("ERGEBNIS: %d/%d Proben beissen" % (gebissen, len(PROBEN)))
        return 0 if gebissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
