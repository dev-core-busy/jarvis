"""Ausgangsfilter (Haertung D1): Freigaben nach DNS-Namen, auch mit ``*``.

nftables kennt nur Adressen. Einen Namen vorab aufzuloesen reicht nicht: hinter
Cloud-Diensten wechseln die Adressen im Minutentakt, und ``*.beispiel.de`` laesst
sich gar nicht nachschlagen. Deshalb liest dieser Dienst die DNS-ANTWORTEN mit, die
der Server ohnehin bekommt, und traegt die Adressen freigegebener Namen mit Frist in
die Mengen des Filters ein – BEVOR die Antwort beim Programm ankommt. Dessen erster
Verbindungsaufbau trifft die Freigabe dann schon.

    Regelsatz (deploy/security/ausgang.sh)
        set n_<sha256[:12]> { ... comment "<muster>"; }   je Name/Muster eine Menge
        chain dns: Antworten von Port 53 -> Warteschlange 4711, "bypass"
        chain dnsfrage: eigene Anfragen an Port 53 -> dieselbe Warteschlange, "bypass"

* Gezaehlt wird der GEFRAGTE Name, nicht der letzte einer CNAME-Kette.
* Nur Antworten der eingetragenen DNS-Server (resolv.conf) auf eigene Anfragen:
  sonst koennte, wer einen DNS-Server betreibt, sich selbst freischalten. Seit
  Mythos P8 (2026-12-07) GESEHEN, nicht nur ueber conntrack: eine Antwort zaehlt
  nur, wenn eine ausgehende Anfrage mit gleicher Kennung, Frage, gleichem Port und
  Protokoll vorgemerkt ist (30 s, einmal). TCP wird je Richtung ab dem SYN bzw.
  SYN-ACK zusammengesetzt, nach einer Luecke nie neu angesetzt.
* Faellt der Dienst aus, gehen die Antworten ungelesen durch (``bypass``; haengt er,
  laesst der Kernel bei voller Warteschlange durch, und der Wachhund von systemd
  startet ihn neu). Dann laufen Namensfreigaben ab, nie oeffnet sich etwas.
* DNS ueber HTTPS sieht er nicht – solche Verbindungen bleiben ohne Freigabe.

Gemerkt wird ausserdem, welche Namen zu einer Adresse gefragt wurden (``MERKDATEI``
unter /run, nur root, weg nach einem Neustart): die Oberflaeche zeigt sie in der Liste
"Verbindungen ohne Freigabe". Nur Name und Adresse, nie wer gefragt hat.

Aufruf:  --dienst              laeuft als ausgangsfilter.service
         --elemente <satz>     nft-Zeilen fuer die Mengen dieses Regelsatzes, damit
                               Neuladen keine bekannten Namen vergisst

Nur Standardbibliothek: laeuft mit dem System-Python aus der root-eigenen Broker-Kopie.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import ipaddress
import json
import os
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

SATZ = Path(os.environ.get("JARVIS_AUSGANG_ABLAGE", "/etc/jarvis/ausgang.nft"))
MERKDATEI = Path(os.environ.get("JARVIS_AUSGANG_NAMEN", "/run/jarvis-ausgang/namen.json"))
RESOLV = [Path(p) for p in os.environ.get(
    "JARVIS_AUSGANG_RESOLV", "/etc/resolv.conf:/run/systemd/resolve/resolv.conf").split(":")]
TABELLE = "jarvis_ausgang"
WARTESCHLANGE = 4711

# So lange gilt eine Adresse nach der letzten Antwort: mindestens eine Stunde, weil
# Programme Adressen laenger behalten, als die Antwort es erlaubt
FRIST_MIN_S = 3600
FRIST_MAX_S = 86400
AUFLOESEN_S = 600           # feste Namen (ohne "*") selbst nachschlagen
NOCHMAL_S = 30              # ... bei Fehlschlag, z. B. waehrend des Systemstarts
SPEICHERN_S = 10
MERKEN_S = 14 * 86400       # wie MAX_STUNDEN in broker/ausgang.py
MAX_ADRESSEN = 4000
MAX_NAMEN_JE_ADRESSE = 6
# Vorgemerkte eigene Anfragen (Mythos P8): so lange wartet eine Anfrage auf ihre
# Antwort, hoechstens so viele zugleich (die aeltesten weichen)
FRAGE_FRIST_S = 30
MAX_VORGEMERKT = 4096
# Kette, die eigene Anfragen in die Warteschlange gibt – Zeile wie in ausgang.sh
FRAGE_KETTE = "dnsfrage"
FRAGE_HOOK = "type filter hook output priority filter + 10; policy accept;"
FRAGE_REGEL = f"meta l4proto {{ tcp, udp }} th dport 53 ct direction original queue flags bypass to {WARTESCHLANGE}"

_MENGE = re.compile(r'^\s*set (n_[0-9a-f]{12}) \{.*comment "([a-z0-9_.*-]+)"', re.M)
_TEIL = re.compile(rb"[A-Za-z0-9_-]{1,63}\Z")


# ── Namen und Muster ─────────────────────────────────────────────────────────
def menge_zu(muster: str) -> str:
    """Name der nft-Menge – dieselbe Rechnung wie ``_menge`` in ausgang.sh."""
    return "n_" + hashlib.sha256(muster.encode()).hexdigest()[:12]


def passt(muster: str, name: str) -> bool:
    """``*`` steht fuer beliebig viele Zeichen INNERHALB eines Namensteils:
    ``*.beispiel.de`` trifft ``a.beispiel.de``, nicht ``a.b.beispiel.de`` und nicht
    ``beispiel.de``.

    Befund Q14 (2026-12-14, Rest von P20c): lief ``*`` ueber Punkte, gab
    ``*.azure.com`` auch ``meinvm.westeurope.cloudapp.azure.com`` frei – Namen, die
    jeder Kunde des Anbieters anlegt. Die Liste oeffentlicher Endungen kennt solche
    Unterbereiche nur zum Teil (auf DEV/ECHT: ``cloudapp.azure.com`` fehlt), die
    Pruefung in ausgang.sh allein reicht also nicht. Gleich in ``musterTrifft``
    (ausgangsfilter.js)."""
    return re.fullmatch("[^.]*".join(re.escape(t) for t in muster.split("*")), name) is not None


def mengen_lesen(text: str) -> dict[str, str]:
    """{Muster: Menge} aus dem Regelsatz."""
    return {muster: menge for menge, muster in _MENGE.findall(text)}


def brauchbar(ip: str) -> bool:
    a = ipaddress.IPv4Address(ip)
    return not (a.is_loopback or a.is_multicast or a.is_unspecified or int(a) >> 24 in (0, 255))


# Mythos P20 (2026-12-07): wer den DNS eines freigegebenen Namens kontrolliert, kann
# auf eine INTERNE Adresse zeigen und oeffnet so den Weg ins eigene Netz.
NIE = tuple(ipaddress.IPv4Network(n) for n in (
    "169.254.0.0/16",       # Link-Local, darunter der Metadatendienst von Cloud-Hosts
    "240.0.0.0/4",          # reserviert
))
# Nur fuer einen FEST eingetragenen Namen: den hat der Administrator selbst benannt
# (interne Server). Ein Muster mit "*" trifft auch Namen, die ein Fremder anlegt.
NUR_FEST = tuple(ipaddress.IPv4Network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",   # RFC 1918
    "100.64.0.0/10",                                    # Carrier-NAT (RFC 6598)
))


def zulaessig(muster: str, ip: str) -> bool:
    """Darf ``ip`` aus einer DNS-Antwort in die Menge von ``muster``?"""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    if not brauchbar(ip) or any(a in n for n in NIE):
        return False
    return "*" not in muster or not any(a in n for n in NUR_FEST)


# ── DNS-Antwort ──────────────────────────────────────────────────────────────
def _name(b: bytes, pos: int) -> tuple[str, int]:
    """Name ab ``pos`` (klein geschrieben) und die Stelle dahinter. Ein Namensteil mit
    anderen Zeichen wirft: ein Punkt IM Teil ergaebe sonst einen anderen Namen."""
    teile, ende, spruenge = [], None, 0
    while True:
        n = b[pos]
        if n & 0xC0 == 0xC0:
            ende = pos + 2 if ende is None else ende
            pos = (n & 0x3F) << 8 | b[pos + 1]
            spruenge += 1
            if spruenge > 32:
                raise ValueError("Verweisschleife")
            continue
        if n & 0xC0:
            raise ValueError("unbekannte Kodierung")
        pos += 1
        if n == 0:
            return ".".join(teile), pos if ende is None else ende
        teil = b[pos:pos + n]
        if len(teil) != n or not _TEIL.match(teil) or len(teile) > 127:
            raise ValueError("Namensteil")
        teile.append(teil.decode("ascii").lower())
        pos += n


def frage_lesen(b: bytes) -> tuple[int, bool, str] | None:
    """(Kennung, ist Antwort, gefragter Name) einer DNS-Nachricht mit genau einer
    Frage der Art QUERY – sonst None. Fuer Anfrage UND Antwort dieselbe Lesart,
    damit beide denselben Schluessel ergeben."""
    try:
        kennung, kennz, fragen = struct.unpack_from("!3H", b, 0)
        if fragen != 1 or kennz & 0x7800:
            return None
        name, pos = _name(b, 12)
        struct.unpack_from("!2H", b, pos)
    except (ValueError, IndexError, struct.error):
        return None
    return (kennung, bool(kennz & 0x8000), name) if name else None


def antwort_lesen(b: bytes) -> tuple[str, list[tuple[str, int]]] | None:
    """(gefragter Name, [(IPv4, Gueltigkeit in s)]) – None, wenn es keine verwertbare
    Antwort ist. Adressen zaehlen nur, wenn sie ueber CNAMEs am gefragten Namen haengen."""
    try:
        _, kennz, fragen, antworten = struct.unpack_from("!4H", b, 0)
        if not kennz & 0x8000 or kennz & 0x780F or fragen != 1:
            return None
        gefragt, pos = _name(b, 12)
        _, klasse = struct.unpack_from("!2H", b, pos)
        pos += 4
        if klasse != 1 or not gefragt:
            return None
        verweise, adressen = [], []
        for _ in range(min(antworten, 200)):
            name, pos = _name(b, pos)
            typ, kl, ttl, laenge = struct.unpack_from("!2HIH", b, pos)
            pos += 10
            if pos + laenge > len(b):
                return None
            if kl == 1 and typ == 5:
                verweise.append((name, _name(b, pos)[0]))
            elif kl == 1 and typ == 1 and laenge == 4:
                adressen.append((name, socket.inet_ntoa(b[pos:pos + 4]), ttl))
            pos += laenge
    except (ValueError, IndexError, struct.error):
        return None
    kette = {gefragt}
    for _ in verweise:
        kette |= {nach for von, nach in verweise if von in kette}
    return gefragt, [(ip, ttl) for name, ip, ttl in adressen if name in kette and brauchbar(ip)]


_FIN, _SYN, _RST, _ACK = 0x01, 0x02, 0x04, 0x10


class TcpStrom:
    """DNS ueber TCP (grosse Antworten): setzt Nachrichten je Verbindung zusammen.

    Mythos P8 (2026-12-07): bis dahin galt bei einer unpassenden Sequenznummer das
    NAECHSTE Segment als Anfang einer DNS-Nachricht, und der Zustand ueberlebte das
    Verbindungsende. Mit zwei Verbindungen vom selben Quellport las der Dienst Bytes
    aus der MITTE einer Antwort (etwa den Inhalt eines TXT-Eintrags) als neue Antwort
    – ein lokaler Prozess trug so beliebige Adressen unter einem freigegebenen Namen
    ein. Jetzt:
      * ein Strom beginnt NUR mit dem SYN-ACK des Servers (dessen Sequenznummer + 1
        ist das erste Nutzbyte – ab dort ist die Rahmung sicher);
      * eine Luecke oder Ueberlappung loescht den Zustand – ohne Zustand wird nichts
        gelesen, also nie neu angesetzt (erst das naechste SYN-ACK beginnt wieder);
      * ein schon gelesenes Segment (Wiederholung) aendert nichts;
      * FIN/RST beenden den Zustand, der naechste Strom braucht ein neues SYN-ACK."""

    def __init__(self, hoechstens: int = 64, anfang: int = _SYN | _ACK):
        # anfang: SYN-ACK fuer Antworten (Server), blosses SYN fuer eigene Anfragen
        self.offen: OrderedDict = OrderedDict()
        self.hoechstens = hoechstens
        self.anfang = anfang

    def _setzen(self, schluessel, zustand) -> None:
        self.offen[schluessel] = zustand
        self.offen.move_to_end(schluessel)
        while len(self.offen) > self.hoechstens:
            self.offen.popitem(last=False)

    def dazu(self, schluessel, seq: int, daten: bytes, flags: int = _ACK) -> list[bytes]:
        if flags & _SYN:
            if flags & (_SYN | _ACK) == self.anfang:
                self._setzen(schluessel, ((seq + 1) & 0xFFFFFFFF, b""))
            else:
                self.offen.pop(schluessel, None)
            return []
        if schluessel not in self.offen:
            return []                       # Anfang nicht gesehen: nie raten
        if flags & _RST:
            self.offen.pop(schluessel, None)
            return []
        fertig: list[bytes] = []
        if daten:
            naechste, puffer = self.offen[schluessel]
            abstand = (seq - naechste) & 0xFFFFFFFF
            if abstand == 0:
                puffer += daten
                while len(puffer) >= 2:
                    n = struct.unpack_from("!H", puffer)[0]
                    if len(puffer) < 2 + n:
                        break
                    fertig.append(puffer[2:2 + n])
                    puffer = puffer[2 + n:]
                self._setzen(schluessel, ((seq + len(daten)) & 0xFFFFFFFF, puffer))
            elif ((naechste - seq - len(daten)) & 0xFFFFFFFF) < 0x80000000:
                pass                        # endet vor ``naechste``: schon gelesen (Wiederholung)
            else:
                self.offen.pop(schluessel, None)        # Luecke/Ueberlappung: nie neu ansetzen
                return []
        if flags & _FIN:
            self.offen.pop(schluessel, None)
        return fertig


def paket_teile(p: bytes, antworten: TcpStrom, fragen: TcpStrom):
    """(Protokoll, Quelle, Ziel, Quellport, Zielport, DNS-Nachrichten) eines
    IPv4-Pakets von oder zu Port 53 – None, wenn es keines ist. Antworten (Quellport
    53) und eigene Anfragen (Zielport 53) haben je einen eigenen TCP-Zusammenbau."""
    if len(p) < 20 or p[0] >> 4 != 4:
        return None
    kopf, proto = (p[0] & 15) * 4, p[9]
    quelle, ziel = socket.inet_ntoa(p[12:16]), socket.inet_ntoa(p[16:20])
    try:
        von, nach = struct.unpack_from("!2H", p, kopf)
        if proto == 17:
            return proto, quelle, ziel, von, nach, [p[kopf + 8:]]
        if proto != 6:
            return None
        seq = struct.unpack_from("!I", p, kopf + 4)[0]
        flags = p[kopf + 13]
        gesamt = struct.unpack_from("!H", p, 2)[0]
        daten = p[kopf + (p[kopf + 12] >> 4) * 4:gesamt]
        if von == 53 and nach != 53:
            nachrichten = antworten.dazu((quelle, von, nach), seq, daten, flags)
        elif nach == 53 and von != 53:
            nachrichten = fragen.dazu((ziel, nach, von), seq, daten, flags)
        else:
            nachrichten = []
        return proto, quelle, ziel, von, nach, nachrichten
    except (struct.error, IndexError):
        return None


def paket_lesen(p: bytes, strom: TcpStrom) -> tuple[str, list[bytes]]:
    """(Absender, DNS-Nachrichten) eines Antwortpakets von Port 53."""
    t = paket_teile(p, strom, TcpStrom(anfang=_SYN))
    if t is None:
        return "", []
    return t[1], (t[5] if t[3] == 53 else [])


def frage_kette_sicherstellen() -> str:
    """Ist die Kette geladen, die eigene Anfragen in die Warteschlange gibt? Fehlt sie
    in einem geladenen Filter (Satz von vor 2026-12-07), wird sie nachgetragen –
    ``policy accept`` und ``bypass``, sie aendert also kein Urteil. Rueckgabe
    "geladen" / "nachgetragen", leer = keine Tabelle oder Nachtragen gescheitert:
    dann gilt nur die Rahmung."""
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}

    def nft(*argv, eingabe=None):
        try:
            return subprocess.run(["nft", *argv], input=eingabe, capture_output=True, text=True,
                                  timeout=5, env=env)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"nft nicht ausfuehrbar: {e}", file=sys.stderr, flush=True)
            return None
    r = nft("list", "chain", "inet", TABELLE, FRAGE_KETTE)
    if r is not None and r.returncode == 0:
        return "geladen"
    r = nft("list", "table", "inet", TABELLE)
    if r is None or r.returncode:
        return ""
    text = (f"add chain inet {TABELLE} {FRAGE_KETTE} {{ {FRAGE_HOOK} }}\n"
            f"add rule inet {TABELLE} {FRAGE_KETTE} {FRAGE_REGEL}\n")
    # Erst als Entwurf, dann laden (Regel fuer jede Ladestelle, test_nft_entwurf.py)
    for art in (["-c", "-f", "-"], ["-f", "-"]):
        r = nft(*art, eingabe=text)
        if r is None or r.returncode:
            print(f"Anfrage-Kette nicht nachgetragen: {(r.stderr.strip() if r else '')[:300]}",
                  file=sys.stderr, flush=True)
            return ""
    return "nachgetragen"


def dns_server() -> set[str]:
    """Die Server, deren Antworten zaehlen (resolv.conf, mit systemd-resolved auch dessen
    vorgelagerte). Nicht lesbar = keine."""
    erg = set()
    for datei in RESOLV:
        try:
            zeilen = datei.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        erg |= {z.split()[1] for z in zeilen if z.startswith("nameserver") and len(z.split()) > 1}
    return erg


# ── Gedaechtnis: Adresse -> gefragte Namen ───────────────────────────────────
class Gedaechtnis:
    """{ip: {name: [zuletzt, bis]}} – ``bis`` = so lange gilt eine Freigabe daraus."""

    def __init__(self, daten: dict | None = None):
        self.daten: dict[str, dict[str, list]] = daten or {}
        self.geaendert = False

    @classmethod
    def laden(cls, datei: Path | None = None) -> "Gedaechtnis":
        erg: dict[str, dict[str, list]] = {}
        try:
            for ip, namen in json.loads((datei or MERKDATEI).read_text(encoding="utf-8"))["ips"].items():
                ipaddress.IPv4Address(ip)
                erg[ip] = {str(n): [float(z), float(b)] for n, (z, b) in namen.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return cls()
        return cls(erg)

    def merken(self, ip: str, name: str, ttl: int, jetzt: float) -> float:
        bis = jetzt + max(FRIST_MIN_S, min(ttl, FRIST_MAX_S))
        namen = self.daten.setdefault(ip, {})
        namen[name] = [jetzt, max(bis, namen.get(name, [0, 0])[1])]
        if len(namen) > MAX_NAMEN_JE_ADRESSE:
            del namen[min(namen, key=lambda n: namen[n][0])]
        self.geaendert = True
        return bis

    def namen(self, ip: str) -> list[str]:
        """Zuletzt gefragter Name zuerst."""
        n = self.daten.get(ip) or {}
        return sorted(n, key=lambda k: -n[k][0])

    def gueltige(self, muster: str, jetzt: float) -> dict[str, float]:
        """{ip: bis} aller Adressen, die ``muster`` zurzeit freigibt."""
        erg: dict[str, float] = {}
        for ip, namen in self.daten.items():
            for name, (_, bis) in namen.items():
                if bis > jetzt + 1 and passt(muster, name) and zulaessig(muster, ip):
                    erg[ip] = max(erg.get(ip, 0), bis)
        return erg

    def speichern(self, jetzt: float, datei: Path | None = None) -> None:
        datei = datei or MERKDATEI
        def alter(ip):
            return max((z for z, _ in self.daten[ip].values()), default=0)
        bleiben = sorted((ip for ip in self.daten if alter(ip) > jetzt - MERKEN_S), key=alter)[-MAX_ADRESSEN:]
        self.daten = {ip: self.daten[ip] for ip in bleiben}
        tmp = datei.with_name(datei.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "ips": self.daten}, f)
        os.replace(tmp, datei)
        self.geaendert = False


# ── nft ──────────────────────────────────────────────────────────────────────
def element_zeile(menge: str, adressen: dict[str, float], jetzt: float) -> str:
    """``expires`` immer mitgeben: ohne erneuert ``add element`` die Frist einer schon
    eingetragenen Adresse NUR, wenn sich der Wert von ``timeout`` aendert (gemessen am
    2026-12-06, Kernel 6.12, nft 1.1.3). Hier ist er fast immer genau eine Stunde – die
    Adresse fiel nach der ersten Stunde aus der Menge, obwohl sie gerade wieder in einer
    Antwort kam, und der Dienst hielt sie fuer erneuert. Auf ECHT scheiterte so ein
    Update-Abruf an github.com (2026-12-05 15:30): der Name antwortet mit EINER
    wechselnden Adresse."""
    inhalt = ", ".join(f"{ip} timeout {t}s expires {t}s"
                       for ip, t in ((ip, max(1, int(bis - jetzt))) for ip, bis in sorted(adressen.items())))
    return f"add element inet {TABELLE} {menge} {{ {inhalt} }}\n"


def eintragen(neu: dict[str, dict[str, float]], jetzt: float) -> bool:
    """{Menge: {ip: bis}} in den geladenen Satz. Eine schon eingetragene Adresse bekommt
    die neue Frist (``expires``, siehe ``element_zeile``)."""
    text = "".join(element_zeile(menge, adressen, jetzt) for menge, adressen in neu.items())
    if not text:
        return True
    # Erst als Entwurf, dann laden (Regel fuer jede Ladestelle, test_nft_entwurf.py)
    for art in (["-c", "-f", "-"], ["-f", "-"]):
        try:
            r = subprocess.run(["nft", *art], input=text, capture_output=True, text=True, timeout=5,
                               env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
        except (OSError, subprocess.SubprocessError) as e:
            print(f"nft nicht ausfuehrbar: {e}", file=sys.stderr, flush=True)
            return False
        if r.returncode:
            print(f"nft: {r.stderr.strip()[:300]}", file=sys.stderr, flush=True)
            return False
    return True


def aufloesen(namen: list[str], frist: float) -> dict[str, list[str]]:
    """Feste Namen ueber den normalen Weg des Systems (auch /etc/hosts). Was bis ``frist``
    nicht antwortet, fehlt im Ergebnis."""
    def einer(n):
        try:
            return sorted({a[4][0] for a in socket.getaddrinfo(n, None, socket.AF_INET, socket.SOCK_STREAM)})
        except OSError:
            return []
    becken = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    auftraege = {becken.submit(einer, n): n for n in namen}
    fertig, _ = concurrent.futures.wait(auftraege, timeout=frist)
    becken.shutdown(wait=False, cancel_futures=True)
    return {auftraege[f]: [ip for ip in f.result() if brauchbar(ip)] for f in fertig}


def elemente(satz: str) -> str:
    """Zeilen, die die Mengen eines NEUEN Satzes fuellen: alles noch Gueltige aus dem
    Gedaechtnis, dazu feste Namen frisch nachgeschlagen."""
    jetzt = time.time()
    mengen = mengen_lesen(satz)
    g = Gedaechtnis.laden()
    for name, ips in aufloesen([m for m in mengen if "*" not in m], 6).items():
        for ip in ips:
            g.merken(ip, name, 0, jetzt)
    aus = ""
    for muster, menge in mengen.items():
        adressen = g.gueltige(muster, jetzt)
        if adressen:
            aus += element_zeile(menge, adressen, jetzt)
    return aus


# ── Warteschlange des Kernels (nfnetlink_queue) ──────────────────────────────
class Warteschlange:
    """Das Noetigste von NFQUEUE ueber einen Netlink-Socket."""

    _SUBSYS = 3 << 8
    _PAKET, _URTEIL, _KONFIG = 0, 1, 2
    NF_ACCEPT = 1

    def __init__(self, nummer: int):
        self.nummer = nummer
        self.s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW | socket.SOCK_CLOEXEC, 12)
        self.s.bind((0, 0))
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.s.setsockopt(270, 5, 1)        # NETLINK_NO_ENOBUFS
        self.s.settimeout(5)
        self._konfig(self._attr(1, struct.pack("!BBH", 1, 0, 0)))          # an diese Nummer binden
        self._konfig(self._attr(2, struct.pack("!IB", 0xFFFF, 2)))         # ganzes Paket mitliefern
        self._konfig(self._attr(3, struct.pack("!I", 256)))                # Laenge der Schlange
        # Voll oder unzustellbar = durchlassen statt verwerfen
        self._konfig(self._attr(4, struct.pack("!I", 1)) + self._attr(5, struct.pack("!I", 1)))
        self.s.setblocking(False)

    @staticmethod
    def _attr(typ: int, daten: bytes) -> bytes:
        return struct.pack("=HH", 4 + len(daten), typ) + daten + b"\0" * (-len(daten) % 4)

    def _senden(self, art: int, attribute: bytes, kennz: int) -> None:
        inhalt = struct.pack("!BBH", 0, 0, self.nummer) + attribute
        self.s.send(struct.pack("=IHHII", 16 + len(inhalt), self._SUBSYS | art, kennz, 0, 0) + inhalt)

    def _konfig(self, attribute: bytes) -> None:
        self._senden(self._KONFIG, attribute, 5)        # REQUEST | ACK
        for typ, inhalt in self._nachrichten(self.s.recv(1 << 17)):
            if typ == 2:
                fehler = struct.unpack_from("=i", inhalt)[0]
                if fehler:
                    raise OSError(-fehler, os.strerror(-fehler))

    @staticmethod
    def _nachrichten(b: bytes):
        pos = 0
        while pos + 16 <= len(b):
            laenge, typ = struct.unpack_from("=IH", b, pos)
            if laenge < 16 or pos + laenge > len(b):
                return
            yield typ, b[pos + 16:pos + laenge]
            pos += (laenge + 3) & ~3

    def pakete(self):
        """[(Kennung, Paket)] – alles, was gerade ansteht."""
        try:
            roh = self.s.recv(1 << 17)
        except BlockingIOError:
            return []
        erg = []
        for typ, inhalt in self._nachrichten(roh):
            if typ != self._SUBSYS | self._PAKET:
                continue
            pos, kennung, paket = 4, None, b""
            while pos + 4 <= len(inhalt):
                laenge, art = struct.unpack_from("=HH", inhalt, pos)
                if laenge < 4:
                    break
                wert = inhalt[pos + 4:pos + laenge]
                if art & 0x3FFF == 1:
                    kennung = struct.unpack_from("!I", wert)[0]
                elif art & 0x3FFF == 10:
                    paket = wert
                pos += (laenge + 3) & ~3
            if kennung is not None:
                erg.append((kennung, paket))
        return erg

    def durchlassen(self, kennung: int) -> None:
        self._senden(self._URTEIL, self._attr(2, struct.pack("!II", self.NF_ACCEPT, kennung)), 1)


# ── Dienst ───────────────────────────────────────────────────────────────────
def _systemd(text: str) -> None:
    ziel = os.environ.get("NOTIFY_SOCKET")
    if ziel:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            try:
                s.sendto(text.encode(), "\0" + ziel[1:] if ziel[0] == "@" else ziel)
            except OSError:
                pass


class Dienst:
    def __init__(self):
        self.gedaechtnis = Gedaechtnis.laden()
        self.strom = TcpStrom()
        self.strom_fragen = TcpStrom(anfang=_SYN)
        # (Protokoll, Server, eigener Port, Kennung, Name) -> Ablauf (monotonic)
        self.vorgemerkt: OrderedDict = OrderedDict()
        self.nur_vorgemerkt = False
        self.anfragen = ""          # Zustand der Anfrage-Kette, fuer die Statuszeilen
        self.mengen: dict[str, str] = {}
        self.gesetzt: dict[tuple[str, str], float] = {}    # (Menge, ip) -> bis
        self.server: set[str] = set()
        # Auch der Faden, der feste Namen nachschlaegt, traegt ein
        self.sperre = threading.RLock()

    def satz_lesen(self) -> None:
        """Mengen des geladenen Satzes uebernehmen und aus dem Gedaechtnis fuellen."""
        try:
            text = SATZ.read_text(encoding="utf-8")
        except OSError:
            text = ""
        with self.sperre:
            self.mengen = mengen_lesen(text)
            self.gesetzt = {}
            jetzt = time.time()
            for muster, menge in self.mengen.items():
                adressen = self.gedaechtnis.gueltige(muster, jetzt)
                # Menge fuer Menge: eine, die es nicht (mehr) gibt, haelt die anderen nicht auf
                if adressen and eintragen({menge: adressen}, jetzt):
                    self.gesetzt.update({(menge, ip): bis for ip, bis in adressen.items()})
            self.server = dns_server()
            self.anfragen = frage_kette_sicherstellen()
            self.nur_vorgemerkt = bool(self.anfragen)

    def _stand(self) -> str:
        return (f"{len(self.mengen)} Namen, DNS-Server {len(self.server)}, Anfragen "
                + ({"geladen": "vorgemerkt", "nachgetragen": "vorgemerkt (Kette nachgetragen)"}
                   .get(self.anfragen, "nicht gesehen – Antworten gelten ohne Vormerkung")))

    def _vormerken(self, schluessel, jetzt: float) -> None:
        self.vorgemerkt[schluessel] = jetzt + FRAGE_FRIST_S
        self.vorgemerkt.move_to_end(schluessel)
        while len(self.vorgemerkt) > MAX_VORGEMERKT:
            self.vorgemerkt.popitem(last=False)

    def _einloesen(self, schluessel, jetzt: float) -> bool:
        """Passende, noch gueltige Anfrage? Wird dabei verbraucht (eine Antwort je Anfrage)."""
        bis = self.vorgemerkt.pop(schluessel, 0)
        return bis > jetzt

    def uebernehmen(self, name: str, adressen: list[tuple[str, int]]) -> None:
        jetzt = time.time()
        with self.sperre:
            mengen = [(muster, menge) for muster, menge in self.mengen.items() if passt(muster, name)]
            neu: dict[str, dict[str, float]] = {}
            for ip, ttl in adressen:
                bis = self.gedaechtnis.merken(ip, name, ttl, jetzt)
                for muster, menge in mengen:
                    if not zulaessig(muster, ip):
                        continue
                    # Erst ab der halben Frist erneuern – sonst liefe nft je Antwort
                    if self.gesetzt.get((menge, ip), 0) - jetzt < (bis - jetzt) / 2:
                        neu.setdefault(menge, {})[ip] = bis
            if neu and eintragen(neu, jetzt):
                self.gesetzt.update({(m, ip): bis for m, a in neu.items() for ip, bis in a.items()})

    def paket(self, roh: bytes) -> None:
        t = paket_teile(roh, self.strom, self.strom_fragen)
        if t is None:
            return
        proto, quelle, ziel, von, nach, nachrichten = t
        jetzt = time.monotonic()
        if nach == 53 and von != 53:
            # Eigene Anfrage: vormerken (nur an die Server, deren Antworten zaehlen)
            if ziel in self.server:
                for n in nachrichten:
                    f = frage_lesen(n)
                    if f and not f[1]:
                        self._vormerken((proto, ziel, von, f[0], f[2]), jetzt)
            return
        if von != 53 or quelle not in self.server:
            return
        for n in nachrichten:
            gelesen = antwort_lesen(n)
            if not (gelesen and gelesen[1]):
                continue
            if self.nur_vorgemerkt:
                # Mythos P8: nur die Antwort auf eine gesehene eigene Anfrage – gleiche
                # Kennung, gleiche Frage, gleicher Port, gleiches Protokoll
                f = frage_lesen(n)
                if not f or not self._einloesen((proto, quelle, nach, f[0], f[2]), jetzt):
                    continue
            self.uebernehmen(*gelesen)

    def feste_namen(self, wecken: threading.Event) -> None:
        """Faden: Namen ohne ``*`` regelmaessig selbst nachschlagen."""
        while True:
            with self.sperre:
                feste = [m for m in self.mengen if "*" not in m]
            erg = aufloesen(feste, 40)
            # Was per DNS kam, hat der Dienst schon in der Antwort gesehen; was in
            # /etc/hosts steht, sieht er nur hier
            for name, ips in erg.items():
                self.uebernehmen(name, [(ip, 0) for ip in ips])
            wecken.wait(NOCHMAL_S if any(not erg.get(n) for n in feste) else AUFLOESEN_S)
            wecken.clear()

    def laufen(self) -> None:
        stand = _eigener_code()
        self.satz_lesen()
        schlange = Warteschlange(WARTESCHLANGE)
        lies, schreib = socket.socketpair()
        schreib.setblocking(False)
        signale: set[int] = set()
        signal.set_wakeup_fd(schreib.fileno())
        for nr in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            signal.signal(nr, lambda n, _: signale.add(n))
        wecken = threading.Event()
        threading.Thread(target=self.feste_namen, args=(wecken,), daemon=True).start()
        _systemd("READY=1")
        print(f"bereit: {self._stand()}", flush=True)
        gespeichert = time.monotonic()
        while True:
            bereit, _, _ = select.select([schlange.s, lies], [], [], 5)
            if lies in bereit:
                lies.recv(64)
            if schlange.s in bereit:
                for kennung, roh in schlange.pakete():
                    try:
                        self.paket(roh)
                    except Exception as e:  # noqa: BLE001 – die Antwort muss in jedem Fall weiter
                        print(f"Antwort nicht verwertet: {e!r}", file=sys.stderr, flush=True)
                    finally:
                        schlange.durchlassen(kennung)
            if signale & {signal.SIGTERM, signal.SIGINT}:
                break
            if signal.SIGHUP in signale:
                signale.discard(signal.SIGHUP)
                self.satz_lesen()
                wecken.set()
                print(f"neu gelesen: {self._stand()}", flush=True)
            _systemd("WATCHDOG=1")
            if time.monotonic() - gespeichert >= SPEICHERN_S:
                gespeichert = time.monotonic()
                with self.sperre:
                    self.server = dns_server()
                    self.gesetzt = {k: bis for k, bis in self.gesetzt.items() if bis > time.time()}
                    if self.gedaechtnis.geaendert:
                        self.gedaechtnis.speichern(time.time())
                # Abgelaufene Vormerkungen (nur dieser Faden fasst sie an)
                jetzt_m = time.monotonic()
                self.vorgemerkt = OrderedDict((k, b) for k, b in self.vorgemerkt.items() if b > jetzt_m)
                # Ein Update tauscht die Broker-Kopie aus, ohne diesen Dienst zu kennen:
                # enden, systemd startet die neue Fassung
                neu = _eigener_code()
                if neu and neu != stand:
                    print("neue Fassung – Neustart", flush=True)
                    break
        with self.sperre:
            self.gedaechtnis.speichern(time.time())


def _eigener_code() -> str:
    try:
        return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    except OSError:
        return ""


def main(argv: list[str]) -> int:
    if argv[:1] == ["--dienst"]:
        Dienst().laufen()
        # Der Faden fuer feste Namen kann noch im Nachschlagen haengen
        sys.stdout.flush()
        os._exit(0)
    if len(argv) == 2 and argv[0] == "--elemente":
        sys.stdout.write(elemente(Path(argv[1]).read_text(encoding="utf-8")))
        sys.stdout.flush()
        os._exit(0)
    print("Aufruf: ausgang_namen.py --dienst | --elemente <regelsatz>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
