#!/usr/bin/env python3
"""Waechter: Lernnotizen tragen keine Kennwoerter und keine Kennnummern (2026-12-09).

Anlass wie beim Loesungsarchiv: was ein Modell aus Werkzeugergebnissen
(Jira-Tickets, Mails, Konfigurationsdateien) als "Fakt" herauszieht, liegt als
Lernnotiz unbefristet ab und geht spaeteren Laeufen mit. ``_sanitize_learned``
ist die EINE Stelle, durch die Lernen UND Verdichtung gehen – gemessen wird
die Wirkung an der echten Funktion und dass beide Wege sie rufen (AST).

``backend.config`` nur als Stub (die DLP liest geheime Felder ueber
``config._lies_settings_datei`` – hier mit einem hinterlegten Wert).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
OK = FAIL = 0


def check(text, bed, info=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  \033[32m✓\033[0m {text}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {text}" + (f" – {info}" if info else ""))


HINTERLEGT = "LdapBind-Wert-7781"
cfgmod = types.ModuleType("backend.config")


class _Cfg:
    SETTINGS_FILE = "stub"


cfgmod.config = _Cfg()
cfgmod._lies_settings_datei = lambda pfad: {"ldap": {"bind_password": HINTERLEGT}}
import backend  # noqa: E402
sys.modules["backend.config"] = cfgmod
backend.config = cfgmod

try:
    from backend import learning
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: backend.learning nicht importierbar: {e}")
    sys.exit(2)

print("1. Wirkung an _sanitize_learned")
roh = ("- Der Druckdienst braucht nach dem Update einen Neustart\n"
       "- Zugang zum Portal: Kennwort: Sommer#2026x\n"
       f"- Bind-Konto meldet sich mit {HINTERLEGT} an\n"
       "- Rueckerstattung geht an DE89 3704 0044 0532 0130 00\n"
       "- API: token=ghp_abcdefghijklmnopqrstuvwxyz0123456789AB")
aus = learning._sanitize_learned(roh)
check("Positivkontrolle: der Fakt ohne Geheimnis bleibt wörtlich",
      "- Der Druckdienst braucht nach dem Update einen Neustart" in aus, aus)
check("⚠ Kennwort nach Muster ist geschwärzt", "Sommer#2026x" not in aus, aus)
check("⚠ hinterlegtes Kennwort (aus den Einstellungen) ist geschwärzt", HINTERLEGT not in aus, aus)
check("Token mit bekanntem Präfix ist weg (die Zeile verwirft schon der Sicherheitsfilter)",
      "ghp_abc" not in aus, aus)
check("IBAN ist entfernt", "0532 0130" not in aus and "[Kennnummer entfernt]" in aus, aus)
check("die Zeilen mit Kennwort und IBAN bleiben (nur der Wert fällt weg)",
      "- Zugang zum Portal: Kennwort: " in aus and "- Rueckerstattung geht an " in aus, aus)
check("ein zweiter Durchgang ändert nichts", learning._sanitize_learned(aus) == aus)
frei = "- Laufwerk X: wird per GPO verbunden\n- Version 10.7.0.1 behebt den Fehler"
check("Verfahrenswissen ohne Geheimnis bleibt unverändert", learning._sanitize_learned(frei) == frei,
      learning._sanitize_learned(frei))

print("2. Beide Wege rufen den Filter (AST)")
for datei, funk in (("backend/learning.py", "learn_from_conversation"),
                    ("backend/knowledge_compactor.py", "compact_learned")):
    baum = ast.parse((ROOT / datei).read_text(encoding="utf-8"))
    fns = [n for n in ast.walk(baum) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
           and n.name == funk]
    ruft = any(isinstance(k, ast.Call) and isinstance(k.func, ast.Name) and k.func.id == "_sanitize_learned"
               for f in fns for k in ast.walk(f))
    check(f"{datei}:{funk} ruft _sanitize_learned", bool(fns) and ruft, f"{len(fns)} Funktion(en)")

print(f"\n\033[1mErgebnis: {OK} OK, {FAIL} FAIL\033[0m")
sys.exit(1 if FAIL else 0)
