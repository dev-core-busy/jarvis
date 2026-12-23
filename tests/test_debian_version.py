#!/usr/bin/env python3
"""Waechter: Bereitschaft fuer die naechste Debian-Version (backend/broker/debian_version.py,
Ops in meta.py, Endpunkte in main.py).

Auftrag des Betreibers 2026-12-23: der Wechsel auf Debian 14 soll spaeter ueber die
Einstellungen gehen; bis dahin zeigt die Seite je Punkt, was fehlt, der Knopf ist gesperrt.

Zusagen:
  [1] Laufende und naechste Version kommen vom System, nicht aus dem Code.
  [2] Umgeschrieben werden genau die aktiven Quellen, die am Codenamen haengen.
  [3] Die Quellenpruefung mit ECHTEM apt gegen einen lokalen Webserver: angebotene und
      fehlende Quelle richtig, keine Paketliste geladen, Zugangsdaten nie in der Antwort,
      Wegwerf-Ordner weg, Quelldateien unberuehrt, Netzfehler ist als solcher erkennbar.
  [4] "Erschienen" erst mit Debians eigener Kopfdatei; ein geplantes Datum genuegt nicht.
  [5] Je Punkt: gut, schlecht und NICHT MESSBAR sind drei verschiedene Antworten.
  [6] Gesamtlauf: "unklar" ist nie bereit, der Knopf bleibt ohne gebautes Upgrade gesperrt,
      nur lesende Befehle, zwei Laeufe nicht gleichzeitig.
  [7] Ops und Endpunkte: Admin-Schranke, keine Angabe des Aufrufers erreicht die Pruefung.

Gegenprobe (tests/gegen_debian_version.py): JARVIS_DEBIANVERSION_PRUEFLING,
JARVIS_META_PRUEFLING, JARVIS_MAIN_PRUEFLING.
Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import functools
import http.server
import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
DV = Path(os.environ.get("JARVIS_DEBIANVERSION_PRUEFLING") or ROOT / "backend" / "broker" / "debian_version.py")
META = Path(os.environ.get("JARVIS_META_PRUEFLING") or ROOT / "backend" / "broker" / "meta.py")
MAIN = Path(os.environ.get("JARVIS_MAIN_PRUEFLING") or ROOT / "backend" / "main.py")
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:400]}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


if not shutil.which("apt-get") or not shutil.which("apt-config"):
    abbruch("apt fehlt")

SK = Path(tempfile.mkdtemp(prefix="jarvis-debver-"))
W = SK / "wurzel"
for d in ("etc/apt/sources.list.d", "usr/share/distro-info", "run", "proc", "sys/block/sda", "sys/block/sdb",
          "sys/block/sr0", "sys/block/loop0", "var", "opt"):
    (W / d).mkdir(parents=True)
os.environ.update({"JARVIS_PAKETQUELLE_WURZEL": str(W), "JARVIS_BROKER_CONF": str(SK / "broker.conf"),
                   "JARVIS_BROKER_POLICY": str(SK / "policy.json"), "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl")})


def laden(name, pfad):
    sp = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


import backend.broker  # noqa: E402
from backend.broker import paketquelle as pq  # noqa: E402
dv = laden("backend.broker.debian_version", DV)
backend.broker.debian_version = dv
if pq.W != str(W):
    abbruch("Sandkasten nicht aktiv – die Messung liefe gegen das echte System")

CSV = ("version,codename,series,created,release,eol,eol-lts,eol-elts\n"
       "12,Bookworm,bookworm,2021-08-14,2023-06-10,2026-06-10,2028-06-30,2033-06-30\n"
       "13,Trixie,trixie,2023-06-10,2025-08-09,2028-08-09,2030-06-30,2035-06-30\n"
       "14,Forky,forky,2025-08-09\n15,Duke,duke,2027-08-01\n,Sid,sid,1993-08-16\n")


def schreibe(rel, text):
    (W / rel).write_text(text, encoding="utf-8")


def grundlage(version="13", codename="trixie", tabelle=CSV):
    schreibe("etc/os-release", f'PRETTY_NAME="Debian"\nVERSION_ID="{version}"\nVERSION_CODENAME={codename}\n')
    schreibe("etc/debian_version", "13.8\n")
    schreibe("usr/share/distro-info/debian.csv", tabelle)


print("[1] Versionen")
grundlage()
v = dv.versionen()
check("laufende Version samt Ende der Updates", (v["haupt"], v["codename"], v["version"], v["bis"], v["bis_lts"])
      == (13, "trixie", "13.8", "2028-08-09", "2030-06-30"), v)
check("naechste Version aus der Tabelle, ohne Datum", v["naechste"] == {"haupt": 14, "codename": "forky", "datum": ""}, v["naechste"])
grundlage("14", "forky")
v = dv.versionen()
check("nach dem Wechsel ist es die uebernaechste", (v["naechste"] or {}).get("codename") == "duke", v["naechste"])
grundlage(tabelle="version,codename,series,created,release,eol\n13,Trixie,trixie,x,y,z\n")
check("naechste nicht in der Tabelle: unbekannt", dv.versionen()["naechste"] is None)
grundlage(version="")
check("unlesbare Version wirft nicht", dv.versionen()["naechste"] is None)
grundlage(tabelle=CSV.replace("14,Forky,forky", "14,Forky,for/../ky"))
check("Codename mit fremden Zeichen wird nicht benutzt", dv.versionen()["naechste"] is None)
grundlage()

print("[2] Quellen umschreiben")
LISTE = ("# deb http://a.beispiel.de/debian trixie main\n"
         "deb [arch=amd64 signed-by=/x/trixie.gpg] http://a.beispiel.de/debian trixie main contrib\n"
         "deb-src http://a.beispiel.de/debian trixie main\n"
         "deb http://b.beispiel.de/debian-security trixie-security main\n"
         "deb http://c.beispiel.de/deb stable main\n"
         "deb http://d.beispiel.de/deb trixiefoo main\n")
text, paare = dv.umschreiben("/etc/apt/sources.list", LISTE, "trixie", "forky")
check("Liste: genau die zwei gebundenen aktiven Zeilen", [p["ziel"] for p in paare] == ["forky", "forky-security"], paare)
check("Liste: Optionen und Bereiche bleiben, nur die Suite wechselt",
      text.splitlines()[:1] == ["deb [arch=amd64 signed-by=/x/trixie.gpg] http://a.beispiel.de/debian forky main contrib"], text)
check("Liste: weder Kommentar noch Quelltext noch fremde Suite", len(text.splitlines()) == 2, text)
QUELLE = ("Types: deb deb-src\nURIs: http://a.beispiel.de/debian\n http://a2.beispiel.de/debian\nSuites: trixie\n trixie-updates stable\n"
          "Components: main\n# Suites: trixie-kommentar\nSigned-By:\n -----BEGIN PGP PUBLIC KEY BLOCK-----\n .\n trixie\n -----END PGP PUBLIC KEY BLOCK-----\n"
          "\nTypes: deb\nURIs: http://aus.beispiel.de/debian\nSuites: trixie\nComponents: main\nEnabled: no\n"
          "\nTypes: deb-src\nURIs: http://src.beispiel.de/debian\nSuites: trixie\nComponents: main\n")
text, paare = dv.umschreiben("/etc/apt/sources.list.d/a.sources", QUELLE, "trixie", "forky")
check("deb822: jede Adresse mal jede gebundene Suite, Fortsetzungszeilen zaehlen",
      sorted((p["uri"], p["ziel"]) for p in paare) == sorted((u, z) for u in ("http://a.beispiel.de/debian", "http://a2.beispiel.de/debian")
                                                           for z in ("forky", "forky-updates")), paare)
check("deb822: abgeschaltete und reine Quelltext-Abschnitte fehlen", "aus.beispiel" not in text and "src.beispiel" not in text, text)
check("deb822: eingebetteter Schluessel unveraendert", "\n trixie\n -----END PGP" in text, text)
check("leerer Codename schreibt nichts um", dv.umschreiben("/etc/apt/sources.list", LISTE, "", "forky") == ("", []))

print("[3] Quellenpruefung mit echtem apt")
WEB = SK / "web"


def kopfdatei(pfad, suite, codename, version=""):
    d = WEB / pfad
    d.mkdir(parents=True, exist_ok=True)
    (d / "Release").write_text(f"Origin: Debian\nLabel: Debian\nSuite: {suite}\n" + (f"Version: {version}\n" if version else "")
                               + f"Codename: {codename}\nDate: {time.strftime('%a, %d %b %Y %H:%M:%S UTC', time.gmtime(time.time() - 3600))}\n"
                               "Architectures: amd64\nComponents: main\nSHA256:\n"
                               f" {'0' * 64} 5 main/binary-amd64/Packages\n", encoding="utf-8")


kopfdatei("alt_neu~x/dists/forky", "testing", "forky")
kopfdatei("alt_neu~x/dists/forky-security", "testing-security", "forky-security")
GEHOLT = []


class Server(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        GEHOLT.append(self.path)
        super().do_GET()


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Server, directory=str(WEB)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["no_proxy"] = "127.0.0.1"
PORT = srv.server_address[1]
with socket.socket() as s_:
    s_.bind(("127.0.0.1", 0))
    TOT = s_.getsockname()[1]
schreibe("etc/apt/sources.list", f"deb [trusted=yes] http://nutzer:geheimwort@127.0.0.1:{PORT}/alt_neu~x trixie main\n"
                                 f"deb [trusted=yes] http://127.0.0.1:{PORT}/alt_neu~x/ trixie-security main\n")
schreibe("etc/apt/sources.list.d/nur-alt.sources", f"Types: deb\nURIs: http://127.0.0.1:{PORT}/nuralt\nSuites: trixie\nComponents: main\nTrusted: yes\n")
vorher = {p: p.read_bytes() for p in (W / "etc/apt").rglob("*") if p.is_file()}
pr = dv.quellen_probe("trixie", "forky")
nach = {(q["adresse"].rstrip("/").rsplit("/", 1)[-1], q["ziel"]): q for q in pr["quellen"]}
if len(nach) != 3 or not GEHOLT:
    abbruch(f"apt hat den lokalen Webserver nicht benutzt: {pr} {GEHOLT[:3]}")
check("angebotene Quelle erkannt (Sonderzeichen im Pfad, Zugang in der Adresse)", nach[("alt_neu~x", "forky")]["ok"], pr)
check("angebotene Sicherheitsquelle erkannt", nach[("alt_neu~x", "forky-security")]["ok"], pr)
check("fehlende Quelle erkannt, kein Netzfehler", not nach[("nuralt", "forky")]["ok"] and not pr["netzfehler"], pr)
check("Kopfdatei gelesen", (nach[("alt_neu~x", "forky")].get("codename"), nach[("alt_neu~x", "forky")].get("suite_kopf")) == ("forky", "testing"), pr)
check("nur Kopfdateien geholt, keine Paketliste", not [p for p in GEHOLT if "Packages" in p or "Translation" in p], GEHOLT)
check("Zugangsdaten nirgends in der Antwort", "geheimwort" not in repr(pr), pr)
check("Wegwerf-Ordner weg", not list((W / "run").iterdir()))
check("Quelldateien unberuehrt", vorher == {p: p.read_bytes() for p in (W / "etc/apt").rglob("*") if p.is_file()})
check("Punkt Quellen: offen, nennt genau die fehlende", (lambda p: p["stand"] == "offen" and len(p["liste"]) == 1 and "nuralt" in p["liste"][0]
      and p["werte"] == {"anzahl": 3, "fehlen": 1})(dv._p_quellen(pr)), dv._p_quellen(pr))
schreibe("etc/apt/sources.list.d/nur-alt.sources", f"Types: deb\nURIs: http://127.0.0.1:{TOT}/tot\nSuites: trixie\nComponents: main\nTrusted: yes\n")
pr = dv.quellen_probe("trixie", "forky")
check("nicht erreichbar: Netzfehler, Punkt ist unklar statt offen", pr["netzfehler"] and dv._p_quellen(pr)["stand"] == "unklar", pr)
(W / "etc/apt/sources.list.d/nur-alt.sources").unlink()
pr = dv.quellen_probe("trixie", "forky")
check("alle Quellen bieten sie an: ok", dv._p_quellen(pr)["stand"] == "ok", pr)
check("gar keine gebundene Quelle: unklar, nie ok", dv._p_quellen({"quellen": [], "netzfehler": False})["stand"] == "unklar")
srv.shutdown()

print("[4] Erschienen?")


def ers(kopf, datum="", netz=False, heute=date(2027, 9, 1)):
    q = [dict({"ok": True, "origin": "Debian", "codename": "forky"}, **k) for k in kopf]
    return dv.erschienen({"haupt": 14, "codename": "forky", "datum": datum}, {"quellen": q, "netzfehler": netz}, heute)["stand"]


check("Suite testing: noch nicht", ers([{"suite_kopf": "testing"}]) == "offen")
check("Version 14.0 in der Kopfdatei: ja", ers([{"suite_kopf": "stable", "version": "14.0"}]) == "ok")
check("Suite testing schlaegt ein vergangenes Datum (verschobener Termin)", ers([{"suite_kopf": "testing"}], "2027-08-01") == "offen")
check("Version einer fremden Quelle zaehlt nicht", ers([{"origin": "Fremd", "version": "14.0"}]) == "offen")
check("Version 140 ist nicht 14", ers([{"suite_kopf": "stable", "version": "140.1"}]) == "offen")
check("eigener Spiegel ohne Angabe: Datum entscheidet", (ers([{"suite_kopf": "forky"}], "2027-08-01"), ers([{"suite_kopf": "forky"}], "2027-12-01"))
      == ("ok", "offen"))
check("Netz weg und kein Datum: nicht messbar", ers([], netz=True) == "unklar")
check("Quelle ohne naechste Version, kein Datum: noch nicht", ers([]) == "offen")
check("unlesbares Datum zaehlt nicht", ers([], "demnaechst") == "offen")

print("[5] Punkte")
ANTWORT, BEFEHLE = {}, []


def lauf(befehl, timeout=60, eingabe=None, umgebung=None):
    BEFEHLE.append(list(befehl))
    rc, aus = ANTWORT.get(Path(befehl[0]).name, (127, ""))
    return subprocess.CompletedProcess(befehl, rc, aus, "")


echt_lauf, pq._lauf = pq._lauf, lauf


def st(p):
    return p["stand"]


from backend import cve_apt, paket_updates  # noqa: E402
PLAN = [{"pakete": [], "entfernt": [], "zurueckgehalten": []}, ""]
ALTER = [time.time()]
paket_updates._plan = lambda: tuple(PLAN)
cve_apt.index_alter = lambda: ALTER[0]
check("Updates: keine offen", st(dv._p_updates()) == "ok")
PLAN[0] = {"pakete": [{"name": "x"}], "entfernt": [], "zurueckgehalten": ["y"]}
check("Updates: offene und zurueckgehaltene zaehlen", dv._p_updates()["werte"] == {"anzahl": 2} and st(dv._p_updates()) == "offen", dv._p_updates())
PLAN[0] = {"pakete": [], "entfernt": [], "zurueckgehalten": []}
ALTER[0] = time.time() - 30 * 86400
check("Updates: null offene bei alter Paketliste ist nicht messbar", st(dv._p_updates()) == "unklar")
ALTER[0] = time.time()
PLAN[1] = "kaputt"
check("Updates: Trockenlauf gescheitert ist nicht messbar", st(dv._p_updates()) == "unklar")
PLAN[1] = ""

ANTWORT.update({"dpkg": (0, ""), "apt-mark": (0, "")})
check("Paketverwaltung in Ordnung", st(dv._p_paketzustand()) == "ok")
ANTWORT["apt-mark"] = (0, "gehalten1\n")
check("zurueckgehaltenes Paket: offen und genannt", st(dv._p_paketzustand()) == "offen" and dv._p_paketzustand()["liste"] == ["gehalten1"])
ANTWORT.update({"dpkg": (0, "The following packages are only half configured\n"), "apt-mark": (0, "")})
check("halbe Installation: offen", st(dv._p_paketzustand()) == "offen")
ANTWORT.update({"dpkg": (0, ""), "apt-mark": (100, "")})
check("Abfrage gescheitert: nicht messbar", st(dv._p_paketzustand()) == "unklar")
ANTWORT["apt-mark"] = (0, "")

echt_usage = shutil.disk_usage
FREI = [100]
dv.shutil = types.SimpleNamespace(**{n: getattr(shutil, n) for n in ("rmtree", "chown")},
                                  disk_usage=lambda p: types.SimpleNamespace(free=FREI[0] * 1024 ** 3))
ANTWORT["dpkg-query"] = (0, "4194304\n4194304\n")      # 8 GB installiert
bedarf = 4 + dv.RESERVE_GB
check("Platz genug", dv._p_platz() == {"id": "platz", "stand": "ok", "werte": {"ort": "/", "frei": 100, "bedarf": bedarf}, "liste": []}, dv._p_platz())
FREI[0] = bedarf
check("Platz genau ausreichend", st(dv._p_platz()) == "ok")
FREI[0] = bedarf - 1
check("ein GB zu wenig: offen", st(dv._p_platz()) == "offen")
ANTWORT["dpkg-query"] = (1, "")
check("installierte Groesse unbekannt: nicht messbar", st(dv._p_platz()) == "unklar")
ANTWORT["dpkg-query"] = (0, "4194304\n4194304\n")
FREI[0] = 100

ANTWORT["apt"] = (0, "Listing...\nlinux-image-6.12.73+deb13-amd64/now 6.12.73-1 amd64 [installed,local]\n")
check("nur alte Kernel: ok", st(dv._p_fremdpakete()) == "ok", dv._p_fremdpakete())
ANTWORT["apt"] = (0, ANTWORT["apt"][1] + "waechter/now 26.3 amd64 [installed,local]\nsicherung/stable,now 6.3 amd64 [installed]\n")
check("fremde Programme: Hinweis mit Namen und Fassung", dv._p_fremdpakete()["liste"] == ["waechter 26.3", "sicherung 6.3"]
      and st(dv._p_fremdpakete()) == "hinweis", dv._p_fremdpakete())
ANTWORT["apt"] = (100, "")
check("Liste nicht lesbar: nicht messbar", st(dv._p_fremdpakete()) == "unklar")
ANTWORT["apt"] = (0, "Listing...\n")

check("der echte Lock-Erzeuger nennt seine Python-Fassung", bool(re.search(r'^PYTHON = "\d+\.\d+"', (ROOT / "deploy/lock_erneuern.py").read_text(), re.M)))
check("der Ort dieses Skripts stimmt im Modul", 'parents[2] / "deploy" / "lock_erneuern.py"' in DV.read_text(encoding="utf-8"))
dv.LOCK_SKRIPT = SK / "lock.py"
dv.LOCK_SKRIPT.write_text('PYTHON = "3.13"\n')
check("Python-Pakete fuer die alte Fassung: offen", dv._p_python(14)["werte"] == {"ist": "3.13", "ziel": "3.14"} and st(dv._p_python(14)) == "offen")
check("Python der naechsten Version unbekannt: nicht messbar", st(dv._p_python(15)) == "unklar")
dv.LOCK_SKRIPT.write_text('PYTHON = "3.14"\n')
check("Python-Pakete passend: ok", st(dv._p_python(14)) == "ok")

schreibe("proc/cpuinfo", "processor : 0\nflags\t\t: fpu ssse3 sse4_1 sse4_2 popcnt cx16 lahf_lm\n")
check("Prozessor vollstaendig", st(dv._p_cpu()) == "ok")
schreibe("proc/cpuinfo", "processor : 0\nflags\t\t: fpu ssse3 cx16 lahf_lm sse4_1x\n")
check("fehlende Merkmale: Hinweis, einzeln genannt", dv._p_cpu()["liste"] == ["popcnt", "sse4_1", "sse4_2"] and st(dv._p_cpu()) == "hinweis", dv._p_cpu())
schreibe("proc/cpuinfo", "processor : 0\nFeatures : asimd\n")
check("andere Bauart: Punkt entfaellt", dv._p_cpu() is None)
check("Snapshot: Festplatten gezaehlt (nicht CD, nicht loop), nie ok", dv._p_snapshot()["werte"] == {"platten": 2} and st(dv._p_snapshot()) == "hinweis",
      dv._p_snapshot())

print("[6] Gesamtlauf")
schreibe("proc/cpuinfo", "flags : ssse3 sse4_1 sse4_2 popcnt cx16 lahf_lm\n")
gut = {"quellen": [{"adresse": "http://a", "suite": "trixie", "ziel": "forky", "ok": True, "origin": "Debian", "codename": "forky",
                    "suite_kopf": "stable", "version": "14.0"}], "netzfehler": False, "fehler": []}
PROBE = [gut]
probe_echt, dv.quellen_probe = dv.quellen_probe, lambda alt, neu: PROBE[0]
check("vor der ersten Pruefung: kein Ergebnis, Knopf gesperrt", dv.status()["letzte"] is None and dv.status()["upgrade"]["frei"] is False)


def pruefe():
    try:
        return dv.pruefen()
    except Exception as x:  # noqa: BLE001 – ein Wurf soll als FAIL sichtbar sein, nicht als Abbruch
        return {"ok": False, "code": repr(x), "letzte": {"punkte": [], "bereit": None}, "upgrade": {}}


def neu():
    dv._letzte = None
    return pruefe()


def punkt(erg, kennung):
    return {p["id"]: p["stand"] for p in erg["letzte"]["punkte"]}.get(kennung)


e = neu()
check("heute: Jarvis nicht erprobt, also nicht bereit", punkt(e, "jarvis") == "offen" and e["letzte"]["bereit"] is False)
dv.ERPROBT = frozenset({14})
e = neu()
check("alles erfuellt: bereit – Hinweise halten nicht auf", e["letzte"]["bereit"] is True and punkt(e, "snapshot") == "hinweis", e["letzte"])
check("bereit, aber das Upgrade ist nicht gebaut: Knopf bleibt gesperrt", e["upgrade"] == {"frei": False, "gebaut": False, "bereit": True}, e["upgrade"])
dv.UPGRADE_GEBAUT = True
check("erst gebaut UND bereit gibt den Knopf frei", dv.status()["upgrade"]["frei"] is True)
schreibe("run/reboot-required", "")
e = neu()
check("ausstehender Neustart: offen, Knopf wieder zu", punkt(e, "neustart") == "offen" and e["upgrade"]["frei"] is False, e["upgrade"])
(W / "run/reboot-required").unlink()
ANTWORT["apt-mark"] = (100, "")
e = neu()
check("ein nicht messbarer Punkt: nicht bereit", punkt(e, "paketzustand") == "unklar" and e["letzte"]["bereit"] is False)
ANTWORT["apt-mark"] = (0, "")
echt_platz, dv._p_platz = dv._p_platz, lambda: 1 / 0
e = neu()
check("ein Punkt, der wirft, ist nicht messbar und nimmt die anderen nicht mit", punkt(e, "platz") == "unklar" and punkt(e, "updates") == "ok"
      and e["letzte"]["bereit"] is False)
dv._p_platz = echt_platz
dv.quellen_probe = lambda alt, neu: 1 / 0
e = neu()
check("Quellenpruefung wirft: Quellen und Erscheinen nicht messbar", (punkt(e, "quellen"), punkt(e, "erschienen")) == ("unklar", "unklar"), e["letzte"])
dv.quellen_probe = lambda alt, neu: PROBE[0]
dv.UPGRADE_GEBAUT = False
e = neu()
zahl = len(BEFEHLE)
pruefe()
check("sofort noch einmal: das eben gemessene Ergebnis, keine neue Messung", len(BEFEHLE) == zahl)
dv._letzte = None
dv._sperre.acquire()
e = pruefe()
check("zweiter Lauf gleichzeitig: abgewiesen, nichts gemessen", e.get("ok") is False and e.get("code") == "laeuft" and len(BEFEHLE) == zahl, e)
check("Status meldet den laufenden Vorgang", dv.status()["laeuft"] is True)
if dv._sperre.locked():
    dv._sperre.release()
check("nach dem Lauf ist die Sperre frei", neu()["ok"] is True and dv.status()["laeuft"] is False)
grundlage(tabelle="version,codename,series\n")
dv._letzte = None
e = pruefe()
check("naechste Version unbekannt: eigener Grund", e.get("ok") is False and e.get("code") == "unbekannt", e)
check("auch danach ist die Sperre frei", not dv._sperre.locked())
grundlage()

pq._lauf, dv.quellen_probe = lauf, probe_echt
ANTWORT.update({"apt-config": (0, 'Acquire::IndexTargets::deb::DEP-11 "";\n'), "apt-get": (0, "")})
BEFEHLE.clear()
neu()
LESEND = (("dpkg", "--audit"), ("apt-mark", "showhold"), ("dpkg-query", "-W"), ("apt", "list"), ("apt-config", "dump"))
fremd = [b for b in BEFEHLE if tuple(b[:2]) not in LESEND and b[:2] != ["apt-get", "update"]]
upd = [b for b in BEFEHLE if b[:2] == ["apt-get", "update"]]
check("Positivkontrolle: alle sechs Befehle liefen", len({tuple(b[:2]) for b in BEFEHLE}) == 6, BEFEHLE)
check("nur lesende Befehle", not fremd, fremd)
umgelenkt = [k for k in ("Dir::Etc::SourceParts", "Dir::State::Lists", "Dir::Cache")
             if not all(any(a.startswith(f"{k}={W}/run/jarvis-debian-") for a in b) for b in upd)]
check("apt-get update nur im Wegwerf-Ordner, die Paketlisten des Systems bleiben", upd and not umgelenkt
      and all("Dir::Etc::SourceList=/dev/null" in b for b in upd), umgelenkt)
check("jede Listenart wird abgeschaltet, auch zusaetzliche", all("Acquire::IndexTargets::deb::%s::DefaultEnabled=false" % a in upd[0]
      for a in ("Packages", "Translations", "DEP-11")) if upd else False)
quelltext = ast.parse(DV.read_text(encoding="utf-8"))
aufrufe = {k.func.attr if isinstance(k.func, ast.Attribute) else getattr(k.func, "id", "") for k in ast.walk(quelltext) if isinstance(k, ast.Call)}
check("kein zweiter Weg, einen Befehl zu starten", not aufrufe & {"Popen", "system", "check_output", "check_call", "execv", "call"}
      and "subprocess" not in {a.name for k in ast.walk(quelltext) if isinstance(k, ast.Import) for a in k.names}, aufrufe)

print("[7] Ops und Endpunkte")
meta = laden("backend.broker.meta", META)
buch = []
meta.policy.audit = lambda by, op, key, *a, **k: buch.append((by, op, a, k))
bekommen = []
dv.status = lambda *a, **k: bekommen.append((a, k)) or {"ok": True, "x": 1}
dv.pruefen = lambda *a, **k: bekommen.append((a, k)) or {"ok": True, "x": 2}
boese = {"by": "admin", "url": "http://boese.beispiel.de", "codename": "x", "quellen": ["y"]}
check("Status-Op antwortet", (meta.behandeln("broker.debian_status", dict(boese)) or {}).get("x") == 1)
check("Pruef-Op antwortet ohne Code", (meta.behandeln("broker.debian_pruefen", dict(boese)) or {}).get("x") == 2)
check("keine Angabe des Aufrufers erreicht das Modul", bekommen == [((), {}), ((), {})], bekommen)
check("Pruefung steht im Audit, Statusabfrage nicht", [(b[0], b[1]) for b in buch] == [("admin", "broker.debian_pruefen")], buch)
check("ein Upgrade gibt es als Op nicht", meta.behandeln("broker.debian_upgrade", dict(boese)) is None)

baum = ast.parse(MAIN.read_text(encoding="utf-8"))
fn = {k.name: k for k in baum.body if isinstance(k, ast.AsyncFunctionDef) and k.name in ("broker_debian_status", "broker_debian_pruefen")}
if len(fn) != 2:
    abbruch(f"Endpunkte fehlen in main.py: {sorted(fn)}")
WEGE = {"broker_debian_status": ("get", "/api/broker/debian/status"), "broker_debian_pruefen": ("post", "/api/broker/debian/pruefen")}
for n, k in fn.items():
    dep = [d.args[0].id for d in k.args.defaults if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Name)]
    check(f"{n}: nur fuer Admins", dep == ["require_local_auth"], dep)
    weg = [(d.func.attr, d.args[0].value) for d in k.decorator_list if isinstance(d, ast.Call)]
    check(f"{n}: Weg", weg == [WEGE[n]], weg)


class Antwort:
    def __init__(self, inhalt, status_code=200, headers=None):
        self.inhalt, self.status, self.headers = inhalt, status_code, headers or {}


def endpunkt(name, antwort):
    import backend
    ruf = []
    bc = types.ModuleType("backend.broker_client")

    async def call(o, args=None, *, user="", timeout=0, stream_cb=None):
        ruf.append((o, args, user))
        return dict(antwort)
    bc.call = call
    sys.modules["backend.broker_client"] = bc
    backend.broker_client = bc
    k = fn[name]
    k.decorator_list = []
    k.args = ast.arguments(posonlyargs=[], args=[ast.arg("request"), ast.arg("user")], kwonlyargs=[], kw_defaults=[], defaults=[])
    ns = {"JSONResponse": Antwort}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[k], type_ignores=[])), "main", "exec"), ns)
    return asyncio.run(ns[name](None, "admin")), ruf


a, r = endpunkt("broker_debian_status", {"ok": True, "type": "ergebnis", "haupt": 13})
check("Status: durchgereicht, no-store", a.status == 200 and a.inhalt == {"ok": True, "haupt": 13} and a.headers.get("Cache-Control") == "no-store", a.inhalt)
check("Status: Op und Benutzer, sonst nichts", r == [("broker.debian_status", {}, "admin")], r)
a, r = endpunkt("broker_debian_pruefen", {"ok": True, "haupt": 13})
check("Pruefen: Op und Benutzer, sonst nichts", a.status == 200 and r == [("broker.debian_pruefen", {}, "admin")], r)
a, _ = endpunkt("broker_debian_pruefen", {"ok": False, "code": "laeuft", "meldung": "x"})
check("Pruefen laeuft schon: 409 mit Kennung", a.status == 409 and a.inhalt.get("code") == "laeuft", a.inhalt)
a, _ = endpunkt("broker_debian_pruefen", {"ok": False, "error": "unbekannte Op"})
check("alter Broker: 502 mit Grund", a.status == 502 and a.inhalt.get("error") == "unbekannte Op", a.inhalt)
a, _ = endpunkt("broker_debian_status", {"ok": False, "error": "weg"})
check("Broker weg: 502", a.status == 502)

shutil.rmtree(SK, ignore_errors=True)
print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
