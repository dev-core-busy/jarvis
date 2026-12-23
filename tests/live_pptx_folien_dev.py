#!/usr/bin/env python3
"""Live-Probe auf DEV: benutzt das ECHTE Modell Tabelle, Diagramm und
Gegenueberstellung von office_create_powerpoint – oder zeichnet es weiter
matplotlib-Bilder und Aufzaehlungen?

Der Auftrag nennt KEIN Feld beim Namen; gemessen wird die erzeugte Datei. Ein
Lauf ist keine Messung (temperature: auto), deshalb mehrere gleichzeitig.

Aufruf auf DEV (als root):
  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_pptx_folien_dev.py [Laeufe]
Exit 2 = keine Datei entstanden, nichts gemessen. Die erzeugten Dateien werden
am Ende entfernt (nur die eigenen, erkannt am Namen im Auftrag).
"""

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KENNUNG = "folienprobe"

AUFTRAG = (
    "Erstelle eine PowerPoint-Präsentation mit dem Dateinamen '{name}' für ein Projekttreffen. "
    "Inhalt: 1. Kostenübersicht: Variante A 10.000 € und 3 Monate, Variante B 20.000 € und "
    "5 Monate, Variante C 28.500 € und 8 Monate. 2. Entwicklung der Vorgänge: Q1 120, Q2 135, "
    "Q3 150, Q4 168. 3. Gegenüberstellung heute (Papier, 5 Tage Durchlaufzeit, 3 Medienbrüche) "
    "und künftig (digital, 1 Tag, keine Medienbrüche). 4. Nächste Schritte: Freigabe einholen, "
    "Testbetrieb starten, Schulung planen.")


async def main() -> int:
    from pptx import Presentation
    from backend.agent import JarvisAgent

    laeufe = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    docs = ROOT / "data" / "documents"
    start = time.time()
    tor = asyncio.Semaphore(3)            # Obergrenze gleichzeitiger Auftraege je Benutzer

    async def lauf(i):
        async with tor:
            return await JarvisAgent().run_task_headless(AUFTRAG.format(name=f"{KENNUNG}{i}"))

    antworten = await asyncio.gather(*[lauf(i) for i in range(laeufe)], return_exceptions=True)
    print(f"{laeufe} Laeufe in {time.time() - start:.0f} s")
    fehler = leer = 0
    dateien = []
    for i in range(laeufe):
        neu = sorted((p for p in docs.glob(f"*__{KENNUNG}{i}*.pptx") if p.stat().st_mtime >= start - 1),
                     key=lambda p: p.stat().st_mtime)
        dateien += neu
        if not neu:
            leer += 1
            print(f"  Lauf {i}: KEINE Datei – {str(antworten[i])[:200]!r}")
            continue
        prs = Presentation(str(neu[-1]))
        formen = [sh for s in prs.slides for sh in s.shapes]
        ist = {"Tabelle": any(getattr(sh, "has_table", False) and sh.has_table for sh in formen),
               "Diagramm": any(getattr(sh, "has_chart", False) and sh.has_chart for sh in formen),
               "Vergleich": any(s.slide_layout.name in ("Vergleich", "Zwei Inhalte") for s in prs.slides)
               or sum(getattr(sh, "has_table", False) and sh.has_table for sh in formen) > 1}
        fehler += not all(ist.values())
        print(f"  Lauf {i}: {len(prs.slides)} Folien, {len(neu)} Fassung(en), {ist}")
    if "--behalten" not in sys.argv:
        for p in dateien:
            p.unlink(missing_ok=True)
    if leer == laeufe:
        print("ABBRUCH: keine Datei entstanden")
        return 2
    print(f"Ergebnis: {laeufe - fehler - leer}/{laeufe} Laeufe mit allen drei Elementen")
    return 1 if fehler or leer else 0


sys.exit(asyncio.run(main()))
