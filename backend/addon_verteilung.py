"""Jira-Erweiterung zentral verteilen – die Seite des Dienstes.

Schluessel, Adressen und Paketbau liegen beim Root-Broker
(``backend/broker/erweiterung.py``, dort steht das Warum). Hier steht nur, was
der Dienst damit macht: den root-eigenen Stand lesen, die zwei oeffentlichen
Abrufe bedienen und einen Neubau anstossen, wenn sich Name, Farbe, Logo oder
der Code der Erweiterung geaendert haben koennten.

DIE ABRUFE SIND OHNE ANMELDUNG: der Browser holt Updates ohne Cookies und ohne
Token. Beide liefern nichts Geheimes – dieselben Dateien hat jeder Arbeitsplatz,
auf dem die Erweiterung laeuft.

DER STAND WIRD NUR GEGLAUBT, WENN ER ROOT GEHOERT. Er entscheidet ueber
``kennungen()``, also darueber, welche Erweiterung nach der Anmeldung am
Firmenkonto den Einmal-Code bekommt (oidc_anmeldung.app_rueck). Im Zweifel: keine.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from xml.sax.saxutils import quoteattr

ABLAGE = Path("/var/lib/jarvis-erweiterung")
ROOT_UID = 0
PFAD_UPDATE = "/erweiterung/jira/updates.xml"
PFAD_PAKET = "/erweiterung/jira/jira.crx"
# Ohne diesen Typ speichert Chrome die Datei bloss ab, statt sie zu installieren.
TYP_PAKET = "application/x-chrome-extension"
NACHSEHEN_S = 600
# Feld der Jira-Konfiguration: der Eintrag, den der Administrator als aktiv gemeldet hat
FELD_AKTIV = "addon_richtlinie_aktiv"
_KENNUNG = re.compile(r"[a-p]{32}")
_letzter_bau = 0.0


def _root_datei(name: str) -> bytes:
    """Inhalt einer Datei der Ablage – nur wenn sie root gehoert, niemand sonst
    sie schreiben darf und sie kein Verweis ist. Sonst ``b""``."""
    try:
        fd = os.open(ABLAGE / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != ROOT_UID or st.st_mode & 0o022:
            return b""
        return f.read()


def stand() -> dict:
    """Der Stand des Brokers – oder ``{}``."""
    try:
        d = json.loads(_root_datei("stand.json") or b"{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def kennungen() -> frozenset:
    """Kennung der zentral verteilten Erweiterung. Auch nach dem Ausschalten:
    installierte Erweiterungen laufen weiter und melden sich weiter an."""
    k = str(stand().get("kennung") or "")
    return frozenset({k}) if _KENNUNG.fullmatch(k) else frozenset()


def richtlinie(d: dict) -> str:
    """Der Eintrag fuer ``ExtensionInstallForcelist`` (Chrome und Edge gleich)."""
    k, basis = str(d.get("kennung") or ""), str(d.get("basis") or "")
    return "%s;%s%s" % (k, basis, PFAD_UPDATE) if _KENNUNG.fullmatch(k) and basis else ""


def anleitung_zentral() -> bool:
    """Soll die Anleitung im Portal sagen "schon installiert"? Nur wenn der
    Administrator GENAU DIESEN Eintrag als in der Gruppenrichtlinie aktiv gemeldet hat –
    ob sie greift, sieht der Server nicht. Der Merker ist der Eintrag selbst: aendert sich
    Adresse oder Kennung, gilt er nicht mehr, und die Anleitung beschreibt wieder den Handweg."""
    from backend.jira_client import get_jira_config  # noqa: PLC0415
    eintrag = richtlinie(stand())
    return bool(eintrag and update_xml()) and get_jira_config().get(FELD_AKTIV) == eintrag


def update_xml() -> str:
    """Antwort auf die Update-Frage des Browsers – ``""``, wenn aus oder ungebaut."""
    d = stand()
    if d.get("an") is not True or not d.get("version") or not _KENNUNG.fullmatch(str(d.get("kennung") or "")):
        return ""
    return ("<?xml version='1.0' encoding='UTF-8'?>\n"
            "<gupdate xmlns='http://www.google.com/update2/response' protocol='2.0'>\n"
            "  <app appid=%s>\n    <updatecheck codebase=%s version=%s hash_sha256=%s />\n  </app>\n</gupdate>\n"
            % (quoteattr(d["kennung"]), quoteattr(str(d.get("basis")) + PFAD_PAKET),
               quoteattr(str(d["version"])), quoteattr(str(d.get("sha256") or ""))))


def paket() -> bytes:
    """Das signierte Paket – ``b""``, wenn aus oder wenn es nicht zum Stand passt."""
    d = stand()
    if d.get("an") is not True:
        return b""
    roh = _root_datei("jira.crx")
    return roh if roh and hashlib.sha256(roh).hexdigest() == d.get("sha256") else b""


def _bau_angaben() -> dict:
    from backend import jira_assist  # noqa: PLC0415
    return {"marke": jira_assist.markenname(),
            "akzent": (jira_assist._branding_fuer_symbol()[0] or "").strip(),
            "symbole": {n: base64.b64encode(b).decode("ascii")
                        for n, b in jira_assist.symbole_bauen().items()}}


async def bauen(user: str = "", warten: bool = False) -> dict:
    """Den Broker das Paket bauen lassen. Er vergleicht selbst: unveraenderter
    Inhalt ergibt kein neues Paket und keine neue Version."""
    global _letzter_bau
    _letzter_bau = time.monotonic()
    from backend import broker_client  # noqa: PLC0415
    ruf = broker_client.call_wartend if warten else broker_client.call
    res = await ruf("broker.erweiterung_bauen", await asyncio.to_thread(_bau_angaben), user=user, timeout=60)
    if not res.get("ok"):
        print("[addon_verteilung] Paket nicht gebaut: %s"
              % str(res.get("meldung") or res.get("error") or "?")[:200], flush=True)
    return res


def nachsehen_faellig() -> bool:
    """Hoechstens alle ``NACHSEHEN_S`` einen Neubau anstossen: der Abruf ist
    ohne Anmeldung erreichbar, seine Haeufigkeit bestimmt also jeder. Wer ``True``
    bekommt, hat den Platz belegt – gleichzeitige Abrufe stossen nur EINEN Bau an."""
    global _letzter_bau
    jetzt = time.monotonic()
    if (_letzter_bau and jetzt - _letzter_bau < NACHSEHEN_S) or stand().get("an") is not True:
        return False
    _letzter_bau = jetzt
    return True


async def beim_start() -> None:
    """Nach einem Update traegt die Broker-Kopie neuen Code: einmal nachbauen."""
    try:
        if stand().get("an") is True:
            await bauen(warten=True)
    except Exception as e:  # noqa: BLE001 - nie den Dienststart stoeren
        print("[addon_verteilung] Nachbau beim Start fehlgeschlagen: %s" % e.__class__.__name__, flush=True)
