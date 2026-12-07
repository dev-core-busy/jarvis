"""Cognitive Evolution Engine – Core-Logik des selbstverbessernden Agenten.

Diese Datei ist BEWUSST von main.py getrennt:
  - main.py: stabile Tool-Registrierung (wird nicht geändert)
  - engine.py: LLM-Calls, File-Writer, Apply-Logik (KANN SICH SELBST ERSETZEN)

Self-Patch-Flow:
  1. evolution_propose(scope="self_patch") → LLM generiert neue engine.py
  2. evolution_validate → Syntax + LLM-Prüfung
  3. evolution_apply → schreibt engine.py + importlib.reload()
  4. Der Skill läuft sofort mit verbessertem Code – kein Service-Restart.
"""

import importlib
import json
import py_compile
import re
import shutil
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

# ─── Pfade ────────────────────────────────────────────────────────────────────

PROJECT_ROOT  = Path(__file__).parent.parent.parent
SKILLS_DIR    = PROJECT_ROOT / "skills"
SELF_DIR      = Path(__file__).parent                          # skills/cognitive_evolution/
PROPOSALS_DIR = PROJECT_ROOT / "data" / "learnings" / "proposals"
EVOLUTION_LOG = PROJECT_ROOT / "data" / "learnings" / "evolution_log.json"

# Service-Pfad – einziges Deploy-Ziel (der fruehere Zweitpfad
# /home/jarvis/jarvis wurde 2026-07-17 abgeschafft)
_SERVICE_ROOT = Path("/opt/jarvis")

# Skill-Vorlage für den Proposal-Prompt
_SKILL_TEMPLATE = """
# Jarvis-Skill-Struktur (PFLICHTFORMAT)
#
# skill.json – Manifest:
# {
#   "name": "Anzeigename",
#   "description": "Kurzbeschreibung",
#   "version": "1.0.0",
#   "author": "Jarvis",
#   "module": "main",
#   "tools": ["tool_name"],
#   "category": "sonstige",
#   "icon": "puzzle",
#   "system": false,
#   "enabled": false,
#   "config_schema": {},
#   "knowledge_docs": [],
#   "dependencies": [],
#   "permissions": []
# }
#
# main.py – Tool-Implementierung:
# from backend.tools.base import BaseTool
#
# class MeinTool(BaseTool):
#     @property
#     def name(self) -> str: return "tool_name"          # eindeutig, snake_case
#     @property
#     def description(self) -> str: return "..."          # LLM-sichtbar
#     def parameters_schema(self) -> dict:
#         return {
#             "type": "OBJECT",
#             "properties": {
#                 "param": {"type": "STRING", "description": "..."},
#             },
#             "required": ["param"],
#         }
#     async def execute(self, **kwargs) -> str:
#         return "Ergebnis als String"
#
# def get_tools():
#     return [MeinTool()]
"""


# ─── LLM-Hilfsfunktionen ──────────────────────────────────────────────────────

def _mk_provider():
    """Gibt (provider, model) zurueck – Profil des LAUFENDEN Agenten.

    Vorher immer das global aktive Profil; damit war in einem Agentenlauf sowohl
    das Profil einer Rolle als auch die benutzerbezogene Wahl wirkungslos
    (siehe llm.provider_fuer_lauf).
    """
    from backend.config import config
    from backend.llm import provider_fuer_lauf
    provider, modell = provider_fuer_lauf()
    return provider, (modell or config.current_model or "gemini-2.0-flash")


def _mk_content(text: str):
    """Erstellt Content-Objekt kompatibel mit allen LLM-Providern."""
    try:
        from google.genai import types as _gt
        return _gt.Content(role="user", parts=[_gt.Part.from_text(text=text)])
    except ImportError:
        class _P:
            def __init__(self, t):
                self.text = t
                self.function_call = None
                self.function_response = None
        class _C:
            def __init__(self, t):
                self.role = "user"
                self.parts = [_P(t)]
        return _C(text)


async def _llm_call(system_prompt: str, user_prompt: str) -> str:
    """Ruft das LLM auf und gibt den Text der Antwort zurück."""
    provider, model = _mk_provider()
    resp = await provider.generate_response(
        model=model,
        system_prompt=system_prompt,
        contents=[_mk_content(user_prompt)],
        tools=None,
    )
    return "".join(p.text for p in (resp.parts or []) if p.text).strip()


def _extract_json(text: str) -> dict | None:
    """Extrahiert JSON aus LLM-Antwort (robust gegen Markdown-Wrapping)."""
    # Direktes JSON
    try:
        return json.loads(text)
    except Exception:
        pass
    # JSON in Markdown-Block
    m = re.search(r'```(?:json)?\s*(\{[\s\S]*?\})\s*```', text)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # Erstes { ... } in der Antwort
    m = re.search(r'\{[\s\S]*\}', text)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


# ─── Proposal-Verwaltung ──────────────────────────────────────────────────────

def _ensure_dirs():
    PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)
    EVOLUTION_LOG.parent.mkdir(parents=True, exist_ok=True)


# Kennung eines Vorschlags: genau das, was ``uuid4().hex[:12]`` erzeugt. Bis
# Mythos P6 (2026-12-07) bildeten load/save den Pfad ungeprueft aus der Kennung
# bzw. der ``id`` IN der Datei – ``../../documents/p`` lud eine eigene Datei,
# deren ``id`` ``../../knowledge/.groups`` hiess, und save schrieb dorthin.
_ID_RE = re.compile(r"[0-9a-f]{12}")
# Teilkennung beim Laden (Bequemlichkeit fuer das Modell): nur Hex, mind. 4.
_TEIL_ID_RE = re.compile(r"[0-9a-f]{4,12}")


class UngueltigeKennung(FileNotFoundError):
    """Kennung ist keine Vorschlags-Kennung. Unterklasse von FileNotFoundError,
    damit jeder Aufrufer, der "nicht gefunden" faengt, auch das faengt."""


def _vorschlag_pfad(pid: str) -> Path:
    """Pfad der Datei zu einer GUELTIGEN Kennung – sonst UngueltigeKennung."""
    if not isinstance(pid, str) or not _ID_RE.fullmatch(pid):
        raise UngueltigeKennung(f"Ungültige Proposal-ID: {str(pid)[:40]!r}")
    pfad = PROPOSALS_DIR / f"{pid}.json"
    if pfad.is_symlink():
        raise UngueltigeKennung(f"Proposal '{pid}' ist ein Verweis – abgelehnt.")
    return pfad


def save_proposal(proposal: dict) -> str:
    """Speichert Proposal in data/learnings/proposals/<id>.json. Gibt Pfad zurück."""
    _ensure_dirs()
    pid = proposal.get("id") or uuid.uuid4().hex[:12]
    path = _vorschlag_pfad(pid)
    proposal["id"] = pid
    path.write_text(json.dumps(proposal, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


def load_proposal(proposal_id: str) -> dict:
    """Lädt Proposal aus data/learnings/proposals/. Wirft FileNotFoundError wenn nicht gefunden."""
    _ensure_dirs()
    pid = str(proposal_id or "").strip().lower()
    if not _TEIL_ID_RE.fullmatch(pid):
        raise UngueltigeKennung(f"Ungültige Proposal-ID: {str(proposal_id)[:40]!r}")
    if len(pid) < 12:
        # Teilkennung: nur eindeutig, nur gueltige Dateinamen
        treffer = sorted(p.stem for p in PROPOSALS_DIR.glob(f"{pid}*.json")
                         if _ID_RE.fullmatch(p.stem))
        if len(treffer) != 1:
            raise FileNotFoundError(
                f"Proposal '{pid}' nicht gefunden in {PROPOSALS_DIR}" if not treffer
                else f"Proposal '{pid}' ist nicht eindeutig ({len(treffer)} Treffer)")
        pid = treffer[0]
    path = _vorschlag_pfad(pid)
    if not path.is_file():
        raise FileNotFoundError(f"Proposal '{pid}' nicht gefunden in {PROPOSALS_DIR}")
    daten = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(daten, dict) or daten.get("id") != pid:
        raise UngueltigeKennung(f"Proposal '{pid}' trägt eine fremde ID – abgelehnt.")
    return daten


def list_proposals(status: str = "") -> list[dict]:
    """Listet alle Proposals, optional gefiltert nach Status."""
    _ensure_dirs()
    result = []
    for p in sorted(PROPOSALS_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not status or data.get("status") == status:
                result.append(data)
        except Exception:
            pass
    return result


def _log_evolution(entry: dict):
    """Schreibt Eintrag in evolution_log.json (append)."""
    _ensure_dirs()
    log = []
    if EVOLUTION_LOG.exists():
        try:
            log = json.loads(EVOLUTION_LOG.read_text(encoding="utf-8"))
        except Exception:
            log = []
    log.append(entry)
    EVOLUTION_LOG.write_text(json.dumps(log[-200:], indent=2, ensure_ascii=False), encoding="utf-8")


# ─── Phase 1: ANALYSE ─────────────────────────────────────────────────────────

async def analyze(goal: str, scope: str, context: str = "") -> str:
    """Analysiert Fähigkeitslücke oder Verbesserungsziel via LLM.

    scope: new_skill | self_patch | instruction | code_fix
    Gibt strukturierte Analyse als formatierten Text zurück.
    """

    # Relevante Dateien je nach scope lesen (für Kontext)
    file_context = ""
    if scope == "self_patch":
        try:
            eng = (SELF_DIR / "engine.py").read_text(encoding="utf-8")
            file_context = f"\n\n**Aktuelle engine.py (Auszug):**\n```python\n{eng[:3000]}\n```"
        except Exception:
            pass
    elif scope == "new_skill":
        try:
            example = (SKILLS_DIR / "example_skill" / "main.py").read_text(encoding="utf-8")
            file_context = f"\n\n**Beispiel-Skill (Referenz):**\n```python\n{example[:2000]}\n```"
        except Exception:
            pass
    elif scope == "instruction":
        try:
            files = list((PROJECT_ROOT / "data" / "instructions").glob("*.md"))
            names = [f.name for f in files[:10]]
            file_context = f"\n\n**Vorhandene Instruktionsdateien:** {', '.join(names)}"
        except Exception:
            pass

    prompt = (
        f"Analysiere dieses Verbesserungsziel für das Jarvis-KI-System:\n\n"
        f"**Ziel:** {goal}\n"
        f"**Scope:** {scope}\n"
        f"**Zusatzkontext:** {context or '(keiner)'}"
        f"{file_context}\n\n"
        f"Analysiere präzise:\n"
        f"1. Was genau fehlt oder kann verbessert werden?\n"
        f"2. Welche Dateien müssen erstellt/geändert werden?\n"
        f"3. Welche Python-Packages werden benötigt (falls neu)?\n"
        f"4. Sicherheitsüberlegungen?\n"
        f"5. Empfohlene Implementierungsstrategie?\n\n"
        f"Antworte strukturiert auf Deutsch. Kein JSON, nur Klartext mit Überschriften."
    )

    result = await _llm_call(
        system_prompt=(
            "Du bist ein erfahrener Python-Architekt und Jarvis-Systemexperte. "
            "Analysiere präzise und strukturiert. Fokus auf Machbarkeit."
        ),
        user_prompt=prompt,
    )
    return f"🔍 **Analyse** (scope={scope}):\n\n{result}"


# ─── Phase 2: VORSCHLAG ───────────────────────────────────────────────────────

async def propose(
    goal: str,
    scope: str,
    skill_name: str = "",
    analysis: str = "",
    target_file: str = "",
) -> dict:
    """Generiert konkreten Code-Vorschlag via LLM und speichert als Proposal.

    Gibt das Proposal-Dict zurück (inkl. id).
    """

    pid = uuid.uuid4().hex[:12]
    proposal: dict = {
        "id": pid,
        "created": datetime.now().isoformat(timespec="seconds"),
        "type": scope,
        "goal": goal,
        "skill_name": skill_name or "",
        "analysis": analysis,
        "target_files": {},
        "validation": None,
        "status": "proposed",
    }

    if scope == "new_skill":
        if not skill_name:
            skill_name = re.sub(r'[^a-z0-9_]', '_', goal.lower()[:30]).strip('_')
            proposal["skill_name"] = skill_name

        prompt = (
            f"Schreibe einen vollständigen, funktionierenden Jarvis-Skill.\n\n"
            f"**Skill-Name (Verzeichnisname):** `{skill_name}`\n"
            f"**Ziel/Aufgabe:** {goal}\n"
            f"**Analyse:** {analysis or '(keine Voranalyse)'}\n\n"
            f"{_SKILL_TEMPLATE}\n"
            f"Antworte AUSSCHLIESSLICH mit gültigem JSON (kein Markdown):\n"
            f'{{"skill_json": "{{ ... }}", "main_py": "from backend.tools.base import BaseTool\\n..."}}'
        )

        raw = await _llm_call(
            system_prompt=(
                "Du bist ein Python-Experte und Jarvis-Skill-Entwickler. "
                "Schreibe vollständigen, ausführbaren Python-Code. "
                "Antworte NUR mit einem JSON-Objekt, kein Markdown, keine Erklärungen."
            ),
            user_prompt=prompt,
        )

        data = _extract_json(raw)
        if not data:
            return {**proposal, "status": "error", "error": f"LLM-Antwort kein JSON: {raw[:300]}"}

        skill_json_str = data.get("skill_json", "")
        main_py_str    = data.get("main_py", "")

        # skill.json als Dict normalisieren
        if isinstance(skill_json_str, dict):
            skill_json_str = json.dumps(skill_json_str, indent=2, ensure_ascii=False)
        if isinstance(main_py_str, dict):
            main_py_str = str(main_py_str)

        proposal["target_files"] = {
            f"skills/{skill_name}/skill.json": skill_json_str,
            f"skills/{skill_name}/main.py": main_py_str,
        }

    elif scope == "self_patch":
        # LLM generiert neue engine.py
        current_engine = ""
        try:
            current_engine = (SELF_DIR / "engine.py").read_text(encoding="utf-8")
        except Exception:
            pass

        prompt = (
            f"Verbessere die folgende Jarvis Cognitive Evolution engine.py:\n\n"
            f"**Verbesserungsziel:** {goal}\n"
            f"**Analyse:** {analysis or '(keine)'}\n\n"
            f"**Aktuelle engine.py:**\n```python\n{current_engine[:6000]}\n```\n\n"
            f"Schreibe die vollständige, verbesserte engine.py. "
            f"Antworte AUSSCHLIESSLICH mit dem Python-Code, ohne Markdown-Fences."
        )

        new_engine_py = await _llm_call(
            system_prompt=(
                "Du bist ein Python-Experte. Schreibe vollständigen, ausführbaren Python-Code. "
                "Keine Erklärungen, kein Markdown – nur reinen Python-Code."
            ),
            user_prompt=prompt,
        )

        # Markdown-Fences entfernen falls trotzdem vorhanden
        new_engine_py = re.sub(r'^```python\s*', '', new_engine_py, flags=re.MULTILINE)
        new_engine_py = re.sub(r'^```\s*$', '', new_engine_py, flags=re.MULTILINE).strip()

        proposal["target_files"] = {
            "skills/cognitive_evolution/engine.py": new_engine_py,
        }

    elif scope == "instruction":
        file_path = target_file or "data/instructions/evolution_notes.md"
        prompt = (
            f"Schreibe eine Jarvis-Instruktionsdatei (Markdown).\n\n"
            f"**Ziel:** {goal}\n"
            f"**Analyse:** {analysis or '(keine)'}\n\n"
            f"Schreibe den vollständigen Markdown-Inhalt. Keine Erklärungen darum herum."
        )
        content = await _llm_call(
            system_prompt="Du schreibst präzise Instruktionen für ein KI-System auf Deutsch.",
            user_prompt=prompt,
        )
        proposal["target_files"] = {file_path: content}

    elif scope == "code_fix":
        if not target_file:
            return {**proposal, "status": "error", "error": "target_file ist bei code_fix erforderlich."}

        from backend.tools.reflection import _code_fix_pfad
        if _code_fix_pfad(target_file) is None:
            return {**proposal, "status": "error",
                    "error": f"target_file '{target_file[:120]}' ist für Code-Fixes nicht freigegeben."}
        full_path = PROJECT_ROOT / target_file
        old_code = ""
        if full_path.exists():
            old_code = full_path.read_text(encoding="utf-8")

        prompt = (
            f"Verbessere den folgenden Jarvis-Code:\n\n"
            f"**Datei:** `{target_file}`\n"
            f"**Ziel:** {goal}\n"
            f"**Analyse:** {analysis or '(keine)'}\n\n"
            f"**Aktueller Code:**\n```python\n{old_code[:5000]}\n```\n\n"
            f"Antworte mit JSON:\n"
            f'{{"old_text": "exakt zu ersetzendes Fragment", "new_text": "neues Fragment", "reason": "Begründung"}}'
        )

        raw = await _llm_call(
            system_prompt=(
                "Du bist ein Python-Experte. Antworte NUR mit JSON, kein Markdown."
            ),
            user_prompt=prompt,
        )
        data = _extract_json(raw)
        if not data:
            return {**proposal, "status": "error", "error": f"LLM kein JSON: {raw[:300]}"}

        proposal["target_files"] = {
            target_file: json.dumps(data, ensure_ascii=False),
        }
        proposal["code_fix_meta"] = data

    save_proposal(proposal)
    return proposal


# ─── Phase 3: VALIDIERUNG ─────────────────────────────────────────────────────

def _abdruck(proposal: dict) -> str:
    """Abdruck des Inhalts, den eine Pruefung freigegeben hat.

    ``apply_proposal`` wendet nur an, wenn der Vorschlag noch GENAU diesen Inhalt
    traegt – ein nach der Pruefung veraenderter Vorschlag (Datei unter
    data/learnings/proposals, neuer Aufruf von propose) ist ungeprueft."""
    import hashlib
    kern = {
        "type": proposal.get("type", ""),
        "skill_name": proposal.get("skill_name", ""),
        "target_files": proposal.get("target_files", {}),
        "code_fix_meta": proposal.get("code_fix_meta", {}),
    }
    return hashlib.sha256(
        json.dumps(kern, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


_SKILL_NAME_RE = re.compile(r"[a-z0-9_]{1,64}")
_SELF_PATCH_ZIEL = "skills/cognitive_evolution/engine.py"


def _unter(rel_path, basis: Path) -> "tuple[str, ...] | None":
    """Teile von ``rel_path`` relativ zu ``basis`` – am AUFGELOESTEN Pfad (faengt
    ``..``, absolute Pfade und Verweise) – oder None, wenn er hinausfuehrt."""
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path:
        return None
    try:
        teile = (PROJECT_ROOT / rel_path).resolve().relative_to(basis.resolve()).parts
    except (OSError, ValueError):
        return None
    return teile or None


def ziele_pruefen(proposal: dict) -> list[str]:
    """Fehler in den Zielen eines Vorschlags – leer = alle Ziele zulaessig.

    Mythos P6 (2026-12-07): ``target_files`` kam ungeprueft aus der Datei; die
    Pruefung las jede genannte Datei (``data/.secret_key``) und gab sie dem
    Pruefmodell, die Anwendung haette sie geschrieben. Je Typ ist nur der
    Bereich erlaubt, den ``propose`` selbst erzeugt."""
    typ = proposal.get("type", "")
    ziele = proposal.get("target_files")
    if not isinstance(ziele, dict) or not ziele:
        return ["Keine Zieldateien im Proposal."]
    fehler = []
    if typ == "new_skill":
        name = proposal.get("skill_name", "")
        if not isinstance(name, str) or not _SKILL_NAME_RE.fullmatch(name):
            return [f"Ungültiger Skill-Name: {str(name)[:40]!r}"]
        for rel in ziele:
            teile = _unter(rel, SKILLS_DIR / name)
            if teile is None:
                fehler.append(f"{str(rel)[:120]}: liegt nicht unter skills/{name}/")
    elif typ == "self_patch":
        for rel in ziele:
            # Genau der Schluessel, den _apply_self_patch liest – jede andere
            # Schreibweise waere ein Ziel, das geprueft, aber nie geschrieben wird.
            if rel != _SELF_PATCH_ZIEL:
                fehler.append(f"{str(rel)[:120]}: self_patch ändert nur {_SELF_PATCH_ZIEL}")
    elif typ == "instruction":
        for rel in ziele:
            teile = _unter(rel, PROJECT_ROOT / "data" / "instructions")
            if teile is None or len(teile) != 1 or not teile[0].endswith(".md"):
                fehler.append(f"{str(rel)[:120]}: Instruktionen nur als data/instructions/<name>.md")
    elif typ == "code_fix":
        if len(ziele) != 1:
            fehler.append("code_fix ändert genau eine Datei.")
        from backend.tools.reflection import _code_fix_pfad
        for rel in ziele:
            if not isinstance(rel, str) or _code_fix_pfad(rel) is None:
                fehler.append(f"{str(rel)[:120]}: für Code-Fixes nicht freigegeben")
    else:
        fehler.append(f"Unbekannter Typ: {str(typ)[:40]!r}")
    return fehler


def _pruef_aenderungen(proposal: dict) -> list[tuple[str, str, str]]:
    """Je Datei (datei, vorher, nachher) – was die Anwendung wirklich schreibt."""
    aenderungen = []
    meta = proposal.get("code_fix_meta") or {}
    for rel_path, content in (proposal.get("target_files") or {}).items():
        if proposal.get("type") == "code_fix" and meta:
            # Bei code_fix steht im Inhalt das Meta-JSON; ersetzt wird old_text
            aenderungen.append((rel_path, str(meta.get("old_text", "")),
                                str(meta.get("new_text", ""))))
            continue
        vorher = ""
        try:
            ziel = PROJECT_ROOT / rel_path
            if ziel.is_file():
                vorher = ziel.read_text(encoding="utf-8")
        except Exception:
            vorher = ""
        aenderungen.append((rel_path, vorher, str(content)))
    return aenderungen


async def validate_proposal(proposal: dict) -> dict:
    """Validiert ein Proposal: Syntax-Check + LLM-Sicherheitsprüfung.

    FAIL-CLOSED (Pentest F-03): bis 2026-12-03 galt ein Vorschlag als genehmigt,
    wenn die Modellpruefung nicht erreichbar oder ihre Antwort nicht lesbar war,
    und gesehen hat sie nur 4000 Zeichen Code. Jetzt entscheidet
    ``selbstaenderung_pruefung.pruefen`` ueber den vollstaendigen Diff; jeder
    Fehlschlag ist eine Ablehnung, und der Vermerk ist an den Inhalt gebunden.

    Gibt das aktualisierte Proposal zurück.
    """
    validation = {
        "syntax_ok": True,
        "syntax_errors": [],
        "llm_approved": False,
        "llm_note": "",
        "validated_at": datetime.now().isoformat(timespec="seconds"),
    }

    # ── 0. Ziele (Mythos P6): VOR jedem Lesen – sonst ginge eine beliebige
    # Dienstdatei als "vorher" an das Pruefmodell.
    ziel_fehler = ziele_pruefen(proposal)
    if ziel_fehler:
        validation["syntax_ok"] = False
        validation["syntax_errors"] = ziel_fehler
        validation["llm_note"] = "Nicht geprüft: unzulässige Zieldateien."
        proposal["validation"] = validation
        proposal["status"] = "validation_failed"
        save_proposal(proposal)
        return proposal

    target_files: dict = proposal.get("target_files", {})

    # ── 1. Syntax-Check aller .py-Dateien ─────────────────────────────────────
    meta = proposal.get("code_fix_meta") or {}
    for file_path, content in target_files.items():
        if not file_path.endswith(".py"):
            continue
        if proposal.get("type") == "code_fix" and meta:
            # Bei code_fix ist nur ein Ausschnitt bekannt – geprueft wird die
            # ganze Datei in ReflectionTool._apply_code_fix vor dem Schreiben.
            continue
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".py", mode="w",
                                             encoding="utf-8", delete=False) as tmp:
                tmp_path = tmp.name
                tmp.write(content)
            py_compile.compile(tmp_path, doraise=True)
        except py_compile.PyCompileError as e:
            validation["syntax_ok"] = False
            validation["syntax_errors"].append(f"{file_path}: {e}")
        except Exception as e:
            # Pruefung nicht moeglich = nicht bestanden (fail-closed)
            validation["syntax_ok"] = False
            validation["syntax_errors"].append(f"{file_path} (check-fehler): {e}")
        finally:
            if tmp_path:
                try:
                    import os
                    os.unlink(tmp_path)
                except Exception:
                    pass

    # ── 2. LLM-Sicherheitsprüfung (fail-closed) ───────────────────────────────
    from backend import selbstaenderung_pruefung as _sp
    art = "text" if proposal.get("type") == "instruction" else "code"
    grund = f"{proposal.get('goal', '')} (Typ: {proposal.get('type', '')})"
    approved, note = await _sp.pruefen(art, _pruef_aenderungen(proposal), grund, _llm_call)
    validation["llm_approved"] = approved is True
    validation["llm_note"] = note

    validation["abdruck"] = _abdruck(proposal)
    proposal["validation"] = validation
    proposal["status"] = "validated" if (
        validation["syntax_ok"] and validation["llm_approved"]
    ) else "validation_failed"

    save_proposal(proposal)
    return proposal


# ─── Phase 4: ANWENDEN ────────────────────────────────────────────────────────

async def apply_proposal(proposal: dict, force: bool = False) -> str:
    """Wendet ein validiertes Proposal an.

    force=True überspringt die Validated-Prüfung (nur bei expliziter Nutzer-Anfrage).
    """
    status = proposal.get("status", "")
    if status not in ("validated", "proposed", "validation_failed") and not force:
        return f"❌ Proposal hat Status '{status}' – kann nicht angewendet werden."

    # Ungeprueft gibt es nicht (Pentest F-03): bis 2026-12-03 liess sich ein
    # Vorschlag im Status 'proposed' ohne jede Pruefung anwenden.
    if status == "proposed" and not force:
        return (
            f"❌ Proposal ist noch nicht geprüft – zuerst "
            f"evolution_validate(proposal_id=\"{proposal.get('id', '')}\")."
        )
    if status == "validated" and not force and (
            (proposal.get("validation") or {}).get("abdruck") != _abdruck(proposal)):
        return (
            "❌ Proposal wurde nach der Prüfung verändert – der Prüfvermerk gilt nicht "
            "mehr. Erneut evolution_validate ausführen."
        )

    if status == "validation_failed" and not force:
        v = proposal.get("validation", {})
        return (
            f"❌ Validierung fehlgeschlagen – Anwendung abgebrochen.\n"
            f"Syntax-Fehler: {v.get('syntax_errors', [])}\n"
            f"LLM-Note: {v.get('llm_note', '')}\n\n"
            f"Nutze force=true um trotzdem anzuwenden (auf eigene Gefahr)."
        )

    # Zieldateien gelten auch mit force (Mythos P6): force ueberspringt das
    # Urteil der Pruefung, nicht die Grenze, WOHIN geschrieben wird.
    ziel_fehler = ziele_pruefen(proposal)
    if ziel_fehler:
        return "❌ Unzulässige Zieldateien – nicht angewendet:\n" + "\n".join(ziel_fehler)

    scope = proposal.get("type", "")
    results = []

    from backend import code_schutz
    if scope in ("new_skill", "self_patch", "code_fix") and code_schutz.gesperrt():
        # Haertung D3: der Dienst darf seinen eigenen Code nicht aendern. Der
        # Vorschlag bleibt liegen und laesst sich nach dem Ausschalten anwenden.
        return f"❌ {code_schutz.MELDUNG}"

    if scope == "new_skill":
        results.append(await _apply_new_skill(proposal))

    elif scope == "self_patch":
        results.append(await _apply_self_patch(proposal))

    elif scope == "instruction":
        results.append(await _apply_instruction_proposal(proposal))

    elif scope == "code_fix":
        results.append(await _apply_code_fix_proposal(proposal))

    else:
        return f"❌ Unbekannter scope: '{scope}'"

    # Status aktualisieren
    proposal["status"] = "applied"
    proposal["applied_at"] = datetime.now().isoformat(timespec="seconds")
    save_proposal(proposal)

    # Evolution-Log
    _log_evolution({
        "id": proposal["id"],
        "timestamp": proposal["applied_at"],
        "type": scope,
        "goal": proposal.get("goal", ""),
        "skill_name": proposal.get("skill_name", ""),
        "result": results[0][:200] if results else "",
    })

    return "\n".join(results)


async def _apply_new_skill(proposal: dict) -> str:
    """Schreibt Skill-Dateien und lädt den Skill dynamisch."""
    skill_name = proposal.get("skill_name", "")
    if not skill_name:
        return "❌ Kein skill_name im Proposal."

    skill_dir = SKILLS_DIR / skill_name
    skill_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for rel_path, content in proposal.get("target_files", {}).items():
        target = PROJECT_ROOT / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(rel_path)

        # Deploy in den Service-Pfad (falls nicht schon die Quelle)
        deploy_target = _SERVICE_ROOT / rel_path
        if _SERVICE_ROOT.exists() and deploy_target.resolve() != target.resolve():
            try:
                deploy_target.parent.mkdir(parents=True, exist_ok=True)
                deploy_target.write_text(content, encoding="utf-8")
            except Exception:
                pass  # Deploy-Fehler sind nicht kritisch

    # Skill-Code verifizieren (temporärer SkillLoader – registriert nicht beim laufenden Agent)
    load_result = ""
    try:
        from backend.skills.loader import SkillLoader
        _tmp_loader = SkillLoader()
        tools = _tmp_loader.load_skill(skill_name)
        load_result = f"✅ Skill-Code syntaktisch korrekt ({len(tools)} Tools). In Jarvis-Einstellungen → Skills aktivieren."
    except Exception as e:
        load_result = (
            f"⚠️ Skill-Dateien geschrieben, aber Code-Verifikation fehlgeschlagen: {e}\n"
            f"→ Generierten Code prüfen, dann in Jarvis-Einstellungen → Skills manuell aktivieren."
        )

    return (
        f"✅ Neuer Skill '{skill_name}' erstellt:\n"
        f"  Dateien: {', '.join(written)}\n"
        f"  {load_result}\n"
        f"  → Skill in Jarvis-Einstellungen aktivieren falls nötig."
    )


async def _apply_self_patch(proposal: dict) -> str:
    """Ersetzt engine.py und lädt sie via importlib.reload() neu."""
    new_engine = proposal.get("target_files", {}).get(
        "skills/cognitive_evolution/engine.py", ""
    )
    if not new_engine:
        return "❌ Kein engine.py-Inhalt im Proposal."

    engine_path = SELF_DIR / "engine.py"

    # Backup
    bak = engine_path.with_suffix(".py.bak")
    if engine_path.exists():
        shutil.copy2(str(engine_path), str(bak))

    # Schreiben
    engine_path.write_text(new_engine, encoding="utf-8")

    # Deploy in den Service-Pfad (falls nicht schon die Quelle)
    deploy = _SERVICE_ROOT / "skills" / "cognitive_evolution" / "engine.py"
    if deploy.parent.exists() and deploy.resolve() != engine_path.resolve():
        try:
            deploy.write_text(new_engine, encoding="utf-8")
        except Exception:
            pass

    # Reload
    module_key = "skills.cognitive_evolution.engine"
    try:
        if module_key in sys.modules:
            del sys.modules[module_key]
        # Auch parent-Module aus Cache entfernen
        for k in list(sys.modules.keys()):
            if k.startswith("skills.cognitive_evolution"):
                del sys.modules[k]
        import importlib.util
        spec = importlib.util.spec_from_file_location(module_key, str(engine_path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[module_key] = mod
        spec.loader.exec_module(mod)
        return (
            f"✅ engine.py ersetzt + neu geladen (importlib.reload).\n"
            f"Backup: {bak.name}\n"
            f"Skill läuft jetzt mit verbessertem Code."
        )
    except Exception as e:
        # Rollback bei Fehler
        if bak.exists():
            shutil.copy2(str(bak), str(engine_path))
        return f"❌ Reload fehlgeschlagen, Rollback durchgeführt: {e}"


async def _apply_instruction_proposal(proposal: dict) -> str:
    """Wendet Instruktions-Änderung via ReflectionTool an."""
    try:
        from backend.tools.reflection import ReflectionTool
        rf = ReflectionTool()
        for rel_path, content in proposal.get("target_files", {}).items():
            fname = Path(rel_path).name
            result = await rf._apply_instruction(
                file=fname,
                old_text="",
                new_text=content,
                reason=proposal.get("goal", "Evolution-Vorschlag"),
            )
            return result
    except Exception as e:
        return f"❌ Instruktions-Apply fehlgeschlagen: {e}"
    return "❌ Keine Instruktionsdatei im Proposal."


async def _apply_code_fix_proposal(proposal: dict) -> str:
    """Delegiert Code-Fix an ReflectionTool._apply_code_fix()."""
    meta = proposal.get("code_fix_meta", {})
    if not meta:
        return "❌ Kein code_fix_meta im Proposal."

    target_file = next(iter(proposal.get("target_files", {}).keys()), "")
    if not target_file:
        return "❌ Kein target_file im Proposal."

    try:
        from backend.tools.reflection import ReflectionTool
        rf = ReflectionTool()
        result = await rf._apply_code_fix(
            file=target_file,
            old_text=meta.get("old_text", ""),
            new_text=meta.get("new_text", ""),
            reason=meta.get("reason", proposal.get("goal", "")),
            restart_service=False,
        )
        return result
    except Exception as e:
        return f"❌ Code-Fix fehlgeschlagen: {e}"


# ─── Self-Reload ──────────────────────────────────────────────────────────────

async def self_reload() -> str:
    """Lädt engine.py neu ohne Service-Restart."""
    engine_path = SELF_DIR / "engine.py"
    module_key = "skills.cognitive_evolution.engine"
    try:
        for k in list(sys.modules.keys()):
            if k.startswith("skills.cognitive_evolution"):
                del sys.modules[k]
        import importlib.util
        spec = importlib.util.spec_from_file_location(module_key, str(engine_path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[module_key] = mod
        spec.loader.exec_module(mod)
        return "✅ engine.py neu geladen."
    except Exception as e:
        return f"❌ Reload fehlgeschlagen: {e}"
