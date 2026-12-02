"""Programmcode gehoert root (Haertung D3) – die Haelfte des DIENSTES.

WORUM ES GEHT: ohne den Schutz gehoert /opt/jarvis dem Dienstbenutzer. Wer den
Dienst uebernimmt, kann sein Programm dauerhaft umschreiben. Mit dem Schutz
gehoeren Code und Python-Umgebung root; der Dienst schreibt nur noch in die
``AUSNAHMEN``. Updates und Pakete spielt der Root-Broker ein
(``backend/broker/code_schutz.py`` – dort stehen die Regeln und die Grenzen).

Dieses Modul beantwortet im Dienst zwei Fragen: "ist der Code gesperrt?" und "wie
komme ich dann zu meinem Update oder Paket?". Gemessen wird die WIRKUNG
(Eigentuemer und Schreibrecht), nicht ein Schalter: ein Server, auf dem jemand den
Schalter umlegt, ohne dass die Umstellung lief, ist nicht gesperrt.

Nur Standardbibliothek – der Broker laedt die Konstanten aus derselben Datei.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent

# Was auch mit Schutz dem Dienstbenutzer gehoert. Verzeichnisse enden auf "/".
# ⚠ HIER DARF KEINE VERSIONIERTE DATEI LIEGEN: ein Update laeuft dann als root,
# und root schreibt nicht in einen Ordner, den der Dienst gegen einen Verweis
# tauschen kann (Waechter: tests/test_code_schutz.py).
AUSNAHMEN = (
    "data/",                              # Betriebsdaten
    "certs/",                             # Server-Zertifikat (Upload, Let's Encrypt)
    "frontend_info_files/",               # Dokumente im Portal
    "vendor/ai-mouse/",                   # gebaute Windows-Anwendung
    "services/whatsapp-bridge/auth/",     # Anmeldung der WhatsApp-Bridge
    "services/whatsapp-bridge/.wwebjs_auth/",
    "services/whatsapp-bridge/contacts.json",
    ".env",                               # Google-Zugang wird hier eingetragen
    "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs",   # Marke/Adresse der AI-Maus
)

MELDUNG = ("Der Programmcode ist geschützt: der Dienst darf ihn nicht ändern. "
           "Ausschalten unter KI & System → System-Einstellungen → Code-Schutz.")

# Laenger wartet niemand auf einen Auftrag des Brokers (dlib baut Minuten)
AUFTRAG_MAX_S = 3600


def ist_ausnahme(rel: str) -> bool:
    """Gehoert der Pfad (relativ zur Wurzel) dem Dienst?"""
    for a in AUSNAHMEN:
        if rel == a or (a.endswith("/") and (rel == a[:-1] or rel.startswith(a))):
            return True
    return False


def gesperrt(wurzel: Path | None = None) -> bool:
    """Darf DIESER Prozess den Programmcode nicht aendern, weil er root gehoert?

    root selbst ist nie gesperrt. Ein Baum, der weder uns noch root gehoert, ist
    kein Code-Schutz, sondern ein Rechteschaden – dafuer gibt es die Diagnose in
    update_manager."""
    if os.geteuid() == 0:
        return False
    try:
        st = os.stat((wurzel or WURZEL) / "backend")
    except OSError:
        return False
    return st.st_uid == 0 and not os.access((wurzel or WURZEL) / "backend", os.W_OK)


def git_optionen(wurzel: Path | None = None) -> list[str]:
    """``safe.directory`` fuer lesende git-Aufrufe in einem Baum, der root gehoert.

    git verweigert sonst ("dubious ownership"). Als Befehlszeilen-Option gilt der
    Eintrag nur fuer diesen einen Aufruf und nur fuer diesen einen Baum."""
    return ["-c", "safe.directory=%s" % (wurzel or WURZEL)]


# ── Auftraege an den Broker ──────────────────────────────────────────────────

def auftrag(art: str, skill: str = "", *, melde=None, user: str = "system",
            frist_s: int = AUFTRAG_MAX_S) -> dict:
    """Paket-Auftrag starten und bis zum Ende warten (blockierend, aus einem Thread).

    ``art``: ``kern`` (requirements.lock), ``skill`` (Pakete eines Skills) oder
    ``node`` (Node-Pakete eines Skills). Der Broker nimmt KEINE Paketnamen an: was
    installiert wird, liest er selbst aus den root-eigenen Lock-Dateien."""
    from backend import broker_client
    start = broker_client.call_sync("broker.code_auftrag", {"art": art, "skill": skill, "by": user},
                                    user=user, timeout=60)
    if not start.get("ok"):
        return {"ok": False, "fehler": str(start.get("meldung") or start.get("error") or "Broker-Fehler")}
    kennung, gezeigt, ende = start.get("kennung"), 0, time.monotonic() + frist_s
    while time.monotonic() < ende:
        time.sleep(2)
        s = broker_client.call_sync("broker.code_status", {}, user=user, timeout=30)
        lauf = s.get("lauf") or {}
        if not s.get("ok") or lauf.get("kennung") != kennung:
            # Broker gerade im Neustart bzw. Stand noch nicht geschrieben
            continue
        zeilen = lauf.get("protokoll") or []
        if melde:
            for z in zeilen[gezeigt:]:
                melde(z)
        gezeigt = len(zeilen)
        if not lauf.get("laeuft"):
            return {"ok": bool(lauf.get("erfolg")), "fehler": str(lauf.get("fehler") or ""),
                    "geaendert": lauf.get("geaendert") or []}
    return {"ok": False, "fehler": "Zeitüberschreitung beim Warten auf den Root-Broker"}


def pip_ersatz(art: str, skill: str = "", melde=None) -> subprocess.CompletedProcess:
    """``auftrag`` in der Antwortform von ``subprocess.run`` – so bleiben die
    Auswertungen in abhaengigkeiten.py und skills/manager.py dieselben."""
    erg = auftrag(art, skill, melde=melde)
    return subprocess.CompletedProcess(["broker", art, skill], 0 if erg["ok"] else 1,
                                       "\n".join(erg.get("geaendert") or []), erg["fehler"])
