"""Gegenprobe zu test_betroffenheit.py / test_cve_anzeige_ui.js (Betroffenheit HIER, 2026-12-02).

Dreht je EINE Zusage in einer Plattenkopie zurueck und erwartet FAILs MIT
Bilanzzeile; stellt danach byte-gleich wieder her (md5).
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
BT = W / "backend/betroffenheit.py"
CP = W / "backend/cve_pruefung.py"
SP = W / "frontend/js/syspackages.js"
DATEIEN = [BT, CP, SP]
md5 = lambda p: hashlib.md5(p.read_bytes()).hexdigest()  # noqa: E731
vorher = {p: md5(p) for p in DATEIEN}
sich = {p: p.read_bytes() for p in DATEIEN}
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
PY, JS = "test_betroffenheit.py", "test_cve_anzeige_ui.js"


def lauf(test):
    cmd = ["node", str(W / "tests" / test)] if test.endswith(".js") else [sys.executable, str(W / "tests" / test)]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None)


PROBEN = [
    ("Sprung in GROSSGESCHRIEBENE Kette wieder als unklar", BT,
     '                r["urteil"], r["ziel"] = ("goto" if a in ("-g", "--goto") else "jump"), ziel',
     '                r["unklar"] = True', PY),
    ("ct-Zustand ignoriert (bestehende Verbindungen lassen alles herein)", BT,
     'if r["ct"] is not None and "new" not in r["ct"]:', 'if False:', PY),
    ("unklar faellt auf die Politik durch (falsche Entwarnung)", BT,
     'if "unklar" in m:\n            return "unklar"', 'if False:\n            return "unklar"', PY),
    ("Absender-Beschraenkung ignoriert", BT,
     'return "teil" if r["teil"] else "ja"', 'return "ja"', PY),
    ("'(deleted)' bleibt am Pfad stehen", BT,
     'p = t[5].rstrip("\\n").removesuffix(" (deleted)")', 'p = t[5].rstrip("\\n")', PY),
    ("usrmerge-Pfad nicht aufgeloest", BT,
     'pfade.add(os.path.realpath(z))', 'pass', PY),
    ("verschlossenste statt offenste Stufe", BT,
     'stufe = min(je_stufe, key=lambda s: _STUFE_RANG[s])', 'stufe = max(je_stufe, key=lambda s: _STUFE_RANG[s])', PY),
    ("ohne Lage 'ruht' statt 'unbekannt'", BT,
     '    if not lage.get("ok"):\n        for b in befunde:\n            b["hier"] = {"stufe": "unbekannt"',
     '    if not lage.get("ok"):\n        for b in befunde:\n            b["hier"] = {"stufe": "ruht"', PY),
    ("Loopback gilt als 'alle'", BT,
     '    if a.is_loopback:\n        return "lokal"', '    if False:\n        return "lokal"', PY),
    ("[::] prueft nur IPv6", BT,
     'fam = ["ip6", "ip"] if s["v6"] and bereich == "alle" else', 'fam = ["ip6"] if s["v6"] and bereich == "alle" else', PY),
    ("Bibliothek im offenen Dienst schlaegt das eigene Programm", BT,
     '    idx = eigene or alle', '    idx = alle', PY),
    ("eigene Programme nicht erkannt (alles 'bibliothek')", BT,
     'eigene = {i for i in treffer if 0 <= i < len(progs) and progs[i].get("exe") in pfade}', 'eigene = set()', PY),
    ("Bibliothekssatz fehlt", SP,
     "        if (hierUeberBibliothek(h)) {", "        if (false) {", JS),
    ("pruefen ruft ergaenzen nicht", CP,
     'hier = betroffenheit.ergaenzen(befunde)', 'hier = {}', PY),
    ("Zeile fehlt in der Befundliste", SP,
     '                + hierZeile(b)\n', '', JS),
    ("Satz fuer 'unbekannt' fehlt", SP,
     "        unbekannt: 'Hier: nicht ermittelt", "        xunbekannt: 'Hier: nicht ermittelt", JS),
    ("EPSS bei 'laut Debian unwichtig' nicht gedaempft", SP,
     "function epssGedaempft(b) {\n        return !!b", "function epssGedaempft(b) {\n        return false && !!b", JS),
]
assert {p[1] for p in PROBEN} <= set(DATEIEN), "Probe auf ungesicherte Datei"
rc_ende = 1
try:
    for t in sorted({p[4] for p in PROBEN}):
        rc, f = lauf(t)
        if rc != 0 or f != 0:
            print(f"ABBRUCH: Basis {t} nicht gruen (rc={rc}, fail={f})")
            sys.exit(2)
    print("Basis gruen.")
    gut = 0
    for name, datei, a, n, t in PROBEN:
        txt = sich[datei].decode()
        if txt.count(a) != 1:
            print(f"  VERFEHLT {name}: Anker {txt.count(a)}x")
            continue
        datei.write_text(txt.replace(a, n, 1))
        try:
            rc, f = lauf(t)
        finally:
            datei.write_bytes(sich[datei])
        biss = rc == 1 and (f or 0) > 0
        gut += biss
        print(f"  {'OK     ' if biss else 'ZAHNLOS'} {name}: {t} rc={rc} FAIL={f}")
    print(f"{gut} von {len(PROBEN)} beissen.")
    rc_ende = 0 if gut == len(PROBEN) else 1
finally:
    for p in DATEIEN:
        p.write_bytes(sich[p])
    print("byte-gleich:", all(md5(p) == vorher[p] for p in DATEIEN))
sys.exit(rc_ende)
