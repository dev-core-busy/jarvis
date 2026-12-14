#!/usr/bin/env python3
"""Gegenprobe zu tests/test_screenshot_shell.py: beisst der Waechter?

Jede Probe baut EINE Rueckentwicklung in eine KOPIE von backend/tools/screenshot.py
bzw. backend/tools/desktop.py (der Arbeitsbaum wird nicht angefasst) und laesst den
Waechter ueber JARVIS_PRUEFLING_SCREENSHOT / JARVIS_PRUEFLING_DESKTOP gegen sie
laufen; erwartet wird mindestens ein FAIL (Exit 1). Dazu je der Stand aus HEAD vor
dem Fix (Befund Mythos P14), solange HEAD ihn noch traegt. Vorher gruener
Basislauf gegen unveraenderte Kopien.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOT = ROOT / "backend" / "tools" / "screenshot.py"
DESK = ROOT / "backend" / "tools" / "desktop.py"
WAECHTER = ROOT / "tests" / "test_screenshot_shell.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Dateiname ungeprueft", "shot",
     "    if not _DATEINAME.fullmatch(name):\n        return None",
     "    if False:\n        return None"),
    ("Dateiname nur am Anfang geprueft (match statt fullmatch)", "shot",
     "    if not _DATEINAME.fullmatch(name):",
     "    if not _DATEINAME.match(name):"),
    ("Bereich nur am Anfang geprueft (match statt fullmatch)", "shot",
     "    m = _BEREICH.fullmatch(str(region or \"\"))",
     "    m = _BEREICH.match(str(region or \"\"))"),
    ("Bereich mit Breite/Hoehe 0", "shot",
     "    if w <= 0 or h <= 0:\n        return None",
     "    if False:\n        return None"),
    ("scrot wieder ueber die Shell", "shot",
     "            argv = [\"scrot\", \"--silent\", str(filepath)]",
     "            argv = [\"sh\", \"-c\", f\"scrot --silent {filepath}\"]"),
    ("xwd-Zwischendatei bleibt liegen", "shot",
     "                        tmp_xwd.unlink()",
     "                        tmp_xwd.exists()"),
    ("Zahlenbereich ungedeckelt", "desk",
     "    if abs(zahl) > 999_999 or (minimum is not None and zahl < minimum):",
     "    if minimum is not None and zahl < minimum:"),
    ("Fenster-ID ungeprueft", "desk",
     "    if not _FENSTER_ID.fullmatch(text):\n        raise _Ungueltig(",
     "    if False:\n        raise _Ungueltig("),
    ("fuehrendes '-' als Option erlaubt", "desk",
     "    if str(text).startswith(\"-\"):\n        raise _Ungueltig(",
     "    if False:\n        raise _Ungueltig("),
    ("Zwischenablage als Argument statt stdin", "desk",
     "                    [\"xclip\", \"-selection\", \"clipboard\"],\n"
     "                    [\"xsel\", \"--clipboard\", \"--input\"],\n"
     "                    eingabe=str(text))",
     "                    [\"xclip\", \"-selection\", \"clipboard\", str(text)],\n"
     "                    [\"xsel\", \"--clipboard\", \"--input\", str(text)])"),
    ("Ersatzweg-Hinweis entfaellt", "desk",
     "        return sonst or \"(OK)\"",
     "        return \"(OK)\""),
    ("scroll ungedeckelt", "desk",
     "                clicks = min(max(1, _zahl(amount, \"amount\")), _MAX_SCROLL)",
     "                clicks = max(1, _zahl(amount, \"amount\"))"),
    # Befund Mythos 5.2 Q12
    ("Tastennamen ungeprueft (Stand vor Q12)", "desk",
     "                tasten = [_taste(t) for t in str(actual_keys).split()]",
     "                tasten = [_kein_schalter(t, \"keys\") for t in str(actual_keys).split()]"),
    ("xdotool-Befehlsnamen als Taste erlaubt", "desk",
     "    if not _TASTE.fullmatch(wort) or wort.lower() in _XDOTOOL_BEFEHLE:",
     "    if not _TASTE.fullmatch(wort):"),
    ("Befehlsnamen nur in Kleinschreibung erkannt", "desk",
     "    if not _TASTE.fullmatch(wort) or wort.lower() in _XDOTOOL_BEFEHLE:",
     "    if not _TASTE.fullmatch(wort) or wort in _XDOTOOL_BEFEHLE:"),
    ("Tastenmuster nur am Anfang geprueft (match statt fullmatch)", "desk",
     "    if not _TASTE.fullmatch(wort) or",
     "    if not _TASTE.match(wort) or"),
]


def lauf(shot, desk):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               JARVIS_PRUEFLING_SCREENSHOT=str(shot), JARVIS_PRUEFLING_DESKTOP=str(desk))
    r = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True,
                       timeout=300, env=env)
    return r.returncode, r.stdout


def head(pfad):
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{pfad.relative_to(ROOT)}"],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def main():
    texte = {"shot": SHOT.read_text(encoding="utf-8"), "desk": DESK.read_text(encoding="utf-8")}
    beissen = gesamt = 0
    with tempfile.TemporaryDirectory(prefix="gegen_screenshot_shell_") as d:
        kopie = {"shot": Path(d) / "screenshot.py", "desk": Path(d) / "desktop.py"}

        def schreiben(shot_text, desk_text):
            kopie["shot"].write_text(shot_text, encoding="utf-8")
            kopie["desk"].write_text(desk_text, encoding="utf-8")

        schreiben(texte["shot"], texte["desk"])
        rc, aus = lauf(kopie["shot"], kopie["desk"])
        if rc != 0:
            print("ABBRUCH: Basislauf nicht gruen (rc=%d)\n%s" % (rc, aus[-800:]))
            return 2
        print("Basislauf gruen.\n")

        proben = []
        for name, datei, alt, neu in PROBEN:
            if texte[datei].count(alt) != 1:
                proben.append((name, None, None, "Anker %dx gefunden" % texte[datei].count(alt)))
                continue
            t = dict(texte)
            t[datei] = t[datei].replace(alt, neu, 1)
            proben.append((name, t["shot"], t["desk"], None))
        for datei, pfad in (("shot", SHOT), ("desk", DESK)):
            alt = head(pfad)
            if alt is None or "create_subprocess_shell" not in alt:
                continue  # HEAD traegt den Fix schon – Probe entfaellt
            t = dict(texte)
            t[datei] = alt
            proben.append((f"{pfad.name} aus HEAD (vor dem Fix)", t["shot"], t["desk"], None))

        for name, s, k, fehler in proben:
            gesamt += 1
            if fehler:
                print("  ???  %-56s %s" % (name, fehler))
                continue
            schreiben(s, k)
            rc, aus = lauf(kopie["shot"], kopie["desk"])
            fails = aus.count("  FAIL ")
            if rc == 1 and fails:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            else:
                print("  ---- %-56s beisst NICHT (rc=%d)" % (name, rc))
                print("       " + aus[-300:].replace("\n", "\n       "))
    print("\n%d/%d Proben beissen" % (beissen, gesamt))
    return 0 if gesamt and beissen == gesamt else 1


if __name__ == "__main__":
    sys.exit(main())
