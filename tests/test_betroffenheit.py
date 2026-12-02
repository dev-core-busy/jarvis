#!/usr/bin/env python3
"""Waechter: Betroffenheit HIER (backend/betroffenheit.py), seit 2026-12-02.

Anlass: "weltweit ausgenutzt: 90 %" stand neben einer Luecke, die Debian als
unwichtig fuehrt. EPSS/KEV sagen "irgendwo"; diese Einordnung sagt, ob ein
laufendes Programm das Paket nutzt, ob es auf einem Port lauscht und ob die
Firewall den Port von aussen zulaesst.

Zusagen:
  A. Firewall – nft-JSON (ECHT: natives nft) und iptables-save (DEV:
     iptables-nft) ergeben dieselbe Deutung: offen / eingeschraenkt (nur
     bestimmte Absender oder Schnittstellen) / gesperrt. Ein Sprung in eine
     eigene Kette in GROSSBUCHSTABEN (``-j JARVIS-IN``) ist ein Sprung, kein
     eingebautes Ziel. Eine Regel nur fuer bestehende Verbindungen laesst
     keine neue herein. Was sich nicht deuten laesst (``xt`` ohne
     iptables-save, unbekannte Bedingung, fehlende Kette, kein Regelsatz),
     ergibt "unklar" – NIE "gesperrt".
  B. /proc – Programm = (Programmdatei, Einheit); geladene Bibliotheken auch
     als "(deleted)"; Socket -> Programm; Lauscher nach Bereich (lokal /
     alle / bestimmt); Freigabe je Port, [::] prueft auch IPv4.
  C. Zuordnung – ueber die dpkg-Dateiliste (mit aufgeloestem usrmerge-Pfad);
     die OFFENSTE Stufe entscheidet und nennt genau deren Programme/Ports;
     ungenutzt = "ruht"; Kernel = "kernel"; Python -> jarvis.service,
     npm/node -> whatsapp-bridge.service; ohne Lage IMMER "unbekannt".
  D. Verdrahtung – cve_pruefung.pruefen ruft ``betroffenheit.ergaenzen`` und
     gibt das Ergebnis als ``hier`` zurueck; die Broker-Op existiert, ist
     ohne Freigabe erlaubt und liefert ``lage_erfassen``.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(text, bed, info=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


def abbruch(grund):
    print(f"NICHT PRUEFBAR: {grund}")
    sys.exit(2)


try:
    from backend import betroffenheit as bt
except Exception as e:  # noqa: BLE001
    abbruch(f"backend.betroffenheit nicht ladbar: {e}")

# ── A. Firewall ──────────────────────────────────────────────────────────────
print("A. Firewall")


def m_dport(proto, wert):
    return {"match": {"op": "==", "left": {"payload": {"protocol": proto, "field": "dport"}}, "right": wert}}


def m_saddr(netz):
    return {"match": {"op": "==", "left": {"payload": {"protocol": "ip", "field": "saddr"}},
                      "right": {"set": [{"prefix": {"addr": netz, "len": 24}}]}}}


def m_ct(werte):
    return {"match": {"op": "in", "left": {"ct": {"key": "state"}}, "right": werte}}


def m_iif(op, name):
    return {"match": {"op": op, "left": {"meta": {"key": "iif"}}, "right": name}}


def regel(fam, tab, kette, *expr):
    return {"rule": {"family": fam, "table": tab, "chain": kette, "expr": list(expr)}}


def kette(fam, tab, name, hook=None, politik=None, typ="filter"):
    c = {"family": fam, "table": tab, "name": name}
    if hook:
        c.update(hook=hook, type=typ, policy=politik, prio=0)
    return {"chain": c}


# Aufbau wie ECHT (firewall.sh, nft-Weg) – Adressen sind Platzhalter.
ECHT_ART = {"nftables": [
    kette("inet", "jarvis_fw", "input", "input", "drop"),
    regel("inet", "jarvis_fw", "input", m_iif("==", "lo"), {"accept": None}),
    regel("inet", "jarvis_fw", "input", m_ct(["established", "related"]), {"accept": None}),
    regel("inet", "jarvis_fw", "input",
          {"match": {"op": "==", "left": {"payload": {"protocol": "ip", "field": "protocol"}}, "right": "icmp"}},
          {"accept": None}),
    regel("inet", "jarvis_fw", "input",
          {"match": {"op": "==", "left": {"payload": {"protocol": "ip6", "field": "nexthdr"}}, "right": "ipv6-icmp"}},
          {"accept": None}),
    regel("inet", "jarvis_fw", "input", m_dport("tcp", {"set": [80, 443]}), m_ct("new"), {"accept": None}),
    regel("inet", "jarvis_fw", "input", m_saddr("192.0.2.0"), m_dport("tcp", 22), m_ct("new"), {"accept": None}),
    regel("inet", "jarvis_fw", "input",
          {"match": {"op": "==", "left": {"meta": {"key": "pkttype"}}, "right": "host"}},
          {"limit": {"rate": 5, "per": "minute"}}, {"log": {"prefix": "x"}}),
]}
fw_e = bt.firewall_lesen(nft=lambda: ECHT_ART, ipt=lambda f, t: None)
check("Positivkontrolle: nft-Regelsatz gelesen, je Familie eine Eingangskette",
      fw_e["ok"] and len(fw_e["basis"].get("ip") or []) == 1 and len(fw_e["basis"].get("ip6") or []) == 1,
      str({k: len(v) for k, v in fw_e.get("basis", {}).items()}))
for fam in ("ip", "ip6"):
    check(f"nft {fam}: 443 offen", bt.port_freigabe(fw_e, "tcp", 443, [fam]) == "offen",
          bt.port_freigabe(fw_e, "tcp", 443, [fam]))
    check(f"nft {fam}: 22 eingeschraenkt (nur Admin-Netz)", bt.port_freigabe(fw_e, "tcp", 22, [fam]) == "eingeschraenkt",
          bt.port_freigabe(fw_e, "tcp", 22, [fam]))
    check(f"nft {fam}: 3389 gesperrt", bt.port_freigabe(fw_e, "tcp", 3389, [fam]) == "gesperrt",
          bt.port_freigabe(fw_e, "tcp", 3389, [fam]))
check("nft: UDP 443 nicht von der TCP-Regel geoeffnet", bt.port_freigabe(fw_e, "udp", 443, ["ip"]) == "gesperrt",
      bt.port_freigabe(fw_e, "udp", 443, ["ip"]))

# Unbekannte Bedingung VOR der Entscheidung -> unklar, nie gesperrt.
UNKLAR = {"nftables": [
    kette("inet", "t", "input", "input", "drop"),
    regel("inet", "t", "input", {"match": {"op": "==", "left": {"fib": {"result": "type"}}, "right": "local"}},
          {"accept": None}),
]}
fw_u = bt.firewall_lesen(nft=lambda: UNKLAR, ipt=lambda f, t: None)
check("unbekannte Bedingung vor drop -> unklar", bt.port_freigabe(fw_u, "tcp", 22, ["ip"]) == "unklar",
      bt.port_freigabe(fw_u, "tcp", 22, ["ip"]))
check("kein lesbarer Regelsatz -> unklar",
      bt.port_freigabe(bt.firewall_lesen(nft=lambda: None, ipt=lambda f, t: None), "tcp", 22, ["ip"]) == "unklar")
OFFEN = {"nftables": [kette("ip", "filter", "INPUT", "input", "accept")]}
check("Politik accept ohne Regeln -> offen",
      bt.port_freigabe(bt.firewall_lesen(nft=lambda: OFFEN, ipt=lambda f, t: None), "tcp", 22, ["ip"]) == "offen")
NAT = {"nftables": [kette("ip", "nat", "INPUT", "input", "drop", typ="nat")]}
check("nat-Kette am Eingang zaehlt nicht als Filter",
      bt.port_freigabe(bt.firewall_lesen(nft=lambda: NAT, ipt=lambda f, t: None), "tcp", 22, ["ip"]) == "offen")

# Aufbau wie DEV (iptables-nft): im JSON nur "xt", die Deutung kommt aus iptables-save.
DEV_XT = {"nftables": [
    kette("ip", "filter", "INPUT", "input", "drop"),
    kette("ip", "filter", "JARVIS-IN"),
    kette("ip", "filter", "ts-input"),
    regel("ip", "filter", "INPUT", {"jump": {"target": "ts-input"}}),
    regel("ip", "filter", "INPUT", {"jump": {"target": "JARVIS-IN"}}),
    regel("ip", "filter", "JARVIS-IN", {"xt": {"type": "match", "name": "conntrack"}}, {"accept": None}),
]}
DEV_SAVE = """# Generated by iptables-save
*filter
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
:JARVIS-IN - [0:0]
:ts-input - [0:0]
-A INPUT -p tcp -m tcp --dport 80 -j ACCEPT
-A INPUT -j ts-input
-A INPUT -j JARVIS-IN
-A JARVIS-IN -i lo -j ACCEPT
-A JARVIS-IN -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A JARVIS-IN -p icmp -j ACCEPT
-A JARVIS-IN -p tcp -m tcp --dport 443 -m conntrack --ctstate NEW -j ACCEPT
-A JARVIS-IN -s 192.0.2.0/24 -p tcp -m tcp --dport 22 -m conntrack --ctstate NEW -j ACCEPT
-A JARVIS-IN -m pkttype --pkt-type unicast -m limit --limit 5/min -j LOG --log-prefix "nft-in-drop: "
-A ts-input -i tailscale0 -j ACCEPT
-A ts-input -s 198.51.100.0/24 ! -i tailscale0 -j DROP
COMMIT
"""
fw_d = bt.firewall_lesen(nft=lambda: DEV_XT, ipt=lambda f, t: DEV_SAVE if (f, t) == ("ip", "filter") else None)
check("Positivkontrolle: xt-Tabelle ueber iptables-save gelesen", fw_d["ok"] and fw_d["art"] == "iptables-nft",
      fw_d.get("art"))
check("ipt: 443 offen (ueber den Sprung in JARVIS-IN)", bt.port_freigabe(fw_d, "tcp", 443, ["ip"]) == "offen",
      bt.port_freigabe(fw_d, "tcp", 443, ["ip"]))
check("ipt: 80 offen (direkt in INPUT)", bt.port_freigabe(fw_d, "tcp", 80, ["ip"]) == "offen")
check("ipt: 22 eingeschraenkt (Admin-Netz)", bt.port_freigabe(fw_d, "tcp", 22, ["ip"]) == "eingeschraenkt",
      bt.port_freigabe(fw_d, "tcp", 22, ["ip"]))
check("ipt: 3389 nur ueber die Tailscale-Schnittstelle -> eingeschraenkt",
      bt.port_freigabe(fw_d, "tcp", 3389, ["ip"]) == "eingeschraenkt", bt.port_freigabe(fw_d, "tcp", 3389, ["ip"]))
# Ohne Tailscale-Regel bleibt 3389 zu: belegt, dass "eingeschraenkt" oben aus
# der Schnittstellen-Regel kommt und nicht aus etwas anderem.
fw_d2 = bt.firewall_lesen(nft=lambda: DEV_XT,
                          ipt=lambda f, t: DEV_SAVE.replace("-A ts-input -i tailscale0 -j ACCEPT\n", "")
                          if (f, t) == ("ip", "filter") else None)
check("ipt: ohne Schnittstellen-Regel 3389 gesperrt", bt.port_freigabe(fw_d2, "tcp", 3389, ["ip"]) == "gesperrt",
      bt.port_freigabe(fw_d2, "tcp", 3389, ["ip"]))
fw_x = bt.firewall_lesen(nft=lambda: DEV_XT, ipt=lambda f, t: None)
check("xt ohne iptables-save -> unklar (nicht gesperrt)", bt.port_freigabe(fw_x, "tcp", 3389, ["ip"]) == "unklar",
      bt.port_freigabe(fw_x, "tcp", 3389, ["ip"]))
FEHLT = {"nftables": [kette("ip", "filter", "INPUT", "input", "drop"),
                      regel("ip", "filter", "INPUT", {"jump": {"target": "GIBTSNICHT"}})]}
check("Sprung in fehlende Kette -> unklar",
      bt.port_freigabe(bt.firewall_lesen(nft=lambda: FEHLT, ipt=lambda f, t: None), "tcp", 22, ["ip"]) == "unklar")
check("Familien: das offenste Ergebnis zaehlt (ip offen, ip6 ohne Kette = offen)",
      bt.port_freigabe(fw_d, "tcp", 3389, ["ip6", "ip"]) == "offen")

# ── B. /proc ─────────────────────────────────────────────────────────────────
print("B. /proc")
SK = Path(tempfile.mkdtemp(prefix="test_betroffenheit_"))
PROC = SK / "proc"


def prozess(pid, exe, einheit, maps=(), sockets=()):
    d = PROC / str(pid)
    (d / "fd").mkdir(parents=True)
    os.symlink(exe, d / "exe")
    (d / "cgroup").write_text(f"0::/system.slice/{einheit}\n" if einheit else "0::/\n")
    (d / "maps").write_text("".join(
        f"7f00-7f01 r-xp 00000000 08:01 1 {m}\n" for m in maps) + "7f02-7f03 rw-p 00000000 00:00 0 \n")
    for i, s in enumerate(sockets):
        os.symlink(f"socket:[{s}]", d / "fd" / str(i + 3))


LIBSSL = "/usr/lib/x86_64-linux-gnu/libssl.so.3"
prozess(10, "/usr/sbin/sshd", "ssh.service", [LIBSSL + " (deleted)"], ["111", "112"])
prozess(11, "/usr/sbin/sshd", "ssh.service", [LIBSSL], [])
prozess(20, "/usr/sbin/cupsd", "cups.service", [LIBSSL], ["222"])
prozess(30, "/usr/bin/python3.13", "jarvis.service", [], ["333"])
prozess(31, "/usr/bin/python3.13", "run-p1-i1.service", [], [])
(PROC / "40").mkdir()                     # Kernel-Thread: kein exe
(PROC / "self").mkdir()
(PROC / "net").mkdir()
KOPF = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
(PROC / "net" / "tcp").write_text(KOPF
    + "   0: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 111 1\n"
    + "   1: 00000000:01BB 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1001        0 333 1\n"
    + "   2: 0100007F:0277 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 222 1\n"
    + "   3: 0100007F:0016 0200007F:9C40 01 00000000:00000000 00:00000000 00000000     0        0 999 1\n")
(PROC / "net" / "tcp6").write_text(KOPF
    + "   0: 00000000000000000000000000000000:0016 00000000000000000000000000000000:0000 0A "
      "00000000:00000000 00:00000000 00000000     0        0 112 1\n")
(PROC / "net" / "udp").write_text(KOPF)
(PROC / "net" / "udp6").write_text(KOPF)

lage = bt.lage_erfassen(PROC, fw=fw_e)
progs = lage["programme"]
if len(progs) != 4:
    abbruch(f"Positivkontrolle: 4 Programme aus dem Probebaum erwartet, gelesen {len(progs)}: {progs}")
check("Positivkontrolle: 4 Programme (sshd zusammengefasst, python je Einheit getrennt)", True)
ssh = next((i for i, p in enumerate(progs) if p["exe"] == "/usr/sbin/sshd"), None)
check("sshd: Einheit aus cgroup, 2 Prozesse", ssh is not None and progs[ssh]["einheit"] == "ssh.service"
      and progs[ssh]["pids"] == 2, str(progs))
check("geladene Bibliothek auch als '(deleted)' erfasst, ohne Zusatz",
      ssh in (lage["dateien"].get(LIBSSL) or []) and not any("(deleted)" in p for p in lage["dateien"]),
      str(lage["dateien"].get(LIBSSL)))
check("Programmdatei selbst gilt als geladene Datei", ssh in (lage["dateien"].get("/usr/sbin/sshd") or []))
je = {(p["port"], p["adresse"]): p for p in lage["ports"]}
p22 = je.get((22, "0.0.0.0"))
p22v6 = je.get((22, "::"))
check("22 auf allen IPv4-Adressen, sshd, Freigabe eingeschraenkt",
      bool(p22) and p22["bereich"] == "alle" and p22["programme"] == [ssh] and p22["freigabe"] == "eingeschraenkt",
      str(p22))
check("22 auf [::] erkannt (IPv6 dekodiert)", bool(p22v6) and p22v6["bereich"] == "alle", str(p22v6))
p631 = je.get((631, "127.0.0.1"))
check("631 nur lokal (Loopback), Freigabe 'lokal'", bool(p631) and p631["bereich"] == "lokal"
      and p631["freigabe"] == "lokal", str(p631))
check("bestehende Verbindung (Zustand 01) ist kein Lauscher", not any(p["port"] == 40000 or
      (p["port"] == 22 and p["adresse"] == "127.0.0.1") for p in lage["ports"]), str(lage["ports"]))
check("Firewall-Zustand steht in der Lage", lage["firewall"]["ok"] is True)
# [::] nimmt auch IPv4 an (bindv6only=0): IPv6 zu, IPv4 offen -> offen.
DUAL = {"nftables": [kette("ip6", "filter", "INPUT", "input", "drop"),
                     kette("ip", "filter", "INPUT", "input", "accept")]}
lage_d = bt.lage_erfassen(PROC, fw=bt.firewall_lesen(nft=lambda: DUAL, ipt=lambda f, t: None))
jd = {(p["port"], p["adresse"]): p for p in lage_d["ports"]}
check("[::]:22 prueft auch IPv4 (offen), 0.0.0.0:22 offen",
      (jd.get((22, "::")) or {}).get("freigabe") == "offen" and (jd.get((22, "0.0.0.0")) or {}).get("freigabe") == "offen",
      str(jd.get((22, "::"))))

# ── C. Zuordnung ─────────────────────────────────────────────────────────────
print("C. Zuordnung")
INFO = SK / "dpkg"
INFO.mkdir()
(INFO / "openssh-server.list").write_text("/.\n/usr\n/usr/sbin\n/usr/sbin/sshd\n")
(INFO / "libssl3t64:amd64.list").write_text(f"/usr/lib/x86_64-linux-gnu\n{LIBSSL}\n")
(INFO / "unbenutzt.list").write_text("/usr/bin/nie-gestartet\n")
# usrmerge: dpkg fuehrt /lib/..., maps nennt /usr/lib/... – im Sandkasten nachgebaut.
(SK / "usr" / "lib").mkdir(parents=True)
os.symlink(SK / "usr" / "lib", SK / "lib")
(INFO / "altpfad.list").write_text(f"{SK}/lib/libalt.so.1\n")
lage_u = dict(lage, dateien=dict(lage["dateien"], **{f"{SK}/usr/lib/libalt.so.1": [ssh]}))

h = bt.bewerten({"bereich": "debian", "pakete": ["openssh-server"]}, lage, INFO)
check("openssh-server -> eingeschraenkt, sshd, 22/tcp", h["stufe"] == "eingeschraenkt"
      and h["programme"] == ["sshd (ssh.service)"] and h["ports"] == ["22/tcp"], str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["libssl3t64"]}, lage, INFO)
check("Bibliothek: offenste Stufe nennt nur deren Programm (cupsd lauscht nur lokal)",
      h["stufe"] == "eingeschraenkt" and h["programme"] == ["sshd (ssh.service)"] and h["weitere"] == 1
      and h["ueber"] == "bibliothek", str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["openssh-server"]}, lage, INFO)
check("eigenes Programm laeuft -> ueber 'programm'", h["ueber"] == "programm", str(h))
# Quellpaket mit eigenem Programm (cupsd, nur lokal) UND einer Bibliothek, die
# der offene Jarvis-Dienst laedt: das eigene Programm entscheidet (DEV
# 2026-12-02: libuuid im Dienst machte jede util-linux-Luecke "extern").
py_idx = next(i for i, p in enumerate(progs) if p["einheit"] == "jarvis.service")
(INFO / "mischpaket.list").write_text("/usr/sbin/cupsd\n/usr/lib/x86_64-linux-gnu/libmisch.so.1\n")
lage_m = dict(lage, dateien=dict(lage["dateien"], **{"/usr/lib/x86_64-linux-gnu/libmisch.so.1": [py_idx]}))
h = bt.bewerten({"bereich": "debian", "pakete": ["mischpaket"]}, lage_m, INFO)
check("eigenes Programm (lokal) schlaegt fremd geladene Bibliothek (extern)",
      h["stufe"] == "lokal" and h["ueber"] == "programm" and h["programme"] == ["cupsd (cups.service)"]
      and h["weitere"] == 1, str(h))
(INFO / "nurbib.list").write_text("/usr/lib/x86_64-linux-gnu/libmisch.so.1\n")
h = bt.bewerten({"bereich": "debian", "pakete": ["nurbib"]}, lage_m, INFO)
check("nur Bibliothek geladen -> Stufe des ladenden Dienstes, ueber 'bibliothek'",
      h["stufe"] == "extern" and h["ueber"] == "bibliothek", str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["unbenutzt"]}, lage, INFO)
check("ungenutztes Paket -> ruht", h["stufe"] == "ruht" and h["programme"] == [], str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["fehlt-ganz"]}, lage, INFO)
check("Paket ohne Dateiliste -> ruht (kein Wurf)", h["stufe"] == "ruht", str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["altpfad"]}, lage_u, INFO)
check("usrmerge-Pfad wird aufgeloest", h["stufe"] != "ruht", str(h))
h = bt.bewerten({"bereich": "debian", "pakete": ["linux-image-x"], "kernel": True}, lage, INFO)
check("Kernel-Befund -> kernel", h["stufe"] == "kernel", str(h))
h = bt.bewerten({"bereich": "python", "pakete": ["requests"]}, lage, INFO)
check("Python-Befund -> Jarvis-Dienst, 443 offen -> extern", h["stufe"] == "extern"
      and h["programme"] == ["python3.13 (jarvis.service)"] and h["ports"] == ["443/tcp"], str(h))
h = bt.bewerten({"bereich": "npm", "pakete": ["ws"]}, lage, INFO)
check("npm ohne laufende Bridge -> ruht", h["stufe"] == "ruht", str(h))
lage_lokal = dict(lage, ports=[p for p in lage["ports"] if p["port"] != 22])
h = bt.bewerten({"bereich": "debian", "pakete": ["openssh-server"]}, lage_lokal, INFO)
check("laeuft ohne Lauscher -> lokal, nennt das Programm", h["stufe"] == "lokal"
      and h["programme"] == ["sshd (ssh.service)"] and h["ports"] == [], str(h))
lage_fw = dict(lage, ports=[dict(p, freigabe="unklar") for p in lage["ports"]])
h = bt.bewerten({"bereich": "debian", "pakete": ["openssh-server"]}, lage_fw, INFO)
check("Firewall unklar -> 'netz', nicht 'gesperrt'", h["stufe"] == "netz", str(h))

befunde = [{"bereich": "debian", "pakete": ["openssh-server"]}, {"bereich": "debian", "pakete": ["unbenutzt"]}]
info = bt.ergaenzen(befunde, holen=lambda: lage, info=INFO)
check("ergaenzen: setzt hier an jedem Befund, zaehlt Stufen",
      info["ok"] and [b["hier"]["stufe"] for b in befunde] == ["eingeschraenkt", "ruht"]
      and info["zaehler"] == {"eingeschraenkt": 1, "ruht": 1}, str(info))
for name, holen in (("Lage nicht ok", lambda: {"ok": False, "hinweis": "Broker weg"}),
                    ("holen wirft", lambda: (_ for _ in ()).throw(RuntimeError("kaputt")))):
    bf = [{"bereich": "debian", "pakete": ["unbenutzt"]}]
    i2 = bt.ergaenzen(bf, holen=holen, info=INFO)
    check(f"{name}: unbekannt statt Entwarnung ('ruht')", bf[0]["hier"]["stufe"] == "unbekannt"
          and i2["ok"] is False, str(bf[0]["hier"]))

# ── D. Verdrahtung ───────────────────────────────────────────────────────────
print("D. Verdrahtung")
quelle = (ROOT / "backend" / "cve_pruefung.py").read_text()
baum = ast.parse(quelle)
pf = next((n for n in ast.walk(baum) if isinstance(n, ast.FunctionDef) and n.name == "pruefen"), None)
if pf is None:
    abbruch("cve_pruefung.pruefen nicht gefunden")
rufe = [n for n in ast.walk(pf) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "ergaenzen" and isinstance(n.func.value, ast.Name) and n.func.value.id == "betroffenheit"]
check("pruefen ruft betroffenheit.ergaenzen(befunde)", len(rufe) == 1 and rufe[0].args
      and isinstance(rufe[0].args[0], ast.Name) and rufe[0].args[0].id == "befunde")
rueck = [n for n in ast.walk(pf) if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)]
schl = {k.value for r in rueck for k in r.value.keys if isinstance(k, ast.Constant)}
check("pruefen gibt 'hier' im Ergebnis zurueck", "hier" in schl, str(sorted(schl)))
os.environ["JARVIS_BROKER_POLICY"] = str(SK / "policy.json")
os.environ["JARVIS_BROKER_AUDIT"] = str(SK / "audit.jsonl")
try:
    from backend.broker import ops
except Exception as e:  # noqa: BLE001
    abbruch(f"backend.broker.ops nicht ladbar: {e}")
eintrag = ops._REGISTRY.get("betroffenheit_lage")
check("Broker-Op betroffenheit_lage existiert, ohne Freigabe erlaubt", bool(eintrag) and eintrag[3] is True)
if eintrag:
    fn = next((n for n in ast.walk(ast.parse((ROOT / "backend" / "broker" / "ops.py").read_text()))
               if isinstance(n, ast.FunctionDef) and n.name == eintrag[0].__name__), None)
    ruft = fn is not None and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                  and n.func.attr == "lage_erfassen" for n in ast.walk(fn))
    check("Op ruft lage_erfassen", ruft)

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
