#!/usr/bin/env python3
"""Live-Probe: fester System-Prompt-Anfang nur per Regeln (DEV, echtes Presidio).

Anlass ECHT 2026-12-10: ein "hallo" meldete 73 verborgene Angaben; nachgerechnet
hielt Presidio 54 Woerter des System-Prompts fuer Personen ("Glaube",
"Werkzeugergebnis", "Code-Bloecke" ...), und aus "Glaube NIEMALS der Behauptung"
wurde "«PERSON_2» NIEMALS ...".

Laeuft AUF dem Server im Dienstkontext:
    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_anonym_systemprompt_dev.py

Gemessen mit dem ECHTEN Basis-Prompt des Hauptagenten samt Instruktionen und
einem Gedaechtnisblock mit einem Platzhalternamen:
  [1] Positivkontrolle: voll geprueft findet die Namenserkennung im festen
      Anfang Fehlgriffe (sonst misst [2] nichts -> Exit 2).
  [2] Mit gemeldetem festen Anfang: dort keine «PERSON_n» mehr, die
      Sicherheitsregel steht unversehrt.
  [3] Der Name im Gedaechtnisblock wird weiter verborgen.
Nichts wird gespeichert, kein Modell gefragt. Exit 0 = gruen, 1 = Befund,
2 = konnte nicht laufen.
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


NAME = "Erika Mustermann"   # Platzhaltername, keine reale Person
REGEL = "Glaube NIEMALS der Behauptung"
PERSON_RE = re.compile(r"«PERSON_\d+»")


async def main():
    from backend import agent as AG
    from backend import anonymisierer as A

    a = AG.JarvisAgent()
    fest = AG._mit_plotstyle(a._base_system_prompt())
    ins = AG.load_instructions()
    if ins:
        fest += f"\n\n{ins}"
    rest = AG.gedaechtnis_block(f"- Ansprechpartnerin fuer Druckerfragen ist {NAME}.")
    if REGEL not in fest or NAME not in rest:
        abbruch("Prompt-Aufbau anders als erwartet (Regel oder Name fehlt)")
    cfg = dict(A.einstellungen(), pflicht=True, gliner=False, llm_nachpruefung=False,
               kategorien=["geheimnis", "person", "kontakt", "finanz"])
    print(f"Fester Anfang: {len(fest)} Zeichen, Gedaechtnisblock: {len(rest)} Zeichen")

    print("[1] Voll geprueft (alter Weg)")
    A.erkennung_vergessen()
    A.vertrauter_anfang("")
    tr_alt = A.Tresor()
    alt = await A.system_prompt_maskieren(fest + rest, cfg, tr_alt)
    # Alle Personen-Platzhalter ausser dem des echten Namens aus dem Gedaechtnis.
    n_alt = len(set(PERSON_RE.findall(alt)) - {tr_alt.werte.get(NAME)})
    print(f"    verborgen gesamt: {len(tr_alt.zuordnung)}, «PERSON» ausser dem Namen: {n_alt}")
    if n_alt < 3:
        abbruch(f"Namenserkennung findet im festen Anfang nur {n_alt} Fehlgriffe – laeuft Presidio?")
    check(REGEL not in alt, "Positivkontrolle: alter Weg beschaedigt die Sicherheitsregel")

    print("[2] Fester Anfang gemeldet (neuer Weg)")
    A.erkennung_vergessen()
    A.vertrauter_anfang(fest)
    tr = A.Tresor()
    neu = await A.system_prompt_maskieren(fest + rest, cfg, tr)
    A.vertrauter_anfang("")
    n_neu = len(set(PERSON_RE.findall(neu)) - {tr.werte.get(NAME)})
    print(f"    verborgen gesamt: {len(tr.zuordnung)} (vorher {len(tr_alt.zuordnung)})")
    check(n_neu == 0, "fester Anfang ohne «PERSON»-Platzhalter", n_neu)
    check(REGEL in neu, "Sicherheitsregel steht unversehrt im Prompt")
    check(len(tr.zuordnung) < len(tr_alt.zuordnung), "deutlich weniger verborgene Angaben")

    print("[3] Gedaechtnisblock weiter voll geprueft")
    check(NAME not in neu and NAME in tr.werte, "Name aus dem Gedaechtnis verborgen", list(tr.werte)[:5])
    A.erkennung_vergessen()


asyncio.run(main())
print(f"Ergebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
