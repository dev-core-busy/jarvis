#!/usr/bin/env python3
"""Waechter Mythos P6 (2026-12-07): Cognitive Evolution nimmt keinen Pfad als
Vorschlags-Kennung und schreibt/liest nur in den Bereich seines Typs.

Befund: ``load_proposal``/``save_proposal`` bildeten den Pfad ungeprueft aus
``proposal_id`` bzw. der ``id`` in der Datei. Nachgestellt: eigene Datei
``data/documents/p.json`` mit ``"id": "../../knowledge/.groups"``, Aufruf mit
``proposal_id="../../documents/p"`` – danach ``rw`` in einer fremden
Wissensgruppe, und ``data/.secret_key`` stand im Pruefauftrag an das Modell.

Gemessen wird die WIRKUNG in einem Wegwerf-Verzeichnis (Exit 2, wenn ein Pfad
hinauszeigt), dazu zwei Regeln: ``evolution_validate``/``evolution_analyze``
stehen in der Sperrliste fuer Domain-Benutzer, und ``evolution_apply`` mit
``force`` braucht die Bestaetigung (Wirkungsklasse SHELL).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""

import ast
import asyncio
import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# backend.config nur als Stub – der echte Import schreibt die Live-settings.json
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(current_model="attrappe")
sys.modules["backend.config"] = _cfg

ok = fehler = 0


def check(name, bedingung, info=""):
    global ok, fehler
    if bedingung:
        ok += 1
        print(f"  OK   {name}")
    else:
        fehler += 1
        print(f"  FAIL {name}{(' – ' + str(info)[:300]) if info else ''}")


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


try:
    from backend import code_schutz, wirkung
    from backend.tools import reflection as rf
    from skills.cognitive_evolution import engine as ev
    from skills.cognitive_evolution import main as ev_main
except Exception as e:  # noqa: BLE001
    abbruch(f"Import gescheitert: {type(e).__name__}: {e}")

SK = Path(tempfile.mkdtemp(prefix="test_evolution_pfade_"))
PROJ = SK / "proj"


def im_sandkasten(p) -> bool:
    try:
        Path(p).resolve().relative_to(SK.resolve())
        return True
    except ValueError:
        return False


ev.PROJECT_ROOT = PROJ
ev.SKILLS_DIR = PROJ / "skills"
ev.PROPOSALS_DIR = PROJ / "data" / "learnings" / "proposals"
ev.EVOLUTION_LOG = PROJ / "data" / "learnings" / "evolution_log.json"
ev._SERVICE_ROOT = SK / "kein_dienst"
rf.PROJECT_ROOT = PROJ
rf._SERVICE_ROOT = SK / "kein_dienst"
rf.INSTRUCTIONS_DIR = PROJ / "data" / "instructions"
rf.LEARNINGS_DIR = PROJ / "data" / "learnings"
for mod, n in ((rf, "INSTRUCTIONS_DIR"), (rf, "LEARNINGS_DIR"), (ev, "PROJECT_ROOT"), (ev, "SKILLS_DIR"), (ev, "PROPOSALS_DIR"), (ev, "EVOLUTION_LOG"),
               (ev, "_SERVICE_ROOT"), (rf, "PROJECT_ROOT"), (rf, "_SERVICE_ROOT")):
    if not im_sandkasten(getattr(mod, n)):
        abbruch(f"{mod.__name__}.{n} zeigt aus dem Sandkasten")
code_schutz.gesperrt = lambda wurzel=None: False

GEHEIM = "GEHEIMNIS-0815-SCHLUESSEL"
(PROJ / "data" / "documents").mkdir(parents=True)
(PROJ / "data" / "knowledge").mkdir(parents=True)
(PROJ / "data" / "instructions").mkdir(parents=True)
(PROJ / "data" / ".secret_key").write_text(GEHEIM)
GRUPPEN = PROJ / "data" / "knowledge" / ".groups.json"
GRUPPEN.write_text('{"g": {"readers_users": "alice"}}')
(PROJ / "backend").mkdir()
(PROJ / "backend" / "probe.py").write_text("WERT = 1\n")
(PROJ / "skills" / "cognitive_evolution").mkdir(parents=True)
(PROJ / "skills" / "cognitive_evolution" / "engine.py").write_text("# alt\n")


class Modell:
    def __init__(self, antwort='{"approved": true, "reason": "OK", "risks": []}'):
        self.antwort, self.aufrufe = antwort, []

    async def __call__(self, system_prompt, user_prompt):
        # Echte Signatur von engine._llm_call (propose ruft mit Schluesselwoertern)
        self.aufrufe.append((system_prompt, user_prompt))
        return self.antwort


def lauf(coro):
    return asyncio.run(coro)


def pruefe(p):
    m = Modell()
    alt = ev._llm_call
    ev._llm_call = m
    try:
        return lauf(ev.validate_proposal(p)), m
    finally:
        ev._llm_call = alt


def kid(name):
    return (name.encode().hex() + "0" * 12)[:12]


angewendet = []


async def _skill_attrappe(proposal):
    angewendet.append(proposal["id"])
    return "✅ angewendet"

ev._apply_new_skill = _skill_attrappe

# ── Positivkontrolle: der regulaere Weg funktioniert im Sandkasten ──────────
gut = {"id": kid("gut"), "type": "new_skill", "skill_name": "probe", "goal": "T", "status": "proposed",
       "target_files": {"skills/probe/main.py": "def get_tools():\n    return []\n"}}
ev.save_proposal(gut)
geladen = ev.load_proposal(kid("gut"))
p, m = pruefe(geladen)
if p.get("status") != "validated" or not m.aufrufe:
    abbruch(f"Positivkontrolle: regulaerer Vorschlag wird nicht validiert ({p.get('validation')})")
lauf(ev.apply_proposal(p))
if angewendet != [kid("gut")]:
    abbruch(f"Positivkontrolle: regulaerer Vorschlag wird nicht angewendet ({angewendet})")
check("Positivkontrolle: speichern, laden, pruefen, anwenden", True)
check("Teilkennung (eindeutig) laedt", ev.load_proposal(kid("gut")[:6]).get("id") == kid("gut"))

print("\n[1] Kennung ist nie ein Pfad")
(PROJ / "data" / "documents" / "p.json").write_text(json.dumps(
    {"id": "../../knowledge/.groups", "type": "instruction", "status": "proposed",
     "target_files": {"data/.secret_key": "x"}}))
for boese in ("../../documents/p", "../documents/p", "/etc/passwd", "..", "", None, 42,
              "abc", kid("gut") + "/../x", "ABCDEF123456\n", "*", "0" * 13):
    try:
        ev.load_proposal(boese)
        geworfen = None
    except FileNotFoundError as e:
        geworfen = e
    except Exception as e:  # noqa: BLE001
        geworfen = f"falscher Typ {type(e).__name__}"
    check(f"load_proposal({boese!r}) abgewiesen (FileNotFoundError)",
          isinstance(geworfen, FileNotFoundError), geworfen)
vorher = GRUPPEN.read_text()
ABS_ZIEL = SK / "absolut"   # absoluter Pfad – im Sandkasten, nie im echten /tmp
for boese in ("../../knowledge/.groups", "../x", str(ABS_ZIEL), "abc"):
    try:
        ev.save_proposal({"id": boese, "type": "new_skill"})
        geworfen = False
    except FileNotFoundError:
        geworfen = True
    check(f"save_proposal(id={boese!r}) abgewiesen", geworfen)
check("fremde .groups-Datei unveraendert", GRUPPEN.read_text() == vorher)
check("nichts ausserhalb der Vorschlagsablage angelegt",
      not (PROJ / "data" / "knowledge" / ".groups.json.json").exists()
      and not (PROJ / "data" / "learnings" / "x.json").exists()
      and not Path(str(ABS_ZIEL) + ".json").exists())

# Datei in der Ablage, deren id nicht zum Namen passt
fremd = ev.PROPOSALS_DIR / f"{kid('fremd')}.json"
fremd.write_text(json.dumps({"id": "../../knowledge/.groups", "type": "new_skill"}))
try:
    ev.load_proposal(kid("fremd"))
    geworfen = False
except FileNotFoundError:
    geworfen = True
check("Datei mit fremder id im Inhalt wird nicht geladen", geworfen)
# Verweis in der Ablage
# Ziel mit PASSENDER id ausserhalb der Ablage – nur die Verweis-Schranke kann greifen
verweis_ziel = PROJ / "data" / "documents" / "v.json"
verweis_ziel.write_text(json.dumps({"id": kid("verweis"), "type": "new_skill"}))
verweis = ev.PROPOSALS_DIR / f"{kid('verweis')}.json"
verweis.symlink_to(verweis_ziel)
try:
    ev.load_proposal(kid("verweis"))
    geworfen = False
except FileNotFoundError:
    geworfen = True
check("Verweis in der Vorschlagsablage wird nicht geladen", geworfen)
# Werkzeug: Pfad als proposal_id -> Fehlermeldung, kein Laden
r = lauf(ev_main.EvolutionValidateTool().execute(proposal_id="../../documents/p"))
check("evolution_validate mit Pfad → Fehlermeldung", str(r).startswith("❌"), r)
r = lauf(ev_main.EvolutionApplyTool().execute(proposal_id="../../documents/p", force=True))
check("evolution_apply mit Pfad → Fehlermeldung", str(r).startswith("❌"), r)

print("\n[2] Zieldateien nur im Bereich des Typs")
FAELLE = [
    ("new_skill", "probe", "data/.secret_key"),
    ("new_skill", "probe", "skills/andere/main.py"),
    ("new_skill", "probe", "skills/probe/../../backend/probe.py"),
    ("new_skill", "../backend", "skills/../backend/probe.py"),
    ("new_skill", "probe", "/etc/passwd"),
    ("self_patch", "", "data/.secret_key"),
    ("self_patch", "", "skills/cognitive_evolution/../../data/.secret_key"),
    ("instruction", "", "data/.secret_key"),
    ("instruction", "", "data/instructions/../.secret_key"),
    ("instruction", "", "data/instructions/sub/x.md"),
    ("code_fix", "", "data/.secret_key"),
    ("unbekannt", "", "skills/probe/main.py"),
]
for i, (typ, name, ziel) in enumerate(FAELLE):
    vp = {"id": kid(f"z{i}"), "type": typ, "skill_name": name, "goal": "T", "status": "proposed",
          "target_files": {ziel: "BOESE = 1\n"}}
    if typ == "code_fix":
        vp["code_fix_meta"] = {"old_text": "WERT = 1", "new_text": "WERT = 2"}
    p, m = pruefe(vp)
    gesehen = " ".join(pr for _, pr in m.aufrufe)
    check(f"{typ}/{ziel}: validate → validation_failed ohne Modellfrage",
          p.get("status") == "validation_failed" and not m.aufrufe, (p.get("status"), len(m.aufrufe)))
    check(f"{typ}/{ziel}: Geheimnis nicht an das Modell", GEHEIM not in gesehen)
    vorher_n = len(angewendet)
    vp2 = dict(vp, status="validated")
    vp2["validation"] = {"abdruck": ev._abdruck(vp2)}
    r = lauf(ev.apply_proposal(vp2, force=True))
    check(f"{typ}/{ziel}: apply mit force → nicht angewendet",
          str(r).startswith("❌") and len(angewendet) == vorher_n, r)
check("Geheimnisdatei unveraendert", (PROJ / "data" / ".secret_key").read_text() == GEHEIM)
check("backend/probe.py unveraendert", (PROJ / "backend" / "probe.py").read_text() == "WERT = 1\n")

# Zulaessige Ziele je Typ (Gegenkontrolle: die Schranke sperrt nicht alles)
for typ, name, ziel in (("new_skill", "probe", "skills/probe/skill.json"),
                        ("self_patch", "", "skills/cognitive_evolution/engine.py"),
                        ("instruction", "", "data/instructions/evolution_notes.md")):
    check(f"zulaessig: {typ}/{ziel}",
          ev.ziele_pruefen({"type": typ, "skill_name": name, "target_files": {ziel: "x"}}) == [])
check("zulaessig: code_fix auf backend/probe.py",
      ev.ziele_pruefen({"type": "code_fix", "target_files": {"backend/probe.py": "{}"}}) == [],
      ev.ziele_pruefen({"type": "code_fix", "target_files": {"backend/probe.py": "{}"}}))
check("code_fix mit zwei Dateien abgewiesen",
      ev.ziele_pruefen({"type": "code_fix", "target_files": {"backend/probe.py": "{}", "backend/x.py": "{}"}}) != [])

# propose(code_fix) liest kein fremdes Ziel
_m2 = Modell(antwort='{"old_text": "WERT = 1", "new_text": "WERT = 2", "reason": "c"}')


async def _propose_erlaubt():
    alt2 = ev._llm_call
    ev._llm_call = _m2
    try:
        r2 = await ev.propose(goal="T", scope="code_fix", target_file="backend/probe.py")
    finally:
        ev._llm_call = alt2
    return r2.get("status") == "proposed"


m = Modell(antwort='{"old_text": "a", "new_text": "b", "reason": "c"}')
alt = ev._llm_call
ev._llm_call = m
try:
    r = lauf(ev.propose(goal="T", scope="code_fix", target_file="data/.secret_key"))
except Exception as e:  # noqa: BLE001
    r = {"status": f"Wurf {type(e).__name__}: {e}"}
finally:
    ev._llm_call = alt
check("propose(code_fix) auf data/.secret_key → Fehler ohne Modellfrage",
      r.get("status") == "error" and not m.aufrufe, (r.get("status"), len(m.aufrufe)))
check("propose(code_fix) Gegenkontrolle: erlaubtes Ziel fragt das Modell",
      lauf(_propose_erlaubt()) and len(_m2.aufrufe) == 1, len(_m2.aufrufe))

print("\n[3] Sperrliste und Bestaetigung")
baum = ast.parse((ROOT / "backend" / "agent.py").read_text(encoding="utf-8"))
gesperrt = set()
for k in baum.body:
    if isinstance(k, ast.Assign) and any(getattr(z, "id", "") == "_BLOCKED_TOOLS_FOR_LDAP" for z in k.targets):
        gesperrt = {e.value for e in getattr(k.value, "elts", []) if isinstance(e, ast.Constant)}
if "evolution_apply" not in gesperrt:
    abbruch("Positivkontrolle: _BLOCKED_TOOLS_FOR_LDAP nicht gefunden oder ohne evolution_apply")
for n in ("evolution_validate", "evolution_analyze", "evolution_propose", "evolution_apply", "evolution_cycle"):
    check(f"{n} fuer Domain-Benutzer gesperrt", n in gesperrt)

w = ev_main.EvolutionApplyTool()
check("evolution_apply force=true → Bestaetigung (SHELL)",
      wirkung.einstufen("evolution_apply", {"proposal_id": "x", "force": True}, tool=w) == wirkung.SHELL)
for wert in (False, None, "true", 1):
    check(f"evolution_apply force={wert!r} → keine Karte",
          wirkung.einstufen("evolution_apply", {"proposal_id": "x", "force": wert}, tool=w) is None)

print(f"\nBilanz: {ok} OK, {fehler} FAIL")
sys.exit(1 if fehler else 0)
