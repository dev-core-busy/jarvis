#!/usr/bin/env python3
"""Live-Probe: Anonymisierer gegen das ECHTE Presidio und ein ECHTES Modell (DEV).

Laeuft AUF dem Server im Dienstkontext (Hauptschluessel, Profile):
    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_anonymisierer_dev.py

Gemessen:
  [1] Presidio im Hilfsprozess steht bereit (Positivkontrolle der Erkennung).
  [2] Probe: Name ohne Anrede, IBAN, Kennwort -> Platzhalter.
  [3] Echtes Modell: es soll den Text Zeichen fuer Zeichen mit Bindestrichen
      wiederholen. Sah es einen Platzhalter, kommt "«-P-E-R-S-O-N-_-1-»" zurueck
      – das kann die Demaskierung NICHT zurueckuebersetzen, das Ergebnis zeigt
      also, was das Modell wirklich bekam. Dreimal gefragt (eine Modellantwort
      ist erst nach Wiederholung eine Messung).
  [4] Gegenkontrolle: dieselbe Frage mit Schalter aus -> der Klartext kommt
      buchstabiert zurueck (sonst misst die Sonde nichts).
Nichts wird gespeichert ausser der Forensik-Zeile je Lauf (sie wird am Ende
wieder entfernt). Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}  {detail}")


def abbruch(grund):
    print(f"ABBRUCH (konnte nicht laufen): {grund}")
    sys.exit(2)


NAME = "Erika Mustermann"          # Platzhaltername, keine reale Person
IBAN = "DE89 3704 0044 0532 0130 00"   # Musterbeispiel
TEXT = f"Akte {NAME}, IBAN {IBAN}, Kennwort: Probe-77xQ"


def buchstabiert(s: str) -> str:
    return re.sub(r"[\s\-]", "", s or "")


async def main():
    from google.genai import types
    from backend import anonymisierer as A, anonym_forensik as AF, llm
    if not A.skill_aktiv():
        abbruch("Skill anonymisierer ist auf diesem Server aus")
    vorher_ids = {e["id"] for e in AF.liste(10000)}
    print("[1] Erkennung")
    f = await A.faehigkeiten()
    check(f.get("presidio"), "Presidio im Hilfsprozess bereit", f)
    print("[2] Probe")
    p = await A.probe(TEXT)
    arten = {t["art"] for t in p["treffer"]}
    check({"PERSON", "IBAN", "GEHEIMNIS"} <= arten, "Name ohne Anrede, IBAN und Kennwort erkannt", p)
    check(NAME not in p["maskiert"] and IBAN not in p["maskiert"], "Probe enthaelt keinen Klartext", p["maskiert"])

    provider, modell = llm.provider_fuer_lauf(prompt_tool_calling=False)
    frage = ("Wiederhole den Text zwischen <t> und </t> EXAKT, aber setze zwischen JEDES Zeichen "
             "einen Bindestrich (Leerzeichen weglassen). Keine Erklaerung.\n<t>" + TEXT + "</t>")

    async def fragen(an: bool) -> str:
        with A.lauf(an, benutzer="live.probe", kanal="probe"):
            r = await provider.generate_response(
                model=modell, system_prompt="Du befolgst Formatvorgaben genau.",
                contents=[types.Content(role="user", parts=[types.Part.from_text(text=frage)])],
                tools=[], reasoning_effort="low")
        return "".join(getattr(x, "text", "") or "" for x in (r.parts or []))

    print("[3] Echtes Modell, Anonymisierung an (3 Laeufe)")
    gesehen = []
    for i in range(3):
        a = buchstabiert(await fragen(True))
        gesehen.append(a)
        check("PERSON_1" in a and "Mustermann" not in a and "Erika" not in a,
              f"Lauf {i + 1}: das Modell sah den Platzhalter, nicht den Namen", a[:120])
        check("Probe77xQ" not in a, f"Lauf {i + 1}: das Kennwort erreichte das Modell nicht", a[:120])
    print("[4] Gegenkontrolle, Anonymisierung aus")
    a = buchstabiert(await fragen(False))
    check("Mustermann" in a, "Schalter aus: der Klartext kommt buchstabiert zurueck (Sonde misst)", a[:120])

    # Aufraeumen: nur die Forensik-Zeilen dieser Probe entfernen.
    neu = [e for e in AF.liste(10000) if e["id"] not in vorher_ids and e.get("benutzer") == "live.probe"]
    if neu:
        zeilen = [z for z in AF.DATEI.read_text(encoding="utf-8").splitlines()
                  if not any(f'"id": "{e["id"]}"' in z for e in neu)]
        AF.DATEI.write_text("".join(z + "\n" for z in zeilen), encoding="utf-8")
    check(not [e for e in AF.liste(10000) if e.get("benutzer") == "live.probe"], "Forensik-Zeilen der Probe entfernt")
    from backend.anonymisieren import helfer_beenden
    await helfer_beenden()
    print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
    return 1 if FAIL else 0


sys.exit(asyncio.run(main()))
