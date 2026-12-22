#!/usr/bin/env python3
"""Waechter: Ausgangsfilter aus der Oberflaeche (backend/broker/ausgang.py + meta.py).

Zusagen:
  [1] Lesen fuer die Anzeige: ``freigaben_lesen`` zerlegt Modus und Freigaben,
      Kommentare zaehlen nicht; ``treffer_lesen`` zaehlt Protokollzeilen je
      Wirkung/Benutzer/Protokoll/Ziel/Port, nennt den Kontonamen zur uid,
      sortiert nach Anzahl und uebergeht fremde Zeilen.
  [1b] Blockaden (``blockiere``, seit 2026-12-06): getrennt von den Freigaben
      gelesen, ``pruefen`` zaehlt ihre Regeln eigens (``blockaden``).
  [2] Pruefen geht durch das ECHTE ``ausgang.sh --zeigen`` an einer
      Wegwerf-Kopie: ein guter Text ist gueltig (mit Regelzahl), ein schlechter
      nennt Zeile und Grund – und die gespeicherte Konfiguration bleibt
      unberuehrt. Ueberlange Texte werden vorher abgewiesen.
  [3] Speichern: schreibt 0600 erst NACH der Pruefung, wendet an (nft -f,
      Boot-Unit). Ein ungueltiger Text schreibt nichts und ruft nft nicht.
      Scheitert das Anwenden, kommt der alte Text Byte fuer Byte zurueck (bzw.
      die Datei verschwindet, wenn es keine gab) und die Antwort sagt
      ``zurueck``.
  [4] Freigabe-Code (meta.py): speichern und entfernen nur mit gueltigem
      Code, pruefen ohne; jede Entscheidung steht im Audit.
  [4b] Warnung am Zahnrad (DEV 2026-12-03): zuruecksetzen OHNE Code
      (Betreiberentscheid), auditiert;
      ein gelungenes Speichern nimmt sie mit weg, ein gescheitertes nicht.
  [5] Status: Konfiguration, Gueltigkeit, geladen/Policy, Unit und Treffer;
      "Protokoll nicht lesbar" ist etwas anderes als "keine Zeilen".
  [5b] Namen: zu jedem Ziel die gefragten DNS-Namen, zu jedem freigegebenen Namen die
      Adressen des geladenen Satzes; der Dienst dafuer wird eingerichtet, beim
      Speichern nur benachrichtigt (nicht neu gestartet) und beim Ausschalten entfernt.
      Beim Laden kommen bekannte Adressen mit, gespeichert wird der Satz ohne sie.
  [5c] Umbenennen (2026-12-08): ``ausgang.sh --umbenennen`` haelt den Dienst unter dem
      alten Namen an und entfernt ihn, BEVOR der neue startet; eingerichtet wird der
      neue nur, wenn der Filter gespeichert ist; ohne alte Einheit passiert nichts.
  [6] AIDE: beide Dateien stehen im Register ``eigene_dateien.PFADE`` (sonst
      ist jede Bearbeitung in der Oberflaeche ein Befund).

  [0] Positivkontrolle: das echte Skript laeuft im Sandkasten (``--zeigen``
      mit lokalen Konten liefert einen Satz). Sonst Exit 2.

``backend.config`` wird nicht importiert. Fuer die Gegenprobe:
JARVIS_AUSGANG_BROKER_PRUEFLING / JARVIS_AUSGANG_META_PRUEFLING zeigen auf Kopien
von ausgang.py bzw. meta.py.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PRUEFLING = Path(os.environ.get("JARVIS_AUSGANG_BROKER_PRUEFLING") or ROOT / "backend" / "broker" / "ausgang.py")
META = Path(os.environ.get("JARVIS_AUSGANG_META_PRUEFLING") or ROOT / "backend" / "broker" / "meta.py")
OK = FAIL = 0


def check(name: str, bed: bool, detail="") -> None:
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:300]}" if detail != "" else ""))


def abbruch(grund: str) -> None:
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


# ── Sandkasten ────────────────────────────────────────────────────────────────
SK = Path(tempfile.mkdtemp(prefix="jv_ausgang_broker_"))
BIN = SK / "bin"
LOG = SK / "aufrufe.log"
for d in (BIN, SK / "etc", SK / "units"):
    d.mkdir(parents=True)

# nft: -c prueft (Fehler per Marke), -f laedt und merkt die Policy,
# list chain zeigt sie, delete nimmt sie weg
(BIN / "nft").write_text(f"""#!/bin/sh
printf 'nft %s\\n' "$*" >> "{LOG}"
if [ "$1" = "-c" ]; then [ -f "{SK}/nft_c_fehler" ] && exit 1; exit 0; fi
if [ "$1" = "-f" ]; then
    [ -f "{SK}/nft_f_fehler" ] && {{ echo "nft: Fehler beim Laden" >&2; exit 1; }}
    cp "$2" "{SK}/geladen_satz"
    grep -o 'policy [a-z]*' "$2" | head -1 > "{SK}/geladen"; exit 0
fi
if [ "$1" = "-j" ]; then cat "{SK}/nft_json" 2>/dev/null; exit 0; fi
if [ "$1" = "list" ]; then
    [ -f "{SK}/geladen" ] || exit 1
    printf 'table inet jarvis_ausgang {{\\n\\tchain out {{\\n\\t\\ttype filter hook output priority filter; %s;\\n\\t}}\\n}}\\n' "$(cat "{SK}/geladen")"
    exit 0
fi
if [ "$1" = "delete" ]; then rm -f "{SK}/geladen"; exit 0; fi
exit 0
""")
(BIN / "systemctl").write_text(f"""#!/bin/sh
printf 'systemctl %s\\n' "$*" >> "{LOG}"
case "$1" in
  is-enabled) [ -f "{SK}/units/jarvis-ausgang.service" ] && {{ echo enabled; exit 0; }}; echo not-found; exit 1;;
  daemon-reload) if [ -f "{SK}/units/jarvis-ausgang.service" ]; then touch "{SK}/unit_bekannt"; else rm -f "{SK}/unit_bekannt"; fi;;
  is-active) [ "$2" = ausgangsfilter.service ] || [ "$3" = ausgangsfilter.service ] || exit 0
             [ -f "{SK}/namen_aktiv" ] && {{ [ "$2" = --quiet ] || echo active; exit 0; }}; [ "$2" = --quiet ] || echo inactive; exit 3;;
  restart) if [ "$2" = ausgangsfilter.service ] && [ -f "{SK}/units/$2" ]; then
               touch "{SK}/namen_aktiv"
               # Warteschlange schon vom alten Dienst belegt
               [ -f "{SK}/alt_aktiv" ] && touch "{SK}/doppelt"
           fi;;
  disable) [ "$3" = ausgangsfilter.service ] && rm -f "{SK}/namen_aktiv"
           [ "$3" = jarvis-ausgang-namen.service ] && rm -f "{SK}/alt_aktiv";;
  start) [ -f "{SK}/start_kaputt" ] && exit 1
         [ "$2" = jarvis-ausgang.service ] && [ -f "{SK}/unit_bekannt" ] && [ -f "{SK}/etc/ausgang.nft" ] || exit 5
         touch "{SK}/unit_aktiv";;
esac
exit 0
""")
(BIN / "journalctl").write_text(f"""#!/bin/sh
printf 'journalctl %s\\n' "$*" >> "{LOG}"
[ -f "{SK}/journal_kaputt" ] && exit 3
[ -s "{SK}/journal" ] || exit 1
cat "{SK}/journal"
""")
# id -u ohne Namen = root (das Skript verlangt root fuer --anwenden),
# mit Namen das echte id (Konten werden wirklich aufgeloest)
(BIN / "id").write_text("""#!/bin/sh
if [ "$#" = 1 ] && [ "$1" = "-u" ]; then echo 0; exit 0; fi
exec /usr/bin/id "$@"
""")
for f in BIN.iterdir():
    f.chmod(0o755)

KONF = SK / "etc" / "ausgang.conf"
ABLAGE = SK / "etc" / "ausgang.nft"
os.environ.update({
    "PATH": f"{BIN}:/usr/bin:/bin",
    "JARVIS_AUSGANG_CONF": str(KONF),
    "JARVIS_AUSGANG_ABLAGE": str(ABLAGE),
    "JARVIS_UNIT_DIR": str(SK / "units"),
    "JARVIS_AUSGANG_NAMEN": str(SK / "namen.json"),
    "JARVIS_AUSGANG_NAMEN_MODUL": str(ROOT / "backend" / "ausgang_namen.py"),
    "JARVIS_BROKER_FREIGABE_KEY": str(SK / "etc" / "freigabe.key"),
    "JARVIS_BROKER_FREIGABE_STATE": str(SK / "etc" / "freigabe.state"),
    "JARVIS_BROKER_POLICY": str(SK / "etc" / "policy.json"),
    "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl"),
    "JARVIS_AIDE_WURZEL": str(SK / "aide"),
})

spec = importlib.util.spec_from_file_location("backend.broker.ausgang", PRUEFLING)
ag = importlib.util.module_from_spec(spec)
sys.modules["backend.broker.ausgang"] = ag
spec.loader.exec_module(ag)
spec = importlib.util.spec_from_file_location("backend.broker.meta", META)
meta = importlib.util.module_from_spec(spec)
sys.modules["backend.broker.meta"] = meta
spec.loader.exec_module(meta)
freigabe = importlib.import_module("backend.broker.freigabe")
from backend import eigene_dateien  # noqa: E402

for name, p in (("KONF", ag.KONF), ("ABLAGE", ag.ABLAGE), ("FREIGABE", freigabe.SCHLUESSEL)):
    if not str(p).startswith(str(SK)):
        abbruch(f"{name} zeigt aus dem Sandkasten: {p}")
if os.environ.get("JARVIS_AUSGANG_PRUEFLING"):     # Gegenprobe: Kopie von ausgang.sh
    ag.SKRIPT = Path(os.environ["JARVIS_AUSGANG_PRUEFLING"])
if not ag.SKRIPT.is_file():
    abbruch(f"ausgang.sh fehlt: {ag.SKRIPT}")


def log() -> str:
    return LOG.read_text() if LOG.exists() else ""


GUT = ("# Kopf\nMODUS=protokoll\n"
       "erlaube alle udp 53 192.0.2.53\n"
       "# Notiz\nerlaube root tcp 22,443 *\n"
       "erlaube nobody tcp - 198.51.100.0/24\n")
SCHLECHT = "MODUS=protokoll\nerlaube alle tcp 443 *\n"

print("[0] Positivkontrolle")
p0 = ag.pruefen(GUT)
if not p0.get("ok"):
    abbruch(f"das echte ausgang.sh nimmt einen guten Text nicht an: {p0}")
print("  OK   ausgang.sh --zeigen laeuft im Sandkasten")

print("[1] Lesen fuer die Anzeige")
z = ag.freigaben_lesen(GUT)
check("Modus und drei Freigaben, Kommentare zaehlen nicht",
      z["modus"] == "protokoll" and len(z["freigaben"]) == 3, z)
check("Felder einer Freigabe", z["freigaben"][1] == {"benutzer": "root", "proto": "tcp", "ports": "22,443",
                                                     "ziele": "*", "zeile": 5} if len(z["freigaben"]) > 1 else False, z)
check("ohne Datei: Vorgabe protokoll, keine Freigaben, keine Blockaden",
      ag.freigaben_lesen("") == {"modus": "protokoll", "freigaben": [], "blockaden": []})
check("ohne blockiere-Zeile: keine Blockaden", z.get("blockaden") == [], z)
jetzt = time.time()
zeilen = [
    f"{jetzt - 30:.6f} h kernel: nft-aus-frei: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.5 PROTO=TCP SPT=1 DPT=443 UID=0 GID=0",
    f"{jetzt - 20:.6f} h kernel: nft-aus-frei: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.5 PROTO=TCP SPT=2 DPT=443 UID=0 GID=0",
    f"{jetzt - 10:.6f} h kernel: nft-aus-drop: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.9 PROTO=UDP SPT=3 DPT=53 UID=65534 GID=65534",
    f"{jetzt - 5:.6f} h kernel: nft-aus-frei: IN= OUT=eth0 SRC=192.0.2.10 DST=224.0.0.22 PROTO=2",
    f"{jetzt:.6f} h kernel: nft-in-drop: IN=eth0 SRC=203.0.113.1 DST=192.0.2.10 PROTO=TCP DPT=22",
    "kaputt",
]
tr = ag.treffer_lesen(zeilen)
check("drei Gruppen, fremde Zeilen uebergangen", len(tr) == 3, tr)
erster = tr[0] if tr else {}
check("haeufigste zuerst, gezaehlt und mit Kontoname",
      erster.get("anzahl") == 2 and erster.get("benutzer") == "root" and erster.get("port") == "443"
      and erster.get("art") == "frei", erster)
check("zuletzt = juengste Zeile der Gruppe", abs(erster.get("zuletzt", 0) - (jetzt - 20)) < 0.01, erster)
drop = [t for t in tr if t.get("art") == "drop"]
check("verworfen getrennt gezaehlt, nobody erkannt",
      len(drop) == 1 and drop[0]["benutzer"] == "nobody" and drop[0]["proto"] == "UDP", drop)
kern = [t for t in tr if t.get("ziel") == "224.0.0.22"]
check("ohne uid: kein Kontoname", len(kern) == 1 and kern[0]["uid"] == "" and kern[0]["benutzer"] == "", kern)

print("[1b] Blockaden (blockiere, seit 2026-12-06)")
MIT_BLOCK = GUT + "# bewusst nicht\nblockiere nobody tcp 443 203.0.113.9\nblockiere alle udp - 203.0.113.0/24,*.beispiel.de\n"
zb = ag.freigaben_lesen(MIT_BLOCK)
check("Blockaden getrennt von den Freigaben gelesen",
      len(zb["freigaben"]) == 3 and len(zb.get("blockaden") or []) == 2, zb)
check("Felder einer Blockade mit Zeilennummer",
      (zb.get("blockaden") or [{}])[0] == {"benutzer": "nobody", "proto": "tcp", "ports": "443",
                                            "ziele": "203.0.113.9", "zeile": 8}, zb.get("blockaden"))
pb = ag.pruefen(MIT_BLOCK)
# 3 Freigaben = 3 Regeln; Blockaden: 1 + (Netz + Name) = 3 Regeln
check("Pruefen zaehlt Freigabe- und Blockaderegeln getrennt",
      pb.get("ok") is True and pb.get("regeln") == 3 and pb.get("blockaden") == 3, pb)
check("Pruefen ohne Blockaden: 0", p0.get("blockaden") == 0, p0)
pf = ag.pruefen("MODUS=protokoll\nblockiere alle tcp 443 *\n")
check("blockiere alle ... *: ungueltig, Grund nennt die Zeile", pf.get("ok") is False and "Zeile 2" in pf.get("meldung", ""), pf)

print("[2] Pruefen")
check("guter Text: gueltig, drei Regeln", p0.get("regeln") == 3, p0)
p = ag.pruefen(SCHLECHT)
check("schlechter Text: ungueltig, Grund nennt die Zeile", p.get("ok") is False and "Zeile 2" in p.get("meldung", ""), p)
check("Pruefen legt keine Konfiguration an", not KONF.exists())
check("ueberlang abgewiesen", ag.pruefen("erlaube alle udp 53 192.0.2.53\n" * (ag.MAX_ZEILEN + 5)).get("ok") is False)
check("kein Text abgewiesen", ag.pruefen(None).get("ok") is False)

print("[3] Speichern")
LOG.write_text("")
r = ag.speichern(SCHLECHT)
check("ungueltig: nichts geschrieben, nft nicht gerufen", r.get("ok") is False and not KONF.exists()
      and "nft -f" not in log(), r)
LOG.write_text("")
r = ag.speichern(GUT.replace("\n", "\r\n"))
check("gueltig: ok", r.get("ok") is True, r)
check("Datei = Text (Zeilenenden normiert)", KONF.is_file() and KONF.read_text() == GUT, KONF.read_text() if KONF.exists() else "")
check("Datei 0600", KONF.is_file() and stat.S_IMODE(KONF.stat().st_mode) == 0o600)
check("angewendet: nft -f und Boot-Unit", "nft -f" in log() and (SK / "units" / "jarvis-ausgang.service").is_file(), log())
check("gespeicherter Satz liegt in der Ablage", ABLAGE.is_file())
# Aktiviert, aber nie gestartet = Alarm "Dienst laeuft nicht" der Ueberwachung.
# Die Attrappe startet nur eine bekannte Unit (daemon-reload) mit abgelegtem Satz.
check("Unit laeuft nach dem Speichern (nicht nur fuer den naechsten Start aktiviert)",
      (SK / "unit_aktiv").is_file(), log())
check("ausgang.sh meldet keine Warnung", "WARNUNG" not in str(r.get("meldung", "")), r)
(SK / "start_kaputt").write_text("")
alt_satz = ABLAGE.read_text()
r = ag.speichern(GUT.replace("192.0.2.53", "192.0.2.54"))
check("Start der Unit scheitert: Speichern gilt, Konfiguration und Satz sind beide neu",
      r.get("ok") is True and "192.0.2.54" in KONF.read_text() and "192.0.2.54" in ABLAGE.read_text()
      and ABLAGE.read_text() != alt_satz, r)
p = subprocess.run(["bash", str(ag.SKRIPT), "--anwenden"], capture_output=True, text=True, timeout=60)
check("Start der Unit scheitert: laut, aber Exit 0",
      p.returncode == 0 and "WARNUNG" in p.stderr and "jarvis-ausgang.service" in p.stderr, (p.returncode, p.stderr))
(SK / "start_kaputt").unlink()
r = ag.speichern(GUT)
# Vorabpruefung: ein ungueltiger Text erreicht die gespeicherte Datei NIE –
# auch nicht fuer einen Moment (das Zurueckschreiben danach waere eine
# zweite Schranke fuer dieselbe Frage; gemessen wird deshalb die Datei selbst)
vor = KONF.stat()
r = ag.speichern(SCHLECHT)
nach = KONF.stat()
check("ungueltig bei vorhandener Datei: abgewiesen VOR dem Schreiben (Datei unberuehrt, kein zurueck)",
      r.get("ok") is False and not r.get("zurueck") and (vor.st_ino, vor.st_mtime_ns) == (nach.st_ino, nach.st_mtime_ns), r)
alt = KONF.read_bytes()
(SK / "nft_f_fehler").write_text("")
r = ag.speichern(GUT.replace("MODUS=protokoll", "MODUS=sperre"))
(SK / "nft_f_fehler").unlink()
check("Anwenden scheitert: Fehler mit zurueck", r.get("ok") is False and r.get("zurueck") is True, r)
check("alter Text Byte fuer Byte zurueck", KONF.read_bytes() == alt)
KONF.unlink()
(SK / "nft_f_fehler").write_text("")
r = ag.speichern(GUT)
(SK / "nft_f_fehler").unlink()
check("ohne alte Datei: nach Fehlschlag keine Datei", r.get("ok") is False and not KONF.exists(), r)

# Serverueberwachung im Sandkasten: meta.py setzt deren Warnung mit zurueck
import importlib  # noqa: E402
ueberw = importlib.import_module("backend.ueberwachung")
UE_Z = SK / "ueberw" / "zustand.json"
UE_Z.parent.mkdir()
ueberw.ZUSTAND_DATEI = UE_Z
ueberw.melden = lambda m: None


def warnung_stellen() -> str:
    t = time.time()
    UE_Z.write_text(json.dumps({"version": 1, "zeit": t, "stufe": "warnung", "befunde": [
        {"id": "aus_drop", "art": "aus_drop", "stufe": "warnung", "text": "7 Pakete", "werte": {"anzahl": 7}}],
        "ereignisse": [{"zeit": t - 60, "art": "aus_drop", "anzahl": 7}], "ssh_gezaehlt": {}, "cursor": {}}))
    return UE_Z.read_text()


def mit_code(aktion: str, **mehr) -> dict:
    freigabe.ZUSTAND.unlink(missing_ok=True)
    c = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
    return meta.behandeln("broker.ausgang", dict({"aktion": aktion, "by": "admin", "nachweis": c}, **mehr))


print("[4] Freigabe-Code")
freigabe.einrichten()
schluessel = freigabe._lade()
KONF.unlink(missing_ok=True)
LOG.write_text("")
r = meta.behandeln("broker.ausgang", {"aktion": "speichern", "text": GUT, "by": "admin"})
check("speichern ohne Code: abgewiesen, nichts geschrieben",
      r.get("grund") == "nachweis_fehlt" and not KONF.exists() and "nft" not in log(), r)
r = meta.behandeln("broker.ausgang", {"aktion": "speichern", "text": GUT, "by": "admin", "nachweis": "000000"})
check("speichern mit falschem Code: abgewiesen", r.get("ok") is False and r.get("grund") and not KONF.exists(), r)
r = meta.behandeln("broker.ausgang", {"aktion": "pruefen", "text": GUT, "by": "admin"})
check("pruefen ohne Code: ok", r.get("ok") is True, r)
r = meta.behandeln("broker.ausgang", {"aktion": "entfernen", "by": "admin"})
check("entfernen ohne Code: abgewiesen", r.get("grund") == "nachweis_fehlt", r)
r = meta.behandeln("broker.ausgang", {"aktion": "irgendwas", "by": "admin"})
check("unbekannte Aktion: abgewiesen", r.get("ok") is False, r)
freigabe.ZUSTAND.unlink(missing_ok=True)
code = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
r = meta.behandeln("broker.ausgang", {"aktion": "speichern", "text": GUT, "by": "admin", "nachweis": code})
check("speichern mit Code: ok, Datei geschrieben", r.get("ok") is True and KONF.read_text() == GUT, r)
audit = (SK / "audit.jsonl").read_text() if (SK / "audit.jsonl").exists() else ""
eintraege = [json.loads(z) for z in audit.splitlines() if z.strip()]
ops = [(e.get("key"), e.get("decision")) for e in eintraege]
check("Audit: abgewiesene und ausgefuehrte Speicherung",
      ("broker.ausgang:speichern", "abgewiesen") in ops and ("broker.ausgang:speichern", "executed") in ops, ops)

print("[4b] Warnung am Zahnrad")
warnung_stellen()
r = meta.behandeln("broker.ausgang", {"aktion": "warnung_zuruecksetzen", "by": "admin"})
check("zuruecksetzen ohne Code: Warnung weg, Anzahl genannt, Konfiguration unberuehrt",
      r.get("ok") is True and r.get("entfernt") == 7 and not json.loads(UE_Z.read_text())["befunde"]
      and KONF.read_text() == GUT, r)
ue_vor = warnung_stellen()
r = mit_code("speichern", text=SCHLECHT)
check("gescheitertes Speichern: Warnung bleibt", r.get("ok") is False and UE_Z.read_text() == ue_vor, r)
r = mit_code("speichern", text=GUT)
check("gelungenes Speichern nimmt die Warnung mit weg",
      r.get("ok") is True and r.get("entfernt") == 7 and not json.loads(UE_Z.read_text())["befunde"], r)
UE_Z.write_text("kaputt")
r = mit_code("speichern", text=GUT)
check("Ueberwachung unlesbar: Speichern gelingt trotzdem, ohne Behauptung",
      r.get("ok") is True and "entfernt" not in r, r)
UE_Z.unlink()
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
ops = [(e.get("key"), e.get("decision")) for e in audit]
check("Audit: Zuruecksetzen steht drin",
      ("broker.ausgang:warnung_zuruecksetzen", "executed") in ops, ops[-6:])

print("[5] Status")
(SK / "journal").write_text("\n".join(zeilen[:3]) + "\n")
st = meta.behandeln("broker.ausgang_status", {"stunden": 24})
check("Konfiguration, gueltig, geladen accept, Unit an",
      st.get("konfiguration") is True and st.get("gueltig") is True and st.get("geladen") is True
      and st.get("policy") == "accept" and st.get("unit") == "enabled", {k: st.get(k) for k in ("konfiguration", "gueltig", "geladen", "policy", "unit", "fehler")})
check("Text und Freigaben mitgeliefert", st.get("text") == GUT and len(st.get("freigaben") or []) == 3)
check("Treffer gelesen", st.get("protokoll_lesbar") is True and len(st.get("treffer") or []) == 2, st.get("treffer"))
jz = [z for z in log().splitlines() if z.startswith("journalctl ")]
check("Protokoll ueber alle Systemstarts (_TRANSPORT=kernel, nicht -k = nur dieser Start)",
      bool(jz) and "_TRANSPORT=kernel" in jz[-1] and " -k" not in jz[-1] and " -b" not in jz[-1], jz[-1:] or jz)
check("ohne Leeren: kein seit, Zeitraum in Stunden", st.get("seit") == 0 and "--since -24h" in jz[-1], (st.get("seit"), jz[-1:]))
# Liste geleert (2026-12-06): die Attrappe liefert ALLE Zeilen – der Feinfilter je
# Zeile muss die aelteren selbst verwerfen, --since allein (Sekunden) reicht nicht
seit = jetzt - 25
st = meta.behandeln("broker.ausgang_status", {"stunden": 24, "seit": seit})
jz = [z for z in log().splitlines() if z.startswith("journalctl ")]
je = {(t.get("ziel"), t.get("proto")): t.get("anzahl") for t in st.get("treffer") or []}
check("geleert: nur Zeilen danach, Anzahl ohne die aelteren",
      je == {("203.0.113.5", "TCP"): 1, ("203.0.113.9", "UDP"): 1}, st.get("treffer"))
check("geleert: der Broker bestaetigt seit in der Antwort", st.get("seit") == seit, st.get("seit"))
check("geleert: Abfrage beginnt beim Leeren", f"--since @{int(seit)}" in (jz[-1] if jz else ""), jz[-1:])
st = ag.status(24, jetzt - 48 * 3600)
jz = [z for z in log().splitlines() if z.startswith("journalctl ")]
check("vor dem Zeitraum geleert: Zeitraum bleibt 24 h, alle Zeilen",
      "--since -24h" in jz[-1] and len(st.get("treffer") or []) == 2, (jz[-1:], st.get("treffer")))
for kaputt in ("abc", -5, float("nan"), None, 1e13):
    check(f"seit={kaputt!r}: gilt als nicht geleert", ag.status(24, kaputt).get("seit") == 0)
(SK / "journal").write_text("")
st = ag.status()
check("keine Zeilen: lesbar, leer", st.get("protokoll_lesbar") is True and st.get("treffer") == [])
(SK / "journal_kaputt").write_text("")
st = ag.status()
(SK / "journal_kaputt").unlink()
check("Protokoll nicht lesbar: als solches gemeldet", st.get("protokoll_lesbar") is False)
KONF.write_text(SCHLECHT)
st = ag.status()
check("fehlerhafte Datei: gueltig False mit Grund", st.get("gueltig") is False and "Zeile 2" in st.get("fehler", ""), st.get("fehler"))
r = ag.entfernen()
st = ag.status(stunden="999999")
check("nach entfernen: nicht geladen, Unit fehlt, Datei bleibt",
      r.get("ok") is True and st.get("geladen") is False and st.get("unit") != "enabled" and KONF.is_file(), (r, st.get("geladen"), st.get("unit")))
check("Zeitraum gedeckelt", st.get("stunden") == ag.MAX_STUNDEN, st.get("stunden"))
KONF.unlink()
st = ag.status(stunden="kaputt")
check("ohne Datei: nicht eingerichtet, Vorgabe-Zeitraum", st.get("konfiguration") is False and st.get("gueltig") is None
      and st.get("stunden") == ag.STUNDEN_VORGABE, st)

print("[5b] Namen")
from backend import ausgang_namen as an  # noqa: E402
NU = SK / "units" / "ausgangsfilter.service"
jz = time.time()
g = an.Gedaechtnis()
g.merken("203.0.113.5", "alt.beispiel.de", 60, jz - 50)
g.merken("203.0.113.5", "api.beispiel.de", 60, jz)
g.merken("203.0.113.6", "fremd.test", 60, jz)
g.speichern(jz, an.MERKDATEI)
(SK / "journal").write_text("\n".join(zeilen[:3]) + "\n")
MIT = GUT + "erlaube root tcp 443 *.Beispiel.de,192.0.2.9\n"
LOG.write_text("")
r = ag.speichern(MIT)
check("Speichern mit Namen: ok, Dienst eingerichtet und gestartet", r.get("ok") is True and NU.is_file() and (SK / "namen_aktiv").is_file()
      and "enable ausgangsfilter.service" in log(), (r, log()))
satz = (SK / "geladen_satz").read_text()
check("bekannte Adressen des Namens kommen beim Laden mit, fremde nicht",
      f"add element inet jarvis_ausgang {an.menge_zu('*.beispiel.de')} {{ 203.0.113.5 timeout" in satz and "203.0.113.6" not in satz, satz[-400:])
check("gespeichert (Systemstart) wird der Satz ohne sie", "set n_" in ABLAGE.read_text() and "add element" not in ABLAGE.read_text())
check("keine Reste neben der Konfiguration", sorted(p.name for p in KONF.parent.iterdir() if p.name.startswith("ausgang")) == ["ausgang.conf", "ausgang.nft"],
      [p.name for p in KONF.parent.iterdir()])
LOG.write_text("")
r = ag.speichern(MIT)
check("erneutes Speichern: laufender Dienst wird benachrichtigt, nicht neu gestartet",
      r.get("ok") is True and "kill --kill-whom=main --signal=HUP ausgangsfilter.service" in log() and "restart" not in log(), log())
(SK / "nft_json").write_text(json.dumps({"nftables": [{"metainfo": {}}, {"set": {"name": an.menge_zu("*.beispiel.de"), "elem": [
    {"elem": {"val": "203.0.113.7", "timeout": 60}}, {"elem": {"val": "203.0.113.5", "timeout": 60}}]}}, {"set": {"name": "n_fremd"}}]}))
st = ag.status()
tn = {t["ziel"]: t.get("namen") for t in st["treffer"]}
check("Ziele mit den gefragten Namen, zuletzt gefragter zuerst; ohne = leer",
      tn.get("203.0.113.5") == ["api.beispiel.de", "alt.beispiel.de"] and tn.get("203.0.113.9") == [], tn)
check("freigegebener Name: was er gerade oeffnet", st.get("aufgeloest") == {"*.beispiel.de": {"anzahl": 2, "adressen": ["203.0.113.5", "203.0.113.7"]}}, st.get("aufgeloest"))
check("Dienst fuer die Namen laeuft", st.get("namen_dienst") is True)
(SK / "nft_json").write_text("kaputt")
try:
    st = ag.status()
except Exception as e:  # noqa: BLE001  – ein Wurf ist hier ein FAIL, kein Abbruch
    st = {"aufgeloest": repr(e)}
check("Mengen nicht lesbar: Status steht trotzdem", st.get("aufgeloest") == {}, st.get("aufgeloest"))
(SK / "nft_json").write_text('{"nftables": []}')
(SK / "namen_aktiv").unlink()
check("Dienst steht: gemeldet", ag.status().get("namen_dienst") is False)
LOG.write_text("")
ag.entfernen()
check("Ausschalten nimmt den Dienst mit", "disable --now ausgangsfilter.service" in log() and not NU.exists(), log())
KONF.unlink()

print("[5c] Umbenennen: jarvis-ausgang-namen.service -> ausgangsfilter.service (2026-12-08)")
ALT = SK / "units" / "jarvis-ausgang-namen.service"


def umbenennen():
    LOG.write_text("")
    return subprocess.run(["bash", str(ag.SKRIPT), "--umbenennen"], capture_output=True, text=True, timeout=60)


for f in (NU, ALT, ABLAGE, SK / "namen_aktiv", SK / "alt_aktiv", SK / "doppelt"):
    f.unlink(missing_ok=True)
r = umbenennen()
check("ohne alte Einheit: nichts umzustellen, kein Dienst angefasst",
      r.returncode == 0 and "nichts umzustellen" in r.stdout and "systemctl" not in log() and not NU.exists(), (r.stdout, r.stderr, log()))
ALT.write_text("[Unit]\nDescription=alt\n")
(SK / "alt_aktiv").touch()
r = umbenennen()
check("alte Einheit, Filter nicht eingerichtet: alte angehalten und entfernt, keine neue",
      r.returncode == 0 and not ALT.exists() and not (SK / "alt_aktiv").exists() and not NU.exists()
      and "disable --now jarvis-ausgang-namen.service" in log() and "ausgangsfilter.service" not in log(), (r.stdout, r.stderr, log()))
ag.speichern(MIT)
for f in (NU, SK / "namen_aktiv", SK / "doppelt"):
    f.unlink(missing_ok=True)
ALT.write_text("[Unit]\nDescription=alt\n")
(SK / "alt_aktiv").touch()
r = umbenennen()
check("alte Einheit laeuft, Filter eingerichtet: alte weg, neue eingerichtet und gestartet",
      r.returncode == 0 and not ALT.exists() and NU.is_file() and (SK / "namen_aktiv").is_file()
      and "enable ausgangsfilter.service" in log(), (r.stdout, r.stderr, log()))
check("nie beide zugleich: die alte ist angehalten, bevor die neue startet", not (SK / "doppelt").exists(), log())
check("die neue Einheit ist die Vorlage des Skripts (dieselbe wie beim Speichern)",
      "ExecStart=/usr/bin/python3 -I /usr/local/lib/jarvis-broker/backend/ausgang_namen.py --dienst" in NU.read_text(), NU.read_text())
# Speichern nach einem Update ohne Broker-Neustart: derselbe Uebergang
for f in (NU, SK / "namen_aktiv", SK / "doppelt"):
    f.unlink(missing_ok=True)
ALT.write_text("[Unit]\nDescription=alt\n")
(SK / "alt_aktiv").touch()
LOG.write_text("")
r = ag.speichern(MIT)
check("Speichern loest eine alte Einheit ebenfalls ab, vor dem Start der neuen",
      r.get("ok") is True and not ALT.exists() and not (SK / "alt_aktiv").exists() and NU.is_file()
      and not (SK / "doppelt").exists(), (r, log()))
ALT.write_text("[Unit]\nDescription=alt\n")
(SK / "alt_aktiv").touch()
ag.entfernen()
check("Ausschalten nimmt auch eine liegengebliebene alte Einheit mit",
      not ALT.exists() and not NU.exists() and not (SK / "alt_aktiv").exists(), log())
KONF.unlink(missing_ok=True)

print("[6] AIDE-Register")
check("ausgang.conf und ausgang.nft stehen in eigene_dateien.PFADE",
      {"/etc/jarvis/ausgang.conf", "/etc/jarvis/ausgang.nft"} <= set(eigene_dateien.PFADE), eigene_dateien.PFADE)
aide = importlib.import_module("backend.aide_abgleich")
REL = "deploy/security/ausgang.sh"
ziel = aide._p(aide.KOPIE + "/" + REL)
if not str(ziel).startswith(str(SK)):
    abbruch(f"AIDE-Wurzel zeigt aus dem Sandkasten: {ziel}")
ziel.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(ag.SKRIPT, ziel)
aide._baum_fuer = lambda p, k: ({REL: aide._git_blob(ziel)}, "")
ag.speichern(GUT)
check("die Einheit fuer die Namen ist genau die Vorlage im Skript (sonst meldet AIDE jedes Einschalten)",
      NU.is_file() and NU.read_text() in aide._einheiten_vorlagen({"baum": {}}), NU.read_text() if NU.is_file() else "fehlt")
check("AIDE kennt den Namen der Einheit und ihres Startverweises",
      all(aide._EINHEIT.match("/etc/systemd/system/" + v + NU.name) for v in ("", "multi-user.target.wants/")))

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
