"""Gegenprobe zu test_selbstaenderung_pruefung (Pentest F-03, 2026-12-03).

Dreht je EINE Zusage in einer Plattenkopie zurueck (fail-open, gekuerzte Pruefung,
Pfadschranken, Pruefvermerk) und erwartet FAILs MIT Bilanzzeile; stellt danach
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
SP = W / "backend/selbstaenderung_pruefung.py"
RF = W / "backend/tools/reflection.py"
EV = W / "skills/cognitive_evolution/engine.py"
EM = W / "skills/cognitive_evolution/main.py"
DATEIEN = [SP, RF, EV, EM]
TEST = "test_selbstaenderung_pruefung.py"
md5 = lambda p: hashlib.md5(p.read_bytes()).hexdigest()  # noqa: E731
vorher = {p: md5(p) for p in DATEIEN}
sich = {p: p.read_bytes() for p in DATEIEN}
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf():
    r = subprocess.run([sys.executable, str(W / "tests" / TEST)],
                       capture_output=True, text=True, env=env, timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None)


PROBEN = [
    # Mythos P20: update_report nur fuer Berichte
    ("update_report ohne Pfadpruefung", RF,
     "        rpath = _report_pfad(report_id)", "        rpath = REPORTS_DIR / report_id"),
    ("Berichtspfad aus dem Ordner", RF,
     "        if pfad.resolve().parent != REPORTS_DIR.resolve():", "        if False:"),
    ("Bericht ohne .md", RF, '    if not rid.endswith(".md"):', "    if False:"),
    ("unbekannter Status", RF, "        if new_status not in STATUSES:", "        if False:"),
    ("Modellfehler gibt frei", SP,
     'return False, f"Prüfung nicht verfügbar', 'return True, f"Prüfung nicht verfügbar'),
    ("Zeitdeckel gibt frei", SP,
     'return False, f"Prüfung nicht rechtzeitig', 'return True, f"Prüfung nicht rechtzeitig'),
    ("fehlendes approved gilt als ja", SP,
     'if u.get("approved") is True:', 'if u.get("approved", True):'),
    ("mehrere Urteile erlaubt", SP,
     "if len(urteile) != 1:", "if len(urteile) < 1:"),
    ("zu grosser Diff wird geprueft statt abgelehnt", SP,
     "if len(diff) > MAX_PRUEF_ZEICHEN:", "if False:"),
    ("Urteil in Liste zaehlt", SP,
     "        ganz = json.loads(text)\n    except ValueError:",
     "        raise ValueError\n    except ValueError:"),
    ("Fremdtext nicht entschaerft", SP,
     "gegenstand = fremdtext.entschaerfen(diff, _STRUKTURWORT)", "gegenstand = diff"),
    ("Pruefung sieht nur 2000 Zeichen (Altstand)", SP,
     'diff = "".join(teile)', 'diff = "".join(n[:2000] for _, _, n in aenderungen)'),
    ("reflection prueft nicht (fail-open)", RF,
     "    return await _sp.pruefen(\n",
     "    return True, 'x'\n    return await _sp.pruefen(\n"),
    ("Anweisungsname ohne Muster", RF,
     'if not _INSTRUKTION_NAME.fullmatch(file or ""):', "if False:"),
    ("Anweisung: Verweis aus dem Ordner", RF,
     "if pfad.resolve().parent != INSTRUCTIONS_DIR.resolve():", "if False:"),
    ("Code-Fix ausserhalb der Bereiche", RF,
     "if not rel or rel[0] not in _CODE_FIX_BEREICHE or any(",
     "if not rel or any("),
    ("Code-Fix im Broker", RF,
     "_CODE_FIX_GESPERRT = ((\"backend\", \"broker\"),)", "_CODE_FIX_GESPERRT = ()"),
    ("Evolution: Modellurteil ignoriert", EV,
     'validation["llm_approved"] = approved is True', 'validation["llm_approved"] = True'),
    ("Evolution: ungepruefter Vorschlag anwendbar", EV,
     'if status == "proposed" and not force:', "if False:"),
    ("Evolution: Abdruck nicht verglichen", EV,
     '(proposal.get("validation") or {}).get("abdruck") != _abdruck(proposal)):',
     "False):"),
    ("Evolution: Syntaxpruefung nicht moeglich = bestanden", EV,
     '            # Pruefung nicht moeglich = nicht bestanden (fail-closed)\n'
     '            validation["syntax_ok"] = False\n',
     '            # Pruefung nicht moeglich = nicht bestanden (fail-closed)\n'),
    ("reflection: Modellname am Modul statt am Objekt", RF,
     "    from backend.config import config\n    from backend.llm import provider_fuer_lauf\n",
     "    from backend import config\n    from backend.llm import provider_fuer_lauf\n"),
    ("Evolution: Modellname am Modul statt am Objekt", EV,
     "    from backend.config import config\n    from backend.llm import provider_fuer_lauf\n",
     "    from backend import config\n    from backend.llm import provider_fuer_lauf\n"),
    ("force aus Text", EM,
     'force       = kwargs.get("force") is True', 'force       = bool(kwargs.get("force", False))'),
]

rc_ende = 1
try:
    rc, f = lauf()
    if rc != 0 or f != 0:
        print(f"ABBRUCH: Basis {TEST} nicht gruen (rc={rc}, fail={f})")
        sys.exit(2)
    print("Basis gruen.")
    gut = 0
    for name, datei, a, n in PROBEN:
        txt = sich[datei].decode()
        if txt.count(a) != 1:
            print(f"  VERFEHLT {name}: Anker {txt.count(a)}x")
            continue
        datei.write_text(txt.replace(a, n, 1))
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
