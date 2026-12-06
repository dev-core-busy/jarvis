"""Ausgangsfilter: Liste "Verbindungen ohne Freigabe" leeren (Admin, seit 2026-12-06).

Die Liste entsteht aus dem Kernel-Journal (``backend/broker/ausgang.py``), und
das Journal wird NICHT angefasst – geleert heisst: der Zeitpunkt des Leerens wird
gemerkt, und der Broker liest danach nur Zeilen, die juenger sind
(``journalctl --since`` plus Feinfilter je Zeile). Wer, wann und wie oft
abgewiesen wurde, bleibt im Journal und im Audit nachlesbar.

Ablage unter ``data/`` (Dienstbenutzer): dort ist AIDE ausgenommen, eine Datei
unter /var/lib oder /etc waere bei jedem Leeren ein Befund. Der Zeitpunkt ist
nur eine Anzeigeeinstellung, keine Sicherheitsentscheidung – der Filter
sperrt bzw. protokolliert unveraendert.

Nur Standardbibliothek.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

DATEI = Path(os.environ.get("JARVIS_AUSGANG_GELEERT",
                            str(Path(__file__).resolve().parent.parent / "data" / "ausgang_geleert.json")))


def lesen() -> dict | None:
    """{"ts": float, "wer": str} oder None (nie geleert, unlesbar, kaputt).

    Unlesbar gilt als "nie geleert": dann zeigt die Liste zu viel, nie zu wenig."""
    try:
        d = json.loads(DATEI.read_text(encoding="utf-8"))
        ts = float(d["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # Ein Zeitpunkt in der Zukunft blendete alles Kommende aus
    if not (0 < ts <= time.time() + 60):
        return None
    # Gekappt wird beim Schreiben (leeren) – eine zweite Kappung hier waere eine
    # zweite Schranke fuer dieselbe Frage
    return {"ts": ts, "wer": str(d.get("wer") or "")}


def leeren(wer: str, jetzt: float | None = None) -> dict:
    """Jetzt als Zeitpunkt des Leerens merken (atomar). Gibt den Eintrag zurueck."""
    e = {"ts": float(time.time() if jetzt is None else jetzt), "wer": str(wer or "")[:120]}
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_name(DATEI.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(e).encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, DATEI)
    return e
