"""Marke, Adresse und Farbe in die Dateien der Jira-Erweiterung eintragen.

EINE Fassung fuer zwei Wege (2026-12-13):
  * ``backend/jira_assist.py`` baut das ZIP zum Herunterladen (Dienst),
  * ``backend/broker/erweiterung.py`` baut das signierte Paket fuer die
    Verteilung per Gruppenrichtlinie (Root-Broker, System-Python).
Deshalb nur Standardbibliothek und keine Importe aus dem uebrigen Backend: was
hier steht, laedt der Broker als root.

Die Begruendungen zu den einzelnen Feldern stehen in ``jira_assist``
(``_manifest_gebrandet``, ``_popup_gebrandet``).
"""

from __future__ import annotations

import re

HEXFARBE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
BESCHREIBUNG = ("Fasst das offene Jira-Ticket zusammen und schlägt "
                "eine Antwort an den Kunden vor.")


def manifest_eintragen(m: dict, marke: str, hosts: list[str]) -> dict:
    """Name, Beschreibung, jedes ``default_title`` und die Host-Rechte setzen.

    Die ``default_title`` als REGEL ueber alle Bloecke, nicht als Liste von
    Pfaden: ein kuenftiger ``*_action``-Block fiele sonst still heraus
    (gemeldet 2026-09-02, Titelleiste der Firefox-Seitenleiste)."""
    m["name"] = "%s für Jira" % marke
    m["description"] = BESCHREIBUNG
    for block in m.values():
        if isinstance(block, dict) and block.get("default_title"):
            block["default_title"] = m["name"]
    hosts = [h for h in hosts if h]
    if hosts:
        m["host_permissions"] = list(dict.fromkeys(hosts))
    return m


def feld_setzen(text: str, name: str, wert: str) -> str:
    """Belegt ``<meta name="…" content="">`` – ohne Wert bleibt der Text stehen.

    ``wert`` muss bereits attributsicher sein (``html.escape(…, quote=True)``
    bzw. gegen ``HEXFARBE`` geprueft)."""
    if not wert:
        return text
    return re.sub(r'(<meta\s+name="%s"\s+content=")([^"]*)(")' % re.escape(name),
                  lambda m: "%s%s%s" % (m.group(1), wert, m.group(3)),
                  text, count=1)
