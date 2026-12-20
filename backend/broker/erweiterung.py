"""Jira-Erweiterung zentral verteilen: Signierschluessel und signiertes Paket (als root).

WARUM (2026-12-13)
------------------
Chrome und Edge installieren eine Erweiterung vom eigenen Server nur ueber eine
Gruppenrichtlinie (``ExtensionInstallForcelist``), und nur als signiertes Paket
(CRX3). Der bisherige Weg (ZIP entpacken, Entwicklermodus) bleibt daneben
bestehen – dieses Modul fasst ihn nicht an. Vorgabe: aus.

WARUM IM BROKER
---------------
Wer den Signierschluessel hat und die Auslieferung beherrscht, bringt Code in
jeden Browser des Hauses. Deshalb liegt der Schluessel bei root, und der Broker
baut das Paket SELBST aus seiner root-eigenen Kopie von ``browser-addon/``. Der
Dienst liefert nur Marke, Farbe und Symbole, und die werden geprueft. Die
Adressen (wohin das Fenster seine Anmeldung schickt) stehen im root-eigenen
Stand und aendern sich nur mit Freigabe-Code (meta.py).

KENNUNG
-------
Chrome leitet die Kennung aus dem oeffentlichen Schluessel ab: ein neuer
Schluessel waere eine ANDERE Erweiterung, jede Richtlinie muesste geaendert
werden. Er wird deshalb genau einmal erzeugt und nie still ersetzt – auch nicht,
wenn er ein Verweis auf eine gerade nicht eingehaengte Datenplatte ist.

VERSION
-------
``<Version im Manifest>.<laufende Nummer>``. Die Nummer steigt bei JEDER
Aenderung des Inhalts (auch Logo, Farbe, Adresse): Browser holen ein Update nur
bei hoeherer Version. Gleicher Inhalt = kein neues Paket. Die Version sinkt
nie, auch nicht nach einem Rueckweg auf einen alten Stand der Quelle: der Stamm
ist mindestens der des zuletzt gebauten Pakets (Stand unter /var/lib, nicht in
``data/`` – ``jarvis-rueckweg zurueck --mit-daten`` legt ihn nicht zurueck).

Nur Standardbibliothek und ``openssl`` (System-Python des Brokers).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import io
import json
import os
import re
import struct
import subprocess
import threading
import time
import zipfile
from pathlib import Path

from backend import addon_marke
from backend.broker.paketquelle import Meldung, antwort

# Testwurzel: alle Systempfade darunter (Waechter tests/test_erweiterung_verteilung.py)
W = os.environ.get("JARVIS_ERWEITERUNG_WURZEL", "")
SCHLUESSEL = "/etc/jarvis/erweiterung-signatur.pem"
ZUSTAND_DIR = "/var/lib/jarvis-erweiterung"
STAND = ZUSTAND_DIR + "/stand.json"
PAKET = ZUSTAND_DIR + "/jira.crx"
# Die root-eigene Kopie neben diesem Modul, nie /opt/jarvis
QUELLE = Path(__file__).resolve().parents[2] / "browser-addon"

# Dieselbe Liste wie jira_assist.PAKET_DATEIEN (Drift prueft der Waechter)
DATEIEN = ("background.js", "popup.html", "popup.js", "popup.css",
           "einfuegen.js", "ansicht.js")
SYMBOLE = ("icons/icon-16.png", "icons/icon-32.png", "icons/icon-48.png",
           "icons/icon-128.png")
PFAD_UPDATE = "/erweiterung/jira/updates.xml"
PFAD_PAKET = "/erweiterung/jira/jira.crx"
RSA_BITS = 3072
MAX_SYMBOL = 64 * 1024
MAX_NUMMER = 65535          # Grenze je Teil einer Chrome-Version
# Befund Q14 (2026-12-14): Marke, Farbe und Symbole liefert der Dienst. Wechselt er
# sie im Kreis, entsteht je Aufruf ein Paket mit der naechsten Nummer – nach 65.535
# (rund 22 Minuten) gab es kein Update mehr. Deshalb hoechstens BAU_JE_TAG Neubauten
# in 24 Stunden (aufbrauchen dauert damit Jahre), und eine neue Fassung der Quelle
# (hoeherer Stamm) beginnt wieder bei 1 – x.y.(z+1).1 ist neuer als x.y.z.N.
BAU_JE_TAG = 30
BAU_FENSTER_S = 24 * 3600

_ADRESSE = re.compile(r"^https://(?P<host>[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)(?::(?P<port>\d{1,5}))?$")
_VERSION = re.compile(r"^\d{1,5}(?:\.\d{1,5}){0,2}$")
_PNG = b"\x89PNG\r\n\x1a\n"
_sperre = threading.Lock()


class Fehler(Exception):
    """Traegt eine ``Meldung`` fuer die Oberflaeche."""

    def __init__(self, meldung: Meldung):
        super().__init__(str(meldung))
        self.meldung = meldung


def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


def _openssl(args: list[str], eingabe: bytes | None = None) -> bytes:
    try:
        p = subprocess.run(["openssl", *args], input=eingabe, capture_output=True, timeout=60,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError) as e:
        raise Fehler(Meldung("openssl", "openssl ließ sich nicht ausführen: {grund}",
                             grund=e.__class__.__name__)) from e
    if p.returncode != 0:
        grund = (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1][:160]
        raise Fehler(Meldung("openssl", "openssl ließ sich nicht ausführen: {grund}", grund=grund))
    return p.stdout


def _schreiben(pfad: str, inhalt: bytes, modus: int) -> None:
    ziel = _p(pfad)
    tmp = ziel.with_name("." + ziel.name + ".neu")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modus)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(inhalt)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, modus)
        os.replace(tmp, ziel)
    finally:
        tmp.unlink(missing_ok=True)


def _lesen() -> dict:
    """Der Stand. Fehlt er, ist er leer; ist er KAPUTT, wirft es – ein leerer
    Stand finge die laufende Nummer von vorn an, und kein Browser holte je
    wieder ein Update."""
    try:
        roh = _p(STAND).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        d = json.loads(roh)
        if not isinstance(d, dict):
            raise ValueError("kein Objekt")
        return d
    except ValueError as e:
        raise Fehler(Meldung("stand_kaputt", "Der gespeicherte Stand ist unlesbar: {pfad}",
                             pfad=STAND)) from e


def _merken(d: dict) -> None:
    _p(ZUSTAND_DIR).mkdir(mode=0o755, parents=True, exist_ok=True)
    os.chmod(_p(ZUSTAND_DIR), 0o755)     # unabhaengig von der umask: der Dienst liest hier
    _schreiben(STAND, (json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode(), 0o644)


# ── Eingaben ─────────────────────────────────────────────────────────────────

def adresse_pruefen(wert, feld: str) -> str:
    """``https://host[:port]`` oder ``Fehler``. Nur https: ueber http ginge das
    Anmelde-Token im Klartext."""
    w = str(wert or "").strip().rstrip("/").lower()
    m = _ADRESSE.match(w)
    ok = bool(m) and len(w) <= 300 and ".." not in w
    if ok and m.group("port") and not 1 <= int(m.group("port")) <= 65535:
        ok = False
    if ok and (m.group("host") == "localhost" or m.group("host").endswith(".localhost")
               or m.group("host").startswith("127.")):
        ok = False
    if not ok:
        raise Fehler(Meldung("adresse_basis", "Die Adresse dieses Servers ist ungültig (nur https://name, ohne Pfad)")
                     if feld == "basis" else
                     Meldung("adresse_jira", "Die Jira-Adresse ist ungültig (nur https://name, ohne Pfad)"))
    return w


def _marke_pruefen(wert) -> str:
    marke = " ".join(str(wert or "").split())[:40]
    if not marke or not marke.isprintable():
        raise Fehler(Meldung("marke", "Der Anzeigename ist ungültig"))
    return marke


def _symbole_pruefen(wert) -> dict[str, bytes]:
    """Nur die festen Namen, nur PNG, nur klein. Was fehlt, kommt aus der Quelle."""
    raus: dict[str, bytes] = {}
    for name, b64 in (wert if isinstance(wert, dict) else {}).items():
        try:
            roh = base64.b64decode(str(b64), validate=True)
        except (binascii.Error, ValueError):
            roh = b""
        if name not in SYMBOLE or not roh.startswith(_PNG) or len(roh) > MAX_SYMBOL:
            raise Fehler(Meldung("symbol", "Ein Symbol der Erweiterung ist ungültig"))
        raus[name] = roh
    return raus


# ── Schluessel ───────────────────────────────────────────────────────────────

def _schluessel_da() -> bool:
    return os.path.lexists(_p(SCHLUESSEL))


def _schluessel_anlegen() -> None:
    """Einmal erzeugen. Ein vorhandener Eintrag – auch ein Verweis, dessen Ziel
    gerade fehlt – bleibt immer stehen."""
    if _schluessel_da():
        return
    pem = _openssl(["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:%d" % RSA_BITS])
    _schreiben(SCHLUESSEL, pem, 0o600)


def _oeffentlich() -> bytes:
    """Der oeffentliche Schluessel (SubjectPublicKeyInfo, DER)."""
    if not _p(SCHLUESSEL).is_file():
        raise Fehler(Meldung("schluessel_fehlt", "Der Signierschlüssel fehlt oder ist nicht erreichbar: {pfad}",
                             pfad=SCHLUESSEL))
    return _openssl(["pkey", "-in", str(_p(SCHLUESSEL)), "-pubout", "-outform", "DER"])


def kennung_aus(der: bytes) -> str:
    """Chromes Kennung: sha256 des Schluessels, erste 32 Hex-Zeichen als a–p."""
    return "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(der).hexdigest()[:32])


# ── Paket ────────────────────────────────────────────────────────────────────

def _varint(n: int) -> bytes:
    raus = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        raus.append(b | (0x80 if n else 0))
        if not n:
            return bytes(raus)


def _feld(nummer: int, wert: bytes) -> bytes:
    """Protobuf-Feld vom Typ ``bytes``."""
    return _varint(nummer << 3 | 2) + _varint(len(wert)) + wert


def crx3(archiv: bytes, der: bytes, signieren) -> bytes:
    """CRX3 nach ``components/crx_file/crx3.proto`` (Chromium): Kopf mit einem
    RSA-Nachweis, danach das ZIP. Signiert wird eine Marke, die Laenge der
    ``signed_header_data``, diese selbst und das ZIP."""
    kopfdaten = _feld(1, hashlib.sha256(der).digest()[:16])
    signatur = signieren(b"CRX3 SignedData\x00" + struct.pack("<I", len(kopfdaten)) + kopfdaten + archiv)
    kopf = _feld(2, _feld(1, der) + _feld(2, signatur)) + _feld(10000, kopfdaten)
    return b"Cr24" + struct.pack("<II", 3, len(kopf)) + kopf + archiv


def _dateien(marke: str, akzent: str, symbole: dict[str, bytes], basis: str, jira: str) -> tuple[dict, dict]:
    """(Manifest ohne Version, uebrige Dateien) aus der root-eigenen Quelle."""
    fehlend = [n for n in ("manifest.json", *DATEIEN, *SYMBOLE) if not (QUELLE / n).is_file()]
    if fehlend:
        raise Fehler(Meldung("quelle_fehlt", "Die Erweiterung fehlt in der Kopie des Root-Dienstes: {was}",
                             was=", ".join(fehlend)[:120]))
    m = json.loads((QUELLE / "manifest.json").read_text(encoding="utf-8"))
    # ``key`` legt die Kennung der von Hand geladenen Fassung fest. Hier bestimmt
    # sie der Signierschluessel; beides zugleich lehnt der Browser ab.
    m.pop("key", None)
    addon_marke.manifest_eintragen(m, marke, [basis + "/*", (jira + "/*") if jira else ""])
    m["update_url"] = basis + PFAD_UPDATE
    raus = {n: (QUELLE / n).read_bytes() for n in DATEIEN}
    fenster = raus["popup.html"].decode("utf-8")
    for name, wert in (("marke", html.escape(marke, quote=True)), ("basis", html.escape(basis, quote=True)),
                       ("akzent", akzent)):
        fenster = addon_marke.feld_setzen(fenster, name, wert)
    raus["popup.html"] = fenster.encode("utf-8")
    for n in SYMBOLE:
        raus[n] = symbole.get(n) or (QUELLE / n).read_bytes()
    return m, raus


def _packen(dateien: dict[str, bytes]) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(dateien):
            # feste Zeit: gleicher Inhalt ergibt dasselbe Archiv
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), dateien[name], zipfile.ZIP_DEFLATED)
    return puffer.getvalue()


def _paket_heil(d: dict) -> bool:
    try:
        return hashlib.sha256(_p(PAKET).read_bytes()).hexdigest() == d.get("sha256")
    except OSError:
        return False


# ── Ops (Aufruf aus meta.py) ─────────────────────────────────────────────────

def status() -> dict:
    """Nur lesen. Der Schluessel selbst steht nie in der Antwort."""
    try:
        d = _lesen()
    except Fehler as e:
        return antwort(False, e.meldung)
    felder = ("an", "kennung", "basis", "jira", "version", "gebaut", "marke")
    return {"ok": True, **{f: d.get(f) for f in felder}, "an": d.get("an") is True,
            "eingerichtet": bool(d.get("kennung")), "schluessel": _p(SCHLUESSEL).is_file(),
            "paket": _paket_heil(d)}


def einrichten(basis, jira) -> dict:
    """Adressen festlegen, Schluessel beim ersten Mal erzeugen, einschalten.
    Das Paket baut danach ``bauen``."""
    with _sperre:
        try:
            b = adresse_pruefen(basis, "basis")
            j = adresse_pruefen(jira, "jira") if str(jira or "").strip() else ""
            d = _lesen()
            if d.get("kennung") and not _schluessel_da():
                # Kennung vergeben, Schluessel weg: ein neuer waere eine andere Erweiterung
                raise Fehler(Meldung("schluessel_fehlt",
                                     "Der Signierschlüssel fehlt oder ist nicht erreichbar: {pfad}",
                                     pfad=SCHLUESSEL))
            _schluessel_anlegen()
            kennung = kennung_aus(_oeffentlich())
            if d.get("kennung") and d["kennung"] != kennung:
                raise Fehler(Meldung("schluessel_anders",
                                     "Der Signierschlüssel passt nicht zur vergebenen Kennung {kennung}",
                                     kennung=d["kennung"]))
            d.update({"an": True, "kennung": kennung, "basis": b, "jira": j})
            _merken(d)
        except Fehler as e:
            return antwort(False, e.meldung)
    return antwort(True, Meldung("eingerichtet", "Eingerichtet"), kennung=kennung)


def aus() -> dict:
    """Auslieferung beenden. Schluessel, Kennung und laufende Nummer bleiben:
    ein spaeteres Einschalten setzt dieselbe Erweiterung fort."""
    with _sperre:
        try:
            d = _lesen()
            if d:
                d["an"] = False
                _merken(d)
        except Fehler as e:
            return antwort(False, e.meldung)
    return antwort(True, Meldung("aus", "Ausgeschaltet. Bereits installierte Erweiterungen laufen weiter, "
                                        "bekommen aber keine Updates."))


def _stamm3(stamm: str) -> tuple[int, int, int]:
    """"1.2" -> (1, 2, 0); Unlesbares -> (0, 0, 0)."""
    try:
        t = [int(x) for x in str(stamm).split(".")[:3]]
    except ValueError:
        return (0, 0, 0)
    return tuple((t + [0, 0, 0])[:3])


def _stamm_von(d: dict) -> str:
    """Stamm des zuletzt gebauten Pakets: die ersten drei Teile seiner Version."""
    return ".".join(str(d.get("version") or "").split(".")[:3])


def bauen(marke, akzent, symbole) -> dict:
    """Paket aus der root-eigenen Quelle bauen und signieren, wenn sich der
    Inhalt geaendert hat. ``neu`` in der Antwort sagt, ob etwas entstand."""
    with _sperre:
        try:
            d = _lesen()
            if d.get("an") is not True:
                raise Fehler(Meldung("nicht_an", "Die zentrale Verteilung ist nicht eingeschaltet"))
            m, dateien = _dateien(_marke_pruefen(marke),
                                  str(akzent) if addon_marke.HEXFARBE.fullmatch(str(akzent or "")) else "",
                                  _symbole_pruefen(symbole), d["basis"], d["jira"])
            stamm = str(m.pop("version", ""))
            if not _VERSION.match(stamm):
                raise Fehler(Meldung("version", "Die Version der Erweiterung ist ungültig: {version}",
                                     version=stamm[:20]))
            ohne_version = {**dateien, "manifest.json": json.dumps(m, ensure_ascii=False, sort_keys=True).encode()}
            h = hashlib.sha256(stamm.encode())
            for name in sorted(ohne_version):
                h.update(b"\0" + name.encode() + b"\0" + hashlib.sha256(ohne_version[name]).digest())
            if d.get("inhalt") == h.hexdigest() and _paket_heil(d):
                return antwort(True, Meldung("unveraendert", "Das Paket ist aktuell (Version {version})",
                                             version=d["version"]), neu=False, version=d["version"])
            der = _oeffentlich()
            if kennung_aus(der) != d["kennung"]:
                raise Fehler(Meldung("schluessel_anders",
                                     "Der Signierschlüssel passt nicht zur vergebenen Kennung {kennung}",
                                     kennung=d["kennung"]))
            jetzt = time.time()
            bauten = sorted(t for t in (d.get("bauten") or []) if isinstance(t, (int, float))
                            and jetzt - BAU_FENSTER_S < t <= jetzt + 60)
            if len(bauten) >= BAU_JE_TAG:
                frei = bauten[len(bauten) - BAU_JE_TAG] + BAU_FENSTER_S
                raise Fehler(Meldung("gedrosselt", "In den letzten 24 Stunden wurde die Erweiterung {anzahl}-mal "
                                     "neu gebaut – der nächste Bau ist in {minuten} Minuten möglich",
                                     anzahl=BAU_JE_TAG, minuten=max(1, int((frei - jetzt) // 60) + 1)))
            # Befund Niedrig 1 (2026-12-20): nach ``jarvis-rueckweg zurueck`` traegt die
            # Quelle einen AELTEREN Stamm, der Stand hier (ausserhalb von data/ und Code,
            # vom Rueckweg nie zurueckgelegt) den zuletzt ausgelieferten. Mit dem alten
            # Stamm sank die Version (x.y.z-1.N+1 < x.y.z.N), und Browser holten kein
            # Update mehr. Deshalb nie unter den Stamm des letzten Pakets: die Version
            # steigt monoton, die Quelle liefert nur den Inhalt.
            stamm3 = max(_stamm3(stamm), _stamm3(_stamm_von(d)))
            nummer = (1 if _stamm3(_stamm_von(d)) < stamm3 else int(d.get("nummer") or 0) + 1)
            if nummer > MAX_NUMMER:
                raise Fehler(Meldung("version", "Die Version der Erweiterung ist ungültig: {version}",
                                     version=str(nummer)))
            m["version"] = ".".join(str(t) for t in stamm3) + ".%d" % nummer
            dateien["manifest.json"] = json.dumps(m, ensure_ascii=False, indent=2).encode()
            crx = crx3(_packen(dateien), der,
                       lambda roh: _openssl(["dgst", "-sha256", "-sign", str(_p(SCHLUESSEL)), "-binary"], roh))
            # Zuerst das Paket, dann der Stand: wer dazwischen liest, sieht die alte
            # Version mit einem Paket, dessen Pruefsumme nicht passt (der Dienst
            # liefert dann nichts aus) – nie eine Version ohne Paket.
            _schreiben(PAKET, crx, 0o644)
            d.update({"inhalt": h.hexdigest(), "nummer": nummer, "version": m["version"],
                      "bauten": [*bauten, jetzt][-BAU_JE_TAG:],
                      "sha256": hashlib.sha256(crx).hexdigest(), "gebaut": int(time.time()),
                      "marke": m["name"]})
            _merken(d)
        except Fehler as e:
            return antwort(False, e.meldung)
    return antwort(True, Meldung("gebaut", "Paket gebaut (Version {version})", version=m["version"]),
                   neu=True, version=m["version"])
