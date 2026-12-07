#!/usr/bin/env python3
"""Gegenprobe zum Datenschutz-Filter des Loesungsarchivs: beissen die Waechter?

Laeuft in einer WEGWERF-KOPIE von ``backend/`` und ``tests/`` – der Arbeitsbaum
wird nie sabotiert (Register: aus einem sabotierten Baum wurde schon deployt).
Jede Probe dreht EINE Zusage zurueck und laesst den zustaendigen Waechter laufen;
gezaehlt wird nur ein Exit 1 MIT Bilanz, ein Absturz ist kein Biss.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FI, LA = "backend/loesungsarchiv_filter.py", "backend/loesungsarchiv.py"
TF, TL = "tests/test_loesungsarchiv_filter.py", "tests/test_loesungsarchiv.py"

PROBEN = [
    ("Titel gilt als Name", FI, TF, "(?!(?:Dr|Prof|Dipl|Priv|Med)\\b)", ""),
    ("Platzhalternamen werden ersetzt", FI, TF, 'if eins in _KEIN_NAME or (zwei or "")', 'if (zwei or "")'),
    ("Mustermann hinter Vorname wird ersetzt", FI, TF, ' or (zwei or "").split(" ")[-1] in _PLATZHALTER', ""),
    ("jedes Nicht-Namenswort dahinter schuetzt den Namen", FI, TF, "in _PLATZHALTER:", "in _KEIN_NAME:"),
    ("zweites Wort geht immer verloren", FI, TF, 'if zwei and not (eins in _VORNAMEN or eins.endswith(".")):', "if False:"),
    ("Nachname allein zaehlt ueberall", FI, TF, 'rf"\\b({_VOR_PERSON}\\s+){f}\\b(?!-)"', 'rf"\\b((?:)){f}\\b(?!-)"'),
    ("Nachname hinter Bezugswort bleibt", FI, TF, "        n += a + b\n    return text, n\n\n\n# ── Einrichtungen",
     "        n += a\n        break\n    return text, n\n\n\n# ── Einrichtungen"),
    ("Sammelkonten gelten als Personen", FI, TF, "        if not (re.fullmatch(_NAME, vor) and re.fullmatch(_ZUSATZ + _NAME, nach)):\n            continue\n", ""),
    ("Einrichtungen ohne Ausnahmeliste", FI, TF, 'if m.group("name") in _KEIN_HAUS or', "if"),
    ("Einrichtungen werden nicht ersetzt", FI, TF, '    return zaehlen("einrichtung", _einrichtungen(s))', "    return s"),
    ("Funktionsadressen fallen weg", FI, TF, " or _FUNKTION.match(adr)", ""),
    ("systemd-Einheit gilt als Adresse", FI, TF, " or _KEINE_MAIL.search(adr)", ""),
    ("E-Mail bleibt stehen", FI, TF, '    s = zaehlen("mail", _mails(s))\n', ""),
    ("Telefon: nur noch Landesvorwahl", FI, TF, "    text, b = _TEL_WORT_RE.subn(lambda m: m.group(\"wort\") + TELEFON, text)\n", "    b = 0\n"),
    ("Telefon: jede lange Ziffernfolge", FI, TF, 'r"|01[567]\\d[ /-]?\\d{7,8})(?![\\w-])")', 'r"|0\\d{3,4}[ /-]\\d{4,})(?![\\w-])")'),
    ("IP: Versionsnummern gelten als Adressen", FI, TF, "if not _IP_PRIVAT.match(ip) and (not _IP_WORT", "if False and (not _IP_WORT"),
    ("IP: Netzbereiche werden ersetzt", FI, TF, ' or (ip.endswith(".0") and re.match(r"/\\d", text[m.end():m.end() + 2]))', ""),
    ("IP: oeffentliche DNS-Server werden ersetzt", FI, TF, "|8\\.8\\.|1\\.1\\.1\\.1$", "|1\\.1\\.1\\.1$"),
    ("Rollennamen gelten als Rechner", FI, TF, "    return bool(teile) and all(t in _ROLLE for t in teile)", "    return False"),
    ("halber UNC-Pfad bleibt", FI, TF, "    text = _UNC_HALB_RE.sub(unc, text)\n", ""),
    ("interner voller Name bleibt", FI, TF, "    return _FQDN_RE.sub(fqdn, text), n", "    return text, n"),
    ("PIN wieder ohne Wortgrenze", FI, TF, "|\\bPIN\\b)", "|(?i:pin))"),
    ("jedes Wort gilt als Kennwort", FI, TF, "        if not _sieht_geheim_aus(m.group(\"wert\")):\n", "        if False:\n"),
    ("Kennwort-Aufbau im Beispiel bleibt", FI, TF, "    return _KW_BEISPIEL_RE.sub(ersetzen, text), n", "    return text, n"),
    ("Beispiel zu etwas anderem gilt als Kennwort", FI, TF, "(?:(?!(?i:benutzer|datei|konfiguration|server|feld|pfad|meldung))[^.;\\n])", "(?:[^.;\\n])"),
    ("E-Mail vor Kennwort", FI, TF, '    s = zaehlen("kennwort", _kennwoerter(s))\n    s = zaehlen("mail", _mails(s))\n',
     '    s = zaehlen("mail", _mails(s))\n    s = zaehlen("kennwort", _kennwoerter(s))\n'),
    ("nur ein Durchgang", FI, TF, "DURCHGAENGE = 6", "DURCHGAENGE = 1"),
    ("Schlagworte bleiben", FI, TF, '    if isinstance(worte, list):\n        bleibt', "    if False:\n        bleibt"),
    ("Filter nach der Analyse nicht angeschlossen", LA, TL, "        if filter_.eintrag_saeubern(analyse, namen):", "        if False:"),
    ("Ticketnamen erreichen den Filter nicht", LA, TL, "filter_.eintrag_saeubern(analyse, namen)", "filter_.eintrag_saeubern(analyse)"),
    ("Kommentarschreiber fehlen in den Namen", LA, TL, '*(k.get("autor") for k in t.get("kommentare") or [])', ""),
    ("Schranke ohne Filter", LA, TL, "        if filter_.eintrag_saeubern(e):\n", "        if False:\n"),
    ("Schranke: Filter nach dem Pfad", LA, TL,
     '        if filter_.eintrag_saeubern(e):\n            erg["bereinigt"] += 1\n            _entwurf_schreiben(eid, e)\n        ziel = _zielpfad(st["gruppen"], e, eid)\n',
     '        ziel = _zielpfad(st["gruppen"], e, eid)\n        if filter_.eintrag_saeubern(e):\n            erg["bereinigt"] += 1\n            _entwurf_schreiben(eid, e)\n'),
    ("Schranke: Entwurf bleibt alt", LA, TL, '            erg["bereinigt"] += 1\n            _entwurf_schreiben(eid, e)\n', '            erg["bereinigt"] += 1\n'),
    ("Lauf verschweigt die Bereinigung", LA, TL, '    if sch["bereinigt"]:\n', "    if False:\n"),
    # P4 (2026-12-07): lineare Muster
    ("Mail: Beginn an jedem Wortanfang", FI, TF, r'_MAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@',
     r'_MAIL_RE = re.compile(r"\b[\w.+-]+@'),
    ("Kennwort-Vorsatz: Beginn an jedem Wortanfang", FI, TF, r"(?:(?<![\w-])[A-Za-zäöüÄÖÜ-]*(?i:passwort",
     r"(?:\b[A-Za-zäöüÄÖÜ-]*(?i:passwort"),
    ("Analysen fehlen in der Zahl", LA, TL, '    sch["bereinigt"] += zeiten.bereinigt\n', ""),
]


def lauf(baum: Path, test: str) -> tuple[int, int]:
    r = subprocess.run([sys.executable, str(baum / test)], cwd=baum, capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    m = re.search(r"Ergebnis: (\d+)/(\d+)", r.stdout)
    return r.returncode, (int(m.group(2)) - int(m.group(1)) if m else -1)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen-larchfilter-") as tmp:
        baum = Path(tmp)
        for d in ("backend", "tests", "deploy"):
            shutil.copytree(ROOT / d, baum / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        for t in (TF, TL):
            if lauf(baum, t) != (0, 0):
                print(f"Basislauf nicht gruen: {t} {lauf(baum, t)} – keine Probe deutbar.")
                return 2
        print("Basislauf gruen\n")
        stumm = []
        for name, datei, test, alt, neu in PROBEN:
            p = baum / datei
            text = p.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print(f"  ✗ Anker nicht eindeutig ({text.count(alt)}x): {name}")
                return 2
            p.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, fail = lauf(baum, test)
            p.write_text(text, encoding="utf-8")
            biss = rc == 1 and fail > 0
            print(f"  {'✓' if biss else '✗'} {name}: Exit {rc}, {fail} FAIL")
            if not biss:
                stumm.append(name)
    print(f"\nGegenprobe: {len(PROBEN) - len(stumm)}/{len(PROBEN)} beissen" + (f" – stumm: {stumm}" if stumm else ""))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
