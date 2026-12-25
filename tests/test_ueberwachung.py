#!/usr/bin/env python3
"""Waechter fuer die Serverueberwachung (Haertung B13, backend/ueberwachung.py).

Gemessen wird die AUSWERTUNG an Eingaben in der Form, die ``sammeln`` aus dem
System liest – die sshd- und Kernel-Zeilen sind am 2026-11-20 auf ECHT und
DEV gemessene Formate (Adressen durch Dokumentationsnetze ersetzt). Dazu:
Meldelogik (nur bei Aenderung), Lesen fuer die Oberflaeche (veraltet =
Warnung), atomares Schreiben, Zertifikatsablauf ueber ein echtes openssl,
die Units im Haertungsskript und die Schranke am Endpunkt.

JARVIS_UEBERW_PRUEFLING / JARVIS_HAERTUNG_PRUEFLING / JARVIS_MAIN_PRUEFLING
lenken auf Kopien (Gegenprobe tests/gegen_ueberwachung.py).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = Path(os.environ.get("JARVIS_UEBERW_PRUEFLING", ROOT / "backend" / "ueberwachung.py"))
SKRIPT = Path(os.environ.get("JARVIS_HAERTUNG_PRUEFLING", ROOT / "deploy" / "security" / "system_haertung.sh"))
MAIN = Path(os.environ.get("JARVIS_MAIN_PRUEFLING", ROOT / "backend" / "main.py"))

OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  \033[32m✓\033[0m " + text)
    else:
        FAIL += 1
        print("  \033[31m✗\033[0m " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
    sys.exit(2)


for f in (MOD, SKRIPT, MAIN):
    if not f.is_file():
        abbruch("%s fehlt" % f)

spec = importlib.util.spec_from_file_location("ueberwachung_pruefling", MOD)
ue = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(ue)
except Exception as e:      # noqa: BLE001 – ein kaputter Pruefling ist "konnte nicht laufen"
    abbruch("Modul nicht ladbar: %s" % e)
for name in ("auswerten", "ssh_fehlversuche", "nft_zeilen", "lesen", "schreiben", "konf_laden"):
    if not callable(getattr(ue, name, None)):
        abbruch("Funktion %s fehlt" % name)

KONF = dict(ue.VORGABE)
JETZT = 1_800_000_000.0
# Systemstart der Proben: fest einen Tag VOR JETZT – ohne Angabe nimmt lesen() den
# echten Start, und der laege irgendwann nach JETZT (feste Zeit = Zeitbombe).
START = JETZT - 86400


def eingabe(**kw):
    e = {"dienste": {}, "fehlgeschlagen": [], "platz": {},
         "zert_ablauf": JETZT + 400 * 86400, "zert_fehler": "",
         "ssh": [], "kern": [], "cursor": {"ssh": "c1", "kern": "k1"},
         "uid_dienst": 1001, "uid_sandbox": [996, 997]}
    e.update(kw)
    return e


def j(*msgs, t=JETZT - 60):
    return [{"zeit": t + i, "msg": m} for i, m in enumerate(msgs)]


def ids(zustand):
    return {b["id"]: b["stufe"] for b in zustand["befunde"]}


# ── 0. Positivkontrolle und Bauform ──────────────────────────────────────────
print("[0] Bauform")
baum = ast.parse(MOD.read_text(encoding="utf-8"))
importe = set()
for n in ast.walk(baum):
    if isinstance(n, ast.Import):
        importe |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module:
        importe.add(n.module.split(".")[0])
# Einzige Ausnahme: das Mailmodul daneben (backend/mail_meldung.py) – es muss
# dann SELBST nur die Standardbibliothek benutzen, sonst waere die Ausnahme ein Loch.
NACHBAR = {"backend", "mail_meldung", "probe_vermerk", "aide_abgleich"}
fremd = importe - set(sys.stdlib_module_names) - {"__future__"} - NACHBAR
# Neben dem Pruefling – in der Gegenprobe ist das eine Kopie OHNE Nachbarn; dann
# das Repo-Modul (bis 2026-11-25 brach dort der Basislauf mit FileNotFoundError ab).
_MM = MOD.parent / "mail_meldung.py"
if not _MM.is_file():
    _MM = ROOT / "backend" / "mail_meldung.py"
_mm = ast.parse(_MM.read_text(encoding="utf-8"))
_mm_importe = set()
for n in ast.walk(_mm):
    if isinstance(n, ast.Import):
        _mm_importe |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module:
        _mm_importe.add(n.module.split(".")[0])
fremd |= {"mail_meldung:" + m for m in _mm_importe - set(sys.stdlib_module_names) - {"__future__"}}
_PV = MOD.parent / "probe_vermerk.py"
if not _PV.is_file():
    _PV = ROOT / "backend" / "probe_vermerk.py"
_pv_importe = set()
for n in ast.walk(ast.parse(_PV.read_text(encoding="utf-8"))):
    if isinstance(n, ast.Import):
        _pv_importe |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module:
        _pv_importe.add(n.module.split(".")[0])
# herkunft: Nachbar in der Broker-Kopie, nur im try fuer den Urheber
fremd |= {"probe_vermerk:" + m for m in _pv_importe - set(sys.stdlib_module_names) - {"__future__", "herkunft"}}
# aide_abgleich (Lesart des Schalters AIDE_PRUEFUNG, seit 2026-12-20) liegt
# ebenfalls in der Broker-Kopie und muss selbst nur die Standardbibliothek benutzen.
_AA = MOD.parent / "aide_abgleich.py"
if not _AA.is_file():
    _AA = ROOT / "backend" / "aide_abgleich.py"
_aa_importe = set()
# Nur die MODULEBENE: aide_aktiv laedt das Modul und ruft aktiv_aus (reine
# Standardbibliothek); Importe in anderen Funktionen laufen dabei nie.
_aa_baum = ast.parse(_AA.read_text(encoding="utf-8"))
_aa_oben = [k for k in _aa_baum.body if not isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
_aa_akt = [k for k in _aa_baum.body if isinstance(k, ast.FunctionDef) and k.name == "aktiv_aus"]
pruefe(len(_aa_akt) == 1, "aide_abgleich.aktiv_aus existiert genau einmal")
for n in (x for k in _aa_oben + _aa_akt for x in ast.walk(k)):
    if isinstance(n, ast.Import):
        _aa_importe |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
        _aa_importe.add(n.module.split(".")[0])
fremd |= {"aide_abgleich:" + m for m in _aa_importe - set(sys.stdlib_module_names) - {"__future__", "backend"}}
pruefe(not fremd, "nur Standardbibliothek (laeuft als root mit System-Python aus der Broker-Kopie)%s"
       % (" – fremd: %s" % sorted(fremd) if fremd else ""))
leer, _ = ue.auswerten(eingabe(), {}, KONF, JETZT)
pruefe(leer["stufe"] == "ok" and leer["befunde"] == [],
       "Positivkontrolle: ruhiges System ergibt Stufe ok ohne Befund")

# ── 1. SSH je Verbindung ─────────────────────────────────────────────────────
print("[1] SSH-Fehlversuche je Verbindung")
f = ue.ssh_fehlversuche
pruefe(len(f(j("Failed publickey for admin from 192.0.2.7 port 50000 ssh2: RSA SHA256:x",
               "Accepted publickey for admin from 192.0.2.7 port 50000 ssh2: ED25519 SHA256:y"))) == 0,
       "Schluessel durchprobiert, dann angemeldet: KEIN Fehlversuch")
pruefe(len(f(j("Failed publickey for admin from 192.0.2.7 port 50002 ssh2: RSA SHA256:x"))) == 0,
       "nur 'Failed publickey', Abschluss steht erst im naechsten Lauf: noch KEIN Fehlversuch")
pruefe(len(f(j("Failed password for admin from 192.0.2.7 port 50003 ssh2",
               "Accepted publickey for admin from 192.0.2.7 port 50003 ssh2: ED25519 SHA256:y"))) == 0,
       "Kennwort falsch, dann mit Schluessel angemeldet (eine Verbindung): KEIN Fehlversuch")
pruefe(len(f(j("Failed publickey for admin from 192.0.2.7 port 50001 ssh2: RSA SHA256:x",
               "Failed publickey for admin from 192.0.2.7 port 50001 ssh2: RSA SHA256:z",
               "Connection closed by authenticating user admin 192.0.2.7 port 50001 [preauth]"))) == 1,
       "kein passender Schluessel, Client gibt auf: genau EIN Fehlversuch")
r = f(j("Invalid user gast from 198.51.100.4 port 4711",
        "Connection reset by invalid user gast 198.51.100.4 port 4711 [preauth]"))
pruefe(len(r) == 1 and r[0]["user"] == "gast" and r[0]["ip"] == "198.51.100.4",
       "unbekannter Benutzer (zwei Zeilen) = ein Fehlversuch, Benutzer und Adresse erkannt")
pruefe(len(f(j("Invalid user a from 198.51.100.4 port 1", "Invalid user b from 198.51.100.4 port 2"))) == 2,
       "zwei Verbindungen = zwei Fehlversuche")
pruefe(len(f(j("Connection closed by 198.51.100.9 port 22222 [preauth]",
               "Received disconnect from 198.51.100.9 port 22223:11: Bye [preauth]"))) == 0,
       "Verbindung ohne Anmeldeversuch (Portscan) zaehlt nicht")
pruefe(len(f(j("User root from 198.51.100.5 not allowed because not listed in AllowUsers"))) == 1,
       "AllowUsers-Ablehnung (Zeile ohne Port) zaehlt")
pruefe(len(f(j("error: maximum authentication attempts exceeded for root from 198.51.100.6 port 9 ssh2 [preauth]"))) == 1,
       "maximale Versuche ueberschritten zaehlt")
pruefe(len(f(j("Failed password for invalid user x from 2001:db8::5 port 7 ssh2"))) == 1,
       "IPv6-Quelle wird erkannt")

# ── 2. Firewall-Zeilen ───────────────────────────────────────────────────────
print("[2] Verworfene Pakete")
OUT = ("nft-out-drop: IN= OUT=ens192 SRC=192.0.2.10 DST=203.0.113.5 LEN=60 TOS=0x00 PREC=0x00 TTL=64 "
       "ID=1 DF PROTO=TCP SPT=40000 DPT=443 WINDOW=64240 RES=0x00 SYN URGP=0 UID=%s GID=%s")
IN = ("nft-in-drop: IN=ens192 OUT= MAC=00:00 SRC=192.0.2.99 DST=192.0.2.10 LEN=60 TOS=0x00 PREC=0x00 "
      "TTL=63 ID=2 DF PROTO=TCP SPT=5000 DPT=8443 WINDOW=1 RES=0x00 SYN URGP=0")
z = ue.nft_zeilen(j(OUT % (996, 996), IN, "anderes Kernel-Rauschen"))
pruefe(len(z) == 2 and z[0]["richtung"] == "out" and z[0]["uid"] == "996" and z[0]["dpt"] == "443"
       and z[1]["richtung"] == "in" and z[1]["src"] == "192.0.2.99",
       "nft-Zeilen zerlegt (Richtung, UID, Ziel/Quelle, Port), Rauschen ignoriert")
zerlegt = OUT % (1001, 1001)
pruefe(ue._mit_kennung(zerlegt[len("nft-out-drop: "):], "nft-out-drop") == zerlegt
       and ue._mit_kennung(zerlegt, "kernel") == zerlegt and ue._mit_kennung(zerlegt, "nft-out-drop") == zerlegt,
       "von journald zerlegte Zeile (Kennung nft-out-drop) wird wieder vollstaendig, echte bleibt gleich")
s, _ = ue.auswerten(eingabe(kern=j(OUT % (1001, 1001))), {}, KONF, JETZT)
pruefe(ids(s).get("out_dienst") == "alarm" and s["stufe"] == "alarm",
       "nft-out-drop vom Dienstbenutzer ist ein ALARM")
pruefe("203.0.113.5:443" in s["befunde"][0]["werte"].get("ziele", []), "Alarm nennt das Ziel")
s, _ = ue.auswerten(eingabe(kern=j(OUT % (996, 996))), {}, KONF, JETZT)
pruefe(ids(s) == {"out_sandbox": "info"}, "nft-out-drop der Sandbox ist nur ein Hinweis")
s, _ = ue.auswerten(eingabe(kern=j(OUT % (4242, 4242))), {}, KONF, JETZT)
pruefe(ids(s).get("out_fremd") == "warnung", "nft-out-drop einer fremden UID ist eine Warnung")
s, _ = ue.auswerten(eingabe(uid_dienst=None, kern=j(OUT % (1001, 1001))), {}, KONF, JETZT)
pruefe(ids(s).get("out_fremd") == "warnung" and "out_dienst" not in ids(s),
       "ohne bekannte Dienst-UID wird nichts als Dienst geraten (Warnung statt Alarm)")
s, _ = ue.auswerten(eingabe(kern=j(*[IN] * 3)), {}, KONF, JETZT)
pruefe(ids(s) == {"in_drop": "info"}, "einige nft-in-drop: Hinweis")
grenze = int(float(KONF["IN_WARNUNG"]))
s, _ = ue.auswerten(eingabe(kern=j(*[IN] * grenze)), {}, KONF, JETZT)
pruefe(ids(s).get("in_drop") == "warnung", "Drossel ausgeschoepft (%d in einem Lauf): Warnung" % grenze)
# Ausgangsfilter (D1): nft-aus-drop (Sperrmodus) und nft-aus-frei (Protokollmodus)
AUS = ("nft-aus-%s: IN= OUT=ens192 SRC=192.0.2.10 DST=198.51.100.7 LEN=60 TOS=0x00 PREC=0x00 TTL=64 "
       "ID=3 DF PROTO=TCP SPT=40001 DPT=8443 WINDOW=64240 RES=0x00 SYN URGP=0 UID=%s GID=%s")
z = ue.nft_zeilen(j(AUS % ("drop", 1001, 1001), AUS % ("frei", 0, 0)))
pruefe(len(z) == 2 and z[0]["richtung"] == "aus_drop" and z[1]["richtung"] == "aus_frei"
       and z[0]["dst"] == "198.51.100.7" and z[1]["uid"] == "0",
       "nft-aus-Zeilen zerlegt (Wirkung, Ziel, UID)")
zerlegt = AUS % ("drop", 1001, 1001)
pruefe(ue._mit_kennung(zerlegt[len("nft-aus-drop: "):], "nft-aus-drop") == zerlegt,
       "von journald zerlegte nft-aus-Zeile wird wieder vollstaendig")
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 1001, 1001))), {}, KONF, JETZT)
pruefe(ids(s).get("aus_dienst") == "alarm" and "198.51.100.7:8443" in
       next((b["werte"].get("ziele", []) for b in s["befunde"] if b["id"] == "aus_dienst"), []),
       "nft-aus-drop vom Dienstbenutzer: ALARM mit Ziel")
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 4242, 4242))), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_drop": "warnung"}, "nft-aus-drop eines anderen Benutzers: Warnung (%s)" % ids(s))
s, _ = ue.auswerten(eingabe(kern=j(*[AUS % ("frei", 0, 0)] * 3)), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_frei": "info"} and next((b["werte"]["anzahl"] for b in s["befunde"] if b["id"] == "aus_frei"), 0) == 3,
       "nft-aus-frei (nur aufgezeichnet): Hinweis mit Zaehler")
# Abgeschaltet/Protokollmodus: alte Verwuerfe halten das Zahnrad nicht mehr rot
# (ECHT 2026-11-28: Filter entfernt, Alarm blieb 24 h stehen)
s1, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 1001, 1001), AUS % ("drop", 4242, 4242)),
                             ausgang_sperre=True), {}, KONF, JETZT)
pruefe(ids(s1).get("aus_dienst") == "alarm" and ids(s1).get("aus_drop") == "warnung",
       "Positivkontrolle: Filter sperrt -> Verwuerfe gemeldet (%s)" % ids(s1))
for stand, wort in ((False, "entfernt/Protokollmodus"), (None, "unbekannt")):
    s2, _ = ue.auswerten(eingabe(ausgang_sperre=stand), s1, KONF, JETZT + 300)
    if stand is False:
        pruefe(not ({"aus_dienst", "aus_drop"} & set(ids(s2))),
               "Filter %s: gehaltene Verwuerfe verschwinden (%s)" % (wort, ids(s2)))
    else:
        pruefe(ids(s2).get("aus_dienst") == "alarm",
               "Filter-Zustand %s: Verwuerfe bleiben (nichts verschluckt) (%s)" % (wort, ids(s2)))
s3, _ = ue.auswerten(eingabe(kern=j(*[AUS % ("frei", 0, 0)] * 2), ausgang_sperre=False), s1, KONF, JETZT + 300)
pruefe(ids(s3).get("aus_frei") == "info", "Protokollmodus: Aufzeichnungen bleiben als Hinweis (%s)" % ids(s3))

# Vermerkte Proben (backend/probe_vermerk.py, ECHT 09.12.2026: eine Messung als
# nobody stand als "Verbindungen ohne Freigabe verworfen" da, ohne Urheber)
PROBE = [{"id": "p1", "beginn": JETZT - 70, "ende": JETZT - 50, "uids": [65534],
          "grund": "Messung Ausgangsfilter D1", "wer": "admin ssh 192.0.2.1"}]
s0, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 65534, 65534))), {}, KONF, JETZT)
pruefe(ids(s0) == {"aus_drop": "warnung"}, "Positivkontrolle: ohne Vermerk ist nobody eine Warnung (%s)" % ids(s0))
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 65534, 65534)), proben=PROBE), {}, KONF, JETZT)
_pb = next((b for b in s["befunde"] if b["id"] == "probe"), {})
pruefe(ids(s) == {"probe": "info"} and s["stufe"] == "info",
       "vermerkte Probe: Hinweis statt Warnung (%s)" % ids(s))
pruefe("Messung Ausgangsfilter D1 (admin ssh 192.0.2.1)" in (_pb.get("werte") or {}).get("gruende", [])
       and "198.51.100.7:8443" in (_pb.get("werte") or {}).get("ziele", []),
       "Hinweis nennt Grund, Urheber und Ziel")
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 65534, 65534), t=JETZT - 30), proben=PROBE), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_drop": "warnung"}, "nach Ende + Nachlauf zaehlt der Vermerk nicht mehr (%s)" % ids(s))
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 4242, 4242)), proben=PROBE), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_drop": "warnung"}, "andere UID im Probefenster bleibt eine Warnung (%s)" % ids(s))
_pd = [dict(PROBE[0], uids=[1001])]
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 1001, 1001)), proben=_pd), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_dienst": "alarm"}, "Dienstbenutzer bleibt ALARM, auch wenn vermerkt (%s)" % ids(s))
s, _ = ue.auswerten(eingabe(kern=j(OUT % (65534, 65534)), proben=PROBE), {}, KONF, JETZT)
pruefe(ids(s) == {"probe": "info"}, "nft-out-drop derselben Probe ebenso (%s)" % ids(s))
_po = [dict(PROBE[0], ende=None, beginn=JETZT - 3600)]
s, _ = ue.auswerten(eingabe(kern=j(AUS % ("drop", 65534, 65534)), proben=_po), {}, KONF, JETZT)
pruefe(ids(s) == {"aus_drop": "warnung"}, "Probe ohne Ende gilt hoechstens MAX_DAUER_S (%s)" % ids(s))

# Woher weiss die Ueberwachung, ob gesperrt wird? Aus dem GESPEICHERTEN Satz –
# die Unit laeuft mit PrivateNetwork=yes und saehe per nft nie eine Tabelle
# (bis 2026-12-02 kam der Alarm deshalb nie). Gemessen an der echten Ausgabe
# von ausgang.sh, nicht an einer abgetippten.
with tempfile.TemporaryDirectory() as _d:
    _abl, _konf = Path(_d) / "ausgang.nft", Path(_d) / "ausgang.conf"
    _alt, ue.AUSGANG_ABLAGE = ue.AUSGANG_ABLAGE, _abl
    pruefe(str(_alt) == "/etc/jarvis/ausgang.nft", "Ablageort ist der von ausgang.sh (%s)" % _alt)
    pruefe(ue._ausgang_sperre() is False, "kein gespeicherter Satz (entfernt): sperrt nicht")
    for _modus, _soll in (("sperre", True), ("protokoll", False)):
        _konf.write_text("MODUS=%s\nerlaube root tcp 22 *\n" % _modus)
        _r = subprocess.run(["bash", str(ROOT / "deploy" / "security" / "ausgang.sh"), "--zeigen"], capture_output=True,
                     text=True, env=dict(os.environ, JARVIS_AUSGANG_CONF=str(_konf)))
        if _r.returncode != 0 or "table inet" not in _r.stdout:
            print("ABBRUCH: ausgang.sh --zeigen liefert keinen Satz: %s" % _r.stderr[:200])
            sys.exit(2)
        _abl.write_text(_r.stdout)
        pruefe(ue._ausgang_sperre() is _soll, "echter Satz MODUS=%s: sperrt=%s" % (_modus, _soll))
    _abl.write_text("kaputt\n")
    pruefe(ue._ausgang_sperre() is None, "unverstaendlicher Satz: unbekannt, nicht 'sperrt nicht'")
    _abl.unlink()
    _abl.mkdir()
    pruefe(ue._ausgang_sperre() is None, "unlesbarer Satz: unbekannt, nicht 'sperrt nicht'")
    ue.AUSGANG_ABLAGE = _alt
_netz = {"nft", "ss", "ip", "iptables", "conntrack"}
_rufe = [k.args[0].elts[0].value for k in ast.walk(ast.parse(MOD.read_text(encoding="utf-8")))
         if isinstance(k, ast.Call) and getattr(k.func, "id", "") == "_befehl" and k.args
         and isinstance(k.args[0], ast.List) and k.args[0].elts and isinstance(k.args[0].elts[0], ast.Constant)]
pruefe(len(_rufe) >= 3 and not (_netz & {os.path.basename(str(r)) for r in _rufe}),
       "kein Aufruf, der das Netz des Hosts braucht (Unit: PrivateNetwork=yes) – %s" % sorted(set(_rufe)))

# ── 3. Dienste ───────────────────────────────────────────────────────────────
# ── 2d. Dienstports 80/443 aus Netzen ausserhalb der Freigabe ────────────────
# Haertungsliste 47/59/120: vor dem Scharfschalten (und danach) soll ein NEUES
# Netz am Zahnrad und per Mail auftauchen. Formen wie firewall.sh sie loggt.
print("[2d] Dienstports aus fremden Netzen")
DF = ("nft-dienst-fremd: IN=ens192 OUT= MAC=00:00 SRC=%s DST=192.0.2.10 LEN=60 TOS=0x00 PREC=0x00 TTL=63 "
      "ID=2 DF PROTO=TCP SPT=5000 DPT=443 WINDOW=1 RES=0x00 SYN URGP=0")
IND = ("nft-in-drop: IN=ens192 OUT= MAC=00:00 SRC=%s DST=192.0.2.10 LEN=60 TOS=0x00 PREC=0x00 "
       "TTL=63 ID=2 DF PROTO=TCP SPT=5000 DPT=%s WINDOW=1 RES=0x00 SYN URGP=0")
FREI = ["192.0.2.0/24"]
def befund(z, bid):
    return next((b for b in z["befunde"] if b["id"] == bid), None)
z = ue.nft_zeilen(j(DF % "198.51.100.7"))
pruefe(len(z) == 1 and z[0]["richtung"] == "dienst_fremd" and z[0]["src"] == "198.51.100.7" and z[0]["dpt"] == "443",
       "nft-dienst-fremd wird als eigene Richtung zerlegt (Quelle, Port)")
# Positivkontrolle: ohne Liste (80/443 aus allen Netzen) ist nichts zu melden –
# und dieselben Zeilen MIT Liste ergeben den Befund (sonst ist alles Folgende trivial)
s0, _ = ue.auswerten(eingabe(kern=j(DF % "198.51.100.7"), dienst_freigabe=[]), {}, KONF, JETZT)
s1, m1 = ue.auswerten(eingabe(kern=j(DF % "198.51.100.7", DF % "198.51.100.8", DF % "203.0.113.4"),
                              dienst_freigabe=FREI), {}, KONF, JETZT)
b1 = befund(s1, "dienst_fremd")
# Fehlt der Befund, ist das die ZUSAGE selbst, kein kaputter Messaufbau: FAIL statt
# Abbruch (Exit 2 hiesse "konnte nicht laufen" und machte die Gegenprobe stumm).
# Die Folgepruefungen laufen gegen einen leeren Befund und scheitern dann ebenfalls.
pruefe(b1 is not None, "fremde Zugriffe mit Liste ergeben den Befund dienst_fremd")
b1 = b1 or {"stufe": None, "werte": {}}
pruefe("dienst_fremd" not in ids(s0), "ohne Liste (DIENST_NETZE leer) kein Befund")
pruefe(b1["stufe"] == "warnung" and b1["werte"]["anzahl"] == 3
       and b1["werte"]["netze"] == ["198.51.100.0/24", "203.0.113.0/24"],
       "mitschreiben: WARNUNG je /24, haeufigstes Netz zuerst (%s)" % b1["werte"].get("netze"))
pruefe(any(t.startswith("B13 WARNUNG dienst_fremd: ") for _, t in m1), "erstes Auftreten wird gemeldet (Journal/Mail)")
# Sperren: 80/443 endet im allgemeinen Verwurf
s2, _ = ue.auswerten(eingabe(kern=j(IND % ("198.51.100.7", 443), IND % ("198.51.100.9", 80), IND % ("198.51.100.7", 8443)),
                             dienst_freigabe=FREI), {}, KONF, JETZT)
b2 = befund(s2, "dienst_gesperrt")
pruefe(b2 is not None and b2["stufe"] == "warnung" and b2["werte"]["anzahl"] == 2
       and b2["werte"]["netze"] == ["198.51.100.0/24"],
       "sperren: nft-in-drop auf 80/443 ist WARNUNG dienst_gesperrt (%s)" % (b2 and b2["werte"]))
pruefe(befund(s2, "in_drop") is not None and befund(s2, "in_drop")["werte"]["anzahl"] == 1,
       "…andere Ports bleiben ein allgemeiner Verwurf (Hinweis)")
s3, _ = ue.auswerten(eingabe(kern=j(IND % ("198.51.100.7", 443))), {}, KONF, JETZT)
pruefe("dienst_gesperrt" not in ids(s3) and "in_drop" in ids(s3),
       "Freigabe nicht lesbar: 443-Verwurf bleibt ein allgemeiner Verwurf (nichts geraten)")
# Aufnehmen loest die Warnung – auch rueckwirkend, auch mit einer Einzeladresse
s4, m4 = ue.auswerten(eingabe(dienst_freigabe=FREI + ["198.51.100.0/24", "203.0.113.4"]), s1, KONF, JETZT + 300)
pruefe("dienst_fremd" not in ids(s4) and any(t.startswith("B13 BEHOBEN dienst_fremd") for _, t in m4),
       "Netz und Einzeladresse aufgenommen: Befund behoben (%s)" % ids(s4))
s5, _ = ue.auswerten(eingabe(dienst_freigabe=FREI + ["198.51.100.7/32"]), s1, KONF, JETZT + 300)
b5 = befund(s5, "dienst_fremd")
pruefe(b5 is not None and b5["werte"]["netze"] == ["198.51.100.0/24", "203.0.113.0/24"],
       "nur EINE der gesehenen Adressen aufgenommen: das Netz bleibt gemeldet")
s6, _ = ue.auswerten(eingabe(dienst_freigabe=None), s1, KONF, JETZT + 300)
pruefe(befund(s6, "dienst_fremd") is not None, "Freigabe nicht lesbar: nichts wird weggefiltert")
# Neues Netz meldet sich erneut, ein bekanntes nicht
s7, m7 = ue.auswerten(eingabe(kern=j(DF % "198.51.100.20", t=JETZT + 240), dienst_freigabe=FREI), s1, KONF, JETZT + 300)
pruefe(befund(s7, "dienst_fremd") is not None and not any("dienst_fremd" in t for _, t in m7),
       "bekanntes Netz erneut: keine neue Meldung")
s8, m8 = ue.auswerten(eingabe(kern=j(DF % "100.64.3.3", t=JETZT + 540), dienst_freigabe=FREI), s7, KONF, JETZT + 600)
b8 = befund(s8, "dienst_fremd")
pruefe(b8 is not None and "100.64.3.0/24" in b8["werte"]["netze"]
       and any(t.startswith("B13 WARNUNG dienst_fremd: ") and "100.64.3.0/24" in t for _, t in m8)
       and b8["seit"] == befund(s7, "dienst_fremd")["seit"],
       "NEUES Netz: erneute Meldung mit dem Netz, die Warnung laeuft weiter (seit bleibt)")
s9, _ = ue.auswerten(eingabe(dienst_freigabe=FREI), s8, KONF, JETZT + ue.HALTE_S + 700)
pruefe("dienst_fremd" not in ids(s9), "nach 24 h ohne Zugriff: verschwunden")
# Deckel: ein Durchmustern vieler Netze blaeht den Zustand nicht auf
viele = ["10.%d.%d.1" % (i // 250, i % 250) for i in range(300)]
s10, _ = ue.auswerten(eingabe(kern=j(*[DF % a for a in viele]), dienst_freigabe=FREI), {}, KONF, JETZT)
ev = [e for e in s10["ereignisse"] if e.get("art") == "dienst_fremd"]
b10 = befund(s10, "dienst_fremd")
pruefe(ev and all(len(e.get("netze") or {}) <= 200 for e in ev) and b10 and len(b10["werte"]["netze"]) == ue.NETZE_MAX
       and b10["werte"]["anzahl"] == 300,
       "300 Netze in einem Lauf: Zustand gedeckelt, Befund nennt %d, zaehlt alle" % ue.NETZE_MAX)
# Gesperrte Netze (DIENST_SPERREN, seit 2026-12-17): was inzwischen gesperrt ist,
# faellt heraus – auch rueckwirkend, auch wenn die Freigabe nicht lesbar ist
s11, m11 = ue.auswerten(eingabe(dienst_freigabe=FREI, dienst_sperre=["198.51.100.0/24"]), s1, KONF, JETZT + 300)
b11 = befund(s11, "dienst_fremd")
pruefe(b11 is not None and b11["werte"]["netze"] == ["203.0.113.0/24"] and b11["werte"]["anzahl"] == 1,
       "gesperrtes Netz faellt aus dem Befund, das andere bleibt (%s)" % (b11 and b11["werte"]))
s12, m12 = ue.auswerten(eingabe(dienst_freigabe=FREI, dienst_sperre=["198.51.100.0/24", "203.0.113.0/24"]),
                        s1, KONF, JETZT + 300)
pruefe("dienst_fremd" not in ids(s12) and any(t.startswith("B13 BEHOBEN dienst_fremd") for _, t in m12),
       "alle Netze gesperrt: Befund behoben (%s)" % ids(s12))
s13, _ = ue.auswerten(eingabe(dienst_freigabe=None, dienst_sperre=["198.51.100.0/24"]), s1, KONF, JETZT + 300)
b13 = befund(s13, "dienst_fremd")
pruefe(b13 is not None and b13["werte"]["netze"] == ["203.0.113.0/24"],
       "Freigabe nicht lesbar, Sperre gesetzt: nur das gesperrte Netz faellt heraus")
s14, _ = ue.auswerten(eingabe(dienst_freigabe=FREI, dienst_sperre=["198.51.100.7/32"]), s1, KONF, JETZT + 300)
pruefe(befund(s14, "dienst_fremd") is not None and "198.51.100.0/24" in befund(s14, "dienst_fremd")["werte"]["netze"],
       "nur EINE gesehene Adresse gesperrt: das Netz bleibt gemeldet")
with tempfile.TemporaryDirectory() as d:
    k = Path(d) / "broker.conf"
    k.write_text('DIENST_SPERREN="203.0.113.0/24"\nDIENST_SPERREN=\'198.51.100.0/24 198.51.100.9 kaputt\'\n', encoding="utf-8")
    pruefe(ue._dienst_sperre(k) == ["198.51.100.0/24", "198.51.100.9/32"],
           "Sperre = DIENST_SPERREN (letzte Zeile), ungueltiges uebergangen (%s)" % ue._dienst_sperre(k))
    pruefe(ue._dienst_sperre(Path(d) / "fehlt") == [], "broker.conf fehlt: keine Sperre")
# Freigabe lesen wie firewall.sh: DIENST_NETZE + SSH_NETZE, letzte Zeile gewinnt
with tempfile.TemporaryDirectory() as d:
    k = Path(d) / "broker.conf"
    k.write_text('DIENST_NETZE="203.0.113.0/24"\nSSH_NETZE="198.51.100.0/24 2001:db8::/32"\n'
                 "DIENST_NETZE='192.0.2.0/24 192.0.2.77 kaputt'\n", encoding="utf-8")
    pruefe(ue._dienst_freigabe(k) == ["192.0.2.0/24", "192.0.2.77/32", "198.51.100.0/24", "2001:db8::/32"],
           "Freigabe = DIENST_NETZE (letzte Zeile) + SSH_NETZE, ungueltiges uebergangen (%s)" % ue._dienst_freigabe(k))
    k.write_text('DIENST_NETZE=""\nSSH_NETZE="198.51.100.0/24"\n', encoding="utf-8")
    pruefe(ue._dienst_freigabe(k) == [], "DIENST_NETZE leer: [] (aus allen Netzen), auch mit SSH_NETZE")
    pruefe(ue._dienst_freigabe(Path(d) / "fehlt") == [], "broker.conf fehlt: []")
src_s = MOD.read_text(encoding="utf-8")
sam = next((n for n in ast.walk(ast.parse(src_s)) if isinstance(n, ast.FunctionDef) and n.name == "sammeln"), None)
pruefe(sam is not None and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_dienst_freigabe"
                               for c in ast.walk(sam)), "sammeln() liest die Freigabe")
pruefe(sam is not None and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_dienst_sperre"
                               for c in ast.walk(sam)), "sammeln() liest die gesperrten Netze")
# Dieselbe Netzgroesse wie der Netze-Helfer, der das Netz per Klick aufnimmt
_FZ = ROOT / "backend" / "broker" / "fernzugang.py"
_fzq = next((n for n in ast.walk(ast.parse(_FZ.read_text(encoding="utf-8")))
             if isinstance(n, ast.FunctionDef) and n.name == "_quellnetz"), None)
if _fzq is None:
    abbruch("fernzugang._quellnetz fehlt – Vergleich nicht moeglich")
_ns: dict = {}
exec(compile(ast.Module(body=[_fzq], type_ignores=[]), "fz", "exec"), _ns)
proben = ["198.51.100.7", "2001:db8:1:2::5", "::ffff:203.0.113.9", "127.0.0.1", "kein", "::1", "10.0.0.255"]
pruefe(all(ue._quellnetz(a) == _ns["_quellnetz"](a) for a in proben),
       "_quellnetz rechnet wie fernzugang._quellnetz (%s)" % [(a, ue._quellnetz(a), _ns["_quellnetz"](a)) for a in proben
                                                            if ue._quellnetz(a) != _ns["_quellnetz"](a)])
# Mailtext aus derselben Vorlage wie das Zahnrad, Netze eingesetzt
try:
    # Das Mailmodul des REPOS (es liest die Vorlagen aus frontend/js) – eine Kopie
    # in der Gegenprobe faende sie nicht und fiele auf den deutschen Servertext zurueck
    _mms = importlib.util.spec_from_file_location("mail_meldung_vorlage", ROOT / "backend" / "mail_meldung.py")
    mm = importlib.util.module_from_spec(_mms)
    _mms.loader.exec_module(mm)
    tde, ten = mm.befund_text(b1, "de"), mm.befund_text(b1, "en")
except Exception as e:  # noqa: BLE001
    tde = ten = "Fehler: %s" % e
pruefe("Weboberfläche" in tde and "198.51.100.0/24, 203.0.113.0/24" in tde and "{" not in tde,
       "Mailtext DE aus der Vorlage, Netze eingesetzt (%s)" % tde)
pruefe("web interface" in ten and "203.0.113.0/24" in ten and "{" not in ten, "Mailtext EN (%s)" % ten)

print("[3] Dienste")
d = {"a.service": {"enabled": "enabled", "active": "inactive"},
     "b.service": {"enabled": "enabled", "active": "activating"},
     "c.service": {"enabled": "disabled", "active": "inactive"},
     "d.service": {"enabled": "not-found", "active": "inactive"},
     "e.service": {"enabled": "enabled", "active": "failed"},
     "f.service": {"enabled": "enabled", "active": "active"},
     "g.service": {"enabled": "enabled", "active": "deactivating"}}
s, _ = ue.auswerten(eingabe(dienste=d), {}, KONF, JETZT)
pruefe(ids(s) == {"dienst:a.service": "alarm", "dienst:e.service": "alarm"},
       "aktiviert und nicht aktiv = Alarm; startend, beim Neustart (deactivating), abgeschaltet, nicht installiert = nichts (%s)" % ids(s))
s, _ = ue.auswerten(eingabe(fehlgeschlagen=["x.timer", "y.service"]), {}, KONF, JETZT)
pruefe(ids(s) == {"failed": "warnung"}, "Units im Zustand failed: Warnung")

# Einheiten von systemd-run (ECHT 14.12.2026): Form von `systemctl show --timestamp=unix`,
# gemessen mit systemd 257. Die Passphrase hier ist erfunden.
print("[3a] Kurzlebige Einheiten (systemd-run)")
LU, GEHEIM = "run-p231003-i231303.service", "0000aaaa-1111-2222-3333-444455556666"


def schau(unit, argv, start=1000, transient="yes", aktiv="failed"):
    return ("ExecMainStartTimestampMonotonic=%d\nExecStart={ path=%s ; argv[]=%s ; ignore_errors=no ; "
            "start_time=[@1797247889] ; stop_time=[@1797247894] ; pid=231004 ; code=exited ; status=1 }\n"
            "Id=%s\nActiveState=%s\nActiveEnterTimestamp=\nActiveEnterTimestampMonotonic=0\nTransient=%s\n"
            % (start, argv.split()[0], argv, unit, aktiv, transient))


def agent(seit=2000, aktiv="active"):
    return ("ExecMainStartTimestampMonotonic=%d\nId=sentinelone.service\nActiveState=%s\n"
            "ActiveEnterTimestamp=@%d\nActiveEnterTimestampMonotonic=%d\nTransient=no\n" % (seit, aktiv, int(JETZT) - 300, seit))


S1 = "/opt/sentinelone/bin/sentinelctl control restart --passphrase " + GEHEIM


def mit(*bloecke, units=(LU,)):
    e = ue.einheiten_lesen("\n".join(bloecke))
    return ue.auswerten(eingabe(fehlgeschlagen=list(units), einheiten=e), {}, KONF, JETZT)


s, m = mit(schau(LU, S1), agent())
pruefe(ids(s) == {"agent_neustart": "info"} and not m,
       "SentinelOne hat sich neu gestartet und laeuft: Hinweis, keine Meldung (%s)" % ids(s))
b = next((b for b in s["befunde"] if b["art"] == "agent_neustart"), {"werte": {}})
pruefe(b["werte"].get("zuletzt") == int(JETZT) - 300, "Hinweis nennt den Start des Agenten")
for was, bl in (("Agent lief schon vorher (abgewiesener Versuch)", (schau(LU, S1), agent(seit=500))),
                ("Agent laeuft nicht", (schau(LU, S1), agent(aktiv="failed"))),
                ("Zustand des Agenten unbekannt", (schau(LU, S1),)),
                ("anderes Programm gleichen Namens", (schau(LU, S1.replace("/opt/sentinelone/bin", "/tmp")), agent())),
                ("anderer Unterbefehl", (schau(LU, S1.replace("restart", "stop")), agent())),
                ("keine systemd-run-Einheit", (schau(LU, S1, transient="no"), agent()))):
    s, m = mit(*bl)
    pruefe(ids(s) == {"failed": "warnung"} and len(m) == 1, "%s: bleibt Warnung (%s)" % (was, ids(s)))
    pruefe(GEHEIM not in json.dumps([s, m]) and "passphrase" not in json.dumps([s, m]),
           "%s: Passphrase steht weder im Zustand noch in der Meldung" % was)
s, m = mit(schau(LU, S1), agent(seit=500))
pruefe(any("%s (sentinelctl control restart …)" % LU in t for _, t in m), "Warnung nennt den Befehl (%s)" % m)
s, m = mit(schau(LU, S1), agent(), units=(LU, "y.service"))
pruefe(ids(s) == {"agent_neustart": "info", "failed": "warnung"} and LU not in json.dumps(m),
       "eine andere gescheiterte Unit daneben bleibt Warnung")
pruefe(GEHEIM not in json.dumps(ue.einheiten_lesen(schau(LU, S1))), "schon die gelesenen Angaben tragen kein Argument")
for argv, soll in ((["/usr/bin/apt-get", "update"], "apt-get update"),
                   (["/usr/bin/mysqldump", "-phunter"], "mysqldump …"),
                   (["/x/tool", "login", "geheimwort"], "tool login …"),
                   (["/x/htpasswd", "geheimwort"], "htpasswd …"),
                   (["/x/tool", "set", "password", "geheimwort"], "tool set password …"),
                   (["/x/tool", "Geheim1"], "tool …"),
                   (["/x/tool", "TOKEN=abc", "start"], "tool …"),
                   (["/x/tool", "a", "bb", "geheimwort"], "tool …"),
                   ([], "")):
    ist = ue.befehl_kurz(argv)
    pruefe(ist == soll, "Befehl gekuerzt: %s -> %r" % (argv, ist))

# Ab Agent 26.3 heisst dieselbe Einheit anders (ECHT 25.12.2026). Gemessen wird der ganze
# Weg ueber den Sammler: dort entscheidet der Name, ob ueberhaupt nachgefragt wird.
AU = "sentinel-agent-task-01234567-89ab-cdef-0123-456789abcdef.service"


def gesammelt(unit, seit=2000):
    echt = ue._befehl
    ue._befehl = lambda argv, timeout=30: (0, schau(unit, S1) + "\n" + agent(seit=seit))
    try:
        e = ue._einheiten([unit])
    finally:
        ue._befehl = echt
    return ue.auswerten(eingabe(fehlgeschlagen=[unit], einheiten=e), {}, KONF, JETZT)


for unit in (LU, AU):
    s, m = gesammelt(unit)
    pruefe(ids(s) == {"agent_neustart": "info"} and not m, "%s: Neustart des Agenten ist ein Hinweis (%s)" % (unit, ids(s)))
    s, m = gesammelt(unit, seit=500)
    pruefe(ids(s) == {"failed": "warnung"} and any("(sentinelctl control restart …)" in t for _, t in m)
           and GEHEIM not in json.dumps([s, m]), "%s: abgewiesener Versuch bleibt Warnung mit Befehl (%s)" % (unit, m))
s, m = gesammelt("sentinel-agent-task-x.service")
pruefe(ids(s) == {"failed": "warnung"}, "nur die genaue Namensform zaehlt")

# Der Sammler fragt nur bei systemd-run-Namen nach, und immer auch den Agenten
_echt, aufrufe = ue._befehl, []
ue._befehl = lambda argv, timeout=30: (aufrufe.append(argv), (0, schau(LU, S1) + "\n" + agent()))[1]
try:
    e1, e2 = ue._einheiten(["y.service", "run-p1.service.bak"]), ue._einheiten(["y.service", LU])
finally:
    ue._befehl = _echt
pruefe(e1 == {} and len(aufrufe) == 1, "gewoehnliche Units loesen keine Nachfrage aus")
pruefe(aufrufe and aufrufe[0][-3:] == ["--", LU, "sentinelone.service"] and "--timestamp=unix" in aufrufe[0]
       and set(e2) == {LU, "sentinelone.service"}, "Nachfrage umfasst Einheit und Agent (%s)" % aufrufe)
_sam = next(n for n in baum.body if isinstance(n, ast.FunctionDef) and n.name == "sammeln")
pruefe(any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_einheiten" for n in ast.walk(_sam)),
       "sammeln() liest die Einheiten")
for sp, wort in (("de", "Virenschutz"), ("en", "antivirus"), ("fr", "antivirus"), ("nl", "virusscanner")):
    s, _ = mit(schau(LU, S1), agent())
    t = mm.befund_text(s["befunde"][0], sp)
    pruefe(wort in t and "{" not in t, "Text %s aus der Vorlage (%s)" % (sp, t))

dienste_vorgabe = set(ue.VORGABE["DIENSTE"].split())
pruefe({"jarvis.service", "jarvis-broker.service", "jarvis-firewall.service", "jarvis-egress.service",
        "jarvis-ausgang.service", "ausgangsfilter.service",
        "auditd.service", "ssh.service"} <= dienste_vorgabe,
       "Vorgabe umfasst Dienst, Broker, Firewall, Ausgangsfilter, auditd, ssh")

# ── 4. Platz ─────────────────────────────────────────────────────────────────
print("[4] Freier Platz")
G = 100 * 10**9


def platz(frei, geraet=1):
    return {"frei": frei, "gesamt": G, "geraet": geraet}


for anteil, soll in ((3, "alarm"), (10, "warnung"), (50, None)):
    s, _ = ue.auswerten(eingabe(platz={"/": platz(anteil * 10**9)}), {}, KONF, JETZT)
    pruefe(ids(s).get("platz:/") == soll, "%d %% frei: %s" % (anteil, soll or "kein Befund"))
s, _ = ue.auswerten(eingabe(platz={"/": platz(3 * 10**9), "/var/log": platz(3 * 10**9)}), {}, KONF, JETZT)
pruefe(list(ids(s)) == ["platz:/"], "/var/log auf demselben Dateisystem wird nicht doppelt gemeldet")
s, _ = ue.auswerten(eingabe(platz={"/": platz(50 * 10**9), "/var/log": platz(3 * 10**9, geraet=2)}), {}, KONF, JETZT)
pruefe(ids(s) == {"platz:/var/log": "alarm"}, "eigenes Dateisystem fuer /var/log wird eigens geprueft")

# ── 4b. AIDE-Abgleich (24.11.2026) ───────────────────────────────────────────
print("[4b] AIDE-Abgleich")
EIN = JETZT - 10 * 86400
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "offen", "offen_anzahl": 7}),
                    {}, KONF, JETZT)
pruefe(ids(s).get("aide") == "warnung" and "7 Aenderung" in next(b["text"] for b in s["befunde"] if b["id"] == "aide"),
       "offener Abgleich: Warnung mit Zahl")
# KI-Pruefung (ECHT 04.12.2026): solange sie laeuft, ist nichts durchzusehen –
# der Zustand nennt dem Dienst den wartenden Abgleich. Nach der Frist: Befund.
WARTET = {"zeit": JETZT - 600, "zustand": "offen", "offen_anzahl": 7, "kennung": "a1b2c3d4e5f60718",
          "ki": {"stand": "wartet", "bis": JETZT + 1800}}
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide=WARTET), {}, KONF, JETZT)
pruefe("aide" not in ids(s) and s.get("aide_ki") == "a1b2c3d4e5f60718", "KI-Pruefung laeuft: kein Befund, Kennung fuer den Dienst")
pruefe(ue.aide_weicht_ab([], {"eingerichtet": True, "zustand": WARTET}, JETZT) is False, "…und die Badge weicht davon nicht ab")
for was_, ki_ in (("Frist laengst um", {"stand": "wartet", "bis": JETZT - 3600}), ("ohne Ergebnis", {"stand": "fehler"}),
                  ("fertig, Rest offen", {"stand": "fertig"}), ("kaputte Frist", {"stand": "wartet", "bis": "x"})):
    s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide=dict(WARTET, ki=ki_)), {}, KONF, JETZT)
    pruefe(ids(s).get("aide") == "warnung" and not s.get("aide_ki"), "KI-Pruefung %s: Befund steht da" % was_)
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 600, "zustand": "offen", "offen_anzahl": 0}), {}, KONF, JETZT)
pruefe("aide" not in ids(s), "offen mit 0 Eintraegen (nur Paketverwaltung dazwischen): kein Befund")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "fehler", "grund": "x"}),
                    {}, KONF, JETZT)
pruefe(ids(s).get("aide") == "warnung", "gescheiterter Abgleich: Warnung")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "uebernommen"}),
                    {}, KONF, JETZT)
pruefe("aide" not in ids(s) and "aide_alt" not in ids(s), "uebernommener Abgleich: kein Befund")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - ue.AIDE_VERALTET_S - 60, "zustand": "uebernommen"}),
                    {}, KONF, JETZT)
pruefe(ids(s).get("aide_alt") == "warnung", "Abgleich laenger nicht gelaufen: Warnung")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=JETZT - ue.AIDE_VERALTET_S - 60, aide=None), {}, KONF, JETZT)
pruefe(ids(s).get("aide_alt") == "warnung", "eingerichtet, aber nie gelaufen: Warnung")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=JETZT - 3600, aide=None), {}, KONF, JETZT)
pruefe("aide_alt" not in ids(s), "frisch eingerichtet, erste Nacht noch nicht vorbei: kein Befund")
s, _ = ue.auswerten(eingabe(aide_eingerichtet=None, aide={"zeit": 0, "zustand": "offen"}), {}, KONF, JETZT)
pruefe("aide" not in ids(s) and "aide_alt" not in ids(s), "nicht eingerichtet: kein Befund")
# Schalter "Integritaetspruefung aktiv" (2026-12-14): ausgeschaltet keine AIDE-Befunde –
# auch nicht "seit … nicht mehr gelaufen", das waere dann gewollt
for aide_ in ({"zeit": JETZT - 3600, "zustand": "offen", "offen_anzahl": 7},
              {"zeit": JETZT - 3600, "zustand": "fehler", "grund": "x"},
              {"zeit": JETZT - ue.AIDE_VERALTET_S - 60, "zustand": "uebernommen"}):
    s_an, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide=aide_), {}, KONF, JETZT)
    s_aus, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide=aide_, aide_aktiv=False), {}, KONF, JETZT)
    pruefe(("aide" in ids(s_an) or "aide_alt" in ids(s_an)) and "aide" not in ids(s_aus) and "aide_alt" not in ids(s_aus),
           "ausgeschaltet (%s): kein AIDE-Befund, eingeschaltet schon" % aide_["zustand"])
s, _ = ue.auswerten(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "offen", "offen_anzahl": 7},
                            aide_aktiv=True), {}, KONF, JETZT)
pruefe(ids(s).get("aide") == "warnung", "ausdruecklich eingeschaltet: Befund wie bisher")
_befund_alt = [{"art": "aide_offen", "werte": {"kennung": "k"}}]
pruefe(ue.aide_weicht_ab(_befund_alt, {"eingerichtet": True, "aktiv": False, "zustand": {"zustand": "offen"}}, JETZT) is True
       and ue.aide_weicht_ab([], {"eingerichtet": True, "aktiv": False, "zustand": {"zustand": "offen", "offen_anzahl": 3}},
                             JETZT) is False,
       "ausgeschaltet: Badge weicht nur ab, solange noch ein AIDE-Befund steht")
_konf_q = Path(tempfile.mkdtemp(prefix="ue_aide_")) / "broker.conf"
for text_, soll_ in (("AIDE_PRUEFUNG=aus\n", False), ('AIDE_PRUEFUNG="aus"\n', False), ("AIDE_PRUEFUNG=an\n", True),
                     ("AIDE_PRUEFUNG=aus\nAIDE_PRUEFUNG=an\n", True), ("QUELLE=lokal\n", True)):
    _konf_q.write_text(text_)
    os.chmod(_konf_q, 0o644)  # umask 002 machte sie gruppenbeschreibbar = an
    pruefe(ue.aide_aktiv(_konf_q) is soll_, "aide_aktiv(%r) = %s" % (text_, soll_))
pruefe(ue.aide_aktiv(_konf_q.parent / "fehlt.conf") is True, "broker.conf fehlt: eingeschaltet (im Zweifel pruefen)")
# Dieselbe Lesart wie aide_abgleich.aktiv / system_haertung.sh (Review 2026-12-20):
# vorher nahm die Ueberwachung auch 'aus' und "aus # x" als aus und sah die Rechte nicht an.
for text_, soll_ in (("AIDE_PRUEFUNG='aus'\n", True), ("AIDE_PRUEFUNG=aus # x\n", True),
                     ("AIDE_PRUEFUNG=a us\n", True), ("AIDE_PRUEFUNG=aus\nAIDE_PRUEFUNG=xyz\n", True),
                     ("AIDE_PRUEFUNG = aus \r\n", False)):
    _konf_q.write_text(text_)
    os.chmod(_konf_q, 0o644)
    pruefe(ue.aide_aktiv(_konf_q) is soll_, "gemeinsame Lesart: aide_aktiv(%r) = %s" % (text_, soll_))
_konf_q.write_text("AIDE_PRUEFUNG=aus\n")
os.chmod(_konf_q, 0o664)
pruefe(ue.aide_aktiv(_konf_q) is True, "gruppenbeschreibbare broker.conf schaltet nicht aus")
os.chmod(_konf_q, 0o644)
pruefe(ue.aide_aktiv(_konf_q) is False, "Positivkontrolle: dieselbe Datei 0644 schaltet aus")
shutil.rmtree(_konf_q.parent, ignore_errors=True)

# ── 4c. Ein Befund = eine Mail (DEV 27.11.2026) ─────────────────────────────
# Der AIDE-Abgleich mailt "offen"/"fehler" selbst; die Ueberwachung schickte
# dieselbe Sache drei Minuten spaeter noch einmal. Gemessen am echten Weg
# auswerten -> mail_melden, mit einer Attrappe der Mail-Schnittstelle
# (Signaturen wie backend/mail_meldung.py).
print("[4c] AIDE-Befunde gehen nicht ein zweites Mal per Mail")


class _MailAttrappe:
    def __init__(self):
        self.gesendet = []

    def konf(self):
        return {"sprache": "de", "marke": "Jarvis"}

    def text(self, key, vorgabe, sprache="de", **werte):
        return vorgabe.format(**werte) if werte else vorgabe

    def befund_text(self, b, sprache, marke="Jarvis"):
        return str(b.get("text", ""))

    def senden(self, quelle, betreff, text):
        self.gesendet.append((quelle, betreff, text))
        return {"ok": True, "gesendet": True}


_mm_alt = getattr(ue, "_mail_modul", None)
if not callable(_mm_alt):
    abbruch("ue._mail_modul fehlt – die Mail-Probe kann nicht laufen")


def mails(eing, vorher=None):
    att = _MailAttrappe()
    ue._mail_modul = lambda: att
    try:
        z, meld = ue.auswerten(eing, vorher or {}, KONF, JETZT)
        ue.mail_melden(meld, z, vorher or {})
    finally:
        ue._mail_modul = _mm_alt
    return z, meld, att.gesendet


_offen = {"zeit": JETZT - 3600, "zustand": "offen", "offen_anzahl": 28, "kennung": "k1"}
# Positivkontrolle: ein anderer Befund geht per Mail hinaus (sonst waere "keine Mail" trivial)
_, _m, g = mails(eingabe(platz={"/": platz(3 * 10**9)}))
pruefe(len(g) == 1 and g[0][0] == "ueberwachung", "Positivkontrolle: Platz-Alarm geht als Mail hinaus (%d)" % len(g))
z_aide, _m, g = mails(eingabe(aide_eingerichtet=EIN, aide=_offen))
pruefe(any(t.startswith("B13 WARNUNG aide:") for _, t in _m),
       "Positivkontrolle: der offene Abgleich steht als Meldung im Journal (%s)" % [t[:30] for _, t in _m])
pruefe(g == [], "offener AIDE-Abgleich: KEINE zweite Mail der Ueberwachung (%d)" % len(g))
_, _m, g = mails(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "fehler", "grund": "x"}))
pruefe(g == [], "gescheiterter AIDE-Abgleich: keine zweite Mail (%d)" % len(g))
_, _m, g = mails(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - 3600, "zustand": "uebernommen"}), z_aide)
pruefe(any(t.startswith("B13 BEHOBEN aide:") for _, t in _m) and g == [],
       "Uebernahme danach: BEHOBEN im Journal, aber keine Mail (%d)" % len(g))
_, _m, g = mails(eingabe(aide_eingerichtet=EIN, aide=_offen, platz={"/": platz(3 * 10**9)}))
pruefe(len(g) == 1 and "aide" not in g[0][2].lower() and "28" not in g[0][2],
       "AIDE + anderer Befund: eine Mail, nur mit dem anderen Befund (%r)" % (g[0][2][:80] if g else None))
_, _m, g = mails(eingabe(aide_eingerichtet=EIN, aide={"zeit": JETZT - ue.AIDE_VERALTET_S - 60, "zustand": "uebernommen"}))
pruefe(len(g) == 1, "Abgleich laeuft nicht mehr (aide_alt): DAS meldet nur die Ueberwachung – Mail (%d)" % len(g))

# ── 5. Zertifikat ────────────────────────────────────────────────────────────
print("[5] Zertifikat")
for tage, soll in ((5, "alarm"), (20, "warnung"), (400, None), (-2, "alarm")):
    s, _ = ue.auswerten(eingabe(zert_ablauf=JETZT + tage * 86400), {}, KONF, JETZT)
    pruefe(ids(s).get("zert") == soll, "Ablauf in %d Tagen: %s" % (tage, soll or "kein Befund"))
s, _ = ue.auswerten(eingabe(zert_ablauf=None, zert_fehler="Datei fehlt"), {}, KONF, JETZT)
pruefe(ids(s).get("zert") == "warnung", "unlesbares Zertifikat: Warnung")
# echtes openssl: ein Zertifikat mit 10 Tagen Laufzeit
tmp = Path(tempfile.mkdtemp(prefix="ueberw_"))
try:
    crt = tmp / "s.crt"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "10",
                        "-subj", "/CN=probe", "-keyout", str(tmp / "s.key"), "-out", str(crt)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("  HINWEIS openssl nicht nutzbar – Zertifikatslesen nicht geprueft")
    else:
        ab, grund = ue._zert_ablauf(str(crt))
        pruefe(ab is not None and abs((ab - time.time()) / 86400 - 10) < 0.1,
               "openssl: Ablauf eines 10-Tage-Zertifikats gelesen (%s)" % (grund or "ok"))
        ab2, grund2 = ue._zert_ablauf(str(tmp / "fehlt.crt"))
        pruefe(ab2 is None and "fehlt" in grund2, "fehlende Datei: Grund statt Ablauf")

    # ── 6. Ereignisse ueber Laeufe ────────────────────────────────────────────
    print("[6] Ereignisse bleiben 24 h")
    FEHL = "Invalid user x from 198.51.100.4 port %d"
    s1, _ = ue.auswerten(eingabe(ssh=j(FEHL % 1)), {}, KONF, JETZT)
    pruefe(ids(s1).get("ssh") == "warnung", "eine Fehlanmeldung: Warnung")
    s2, _ = ue.auswerten(eingabe(ssh=[]), s1, KONF, JETZT + 23 * 3600)
    pruefe(ids(s2).get("ssh") == "warnung", "nach 23 h noch sichtbar")
    s3, _ = ue.auswerten(eingabe(ssh=[]), s2, KONF, JETZT + 25 * 3600)
    pruefe("ssh" not in ids(s3), "nach 25 h verschwunden")
    s4, _ = ue.auswerten(eingabe(ssh=j(FEHL % 1)), s1, KONF, JETZT + 300)
    pruefe(s4["befunde"][0]["werte"]["anzahl"] == 1,
           "dieselbe Verbindung im naechsten Lauf erneut gelesen: nicht doppelt gezaehlt")
    n_alarm = int(float(KONF["SSH_ALARM"]))
    s5, _ = ue.auswerten(eingabe(ssh=j(*[FEHL % (100 + i) for i in range(n_alarm)])), {}, KONF, JETZT)
    pruefe(ids(s5).get("ssh") == "alarm", "%d Fehlversuche in einem Lauf: Alarm" % n_alarm)
    pruefe(s5["cursor"] == {"ssh": "c1", "kern": "k1"}, "Journal-Cursor wird fortgeschrieben")
    # Verlauf fuer das Aufklappen am Zahnrad: je Lauf ein Eintrag, juengster zuerst
    sv = s1
    for i in range(ue.VERLAUF_MAX + 2):
        sv, _ = ue.auswerten(eingabe(ssh=j(FEHL % (500 + i), "Invalid user y from 203.0.113.%d port %d" % (i, 600 + i))),
                             sv, KONF, JETZT + 300 * (i + 1))
    wv = ([b for b in sv["befunde"] if b["id"] == "ssh"] or [{}])[0].get("werte", {})
    vl = wv.get("verlauf") or []
    pruefe(len(vl) == ue.VERLAUF_MAX and wv.get("verlauf_gesamt") == ue.VERLAUF_MAX + 3,
           "Verlauf gedeckelt auf VERLAUF_MAX, Gesamtzahl der Laeufe genannt (%d/%s)" % (len(vl), wv.get("verlauf_gesamt")))
    pruefe(bool(vl) and vl[0].get("zeit", 0) > vl[-1].get("zeit", 0) and vl[0].get("anzahl") == 2
           and "203.0.113.%d" % (ue.VERLAUF_MAX + 1) in vl[0].get("ips", []),
           "juengster Lauf zuerst, mit Anzahl und allen Quelladressen %s" % str(vl[:1]))

    # ── 6b. Zuruecksetzen der SSH-Fehlanmeldungen (Betreiberentscheid 2026-11-29) ──
    print("[6b] SSH-Fehlanmeldungen zuruecksetzen")
    if not (callable(getattr(ue, "quittieren", None)) and callable(getattr(ue, "_gesperrt", None))):
        pruefe(False, "quittieren/_gesperrt fehlen")
    else:
        gemeldet = []
        ue.melden = lambda m: gemeldet.extend(m)      # kein echtes syslog im Test
        qd = tmp / "q" / "zustand.json"
        qd.parent.mkdir()
        aus = {"jarvis.service": {"enabled": "enabled", "active": "inactive"}}
        ZWEI = j(FEHL % 801, FEHL % 802)
        q1, _ = ue.auswerten(eingabe(ssh=ZWEI, dienste=aus), {}, KONF, JETZT)
        ue.schreiben(q1, qd)
        # Positivkontrolle: vorher steht der SSH-Befund da (sonst waere "weg" trivial)
        pruefe(ids(q1).get("ssh") == "warnung" and ids(q1).get("dienst:jarvis.service") == "alarm"
               and any(e.get("art") == "ssh" for e in q1["ereignisse"]),
               "Positivkontrolle: SSH-Warnung und ein Dienst-Alarm stehen im Zustand")
        roh_vorher = qd.read_text(encoding="utf-8")
        try:
            r = ue.quittieren("dienst:jarvis.service", "admin", qd, jetzt=JETZT + 60)
        except Exception as e:      # noqa: BLE001 – eine Ausnahme ist hier ein Befund, kein Abbruch
            r = {"ok": "Ausnahme %s" % e.__class__.__name__}
        pruefe(r.get("ok") is False and qd.read_text(encoding="utf-8") == roh_vorher and not gemeldet,
               "ein ZUSTANDS-Befund (Dienst aus) laesst sich nicht zuruecksetzen, Datei unveraendert")
        r = ue.quittieren("ssh", "ad<min>", qd, jetzt=JETZT + 60)
        qz = json.loads(qd.read_text(encoding="utf-8"))
        pruefe(r.get("ok") is True and r.get("entfernt") == 2, "zurueckgesetzt, Anzahl genannt (%s)" % r)
        pruefe("ssh" not in ids(qz) and not any(e.get("art") == "ssh" for e in qz["ereignisse"]),
               "SSH-Befund und SSH-Ereignisse sind weg")
        pruefe(ids(qz).get("dienst:jarvis.service") == "alarm" and qz["stufe"] == "alarm",
               "andere Befunde bleiben, Stufe neu berechnet")
        pruefe(qz["ssh_gezaehlt"] == q1["ssh_gezaehlt"] and qz["cursor"] == q1["cursor"],
               "Zaehlschluessel und Journal-Cursor bleiben (derselbe Versuch zaehlt nicht erneut)")
        qq = (qz.get("quittiert") or {}).get("ssh") or {}
        pruefe(qq.get("zeit") == JETZT + 60 and qq.get("anzahl") == 2 and qq.get("wer") == "ad_min_",
               "Quittung im Zustand: Zeit, Anzahl, Konto (Sonderzeichen ersetzt) %s" % qq)
        pruefe(len(gemeldet) == 1 and gemeldet[0][0] == "quittiert"
               and gemeldet[0][1].startswith("B13 QUITTIERT ssh: ") and "ad_min_" in gemeldet[0][1],
               "Journal: genau eine Zeile 'B13 QUITTIERT ssh: … zurueckgesetzt von <konto>'")
        gemeldet.clear()
        q2, m2 = ue.auswerten(eingabe(ssh=ZWEI, dienste=aus), qz, KONF, JETZT + 300)
        pruefe("ssh" not in ids(q2) and not [m for m in m2 if " ssh:" in m[1]],
               "naechster Lauf liest dieselben Versuche: kein neuer Befund, kein BEHOBEN")
        q3, _ = ue.auswerten(eingabe(ssh=j(FEHL % 900, t=JETZT + 500), dienste=aus), q2, KONF, JETZT + 600)
        w3 = ([b for b in q3["befunde"] if b["id"] == "ssh"] or [{}])[0].get("werte", {})
        pruefe(ids(q3).get("ssh") == "warnung" and w3.get("anzahl") == 1,
               "ein Versuch NACH der Ruecksetzung erscheint sofort wieder (nur dieser)")
        # Ein Lauf, der VOR der Ruecksetzung gelesen hat, darf die alten Ereignisse
        # nicht zurueckbringen: die Quittung filtert sie (die Sperre verhindert den Fall).
        alt_mit = dict(q1, quittiert={"ssh": {"zeit": JETZT + 60, "wer": "admin", "anzahl": 2}})
        q4, _ = ue.auswerten(eingabe(dienste=aus), alt_mit, KONF, JETZT + 300)
        pruefe("ssh" not in ids(q4), "Ereignisse vor der Quittung zaehlen nicht mehr, auch wenn sie noch im Zustand stehen")
        q5, _ = ue.auswerten(eingabe(dienste=aus), q2, KONF, JETZT + 60 + ue.HALTE_S + 1)
        pruefe("ssh" not in (q5.get("quittiert") or {}), "Quittung faellt nach HALTE_S weg")
        # Nur der SSH-Befund war eine Warnung: danach muss die Stufe sinken
        nur = tmp / "q2" / "zustand.json"; nur.parent.mkdir()
        n1, _ = ue.auswerten(eingabe(ssh=j(FEHL % 950)), {}, KONF, JETZT)
        ue.schreiben(n1, nur)
        ue.quittieren("ssh", "admin", nur, jetzt=JETZT + 60)
        nz = json.loads(nur.read_text(encoding="utf-8"))
        pruefe(n1["stufe"] == "warnung" and nz["stufe"] == "ok",
               "nur SSH-Warnung: Stufe danach ok (%s -> %s)" % (n1["stufe"], nz["stufe"]))
        gemeldet.clear()
        rl = ue.lesen(qd, jetzt=JETZT + 120, start=START)
        pruefe((rl.get("quittiert") or {}).get("ssh", {}).get("wer") == "ad_min_"
               and set(rl["quittiert"]["ssh"]) == {"zeit", "wer", "anzahl"},
               "lesen liefert die letzte Ruecksetzung (nur Zeit, Konto, Anzahl)")
        # Sperre: haelt ein Lauf den Zustand, wartet die Ruecksetzung und gibt auf
        ue.schreiben(q1, qd)
        roh = qd.read_text(encoding="utf-8")
        alt_s = ue.SPERRE_S
        ue.SPERRE_S = 0.4
        try:
            with ue._gesperrt(qd):
                t0 = time.monotonic()
                rg = ue.quittieren("ssh", "admin", qd, jetzt=JETZT + 60)
                gewartet = time.monotonic() - t0
        finally:
            ue.SPERRE_S = alt_s
        pruefe(rg.get("ok") is False and qd.read_text(encoding="utf-8") == roh and gewartet >= 0.35,
               "gesperrter Zustand: Ruecksetzung wartet, gibt auf und schreibt nichts (%.2f s)" % gewartet)
        # Der Lauf nimmt die Sperre vom Lesen bis zum Schreiben (Syntaxbaum)
        lf = next((n for n in ast.walk(baum) if isinstance(n, ast.FunctionDef) and n.name == "lauf"), None)
        mit = [w for w in ast.walk(lf) if isinstance(w, ast.With)] if lf else []
        def _ruft(knoten, name):
            return any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == name for c in ast.walk(knoten))
        pruefe(any(any(isinstance(i.context_expr, ast.Call) and getattr(i.context_expr.func, "id", "") == "_gesperrt"
                       for i in w.items) and _ruft(w, "_lesen_roh") and _ruft(w, "schreiben") for w in mit),
               "lauf(): Lesen und Schreiben des Zustands unter _gesperrt")

        # ── 6b2. Warnungen des Ausgangsfilters (DEV 2026-12-03: standen nach dem
        #         Freigeben bis zu 24 h am Zahnrad) ──
        print("[6b2] Ausgangsfilter-Warnungen zuruecksetzen")
        AUSZ = "nft-aus-drop: IN= OUT=eth0 SRC=192.0.2.1 DST=%s PROTO=TCP SPT=1 DPT=443 UID=%s GID=0"
        ad = tmp / "qa" / "zustand.json"
        ad.parent.mkdir()
        alt_datei, ue.ZUSTAND_DATEI = ue.ZUSTAND_DATEI, ad
        try:
            r0 = ue.ausgang_quittieren("admin")
            pruefe(r0.get("ok") is True and r0.get("entfernt") == 0 and not ad.exists(),
                   "ohne Ueberwachung: nichts zu tun, kein Zustand angelegt")
            a1, _ = ue.auswerten(eingabe(ssh=ZWEI, kern=j(AUSZ % ("203.0.113.5", 0), AUSZ % ("203.0.113.6", 1001)),
                                         ausgang_sperre=True), {}, KONF, JETZT)
            ue.schreiben(a1, ad)
            pruefe(ids(a1).get("aus_drop") == "warnung" and ids(a1).get("aus_dienst") == "alarm",
                   "Positivkontrolle: beide Befunde des Ausgangsfilters stehen im Zustand %s" % ids(a1))
            gemeldet.clear()
            ra = ue.ausgang_quittieren("admin")
            az = json.loads(ad.read_text(encoding="utf-8"))
            pruefe(ra.get("ok") is True and ra.get("entfernt") == 2 and "aus_drop" not in ids(az)
                   and "aus_dienst" not in ids(az) and ids(az).get("ssh") == "warnung",
                   "beide weg, Anzahl genannt, SSH-Warnung bleibt (%s %s)" % (ra, ids(az)))
            pruefe(sorted(m[1].split(":")[0] for m in gemeldet) == ["B13 QUITTIERT aus_dienst", "B13 QUITTIERT aus_drop"],
                   "Journal: je Befund eine Zeile")
            qz2 = float(((az.get("quittiert") or {}).get("aus_drop") or {}).get("zeit") or 0)
            def spaeter(t):
                return ue.auswerten(eingabe(kern=j(AUSZ % ("203.0.113.5", 0), t=t), ausgang_sperre=True),
                                    az, KONF, qz2 + 200)[0]
            pruefe(qz2 > 0 and "aus_drop" not in ids(spaeter(qz2 - 30)),
                   "vor der Ruecksetzung verworfen, erst danach gelesen: kommt nicht wieder")
            pruefe(ids(spaeter(qz2 + 30)).get("aus_drop") == "warnung",
                   "nach der Ruecksetzung verworfen: erscheint sofort wieder")
        finally:
            ue.ZUSTAND_DATEI = alt_datei

        # ── 6b3. Warnungen zu 80/443 von ausserhalb der Freigabe (seit 2026-12-17:
        #         "nicht moeglich, Zahnrad-Warnungen zurueckzusetzen") ──
        print("[6b3] Dienst-Netze-Warnungen zuruecksetzen")
        DFZ = ("nft-dienst-fremd: IN=eth0 OUT= SRC=%s DST=192.0.2.1 LEN=60 PROTO=TCP SPT=5000 DPT=443")
        INZ = ("nft-in-drop: IN=eth0 OUT= SRC=%s DST=192.0.2.1 LEN=60 PROTO=TCP SPT=5000 DPT=443")
        dd = tmp / "qd" / "zustand.json"
        dd.parent.mkdir()
        alt_datei, ue.ZUSTAND_DATEI = ue.ZUSTAND_DATEI, dd
        try:
            r0 = ue.dienst_quittieren("admin") if callable(getattr(ue, "dienst_quittieren", None)) else {}
            pruefe(r0.get("ok") is True and r0.get("entfernt") == 0 and not dd.exists(),
                   "ohne Ueberwachung: nichts zu tun, kein Zustand angelegt")
            d1, _ = ue.auswerten(eingabe(ssh=ZWEI, kern=j(DFZ % "198.51.100.7", DFZ % "203.0.113.4", INZ % "198.51.100.9"),
                                         dienst_freigabe=FREI), {}, KONF, JETZT)
            ue.schreiben(d1, dd)
            pruefe(ids(d1).get("dienst_fremd") == "warnung" and ids(d1).get("dienst_gesperrt") == "warnung",
                   "Positivkontrolle: beide Dienst-Befunde stehen im Zustand %s" % ids(d1))
            gemeldet.clear()
            try:
                rd = ue.dienst_quittieren("admin")
            except Exception as e:      # noqa: BLE001 – eine Ausnahme ist hier ein Befund
                rd = {"ok": "Ausnahme %s" % e.__class__.__name__}
            dz = json.loads(dd.read_text(encoding="utf-8"))
            pruefe(rd.get("ok") is True and rd.get("entfernt") == 3 and "dienst_fremd" not in ids(dz)
                   and "dienst_gesperrt" not in ids(dz) and ids(dz).get("ssh") == "warnung",
                   "beide weg, Anzahl genannt, SSH-Warnung bleibt (%s %s)" % (rd, ids(dz)))
            pruefe(sorted(m[1].split(":")[0] for m in gemeldet)
                   == ["B13 QUITTIERT dienst_fremd", "B13 QUITTIERT dienst_gesperrt"],
                   "Journal: je Befund eine Zeile")
            qd2 = float(((dz.get("quittiert") or {}).get("dienst_fremd") or {}).get("zeit") or 0)
            def spaeter_d(t):
                return ue.auswerten(eingabe(kern=j(DFZ % "198.51.100.7", t=t), dienst_freigabe=FREI),
                                    dz, KONF, qd2 + 200)[0]
            pruefe(qd2 > 0 and "dienst_fremd" not in ids(spaeter_d(qd2 - 30)),
                   "vor der Ruecksetzung mitgeschrieben, erst danach gelesen: kommt nicht wieder")
            pruefe(ids(spaeter_d(qd2 + 30)).get("dienst_fremd") == "warnung",
                   "nach der Ruecksetzung zugegriffen: erscheint sofort wieder")
            rl = ue.lesen(dd, jetzt=qd2 + 60, start=START)
            pruefe((rl.get("quittiert") or {}).get("dienst_fremd", {}).get("wer") == "admin",
                   "lesen liefert die Ruecksetzung fuer die Anzeige")
        finally:
            ue.ZUSTAND_DATEI = alt_datei
        del ue.melden

    # ── 6c. Sperre: kein fremdes Konto kann den Lauf anhalten (Befund N4) ────
    print("[6c] Sperrdatei statt Verzeichnis-Sperre")
    sd = tmp / "sp" / "zustand.json"
    sd.parent.mkdir()
    sp = sd.parent / ue.SPERR_NAME
    with ue._gesperrt(sd):
        pass
    sm = sp.stat().st_mode if sp.exists() else 0
    pruefe(sp.is_file() and not sp.is_symlink() and (sm & 0o777) == 0o600,
           "Sperrdatei neben dem Zustand, gewoehnliche Datei, 0600 (%s)" % oct(sm & 0o777))
    # Nachstellung des Befunds: ein anderer Prozess haelt flock auf das VERZEICHNIS
    halter = subprocess.Popen([sys.executable, "-c",
        "import fcntl,os,sys,time\n"
        "fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY)\n"
        "fcntl.flock(fd,fcntl.LOCK_EX)\nprint('haelt',flush=True)\ntime.sleep(30)\n", str(sd.parent)],
        stdout=subprocess.PIPE, text=True)
    try:
        bereit = halter.stdout.readline().strip() == "haelt"
        import fcntl as _f
        _fd = os.open(sd.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            _f.flock(_fd, _f.LOCK_EX | _f.LOCK_NB)
            gehalten = False
        except BlockingIOError:
            gehalten = True
        finally:
            os.close(_fd)
        if not (bereit and gehalten):
            abbruch("Positivkontrolle: fremder Prozess haelt die Verzeichnis-Sperre nicht – 6c waere trivial")
        pruefe(True, "Positivkontrolle: fremder Prozess haelt flock auf das Zustandsverzeichnis")
        try:
            with ue._gesperrt(sd, warten_s=0.4):
                frei = True
        except Exception as e:      # noqa: BLE001
            frei = "Ausnahme %s" % e
        pruefe(frei is True, "Verzeichnis-Sperre eines Fremden haelt Lauf/Ruecksetzung NICHT an (%s)" % frei)
    finally:
        halter.kill()
        halter.wait()
    # Sperrdatei als Symlink: nicht folgen, sondern abbrechen
    sp.unlink()
    ziel = tmp / "sp_ziel"
    ziel.write_text("")
    sp.symlink_to(ziel)
    try:
        with ue._gesperrt(sd, warten_s=0.1):
            r = "gesperrt"
    except ue.SperreFehler:
        r = "SperreFehler"
    except Exception as e:      # noqa: BLE001
        r = "Ausnahme %s" % e.__class__.__name__
    pruefe(r == "SperreFehler", "Sperrdatei als Symlink: SperreFehler (%s)" % r)
    sp.unlink()
    # Zu weite Rechte einer vorhandenen Datei werden zurueckgenommen
    sp.write_text("")
    os.chmod(sp, 0o666)
    with ue._gesperrt(sd):
        pass
    pruefe((sp.stat().st_mode & 0o777) == 0o600, "vorhandene Sperrdatei mit 0666 -> 0600")
    # Fremd beschreibbarer Ordner: abbrechen (die Datei liesse sich tauschen)
    os.chmod(sd.parent, 0o777)
    try:
        with ue._gesperrt(sd, warten_s=0.1):
            r = "gesperrt"
    except ue.SperreFehler:
        r = "SperreFehler"
    finally:
        os.chmod(sd.parent, 0o755)
    pruefe(r == "SperreFehler", "fremd beschreibbarer Ordner: SperreFehler (%s)" % r)
    # Lauf bei gehaltener Sperre: Alarm in Journal und Mail, Exit 1, kein Wurf
    gemeldet, gemailt = [], []
    # [6b] entfernt ``melden`` am Ende per del – vorher/nachher genau so herstellen
    alt = {n: ue.__dict__.get(n) for n in ("melden", "mail_melden", "SPERRE_S", "konf_laden")}
    ue.melden = lambda m: gemeldet.extend(m)
    ue.mail_melden = lambda m, *a, **k: gemailt.extend(m)
    ue.SPERRE_S = 0.3
    ue.konf_laden = lambda: dict(KONF)
    try:
        with ue._gesperrt(sd):
            try:
                rc = ue.lauf(sd)
            except Exception as e:      # noqa: BLE001
                rc = "Ausnahme %s" % e.__class__.__name__
    finally:
        for n, v in alt.items():
            if v is None:
                ue.__dict__.pop(n, None)
            else:
                setattr(ue, n, v)
    pruefe(rc == 1, "Lauf bei gehaltener Sperre: Exit 1 statt Stacktrace (%s)" % rc)
    pruefe(len(gemeldet) == 1 and gemeldet[0][0] == "alarm" and gemeldet[0][1].startswith("B13 ALARM sperre: "),
           "Journal: 'B13 ALARM sperre: …' %s" % gemeldet)
    pruefe(gemailt == gemeldet and bool(gemailt), "derselbe Alarm geht per Mail hinaus")
    pruefe(not sd.exists(), "nichts geschrieben, solange die Sperre gehalten wird")

    # ── 7. Meldungen nur bei Aenderung ────────────────────────────────────────
    print("[7] Journal-Meldungen")
    aus = {"jarvis.service": {"enabled": "enabled", "active": "inactive"}}
    a1, m1 = ue.auswerten(eingabe(dienste=aus), {}, KONF, JETZT)
    pruefe(len(m1) == 1 and m1[0][0] == "alarm" and m1[0][1].startswith("B13 ALARM dienst:jarvis.service"),
           "neuer Alarm: genau eine Meldung 'B13 ALARM …'")
    a2, m2 = ue.auswerten(eingabe(dienste=aus), a1, KONF, JETZT + 300)
    pruefe(m2 == [], "gleicher Alarm im naechsten Lauf: keine Meldung")
    pruefe(a2["befunde"][0]["seit"] == JETZT, "'seit' bleibt der erste Zeitpunkt")
    a3, m3 = ue.auswerten(eingabe(dienste=aus), a2, KONF, JETZT + ue.ERINNERN_S + 1)
    pruefe(len(m3) == 1 and m3[0][0] == "alarm", "anhaltender Alarm: Erinnerung nach ERINNERN_S")
    a4, m4 = ue.auswerten(eingabe(), a3, KONF, JETZT + ue.ERINNERN_S + 400)
    pruefe(len(m4) == 1 and m4[0][0] == "behoben" and m4[0][1].startswith("B13 BEHOBEN dienst:jarvis.service"),
           "Alarm vorbei: eine Meldung 'B13 BEHOBEN …'")
    _, m5 = ue.auswerten(eingabe(kern=j(OUT % (996, 996))), {}, KONF, JETZT)
    pruefe(m5 == [], "ein Hinweis (Sandbox) erzeugt keine Journalzeile")

    # ── 8. Lesen fuer die Oberflaeche ─────────────────────────────────────────
    print("[8] Lesen")
    zd = tmp / "zustand.json"
    r0 = ue.lesen(zd, jetzt=JETZT, start=START)
    pruefe(r0["eingerichtet"] is False and r0["stufe"] == "ok", "ohne Datei: nicht eingerichtet, kein Alarm")
    ue.schreiben(a1, zd)
    r1 = ue.lesen(zd, jetzt=JETZT + 60, start=START)
    pruefe(r1["stufe"] == "alarm" and not r1["veraltet"] and r1["befunde"][0]["id"] == "dienst:jarvis.service",
           "frischer Zustand: Stufe und Befunde der Datei")
    pruefe("ssh_gezaehlt" not in r1 and "cursor" not in r1 and "gemeldet" not in r1["befunde"][0],
           "Oberflaeche bekommt keine Interna (Cursor, Zaehlschluessel)")
    ue.schreiben(leer, zd)
    r2 = ue.lesen(zd, jetzt=JETZT + ue.VERALTET_S + 60, start=START)
    pruefe(r2["stufe"] == "warnung" and r2["veraltet"] and r2["befunde"][0]["id"] == "veraltet",
           "stehengebliebener Waechter (Zustand aelter als VERALTET_S): Warnung, nicht 'alles gut'")
    pruefe(ue.VERALTET_S <= 3 * ue.TAKT_S + 60, "VERALTET_S liegt bei hoechstens drei Takten")
    zd.write_text("kaputt", encoding="utf-8")
    pruefe(ue.lesen(zd, jetzt=JETZT, start=START)["stufe"] == "warnung", "unlesbarer Zustand: Warnung")

    # ── 8b. Zustand von vor dem Systemstart (ISO-Testserver 2026-12-08) ──────
    print("[8b] Stand vor dem Neustart")
    ue.schreiben(a1, zd)                       # letzter Lauf: JETZT, ein Alarm
    zeit_a1 = json.loads(zd.read_text(encoding="utf-8"))["zeit"]
    pruefe(zeit_a1 == JETZT, "Positivkontrolle: Zustand traegt den Laufzeitpunkt JETZT")
    rv = ue.lesen(zd, jetzt=JETZT + 120, start=JETZT + 60)
    pruefe(rv["vor_neustart"] is True and rv["befunde"]
           and all(b.get("vor_neustart") is True for b in rv["befunde"]),
           "Lauf vor dem Start: Antwort und JEDER Befund tragen vor_neustart")
    pruefe(rv["stufe"] == "alarm" and rv["befunde"][0]["id"] == "dienst:jarvis.service",
           "Lauf vor dem Start: Befunde bleiben sichtbar, Stufe unveraendert (gekennzeichnet, nicht versteckt)")
    rn = ue.lesen(zd, jetzt=JETZT + 120, start=JETZT - 60)
    pruefe(rn["vor_neustart"] is False and not any("vor_neustart" in b for b in rn["befunde"]),
           "Lauf nach dem Start: keine Kennzeichnung")
    rg = ue.lesen(zd, jetzt=JETZT + 120, start=JETZT)
    pruefe(rg["vor_neustart"] is False, "Lauf genau beim Start: gilt als aktuell (nur echt AELTER zaehlt)")
    # Lange abgeschaltet: der alte Stand ist Stunden alt, der erste Lauf nach dem
    # Start aber noch nicht faellig – das ist kein stehender Waechter.
    s_lang = JETZT + 3600
    rl1 = ue.lesen(zd, jetzt=s_lang + 120, start=s_lang)
    pruefe(not rl1["veraltet"] and not any(b["id"] == "veraltet" for b in rl1["befunde"]),
           "nach langer Abschaltung, kurz nach dem Start: KEIN 'Ueberwachung laeuft nicht'")
    rl2 = ue.lesen(zd, jetzt=s_lang + ue.VERALTET_S + 60, start=s_lang)
    pruefe(rl2["veraltet"] and rl2["befunde"][0]["id"] == "veraltet" and rl2["stufe"] == "alarm",
           "seit dem Start laenger als VERALTET_S kein Lauf: Waechter steht, Warnung wie sonst")
    st = tmp / "stat"
    st.write_text("cpu  1 2 3\nbtime 1796717000\nprocesses 9\n", encoding="ascii")
    pruefe(ue._systemstart(st) == 1796717000.0, "Systemstart aus btime gelesen")
    st.write_text("cpu  1 2 3\n", encoding="ascii")
    pruefe(ue._systemstart(st) is None and ue._systemstart(tmp / "fehlt") is None,
           "ohne btime / ohne Datei: unbekannt (None), kein Wurf")
    pruefe(isinstance(ue.lesen(zd, jetzt=JETZT + 60).get("vor_neustart"), bool),
           "ohne start-Angabe: echter Systemstart, Antwort traegt vor_neustart als bool")

    # ── 9. Schreiben ─────────────────────────────────────────────────────────
    print("[9] Schreiben")
    ue.schreiben(a1, zd)
    pruefe(json.loads(zd.read_text(encoding="utf-8"))["stufe"] == "alarm", "Zustand geschrieben")
    pruefe(not list(tmp.glob("*.tmp")), "keine Zwischendatei liegen geblieben")
    pruefe(zd.stat().st_mode & 0o007 == 0, "Datei fuer andere nicht lesbar (Sandbox-Benutzer)")

    # ── 10. Konfiguration ─────────────────────────────────────────────────────
    print("[10] Konfiguration")
    kd = tmp / "ueberwachung.conf"
    kd.write_text('PLATZ_ALARM="50"\n', encoding="utf-8")
    # 0644 ausdruecklich: mit umask 002 waere die Datei gruppenbeschreibbar und
    # fiele schon an der MODUS-Pruefung durch – die Eigentuemer-Pruefung bliebe
    # dann ungemessen (Gegenprobe "fremde Datei wird gelesen" war stumm).
    kd.chmod(0o644)
    k = ue.konf_laden(kd)
    if os.geteuid() == 0:
        print("  HINWEIS als root: die Schranke 'fremde Datei' ist so nicht messbar")
    else:
        pruefe(k["PLATZ_ALARM"] == ue.VORGABE["PLATZ_ALARM"] and k.get("_konf_fehler"),
               "nicht root-eigene Datei wird ignoriert und gemeldet")
        s, _ = ue.auswerten(eingabe(), {}, k, JETZT)
        pruefe(ids(s).get("konf") == "warnung", "ignorierte Konfiguration ist eine Warnung")
    pruefe(ue.konf_laden(tmp / "fehlt.conf") == ue.VORGABE, "ohne Datei: Vorgaben")

    # ── 11. Aufruf ────────────────────────────────────────────────────────────
    print("[11] Aufruf")
    if os.geteuid() != 0:
        r = subprocess.run([sys.executable, "-I", str(MOD), "--lauf"], capture_output=True, text=True)
        pruefe(r.returncode == 2 and "root" in r.stderr, "--lauf ohne root: Exit 2")
    r = subprocess.run([sys.executable, "-I", str(MOD), "--unsinn"], capture_output=True, text=True)
    pruefe(r.returncode == 2, "unbekannter Aufruf: Exit 2")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ── 12. Units im Haertungsskript ─────────────────────────────────────────────
print("[12] Units (system_haertung.sh)")
sk = SKRIPT.read_text(encoding="utf-8")
m = re.search(r'^UEBERW_PROG="([^"]+)"', sk, re.M)
prog = m.group(1) if m else ""
pruefe(prog.startswith("/usr/local/lib/jarvis-broker/") and prog.endswith("/ueberwachung.py"),
       "Programm aus der ROOT-EIGENEN Broker-Kopie, nicht aus /opt/jarvis (K1): %s" % prog)
svc = re.search(r'^UEBERW_SERVICE="([^"]*)"', sk, re.M)
svc = svc.group(1) if svc else ""
for zeile in ("ExecStart=/usr/bin/python3 -I $UEBERW_PROG --lauf", "Type=oneshot", "PrivateNetwork=yes",
              "ProtectSystem=strict", "NoNewPrivileges=yes", "StateDirectory=jarvis-ueberwachung"):
    pruefe(zeile in svc.splitlines(), "Service: %s" % zeile)
pruefe("/opt/jarvis" not in svc, "Service verweist nirgends auf /opt/jarvis")
tim = re.search(r"^UEBERW_TIMER='([^']*)'", sk, re.M)
tim = tim.group(1) if tim else ""
pruefe("OnUnitActiveSec=5min" in tim.splitlines() and "WantedBy=timers.target" in tim.splitlines(),
       "Timer: alle 5 Minuten, in timers.target")
pruefe(str(ue.TAKT_S // 60) + "min" in tim, "Takt im Modul (TAKT_S) passt zum Timer")
ziele = re.search(r'^ZIELE="\n(.*?)^"', sk, re.S | re.M)
ziele = ziele.group(1) if ziele else ""
pruefe("etc/systemd/system/jarvis-ueberwachung.service|0644|UEBERW_SERVICE" in ziele
       and "etc/systemd/system/jarvis-ueberwachung.timer|0644|UEBERW_TIMER" in ziele,
       "beide Units stehen in der ZIELE-Liste")
pruefe(re.search(r"systemctl enable --now jarvis-ueberwachung\.timer", sk) is not None,
       "--anwenden schaltet den Timer ein")
pruefe(re.search(r"is-active --quiet jarvis-ueberwachung\.timer", sk) is not None
       and "VERALTET" in sk, "--pruefen prueft Timer UND Alter des Zustands")
pruefe("/var/lib/jarvis-ueberwachung/zustand\\.json$ f VarFile" in sk,
       "AIDE fuehrt den Zustand als wechselnde Datei (sonst taeglicher Fund)")
pruefe(str(ue.ZUSTAND_DATEI).startswith("/var/lib/jarvis-ueberwachung/"),
       "Zustandsdatei liegt im StateDirectory der Unit")

# ── 13. Endpunkt ─────────────────────────────────────────────────────────────
print("[13] Endpunkt")
mb = ast.parse(MAIN.read_text(encoding="utf-8"))
fn = None
for n in ast.walk(mb):
    if isinstance(n, ast.AsyncFunctionDef):
        for dek in n.decorator_list:
            if isinstance(dek, ast.Call) and getattr(dek.func, "attr", "") == "get" and dek.args \
                    and isinstance(dek.args[0], ast.Constant) and dek.args[0].value == "/api/system/ueberwachung":
                fn = n
pruefe(fn is not None, "GET /api/system/ueberwachung existiert")
if fn is not None:
    deps = [d for d in fn.args.defaults if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends"]
    pruefe(any(isinstance(d.args[0], ast.Name) and d.args[0].id == "require_local_auth" for d in deps if d.args),
           "nur fuer Administratoren (Depends(require_local_auth))")
    aufrufe = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]
    pruefe(any(getattr(c.func, "attr", "") == "to_thread" and c.args
               and getattr(c.args[0], "attr", "") == "lesen" for c in aufrufe),
           "liest ueber asyncio.to_thread(<ueberwachung>.lesen)")

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
