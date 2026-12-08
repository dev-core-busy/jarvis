#!/usr/bin/env python3
"""Waechter: jedes Modul des Import-Tests kommt aus requirements.lock.

Anlass (ISO-Testserver, 2026-12-08): Code-Schutz einschalten scheiterte nach
zwoelf Minuten Neubau der venv am Import-Test – ``No module named 'aiohttp'``.
aiohttp war am 2026-12-06 (Piper statt edge-tts) aus der Lock gefallen, stand
aber weiter in ``abhaengigkeiten.IMPORT_TEST``. Bestehende venvs hatten das
Paket noch liegen (pip entfernt nichts), nur eine FRISCH gebaute nicht – auf
DEV und ECHT also unsichtbar.

Gemessen: ``IMPORT_TEST`` per AST (kein Import – das Modul zieht Pfade und
Zustand nach) gegen die Paketnamen aus ``requirements.lock``. Importname =
Paketname nach PEP 503, sonst eine Zuordnung aus ``ABWEICHEND``; fehlt dort
ein neuer Fall, schlaegt der Waechter fehl (laut, nie still durchgelassen).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
MODUL = WURZEL / "backend" / "abhaengigkeiten.py"
LOCK = WURZEL / "requirements.lock"

# Importname -> Paketname, wo beide verschieden heissen
ABWEICHEND = {"docx": "python-docx", "pptx": "python-pptx", "jwt": "pyjwt", "faiss": "faiss-cpu"}

fehler = 0


def ok(bed: bool, text: str) -> None:
    global fehler
    print(("  OK   " if bed else "  FAIL ") + text)
    if not bed:
        fehler += 1


def abbruch(text: str) -> None:
    print("  KANN NICHT LAUFEN: " + text)
    sys.exit(2)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def import_test(quelle: str) -> list:
    for knoten in ast.walk(ast.parse(quelle)):
        if isinstance(knoten, ast.Assign) and any(
                isinstance(z, ast.Name) and z.id == "IMPORT_TEST" for z in knoten.targets):
            wert = ast.literal_eval(knoten.value)
            return list(wert) if isinstance(wert, (tuple, list)) else []
    return []


def lock_pakete(text: str) -> set:
    return {norm(m.group(1)) for m in re.finditer(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", text, re.M)}


def main() -> None:
    print("== Waechter: Import-Test nur mit Paketen aus requirements.lock ==")
    if not MODUL.is_file() or not LOCK.is_file():
        abbruch("abhaengigkeiten.py oder requirements.lock fehlt")
    namen = import_test(MODUL.read_text(encoding="utf-8"))
    pakete = lock_pakete(LOCK.read_text(encoding="utf-8"))

    # [0] Positivkontrolle: Liste und Lock sind gelesen, und die Pruefung erkennt
    #     ein fehlendes Paket (der Vorfall selbst: aiohttp steht nicht in der Lock).
    if len(namen) < 5:
        abbruch(f"IMPORT_TEST nicht gefunden oder zu kurz: {namen!r}")
    if not {"fastapi", "numpy"} <= pakete or len(pakete) < 50:
        abbruch(f"Lock nicht gelesen ({len(pakete)} Pakete)")
    if "aiohttp" in pakete:
        abbruch("Positivkontrolle: aiohttp steht wieder in der Lock – Probe fuer 'fehlt' neu waehlen")
    print(f"  OK   [0] Positivkontrolle ({len(namen)} Module, {len(pakete)} Pakete, aiohttp nicht in der Lock)")

    # [1] Jedes Modul des Import-Tests stammt aus einem Paket der Lock.
    for n in namen:
        paket = norm(ABWEICHEND.get(n, n))
        ok(paket in pakete, f"[1] {n} -> {paket} steht in requirements.lock")

    # [2] Die Zuordnung traegt nur, was der Import-Test wirklich nennt (keine Altlast).
    for n in sorted(set(ABWEICHEND) - set(namen)):
        ok(False, f"[2] Zuordnung fuer {n} ohne Eintrag in IMPORT_TEST – entfernen")

    print(f"== {'GRUEN' if not fehler else f'{fehler} FAIL'} ==")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
