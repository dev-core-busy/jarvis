#!/usr/bin/env python3
"""Gegenproben zu P9 (Befund Mythos 5.2, 2026-12-07): Umgehungen der Haertung
"unsichtbarer Text" (``backend/mail_sichtbar.py``, HTML-Teil in ``mail_client``
und Gmail).

Je Probe wird GENAU EINE Stelle sabotiert; gezaehlt wird am Exit-Code UND an der
Bilanz von ``tests/test_mail_sichtbar.py``. Exit 2 ist "konnte nicht laufen",
kein Biss. Gearbeitet wird auf einer KOPIE des Baums – im Arbeitsbaum wird nichts
angefasst (dort arbeiten andere parallel). Den GANZEN Stand vor P9 zurueckzulegen
taugt hier nicht als Probe: dann scheitert schon die Positivkontrolle der
Rechenwege (Exit 2) – gemessen wird das im Bericht zu P9 einzeln.

    venv/bin/python tests/gegen_mail_sichtbar.py [Teil eines Probennamens …]
"""
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

W = Path(__file__).resolve().parent.parent
S, C, GM = "backend/mail_sichtbar.py", "backend/mail_client.py", "backend/tools/google_gmail.py"
T = "test_mail_sichtbar.py"
HEAD = object()     # Ersatz: die ganze Datei aus git HEAD

PROBEN = [
    ("calc wird nicht gerechnet", S, '    if "(" in w:\n        r = _rechnen(w, em, voll, "px")\n        return r[0] if r else None\n',
     '    if "(" in w:\n        return None\n'),
    ("unberechenbare Schrift gilt als sichtbar", S, "    if g is None and _unberechenbar(w):\n", "    if False:\n"),
    ("unberechenbare Deckkraft gilt als voll", S, "        return 0.0 if _unberechenbar(w) else 1.0\n", "        return 1.0\n"),
    ("nur rgb/hsl als Farbfunktion", S, "        f = _funktion_farbe(m.group(1), teile)\n",
     '        f = _funktion_farbe(m.group(1), teile) if m.group(1) in ("rgb", "rgba", "hsl", "hsla") else None\n'),
    ("unbekannte Textfarbe behaelt die alte", S, "                z.farbe = _UNKLAR\n", "                pass\n"),
    ("unbekannter Hintergrund wird uebergangen", S, "            z.grund = _UNKLAR\n            return\n", "            continue\n"),
    ("UNKLAR zaehlt nicht", S, "        if self.farbe is _UNKLAR or self.grund is _UNKLAR:\n            return False\n",
     "        if self.farbe is _UNKLAR or self.grund is _UNKLAR:\n            return True\n"),
    ("Attributfarbe nur als Name", S, '        return _alt_farbe(str(wert or ""))\n',
     '        return _NAMEN.get(str(wert or "").strip().lower())\n'),
    ("var() wird nicht eingesetzt", S, '        if "var(" in w.lower():\n            w = _einsetzen(', '        if False:\n            w = _einsetzen('),
    ("var() ohne Wert gilt als leer", S, '            w = "unklar()" if w is _UNGUELTIG else', '            w = "" if w is _UNGUELTIG else'),
    ("eigene Eigenschaften klein geschrieben", S, "        if not eigene:\n            n = n.lower()\n", "        n = n.lower()\n"),
    ("transform ignoriert", S, '    if s("transform"):\n        _transform(z, s("transform"), em)\n', ""),
    ("Massstab ignoriert", S, "        if self.massstab < 1 and self.schrift * self.massstab < SCHRIFT_MIN_PX",
     "        if False and self.schrift * self.massstab < SCHRIFT_MIN_PX"),
    ("Verschiebung ignoriert", S, "        if px <= WEIT_WEG_PX or (ist_x and px >= WEIT_RECHTS_PX):\n            return True\n", ""),
    ("unbekannte transform-Funktion erlaubt", S,
     "        elif name == \"perspective\":\n            continue\n        else:\n            z.weg = True\n            return\n",
     "        else:\n            continue\n"),
    ("matrix ohne Massstab", S, "            z.massstab *= _min_streckung(a, b, c, d)\n", ""),
    ("scale/translate/rotate/zoom ignoriert", S, "    _einzel_transform(z, stil, em)\n    return z\n", "    return z\n"),
    ("right/bottom nach aussen ignoriert", S,
     "            if px is not None and px >= WEIT_RECHTS_PX:\n                z.weg = True\n", ""),
    ("linker Rand der Kurzform ignoriert", S, "                  (links_rand, True)]", '                  ("", True)]'),
    ("unberechenbare Lage gilt als sichtbar", S, "            if _unberechenbar(w):\n                z.weg = True\n            continue\n",
     "            continue\n"),
    ("unberechenbare Abschneidehoehe gilt als sichtbar", S, " or (px is None and _unberechenbar(s(name)))", ""),
    ("filter blur ignoriert", S, "            if px is None or px >= UNSCHARF_PX:\n", "            if False:\n"),
    ("unbekannter filter erlaubt", S,
     '        elif name in ("grayscale", "sepia", "saturate", "hue-rotate", "invert", "drop-shadow"):\n            continue\n        else:\n            z.weg = True\n            return\n',
     "        else:\n            continue\n"),
    ("rp/meter/progress sichtbar", S, '          "rp", "meter", "progress"}', "          }"),
    ("SVG/MathML-Beschreibungen sichtbar", S,
     '        if t in _STUMM or (t in _STUMM_FREMD and (self.offen.get("svg") or self.offen.get("math"))):\n',
     "        if t in _STUMM:\n"),
    ("desc auch ausserhalb von SVG stumm", S,
     '        if t in _STUMM or (t in _STUMM_FREMD and (self.offen.get("svg") or self.offen.get("math"))):\n',
     "        if t in _STUMM or t in _STUMM_FREMD:\n"),
    ("rp ohne Ende-Tag schluckt den Rest", S, '        if self.stumm == "rp" and t in ("rt", "rp"):\n', "        if False:\n"),
    ("rp vor </ruby> schluckt den Rest", S, '        if self.stumm == "rp" and t == "ruby":\n', "        if False:\n"),
    ("IMAP nimmt den ersten HTML-Teil", C, '                elif typ == "text/html":\n',
     '                elif typ == "text/html" and not html:\n'),
    ("Gmail nimmt den ersten HTML-Teil", GM, '(art == "text/html" or not funde[art])', "(not funde[art])"),
]

if sys.argv[1:]:
    PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
    if not PROBEN:
        print("ABBRUCH: keine Probe mit diesem Namen")
        sys.exit(2)

tmp = Path(tempfile.mkdtemp(prefix="jarvis_gegen_mail_sichtbar_"))
BAUM = tmp / "baum"
UMG = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf():
    r = subprocess.run([sys.executable, str(BAUM / "tests" / T)], capture_output=True, text=True,
                       timeout=600, env=UMG, cwd=BAUM)
    m = re.findall(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, int(m[-1][1]) if m else -1


try:
    for ordner in ("backend", "skills", "tests", "vorgaben"):
        if (W / ordner).is_dir():
            shutil.copytree(W / ordner, BAUM / ordner, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
    (BAUM / "data").mkdir()
    if (W / "venv").exists():
        (BAUM / "venv").symlink_to(W / "venv")
    rc, f = lauf()
    if rc or f:
        print(f"ABBRUCH: Basis nicht gruen: {T} rc={rc} fails={f}")
        sys.exit(2)
    print("Basis gruen.\n")
    gut = 0
    for name, datei, alt, neu in PROBEN:
        p = BAUM / datei
        orig = p.read_text(encoding="utf-8")
        if alt is HEAD:
            r = subprocess.run(["git", "-C", str(W), "show", "HEAD:" + datei], capture_output=True, text=True)
            if r.returncode or not r.stdout or r.stdout == orig:
                print(f"  ANKER HEAD  {name} (rc={r.returncode}, gleich={r.stdout == orig})")
                continue
            sabotiert = r.stdout
        elif orig.count(alt) != 1:
            print(f"  ANKER {orig.count(alt)}x  {name}")
            continue
        else:
            sabotiert = orig.replace(alt, neu)
        p.write_text(sabotiert, encoding="utf-8")
        try:
            rc, f = lauf()
        except subprocess.TimeoutExpired:
            rc, f = 124, -1
        finally:
            p.write_text(orig, encoding="utf-8")
        beisst = rc == 1 and f > 0
        gut += beisst
        print(f"  {'beisst' if beisst else 'STUMM '} {f:>3} FAIL rc={rc}  {name}", flush=True)
    print(f"\n{gut}/{len(PROBEN)} Proben beissen")
    sys.exit(0 if gut == len(PROBEN) else 1)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
