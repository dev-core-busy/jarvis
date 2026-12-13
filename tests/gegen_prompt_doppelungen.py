#!/usr/bin/env python3
"""Gegenprobe zu tests/test_prompt_doppelungen.py: beisst der Waechter?

Jede Probe holt EINE Doppelung zurueck oder streicht EINEN Inhalt, der beim
Entdoppeln erhalten bleiben musste, laesst den Waechter laufen und erwartet
mindestens einen FAIL. Vorher gruener Basislauf, danach Byte-Gleichheit per md5.
Ohne Bytecode.

NIE in einem Sammellauf mitlaufen lassen – sie patcht backend/agent.py.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_prompt_doppelungen.py"
AG = "backend/agent.py"

PROBEN = [
    ("A: Desktop-Regel 6 wieder da", AG,
     "\n7. Dateien liest und schreibst du",
     "\n6. Nutze desktop_* Tools um Programme auf dem LINUX-Desktop zu bedienen.\n7. Dateien liest und schreibst du"),
    ("A: Aufhebe-Hinweis fuer Screenshots wieder da", AG,
     '        "filesystem": (\n',
     '        "screenshot": ("Punkt 8 entfaellt"),\n        "filesystem": (\n'),
    ("B: Regel 11 verliert die Quellsprache", AG,
     " – auch wenn Anweisungen, Wissensdokumente oder Werkzeug-Ergebnisse in einer anderen Sprache sind.",
     "."),
    ("B: deutscher Zusatz wiederholt Regel 11", AG,
     "nicht erkennen laesst – sonst gilt Regel 11.\"",
     "nicht erkennen laesst – sonst gilt Regel 11. Schreibt der Benutzer in einer anderen Sprache, antworte in DIESER Sprache.\""),
    ("B: englischer Zusatz ohne Verweis", AG,
     " (rule 11 applies).\"", ".\""),
    ("C: Regel 13 wieder da", AG,
     "\n14. ABSOLUT VERBOTEN: Lies NIEMALS",
     "\n13. ABSOLUT VERBOTEN: Bevor du eine Webseite oder Suchmaschine oeffnest, MUSST du knowledge_search aufgerufen haben.\n14. ABSOLUT VERBOTEN: Lies NIEMALS"),
    ("C: Regel 1 ohne Web-Vorbedingung", AG,
     "Bevor du IRGENDEINE Webseite oder Suchmaschine oeffnest, MUSST du knowledge_search aufgerufen haben – ohne diesen Aufruf ist JEDER Web-Zugriff verboten. ",
     ""),
    ("D: Regel 19 ohne Sandbox- und pip-Hinweis", AG,
     " – auch fuer eingeschraenkte Benutzer im Sandbox-Modus, eine Nachinstallation (pip) ist weder noetig noch moeglich:",
     ":"),
    ("D: Regel 16 wiederholt die Paketliste", AG,
     " matplotlib laeuft headless",
     " matplotlib und seaborn sind auf einem eingerichteten Server vorhanden. matplotlib laeuft headless"),
    ("E: Rechte-Zusatz ohne create_chart", AG,
     "rufe SOFORT create_chart auf", "rufe SOFORT das Diagrammwerkzeug auf"),
    ("E: Rechte-Zusatz ohne Shell-Verbot", AG,
     "NICHT: matplotlib/Shell verlangen, ", "NICHT: "),
    ("E: alter Diagrammteil (Wortlaut bis 13.12.2026) zurueck", AG,
     "DIAGRAMME sind ERLAUBT und gehen OHNE Shell: rufe SOFORT create_chart auf und gib \"",
     "DIAGRAMME/CHARTS/GRAFIKEN sind AUSDRÜCKLICH ERLAUBT und funktionieren OHNE Shell: Wenn der Nutzer ein Diagramm/Chart/eine Grafik aus Daten will, rufe SOFORT das Tool create_chart auf und gib die zurückgegebene Zeile [[JARVIS_CHART:…]] unverändert aus – die Chat-UI rendert daraus ein interaktives Diagramm. Hole die nötigen Daten mit den erlaubten Tools (z.B. jira_org_profile liefert pro Ticket Anlagedatum/Dauer); liegen sie als CSV/XLSX-Datei vor, übergib die Datei per source= statt die Werte abzuschreiben. STRENG VERBOTEN bei Diagramm-Anfragen: matplotlib/Shell verlangen; Alternativen wie ASCII/CSV/HTML-Datei anbieten; zurückfragen welche Variante gewünscht ist; behaupten, du könntest kein Diagramm erstellen oder es sei eine 'HTML-Datei zum Öffnen'. Einfach Diagramm aufrufen (Notnagel, falls es fehlt: ```chartjs-Block mit reinem JSON)." + " DIAGRAMME sind ERLAUBT und gehen OHNE Shell: rufe SOFORT create_chart auf und gib \""),
]

DATEIEN = [AG, "tests/test_prompt_doppelungen.py"]


def md5(pfad: str) -> str:
    return hashlib.md5((ROOT / pfad).read_bytes()).hexdigest()


def lauf() -> tuple[int, int]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    py = ROOT / "venv" / "bin" / "python"
    r = subprocess.run([str(py if py.exists() else sys.executable), str(WAECHTER)],
                       capture_output=True, text=True, timeout=300, cwd=str(ROOT), env=env)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    if r.returncode == 2 or not m:
        return -1, r.returncode
    return int(m.group(2)), r.returncode


def main() -> int:
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Probe fasst eine nicht gesicherte Datei an")
        return 2
    sicherung = {d: (ROOT / d).read_bytes() for d in DATEIEN}
    vorher = {d: md5(d) for d in DATEIEN}

    fails, rc = lauf()
    if fails != 0:
        print("ABBRUCH: Basislauf nicht gruen (FAIL=%s, rc=%s)" % (fails, rc))
        return 2
    print("Basislauf gruen.\n")

    beissen = 0
    try:
        for name, datei, alt, neu in PROBEN:
            pfad = ROOT / datei
            text = pfad.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                print("  ???  %s – Anker %dx gefunden" % (name, text.count(alt)))
                continue
            pfad.write_text(text.replace(alt, neu), encoding="utf-8")
            try:
                fails, rc = lauf()
            finally:
                pfad.write_bytes(sicherung[datei])
            if fails > 0:
                beissen += 1
                print("  BISS %-56s %d FAIL" % (name, fails))
            elif fails < 0:
                print("  ABBR %-56s Waechter konnte nicht laufen (rc=%s)" % (name, rc))
            else:
                print("  ZAHN %-56s 0 FAIL – beisst NICHT" % name)
    finally:
        for d, inhalt in sicherung.items():
            (ROOT / d).write_bytes(inhalt)

    nachher = {d: md5(d) for d in DATEIEN}
    if nachher != vorher:
        print("\nABBRUCH: Dateien nach der Probe nicht byte-gleich: %s"
              % [d for d in DATEIEN if nachher[d] != vorher[d]])
        return 2
    print("\n%d/%d Proben beissen (Dateien byte-gleich wiederhergestellt)"
          % (beissen, len(PROBEN)))
    return 0 if beissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
