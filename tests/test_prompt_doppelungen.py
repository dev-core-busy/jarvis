#!/usr/bin/env python3
"""Waechter: Doppelungen im System-Prompt bleiben gestrichen, ihr Inhalt bleibt erhalten.

Anlass (Token-Optimierung 13.12.2026, ECHT gelesen): mehrere Regeln standen
im Basis-Prompt zwei- oder dreimal und gingen mit JEDEM Modellaufruf mit.
Gestrichen wurde nur, was an anderer Stelle gleich oder staerker steht:

  A  Regeln 6/8 (Linux-Desktop bedienen, Screenshots) – auf ECHT kein
     Desktop-Skill, der Hinweis "Punkt 8 entfaellt" hob sie dort wieder auf.
  B  Antwortsprache: Regel 11 gestrafft; der Zusatz im Chat-Lauf nennt nur
     noch die VORGABE-Sprache. Regel 11 bleibt im Basis-Prompt, weil der
     Zusatz nur in ``run_task`` steht – headless (WhatsApp, Short Tracks,
     Mail) haette sonst gar keine Sprachregel.
  C  Regel 13 ("vor einer Webseite erst knowledge_search") ist in Regel 1
     aufgegangen.
  D  "Pakete sind vorhanden, nicht ablehnen" stand in Regel 16 zweimal und in
     Regel 19; jetzt nur noch in 19 (samt Sandbox-Modus und pip-Hinweis).
  E  Der Zusatz fuer eingeschraenkte Benutzer wiederholte Regel 20 auf 850
     Zeichen; jetzt ein Satz mit denselben Verboten.

Gemessen wird am Syntaxbaum von ``backend/agent.py`` (die Zeichenketten so,
wie Python sie zusammensetzt), nicht am Quelltext:

  [0] Positivkontrolle: SYSTEM_PROMPT, run_task, Rechte-Zusatz und beide
      Sprachzusaetze werden gefunden.
  [1] Was bleiben muss, steht da (sonst waere aus einer Streichung ein
      Verlust geworden).
  [2] Was doppelt war, steht nur noch einmal.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "backend" / "agent.py"

_ok = _fail = 0


def check(bed, text, detail=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print("  OK   " + text)
    else:
        _fail += 1
        print("  FAIL " + text + (" – " + str(detail) if detail else ""))


def abbruch(text):
    print("ABBRUCH: " + text)
    print("\n%d OK, %d FAIL" % (_ok, _fail))
    sys.exit(2)


def abschnitt(t):
    print("\n── " + t)


# ── [0] Positivkontrolle ─────────────────────────────────────────────────────
abschnitt("[0] Positivkontrolle")
try:
    baum = ast.parse(AGENT.read_text(encoding="utf-8"))
except Exception as e:  # noqa: BLE001
    abbruch(f"agent.py nicht lesbar: {e}")

klasse = next((k for k in ast.walk(baum)
               if isinstance(k, ast.ClassDef) and k.name == "JarvisAgent"), None)
if klasse is None:
    abbruch("Klasse JarvisAgent fehlt")

SP = None
PFLICHT = None
for k in klasse.body:
    if isinstance(k, ast.Assign) and len(k.targets) == 1 and isinstance(k.targets[0], ast.Name):
        if k.targets[0].id == "SYSTEM_PROMPT" and isinstance(k.value, ast.Constant):
            SP = k.value.value
        if k.targets[0].id == "_SKILL_PFLICHT_TOOLS" and isinstance(k.value, ast.Dict):
            PFLICHT = [ast.literal_eval(s) for s in k.value.keys]
if not isinstance(SP, str) or len(SP) < 5000:
    abbruch("SYSTEM_PROMPT nicht als Zeichenkette gefunden")
if not PFLICHT:
    abbruch("_SKILL_PFLICHT_TOOLS nicht gefunden")

run_task = next((f for f in klasse.body if isinstance(f, ast.AsyncFunctionDef)
                 and f.name == "run_task"), None)
if run_task is None:
    abbruch("run_task fehlt")
# Implizit verkettete Literale sind im AST EINE Konstante – genau das, was das
# Modell bekommt.
TEXTE = [n.value for n in ast.walk(run_task)
         if isinstance(n, ast.Constant) and isinstance(n.value, str)]
RECHTE = [t for t in TEXTE if "EINGESCHRÄNKTE BENUTZERRECHTE" in t]
SPRACHE_DE = [t for t in TEXTE if t.lstrip().startswith("ANTWORTSPRACHE")]
SPRACHE_EN = [t for t in TEXTE if t.lstrip().startswith("RESPONSE LANGUAGE")]
check(len(RECHTE) == 1, "Zusatz fuer eingeschraenkte Benutzer gefunden", len(RECHTE))
check(len(SPRACHE_DE) == 1 and len(SPRACHE_EN) == 1,
      "beide Sprachzusaetze gefunden", (len(SPRACHE_DE), len(SPRACHE_EN)))
if len(RECHTE) != 1 or len(SPRACHE_DE) != 1 or len(SPRACHE_EN) != 1:
    abbruch("Zusaetze in run_task nicht eindeutig")
RECHTE, SPRACHE_DE, SPRACHE_EN = RECHTE[0], SPRACHE_DE[0], SPRACHE_EN[0]


def regel(nr: str) -> str:
    """Text der Regel <nr> bis zur naechsten nummerierten Regel (leer, wenn fehlt)."""
    m = re.search(r"(?m)^" + re.escape(nr) + r"\.\s(.*?)(?=^\d+[a-z]?\.\s|^[A-Z][A-Z\- ]{5,}|\Z)",
                  SP, re.S)
    return m.group(1) if m else ""


R1, R11, R16, R19, R20 = (regel(n) for n in ("1", "11", "16", "19", "20"))
check(all((R1, R11, R16, R19, R20)), "Regeln 1, 11, 16, 19, 20 werden gefunden",
      [n for n, r in zip("1 11 16 19 20".split(), (R1, R11, R16, R19, R20)) if not r])
if not all((R1, R11, R16, R19, R20)):
    abbruch("Regelschnitt greift nicht")


# ── [1] Inhalt bleibt erhalten ───────────────────────────────────────────────
abschnitt("[1] Was bleiben muss, steht da")
check("knowledge_search" in R1 and re.search(r"Webseite oder Suchmaschine", R1)
      and re.search(r"verboten", R1, re.I),
      "C: Regel 1 verbietet JEDEN Web-Zugriff vor knowledge_search")
check("Sprache, in der der Benutzer schreibt" in R11 and "Werkzeug-Ergebnisse" in R11,
      "B: Regel 11 (Sprache des Benutzers, Quellsprache unerheblich) steht im Basis-Prompt")
check("Deutsch" in SPRACHE_DE and "Regel 11" in SPRACHE_DE,
      "B: Chat-Zusatz nennt die Vorgabe Deutsch und verweist auf Regel 11")
check("English" in SPRACHE_EN and "rule 11" in SPRACHE_EN,
      "B: englischer Zusatz nennt die Vorgabe und verweist auf Regel 11")
check("Sandbox-Modus" in R19 and "Nachinstallation" in R19 and "python-pptx" in R19
      and "matplotlib" in R19,
      "D: Regel 19 traegt Paketliste, Sandbox-Modus und pip-Hinweis")
check(re.search(r"NIEMALS Presentation\(\) ohne Argument", R16) is not None
      and "Agg" in R16,
      "D: die fachlichen Anweisungen in Regel 16 bleiben (Hausvorlage, Agg)")
for wort in ("create_chart", "JARVIS_CHART", "source=", "matplotlib", "OHNE Shell",
             "ASCII", "fragen"):
    check(wort in RECHTE, f"E: Rechte-Zusatz nennt '{wort}'")
check("create_chart" in R20 and "chartjs" in R20,
      "E: Regel 20 (create_chart, Notnagel chartjs) bleibt vollstaendig")


# ── [2] Doppelungen bleiben weg ──────────────────────────────────────────────
abschnitt("[2] Was doppelt war, steht nur noch einmal")
check(not re.search(r"(?m)^\d+\.\s+Nutze desktop_", SP)
      and not re.search(r"(?m)^\d+\.\s+Mache Screenshots", SP),
      "A: keine Desktop-/Screenshot-Regel im Basis-Prompt")
check("screenshot" not in PFLICHT,
      "A: kein Aufhebe-Hinweis fuer eine Regel, die es nicht mehr gibt", PFLICHT)
n_web = len(re.findall(r"(?m)^\d+[a-z]?\..*?(Webseite oder Suchmaschine)", SP))
check(n_web == 1, "C: die Web-Vorbedingung steht in genau EINER Regel", n_web)
n_pip = SP.count("Nachinstallation (pip)")
check(n_pip == 1, "D: pip-Hinweis genau einmal", n_pip)
check("auf einem eingerichteten Server vorhanden" not in SP
      and "Behaupte das Fehlen" not in SP,
      "D: Regel 16 wiederholt Regel 19 nicht")
check("Schreibt der Benutzer in einer anderen Sprache" not in SPRACHE_DE
      and "If the user writes in another language" not in SPRACHE_EN,
      "B: Zusaetze wiederholen Regel 11 nicht")
check(RECHTE.count("create_chart") == 1 and "STRENG VERBOTEN bei Diagramm" not in RECHTE,
      "E: Rechte-Zusatz nennt create_chart einmal, ohne die alte Wiederholung",
      RECHTE.count("create_chart"))
# Laenge als Verhaeltnis statt fester Zahl (Register: feste Zahlen sind
# Zeitbomben): der Diagrammteil ist hoechstens halb so lang wie der Rest des
# Rechte-Zusatzes. Die alte Fassung lag bei ~95 % (851 zu 892 Zeichen) – eine
# erste Pruefung gegen "halbe Regel 20" haette sie durchgelassen (Gegenprobe).
i = RECHTE.find("DIAGRAMM")
teil, rest = (RECHTE[i:], RECHTE[:i]) if i >= 0 else (RECHTE, "")
check(i >= 0 and len(teil) * 2 < len(rest),
      "E: Diagrammteil ist hoechstens halb so lang wie der uebrige Rechte-Zusatz",
      (len(teil), len(rest)))

print("\n%d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
