"""Kachel /vemas: Laeufe und Werkzeuge ohne Internet (Betreibervorgabe 2026-12-20).

Woertlich: "VEMAS darf GAR NICHT ins Internet" – praezisiert: das gilt
AUSSCHLIESSLICH fuer die Kachel /vemas und die dort angebotenen Werkzeuge,
nicht fuer VEMAS-Daten in anderen Laeufen. Ein normaler Chat, der ein
``vemas_*``-Werkzeug ruft, bleibt unveraendert.

Durchsetzung in zwei Teilen:

1. Die Kachel-Einstiege (``/api/vemas/ask``, ``/api/vemas/sales``) starten
   ihren Lauf mit ``internet: False``. Damit greift die bestehende
   Internetsperre im Dispatch (``agent._INTERNET_TOOLS``, ``requires_internet``
   der MCP-Werkzeuge, Shell mit Netz-Treffer) und die Shell laeuft als
   netzgesperrter Sandbox-Benutzer (``--unshare-net``, harte Grenze).
2. Diese Klammer (``scope``) markiert den Kachel-Lauf. Der Dispatch weist darin
   zusaetzlich die Werkzeuge ab, die die Internetsperre nicht erfasst, weil sie
   ihre Freigabe am BENUTZER statt am Lauf pruefen oder ueber einen anderen
   Kanal nach aussen gehen (``NETZ_ZUSATZ``).

Nur Standardbibliothek; keine Abhaengigkeit zu Agent oder Konfiguration.
"""
from __future__ import annotations

import contextlib
import contextvars

# Werkzeuge mit Netz nach aussen, die die Internetsperre (``internet: False``)
# nicht erfasst: Copilot prueft die Freigabe des Benutzers, die Messenger
# senden ins Internet, der Desktop hat einen Browser mit Netz.
NETZ_ZUSATZ = frozenset({
    "copilot_recherche",
    "whatsapp_send", "telegram_send",
    "desktop_control", "vision_control", "windows_desktop", "android_desktop",
})

GRUND = ("Zugriff verweigert: Auswertungen aus der VEMAS-Seite laufen ohne "
         "Internet – das Werkzeug '{name}' greift nach aussen.")

_cv: contextvars.ContextVar = contextvars.ContextVar("jarvis_vemas_kachel", default=False)


def aktiv() -> bool:
    """Laeuft der Code in einem Lauf der Kachel /vemas?"""
    return bool(_cv.get())


@contextlib.contextmanager
def scope():
    """Klammer um einen Lauf der Kachel /vemas (Kind-Tasks erben sie)."""
    tok = _cv.set(True)
    try:
        yield
    finally:
        _cv.reset(tok)


def werkzeug_grund(name: str) -> str:
    """Absagetext fuer ein Werkzeug mit Netz nach aussen im Kachel-Lauf,
    sonst ``""``. Ausserhalb der Kachel immer ``""``."""
    if aktiv() and name in NETZ_ZUSATZ:
        return GRUND.format(name=name)
    return ""
