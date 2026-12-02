"""Betroffenheit HIER: wie nah kommt eine Luecke an diesen Server heran?

Anlass (2026-12-02): eine OpenSSH-Luecke stand mit "weltweit ausgenutzt: 90 %"
in der Liste. EPSS und KEV sagen, ob eine Luecke IRGENDWO angegriffen wird –
nicht, ob sie auf DIESEM Server ueberhaupt erreichbar ist. Eine Prozentzahl
dafuer gibt es nicht, und eine selbst gerechnete taeuschte Genauigkeit vor.
Diese Einordnung nennt deshalb nachpruefbare Tatsachen, je Befund:

  * Nutzt gerade ein laufendes Programm Dateien des Pakets (Programmdatei oder
    geladene Bibliothek)?
  * Lauscht eines dieser Programme auf einem Netzwerk-Port – nur lokal oder
    auf einer Netzwerkschnittstelle?
  * Laesst die Firewall diesen Port von aussen zu – fuer alle, nur fuer
    bestimmte Netze/Schnittstellen, gar nicht – oder ist das nicht deutbar?

Ob die VORAUSSETZUNGEN einer Luecke (Bauart, Einstellungen) erfuellt sind,
prueft das nicht – sie stehen nur im Beschreibungstext. Es ist eine
Momentaufnahme: kurz laufende Programme (Befehle, Timer) sieht sie nicht.

Zwei Haelften:
  * ``lage_erfassen`` laeuft als ROOT (Broker-Op ``betroffenheit_lage``): nur
    root sieht, welcher Prozess welchen Socket haelt (``/proc/<pid>/fd``),
    welche Bibliotheken er geladen hat (``maps``) und den Regelsatz der
    Firewall. Nur lesend. Nur Standardbibliothek – das Modul liegt in der
    root-eigenen Broker-Kopie.
  * ``ergaenzen`` laeuft im Dienst: ordnet die Lage ueber die dpkg-Dateilisten
    (fuer jeden lesbar) den Befunden zu und setzt ``b["hier"]``.

Firewall: in iptables-nft-Tabellen (DEV) erscheinen Bedingungen wie
``conntrack`` im JSON von ``nft`` nur als undurchsichtiges ``xt`` – fuer
solche Tabellen wird ``iptables-save`` gelesen, sonst das nft-JSON (ECHT hat
nur nft). Beide werden in dieselbe einfache Regelform uebersetzt. Eine
Bedingung, die sich nicht deuten laesst, macht das Ergebnis "unklar" –
niemals "gesperrt": eine falsche Entwarnung waere schlimmer als keine.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import shlex
import subprocess
from pathlib import Path

# Stufen, offenste zuerst. "kernel" und "unbekannt" stehen ausserhalb der Folge.
STUFEN = ("extern", "netz", "eingeschraenkt", "gesperrt", "lokal", "ruht")
_STUFE_RANG = {s: i for i, s in enumerate(STUFEN)}

# Firewall-Ergebnis je Port, offenstes zuerst (fuer das Zusammenfassen von
# IPv4 und IPv6 an einem Dual-Stack-Socket).
_FW_RANG = {"offen": 0, "unklar": 1, "eingeschraenkt": 2, "gesperrt": 3}
_FW_ZU_STUFE = {"offen": "extern", "unklar": "netz", "eingeschraenkt": "eingeschraenkt",
                "gesperrt": "gesperrt"}

# Dienste, denen Befunde ohne Debian-Paket zugeordnet werden.
EINHEIT_JARVIS = "jarvis.service"
EINHEIT_BRIDGE = "whatsapp-bridge.service"

DPKG_INFO = Path(os.environ.get("JARVIS_DPKG_INFO", "/var/lib/dpkg/info"))
MAX_PROGRAMME_JE_BEFUND = 6


# ── Root-Haelfte: Prozesse, Sockets, Firewall ────────────────────────────────

def _einheit(cgroup_text: str) -> str:
    """systemd-Einheit aus ``/proc/<pid>/cgroup`` (cgroup v2: ``0::/pfad``).

    Die innerste Komponente, die auf ``.service`` oder ``.scope`` endet – ein
    Prozess in einer Unter-cgroup eines Dienstes gehoert zu diesem Dienst."""
    for zeile in cgroup_text.splitlines():
        if not zeile.startswith("0::"):
            continue
        teile = [t for t in zeile[3:].strip().split("/") if t]
        for t in reversed(teile):
            if t.endswith(".service") or t.endswith(".scope"):
                return t
    return ""


def _proc_lesen(proc: Path) -> tuple[list[dict], dict, dict]:
    """Programme, geladene Dateien, Socket-Inodes – aus einem /proc-Baum.

    Ein Programm ist (Programmdatei, Einheit): ``/usr/bin/python3.13`` im
    Jarvis-Dienst ist ein anderes Programm als dieselbe Datei in einem
    Skill-Lauf. Rueckgabe:
      programme  [{exe, einheit, pids}]
      dateien    {pfad: {idx, ...}}   (Programmdatei und geladene Dateien)
      sockets    {inode: {idx, ...}}
    """
    programme: list[dict] = []
    index: dict[tuple, int] = {}
    dateien: dict[str, set] = {}
    sockets: dict[str, set] = {}
    try:
        eintraege = os.listdir(proc)
    except OSError:
        return programme, dateien, sockets
    for pid in eintraege:
        if not pid.isdigit():
            continue
        basis = proc / pid
        try:
            exe = os.readlink(basis / "exe")
        except OSError:
            continue                      # Kernel-Thread oder schon beendet
        exe = exe.removesuffix(" (deleted)")
        try:
            einheit = _einheit((basis / "cgroup").read_text(errors="replace"))
        except OSError:
            einheit = ""
        k = (exe, einheit)
        if k not in index:
            index[k] = len(programme)
            programme.append({"exe": exe, "einheit": einheit, "pids": 0})
        i = index[k]
        programme[i]["pids"] += 1
        dateien.setdefault(exe, set()).add(i)
        try:
            with open(basis / "maps", errors="replace") as f:
                for z in f:
                    t = z.split(None, 5)
                    if len(t) == 6 and t[5].startswith("/"):
                        p = t[5].rstrip("\n").removesuffix(" (deleted)")
                        if not p.startswith(("/dev/", "/memfd:", "/SYSV")):
                            dateien.setdefault(p, set()).add(i)
        except OSError:
            pass
        try:
            fds = os.listdir(basis / "fd")
        except OSError:
            continue
        for fd in fds:
            try:
                ziel = os.readlink(basis / "fd" / fd)
            except OSError:
                continue
            if ziel.startswith("socket:["):
                sockets.setdefault(ziel[8:-1], set()).add(i)
    return programme, dateien, sockets


def _adresse(hexwert: str, v6: bool) -> str:
    """Adresse aus /proc/net/{tcp,udp}[6] (Woerter in Host-Byte-Reihenfolge)."""
    roh = bytes.fromhex(hexwert)
    if not v6:
        return str(ipaddress.IPv4Address(roh[::-1]))
    teile = b"".join(roh[i:i + 4][::-1] for i in range(0, 16, 4))
    return str(ipaddress.IPv6Address(teile))


def _lauscher_lesen(proc: Path) -> list[dict]:
    """Lauschende TCP- und gebundene UDP-Sockets des eigenen Netz-Namensraums."""
    aus = []
    for datei, proto, v6 in (("tcp", "tcp", False), ("tcp6", "tcp", True),
                             ("udp", "udp", False), ("udp6", "udp", True)):
        try:
            zeilen = (proc / "net" / datei).read_text().splitlines()[1:]
        except OSError:
            continue
        for z in zeilen:
            t = z.split()
            if len(t) < 10:
                continue
            lokal, fern, zustand, inode = t[1], t[2], t[3], t[9]
            # TCP: nur LISTEN (0A). UDP: ungebunden an eine Gegenstelle (07).
            if proto == "tcp" and zustand != "0A":
                continue
            if proto == "udp" and (zustand != "07" or set(fern.split(":")[0]) != {"0"}):
                continue
            try:
                h, p = lokal.split(":")
                aus.append({"proto": proto, "adresse": _adresse(h, v6), "port": int(p, 16),
                            "v6": v6, "inode": inode})
            except ValueError:
                continue
    return aus


def _bereich(adresse: str) -> str:
    """lokal (Loopback) | alle (Platzhalteradresse) | bestimmt (eine Schnittstelle)."""
    try:
        a = ipaddress.ip_address(adresse)
    except ValueError:
        return "bestimmt"
    if a.is_loopback:
        return "lokal"
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped and a.ipv4_mapped.is_loopback:
        return "lokal"
    if a.is_unspecified:
        return "alle"
    return "bestimmt"


# Regelform (eine Quelle fuer nft-JSON und iptables-save):
#   {"proto": "tcp"|"udp"|...|None, "ports": set|None, "teil": bool,
#    "iif": (op, name)|None, "ct": set|None, "unklar": bool,
#    "urteil": "accept"|"drop"|"jump"|"goto"|"return"|None, "ziel": str}
# "teil" = die Regel greift nur fuer bestimmte Absender/Ziele.

def _neue_regel() -> dict:
    return {"proto": None, "ports": None, "teil": False, "iif": None, "ct": None,
            "unklar": False, "urteil": None, "ziel": ""}


def _nft_werte(rechts) -> set | None:
    """Portwerte aus der rechten Seite eines nft-Vergleichs (Zahl, Menge, Bereich)."""
    if isinstance(rechts, int):
        return {rechts}
    if isinstance(rechts, dict) and "set" in rechts:
        aus: set = set()
        for w in rechts["set"]:
            t = _nft_werte(w)
            if t is None:
                return None
            aus |= t
        return aus
    if isinstance(rechts, dict) and "range" in rechts:
        a, b = rechts["range"]
        if isinstance(a, int) and isinstance(b, int) and 0 <= a <= b <= 65535:
            return set(range(a, b + 1))
    return None


def _nft_textwerte(rechts) -> set | None:
    if isinstance(rechts, str):
        return {rechts}
    if isinstance(rechts, list) and all(isinstance(w, str) for w in rechts):
        return set(rechts)
    if isinstance(rechts, dict) and "set" in rechts:
        return _nft_textwerte(rechts["set"])
    return None


def _nft_regel(expr: list) -> dict:
    r = _neue_regel()
    for e in expr:
        if not isinstance(e, dict) or len(e) != 1:
            r["unklar"] = True
            continue
        art, wert = next(iter(e.items()))
        if art in ("counter", "limit", "log", "comment", "quota"):
            continue
        if art in ("accept", "drop", "reject", "return"):
            r["urteil"] = "drop" if art == "reject" else art
            continue
        if art in ("jump", "goto"):
            r["urteil"], r["ziel"] = art, str((wert or {}).get("target") or "")
            continue
        if art == "xt":
            if (wert or {}).get("type") == "target" and (wert or {}).get("name") == "LOG":
                continue
            r["unklar"] = True
            continue
        if art != "match":
            r["unklar"] = True
            continue
        op, links, rechts = wert.get("op"), wert.get("left") or {}, wert.get("right")
        nutz, meta, ct = links.get("payload"), links.get("meta"), links.get("ct")
        if nutz and nutz.get("field") == "dport" and nutz.get("protocol") in ("tcp", "udp"):
            ports = _nft_werte(rechts)
            if op != "==" or ports is None:
                r["unklar"] = True
            else:
                r["proto"], r["ports"] = nutz["protocol"], ports
        elif nutz and nutz.get("field") in ("saddr", "daddr"):
            r["teil"] = True
        elif (nutz and nutz.get("field") in ("protocol", "nexthdr")
              or meta and meta.get("key") == "l4proto"):
            w = _nft_textwerte(rechts)
            if op != "==" or not w or len(w) != 1:
                r["unklar"] = True
            else:
                r["proto"] = next(iter(w))
        elif meta and meta.get("key") in ("iifname", "iif"):
            w = _nft_textwerte(rechts)
            if op not in ("==", "!=") or not w or len(w) != 1:
                r["unklar"] = True
            else:
                r["iif"] = (op, next(iter(w)))
        elif meta and meta.get("key") == "pkttype":
            continue                          # an den Host gerichtet – das ist der Fall hier
        elif ct and ct.get("key") == "state":
            w = _nft_textwerte(rechts)
            if op not in ("==", "in") or not w:
                r["unklar"] = True
            else:
                r["ct"] = w
        else:
            r["unklar"] = True
    return r


def _ipt_regel(argumente: list[str]) -> dict:
    """Eine ``-A``-Zeile aus iptables-save (ohne ``-A KETTE``)."""
    r = _neue_regel()
    i, n = 0, len(argumente)
    nicht = False
    while i < n:
        a = argumente[i]
        nxt = argumente[i + 1] if i + 1 < n else ""
        if a == "!":
            nicht = True
            i += 1
            continue
        if a in ("-p", "--protocol"):
            r["unklar"] |= nicht
            r["proto"] = nxt
            i += 2
        elif a in ("--dport", "--destination-port", "--dports"):
            try:
                ports: set = set()
                for teil in nxt.split(","):
                    if ":" in teil:
                        x, y = teil.split(":")
                        ports |= set(range(int(x), int(y) + 1))
                    else:
                        ports.add(int(teil))
                r["ports"] = ports
            except ValueError:
                r["unklar"] = True
            r["unklar"] |= nicht
            i += 2
        elif a in ("-s", "--source", "-d", "--destination", "--src-range", "--dst-range"):
            r["teil"] = True
            i += 2
        elif a in ("-i", "--in-interface"):
            r["iif"] = ("!=" if nicht else "==", nxt)
            i += 2
        elif a in ("--ctstate", "--state"):
            r["ct"] = {s.lower() for s in nxt.split(",")}
            r["unklar"] |= nicht
            i += 2
        elif a == "-m":
            if nxt not in ("tcp", "udp", "conntrack", "state", "pkttype", "limit",
                           "comment", "multiport", "icmp", "icmp6"):
                r["unklar"] = True
            i += 2
        elif a in ("--pkt-type", "--limit", "--limit-burst", "--comment", "--icmp-type",
                   "--icmpv6-type", "--log-prefix", "--log-level", "--reject-with"):
            i += 2
        elif a in ("-j", "--jump", "-g", "--goto"):
            ziel = nxt
            if ziel in ("ACCEPT",):
                r["urteil"] = "accept"
            elif ziel in ("DROP", "REJECT"):
                r["urteil"] = "drop"
            elif ziel == "RETURN":
                r["urteil"] = "return"
            elif ziel in ("LOG", "NFLOG", "MARK", "CONNMARK", "TRACE"):
                pass                          # protokolliert/markiert nur, laesst weiterlaufen
            else:
                # Alles andere gilt als Kette – NICHT an der Schreibweise
                # entscheiden: die eigene Kette heisst ``JARVIS-IN``. Ein
                # unbekanntes eingebautes Ziel (NFQUEUE, TPROXY …) findet keine
                # Kette und ergibt damit "unklar" (_kette_pruefen).
                r["urteil"], r["ziel"] = ("goto" if a in ("-g", "--goto") else "jump"), ziel
            i += 2
        else:
            r["unklar"] = True
            i += 1
        if a != "!":
            nicht = False
    return r


def _ipt_lesen(text: str) -> dict[str, dict]:
    """iptables-save einer Tabelle -> {kette: {"politik", "regeln"}}."""
    ketten: dict[str, dict] = {}
    for z in text.splitlines():
        if z.startswith(":"):
            t = z[1:].split()
            if t:
                ketten[t[0]] = {"politik": (t[1].lower() if len(t) > 1 and t[1] != "-" else None),
                                "regeln": []}
        elif z.startswith("-A "):
            try:
                t = shlex.split(z)
            except ValueError:
                t = z.split()
            if len(t) >= 2:
                ketten.setdefault(t[1], {"politik": None, "regeln": []})["regeln"].append(_ipt_regel(t[2:]))
    return ketten


def _regel_greift(r: dict, proto: str, port: int) -> str:
    """ja | nein | teil | unklar – fuer ein NEUES Paket von aussen an ``port``."""
    if r["proto"] is not None and r["proto"] not in (proto,):
        return "nein"
    if r["ports"] is not None and port not in r["ports"]:
        return "nein"
    if r["ct"] is not None and "new" not in r["ct"]:
        return "nein"
    if r["iif"] is not None:
        op, name = r["iif"]
        if op == "==" and name == "lo":
            return "nein"
        if not (op == "!=" and name == "lo"):
            return "teil" if not r["unklar"] else "unklar"
    if r["unklar"]:
        return "unklar"
    return "teil" if r["teil"] else "ja"


def _kette_pruefen(ketten: dict, name: str, proto: str, port: int, tiefe: int = 0) -> tuple:
    """(urteil, merkmale) – urteil accept|drop|None (durchgefallen)."""
    merk: set = set()
    if tiefe > 16 or name not in ketten:
        return None, {"unklar"}
    for r in ketten[name]["regeln"]:
        if r["urteil"] is None:
            continue
        g = _regel_greift(r, proto, port)
        if g == "nein":
            continue
        if r["urteil"] in ("jump", "goto"):
            u, m = _kette_pruefen(ketten, r["ziel"], proto, port, tiefe + 1)
            if g == "ja":
                merk |= m
                if u is not None:
                    return u, merk
                if r["urteil"] == "goto":
                    return None, merk
            else:
                # Sprung nur fuer einen Teil der Pakete: was dort entschieden
                # wird, gilt nur fuer diesen Teil.
                if u == "accept" or "teil_accept" in m:
                    merk.add("teil_accept" if g == "teil" else "unklar")
                if u == "drop" and g == "unklar":
                    merk.add("unklar")
                merk |= m & {"unklar"}
            continue
        if r["urteil"] == "return":
            if g == "ja":
                return None, merk
            if g == "unklar":
                merk.add("unklar")
            continue
        if g == "ja":
            return r["urteil"], merk
        if g == "unklar":
            merk.add("unklar")
        elif r["urteil"] == "accept":
            merk.add("teil_accept")
    return None, merk


def _familie_pruefen(basis: list[tuple], proto: str, port: int) -> str:
    """offen|eingeschraenkt|gesperrt|unklar ueber ALLE Eingangsketten einer Familie.

    Ein Paket muss jede Basiskette am Eingang passieren; die erste, die es
    verwirft, entscheidet."""
    ergebnis = "offen"
    for ketten, name, politik in basis:
        u, m = _kette_pruefen(ketten, name, proto, port)
        if "unklar" in m:
            return "unklar"
        if u is None:
            u = politik or "accept"
        if u == "drop":
            return "eingeschraenkt" if "teil_accept" in m else "gesperrt"
    return ergebnis


def _nft_json(lauf=subprocess.run) -> dict | None:
    try:
        r = lauf(["nft", "-j", "list", "ruleset"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def _ipt_save(familie: str, tabelle: str, lauf=subprocess.run) -> str | None:
    prog = "iptables-save" if familie == "ip" else "ip6tables-save"
    try:
        r = lauf([prog, "-t", tabelle], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def firewall_lesen(nft=None, ipt=None) -> dict:
    """Eingangsketten je Familie in Regelform.

    Rueckgabe {"ok", "art", "hinweis", "basis": {"ip": [...], "ip6": [...]}};
    ein Eintrag in ``basis`` ist (ketten, basiskette, politik). ``nft``/``ipt``
    sind fuer Tests austauschbar (Form wie ``_nft_json`` / ``_ipt_save``)."""
    nft = nft or _nft_json
    ipt = ipt or _ipt_save
    daten = nft()
    if daten is None:
        return {"ok": False, "art": "", "hinweis": "Regelsatz der Firewall nicht lesbar (nft)",
                "basis": {}}
    objekte = daten.get("nftables") if isinstance(daten, dict) else None
    if not isinstance(objekte, list):
        return {"ok": False, "art": "", "hinweis": "Regelsatz der Firewall in unbekannter Form",
                "basis": {}}
    tabellen: dict[tuple, dict] = {}
    basisketten = []
    mit_xt: set = set()
    for o in objekte:
        if "chain" in o:
            c = o["chain"]
            k = (c.get("family"), c.get("table"))
            tabellen.setdefault(k, {}).setdefault(c.get("name"), {"politik": c.get("policy"),
                                                                  "regeln": []})
            if c.get("hook") == "input" and c.get("type") == "filter":
                basisketten.append((k, c.get("name"), c.get("policy")))
        elif "rule" in o:
            r = o["rule"]
            k = (r.get("family"), r.get("table"))
            if any(isinstance(e, dict) and "xt" in e and not (
                    e["xt"].get("type") == "target" and e["xt"].get("name") == "LOG")
                   for e in r.get("expr") or []):
                mit_xt.add(k)
            tabellen.setdefault(k, {}).setdefault(r.get("chain"), {"politik": None, "regeln": []})[
                "regeln"].append(_nft_regel(r.get("expr") or []))
    art = "nft"
    for k in mit_xt:
        fam, tab = k
        if fam not in ("ip", "ip6"):
            continue
        text = ipt(fam, tab)
        if text is None:
            continue                          # bleibt nft-Form – xt macht die Regeln "unklar"
        tabellen[k] = _ipt_lesen(text)
        art = "iptables-nft"
    basis: dict[str, list] = {"ip": [], "ip6": []}
    for k, name, politik in basisketten:
        fam = k[0]
        for ziel in (["ip", "ip6"] if fam == "inet" else [fam]):
            if ziel in basis:
                basis[ziel].append((tabellen.get(k, {}), name, politik))
    return {"ok": True, "art": art, "hinweis": "", "basis": basis}


def port_freigabe(fw: dict, proto: str, port: int, familien: list[str]) -> str:
    """offen|eingeschraenkt|gesperrt|unklar – das offenste Ergebnis der Familien."""
    if not fw.get("ok"):
        return "unklar"
    erg = [_familie_pruefen(fw["basis"].get(f) or [], proto, port) for f in familien]
    return min(erg, key=lambda e: _FW_RANG[e]) if erg else "unklar"


def lage_erfassen(proc: Path = Path("/proc"), fw: dict | None = None) -> dict:
    """Die Lage dieses Servers – ALS ROOT (Broker-Op ``betroffenheit_lage``).

    Nur lesend. Rueckgabe (kompakt, ohne Kommandozeilen oder Inhalte):
      programme  [{exe, einheit, pids}]
      dateien    {pfad: [idx, ...]}
      ports      [{proto, adresse, port, bereich, freigabe, programme: [idx]}]
      firewall   {ok, art, hinweis}
    """
    programme, dateien, sockets = _proc_lesen(proc)
    fw = fw if fw is not None else firewall_lesen()
    ports = []
    gesehen = set()
    for s in _lauscher_lesen(proc):
        idx = sorted(sockets.get(s["inode"], set()))
        bereich = _bereich(s["adresse"])
        if bereich == "lokal":
            freigabe = "lokal"
        else:
            # [::] nimmt auch IPv4 an (bindv6only=0, Vorgabe) – beide Familien.
            fam = ["ip6", "ip"] if s["v6"] and bereich == "alle" else (["ip6"] if s["v6"] else ["ip"])
            freigabe = port_freigabe(fw, s["proto"], s["port"], fam)
        k = (s["proto"], s["adresse"], s["port"], tuple(idx))
        if k in gesehen:
            continue
        gesehen.add(k)
        ports.append({"proto": s["proto"], "adresse": s["adresse"], "port": s["port"],
                      "bereich": bereich, "freigabe": freigabe, "programme": idx})
    return {"ok": True,
            "stand": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "programme": programme,
            "dateien": {p: sorted(i) for p, i in dateien.items()},
            "ports": ports,
            "firewall": {"ok": bool(fw.get("ok")), "art": fw.get("art") or "",
                         "hinweis": fw.get("hinweis") or ""}}


# ── Dienst-Haelfte: Zuordnung zu den Befunden ────────────────────────────────

def _paket_dateien(paket: str, info: Path, cache: dict) -> set:
    """Dateien eines Debian-Pakets laut dpkg, mit aufgeloesten Verzeichnissen.

    ``/lib`` ist seit usrmerge ein Verweis auf ``/usr/lib``; dpkg fuehrt manche
    Dateien noch unter dem alten Pfad, ``/proc/<pid>/maps`` nennt den
    aufgeloesten. Deshalb wird jeder Pfad aufgeloest (realpath)."""
    if paket in cache:
        return cache[paket]
    pfade: set = set()
    kandidaten = [info / f"{paket}.list"]
    try:
        kandidaten += sorted(info.glob(f"{paket}:*.list"))
    except OSError:
        pass
    for k in kandidaten:
        try:
            zeilen = k.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for z in zeilen:
            if z.startswith("/"):
                pfade.add(z)
                pfade.add(os.path.realpath(z))
    cache[paket] = pfade
    return pfade


def _name(p: dict) -> str:
    n = os.path.basename(p.get("exe") or "") or "?"
    return f"{n} ({p['einheit']})" if p.get("einheit") else n


def _programme_des_befunds(b: dict, lage: dict, info: Path, cache: dict) -> tuple[set, set]:
    """(alle Programme, die das Paket nutzen; davon die, deren PROGRAMMDATEI
    aus dem Paket stammt).

    Der Unterschied traegt die Aussage: ein Debian-Befund nennt ALLE
    Binaerpakete seines Quellpakets. Laedt der Jarvis-Dienst ``libuuid`` aus
    util-linux, ist eine Luecke in ``chfn`` darueber nicht erreichbar – auf DEV
    gemessen standen sonst systemd, util-linux und pam als "von aussen
    erreichbar" da. Python/npm/Node: der Dienst IST das Programm."""
    progs = lage.get("programme") or []
    if b.get("bereich") == "python":
        alle = {i for i, p in enumerate(progs) if p.get("einheit") == EINHEIT_JARVIS}
        return alle, set(alle)
    if b.get("bereich") in ("npm", "node"):
        alle = {i for i, p in enumerate(progs) if p.get("einheit") == EINHEIT_BRIDGE}
        return alle, set(alle)
    dateien = lage.get("dateien") or {}
    treffer: set = set()
    pfade: set = set()
    for paket in b.get("pakete") or []:
        pfade |= _paket_dateien(paket, info, cache)
    for pfad in pfade:
        treffer.update(dateien.get(pfad) or ())
    eigene = {i for i in treffer if 0 <= i < len(progs) and progs[i].get("exe") in pfade}
    return treffer, eigene


def bewerten(b: dict, lage: dict, info: Path = DPKG_INFO, cache: dict | None = None) -> dict:
    """``hier`` fuer EINEN Befund: {stufe, programme, ports, weitere, ueber}.

    ``ueber`` = "programm" (eine Programmdatei des Pakets laeuft) oder
    "bibliothek" (nur eine mitgeladene Datei, meist eine Bibliothek desselben
    Quellpakets). Bewertet wird zuerst nur ueber die eigenen Programme; erst
    wenn keines laeuft, ueber die Bibliotheken – sonst gewaenne die geladene
    ``libuuid`` im Jarvis-Dienst gegen ein ``chfn``, das gar nicht laeuft."""
    if b.get("kernel"):
        return {"stufe": "kernel", "programme": [], "ports": [], "weitere": 0, "ueber": ""}
    cache = {} if cache is None else cache
    alle, eigene = _programme_des_befunds(b, lage, info, cache)
    progs = lage.get("programme") or []
    if not alle:
        return {"stufe": "ruht", "programme": [], "ports": [], "weitere": 0, "ueber": ""}
    ueber = "programm" if eigene else "bibliothek"
    idx = eigene or alle
    # Je Port die Stufe; die offenste entscheidet, und genau deren Programme
    # und Ports werden genannt – sonst stuende "von aussen erreichbar" neben
    # einem Programm, das nur lokal lauscht.
    je_stufe: dict[str, dict] = {}
    for p in lage.get("ports") or []:
        dabei = idx.intersection(p.get("programme") or ())
        if not dabei:
            continue
        stufe = "lokal" if p.get("bereich") == "lokal" else _FW_ZU_STUFE.get(p.get("freigabe"), "netz")
        e = je_stufe.setdefault(stufe, {"programme": set(), "ports": set()})
        e["programme"] |= dabei
        e["ports"].add(f"{p['port']}/{p['proto']}")
    if je_stufe:
        stufe = min(je_stufe, key=lambda s: _STUFE_RANG[s])
        gewaehlt = je_stufe[stufe]["programme"]
        ports = sorted(je_stufe[stufe]["ports"], key=lambda t: (int(t.split("/")[0]), t))
    else:
        stufe, gewaehlt, ports = "lokal", idx, []
    namen = sorted({_name(progs[i]) for i in gewaehlt if 0 <= i < len(progs)})
    weitere = len({_name(progs[i]) for i in idx if 0 <= i < len(progs)}) - len(namen)
    if len(namen) > MAX_PROGRAMME_JE_BEFUND:
        weitere += len(namen) - MAX_PROGRAMME_JE_BEFUND
        namen = namen[:MAX_PROGRAMME_JE_BEFUND]
    if ueber == "programm":
        # Programme, die das Paket nur als Bibliothek laden, zaehlen als "weitere".
        weitere += len({_name(progs[i]) for i in alle - idx if 0 <= i < len(progs)})
    return {"stufe": stufe, "programme": namen, "ports": ports[:8], "weitere": max(weitere, 0),
            "ueber": ueber}


def _lage_holen() -> dict:
    from backend import broker_client
    res = broker_client.call_sync("betroffenheit_lage", {}, user="cve-pruefung", timeout=120)
    if not res.get("ok"):
        return {"ok": False, "hinweis": str(res.get("error") or res.get("stderr") or "Broker-Fehler")[:200]}
    return res.get("result") or {"ok": False, "hinweis": "Broker ohne Ergebnis"}


def ergaenzen(befunde: list[dict], holen=None, info: Path = DPKG_INFO) -> dict:
    """Setzt ``hier`` an jedem Befund. Rueckgabe: Info fuers Ergebnis.

    Ohne Lage (Broker nicht erreichbar) steht ``hier.stufe = "unbekannt"`` –
    nie eine Stufe, die nach Entwarnung aussieht."""
    holen = holen or _lage_holen
    try:
        lage = holen()
    except Exception as e:  # noqa: BLE001 – die Einordnung darf die Pruefung nicht kippen
        lage = {"ok": False, "hinweis": f"{type(e).__name__}: {e}"[:200]}
    if not lage.get("ok"):
        for b in befunde:
            b["hier"] = {"stufe": "unbekannt", "programme": [], "ports": [], "weitere": 0, "ueber": ""}
        return {"ok": False, "hinweis": lage.get("hinweis") or "", "stand": ""}
    cache: dict = {}
    for b in befunde:
        try:
            b["hier"] = bewerten(b, lage, info, cache)
        except Exception:  # noqa: BLE001
            b["hier"] = {"stufe": "unbekannt", "programme": [], "ports": [], "weitere": 0, "ueber": ""}
    zaehler: dict[str, int] = {}
    for b in befunde:
        zaehler[b["hier"]["stufe"]] = zaehler.get(b["hier"]["stufe"], 0) + 1
    return {"ok": True, "stand": lage.get("stand") or "", "firewall": lage.get("firewall") or {},
            "zaehler": zaehler}
