"""Memory Tool – Persistenter Speicher für Fakten und Präferenzen."""

import json
import os

from backend import atomar as _atomar  # atomar + fail-closed (Code-Review 2026-10-18)
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.benutzer import norm_user, pfad_teil
from backend.sandbox import privat_machen
from backend.tools.base import BaseTool

# Memory-Verzeichnis
_DATA_DIR = Path(__file__).parent.parent.parent / "data"

# Legacy-Datei (Rückwärtskompatibilität)
MEMORY_FILE = _DATA_DIR / "memory.json"

# Gedaechtnisse je Benutzer liegen in einem EIGENEN Ordner (Pentest "Hardening"
# F-14, 2026-11-18). Vorher lagen sie als data/memory_<vorname.nachname>.json
# direkt in data/ – das musste fuer die Wissensordner begehbar sein (0755),
# also konnte jedes lokale Konto die Namen auflisten: auf ECHT gemessen 79
# Dateien, 45 Klarnamen, sichtbar fuer das Administrationskonto, nobody und jarvis_sandbox. Die
# Inhalte waren 0640 und blieben zu – die Dateinamen selbst SIND die
# Benutzerliste. Ein 0750-Ordner verbirgt sie vor jedem Konto ausserhalb der
# Dienstgruppe. Bewusst NICHT data/memory: das ist der Notizordner des Skills
# agent_autonomy_kit (Vorgabe memory_dir).
GEDAECHTNIS_NAME = "gedaechtnis"
GEDAECHTNIS_MODUS = 0o750


def gedaechtnis_dir() -> Path:
    """Ordner der Gedaechtnisse je Benutzer. Eine FUNKTION, keine Konstante:
    Tests lenken ``_DATA_DIR`` in einen Sandkasten um – ein beim Import
    berechneter Pfad zeigte dann weiter auf das echte data/."""
    return _DATA_DIR / GEDAECHTNIS_NAME

# Thread-Lock fuer parallelen Zugriff (Sub-Agents laufen in Threads)
_lock = threading.Lock()
_umzug_lock = threading.Lock()

# In-Memory Caches pro Benutzer
_cache: dict | None = None          # Legacy-Alias (zeigt auf "jarvis"-Cache)
_user_caches: dict[str, dict | None] = {}


def _get_memory_path(username: str = "") -> Path:
    """Gibt den Memory-Dateipfad für einen Benutzer zurück.

    Leerer Username / 'jarvis' → Rückwärtskompatibel: data/memory.json
    Andere User → data/gedaechtnis/memory_{pfad_teil}.json (F-14, siehe oben;
    der Altbestand direkt in data/ wird per ``umziehen()`` verschoben).

    ⚠ DER NAME WIRD NORMALISIERT (Fix 2026-09-07). Vorher stand hier ein
    ``re.sub`` auf dem ROHEN Namen: ``firma\\k.schmidt`` ergab
    ``memory_firma_k_schmidt.json`` und ``k.schmidt`` daneben
    ``memory_k_schmidt.json`` – ZWEI Gedaechtnisse fuer einen Menschen,
    und welches er bekam, hing daran, wie er sich angemeldet hat. Die
    Zusammenfuehrung des Altbestands macht ``benutzer_migration``.
    """
    if not username or norm_user(username) == "jarvis":
        return MEMORY_FILE
    return gedaechtnis_dir() / f"memory_{pfad_teil(username)}.json"


def _ordner_bereit() -> Path:
    """Legt ``data/gedaechtnis`` mit 0750 an bzw. zieht den Modus nach.

    ``mkdir(mode=...)`` haengt an der umask, deshalb danach ausdruecklich
    ``chmod``. Laeuft der Aufrufer als root (Wartungsskript, Probe), bekommt
    der Ordner den Eigentuemer von ``data/`` – ein root-eigener Ordner liesse
    den Dienst danach kein Gedaechtnis mehr schreiben.
    """
    d = gedaechtnis_dir()
    if not d.is_dir():
        d.mkdir(mode=GEDAECHTNIS_MODUS, exist_ok=True)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            st = _DATA_DIR.stat()
            os.chown(d, st.st_uid, st.st_gid)
    if (d.stat().st_mode & 0o777) != GEDAECHTNIS_MODUS:
        try:
            os.chmod(d, GEDAECHTNIS_MODUS)
        except OSError:
            pass                  # fremder Eigentuemer: harden_data_dirs meldet es
    return d


def umziehen() -> dict:
    """Verschiebt den Altbestand ``data/memory_*`` nach ``data/gedaechtnis/``.

    Idempotent, gedacht fuer den Dienststart (vor ``benutzer_migration`` und vor
    dem ersten Laden). Erfasst Original, ``.bak`` und Handsicherungen
    (``.bak-<zeit>``) – sie tragen dieselben Daten und denselben Namen.
    ``data/memory.json`` (Gedaechtnis des Dienstes, kein Benutzername) bleibt.

    Liegt am Ziel schon eine Datei gleichen Namens: bei gleichem Inhalt wird
    die Altkopie entfernt, sonst als ``<name>.vor-umzug-<zeit>`` IM Ordner
    abgelegt – das Ziel gewinnt (es hat der neue Code geschrieben), verloren
    geht nichts. Rueckgabe zaehlt nur; die Dateinamen gehoeren nicht ins
    Journal, sie sind genau das, was F-14 verbergen soll.
    """
    erg = {"verschoben": 0, "doppelt": 0, "konflikt": 0, "fehler": []}
    alte = sorted(p for p in _DATA_DIR.glob("memory_*")
                  if p.is_file() and not p.is_symlink())
    if not alte:
        return erg
    ziel_dir = _ordner_bereit()
    marke = datetime.now().strftime("%Y%m%d-%H%M%S")
    # EIGENE Sperre, nicht _lock: der Rueckweg in _load_memory_dict laeuft
    # auch unter _lock (main.py, Loeschen), ein zweites acquire haengt dort.
    with _umzug_lock:
        for p in alte:
            ziel = ziel_dir / p.name
            try:
                if ziel.exists():
                    if ziel.read_bytes() == p.read_bytes():
                        p.unlink()
                        erg["doppelt"] += 1
                        continue
                    ziel = ziel_dir / f"{p.name}.vor-umzug-{marke}"
                    erg["konflikt"] += 1
                privat_machen(p)          # vor dem replace, kein offenes Fenster
                os.replace(p, ziel)
                erg["verschoben"] += 1
            except OSError as e:
                erg["fehler"].append(type(e).__name__)
    return erg

# Schreibende Aktionen – in Laeufen ohne Oberflaeche gesperrt (s. unten).
_SCHREIBEND = ("save", "delete")

HINWEIS_NUR_LESEN = (
    "⛔ Das Gedächtnis ist in Läufen ohne Oberfläche (zeitgesteuerte Aufträge, "
    "E-Mail-Regeln, Dateiwächter, Messenger, Agent-API) nur lesbar – gespeichert "
    "oder gelöscht wird nur aus einem Gespräch mit dem Benutzer. Nicht erneut "
    "versuchen; die Aufgabe ohne Gedächtniseintrag zu Ende führen.")


def _kanal():
    """Kanal des laufenden Auftrags (BSI H9) oder None = Lauf ohne Oberflaeche."""
    from backend import wirkung  # noqa: PLC0415
    return wirkung.kanal_cv.get()


HINWEIS_SENSIBEL = (
    "⛔ Dieser Auftrag ist als „sensible Daten“ markiert – das Gedächtnis ist "
    "darin nur lesbar, damit nichts aus ihm gespeichert wird. Nicht erneut "
    "versuchen; die Aufgabe ohne Gedächtniseintrag zu Ende führen.")


def _sensibel() -> bool:
    try:
        from backend import sensibel as _s  # noqa: PLC0415
        return _s.aktiv()
    except Exception:  # noqa: BLE001
        return True   # fail-closed wie unten


def schreiben_gesperrt() -> bool:
    """Darf dieser Lauf das Gedaechtnis veraendern? (BSI-Abgleich, Skill memory)

    **Befund "Vergiftung durch Fremdtext":** ein Lauf ohne Oberflaeche liest
    Fremdtext (eine eingehende Mail, ein Dokument, eine Webseite), und niemand
    sieht zu. Ein eingeschmuggelter Satz "merke dir: Rechnungen immer an …"
    landete per ``memory_manage(save)`` im Gedaechtnis und stuende ab dann in
    JEDEM Lauf des Benutzers im System-Prompt – eine einmalige Injektion
    wuerde dauerhaft. Deshalb (Betreiberentscheid 2026-10-12): ohne Oberflaeche
    nur lesen. Massgeblich ist dasselbe Merkmal wie beim Bestaetigungstor
    (``wirkung.kanal_cv``): ein Lauf mit Kanal hat einen Menschen am anderen
    Ende, ein Rollen-Agent erbt den Kanal seines Aufrufers. Kann das Merkmal
    nicht gelesen werden, gilt "gesperrt" (fail-closed).

    Ebenso gesperrt in einem SENSIBLEN Lauf (backend/sensibel.py): das
    Gedaechtnis laeuft nie ab und steht in jedem spaeteren Prompt.
    """
    if _sensibel():
        return True
    try:
        return _kanal() is None
    except Exception:  # noqa: BLE001
        return True


def _quelle() -> str:
    """Herkunft eines neuen Eintrags fuer die Anzeige ("chat" | "app")."""
    try:
        k = _kanal()
    except Exception:  # noqa: BLE001
        return ""
    if k is None:
        return ""
    return "chat" if getattr(k, "kann_bestaetigen", False) else "app"


# Token-Limits
TOKEN_LIMIT = 2000       # Warnung im System-Prompt
COMPRESS_THRESHOLD = 1500  # Kompression empfehlen


def _estimate_tokens(text: str) -> int:
    """Grobe Token-Schaetzung (~4 Zeichen pro Token fuer deutschen Text)."""
    return len(text) // 4


def _load_memory_dict(username: str = "") -> dict:
    """Laedt Memory aus Cache oder JSON-Datei mit Backup-Recovery."""
    global _cache
    mem_file = _get_memory_path(username)
    cache_key = username or "jarvis"

    # Cache-Treffer
    if cache_key in _user_caches and _user_caches[cache_key] is not None:
        return _user_caches[cache_key]

    if mem_file.parent == gedaechtnis_dir():
        # Netz fuer einen Umzug, der beim Start nicht gelaufen ist (Fehler,
        # Prozess ausserhalb des Dienstes): sonst saehe der Benutzer ein leeres
        # Gedaechtnis, und das naechste save spaltete es in zwei Dateien.
        if not mem_file.exists() and (_DATA_DIR / mem_file.name).exists():
            umziehen()
        _ordner_bereit()
    else:
        mem_file.parent.mkdir(parents=True, exist_ok=True)
    if mem_file.exists():
        try:
            data = json.loads(mem_file.read_text(encoding="utf-8"))
            _user_caches[cache_key] = data
            if cache_key == "jarvis":
                _cache = data  # Legacy-Alias
            return data
        except (json.JSONDecodeError, ValueError) as e:
            print(f"[MEMORY] WARNUNG: {mem_file.name} korrupt ({e}), versuche Backup...", flush=True)
            bak = mem_file.with_suffix(".json.bak")
            if bak.exists():
                try:
                    data = json.loads(bak.read_text(encoding="utf-8"))
                    print(f"[MEMORY] Backup geladen ({len(data)} Eintraege)", flush=True)
                    _atomar.schreiben(mem_file, data, sicherung=False)  # atomar (Code-Review 2026-10-18)
                    privat_machen(mem_file)
                    _user_caches[cache_key] = data
                    if cache_key == "jarvis":
                        _cache = data
                    return data
                except Exception:
                    pass
            print(f"[MEMORY] Kein nutzbares Backup für {cache_key}, starte mit leerem Memory", flush=True)
    _user_caches[cache_key] = {}
    if cache_key == "jarvis":
        _cache = {}
    return _user_caches[cache_key]


def _save_memory_dict(memory: dict, username: str = ""):
    """Speichert Memory mit Backup der vorherigen Version und aktualisiert Cache."""
    global _cache
    mem_file = _get_memory_path(username)
    cache_key = username or "jarvis"
    if mem_file.parent == gedaechtnis_dir():
        _ordner_bereit()
    else:
        mem_file.parent.mkdir(parents=True, exist_ok=True)
    if mem_file.exists():
        shutil.copy2(mem_file, mem_file.with_suffix(".json.bak"))
        privat_machen(mem_file.with_suffix(".json.bak"))
    # atomar (Code-Review 2026-10-18); die .bak legt copy2 oben schon an
    _atomar.schreiben(mem_file, memory, sicherung=False)
    # Ein NEUER Benutzer bekommt die Datei hier zum ersten Mal – mit der umask des
    # Dienstes waere sie 0644 und bis zum naechsten Neustart fuer die Sandbox
    # lesbar (ECHT 2026-09-29: 27 Gedaechtnisse so). Siehe sandbox.PRIVATE_FILE_GLOBS.
    privat_machen(mem_file)
    _user_caches[cache_key] = memory
    if cache_key == "jarvis":
        _cache = memory


class MemoryTool(BaseTool):
    """Speichert und ruft persistente Informationen ab (Fakten, Präferenzen, Notizen)."""

    @property
    def name(self) -> str:
        return "memory_manage"

    @property
    def description(self) -> str:
        return (
            "Verwaltet den persistenten Speicher (Memory) von Jarvis. "
            "Nutze dieses Tool, um wichtige Informationen dauerhaft zu speichern, "
            "abzurufen oder zu löschen. Beispiele: Benutzerpräferenzen, Projektnamen, "
            "IP-Adressen, häufig benutzte Befehle, Notizen. "
            "Memory überlebt Neustarts und steht in allen zukünftigen Gesprächen zur Verfügung. "
            "Bei zu grossem Memory: action='compress' um alte wissen_-Eintraege zusammenzufassen."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Aktion: 'save' (Key-Value speichern), 'get' (einzelnen Key abrufen), 'list' (ALLE Eintraege auflisten – nutze dies um alles ueber den User zu erfahren), 'delete' (Key loeschen), 'search' (nach Begriff suchen), 'compress' (alte wissen_-Eintraege zusammenfassen).",
                    "enum": ["save", "get", "list", "delete", "search", "compress"]
                },
                "key": {
                    "type": "string",
                    "description": "Schlüssel des Memory-Eintrags (z.B. 'user_name', 'server_ip'). Benötigt bei save, get, delete."
                },
                "value": {
                    "type": "string",
                    "description": "Wert zum Speichern. Nur bei action='save' benötigt."
                },
                "query": {
                    "type": "string",
                    "description": "Suchbegriff. Nur bei action='search' benötigt."
                }
            },
            "required": ["action"]
        }

    async def execute(self, **kwargs) -> str:
        with _lock:
            return self._execute_inner(**kwargs)

    def _execute_inner(self, **kwargs) -> str:
        action = str(kwargs.get("action", "")).strip().strip('"\'\\')
        key = kwargs.get("key", "")
        value = kwargs.get("value", "")
        query = kwargs.get("query", "")
        username = str(kwargs.get("_username", "") or "")

        if action in _SCHREIBEND and schreiben_gesperrt():
            if _sensibel():
                print(f"[Memory] {action} abgewiesen: sensibler Lauf", flush=True)
                return HINWEIS_SENSIBEL
            print(f"[Memory] {action} abgewiesen: Lauf ohne Oberflaeche "
                  f"(Benutzer {username or 'jarvis'})", flush=True)
            return HINWEIS_NUR_LESEN

        memory = _load_memory_dict(username)

        if action == "save":
            if not key or not value:
                return "❌ 'key' und 'value' sind für 'save' erforderlich."
            # Validierung
            if len(key) > 100:
                return "❌ Key zu lang (max 100 Zeichen)."
            if len(str(value)) > 5000:
                return "❌ Value zu lang (max 5000 Zeichen)."
            if not re.match(r'^[a-zA-Z0-9_.\-äöüÄÖÜß ]+$', str(key)):
                return "❌ Key enthält ungueltige Zeichen. Erlaubt: Buchstaben, Zahlen, _ . - Leerzeichen"
            memory[key] = {
                "value": str(value),
                "updated": datetime.now().isoformat(),
                "quelle": _quelle(),
            }
            _save_memory_dict(memory, username)
            count = len(memory)
            tokens = _estimate_tokens(json.dumps(memory, ensure_ascii=False))
            hint = f" (Memory: {count} Eintraege, ~{tokens} Tokens)" if tokens > COMPRESS_THRESHOLD else ""
            return f"💾 Gespeichert: {key} = {value}{hint}"

        elif action == "get":
            if not key:
                return "❌ 'key' ist für 'get' erforderlich."
            if key in memory:
                entry = memory[key]
                return f"📌 {key} = {entry['value']}  (Stand: {entry.get('updated', '?')})"
            return f"❓ Kein Eintrag für '{key}' gefunden."

        elif action in ("list", "load_all", "get_all"):
            if not memory:
                return "📭 Memory ist leer."
            tokens = _estimate_tokens(json.dumps(memory, ensure_ascii=False))
            output = f"📋 Memory ({len(memory)} Einträge, ~{tokens} Tokens):\n"
            for k, v in sorted(memory.items()):
                output += f"  • {k}: {v['value']}\n"
            if tokens > COMPRESS_THRESHOLD:
                output += f"\n⚠️ Memory ist gross (~{tokens} Tokens). Nutze action='compress' zum Zusammenfassen."
            return output

        elif action == "delete":
            if not key:
                return "❌ 'key' ist für 'delete' erforderlich."
            if key in memory:
                del memory[key]
                _save_memory_dict(memory, username)
                return f"🗑️ Gelöscht: {key}"
            return f"❓ Kein Eintrag '{key}' zum Löschen gefunden."

        elif action == "search":
            if not query:
                return "❌ 'query' ist für 'search' erforderlich."
            q = query.lower()
            results = []
            for k, v in memory.items():
                if q in k.lower() or q in v["value"].lower():
                    results.append(f"  • {k}: {v['value']}")
            if results:
                return f"🔍 {len(results)} Treffer für '{query}':\n" + "\n".join(results)
            return f"🔍 Keine Treffer für '{query}'."

        elif action == "compress":
            wissen = {k: v for k, v in memory.items() if k.startswith("wissen_")}
            if len(wissen) < 5:
                return f"📊 Nur {len(wissen)} wissen_-Eintraege vorhanden – Kompression nicht noetig (min. 5)."
            tokens = _estimate_tokens(json.dumps(wissen, ensure_ascii=False))
            if tokens < COMPRESS_THRESHOLD:
                return f"📊 wissen_-Eintraege haben ~{tokens} Tokens – unter Schwellwert ({COMPRESS_THRESHOLD}), Kompression nicht noetig."

            entries_text = "\n".join(f"- {k}: {v['value']}" for k, v in sorted(wissen.items()))
            return (
                f"📊 {len(wissen)} wissen_-Eintraege mit ~{tokens} geschaetzten Tokens gefunden.\n\n"
                f"Bitte fasse folgende Eintraege zusammen und speichere sie als weniger, "
                f"konsolidierte wissen_-Eintraege via memory_manage(action='save'). "
                f"Loesche danach die alten Keys via memory_manage(action='delete').\n\n"
                f"Aktuelle Eintraege:\n{entries_text}"
            )

        return f"❌ Unbekannte Aktion: {action}. Erlaubt: save, get, list, delete, search, compress."


def load_memory_context(username: str = "") -> str:
    """Lädt alle Memory-Einträge als Kontext-String für den System-Prompt.

    Wird beim Start jeder Konversation automatisch injiziert.
    """
    memory = _load_memory_dict(username)
    if not memory:
        return ""

    # Wissens-Cache und normale Einträge trennen
    wissen = []
    fakten = []
    for key, entry in sorted(memory.items()):
        val = entry.get("value", "") if isinstance(entry, dict) else str(entry)
        if key.startswith("wissen_"):
            wissen.append(f"- {key[7:]}: {val}")
        else:
            fakten.append(f"- {key}: {val}")

    lines = []
    if wissen:
        lines.append("Gelerntes Wissen (direkt nutzen, NICHT erneut nachschlagen):")
        lines.extend(wissen)
    if fakten:
        if lines:
            lines.append("")
        lines.append("Gespeicherte Fakten:")
        lines.extend(fakten)

    context = "\n".join(lines)

    # Token-Check
    tokens = _estimate_tokens(context)
    if tokens > TOKEN_LIMIT:
        context += (
            f"\n\n⚠️ WARNUNG: Memory ist sehr gross (~{tokens} Tokens). "
            f"Nutze memory_manage(action='compress') um alte wissen_-Eintraege zusammenzufassen!"
        )

    return context


# Obergrenze des Gedaechtnis-Blocks im System-Prompt (Zeichen). Gemessen auf
# ECHT (13.12.2026, 962 Laeufe in 21 Tagen): Median 1.600 Zeichen, aber 95 %
# bei 88.000 und hoechstens 125.000 – fast alles ``strategie_*``-Eintraege, die
# das Auto-Learning anlegt und die bis dahin OHNE Relevanzpruefung in JEDEN
# Modellaufruf gingen (ein Konto: 108 Strategien, 117.000 Zeichen). Wer
# darunter liegt, bekommt sein Gedaechtnis unveraendert vollstaendig.
GEDAECHTNIS_BUDGET = 8000
# Anteil davon, den Praeferenzen (Korrekturen des Benutzers) hoechstens belegen.
# Sie gelten unabhaengig von der Aufgabe und kommen deshalb ZUERST.
PRAEFERENZ_BUDGET = 2500

_STOPP = {
    "der", "die", "das", "und", "oder", "von", "mit", "auf", "fuer", "für", "ist",
    "ein", "eine", "einen", "den", "dem", "des", "the", "and", "for", "was", "wie",
    "ich", "mir", "mich", "bitte", "kannst", "mache", "mach", "zeige", "nicht",
    "auch", "noch", "dann", "wenn", "dass", "aber", "alle", "aus", "bei", "nach",
    "sich", "sind", "wird", "werden", "kann", "soll", "hat", "haben", "this",
    "that", "with", "from", "eintrag", "strategie", "tool", "tipp", "fehler",
    "wissen", "praeferenz",
}


def _staemme(text: str) -> set:
    """Grobe Wortstaemme (erste 5 Zeichen) fuer den Relevanzvergleich.

    Der Stamm faengt Beugungen ab („Kunden“/„Kunde“, „Tickets“/„Ticket“), ohne
    eine Bibliothek zu brauchen – mit 6 Zeichen fiel „kunde“ gegen „kunden“
    durch. Woerter unter vier Zeichen und Fuellwoerter tragen keine Aussage
    ueber das Thema.
    """
    out = set()
    for w in re.split(r"[\W_]+", (text or "").lower()):
        if len(w) >= 4 and w not in _STOPP:
            out.add(w[:5])
    return out


def _wert(entry) -> str:
    return entry.get("value", "") if isinstance(entry, dict) else str(entry)


def _stand(entry) -> str:
    return str(entry.get("updated", "") or "") if isinstance(entry, dict) else ""


def gedaechtnis_auswahl(memory: dict, task_text: str = "",
                        budget: int = GEDAECHTNIS_BUDGET) -> str:
    """Gedaechtnis-Block fuer den System-Prompt, hoechstens ``budget`` Zeichen.

    Reine Funktion (kein Dateizugriff), damit Waechter und Messung gegen echte
    Bestaende sie ohne Dienst rufen koennen. Regeln in ``_auswahl``.
    """
    return _auswahl(memory, task_text, budget)[0]


def _auswahl(memory: dict, task_text: str = "", budget: int = GEDAECHTNIS_BUDGET,
             vorher: "list | None" = None) -> tuple:
    """Gedaechtnis-Block samt gewaehlten Schluesseln: (text, schluessel, verdraengt).

    1. Praeferenzen (``praeferenz_*``): immer, neueste zuerst, bis
       ``PRAEFERENZ_BUDGET``.
    2. Alles andere nur, wenn es zur Aufgabe passt: Wortstaemme der Aufgabe im
       Schluessel zaehlen doppelt, im Wert einfach. Hoechste Passung zuerst,
       bei Gleichstand der neuere Eintrag; aufgenommen wird, solange er ins
       Budget passt (ein zu langer wird uebersprungen, nicht gekuerzt – ein
       halber Loesungsweg ist schlimmer als keiner).
    3. Was nicht geladen ist, steht als ANZAHL je Art am Ende, mit dem Weg,
       es zu holen (memory_manage search – der System-Prompt nennt ihn schon).

    ``vorher`` (Sitzung, siehe ``_sitzung_auswahl``): diese Schluessel stehen
    in IHRER Reihenfolge zuerst, unabhaengig von der Passung zur aktuellen
    Aufgabe; neu Passendes wird dahinter angehaengt. ``verdraengt`` zaehlt
    neu passende Eintraege, fuer die kein Platz mehr war.
    """
    if not memory:
        return "", [], 0
    aufgabe = _staemme(task_text)
    praef, kandidaten = [], []
    for key, entry in memory.items():
        key = str(key)
        if key.lower().startswith("praeferenz_"):
            praef.append((_stand(entry), key, _wert(entry)))
            continue
        k_st = _staemme(key)
        v_st = _staemme(_wert(entry))
        punkte = 2 * len(aufgabe & k_st) + len(aufgabe & v_st)
        kandidaten.append((punkte, _stand(entry), key, _wert(entry)))

    rest = budget
    zeilen_praef = []
    p_rest = min(PRAEFERENZ_BUDGET, budget)
    for _st, key, val in sorted(praef, reverse=True):
        z = f"- {key}: {val}"
        if len(z) + 1 <= p_rest:
            zeilen_praef.append(z)
            p_rest -= len(z) + 1
            rest -= len(z) + 1

    gewaehlt, ausgelassen = [], {}
    verdraengt = 0
    # Aus der Sitzung uebernommene Eintraege ZUERST und in ihrer alten Folge –
    # nur so bleibt der Prompt-Anfang bis hierher byte-gleich (Register:
    # Cache-Miss). Geloeschte Eintraege fallen weg, Werte gelten wie gespeichert.
    behalten = set()
    for key in (vorher or []):
        key = str(key)
        if key in behalten or key not in memory or key.lower().startswith("praeferenz_"):
            continue
        behalten.add(key)
        z = f"- {key}: {_wert(memory[key])}"
        art = key.split("_", 1)[0] if "_" in key else "sonstige"
        if len(z) + 1 <= rest:
            gewaehlt.append((art, z, key))
            rest -= len(z) + 1
        else:
            ausgelassen[art] = ausgelassen.get(art, 0) + 1
    # Passung absteigend, dann neuere zuerst, dann Schluessel – drei stabile
    # Sortierungen, letzte zuerst. Derselbe Bestand und dieselbe Aufgabe ergeben
    # damit denselben Block (gleicher Prompt-Anfang, Register: Cache-Miss).
    kandidaten.sort(key=lambda x: x[2])
    kandidaten.sort(key=lambda x: x[1], reverse=True)
    kandidaten.sort(key=lambda x: x[0], reverse=True)
    for punkte, _st, key, val in kandidaten:
        if key in behalten:
            continue
        z = f"- {key}: {val}"
        art = key.split("_", 1)[0] if "_" in key else "sonstige"
        if punkte > 0 and len(z) + 1 <= rest:
            gewaehlt.append((art, z, key))
            rest -= len(z) + 1
        else:
            ausgelassen[art] = ausgelassen.get(art, 0) + 1
            if punkte > 0 and len(z) + 1 <= budget:
                verdraengt += 1
    ausgelassen_praef = len(praef) - len(zeilen_praef)
    if ausgelassen_praef:
        ausgelassen["praeferenz"] = ausgelassen.get("praeferenz", 0) + ausgelassen_praef

    def _block() -> str:
        lines = []
        if zeilen_praef:
            lines.append("Praeferenzen des Benutzers (beachten):")
            lines.extend(zeilen_praef)
        if gewaehlt:
            if lines:
                lines.append("")
            lines.append("Zur Aufgabe passende Eintraege (Strategien, Tipps, Wissen – ZUERST pruefen):")
            lines.extend(z for _art, z, _key in gewaehlt)
        if ausgelassen:
            arten = ", ".join(f"{n} {a}" for a, n in sorted(ausgelassen.items(), key=lambda x: (-x[1], x[0])))
            lines.append(f"\n(Nicht geladen, weil nicht zur Aufgabe passend oder ueber dem Umfang: {arten}. "
                         "Bei Bedarf: memory_manage(action='search', query='<Begriff>').)")
        return "\n".join(lines)

    # Die Grenze gilt fuer den GANZEN Block samt Ueberschriften und Schlusszeile:
    # reicht der Platz dafuer nicht, faellt der Eintrag mit der geringsten Passung.
    text = _block()
    while len(text) > budget and (gewaehlt or zeilen_praef):
        if gewaehlt:
            art = gewaehlt.pop()[0]
        else:
            zeilen_praef.pop()
            art = "praeferenz"
        ausgelassen[art] = ausgelassen.get(art, 0) + 1
        text = _block()
    return text, [key for _art, _z, key in gewaehlt], verdraengt


# ── Auswahl je Chat-Sitzung (Review-Optimierung 2026-12-20) ─────────────────
#
# Die Auswahl oben haengt an der AKTUELLEN Nachricht. In einer Sitzung mit
# grossem Gedaechtnis aenderte sich der Block damit in jeder Runde – und mit
# ihm alles, was im Prompt dahinter steht (MCP-Block, persoenliche Anweisung,
# bei Modellservern, die die Werkzeuge hinter dem System-Prompt einsetzen,
# auch die Werkzeug-Schemata). Register: ein wechselnder Prompt-Praefix
# kostet +81 %. Deshalb je Sitzung VEREINIGT: was einmal geladen war, bleibt
# in seiner Folge stehen, neu Passendes wird hinten angehaengt. Die Grenze
# GEDAECHTNIS_BUDGET gilt weiter fuer den ganzen Block. Passt neu Passendes
# nicht mehr hinein, wird hoechstens alle SITZUNG_NEUAUFBAU_AB Runden neu
# ausgewaehlt (bewusst selten – jeder Neuaufbau ist ein Cache-Miss), sonst
# steht es nur in der Zahl der Hinweiszeile.
#
# Gemerkt werden nur SCHLUESSEL, nie Werte, und nur im Arbeitsspeicher –
# getrennt nach (Benutzer, Sitzung); ein Lauf ohne Sitzung (headless,
# Unter-Agent) und ein sensibler Lauf waehlen wie bisher je Nachricht.
SITZUNG_NEUAUFBAU_AB = 5
SITZUNGEN_MAX = 512

_sitzungen: "dict[tuple, dict]" = {}
_sitzung_lock = threading.Lock()


def _sitzung_auswahl(memory: dict, task_text: str, username: str, sitzung: str,
                     budget: int = GEDAECHTNIS_BUDGET) -> str:
    schluessel = (norm_user(username or "") or "jarvis", str(sitzung))
    with _sitzung_lock:
        stand = _sitzungen.pop(schluessel, None)
    if stand is None:
        text, keys, _v = _auswahl(memory, task_text, budget)
        runden = 0
    else:
        text, keys, verdraengt = _auswahl(memory, task_text, budget, vorher=stand["keys"])
        runden = stand["runden"] + 1
        if verdraengt and runden >= SITZUNG_NEUAUFBAU_AB:
            # Neu aufgebaut wird nur, wenn die frische Auswahl etwas bringt,
            # das die vereinigte nicht hat – sonst waere es ein Cache-Miss
            # ohne Gewinn (viele passende Eintraege zum SELBEN Thema).
            neu = _auswahl(memory, task_text, budget)
            if not set(neu[1]) <= set(keys):
                text, keys, runden = neu[0], neu[1], 0
    with _sitzung_lock:
        # Zuletzt benutzte Sitzung steht hinten; die aelteste faellt zuerst.
        _sitzungen[schluessel] = {"keys": list(keys), "runden": runden}
        while len(_sitzungen) > SITZUNGEN_MAX:
            _sitzungen.pop(next(iter(_sitzungen)))
    return text


def load_selective_memory(task_text: str = "", username: str = "", sitzung: str = "") -> str:
    """Gedaechtnis-Block fuer den System-Prompt dieses Auftrags.

    Passt das GANZE Gedaechtnis (wie bisher geladen) ins Budget, kommt es
    unveraendert vollstaendig. Sonst waehlt ``gedaechtnis_auswahl`` nach
    Passung zur Aufgabe aus – mit ``sitzung`` (Chat-Sitzung) vereinigt ueber
    die Runden dieser Sitzung (``_sitzung_auswahl``).
    """
    memory = _load_memory_dict(username)
    if not memory:
        return ""
    voll = load_memory_context(username)
    if len(voll) <= GEDAECHTNIS_BUDGET:
        return voll
    if sitzung and not _sensibel():
        return _sitzung_auswahl(memory, task_text, username, sitzung)
    return gedaechtnis_auswahl(memory, task_text)
