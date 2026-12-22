"""Eigentuemer-Registry und Aufbewahrungsfrist fuer erzeugte Dokumente.

Dateien unter ``data/documents/`` werden ueber ``GET /api/documents/<cap>``
ausgeliefert. Der Capability-Name (``<32-Hex>__<Basis>.<ext>``) ist ein
uuid4-Geheimnis mit 122 Bit Entropie und damit nicht erratbar – aber bis
2026-07-28 war er der EINZIGE Schutz: keine Anmeldung, kein Bezug zum Ersteller,
kein Verfall, kein Aufraeumen. Wer den Link kannte (Browser-Verlauf, Proxy-Log,
weitergeleiteter Screenshot), kam dauerhaft an die Datei – und auf dem
Echt-System liegen dort Jira-Exporte mit Kundendaten.

Dieses Modul liefert die zwei fehlenden Stuecke:
  * ``register()`` / ``may_access()`` binden jede Datei an ihren Ersteller,
  * ``cleanup_old()`` begrenzt die Lebensdauer.
Die Anmeldepflicht selbst haengt am Endpunkt in ``main.py``
(``require_auth_or_query`` – Bearer-Header ODER ``?token=`` fuer ``<a download>``
und ``<img>``, die keine Header setzen koennen).

Bewusste Entscheidungen:
  * **Fail-closed:** ohne Registry-Eintrag ist eine Datei nur fuer Admins
    erreichbar. Betrifft Altbestand aus der Zeit ohne Registry – dessen
    Eigentuemer ist nicht rekonstruierbar, und Raten waere schlechter als
    Verweigern. Die Aufbewahrungsfrist raeumt ihn ohnehin ab.
  * **Erster Schreiber gewinnt:** ``register()`` ueberschreibt einen bestehenden
    Eintrag NICHT. Sonst koennte ein Nutzer eine fremde Capability-URL in seine
    Antwort schreiben (oder ein Prompt-Injection-Text das tun) und die Datei so
    auf sich umschreiben.
  * **Abgeraeumt werden Capability-Dateien UND registrierte Uploads**
    (``kind == "upload"``: Chat-Anhaenge, auf eine Short-Tracks-Ablage gelegte
    Dateien, vom Agenten per ``filesystem write`` erzeugte). Bis 2026-08-23 galt
    das nur fuer Capability-Dateien, mit der Begruendung, Roh-Dateien wuerden
    "von Tools ueber ihren Namen weiterbenutzt". Auf ECHT gemessen war die Folge:
    76 Capability-Dateien (13,6 MB) unterlagen der Frist, **61 Roh-Dateien
    (95,4 MB) lagen dauerhaft** – die Vorhaltezeit erfasste also 12 % der Daten,
    waehrend die Oberflaeche eine Frist fuer den Ordner zusagt. Darunter fuenf
    Kopien derselben 763-KB-Tabelle aus fuenf Ablage-Versuchen.
    Der alte Grund traegt nicht mehr: der Short-Tracks-Auftrag nennt seit
    2026-08-23 den /tmp-Pfad und den Ablagenamen nur noch im Rueckfall, und
    Chat-Anhaenge werden ohnehin ueber ihre /tmp-Arbeitskopie verarbeitet.
    Unangetastet bleiben Dateien OHNE Registry-Eintrag (Altbestand, Skill-Exporte
    ohne Vermerk): bei ihnen ist nicht belegt, wer sie wozu braucht – und Raten
    ist beim Loeschen die schlechteste Wahl.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "documents"
_REGISTRY = DOCS_DIR / ".owners.json"

# Capability-Schema – identisch zur Pruefung im Endpunkt. Der Punkt fuehrt kein
# Pfadtrenner-Risiko ein: geprueft wird immer mit fullmatch gegen den reinen Namen.
_CAP_RE = re.compile(r"[0-9a-f]{32}__[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,8}")

_lock = threading.Lock()


def retention_days() -> int:
    """Vorhaltezeit in Tagen aus der Konfiguration; 0 = dauerhaft behalten.

    Bewusst eine FUNKTION und keine Modulkonstante: der Wert ist unter
    *Einstellungen → KI & System → Tuning* aenderbar und muss ohne Neustart
    greifen. Eine beim Import gelesene Konstante haette die Einstellung bis zum
    naechsten Dienststart wirkungslos gemacht.
    """
    try:
        from backend.config import config
        return max(0, int(config.DOCS_RETENTION_DAYS))
    except Exception:
        return 30


def _log(msg: str) -> None:
    print(f"[documents] {msg}", flush=True)


def _norm(username: str) -> str:
    """Normalisiert einen Benutzernamen fuer den Vergleich.

    Gleiche Regel wie ``JarvisAgent._run_key``: ``firma\\m.mustermann`` und
    ``m.mustermann@beispiel.de`` muessen denselben Schluessel ergeben, sonst
    haengt der Zugriff daran, wie sich der Nutzer angemeldet hat.
    """
    s = (username or "").strip()
    # Kanal-Kennungen (``api:``/``wa:``/``tg:``) nie am Backslash zerlegen:
    # ``api:x\\alice`` waere sonst ``alice`` (Mythos P5, 2026-12-07).
    if s.lower().startswith(_KANAL_PRAEFIXE):
        return s.split("@")[0].strip().lower()
    return s.split("@")[0].split("\\")[-1].strip().lower()


_KANAL_PRAEFIXE = ("wa:", "tg:", "api:")


def is_capability(name: str) -> bool:
    return bool(_CAP_RE.fullmatch(name or ""))


def _load() -> dict:
    try:
        with open(_REGISTRY, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        # Kaputte Registry darf den Betrieb nicht anhalten – sie wirkt dann wie
        # eine leere: alles ist admin-only, bis wieder registriert wird.
        _log(f"Registry nicht lesbar ({e}) – behandle als leer")
        return {}


def _save(data: dict) -> bool:
    try:
        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _REGISTRY.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, _REGISTRY)   # atomar – nie eine halb geschriebene Registry
        try:
            os.chmod(_REGISTRY, 0o600)
        except Exception:
            pass
        return True
    except Exception as e:
        _log(f"Registry nicht schreibbar: {e}")
        return False


def register(fname: str, username: str) -> bool:
    """Vermerkt den Ersteller einer Capability-Datei. Bestehende Eintraege
    bleiben unangetastet (siehe Modul-Docstring: erster Schreiber gewinnt)."""
    fname = os.path.basename(fname or "")
    if not is_capability(fname):
        return False
    user = _norm(username)
    if not user:
        # Ohne Benutzer kein Eintrag -> Datei bleibt admin-only. Besser als ein
        # Eintrag auf einen Platzhalter, den dann jeder Anonyme traefe.
        _log(f"kein Benutzer zum Registrieren von {fname} – bleibt admin-only")
        return False
    with _lock:
        data = _load()
        if fname in data:
            return True
        data[fname] = _sensibel_vermerken({"user": user, "ts": int(time.time())}, fname)
        return _save(data)


def _stand(fname: str) -> list | None:
    try:
        st = (DOCS_DIR / fname).stat()
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return None


def ausgabe_merken(fname: str) -> bool:
    """Vermerkt, dass die Datei in GENAU diesem Stand beim Benutzer ist (nach
    ``register``). ``anonym_export`` fasst sie dann nicht mehr an."""
    fname = os.path.basename(fname or "")
    stand = _stand(fname)
    with _lock:
        data = _load()
        eintrag = data.get(fname)
        if stand is None or not isinstance(eintrag, dict):
            return False
        if eintrag.get("ausgegeben") == stand:
            return True
        eintrag["ausgegeben"] = stand
        return _save(data)


def ausgegeben(fname: str) -> bool:
    """War die Datei in ihrem heutigen Stand schon einmal beim Benutzer?"""
    fname = os.path.basename(fname or "")
    eintrag = _load().get(fname)
    stand = _stand(fname)
    return stand is not None and isinstance(eintrag, dict) and eintrag.get("ausgegeben") == stand


def register_upload(fname: str, username: str) -> bool:
    """Vermerkt den Eigentuemer einer ROH-Datei (hochgeladener Chat-Anhang).

    Getrennt von ``register()``, weil dort der Capability-Name die Schranke IST:
    ``register()`` wird mit Namen aufgerufen, die aus LLM-Text stammen, und darf
    deshalb nur unerratbare Capability-Namen annehmen. Diese Funktion wird
    ausschliesslich aus Server-Code mit einem echten Dateinamen aufgerufen.

    Ohne diesen Eintrag waere der eigene Anhang nach der Eigentuemer-Schranke
    (2026-07-28) fuer den Hochladenden selbst unsichtbar – die Werkzeuge
    sprechen Anhaenge ueber ihren Namen an.
    """
    fname = os.path.basename(fname or "")
    if not fname or fname.startswith("."):
        return False
    user = _norm(username)
    if not user:
        _log(f"kein Benutzer zum Registrieren von {fname} – bleibt admin-only")
        return False
    with _lock:
        data = _load()
        if fname in data:
            return True
        data[fname] = _sensibel_vermerken(
            {"user": user, "ts": int(time.time()), "kind": "upload"}, fname)
        return _save(data)


# Namen sensibler Ablagen im Speicher – fuer das Schwaerzen in Protokollzeilen
# (uvicorn-Access-Log nennt ``/api/documents/<kennung>__<Dateiname>``, und der
# Dateiname ist Inhalt). Abgeglichen mit der Registry bei jedem Fristenlauf,
# damit ein Neustart die Liste nicht verliert.
_SENSIBLE_NAMEN: set = set()


def sensible_namen_schwaerzen(text):
    """Ersetzt Namen sensibler Ablagen in ``text`` durch ``[sensibel]``."""
    if not _SENSIBLE_NAMEN or not isinstance(text, str) or not text:
        return text
    for n in list(_SENSIBLE_NAMEN):
        if n and n in text:
            text = text.replace(n, "[sensibel]")
    return text


def _sensibel_vermerken(eintrag: dict, fname: str) -> dict:
    """Neuer Eintrag aus einem sensiblen Lauf (``backend/sensibel.py``):
    Merkmal in der Registry (ueberlebt einen Neustart, damit der Fristen-
    Abraeumer die Datei auch dann findet) und Anmeldung beim Lauf, der sie am
    Ende loescht. Nur NEUE Eintraege – eine schon vorhandene, nicht sensible
    Datei wird durch blosses Ansprechen nicht zur Loeschung vorgemerkt."""
    try:
        from backend import sensibel as _sens
        if _sens.aktiv():
            eintrag["sensibel"] = True
            _sens.ablage_merken(fname)
            _SENSIBLE_NAMEN.add(fname)
    except Exception:  # noqa: BLE001
        pass
    return eintrag


def ist_sensibel(fname: str) -> bool:
    entry = _load().get(os.path.basename(fname or ""))
    return isinstance(entry, dict) and bool(entry.get("sensibel"))


def entfernen(fname: str) -> bool:
    """Datei UND Registry-Eintrag loeschen. Nur einfache Namen direkt unter
    ``DOCS_DIR`` – ein Pfad aus einem Argument darf keine Loeschung an anderer
    Stelle ausloesen. True = es lag etwas da und ist jetzt weg."""
    name = os.path.basename(fname or "")
    if not name or name.startswith(".") or name != (fname or ""):
        return False
    p = DOCS_DIR / name
    weg = False
    with _lock:
        try:
            if p.is_file() and not p.is_symlink():
                p.unlink()
                weg = True
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001
            # Ohne Namen: er kann Inhalt sein (sensibler Lauf).
            _log(f"Loeschen fehlgeschlagen: {type(e).__name__}")
        data = _load()
        if data.pop(name, None) is not None:
            _save(data)
            weg = True
    _SENSIBLE_NAMEN.discard(name)
    return weg


def ergebnisfrist_setzen(fname: str, frist_s: int) -> bool:
    """Ergebnis eines sensiblen Laufs: loeschen nach ``frist_s`` Sekunden
    (oder beim ersten Download, siehe ``main.get_document``)."""
    name = os.path.basename(fname or "")
    with _lock:
        data = _load()
        e = data.get(name)
        if not isinstance(e, dict) or not (DOCS_DIR / name).is_file():
            return False
        e["sensibel"] = True
        e["sensibel_bis"] = int(time.time()) + int(frist_s)
        _SENSIBLE_NAMEN.add(name)
        return _save(data)


def sensible_abraeumen(jetzt: float, waisen_frist_s: int) -> int:
    """Loescht sensible Ablagen, deren Frist abgelaufen ist – und Waisen
    (sensibel ohne Frist, also aus einem Lauf, der nie aufgeraeumt hat)."""
    with _lock:
        data = _load()
        faellig = []
        for name, e in data.items():
            if not (isinstance(e, dict) and e.get("sensibel")):
                continue
            _SENSIBLE_NAMEN.add(name)
            bis = e.get("sensibel_bis")
            try:
                if bis is not None:
                    if float(bis) <= jetzt:
                        faellig.append(name)
                elif float(e.get("ts") or 0) + waisen_frist_s <= jetzt:
                    faellig.append(name)
            except (TypeError, ValueError):
                faellig.append(name)
    n = 0
    for name in faellig:
        if entfernen(name):
            n += 1
    if n:
        _log(f"sensible Ablagen nach Frist geloescht: {n}")
    return n


def owner_of(fname: str) -> str | None:
    entry = _load().get(os.path.basename(fname or ""))
    if isinstance(entry, dict):
        return entry.get("user") or None
    return entry if isinstance(entry, str) else None   # tolerant fuer Altformat


def ist_upload(fname: str, mtime: float | None = None) -> bool:
    """Ist diese Roh-Datei ein UNVERAENDERTER hochgeladener Anhang?

    Fuer ``_deliver_docs`` (Vorfall 2026-11-23, ECHT): die Endantwort nannte den
    Namen des Anhangs, Zweig (c) fand die Roh-Datei hier in data/documents und
    stellte dem Benutzer seinen eigenen Upload als Download-Chip ein.

    ``mtime``: die Datei gilt nur als Upload, solange sie seit dem Vermerk nicht
    geschrieben wurde – ein Werkzeug, das spaeter eine Datei gleichen Namens
    erzeugt, liefert ein ERGEBNIS. ``ts`` ist ganzzahlig und wird NACH dem
    Schreiben gesetzt; zwei Sekunden decken Abrundung und Verzug ab.
    """
    entry = _load().get(os.path.basename(fname or ""))
    if not (isinstance(entry, dict) and entry.get("kind") == "upload"):
        return False
    if mtime is None:
        return True
    try:
        return float(mtime) <= float(entry.get("ts") or 0) + 2
    except (TypeError, ValueError):
        return False


def may_access(fname: str, username: str, is_admin: bool = False) -> bool:
    """Darf ``username`` diese Datei laden? Admins immer, sonst nur der Ersteller."""
    if is_admin:
        return True
    owner = owner_of(fname)
    if not owner:
        return False
    return owner == _norm(username)


def _unterliegt_frist(name: str, eintrag) -> bool:
    """Faellt diese Datei unter die Vorhaltezeit?

    Ja fuer Capability-Dateien (der Name IST die Zugriffsberechtigung) und fuer
    Dateien, die als Upload vermerkt sind – siehe Modul-Docstring. Nein fuer
    alles ohne Eintrag: dort ist unbekannt, wer sie wozu braucht.
    """
    if is_capability(name):
        return True
    return isinstance(eintrag, dict) and eintrag.get("kind") == "upload"


def cleanup_old(days: int | None = None) -> tuple[int, int]:
    """Loescht Dateien, die aelter als die Aufbewahrungsfrist sind.

    Erfasst Capability-Dateien UND registrierte Uploads (``_unterliegt_frist``).
    Gibt ``(Anzahl, Bytes)`` zurueck. Raeumt zugleich Registry-Eintraege ohne
    Datei ab, damit die Registry nicht unbegrenzt waechst.
    """
    days = retention_days() if days is None else days
    removed, freed = 0, 0
    if not DOCS_DIR.is_dir():
        return 0, 0
    cutoff = time.time() - days * 86400 if days > 0 else None
    with _lock:
        data = _load()
        changed = False
        for p in list(DOCS_DIR.iterdir()):
            try:
                if not p.is_file() or p.name.startswith("."):
                    continue
                if not _unterliegt_frist(p.name, data.get(p.name)):
                    continue
                if cutoff is None or p.stat().st_mtime >= cutoff:
                    continue
                size = p.stat().st_size
                p.unlink()
                removed += 1
                freed += size
                if data.pop(p.name, None) is not None:
                    changed = True
            except Exception as e:
                _log(f"Loeschen fehlgeschlagen fuer {p.name}: {e}")
        for fname in [k for k in data if not (DOCS_DIR / k).is_file()]:
            data.pop(fname, None)
            changed = True
        if changed:
            _save(data)
    if removed:
        _log(f"Aufbewahrungsfrist {days} Tage: {removed} Datei(en) entfernt, "
             f"{freed / 1024 / 1024:.1f} MB frei")
    return removed, freed


def stats() -> dict:
    """Kennzahlen fuer Diagnose/Anzeige."""
    total = owned = 0
    if DOCS_DIR.is_dir():
        data = _load()
        for p in DOCS_DIR.iterdir():
            try:
                if p.is_file() and is_capability(p.name):
                    total += 1
                    if p.name in data:
                        owned += 1
            except Exception:
                continue
    return {"capability_files": total, "with_owner": owned,
            "orphaned": total - owned, "retention_days": retention_days()}
