"""Reflection Tool – Meta-kognitives Selbstverbesserungs-System fuer Jarvis.

Dreiphasen-Analyse nach jedem erkannten Fehler:
  1. DIAGNOSE  – Was ist der Fehler?
  2. ROOT CAUSE – Wie entstand er?
  3. PRÄVENTION – Wie wäre er zu vermeiden?

Jarvis darf sich selbst vollstaendig anpassen: Instruktionen, Code, Memory, Knowledge.
Genehmigt durch Benutzer am 2026-05-10.
"""

import asyncio
import json

from backend import atomar as _atomar  # atomar + fail-closed (Code-Review 2026-10-18)
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.tools.base import BaseTool

# ─── Verzeichnisse ────────────────────────────────────────────────────────────

PROJECT_ROOT    = Path(__file__).parent.parent.parent
LEARNINGS_DIR   = PROJECT_ROOT / "data" / "learnings"
REPORTS_DIR     = LEARNINGS_DIR / "reports"
PROPOSALS_DIR   = LEARNINGS_DIR / "proposals"
INDEX_FILE      = LEARNINGS_DIR / "index.json"
INSTRUCTIONS_DIR = PROJECT_ROOT / "data" / "instructions"

# Service-Pfad – einziges Deploy-Ziel (der fruehere Zweitpfad
# /home/jarvis/jarvis wurde 2026-07-17 abgeschafft)
_SERVICE_ROOT = Path("/opt/jarvis")

# Locking fuer parallele Sub-Agent-Zugriffe
_lock = threading.Lock()

# ─── Konstanten ───────────────────────────────────────────────────────────────

CATEGORIES = ["whatsapp", "memory", "tool", "instruction", "code", "knowledge", "allgemein"]
SEVERITIES  = ["niedrig", "mittel", "hoch"]
STATUSES    = ["offen", "korrigiert", "verifiziert"]


# ─── Hilfsfunktionen ─────────────────────────────────────────────────────────

def _ensure_dirs():
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)


def _load_index() -> dict:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"reports": [], "patterns": {}}


def _save_index(index: dict):
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    _atomar.schreiben(INDEX_FILE, index)  # atomar (Code-Review 2026-10-18)


def _slug(text: str) -> str:
    """Erzeugt einen URL-freundlichen Slug aus Text."""
    s = re.sub(r'[^a-zA-Z0-9äöüÄÖÜß\s]', '', text.lower())
    s = re.sub(r'\s+', '-', s.strip())
    return s[:40]


def _report_filename(title: str) -> str:
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M")
    return f"{ts}_{_slug(title)}.md"


def _deploy_file(local_path: Path, relative: str):
    """Schreibt eine Datei in den Service-Pfad – ausser der laufende Prozess
    arbeitet ohnehin schon daraus (dann ist die Quelle bereits das Ziel)."""
    target = _SERVICE_ROOT / relative
    try:
        if target.resolve() == local_path.resolve():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(local_path), str(target))
    except Exception:
        pass  # Deploy optional (z.B. lokale Entwicklungsumgebung)


def _try_notify_whatsapp(message: str):
    """Sendet optional eine WhatsApp-Nachricht an den Benutzer (non-blocking)."""
    try:
        import httpx
        # Bridge direkt aufrufen (localhost, kein Auth)
        # Nummer aus Memory oder Umgebung lesen
        import os
        number = os.environ.get("WA_OWNER_NUMBER", "")
        if not number:
            # Aus settings.json lesen
            settings_file = PROJECT_ROOT / "data" / "settings.json"
            if settings_file.exists():
                s = json.loads(settings_file.read_text(encoding="utf-8"))
                number = s.get("whatsapp_owner_number", "")
        if not number:
            return
        # Feuer-und-vergess (kein await, laeuft in eigenem Thread)
        def _send():
            try:
                import requests
                from backend import wa_bruecke as _wa_bruecke
                from backend.tools.whatsapp import BRIDGE_URL
                # Bis 2026-10-18 "/api/send" – den Pfad kennt die Bridge nicht,
                # und der Fehler verschwand im except: KEINE dieser Meldungen
                # kam je an (Code-Review).
                from backend import dlp
                requests.post(
                    f"{BRIDGE_URL}/send",
                    json={"to": number, "message": dlp.text(message, "whatsapp")},
                    headers=_wa_bruecke.kopf(),
                    timeout=3,
                )
            except Exception:
                pass
        threading.Thread(target=_send, daemon=True).start()
    except Exception:
        pass


def _validate_python(filepath: Path) -> tuple[bool, str]:
    """Prüft Python-Syntax via py_compile. Gibt (ok, fehlermeldung) zurück."""
    try:
        result = subprocess.run(
            ["python3", "-m", "py_compile", str(filepath)],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0:
            return True, ""
        return False, (result.stderr or result.stdout).strip()
    except Exception as e:
        return False, str(e)


async def _llm_urteil(system_prompt: str, prompt: str) -> str:
    """Ein Aufruf an das Modell des LAUFENDEN Agenten (Rolle/Benutzerwahl),
    global nur als Rueckfall – siehe llm.provider_fuer_lauf. Fehler WERFEN:
    die Pruefung wertet jeden davon als Ablehnung."""
    from backend.config import config
    from backend.llm import provider_fuer_lauf

    class _Part:
        def __init__(self, t):
            self.text = t
            self.function_call = None
            self.function_response = None

    class _Content:
        def __init__(self, t):
            self.role = "user"
            self.parts = [_Part(t)]

    try:
        from google.genai import types as _gt
        inhalt = _gt.Content(role="user", parts=[_gt.Part.from_text(text=prompt)])
    except ImportError:
        inhalt = _Content(prompt)

    provider, _pf_model = provider_fuer_lauf()
    response = await provider.generate_response(
        model=_pf_model or config.current_model or "gemini-2.0-flash",
        system_prompt=system_prompt,
        contents=[inhalt],
        tools=None,
    )
    return "".join(p.text for p in (response.parts or []) if getattr(p, "text", None)).strip()


async def _validate_with_llm(
    file: str,
    vorher: str,
    nachher: str,
    reason: str,
    is_code: bool = True,
) -> tuple[bool, str]:
    """Prueft eine Selbstaenderung vor dem Schreiben. Gibt (approved, begruendung).

    FAIL-CLOSED (Pentest F-03): bis 2026-12-03 stand hier "Fail-open: Bei Fehler
    oder Timeout wird genehmigt" – jeder Fehler der Pruefung gab die Aenderung
    frei, und gesehen hat die Pruefung nur die ersten 2000 Zeichen der GANZEN
    neuen Datei. Jetzt entscheidet ``selbstaenderung_pruefung.pruefen`` ueber den
    vollstaendigen Diff; jeder Fehlschlag ist eine Ablehnung.
    """
    from backend import selbstaenderung_pruefung as _sp
    return await _sp.pruefen(
        "code" if is_code else "text", [(file, vorher, nachher)], reason, _llm_urteil)


# Code-Fixes nur hier – nicht in data/ (Einstellungen, Geheimnisse), nicht in
# .git, venv, deploy (laeuft teils als root) und nicht im Broker-Code (auf DEV
# mit QUELLE=lokal baut der Broker seine root-Kopie aus /opt/jarvis).
_CODE_FIX_BEREICHE = ("backend", "skills", "frontend")
_CODE_FIX_GESPERRT = (("backend", "broker"),)

_INSTRUKTION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.md")


def _instruktion_pfad(file: str) -> Optional[Path]:
    """Pfad einer Anweisungsdatei – nur direkt in data/instructions, sonst None.

    Bis 2026-12-03 ``INSTRUCTIONS_DIR / file`` ohne Pruefung: ``../settings.json``
    oder ``../../.env`` fuehrten aus dem Ordner heraus, und einzige Schranke war die
    (fail-open) Modellpruefung."""
    if not _INSTRUKTION_NAME.fullmatch(file or ""):
        return None
    pfad = INSTRUCTIONS_DIR / file
    try:
        if pfad.resolve().parent != INSTRUCTIONS_DIR.resolve():
            return None
    except OSError:
        return None
    return pfad


def _code_fix_pfad(file: str) -> Optional[Path]:
    """Pfad einer Code-Datei fuer einen Code-Fix – nur in den erlaubten Bereichen.

    EINE Schranke am AUFGELOESTEN Pfad: sie faengt ``..``, absolute Pfade
    (``PROJECT_ROOT / "/etc/x"`` ist ``/etc/x``) und Verweise in einem Zug."""
    if not file:
        return None
    pfad = PROJECT_ROOT / file
    try:
        echt = pfad.resolve()
        wurzel = PROJECT_ROOT.resolve()
        rel = echt.relative_to(wurzel).parts
    except (OSError, ValueError):
        return None
    if not rel or rel[0] not in _CODE_FIX_BEREICHE or any(
            rel[:len(g)] == g for g in _CODE_FIX_GESPERRT):
        return None
    return pfad


def _report_pfad(report_id: str) -> Optional[Path]:
    """Pfad eines Lernberichts – nur ein Name direkt in REPORTS_DIR, sonst None.

    ANLASS (Mythos P20, 2026-12-07): ``REPORTS_DIR / report_id`` ohne Pruefung –
    ``../../instructions/tools.md`` haengte Text an eine Anweisungsdatei an, an der
    Modellpruefung von ``apply_instruction`` vorbei. EINE Schranke am AUFGELOESTEN
    Pfad (wie ``_code_fix_pfad``): sie faengt ``..``, absolute Pfade, Unterordner und
    Verweise nach draussen in einem Zug; dazu nur ``.md``."""
    rid = str(report_id or "")
    if not rid.endswith(".md"):
        return None
    pfad = REPORTS_DIR / rid
    try:
        if pfad.resolve().parent != REPORTS_DIR.resolve():
            return None
    except (OSError, ValueError):
        return None
    return pfad


# ─── Haupt-Tool ──────────────────────────────────────────────────────────────

class ReflectionTool(BaseTool):
    """Meta-kognitives Selbstverbesserungs-System: Fehler analysieren, lernen, Jarvis verbessern."""

    @property
    def name(self) -> str:
        return "reflection"

    @property
    def description(self) -> str:
        return (
            "Meta-kognitives Selbstverbesserungs-Tool fuer Jarvis. "
            "Analysiert Fehler in drei Phasen (Was/Warum/Wie vermeiden), "
            "schreibt strukturierte Lernberichte, korrigiert Memory, "
            "passt Instruktionen an und fuehrt Code-Fixes durch. "
            "Jarvis darf sich damit vollstaendig selbst verbessern.\n"
            "Aktionen: create_report | find_pattern | list_reports | update_report | "
            "apply_instruction | apply_code_fix | sweep_memory | get_stats"
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "create_report",
                        "find_pattern",
                        "list_reports",
                        "update_report",
                        "apply_instruction",
                        "apply_code_fix",
                        "sweep_memory",
                        "get_stats",
                    ],
                    "description": "Auszufuehrende Aktion."
                },
                # create_report
                "title": {"type": "string", "description": "Kurztitel des Fehlers."},
                "category": {
                    "type": "string",
                    "enum": CATEGORIES,
                    "description": "Fehlerkategorie."
                },
                "severity": {
                    "type": "string",
                    "enum": SEVERITIES,
                    "description": "Schweregrad."
                },
                "error_description": {"type": "string", "description": "Was genau passiert ist (Phase 1: DIAGNOSE)."},
                "root_cause": {"type": "string", "description": "Warum es passiert ist (Phase 2: ROOT CAUSE). Muss konkret sein."},
                "immediate_fixes": {"type": "string", "description": "Was bereits korrigiert wurde."},
                "prevention": {"type": "string", "description": "Konkrete Massnahmen zur Vermeidung (Phase 3: PRAEVENTION)."},
                "tags": {"type": "string", "description": "Kommagetrennte Tags fuer Mustererkennung (z.B. 'validation-missing,tool-limitation')."},
                # find_pattern
                "keywords": {"type": "string", "description": "Schluesselwoerter fuer Muster-Suche."},
                # update_report
                "report_id": {"type": "string", "description": "Dateiname des Reports (ohne Pfad)."},
                "new_status": {"type": "string", "enum": STATUSES, "description": "Neuer Status."},
                "status_note": {"type": "string", "description": "Kommentar zur Statusaenderung."},
                # apply_instruction
                "file": {"type": "string", "description": "Instruktionsdatei (z.B. 'tools.md') oder Code-Datei (z.B. 'backend/tools/whatsapp.py')."},
                "old_text": {"type": "string", "description": "Zu ersetzender Text (exakter Match)."},
                "new_text": {"type": "string", "description": "Ersatztext oder neuer Inhalt."},
                "append_after": {"type": "string", "description": "Fuer apply_instruction: Text nach dem der neue Inhalt eingefuegt wird. Leer = ans Ende anhaengen."},
                # apply_code_fix
                "reason": {"type": "string", "description": "Begruendung fuer den Code-Fix (wird ins Log geschrieben)."},
                "restart_service": {"type": "boolean", "description": "Service nach Code-Fix neu starten (nur fuer Backend-Dateien)."},
            },
            "required": ["action"]
        }

    async def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "")
        with _lock:
            _ensure_dirs()
            if action == "create_report":
                return self._create_report(**kwargs)
            elif action == "find_pattern":
                return self._find_pattern(**kwargs)
            elif action == "list_reports":
                return self._list_reports(**kwargs)
            elif action == "update_report":
                return self._update_report(**kwargs)
            elif action == "apply_instruction":
                return await self._apply_instruction(**kwargs)
            elif action == "apply_code_fix":
                return await self._apply_code_fix(**kwargs)
            elif action == "sweep_memory":
                return await self._sweep_memory()
            elif action == "get_stats":
                return self._get_stats()
            return f"❌ Unbekannte Aktion: {action}"

    # ─── create_report ────────────────────────────────────────────────────────

    def _create_report(self, **kwargs) -> str:
        title             = kwargs.get("title", "").strip()
        category          = kwargs.get("category", "allgemein")
        severity          = kwargs.get("severity", "niedrig")
        error_description = kwargs.get("error_description", "").strip()
        root_cause        = kwargs.get("root_cause", "").strip()
        immediate_fixes   = kwargs.get("immediate_fixes", "").strip()
        prevention        = kwargs.get("prevention", "").strip()
        tags_raw          = kwargs.get("tags", "")

        if not title or not error_description or not root_cause:
            return "❌ title, error_description und root_cause sind Pflicht."

        tags = [t.strip().lower() for t in tags_raw.split(",") if t.strip()]
        if category not in tags:
            tags.insert(0, category)

        now = datetime.now()
        filename = _report_filename(title)
        filepath = REPORTS_DIR / filename

        # ── Muster-Check: gibt es schon aehnliche Berichte? ──────────────────
        pattern_note = ""
        existing = self._find_pattern_raw(tags=tags, keywords=error_description[:100])
        if existing:
            pattern_note = f"\n> ⚠️ Aehnliches Muster bekannt: {', '.join(existing[:2])}\n"

        # ── Markdown-Bericht schreiben ─────────────────────────────────────
        content = f"""# Lernbericht: {title}

**Datum:** {now.strftime('%Y-%m-%d %H:%M')}
**Kategorie:** {category}
**Schweregrad:** {severity}
**Status:** offen
**Tags:** {', '.join(f'`{t}`' for t in tags)}
{pattern_note}
---

## Phase 1: DIAGNOSE – Was ist der Fehler?

{error_description}

## Phase 2: ROOT CAUSE – Wie entstand er?

{root_cause}

## Phase 3: PRÄVENTION – Wie wäre er zu vermeiden?

{prevention}

---

## Sofort-Korrekturen

{immediate_fixes or '_(keine sofortigen Korrekturen vermerkt)_'}

## Status-Verlauf

- {now.strftime('%Y-%m-%d %H:%M')}: Erkannt und dokumentiert
"""
        filepath.write_text(content, encoding="utf-8")

        # ── Index aktualisieren ────────────────────────────────────────────
        index = _load_index()
        entry = {
            "id": filename,
            "title": title,
            "category": category,
            "severity": severity,
            "status": "offen",
            "tags": tags,
            "date": now.isoformat(),
        }
        index["reports"].insert(0, entry)
        # Muster-Index: jeder Tag → Liste von Report-IDs
        for tag in tags:
            index["patterns"].setdefault(tag, [])
            if filename not in index["patterns"][tag]:
                index["patterns"][tag].append(filename)
        _save_index(index)

        # ── Optional WhatsApp bei hohem Schweregrad ─────────────────────────
        if severity == "hoch":
            _try_notify_whatsapp(
                f"🔴 Jarvis Lernbericht ({severity}): {title}\n"
                f"Root Cause: {root_cause[:200]}\n"
                f"Prävention: {prevention[:200]}"
            )
        elif severity == "mittel":
            _try_notify_whatsapp(
                f"🟡 Jarvis hat etwas gelernt: {title}\n{prevention[:300]}"
            )

        msg = f"✅ Lernbericht erstellt: {filename}"
        if existing:
            msg += f"\n⚠️ Aehnliche Berichte gefunden: {', '.join(existing[:3])}"
        return msg

    # ─── find_pattern ─────────────────────────────────────────────────────────

    def _find_pattern_raw(self, tags: list[str], keywords: str = "") -> list[str]:
        """Gibt eine Liste matchender Report-IDs zurueck."""
        index = _load_index()
        matches: dict[str, int] = {}

        # Tag-basierter Match
        for tag in tags:
            for rid in index["patterns"].get(tag, []):
                matches[rid] = matches.get(rid, 0) + 2  # Tag-Match = 2 Punkte

        # Keyword-Match in Report-Inhalten
        if keywords:
            kw_lower = keywords.lower()
            for report in index["reports"]:
                rid = report["id"]
                rpath = REPORTS_DIR / rid
                if rpath.exists():
                    try:
                        if kw_lower in rpath.read_text(encoding="utf-8").lower():
                            matches[rid] = matches.get(rid, 0) + 1
                    except Exception:
                        pass

        if not matches:
            return []
        return sorted(matches, key=lambda r: -matches[r])

    def _find_pattern(self, **kwargs) -> str:
        tags_raw = kwargs.get("tags", "")
        category = kwargs.get("category", "")
        keywords = kwargs.get("keywords", "")

        tags = [t.strip().lower() for t in tags_raw.split(",") if t.strip()]
        if category:
            tags.append(category.lower())

        matches = self._find_pattern_raw(tags=tags, keywords=keywords)
        if not matches:
            return "🔍 Kein bekanntes Muster gefunden. Neues Muster."

        index = _load_index()
        report_map = {r["id"]: r for r in index["reports"]}

        lines = [f"🔍 {len(matches)} bekannte(s) Muster:\n"]
        for rid in matches[:5]:
            r = report_map.get(rid, {})
            lines.append(
                f"  • [{r.get('severity','?')}] {r.get('title', rid)} "
                f"({r.get('date','?')[:10]}) – Status: {r.get('status','?')}\n"
                f"    Tags: {', '.join(r.get('tags',[]))}"
            )
        return "\n".join(lines)

    # ─── list_reports ─────────────────────────────────────────────────────────

    def _list_reports(self, **kwargs) -> str:
        index = _load_index()
        reports = index.get("reports", [])
        if not reports:
            return "📋 Noch keine Lernberichte vorhanden."

        limit = int(kwargs.get("limit", 10))
        category = kwargs.get("category", "")

        filtered = [r for r in reports if not category or r.get("category") == category]
        lines = [f"📋 {len(filtered)} Lernbericht(e){' (Kategorie: ' + category + ')' if category else ''}:\n"]
        for r in filtered[:limit]:
            sev_icon = {"niedrig": "🟢", "mittel": "🟡", "hoch": "🔴"}.get(r.get("severity", ""), "⚪")
            st_icon  = {"offen": "🔵", "korrigiert": "✅", "verifiziert": "⭐"}.get(r.get("status", ""), "❓")
            lines.append(
                f"  {sev_icon}{st_icon} [{r.get('date','?')[:10]}] {r.get('title','?')}\n"
                f"      {r.get('category','?')} | {', '.join(r.get('tags',[])[:3])}"
            )
        return "\n".join(lines)

    # ─── update_report ────────────────────────────────────────────────────────

    def _update_report(self, **kwargs) -> str:
        report_id  = kwargs.get("report_id", "").strip()
        new_status = kwargs.get("new_status", "").strip()
        note       = kwargs.get("status_note", "").strip()

        if not report_id or not new_status:
            return "❌ report_id und new_status sind Pflicht."

        if new_status not in STATUSES:
            return f"❌ Unbekannter Status: {new_status[:40]} (erlaubt: {', '.join(STATUSES)})"
        rpath = _report_pfad(report_id)
        if rpath is None:
            return "❌ report_id muss ein Dateiname aus list_reports sein (ohne Pfad)."
        if not rpath.is_file():
            return f"❌ Report nicht gefunden: {report_id}"

        content = rpath.read_text(encoding="utf-8")
        # Status-Zeile aktualisieren
        content = re.sub(r'\*\*Status:\*\* \w+', lambda _m: f'**Status:** {new_status}', content)
        # Status-Verlauf anhaengen
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = f"- {now}: Status → {new_status}" + (f" – {note}" if note else "")
        content = content.rstrip() + f"\n{entry}\n"
        rpath.write_text(content, encoding="utf-8")

        # Index synchronisieren
        index = _load_index()
        for r in index["reports"]:
            if r["id"] == report_id:
                r["status"] = new_status
                break
        _save_index(index)

        return f"✅ Report {report_id} → Status: {new_status}"

    # ─── apply_instruction ────────────────────────────────────────────────────

    async def _apply_instruction(self, **kwargs) -> str:
        """Aendert eine Instruktionsdatei in data/instructions/ (mit LLM-Vorab-Validierung)."""
        file         = kwargs.get("file", "").strip()
        old_text     = kwargs.get("old_text", "")
        new_text     = kwargs.get("new_text", "")
        append_after = kwargs.get("append_after", "")
        reason       = kwargs.get("reason", "Reflection-System Instruktions-Update")

        if not file or not new_text:
            return "❌ file und new_text sind Pflicht."

        instr_path = _instruktion_pfad(file)
        if instr_path is None:
            return (f"❌ Ungültige Instruktionsdatei: {file!r} – erlaubt ist nur ein "
                    f"Dateiname (*.md) direkt in data/instructions.")

        if not instr_path.exists():
            # ── LLM-Validierung für neue Datei ─────────────────────────────────
            approved, llm_note = await _validate_with_llm(
                file=file, vorher="", nachher=new_text,
                reason=reason, is_code=False,
            )
            if not approved:
                return f"🛑 LLM-Validierung ABGELEHNT – Datei NICHT erstellt.\n{llm_note}"
            instr_path.write_text(new_text, encoding="utf-8")
            _deploy_instruction(file, instr_path)
            return f"✅ Neue Instruktionsdatei erstellt: {file}\nValidierung: {llm_note}"

        # ── Backup ─────────────────────────────────────────────────────────────
        bak = instr_path.with_suffix(".md.bak")
        shutil.copy2(str(instr_path), str(bak))

        content = instr_path.read_text(encoding="utf-8")

        # ── Vorgeschlagenen neuen Inhalt berechnen ──────────────────────────────
        if old_text:
            if old_text not in content:
                return f"❌ old_text nicht in {file} gefunden. Prüfe exakten Wortlaut."
            proposed = content.replace(old_text, new_text, 1)
        elif append_after:
            if append_after not in content:
                return f"❌ append_after-Marker '{append_after[:50]}' nicht gefunden."
            idx = content.index(append_after) + len(append_after)
            proposed = content[:idx] + "\n" + new_text + content[idx:]
        else:
            proposed = content.rstrip() + "\n\n" + new_text + "\n"

        # ── LLM-Validierung vor dem Schreiben ───────────────────────────────────
        approved, llm_note = await _validate_with_llm(
            file=file, vorher=content, nachher=proposed,
            reason=reason, is_code=False,
        )
        if not approved:
            bak.unlink(missing_ok=True)
            return f"🛑 LLM-Validierung ABGELEHNT – Instruktion NICHT geändert.\n{llm_note}"

        instr_path.write_text(proposed, encoding="utf-8")
        _deploy_instruction(file, instr_path)

        return (
            f"✅ Instruktion {file} aktualisiert und an beide Pfade deployt.\n"
            f"Validierung: {llm_note}"
        )

    # ─── apply_code_fix ───────────────────────────────────────────────────────

    async def apply_code_fix_public(self, **kwargs) -> str:
        return await self._apply_code_fix(**kwargs)

    async def _apply_code_fix(self, **kwargs) -> str:
        """Fuehrt einen Code-Fix durch: Backup → Aenderung → Syntax-Check → Deploy → optional Restart."""
        file     = kwargs.get("file", "").strip()
        old_text = kwargs.get("old_text", "")
        new_text = kwargs.get("new_text", "")
        reason   = kwargs.get("reason", "")
        restart  = kwargs.get("restart_service", False)

        if not file or not new_text:
            return "❌ file und new_text sind Pflicht."
        from backend import code_schutz
        if code_schutz.gesperrt():
            return f"❌ {code_schutz.MELDUNG}"

        filepath = _code_fix_pfad(file)
        if filepath is None:
            return (f"❌ Code-Fix nicht erlaubt für {file!r} – nur Dateien unter "
                    f"{', '.join(b + '/' for b in _CODE_FIX_BEREICHE)} (ohne backend/broker/).")
        if not filepath.exists():
            return f"❌ Datei nicht gefunden: {file}"

        # ── Backup ────────────────────────────────────────────────────────────
        bak = filepath.with_suffix(filepath.suffix + ".reflection_bak")
        shutil.copy2(str(filepath), str(bak))

        content = filepath.read_text(encoding="utf-8")
        original = content

        if old_text:
            if old_text not in content:
                return (
                    f"❌ old_text nicht in {file} gefunden.\n"
                    f"Ersten 100 Zeichen von old_text: {old_text[:100]!r}"
                )
            content = content.replace(old_text, new_text, 1)
        else:
            # Ganzen Dateiinhalt ersetzen
            content = new_text

        # ── Syntax-Check fuer Python-Dateien ─────────────────────────────────
        if filepath.suffix == ".py":
            tmp = filepath.with_suffix(".py.tmp")
            tmp.write_text(content, encoding="utf-8")
            ok, err = await asyncio.to_thread(_validate_python, tmp)
            tmp.unlink(missing_ok=True)
            if not ok:
                bak.unlink(missing_ok=True)
                return f"❌ Syntax-Fehler – Fix NICHT angewendet:\n{err}"

        # ── LLM-Validierung vor dem Schreiben ────────────────────────────────
        approved, llm_note = await _validate_with_llm(
            file=file,
            vorher=original,
            nachher=content,
            reason=reason,
            is_code=(filepath.suffix == ".py"),
        )
        if not approved:
            bak.unlink(missing_ok=True)
            return f"🛑 LLM-Validierung ABGELEHNT – Code-Fix NICHT angewendet.\n{llm_note}"

        # ── Datei schreiben ───────────────────────────────────────────────────
        filepath.write_text(content, encoding="utf-8")

        # ── Deploy in den Service-Pfad (falls nicht schon die Quelle) ────────
        deployed = []
        target = _SERVICE_ROOT / file
        if _SERVICE_ROOT.exists() and target.resolve() != filepath.resolve():
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(filepath), str(target))
                deployed.append(str(_SERVICE_ROOT))
            except Exception as e:
                deployed.append(f"⚠️ {_SERVICE_ROOT}: {e}")

        # ── Aenderung loggen ──────────────────────────────────────────────────
        log_entry = (
            f"## Code-Fix: {file}\n"
            f"Datum: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            f"Grund: {reason}\n"
            f"Backup: {bak.name}\n"
            f"Deployt nach: {', '.join(deployed) or 'nur lokal'}\n"
        )
        log_file = LEARNINGS_DIR / "code_fixes.log"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(log_entry + "\n")

        result = [
            f"✅ Code-Fix angewendet: {file}",
            f"Deployt nach: {', '.join(deployed) or 'nur lokal (Pfade nicht vorhanden)'}",
            f"Backup: {bak.name}",
            f"Validierung: {llm_note}",
        ]

        # ── Service-Restart (verzoegert, non-blocking) ────────────────────────
        if restart and file.startswith("backend/"):
            result.append("🔄 Service-Restart geplant (in 5 Sekunden)...")

            async def _delayed_restart():
                await asyncio.sleep(5)
                try:
                    from backend import broker_client
                    await broker_client.systemctl("restart", "jarvis.service", user="system",
                                                  context=f"Selbst-Reflexion: Code geaendert ({file})")
                except Exception:
                    pass

            asyncio.create_task(_delayed_restart())

        return "\n".join(result)

    # ─── sweep_memory ─────────────────────────────────────────────────────────

    async def _sweep_memory(self) -> str:
        """Validiert Memory-Eintraege auf bekannte Fehlermuster."""
        try:
            from backend.tools.memory import _load_memory_dict
            memory = _load_memory_dict()
        except Exception as e:
            return f"❌ Memory konnte nicht geladen werden: {e}"

        issues: list[str] = []
        suspicious: list[str] = []

        for key, entry in memory.items():
            val = entry.get("value", "") if isinstance(entry, dict) else str(entry)

            # ── Telefonnummern validieren ──────────────────────────────────
            phone_candidates = re.findall(r'\+\d{7,20}', val)
            for num in phone_candidates:
                digits_after_cc = len(re.sub(r'^\+\d{1,3}', '', num))
                if digits_after_cc > 12:
                    suspicious.append(
                        f"  • {key}: Verdächtige Nummer {num} "
                        f"({digits_after_cc} Ziffern nach Ländervorwahl – mögliches Baileys-LID-Artefakt)"
                    )

            # ── URLs validieren (Format-Check, kein HTTP-Request) ──────────
            urls = re.findall(r'https?://[^\s"\']+', val)
            for url in urls:
                if len(url) > 500:
                    suspicious.append(f"  • {key}: Ungewöhnlich lange URL ({len(url)} Zeichen)")

            # ── Veraltete Platzhalter erkennen ─────────────────────────────
            if '{{' in val and '}}' in val:
                issues.append(
                    f"  • {key}: Enthält unaufgelösten Platzhalter: "
                    f"{re.findall(r'\\{{\\{{.*?\\}}\\}}', val)}"
                )

        if not issues and not suspicious:
            return f"✅ Memory-Sweep: {len(memory)} Einträge geprüft, keine Probleme gefunden."

        lines = [f"⚠️ Memory-Sweep: {len(memory)} Einträge, {len(issues)+len(suspicious)} Auffälligkeiten:\n"]
        if suspicious:
            lines.append("Verdächtige Einträge (manuell prüfen):")
            lines.extend(suspicious)
        if issues:
            lines.append("\nFehler (sollten korrigiert werden):")
            lines.extend(issues)
        lines.append(
            "\n→ Nutze memory_manage(action='delete') + memory_manage(action='save') "
            "um falsche Einträge zu korrigieren."
        )
        return "\n".join(lines)

    # ─── get_stats ────────────────────────────────────────────────────────────

    def _get_stats(self) -> str:
        index = _load_index()
        reports = index.get("reports", [])
        patterns = index.get("patterns", {})

        total = len(reports)
        by_cat: dict[str, int] = {}
        by_sev: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for r in reports:
            by_cat[r.get("category", "?")] = by_cat.get(r.get("category", "?"), 0) + 1
            by_sev[r.get("severity", "?")] = by_sev.get(r.get("severity", "?"), 0) + 1
            by_status[r.get("status", "?")] = by_status.get(r.get("status", "?"), 0) + 1

        top_patterns = sorted(
            [(tag, len(ids)) for tag, ids in patterns.items()],
            key=lambda x: -x[1]
        )[:5]

        lines = [
            f"📊 Reflection-Statistiken:",
            f"  Berichte gesamt: {total}",
            f"  Kategorien: {dict(sorted(by_cat.items(), key=lambda x: -x[1]))}",
            f"  Schweregrade: {by_sev}",
            f"  Status: {by_status}",
        ]
        if top_patterns:
            lines.append(f"  Häufigste Muster-Tags: {top_patterns}")

        log_file = LEARNINGS_DIR / "code_fixes.log"
        if log_file.exists():
            fix_count = log_file.read_text(encoding="utf-8").count("## Code-Fix:")
            lines.append(f"  Code-Fixes durchgeführt: {fix_count}")

        return "\n".join(lines)


# ─── Instruktions-Deploy Hilfsfunktion ───────────────────────────────────────

def _deploy_instruction(filename: str, local_path: Path):
    """Deployt eine Instruktionsdatei in den Service-Pfad (falls nicht schon die Quelle)."""
    target = _SERVICE_ROOT / "data" / "instructions" / filename
    try:
        if target.resolve() == local_path.resolve():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(local_path), str(target))
    except Exception:
        pass
