#!/usr/bin/env python3
"""Gegenprobe: beisst test_mail_antworten.py?

Kopiert backend/ in ein Wegwerf-Verzeichnis, sabotiert je Probe GENAU EINE
Stelle in der KOPIE und laesst den Waechter mit GEGEN_ANTWORTEN_ROOT gegen
diese Kopie laufen. Der Arbeitsbaum wird nie angefasst.

Exit 0 = alle Proben wie erwartet, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
WAECHTER = HIER / "test_mail_antworten.py"

MA = "backend/mail_accounts.py"
MR = "backend/mail_runner.py"
MS = "backend/mail_schutz.py"
MAIN = "backend/main.py"

# (Name, Datei, alt, neu, erwarteter Exit)
PROBEN = [
    ("erste Antwort wird doch Standard", MA,
     '    eintrag = {"id": _stil_id(), "name": nm, "text": txt, "standard": bool(standard)}\n',
     '    eintrag = {"id": _stil_id(), "name": nm, "text": txt, "standard": True}\n', 1),
    ("Name nicht mehr eindeutig", MA,
     '    if any(e["name"].lower() == nm.lower() and e["id"] != eigene_id for e in liste):\n'
     '        raise MailFehler("Es gibt bereits eine Antwort',
     '    if False:\n        raise MailFehler("Es gibt bereits eine Antwort', 1),
    ("Deckel weg", MA,
     '    if len(liste) >= MAX_ANTWORTEN:\n        raise MailFehler("Es sind hoechstens %d Antworten',
     '    if False:\n        raise MailFehler("Es sind hoechstens %d Antworten', 1),
    ("zwei Standards moeglich", MA,
     '    if "standard" in felder:\n        if felder.get("standard"):\n            for a in liste:\n'
     '                a["standard"] = (a["id"] == e["id"])\n',
     '    if "standard" in felder:\n        if felder.get("standard"):\n            e["standard"] = True\n'
     '            for a in []:\n                pass\n', 1),
    ("Schutzpruefung beim Anlegen weg", MA,
     '    _schutz_pruefen(user, "antwort", txt)\n', '', 1),
    ("Schutzpruefung ohne Injektion fuer Antworten", MS,
     '    if art in ("regel", "stil", "antwort"):', '    if art in ("regel", "stil"):', 1),
    ("Standard wirkt still ohne Wahl", MA,
     '    if not wahl:\n        return leer\n    for e in antworten(user):',
     '    if not wahl:\n        wahl = ([e["id"] for e in antworten(user) if e["standard"]] or [""])[0]\n'
     '    for e in antworten(user):', 1),
    ("geloeschte Kennung ohne Hinweis", MA,
     '    return dict(leer, hinweis="Die gewaehlte häufige Antwort gibt es nicht mehr',
     '    return dict(leer, hinweis="" and "Die gewaehlte häufige Antwort gibt es nicht mehr', 1),
    ("Abschnitt fehlt im Auftrag", MR,
     '        + _vorbereitet_abschnitt(vorbereitet, nonce)\n', '', 1),
    ("Abschnitt nach dem Wunsch", MR,
     '        + _vorbereitet_abschnitt(vorbereitet, nonce)\n'
     '        + "\\n\\n===== [%s] WUNSCH DES POSTFACH-INHABERS =====\\n" % nonce\n'
     '        + ((hinweis or "").strip() or\n'
     '           "Antworte sachlich und freundlich auf die Nachricht.")\n',
     '        + "\\n\\n===== [%s] WUNSCH DES POSTFACH-INHABERS =====\\n" % nonce\n'
     '        + ((hinweis or "").strip() or\n'
     '           "Antworte sachlich und freundlich auf die Nachricht.")\n'
     '        + _vorbereitet_abschnitt(vorbereitet, nonce)\n', 1),
    ("Abschnitt ohne Echtheitskennung", MR,
     '    return ("\\n\\n===== [%s] VORBEREITETE ANTWORT DES POSTFACH-INHABERS =====\\n" % nonce\n',
     '    return ("\\n\\n===== VORBEREITETE ANTWORT DES POSTFACH-INHABERS =====\\n"\n', 1),
    ("Rueckmeldung ohne Namen", MR,
     '        "antwort": vorbereitet.get("name") or "",\n', '        "antwort": "",\n', 1),
    ("Kontoinfo ohne Antworten", MA,
     '        "antworten": _antworten_von(k),\n', '', 1),
    ("Vorschau reicht die Wahl nicht durch", MAIN,
     'postfach=str((body or {}).get("postfach") or ""), antwort_id=antwort_id)',
     'postfach=str((body or {}).get("postfach") or ""))', 1),
    ("DELETE ohne Anmeldeschranke", MAIN,
     'async def email_answers_del(antwort_id: str, user: str = Depends(require_email_access)):',
     'async def email_answers_del(antwort_id: str, user: str = ""):', 1),
    ("PUT nimmt jedes Feld", MAIN,
     '    erlaubt = {k: v for k, v in (body or {}).items() if k in ("name", "text", "standard")}\n'
     '    if not erlaubt:\n        return JSONResponse({"ok": False, "error": "Es wurde nichts zum Aendern "\n'
     '                                                   "uebergeben."}, status_code=400)\n'
     '    try:\n        liste = await asyncio.to_thread(mail_accounts.antwort_aendern',
     '    erlaubt = dict(body or {})\n'
     '    if not erlaubt:\n        return JSONResponse({"ok": False, "error": "Es wurde nichts zum Aendern "\n'
     '                                                   "uebergeben."}, status_code=400)\n'
     '    try:\n        liste = await asyncio.to_thread(mail_accounts.antwort_aendern', 1),
    ("Funktion umbenannt -> konnte nicht laufen", MA,
     "def antwort_fuer(user: str, antwort_id: str = \"\") -> dict:\n",
     "def antwort_waehlen(user: str, antwort_id: str = \"\") -> dict:\n", 2),
]


def lauf(wurzel: Path) -> int:
    return subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True,
                          cwd=str(wurzel),
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                                   GEGEN_ANTWORTEN_ROOT=str(wurzel)),
                          timeout=300).returncode


def main() -> int:
    dateien = {d for _, d, *_ in PROBEN}
    texte = {d: (ROOT / d).read_text(encoding="utf-8") for d in dateien}
    with tempfile.TemporaryDirectory(prefix="gegen_antworten_") as tmp:
        wurzel = Path(tmp)
        shutil.copytree(ROOT / "backend", wurzel / "backend",
                        ignore=shutil.ignore_patterns("__pycache__"))
        if lauf(wurzel) != 0:
            print("ABBRUCH: Basislauf nicht gruen")
            return 2
        print("Basislauf gruen.\n")
        treffer = 0
        for name, datei, alt, neu, erwartet in PROBEN:
            text = texte[datei]
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            ziel = wurzel / datei
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                rc = lauf(wurzel)
            finally:
                ziel.write_text(text, encoding="utf-8")
            treffer += rc == erwartet
            print("  %s %-50s Exit %d (erwartet %d)"
                  % ("OK  " if rc == erwartet else "ZAHN", name, rc, erwartet))
    print("\n%d/%d Proben wie erwartet" % (treffer, len(PROBEN)))
    return 0 if treffer == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
