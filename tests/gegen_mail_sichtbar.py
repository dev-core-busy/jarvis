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
    ("unberechenbare Abschneidehoehe gilt als sichtbar", S,
     "            if px is None and _unberechenbar(s(name)):\n                z.weg = True\n", ""),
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
    # Q8 (2026-12-14): welcher MIME-Teil der Rumpf ist – eine Regel fuer IMAP und Gmail.
    ("alternative nimmt die erste Fassung", S, "        for t in reversed(k):\n", "        for t in k:\n"),
    ("mixed nimmt den letzten Teil", S, "    for t in k:\n        h, x = darstellung(", "    for t in reversed(k):\n        h, x = darstellung("),
    ("Anhaenge zaehlen als Rumpf", S, "    if teil is None or tiefe > 20 or anhang(teil):\n", "    if teil is None or tiefe > 20:\n"),
    ("in angehaengte Nachricht absteigen", S, '    if not a.startswith("multipart/"):\n        return None, None\n',
     '    if not a.startswith(("multipart/", "message/")):\n        return None, None\n'),
    ("IMAP ohne Content-Disposition", C, ' or x.get_content_disposition() == "attachment")', ")"),
    ("Gmail ohne Content-Disposition", GM, ' or _kopf(x, "content-disposition").strip().lower()\n        .startswith("attachment"))', ")"),
    # Q7: Ausnahme -> ungepruefter Text; float() nach [\d.]+
    ("Ausnahme gibt den Text ungeprueft weiter", S,
     '        return _zurueck("Pruefung gescheitert (%s: %s)" % (type(f).__name__, f))\n',
     "        e.text, e.ungeprueft = roh, True\n"),
    ("Gewicht per [\\d.]+ erkannt", S, '        if re.fullmatch(r"\\d+(?:\\.\\d+)?", t) and float(t):\n            continue\n        if _schrift(t, 16.0)',
     '        if re.fullmatch(r"[\\d.]+", t) and float(t or 0):\n            continue\n        if _schrift(t, 16.0)'),
    # Q9: ungueltige Angaben
    # Seit R4 zwei Schranken fuer "darf diese Angabe ein Versteck aufheben":
    # ``_gueltig`` (wie der Browser verwerfen – haelt Fehlalarme klein) und
    # ``_streng`` (enge Positivliste). Die Proben treffen deshalb BEIDE.
    ("ungueltige Angaben gelten", S, [("        if not gekuerzt and not _gueltig(n, w):\n            continue\n", ""),
                                      ("        sicher = not gekuerzt and _streng(n, w)\n", "        sicher = True\n")], None),
    ("display ohne Pruefung", S, [("        return 0 < len(t) <= 3 and all(x in _DISPLAY for x in t)\n", "        return True\n"),
                                  ("        return _display_streng(w)\n", "        return True\n")], None),
    ("Farbe ohne Pruefung", S, [('        return w == "currentcolor" or farbe(w) is not None\n    if n == "background":',
                                 '        return True\n    if n == "background":'),
                                ('        return _farbe_streng(w)\n    if n == "background":',
                                 '        return True\n    if n == "background":')], None),
    ("background ohne Pruefung", S, [("        return _grund_gueltig(w)\n", "        return True\n"),
                                     ("        return _grund_streng(w)\n", "        return True\n")], None),
    ("font-Kurzform ohne Pruefung", S, [("        return _schrift_kurz_gueltig(w)\n", "        return True\n"),
                                        ("        return _schrift_streng(w)\n", "        return True\n")], None),
    ("Systemfarben fehlen", S, '"buttonface f0f0f0|buttontext 000000|', '"x_buttonface f0f0f0|x_buttontext 000000|'),
    ("font nicht als font-size abgelegt", S, '            if g is not None:\n                n, w = "font-size", g\n', ""),
    ("Funktionswert in display sichtbar", S,
     ' \\\n            or any(_unberechenbar(s(n)) for n in ("display", "mso-hide", "content-visibility")):', ":"),
    # Q9: ungewisse Geltung
    ("ungewisse Regeln gelten immer", S, '                if ungewiss and ("r", folge) not in an:\n', "                if False:\n"),
    ("ungewisse Regeln gelten nie", S, '            if ungewiss:\n                teile.append(("r", folge))\n', ""),
    ("Pseudoklasse gilt als sicher", S, "                self.ungewiss = True\n", ""),
    ("Geschwister gelten als sicher", S, 'any(g.ungewiss or v in ("+", "~") for v, g in glieder)', "any(g.ungewiss for v, g in glieder)"),
    ("@supports gilt als sicher", S, "                # die Kaskade ein (R4: eine ``!important``-Angabe in einer Ebene\n                # schlaegt die ohne Ebene).\n                ungewiss = True\n",
     "                # die Kaskade ein (R4: eine ``!important``-Angabe in einer Ebene\n                # schlaegt die ohne Ebene).\n"),
    ("unbekannte @media-Bedingung gilt als erfuellt", S, "    return True if _MEDIEN_JA.match(b) else None\n", "    return True\n"),
    # Q9: Verschachtelung, Ausschneiden, logische Eigenschaften, SVG
    ("verschachtelter Block nicht erkannt", S, '        elif c == "{" and not tiefe:\n', '        elif False:\n'),
    ("verschachtelte Regeln nicht abgelegt", S, "        for kopf, innen in _rumpf_zerlegen(rumpf)[1]:\n", "        for kopf, innen in []:\n"),
    ("logische Eigenschaften ignoriert", S, "        n = _LOGISCH.get(n, n)\n        if not gekuerzt", "        if n in _LOGISCH:\n            continue\n        if not gekuerzt"),
    ("Kurzform inset ignoriert", S, "            raus += [(x, v, wichtig, sicher) for x, v in zip(ziele, st)]\n", ""),
    ("clip:rect nur im alten Muster", S, "    return hoehe < schwelle or breite < schwelle\n", "    return False\n"),
    ("clip-path nur inset/circle", S, '    m = re.fullmatch(r"inset\\((.*)\\)(?:\\s+[a-z-]+)?", w)\n    if not m:\n        return True\n',
     '    m = re.fullmatch(r"inset\\((.*)\\)(?:\\s+[a-z-]+)?", w)\n    if not m:\n        return False\n'),
    ("Masken ignoriert", S, '        # Eine Maske kann jeden Teil ausblenden; ob sie Text stehen laesst,\n        # rechnet das Modul nicht nach (Q9).\n        z.weg = True\n',
     "        pass\n"),
    ("Abschneidehoehe fest 1 px", S, "        if self.kappe < max(1.01, self.schrift * min(1.0, self.massstab) * 0.5):\n",
     "        if self.kappe < 1.01:\n"),
    ("clip:rect-Schwelle fest 1 px", S, "    schwelle = max(1.01, em * 0.5)\n", "    schwelle = 1.01\n"),
    ("SVG-Text sichtbar", S, ' or self.offen.get("svg"):\n', ":\n"),
    # R4 (2026-12-21): Positivliste, Kombinationen, Vererbung, Listen, @media, @layer, Ueberlauf
    ("Positivliste nimmt alles an", S, "        sicher = not gekuerzt and _streng(n, w)\n", "        sicher = not gekuerzt\n"),
    ("strenge Zahl erlaubt 1.", S, '_ZAHL_STRENG = r"[+-]?(?:\\d+(?:\\.\\d+)?', '_ZAHL_STRENG = r"[+-]?(?:\\d+(?:\\.\\d*)?'),
    ("strenge Laenge ohne Einheit", S, "        return float(m.group(1)) == 0\n    return m.group(2) in _BEKANNT\n",
     "        return True\n    return m.group(2) in _BEKANNT\n"),
    ("unbekannte Einheit: null zaehlt nicht", S, '    return 0.0 if z == 0 and re.fullmatch(r"[a-z]+", e or "") else None\n', "    return None\n"),
    ("unbekannte Einheit gilt als berechenbar", S, '    return "(" in wert or _unbekannte_einheit(wert)\n', '    return "(" in wert\n'),
    ("Fenster-Einheiten fehlen", S, "_BEKANNT = set(_EINHEIT) | set(_FENSTER_EINHEIT)", "_BEKANNT = set(_EINHEIT)"),
    ("Kombinationen nur einzeln", S, "        n = len(teile)\n        if n <= KOMBI_MAX:\n",
     "        return [frozenset()] + [frozenset((t,)) for t in teile]\n        n = len(teile)\n        if n <= KOMBI_MAX:\n"),
    ("Zustaende nicht vererbt", S, "        for p in eltern:\n            for st in stile:\n", "        for p in eltern[:1]:\n            for st in stile:\n"),
    ("Text sichtbar, wenn EIN Zustand sichtbar", S, "not all(x.text_sichtbar() for x in z)", "not any(x.text_sichtbar() for x in z)"),
    ("Deckel der Zustaende kuerzt still", S, "        if weg is None:\n            weg = raus[0].kopie()\n            weg.weg = True\n", ""),
    ("kaputte Liste bleibt sicher", S, "            if any(_auswahl_kaputt(a) for a in auswahlen):\n                ungewiss = True\n", ""),
    ("unbekannte Pseudoklasse gilt", S, "                if name not in _PSEUDO_BEKANNT:\n                    self.kaputt = True\n", ""),
    ("leere Auswahl gilt", S, "    return glieder if glieder and not verb else None\n", "    return glieder\n"),
    ("@media locker gelesen", S, "        if not m:\n            trifft = None\n", "        if not m:\n            trifft = True\n"),
    ("@media mit Laenge ohne Einheit", S, "        if not _laenge_streng(w, False):\n            return None\n", ""),
    ("@layer ohne Rang", S, "                (1, r[0], -r[1]) if r[4] else (0, r[0], r[1])) if wichtig", "                (0, r[0], r[1])) if wichtig"),
    ("maskierter Doppelpunkt trennt", S, "        d = _doppelpunkt(t)\n", "        t = _entkommen(t)\n        d = t.find(\":\")\n"),
    ("Regelueberlauf gibt Text mit Vermerk", S, '            return _zurueck("zu viele Stilregeln (mehr als %d)" % REGELN_MAX)\n',
     "            e.ungeprueft = True\n"),
    ("Abschneidekasten nicht vererbt", S, "                z.kappe = min(z.kappe, px)\n", "                pass\n"),
    # 2026-12-18: Abschneiden der Sammelstelle als eigenes Merkmal
    ("Sammelstelle merkt volles Sammeln nicht", S,
     "        elif n:\n            self.verborgen_abgeschnitten = True\n", ""),
    ("geglaettete Ueberlaenge nicht gemerkt", S,
     " or len(geglaettet) > VERBORGEN_MAX\n", "\n"),
    ("Merkmal nicht an die Nachricht gereicht", C,
     " or e.verborgen_abgeschnitten)", ")"),
    ("roher Rumpf nicht an der Nachricht", C,
     '    n.roh_html, n.roh_text = str(html or ""), str(text or "")\n', ""),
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
        else:
            # Eine Probe kann mehrere Stellen in EINEM Zug treffen (zwei Schranken
            # fuer dieselbe Frage, R4) – jeder Anker genau einmal.
            paare = alt if isinstance(alt, list) else [(alt, neu)]
            sabotiert, kaputt = orig, ""
            for a, b in paare:
                if sabotiert.count(a) != 1:
                    kaputt = f"{sabotiert.count(a)}x"
                    break
                sabotiert = sabotiert.replace(a, b)
            if kaputt:
                print(f"  ANKER {kaputt}  {name}")
                continue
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
