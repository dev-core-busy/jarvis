#!/usr/bin/env python3
"""Waechter: Namen zu IP-Adressen (backend/dns_namen.py + Endpunkt in main.py).

Zusagen:
  [1] Name ohne Schlusspunkt; "kein Eintrag" ("") und "nicht abfragbar" (None)
      bleiben verschieden.
  [2] Nur gueltige IP-Adressen werden gefragt, jede einmal, hoechstens MAX_ADRESSEN.
  [3] Gemerkt werden Name und "kein Eintrag", nicht der Fehlschlag.
  [4] Ein stummer DNS-Server haelt nicht laenger auf als _GESAMT_S; was schon
      geantwortet hat, kommt trotzdem an, und kein Auftrag bleibt uebrig.
  [5] Ohne DNS-Konfiguration: "nicht abfragbar" statt Wurf.
  [6] Der Endpunkt ist nur fuer Administratoren (am Syntaxbaum gemessen).

dnspython ist eine Attrappe (Signatur wie 2.9: ``resolve_address(ip, *args, **kwargs)``).
Fuer die Gegenprobe: JARVIS_DNS_NAMEN_PRUEFLING zeigt auf eine Kopie des Moduls.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import os
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRUEFLING = Path(os.environ.get("JARVIS_DNS_NAMEN_PRUEFLING") or ROOT / "backend" / "dns_namen.py")
FAIL = 0


def check(name: str, bed: bool, detail="") -> None:
    global FAIL
    FAIL += not bed
    print(f"  {'OK  ' if bed else 'FAIL'} {name}" + ("" if bed else f"  → {detail}"))


class NXDOMAIN(Exception):
    pass


class NoAnswer(Exception):
    pass


gefragt: list[str] = []
ANTWORT = {"192.0.2.1": ["server.beispiel.de."], "192.0.2.2": NXDOMAIN, "192.0.2.3": NoAnswer,
           "192.0.2.4": TimeoutError, "192.0.2.5": ["b.beispiel.de.", "a.beispiel.de."], "2001:db8::1": ["sechs.beispiel.de."]}
# Vorwaertseintraege (Name, Typ) -> Adressen oder Ausnahme (Mythos P20: FCrDNS)
VORWAERTS = {("server.beispiel.de", "A"): ["192.0.2.1"], ("a.beispiel.de", "A"): ["192.0.2.5"],
             ("b.beispiel.de", "A"): ["198.51.100.1", "192.0.2.5"], ("sechs.beispiel.de", "AAAA"): ["2001:db8:0:0::1"],
             # P20: PTR behauptet einen fremden Namen
             ("bank.beispiel.de", "A"): ["198.51.100.99"], ("weg.beispiel.de", "A"): NXDOMAIN,
             ("langsam.beispiel.de", "A"): TimeoutError, ("halb.beispiel.de", "A"): ["192.0.2.12"],
             ("sechs.beispiel.de", "A"): ["192.0.2.13"]}
ANTWORT.update({"192.0.2.10": ["bank.beispiel.de.", "weg.beispiel.de."], "192.0.2.11": ["langsam.beispiel.de."],
                "192.0.2.12": ["halb.beispiel.de.", "bank.beispiel.de."], "192.0.2.13": ["sechs.beispiel.de."]})
vorwaerts: list = []


class Resolver:
    kaputt = False

    def __init__(self, filename="/etc/resolv.conf", configure=True):
        if Resolver.kaputt:
            raise RuntimeError("keine Nameserver")

    async def resolve_address(self, ipaddr, *args, **kwargs):
        gefragt.append(ipaddr)
        a = ANTWORT.get(ipaddr, NXDOMAIN)
        if a == "stumm":
            await asyncio.sleep(60)
        if isinstance(a, type):
            raise a()
        return [types.SimpleNamespace(target=z) for z in a]

    async def resolve(self, qname, rdtype="A", *args, **kwargs):
        """Wie dnspython 2.x: Antwort iterierbar, je Eintrag ``.address``."""
        vorwaerts.append((str(qname), str(rdtype)))
        a = VORWAERTS.get((str(qname), str(rdtype)), NoAnswer)
        if isinstance(a, type):
            raise a()
        return [types.SimpleNamespace(address=z) for z in a]


dns = types.ModuleType("dns")
dns.resolver = types.ModuleType("dns.resolver")
dns.resolver.NXDOMAIN, dns.resolver.NoAnswer = NXDOMAIN, NoAnswer
dns.asyncresolver = types.ModuleType("dns.asyncresolver")
dns.asyncresolver.Resolver = Resolver
sys.modules.update({"dns": dns, "dns.resolver": dns.resolver, "dns.asyncresolver": dns.asyncresolver})

try:
    spec = importlib.util.spec_from_file_location("dns_namen_pruefling", PRUEFLING)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Modul nicht ladbar: {e}")
    sys.exit(2)


def frage(ips):
    gefragt.clear()
    return asyncio.run(m.namen(ips))


print("[1] Ergebnis je Adresse")
e = frage(list(ANTWORT))
check("Name ohne Schlusspunkt", e.get("192.0.2.1") == "server.beispiel.de", e)
check("mehrere Namen, sortiert", e.get("192.0.2.5") == "a.beispiel.de, b.beispiel.de", e)
check("IPv6", e.get("2001:db8::1") == "sechs.beispiel.de", e)
check("kein Eintrag = leer (NXDOMAIN und NoAnswer)", e.get("192.0.2.2") == "" and e.get("192.0.2.3") == "", e)
check("Zeitablauf = None, nicht leer", "192.0.2.4" in e and e["192.0.2.4"] is None, e)

check("Positivkontrolle: Namen wurden vorwaerts nachgeschlagen",
      ("server.beispiel.de", "A") in vorwaerts and ("sechs.beispiel.de", "AAAA") in vorwaerts, vorwaerts)

print("[1b] Vorwaertsbestaetigung (Mythos P20)")
check("PTR auf fremde Namen (zeigen woanders hin / gibt es nicht) = kein Name",
      e.get("192.0.2.10") == "", e.get("192.0.2.10"))
check("Vorwaertsabfrage scheitert = None (nicht gemerkt)", "192.0.2.11" in e and e["192.0.2.11"] is None, e.get("192.0.2.11"))
check("nur der bestaetigte von zwei Namen", e.get("192.0.2.12") == "halb.beispiel.de", e.get("192.0.2.12"))
check("IPv4 fragt A, nicht AAAA (sechs.beispiel.de zeigt per A auf die Adresse)",
      e.get("192.0.2.13") == "sechs.beispiel.de", e.get("192.0.2.13"))
check("Adresse in anderer Schreibweise gilt (2001:db8:0:0::1)", e.get("2001:db8::1") == "sechs.beispiel.de", e)

print("[3] Merken")
e = frage(list(ANTWORT))
check("nur die Fehlschlaege werden erneut gefragt", gefragt == ["192.0.2.4", "192.0.2.11"], gefragt)
check("Gemerktes kommt an", e.get("192.0.2.1") == "server.beispiel.de" and e.get("192.0.2.2") == "", e)
m._gemerkt.update({ip: (t - m._GUELTIG_S - 1, n) for ip, (t, n) in m._gemerkt.items()})
frage(["192.0.2.1"])
check("Abgelaufenes wird neu gefragt", gefragt == ["192.0.2.1"], gefragt)

print("[2] Eingabe")
m._gemerkt.clear()
e = frage(["192.0.2.1", "192.0.2.1", "server.beispiel.de", "192.0.2.0/24", "", 7, None, {"a": 1}])
check("nur gueltige Adressen, jede einmal", gefragt == ["192.0.2.1"] and list(e) == ["192.0.2.1"], (gefragt, e))
for roh in (None, "192.0.2.1", {"192.0.2.1": 1}, 5):
    check(f"keine Liste ({type(roh).__name__}) -> leer", frage(roh) == {} and not gefragt, gefragt)
viele = [f"198.51.{i // 250}.{i % 250 + 1}" for i in range(m.MAX_ADRESSEN + 50)]
e = frage(viele)
check("gedeckelt auf MAX_ADRESSEN", len(gefragt) == len(e) == m.MAX_ADRESSEN, (len(gefragt), len(e)))

print("[4] Stummer DNS-Server")
m._gemerkt.clear()
m._GESAMT_S = 0.3
ANTWORT["192.0.2.9"] = "stumm"


async def stumm():
    r = await m.namen(["192.0.2.9", "192.0.2.1"])
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return r, len(asyncio.all_tasks()) - 1

t0 = time.monotonic()
try:
    e, uebrig = asyncio.run(asyncio.wait_for(stumm(), 5))
except asyncio.TimeoutError:
    e, uebrig = {}, -1
check("kehrt nach der Gesamtzeit zurueck", time.monotonic() - t0 < 3 and uebrig >= 0, time.monotonic() - t0)
check("die andere Antwort kommt an, die stumme ist None", e.get("192.0.2.1") == "server.beispiel.de" and e.get("192.0.2.9", "x") is None, e)
check("kein Auftrag bleibt uebrig", uebrig == 0, uebrig)

print("[5] Ohne DNS-Konfiguration")
m._gemerkt.clear()
Resolver.kaputt = True
try:
    e = frage(["192.0.2.1"])
except Exception as ex:  # noqa: BLE001
    e = repr(ex)
check("None statt Wurf", e == {"192.0.2.1": None}, e)

print("[6] Endpunkt")
baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
fn = [f for f in baum.body if isinstance(f, ast.AsyncFunctionDef) and any(
    isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant)
    and d.args[0].value == "/api/broker/ausgang/namen" for d in f.decorator_list)]
check("genau eine Route", len(fn) == 1, len(fn))
abh = [ast.unparse(d) for f in fn for d in f.args.defaults]
check("nur fuer Administratoren", abh == ["Depends(require_local_auth)"], abh)

print(f"\n{'GRUEN' if not FAIL else str(FAIL) + ' FAIL'}")
sys.exit(1 if FAIL else 0)
