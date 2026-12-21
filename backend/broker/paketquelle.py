"""Paketquelle: zentraler Spiegel statt oeffentlicher Paketquellen (als root).

WARUM (ECHT 07.12.2026)
-----------------------
Der Betreiber hat ECHT von Hand auf einen internen Spiegel umgestellt (aptly,
signiert mit eigenem Schluessel, Zugang nur mit Client-Zertifikat). Drei Folgen
fielen erst danach auf:
  * Die NodeSource-Quelle war auskommentiert – der taegliche Node-Lauf scheiterte
    am Ausgangsfilter und haette danach "neuester Stand" gemeldet, ohne etwas zu
    pruefen (deploy/security/node_aktualisieren.sh, seitdem behoben).
  * Der Spiegel nennt seine Sicherheits-Quelle ``Label: debian-security
    trixie-security`` statt ``Debian-Security`` – die automatischen
    Sicherheitsupdates (Muster ``label=Debian-Security``) spielten STILL nichts
    mehr ein.
  * Handarbeit unter /etc/apt kennt der AIDE-Abgleich nicht.
Dieses Modul macht daraus einen Schalter unter Einstellungen -> KI & System ->
Paket-Updates und Integritaet -> Paketquelle.

WAS ``speichern`` TUT (fail-closed)
-----------------------------------
1. Eingaben pruefen (Adresse, Quellen, PGP-Schluessel, Zertifikate, Schluessel
   passt zum Zertifikat).
2. PROBE in einem Wegwerf-Verzeichnis unter /run: ``apt-get update --error-on=any``
   NUR gegen den Spiegel, mit dem neuen Schluessel und Zertifikat. Scheitert sie,
   bleibt am System alles, wie es war.
3. Erst dann: Schluessel/Zertifikate nach ``/etc/apt/jarvis-spiegel/``,
   ``jarvis-spiegel.sources``, mTLS in ``60jarvis-spiegel``, Muster fuer die
   Sicherheitsupdates in ``53jarvis-spiegel-unattended``. JEDE andere aktive Quelle
   wird abgeschaltet (Zeilen mit Marke auskommentiert, Original gesichert); die
   NodeSource-Quelle zeigt auf den Node-Pfad des Spiegels oder ist aus.
4. ``apt-get update`` gegen das System – das Ergebnis steht in der Antwort.
``aus`` legt die gesicherten Originale zurueck, aber nur, wo die Datei noch genau
so aussieht, wie dieses Modul sie hinterlassen hat (sonst bleibt sie und die
Antwort nennt sie).

LYNIS (ECHT 11.12.2026)
-----------------------
lynis PKGS-7388 sucht die Sicherheitsquelle mit ``security/? `` (Leerzeichen
danach) – im deb822-Format steht ``trixie-security`` am Zeilenende, die Quelle des
Spiegels zaehlt also nie: Warnung, 0 von 3 Punkten, Index 83 statt 84. Solange der
Spiegel MIT Muster fuer die Sicherheitsupdates eingerichtet ist (``UU_CONF``),
steht deshalb ``debian-skip-security-repository=yes`` unter einer eigenen Marke in
``/etc/lynis/custom.prf`` (``lynis_abgleichen``: beim Speichern, beim Ausschalten
und beim Broker-Start – sonst erreichte die Zeile einen Server mit laengst
eingerichtetem Spiegel nie). Fremde Zeilen der Datei bleiben unberuehrt.

Freigabe-Code (meta.py): ``speichern`` und ``aus`` – beides bestimmt, woher root
Programme installiert. ``pruefen`` schreibt nichts.

Der private Client-Schluessel geht nur hinein, nie heraus: Status und Audit nennen
"hinterlegt", nie den Inhalt. Leer gelassene Felder behalten den hinterlegten Wert.

Nur Standardbibliothek (System-Python des Brokers).
"""

from __future__ import annotations

import grp
import hashlib
import json
import os
import re
import shutil
import subprocess
import secrets
import tempfile
import threading
import time
from pathlib import Path

# Testwurzel: alle Systempfade darunter (Waechter tests/test_paketquelle.py)
W = os.environ.get("JARVIS_PAKETQUELLE_WURZEL", "")
BROKER_CONF = os.environ.get("JARVIS_BROKER_CONF", "/etc/jarvis/broker.conf")

ABLAGE = "/etc/apt/jarvis-spiegel"
SCHLUESSEL = ABLAGE + "/schluessel.asc"
CA = ABLAGE + "/ca.crt"
ZERT = ABLAGE + "/client.crt"
PRIVAT = ABLAGE + "/client.key"
QUELLE = "/etc/apt/sources.list.d/jarvis-spiegel.sources"
NODE_QUELLE = "/etc/apt/sources.list.d/nodesource.sources"
MTLS_CONF = "/etc/apt/apt.conf.d/60jarvis-spiegel"
UU_CONF = "/etc/apt/apt.conf.d/53jarvis-spiegel-unattended"
SOURCES_LIST = "/etc/apt/sources.list"
SOURCES_D = "/etc/apt/sources.list.d"
OS_RELEASE = "/etc/os-release"
ZUSTAND_DIR = "/var/lib/jarvis-paketquelle"
ZUSTAND = ZUSTAND_DIR + "/zustand.json"
VORHER_DIR = ZUSTAND_DIR + "/vorher"

MARKE = "#jarvis-spiegel# "
LYNIS_PRF = "/etc/lynis/custom.prf"
# Eigener Block: Marke + genau die folgende Zeile. Kommentare (``^#``) liest lynis nicht.
LYNIS_MARKE = ("# jarvis-spiegel: Sicherheitsupdates kommen vom zentralen Spiegel (deb822-Quelle),"
               " lynis PKGS-7388 erkennt das Format nicht")
LYNIS_ZEILE = "debian-skip-security-repository=yes"
KOPF = ("# Von Jarvis verwaltet (Einstellungen -> Paket-Updates und Integritaet ->\n"
        "# Paketquelle). Aenderungen von Hand werden beim naechsten Speichern ersetzt.\n")

PROBE_TIMEOUT = 120
UPDATE_TIMEOUT = 300
MAX_QUELLEN = 20
MAX_PEM = 16 * 1024
MAX_PGP = 256 * 1024     # Debians Archivschluessel allein: 75 KB als ASCII

# Nur https (Befund Q14): ueber http haengt die Antwort des Spiegels an jedem
# Netzwerkgeraet dazwischen, und die Probe laeuft als root.
_URL = re.compile(r"^https://(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)"
                  r"(?::(?P<port>\d{1,5}))?(?P<pfad>(?:/[A-Za-z0-9._~-]+)*)/?$")
_PFAD = re.compile(r"^[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*$")
_WORT = re.compile(r"^[A-Za-z0-9._~-]{1,64}$")
_PGP = re.compile(r"^-----BEGIN PGP PUBLIC KEY BLOCK-----\n[\s\S]+\n-----END PGP PUBLIC KEY BLOCK-----$")
_CERT = re.compile(r"^(-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?)+$")
_KEY = re.compile(r"^-----BEGIN (?P<art>(?:RSA |EC |ENCRYPTED )?PRIVATE KEY)-----\n"
                  r"[A-Za-z0-9+/=\n:,-]+-----END (?P=art)-----$")


# ── Kleinkram ────────────────────────────────────────────────────────────────

def _p(pfad: str) -> Path:
    return Path(W + pfad) if W else Path(pfad)


class Meldung(str):
    """Ein Satz MIT Kennung und Werten – die Oberflaeche uebersetzt ``pq.m_<code>``."""

    def __new__(cls, code: str, satz: str, **werte):
        werte = {k: (v if isinstance(v, (int, float)) else str(v)) for k, v in werte.items()}
        # Werte eingesetzt (Journal, Audit, Rueckfall der Oberflaeche); NICHT str.format –
        # ein Wert mit geschweiften Klammern (Fehlertext von apt) wuerde sonst werfen
        for k, v in werte.items():
            satz = satz.replace("{" + k + "}", str(v))
        o = str.__new__(cls, satz)
        o.code = code
        o.werte = werte
        return o


def antwort(ok: bool, m, **felder) -> dict:
    return {"ok": ok, "meldung": str(m), "code": getattr(m, "code", ""),
            "werte": dict(getattr(m, "werte", {}) or {}), **felder}


def _lauf(befehl: list[str], timeout: int = 60, eingabe: str | None = None,
          umgebung: dict | None = None) -> subprocess.CompletedProcess:
    umg = dict(os.environ, LC_ALL="C", LANG="C", DEBIAN_FRONTEND="noninteractive")
    umg.update(umgebung or {})
    try:
        return subprocess.run(befehl, capture_output=True, text=True, timeout=timeout,
                              input=eingabe, env=umg)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(befehl, 124, "", f"nach {timeout} s abgebrochen")
    except OSError as e:
        return subprocess.CompletedProcess(befehl, 127, "", str(e))


def _sha(daten: bytes | None) -> str | None:
    return hashlib.sha256(daten).hexdigest() if daten is not None else None


def _lesen(pfad: str) -> str | None:
    try:
        return _p(pfad).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _schreiben(pfad: str, text: str, modus: int = 0o644, gruppe: str = "") -> None:
    """Atomar schreiben (Hilfsdatei im selben Ordner, dann umbenennen)."""
    ziel = _p(pfad)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(".%s.tmp.%d" % (ziel.name, os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
        os.fchmod(fd, modus)
        if gruppe and not W:
            os.fchown(fd, 0, grp.getgrnam(gruppe).gr_gid)
    finally:
        os.close(fd)
    os.replace(tmp, ziel)


def _weg(pfad: str) -> None:
    try:
        _p(pfad).unlink()
    except FileNotFoundError:
        pass


def _norm_text(t) -> str:
    return str(t or "").replace("\r\n", "\n").replace("\r", "\n").strip()


# ── Konfiguration (broker.conf, root-eigen) ──────────────────────────────────

def _konf_roh() -> dict[str, str]:
    werte: dict[str, str] = {}
    try:
        text = Path(BROKER_CONF).read_bytes().decode(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    for z in text.split("\n"):  # nur an \n (Befund R1)
        m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$", z)
        if m:
            werte[m.group(1)] = m.group(2).strip().strip("'\"")
    return werte


def _konf_schreiben(werte: dict[str, str]) -> None:
    """Zeilen ersetzen oder anhaengen; Eigentuemer/Rechte der Datei bleiben.

    Jede Zeile bleibt nach jeder Lesart genau eine (Befund R1): erst alle Werte
    pruefen, dann schreiben; gelesen wird nur an ``\\n``."""
    neue = {}
    for k, v in werte.items():
        neu = '%s="%s"' % (k, v)
        if (not re.fullmatch(r"[A-Z_][A-Z0-9_]*", str(k)) or '"' in str(v)
                or len(neu.splitlines()) != 1 or "\x00" in neu):
            raise ValueError("broker.conf: Wert fuer %s ist nicht einzeilig" % k)
        neue[k] = neu
    pfad = Path(BROKER_CONF)    # eigener Pfad (Umgebung), nicht unter der Testwurzel
    try:
        zeilen = pfad.read_bytes().decode(encoding="utf-8").split("\n")
    except OSError:
        zeilen = []
    if zeilen and zeilen[-1] == "":
        zeilen.pop()
    for k, neu in neue.items():
        treffer = False
        for i, z in enumerate(zeilen):
            if re.match(rf"\s*{k}\s*=", z):
                zeilen[i], treffer = neu, True
        if not treffer:
            zeilen.append(neu)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def codename() -> str:
    for z in (_lesen(OS_RELEASE) or "").splitlines():
        if z.startswith("VERSION_CODENAME="):
            return z.split("=", 1)[1].strip().strip('"')
    return ""


def vorgabe_quellen() -> list[str]:
    c = codename() or "trixie"
    return [f"debian {c} main", f"debian-security {c}-security main"]


def konf() -> dict:
    k = _konf_roh()
    quellen = [q.strip() for q in k.get("PAKET_SPIEGEL_QUELLEN", "").split(";") if q.strip()]
    return {"an": k.get("PAKET_SPIEGEL", "").lower() == "an",
            "url": k.get("PAKET_SPIEGEL_URL", ""),
            "quellen": quellen,
            "node": k.get("PAKET_SPIEGEL_NODE", "").strip()}


# ── Eingaben pruefen ─────────────────────────────────────────────────────────

def url_pruefen(text) -> tuple[str, str, Meldung | None]:
    """-> (url ohne Schraegstrich am Ende, host, Fehler)"""
    t = _norm_text(text)
    m = _URL.match(t)
    if not m or (m.group("port") and not 0 < int(m.group("port")) < 65536) \
            or any(t in (".", "..") for t in m.group("pfad").split("/")):
        return "", "", Meldung("url_ungueltig", "Die Adresse des Spiegels ist ungültig (https://name[:port][/pfad]).")
    return t.rstrip("/"), m.group("host").lower(), None


def zeile_pruefen(z: str) -> tuple[tuple[str, str, list[str]] | None, Meldung | None]:
    teile = z.split()
    if len(teile) < 3:
        return None, Meldung("quelle_form", "Quelle „{zeile}“: erwartet „Pfad Suite Komponente …“.", zeile=z[:80])
    pfad, suite, komp = teile[0].strip("/"), teile[1], teile[2:]
    if ".." in pfad.split("/") or not _PFAD.match(pfad) or not _WORT.match(suite) \
            or not all(_WORT.match(c) for c in komp) or len(komp) > 10:
        return None, Meldung("quelle_zeichen", "Quelle „{zeile}“ enthält unzulässige Zeichen.", zeile=z[:80])
    return (pfad, suite, komp), None


def quellen_pruefen(werte) -> tuple[list[str], Meldung | None]:
    if isinstance(werte, str):
        werte = werte.replace(";", "\n").splitlines()
    zeilen = [" ".join(str(z).split()) for z in (werte or []) if str(z).strip()]
    if not zeilen:
        return [], Meldung("quellen_leer", "Mindestens eine Quelle angeben.")
    if len(zeilen) > MAX_QUELLEN:
        return [], Meldung("quellen_viele", "Höchstens {n} Quellen.", n=MAX_QUELLEN)
    for z in zeilen:
        _, f = zeile_pruefen(z)
        if f:
            return [], f
    return zeilen, None


def node_pruefen(text) -> tuple[str, Meldung | None]:
    z = " ".join(_norm_text(text).split())
    if not z:
        return "", None
    _, f = zeile_pruefen(z)
    return ("", f) if f else (z, None)


def _pem_pruefen(text, muster: re.Pattern, code: str, satz: str) -> tuple[str, Meldung | None]:
    t = _norm_text(text)
    if not t:
        return "", None
    if len(t) > (MAX_PGP if muster is _PGP else MAX_PEM) or not muster.match(t):
        return "", Meldung(code, satz)
    return t + "\n", None


def _gpg_fingerabdruecke(text: str) -> list[str]:
    tmp = tempfile.mkdtemp(prefix="jarvis-pq-gpg-")
    try:
        r = _lauf(["gpg", "--batch", "--show-keys", "--with-colons"], eingabe=text,
                  umgebung={"GNUPGHOME": tmp}, timeout=30)
        return [z.split(":")[9] for z in r.stdout.splitlines() if z.startswith("fpr:")][:5] \
            if r.returncode == 0 else []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _zert_info(text: str) -> dict:
    """Betreff und Ablauf (openssl), ohne Inhalt."""
    r = _lauf(["openssl", "x509", "-noout", "-subject", "-enddate"], eingabe=text, timeout=20)
    info = {"da": True, "betreff": "", "bis": ""}
    for z in r.stdout.splitlines():
        if z.startswith("subject="):
            info["betreff"] = z[8:].strip()[:200]
        elif z.startswith("notAfter="):
            info["bis"] = z[9:].strip()
    return info


def _passt(zert: str, privat: str) -> bool:
    """Gehoert der private Schluessel zum Zertifikat? (oeffentlicher Teil gleich)"""
    a = _lauf(["openssl", "x509", "-noout", "-pubkey"], eingabe=zert, timeout=20)
    b = _lauf(["openssl", "pkey", "-pubout"], eingabe=privat, timeout=20)
    return a.returncode == 0 and b.returncode == 0 and a.stdout.strip() == b.stdout.strip() != ""


# ── Quellen des Systems ──────────────────────────────────────────────────────

def _fremde_dateien() -> list[str]:
    """Alle Quelldateien ausser der eigenen (Systempfade)."""
    namen = [SOURCES_LIST]
    try:
        for e in sorted(os.scandir(_p(SOURCES_D)), key=lambda e: e.name):
            if e.is_file() and e.name.endswith((".list", ".sources")) \
                    and SOURCES_D + "/" + e.name != QUELLE:
                namen.append(SOURCES_D + "/" + e.name)
    except OSError:
        pass
    return namen


def aktive_eintraege(pfad: str, text: str | None) -> list[str]:
    """Aktive Zeilen einer Quelldatei (.list: deb-Zeilen; .sources: URIs je Abschnitt
    ohne ``Enabled: no``)."""
    if not text:
        return []
    if not pfad.endswith(".sources"):
        return [z.strip() for z in text.splitlines()
                if z.strip() and not z.lstrip().startswith("#") and z.split()[0] in ("deb", "deb-src")]
    aktiv = []
    for abschnitt in re.split(r"\n\s*\n", text):
        felder = {}
        for z in abschnitt.splitlines():
            if z.lstrip().startswith("#") or ":" not in z or z[:1].isspace():
                continue
            k, v = z.split(":", 1)
            felder[k.strip().lower()] = v.strip()
        if felder.get("uris") and felder.get("enabled", "yes").lower() != "no":
            aktiv.append(("%s %s %s" % (felder.get("uris"), felder.get("suites", ""),
                                        felder.get("components", ""))).strip())
    return aktiv


def abschalten(text: str) -> str:
    """Jede nicht leere, nicht auskommentierte Zeile mit MARKE auskommentieren."""
    return "".join((MARKE + z if z.strip() and not z.lstrip().startswith("#") else z) + "\n"
                   for z in text.splitlines())


def fremde_apt_konf(host: str) -> list[str]:
    """Andere Dateien in apt.conf.d, die Einstellungen fuer den Spiegel setzen (z. B. ein
    von Hand angelegtes mTLS). apt liest alphabetisch, die spaetere gewinnt – sie werden
    genannt, nicht angefasst."""
    if not host:
        return []
    treffer = []
    try:
        for e in sorted(os.scandir(_p("/etc/apt/apt.conf.d")), key=lambda e: e.name):
            pfad = "/etc/apt/apt.conf.d/" + e.name
            if e.is_file() and pfad not in (MTLS_CONF, UU_CONF) and host in (_lesen(pfad) or ""):
                treffer.append(pfad)
    except OSError:
        pass
    return treffer


def fremde_quellen() -> list[dict]:
    return [{"pfad": p, "eintraege": e} for p in _fremde_dateien()
            if (e := aktive_eintraege(p, _lesen(p)))]


# ── Inhalte, die geschrieben werden ──────────────────────────────────────────

def sources_text(url: str, quellen: list[str], schluessel: str) -> str:
    teile = [KOPF]
    for z in quellen:
        (pfad, suite, komp), _ = zeile_pruefen(z)
        teile.append("\nTypes: deb\nURIs: %s/%s\nSuites: %s\nComponents: %s\nSigned-By: %s\n"
                     % (url, pfad, suite, " ".join(komp), schluessel))
    return "".join(teile)


def mtls_text(host: str, ca: str, zert: str, privat: str) -> str:
    zeilen = [KOPF.replace("# ", "// "), "Acquire::https::%s {" % host, '    Verify-Peer "true";']
    if ca:
        zeilen.append('    CaInfo "%s";' % ca)
    if zert and privat:
        zeilen += ['    SslCert "%s";' % zert, '    SslKey "%s";' % privat]
    zeilen.append("};")
    return "\n".join(zeilen) + "\n"


def uu_text(host: str) -> str:
    # NUR Sicherheits-Suites mit Origin Debian, und nur von diesem Spiegel
    # (site=). label= faellt weg: aptly setzt ihn anders als Debian.
    return (KOPF.replace("# ", "// ")
            + "Unattended-Upgrade::Origins-Pattern {\n"
            + '        "origin=Debian,codename=${distro_codename}-security,site=%s";\n' % host
            + "};\n")


def lynis_prf_text(alt: str | None, an: bool) -> str | None:
    """custom.prf mit (``an``) oder ohne den eigenen Block. None = Datei soll fehlen.
    Entfernt wird NUR Marke + direkt folgende Zeile – eine von Hand gesetzte
    gleichlautende Zeile ohne Marke bleibt."""
    zeilen = (alt or "").splitlines()
    neu, i = [], 0
    while i < len(zeilen):
        if zeilen[i] == LYNIS_MARKE and i + 1 < len(zeilen) and zeilen[i + 1] == LYNIS_ZEILE:
            i += 2
            continue
        neu.append(zeilen[i])
        i += 1
    if an:
        neu += [LYNIS_MARKE, LYNIS_ZEILE]
    if not any(z.strip() for z in neu):
        # Nichts Fremdes darin: Datei weg – ausser sie war schon vorher leer (fremd)
        return alt if (alt is not None and not alt.strip()) else None
    return "\n".join(neu) + "\n"


def lynis_soll() -> bool:
    """Spiegel an UND Muster fuer seine Sicherheits-Suite geschrieben."""
    return bool(konf()["an"]) and _p(UU_CONF).is_file()


def lynis_abgleichen() -> bool:
    """custom.prf auf ``lynis_soll()`` bringen. True = geaendert. Ohne lynis
    (kein /etc/lynis) wird nichts angelegt."""
    if not _p(LYNIS_PRF).parent.is_dir():
        return False
    alt = _lesen(LYNIS_PRF)
    neu = lynis_prf_text(alt, lynis_soll())
    if neu == alt:
        return False
    if neu is None:
        _weg(LYNIS_PRF)
    else:
        _schreiben(LYNIS_PRF, neu, 0o644)
    return True


# ── Zustand ──────────────────────────────────────────────────────────────────

def _zustand() -> dict:
    try:
        d = json.loads(_p(ZUSTAND).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _zustand_schreiben(d: dict) -> None:
    _p(ZUSTAND_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
    _schreiben(ZUSTAND, json.dumps(d, indent=1, sort_keys=True) + "\n", 0o600)


def _sicherungsname(pfad: str) -> str:
    return pfad.strip("/").replace("/", "__")


# ── Probe ────────────────────────────────────────────────────────────────────

def _apt_opts(host: str, ca: str, zert: str, privat: str) -> list[str]:
    o = ["-o", f"Acquire::https::{host}::Verify-Peer=true"]
    if ca:
        o += ["-o", f"Acquire::https::{host}::CaInfo={ca}"]
    if zert and privat:
        o += ["-o", f"Acquire::https::{host}::SslCert={zert}",
              "-o", f"Acquire::https::{host}::SslKey={privat}"]
    return o


def _release_felder(text: str) -> dict:
    f = {}
    for z in text.splitlines():
        if not z or z[0].isspace() or ":" not in z:
            if z.startswith("-----BEGIN PGP SIGNATURE"):
                break
            continue
        k, v = z.split(":", 1)
        if k in ("Origin", "Label", "Suite", "Codename"):
            f[k.lower()] = v.strip()
    return f


def probe(url: str, host: str, quellen: list[str], node: str,
          schluessel: str, ca: str, zert: str, privat: str) -> dict:
    """apt-get update NUR gegen den Spiegel in einem Wegwerf-Verzeichnis.
    Die Texte (nicht Pfade) kommen herein: so prueft sie auch, was noch nicht
    gespeichert ist."""
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-paketquelle-", dir=str(_p("/run")) if W else "/run"))
    try:
        tmp.chmod(0o755)    # apt laedt als _apt
        for d in ("teile", "listen/partial", "cache/archives/partial"):
            (tmp / d).mkdir(parents=True, exist_ok=True)
        dateien = {}
        for name, text, modus in (("schluessel.asc", schluessel, 0o644), ("ca.crt", ca, 0o644),
                                  ("client.crt", zert, 0o644), ("client.key", privat, 0o640)):
            if text:
                (tmp / name).write_text(text, encoding="utf-8")
                (tmp / name).chmod(modus)
                if name == "client.key" and not W:
                    os.chown(tmp / name, 0, grp.getgrnam("_apt").gr_gid)
                dateien[name] = str(tmp / name)
        if not W:
            for d in ("listen", "listen/partial", "cache", "cache/archives", "cache/archives/partial"):
                shutil.chown(tmp / d, user="_apt" if d.endswith("partial") else "root")
        alle = quellen + ([node] if node else [])
        (tmp / "teile" / "probe.sources").write_text(
            sources_text(url, alle, dateien.get("schluessel.asc", "")), encoding="utf-8")
        befehl = ["apt-get", "update", "--error-on=any",
                  "-o", f"Dir::Etc::SourceParts={tmp / 'teile'}",
                  "-o", "Dir::Etc::SourceList=/dev/null",
                  "-o", f"Dir::State::Lists={tmp / 'listen'}",
                  "-o", f"Dir::Cache={tmp / 'cache'}",
                  "-o", "APT::Get::List-Cleanup=0",
                  "-o", "Acquire::Retries=1"]
        befehl += _apt_opts(host, dateien.get("ca.crt", ""), dateien.get("client.crt", ""),
                            dateien.get("client.key", ""))
        r = _lauf(befehl, timeout=PROBE_TIMEOUT)
        ergebnis = []
        for z in alle:
            (pfad, suite, _), _f = zeile_pruefen(z)
            muster = "*_%s_dists_%s_*Release" % (pfad.replace("/", "_"), suite)
            treffer = sorted((tmp / "listen").glob(muster))
            rel = _release_felder(treffer[0].read_text(encoding="utf-8", errors="replace")) if treffer else {}
            ergebnis.append({"quelle": z, "ok": bool(treffer), **rel})
        fehler = [z for z in (r.stdout + "\n" + r.stderr).splitlines()
                  if z.startswith(("E:", "W:", "Err:"))][:8]
        ok = r.returncode == 0 and all(e["ok"] for e in ergebnis)
        return {"ok": ok, "rc": r.returncode, "quellen": ergebnis, "fehler": fehler,
                "zeit": int(time.time())}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _sicherheit(ergebnis: list[dict]) -> dict | None:
    """Erste Sicherheits-Suite der Probe (codename endet auf -security)."""
    for e in ergebnis:
        if e.get("ok") and str(e.get("codename") or e.get("suite") or "").endswith("-security"):
            return e
    return None


# ── Eingaben + Hinterlegtes zusammenfuehren ──────────────────────────────────

def _eingaben(args: dict) -> tuple[dict | None, Meldung | None]:
    url, host, f = url_pruefen(args.get("url"))
    if f:
        return None, f
    quellen, f = quellen_pruefen(args.get("quellen") or vorgabe_quellen())
    if f:
        return None, f
    node, f = node_pruefen(args.get("node"))
    if f:
        return None, f
    werte = {"url": url, "host": host, "quellen": quellen, "node": node}
    for feld, pfad, muster, code, satz in (
            ("schluessel", SCHLUESSEL, _PGP, "schluessel_ungueltig",
             "Der Signaturschlüssel ist kein öffentlicher PGP-Schlüssel im ASCII-Format."),
            ("ca", CA, _CERT, "ca_ungueltig", "Das CA-Zertifikat ist kein PEM-Zertifikat."),
            ("zert", ZERT, _CERT, "zert_ungueltig", "Das Client-Zertifikat ist kein PEM-Zertifikat."),
            ("privat", PRIVAT, _KEY, "privat_ungueltig",
             "Der Client-Schlüssel ist kein PEM-Schlüssel ohne Kennwort.")):
        text, f = _pem_pruefen(args.get(feld), muster, code, satz)
        if f:
            return None, f
        if args.get(feld + "_entfernen") is True and feld in ("ca", "zert", "privat"):
            text = ""
        elif not text:
            text = _lesen(pfad) or ""     # leer = hinterlegten Wert behalten
        werte[feld] = text
    if "ENCRYPTED" in werte["privat"].split("\n", 1)[0]:
        return None, Meldung("privat_kennwort", "Der Client-Schlüssel ist mit einem Kennwort geschützt – apt kann ihn so nicht benutzen.")
    if not werte["schluessel"]:
        return None, Meldung("schluessel_fehlt", "Ohne Signaturschlüssel des Spiegels prüft apt keine Signatur – bitte hinterlegen.")
    if not _gpg_fingerabdruecke(werte["schluessel"]):
        return None, Meldung("schluessel_ungueltig", "Der Signaturschlüssel ist kein öffentlicher PGP-Schlüssel im ASCII-Format.")
    if bool(werte["zert"]) != bool(werte["privat"]):
        return None, Meldung("mtls_halb", "Client-Zertifikat und Client-Schlüssel gehören zusammen – beide oder keines.")
    if werte["zert"] and not _passt(werte["zert"], werte["privat"]):
        return None, Meldung("mtls_passt_nicht", "Der Client-Schlüssel gehört nicht zum Client-Zertifikat.")
    return werte, None


def _probe_werte(w: dict) -> dict:
    return probe(w["url"], w["host"], w["quellen"], w["node"], w["schluessel"],
                 w["ca"], w["zert"], w["privat"])


def _probe_meldung(pr: dict) -> Meldung:
    fehlt = [e["quelle"] for e in pr.get("quellen", []) if not e.get("ok")]
    grund = "; ".join(pr.get("fehler") or [])[:400]
    if fehlt:
        return Meldung("probe_quelle", "Der Spiegel liefert {quellen} nicht: {grund}",
                       quellen=", ".join(fehlt)[:200], grund=grund or "?")
    return Meldung("probe_fehler", "Die Paketlisten des Spiegels ließen sich nicht laden: {grund}",
                   grund=grund or "rc=%s" % pr.get("rc"))


# ── Aktionen ─────────────────────────────────────────────────────────────────

# Felder, die eine Probe auf etwas anderes als das Hinterlegte richten (Befund Q14):
# root ruft dann eine frei gewaehlte Adresse ab und legt ihr das hinterlegte
# Client-Zertifikat vor. Mit einem davon braucht auch "pruefen" den Freigabe-Code.
EINGABE_FELDER = ("url", "quellen", "node", "schluessel", "ca", "zert", "privat")


def hat_eingaben(args: dict) -> bool:
    """True, wenn die Anfrage irgendetwas vom Hinterlegten Abweichendes mitbringt."""
    return (any(args.get(f) for f in EINGABE_FELDER)
            or any(args.get(f + "_entfernen") is True for f in ("ca", "zert", "privat")))


# ── Pruef-Bestaetigung ─────────────────────────────────────────────────────
# Wer neue Angaben mit Freigabe-Code geprueft hat, darf GENAU diese Angaben danach
# einmal ohne zweiten Code speichern (sonst zwei Codes fuer einen Vorgang). Der Schein
# lebt nur im Speicher des Brokers, gilt einmal, PRUEFSCHEIN_S Sekunden lang, fuer den
# Abdruck aller Eingaben – ein geaendertes Feld oder ein zweiter Versuch braucht
# wieder den Code.
#
# WORAN er gebunden ist (Review 2026-12-20 – bis dahin hiess es "an den Benutzer",
# und der Name kam frei gewaehlt vom Aufrufer):
#   * an den FREIGABE-CODE-VORGANG (``freigabe.vorgang()``: Zeitschritt des eben
#     verbrauchten Codes). Ohne Vorgang wird keiner ausgestellt; das Audit des
#     Speicherns nennt denselben Vorgang wie das der Pruefung.
#   * an den Aufrufer laut KERNEL (uid aus SO_PEERCRED + laeuft in der cgroup des
#     Dienstes ja/nein, ``meta._aufrufer``). Ein Prozess des Dienstkontos ausserhalb
#     des Dienstes (runuser, SSH) loest einen Schein des Dienstes nicht ein.
#   * an den ANGEGEBENEN Namen (``by``) – nur als zusaetzliche Bedingung fuer einen
#     ehrlichen Dienst; der Broker kann ihn nicht pruefen und behauptet das nicht.
PRUEFSCHEIN_S = 600
_PRUEFSCHEIN_MAX = 8
# schein -> (Ablauf, Abdruck der Eingaben + Bindungen, Vorgang)
_scheine: dict[str, tuple[float, str, int]] = {}
_scheine_sperre = threading.Lock()


def eingaben_abdruck(args: dict, wer: str, aufrufer: str = "") -> str:
    """SHA256 ueber angegebenen Namen, Aufrufer laut Kernel und alle Eingabefelder
    (auch die Entfernen-Schalter)."""
    teile = {f: args.get(f) or "" for f in EINGABE_FELDER}
    teile.update({f + "_entfernen": args.get(f + "_entfernen") is True for f in ("ca", "zert", "privat")})
    roh = json.dumps({"wer": str(wer), "aufrufer": str(aufrufer), "eingaben": teile}, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(roh.encode()).hexdigest()


def pruefschein_ausstellen(args: dict, wer: str, vorgang: int, aufrufer: str) -> str:
    """Nach einer Pruefung MIT Freigabe-Code: Schein fuer genau diese Eingaben, diesen
    Code-Vorgang und diesen Aufrufer. Ohne Vorgang ("" zurueck) gibt es keinen."""
    if not isinstance(vorgang, int) or isinstance(vorgang, bool) or vorgang <= 0:
        return ""
    jetzt = time.monotonic()
    schein = secrets.token_urlsafe(24)
    with _scheine_sperre:
        for k in [k for k, e in _scheine.items() if e[0] <= jetzt]:
            del _scheine[k]
        while len(_scheine) >= _PRUEFSCHEIN_MAX:
            del _scheine[min(_scheine, key=lambda k: _scheine[k][0])]
        _scheine[schein] = (jetzt + PRUEFSCHEIN_S, eingaben_abdruck(args, wer, aufrufer), vorgang)
    return schein


def pruefschein_einloesen(schein, args: dict, wer: str, aufrufer: str) -> int:
    """Vorgang (> 0) genau dann, wenn der Schein gilt und zu Name, Aufrufer und
    Eingaben passt; sonst 0. Ein vorgelegter Schein ist danach verbraucht – auch
    wenn er nicht passte."""
    if not isinstance(schein, str) or not schein:
        return 0
    with _scheine_sperre:
        eintrag = _scheine.pop(schein, None)
    if not eintrag:
        return 0
    ablauf, abdruck, vorgang = eintrag
    if time.monotonic() < ablauf and secrets.compare_digest(abdruck, eingaben_abdruck(args, wer, aufrufer)):
        return vorgang
    return 0


def pruefen_hinterlegt() -> dict:
    """Probe NUR mit der hinterlegten Konfiguration – der Weg ohne Freigabe-Code."""
    k = konf()
    if not k["url"]:
        return antwort(False, Meldung("nichts_hinterlegt",
                                      "Es ist noch kein Spiegel hinterlegt. Neue Angaben prüfen braucht den Freigabe-Code."))
    return pruefen({"url": k["url"], "quellen": k["quellen"], "node": k["node"]})


def pruefen(args: dict) -> dict:
    """Probe mit den Eingaben (leere Felder = hinterlegte Werte). Schreibt nichts.
    Mit Eingaben nur nach Freigabe-Code (meta.py); ohne ueber ``pruefen_hinterlegt``."""
    w, f = _eingaben(args)
    if f:
        return antwort(False, f)
    pr = _probe_werte(w)
    z = _zustand()
    z["letzte_pruefung"] = pr
    try:
        _zustand_schreiben(z)
    except OSError:
        pass
    if not pr["ok"]:
        return antwort(False, _probe_meldung(pr), probe=pr)
    return antwort(True, Meldung("probe_ok", "Der Spiegel antwortet, alle {n} Quellen sind signiert und ladbar.",
                                 n=len(pr["quellen"])), probe=pr)


def _abschalten_mit_sicherung(z: dict, pfad: str, neuer_text: str | None) -> None:
    """Datei sichern (nur das ERSTE Original) und ersetzen. ``neuer_text`` None =
    aktive Zeilen auskommentieren."""
    alt = _lesen(pfad)
    vorher = z.setdefault("vorher", {})
    if pfad not in vorher:
        name = _sicherungsname(pfad)
        if alt is not None:
            _p(VORHER_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
            _schreiben(VORHER_DIR + "/" + name, alt, 0o600)
        vorher[pfad] = {"sicherung": name if alt is not None else None}
    text = abschalten(alt or "") if neuer_text is None else neuer_text
    if text != alt:
        _schreiben(pfad, text, 0o644)
    vorher[pfad]["sha"] = _sha(text.encode("utf-8"))


def _apt_update() -> dict:
    r = _lauf(["apt-get", "update", "-o", "Acquire::Retries=1"], timeout=UPDATE_TIMEOUT)
    zeilen = [z for z in (r.stdout + "\n" + r.stderr).splitlines() if z.startswith(("E:", "W:", "Err:"))]
    return {"ok": r.returncode == 0 and not any(z.startswith(("E:", "Err:")) for z in zeilen),
            "rc": r.returncode, "fehler": zeilen[:8], "zeit": int(time.time())}


def speichern(args: dict) -> dict:
    w, f = _eingaben(args)
    if f:
        return antwort(False, f)
    pr = _probe_werte(w)
    z = _zustand()
    z["letzte_pruefung"] = pr
    if not pr["ok"]:
        _zustand_schreiben(z)
        return antwort(False, _probe_meldung(pr), probe=pr, geaendert=False)

    # 1. Schluessel und Zertifikate (privater Schluessel: root:_apt 0640, apt laedt als _apt)
    _schreiben(SCHLUESSEL, w["schluessel"], 0o644)
    for pfad, text, modus, gruppe in ((CA, w["ca"], 0o644, ""), (ZERT, w["zert"], 0o644, ""),
                                      (PRIVAT, w["privat"], 0o640, "_apt")):
        if text:
            _schreiben(pfad, text, modus, gruppe)
        else:
            _weg(pfad)
    _p(ABLAGE).chmod(0o755)
    # 2. mTLS und Quellen
    if w["ca"] or w["zert"]:
        _schreiben(MTLS_CONF, mtls_text(w["host"], CA if w["ca"] else "",
                                         ZERT if w["zert"] else "", PRIVAT if w["privat"] else ""))
    else:
        _weg(MTLS_CONF)
    _schreiben(QUELLE, sources_text(w["url"], w["quellen"], SCHLUESSEL))
    # 3. Alle anderen Quellen abschalten; die Node-Quelle zeigt auf den Spiegel oder ist aus
    if w["node"]:
        _abschalten_mit_sicherung(z, NODE_QUELLE, sources_text(w["url"], [w["node"]], SCHLUESSEL))
    for pfad in _fremde_dateien():
        if pfad != NODE_QUELLE and aktive_eintraege(pfad, _lesen(pfad)):
            _abschalten_mit_sicherung(z, pfad, None)
    if not w["node"] and aktive_eintraege(NODE_QUELLE, _lesen(NODE_QUELLE)):
        _abschalten_mit_sicherung(z, NODE_QUELLE, None)
    # 4. Sicherheitsupdates: Muster fuer die Sicherheits-Suite des Spiegels
    sich = _sicherheit(pr["quellen"])
    if sich and sich.get("origin") == "Debian":
        _schreiben(UU_CONF, uu_text(w["host"]))
    else:
        _weg(UU_CONF)
    _konf_schreiben({"PAKET_SPIEGEL": "an", "PAKET_SPIEGEL_URL": w["url"],
                     "PAKET_SPIEGEL_QUELLEN": ";".join(w["quellen"]), "PAKET_SPIEGEL_NODE": w["node"]})
    lynis_abgleichen()
    z["an_seit"] = z.get("an_seit") or int(time.time())
    up = _apt_update()
    z["letztes_update"] = up
    _zustand_schreiben(z)
    m = (Meldung("gespeichert", "Der zentrale Spiegel ist eingerichtet, die Paketlisten sind geladen.")
         if up["ok"] else
         Meldung("gespeichert_update", "Eingerichtet, aber apt-get update meldet Fehler: {grund}",
                 grund="; ".join(up["fehler"])[:300] or "rc=%s" % up["rc"]))
    return antwort(True, m, probe=pr, update=up, geaendert=True, status=status())


def aus() -> dict:
    """Spiegel abschalten: eigene Dateien weg, Originale zurueck (nur unveraenderte)."""
    z = _zustand()
    behalten = []
    for pfad, e in sorted((z.get("vorher") or {}).items()):
        jetzt = _lesen(pfad)
        if _sha(jetzt.encode("utf-8") if jetzt is not None else None) != e.get("sha"):
            behalten.append(pfad)
            continue
        if e.get("sicherung"):
            orig = _lesen(VORHER_DIR + "/" + e["sicherung"])
            if orig is None:
                behalten.append(pfad)
                continue
            _schreiben(pfad, orig, 0o644)
            _weg(VORHER_DIR + "/" + e["sicherung"])
        else:
            _weg(pfad)
    for pfad in (QUELLE, MTLS_CONF, UU_CONF):
        _weg(pfad)
    _konf_schreiben({"PAKET_SPIEGEL": "aus"})
    lynis_abgleichen()
    z = {"letzte_pruefung": z.get("letzte_pruefung"), "vorher": {
        p: e for p, e in (z.get("vorher") or {}).items() if p in behalten}}
    up = _apt_update()
    z["letztes_update"] = up
    _zustand_schreiben(z)
    if behalten:
        m = Meldung("aus_teilweise", "Spiegel abgeschaltet. Nicht zurückgelegt, weil seitdem von Hand geändert: {dateien}",
                    dateien=", ".join(behalten)[:300])
    else:
        m = Meldung("aus", "Spiegel abgeschaltet, die vorherigen Paketquellen gelten wieder.")
    return antwort(True, m, behalten=behalten, update=up, status=status())


def status() -> dict:
    k = konf()
    z = _zustand()
    _, host, _f = url_pruefen(k["url"]) if k["url"] else ("", "", None)
    schl = _lesen(SCHLUESSEL) or ""
    ca, zert = _lesen(CA) or "", _lesen(ZERT) or ""
    node_text = _lesen(NODE_QUELLE)
    node_eintraege = aktive_eintraege(NODE_QUELLE, node_text)
    if node_text is None:
        node_art = "fehlt"
    elif not node_eintraege:
        node_art = "aus"
    elif k["url"] and any(e.startswith(k["url"] + "/") for e in node_eintraege):
        node_art = "spiegel"
    else:
        node_art = "andere"
    fremde = fremde_quellen()
    if k["an"]:
        fremde = [f for f in fremde if f["pfad"] != NODE_QUELLE or node_art != "spiegel"]
    hinweise = []
    if k["an"] and not _p(QUELLE).is_file():
        hinweise.append("quelle_fehlt")
    if k["an"] and fremde:
        hinweise.append("fremde_aktiv")
    if k["an"] and not _p(UU_CONF).is_file():
        hinweise.append("uu_kein_muster")
    if k["an"] and node_art != "spiegel":
        hinweise.append("node_ohne_quelle")
    fremde_konf = fremde_apt_konf(host)
    if fremde_konf:
        hinweise.append("fremde_konf")
    return {"ok": True, "an": k["an"], "url": k["url"], "host": host,
            "quellen": k["quellen"] or vorgabe_quellen(), "vorgabe_quellen": vorgabe_quellen(),
            "node": k["node"], "codename": codename(),
            "schluessel": {"da": bool(schl), "fingerabdruecke": _gpg_fingerabdruecke(schl) if schl else []},
            "ca": _zert_info(ca) if ca else {"da": False},
            "zert": _zert_info(zert) if zert else {"da": False},
            "privat": {"da": _p(PRIVAT).is_file()},
            "uu_muster": _p(UU_CONF).is_file(),
            "lynis_ausnahme": LYNIS_MARKE in (_lesen(LYNIS_PRF) or ""),
            "node_quelle": node_art,
            "fremde": fremde,
            "fremde_konf": fremde_konf,
            "abgeschaltet": sorted((z.get("vorher") or {}).keys()),
            "hinweise": hinweise,
            "letzte_pruefung": z.get("letzte_pruefung"),
            "letztes_update": z.get("letztes_update")}
