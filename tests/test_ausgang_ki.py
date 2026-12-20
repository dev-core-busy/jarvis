#!/usr/bin/env python3
"""Waechter: KI-Analyse des Ausgangsfilters (backend/ausgang_ki.py, seit 2026-12-09).

Zusagen:
  [1] Zaehler: JEDE Regel einer Freigabe/Blockade im Satz von ``ausgang.sh`` traegt
      einen Zaehler und im Kommentar "<benutzer> z<nr>" mit der Zeile der Datei –
      auch wenn eine Zeile mehrere Regeln ergibt (Namen). Gemessen am ECHTEN
      Skript, geladen im Netz-Namensraum.
  [2] Broker (``backend/broker/ausgang.py``): ``nutzung_lesen`` ordnet die Zaehler
      genau dieser Zeile zu und summiert je Zeile; Regeln ohne Marke (Satz von vor
      der Umstellung) fehlen. ``_nutzung`` liefert NICHTS, wenn die Konfiguration
      juenger ist als der geladene Satz (Zeilennummern zeigten sonst daneben).
  [3] Befunde ohne Modell: jede Art feuert an ihrem Fall und NICHT am Gegenfall –
      vor allem "ungenutzt" nur bei bekannter Nutzung 0 ueber mindestens einen Tag.
  [4] Vorschlaege: der CODE entscheidet. Falsches Format, unbekannte Zeile, zwei
      Vorschlaege fuer eine Zeile, Wiederholung einer vorhandenen Zeile: verworfen.
      Das Risiko wird nachgerechnet und das Modell kann es nur ERHOEHEN (genutzte
      Zeile entfernen/zur Blockade machen = hoch, erweitern >= mittel).
  [5] Neuer Text: nur gueltige Vorschlaege, an der richtigen Stelle, neue
      Freigaben vor den Blockaden.
  [6] Antwort lesen: Nachgedachtes weg, ein kaputtes Objekt nimmt die anderen
      nicht mit, ohne Antwort ein Fehler.
  [7] ``analyse`` von Anfang bis Ende mit Attrappen in der echten Signatur:
      Modell NUR im sensiblen Lauf (internes Modell), Daten zwischen Marken mit
      derselben Kennung wie im Auftrag, jede neue Zeile einzeln geprueft (eine
      vom Skript abgelehnte faellt heraus), danach das Ganze; der Broker wird nur
      mit ``aktion=pruefen`` gerufen – gespeichert wird NIE. Ohne internes Modell
      stehen die Befunde trotzdem da.
  [8] Endpunkte in main.py: Admin (``require_local_auth``), rufen ``analyse`` bzw.
      ``auswahl`` und nie selbst den Broker.
  [9] Teilauswahl (``auswahl``, Kaestchen je Vorschlag): Grundlage ist die LETZTE
      Analyse DIESES Benutzers im Speicher (fremder Benutzer, abgelaufene Frist ->
      ``analyse_fehlt``); nur gueltige Vorschlaege mit ganzzahliger Nummer zaehlen;
      der Text entsteht wie beim Ganzen (``text_bauen``) aus GENAU der Auswahl und
      geht als Ganzes durchs Skript (nur ``pruefen``), sein Urteil steht in der Antwort.

  [10] Gleichstand Skript <-> Python bei Adressen/Netzen (Befund Review N2,
      2026-12-20): fuer eine Tabelle von Zielen ("/00", "/07", "/08", "/008", "/33",
      "/-1", "/ 8", Oktett mit fuehrender Null ...) weist ``ausgang.sh --zeigen``
      (ECHT ausgefuehrt) GENAU dann ab, wenn die Python-Seite das Ziel fuer
      ungueltig haelt bzw. – bei "alle" – wie "*" wertet. Regel ueber die Tabelle,
      nicht Einzelfall; eine ungueltige Adresse wertet Python fail-closed wie "*".

  [0] Positivkontrolle: Skript liefert einen Satz, nft im Namensraum laedt ihn.

``backend.config`` wird nie importiert. Fuer die Gegenprobe:
JARVIS_AUSGANG_KI_PRUEFLING, JARVIS_AUSGANG_BROKER_PRUEFLING,
JARVIS_AUSGANG_PRUEFLING (Skript) zeigen auf Kopien.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
KI = Path(os.environ.get("JARVIS_AUSGANG_KI_PRUEFLING") or REPO / "backend" / "ausgang_ki.py")
BROKER = Path(os.environ.get("JARVIS_AUSGANG_BROKER_PRUEFLING") or REPO / "backend" / "broker" / "ausgang.py")
SKRIPT = Path(os.environ.get("JARVIS_AUSGANG_PRUEFLING") or REPO / "deploy" / "security" / "ausgang.sh")
MAIN = REPO / "backend" / "main.py"
OK = FAIL = 0


def check(name, bedingung, detail=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


# backend.config nie echt laden (schriebe die Live-settings.json); zugriffs_log nur
# als Attrappe – sensibel.scope ruft es, gemessen wird hier nur das Merkmal
sys.modules["backend.config"] = types.ModuleType("backend.config")
_zl = types.ModuleType("backend.zugriffs_log")
_zl.uebernehmen = lambda **k: None
sys.modules["backend.zugriffs_log"] = _zl


def laden(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def zeigen(konf_text):
    with tempfile.TemporaryDirectory() as d:
        konf = Path(d) / "ausgang.conf"
        konf.write_text(konf_text)
        env = dict(os.environ, JARVIS_AUSGANG_CONF=str(konf), JARVIS_AUSGANG_PSL=str(Path(d) / "fehlt.dat"))
        p = subprocess.run(["bash", str(SKRIPT), "--zeigen"], capture_output=True, text=True, timeout=30, env=env)
        return p.returncode, p.stdout, p.stderr


def laden_json(text):
    with tempfile.NamedTemporaryFile("w", suffix=".nft", delete=False) as f:
        f.write(text)
    try:
        p = subprocess.run(["unshare", "-rn", "sh", "-c", 'nft -f "$1" && nft -j list chain inet jarvis_ausgang out',
                            "sh", f.name], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return None, (p.stderr or p.stdout).strip()[:300]
        return json.loads(p.stdout)["nftables"], ""
    finally:
        os.unlink(f.name)


# ── [0] Positivkontrolle ───────────────────────────────────────────────────
print("[0] Positivkontrolle")
for f in (KI, BROKER, SKRIPT, MAIN):
    if not f.is_file():
        abbruch(f"fehlt: {f}")
NOBODY = pwd.getpwnam("nobody").pw_uid
KONF = f"""# Kopf
MODUS=sperre
erlaube alle udp 53 192.0.2.53

# Notiz
erlaube nobody tcp 443 api.beispiel.de,192.0.2.7
erlaube root tcp 22 *
blockiere alle udp/tcp - 203.0.113.0/24
"""
rc, satz, err = zeigen(KONF)
if rc != 0 or "table inet" not in satz:
    abbruch(f"--zeigen liefert keinen Satz (rc={rc}): {err.strip()[:200]}")
liste, fehler = laden_json(satz)
if liste is None:
    abbruch(f"nft im Namensraum laedt den Satz nicht: {fehler}")
regeln = [o["rule"] for o in liste if "rule" in o]
if len(regeln) < 6:
    abbruch(f"Satz zu klein ({len(regeln)} Regeln) – Messaufbau stimmt nicht")
print("  OK   Skript und nft im Namensraum arbeiten")
broker = laden("ausgang_broker_pruefling", BROKER)
ki = laden("ausgang_ki_pruefling", KI)

# ── [1] Zaehler und Zeilenmarke ────────────────────────────────────────────
print("[1] Jede Freigabe/Blockade zaehlt und nennt ihre Zeile")


def zaehlt(r):
    return any(isinstance(a, dict) and "counter" in a for a in r.get("expr", []))


def wirkung(r):
    return next((k for a in r.get("expr", []) if isinstance(a, dict) for k in ("accept", "drop") if k in a), None)


inhalt = [r for r in regeln if wirkung(r) and re.search(r"\bz\d+$", str(r.get("comment") or ""))]
offen = [r for r in regeln[3:-3]]      # zwischen lo/established/invalid und Nachzuegler/IGMP/Log-Regel
check("Positivkontrolle: Freigaben und Blockade stehen zwischen Anfang und Log-Regel", len(offen) >= 5, str(len(offen)))
check("jede dieser Regeln traegt eine Zeilenmarke", all(re.search(r"\bz\d+$", str(r.get("comment") or "")) for r in offen),
      str([r.get("comment") for r in offen]))
check("jede dieser Regeln zaehlt (auch die Freigaben)", all(zaehlt(r) for r in offen),
      str([r.get("comment") for r in offen if not zaehlt(r)]))
check("Freigaben erlauben weiter (accept)", sum(1 for r in offen if wirkung(r) == "accept") == len(offen) - 1)
marken = sorted({int(re.search(r"z(\d+)$", r["comment"]).group(1)) for r in inhalt})
check("Zeilen = Zeilen der Datei (3, 6, 7, 8)", marken == [3, 6, 7, 8], str(marken))
z6 = [r for r in inhalt if r["comment"].endswith(" z6")]
check("Zeile mit Name UND Adresse ergibt mehrere Regeln, alle mit z6", len(z6) >= 2, str(len(z6)))
check("Kommentar beginnt mit dem Benutzer", all(r["comment"].split()[0] == "nobody" for r in z6))
check("lo/established/invalid/Nachzuegler/IGMP/Log-Regel tragen keine Zeilenmarke",
      not any(re.search(r"\bz\d+$", str(r.get("comment") or "")) for r in regeln[:3] + regeln[-3:]))

# ── [2] Broker: Zuordnung der Zaehler ──────────────────────────────────────
print("[2] Broker ordnet Zaehler der Zeile zu")
# Zaehler in der ECHTEN Ausgabe setzen: je Regel bekannte Werte
for i, r in enumerate(regeln):
    for a in r.get("expr", []):
        if isinstance(a, dict) and isinstance(a.get("counter"), dict):
            a["counter"]["packets"] = 10 + i
            a["counter"]["bytes"] = 1000
erwartet = {}
for i, r in enumerate(regeln):
    m = re.search(r"\bz(\d+)$", str(r.get("comment") or ""))
    if m and zaehlt(r):
        erwartet[int(m.group(1))] = erwartet.get(int(m.group(1)), 0) + 10 + i
n = broker.nutzung_lesen(liste)
check("Positivkontrolle: Zeilen 3, 6, 7, 8 erkannt", sorted(n) == [3, 6, 7, 8], str(sorted(n)))
check("je Zeile die Summe ihrer Regeln", {k: v["verbindungen"] for k, v in n.items()} == erwartet, f"{n} gegen {erwartet}")
check("Zeile 6 zaehlt mehrere Regeln", n.get(6, {}).get("regeln", 0) >= 2, str(n.get(6)))
alt = [{"rule": {"comment": "nobody", "expr": [{"counter": {"packets": 5, "bytes": 1}}, {"accept": None}]}},
       {"rule": {"comment": "invalid", "expr": [{"counter": {"packets": 7, "bytes": 1}}, {"drop": None}]}}]
check("Regeln ohne Zeilenmarke fehlen (alter Satz = unbekannt, nicht 0)", broker.nutzung_lesen(alt) == {})
check("Unsinn wirft nicht", broker.nutzung_lesen([{"rule": None}, 3, {"rule": {"comment": "x z1"}}]) == {})

with tempfile.TemporaryDirectory() as d:
    konf, ablage = Path(d) / "ausgang.conf", Path(d) / "ausgang.nft"
    konf.write_text("x")
    ablage.write_text("y")
    broker.KONF, broker.ABLAGE = konf, ablage
    roh = json.dumps({"nftables": liste})
    broker._lauf = lambda befehl, konf=None, timeout=60: subprocess.CompletedProcess(befehl, 0, roh, "")
    os.utime(konf, (time.time() - 100, time.time() - 100))
    os.utime(ablage, (time.time() - 50, time.time() - 50))
    e = broker._nutzung()
    check("Satz juenger als Konfiguration: Zuordnung geliefert", e.get("zaehler_zur_konf") is True and e.get("nutzung"),
          str(e)[:200])
    check("Zaehler-Beginn ist das Anwenden (oder spaeter der Systemstart)", e.get("zaehler_seit", 0) >= time.time() - 51)
    os.utime(konf, (time.time(), time.time()))
    e = broker._nutzung()
    check("Konfiguration juenger als Satz: KEINE Zuordnung", e.get("zaehler_zur_konf") is False and e.get("nutzung") == {},
          str(e)[:200])

# ── [3] Befunde ────────────────────────────────────────────────────────────
print("[3] Befunde ohne Modell")
TEXT = """MODUS=sperre
erlaube alle udp 53 192.0.2.53
erlaube jarvis tcp 22,80,443 *
erlaube _apt tcp 443 *
erlaube jarvis tcp - 10.0.0.0/8
erlaube jarvis tcp 443 api.beispiel.de
erlaube _apt tcp 443 *
erlaube postfix tcp 25 192.0.2.25
blockiere alle udp/tcp - 203.0.113.0/24
"""
JETZT = time.time()


def status(**k):
    st = dict(broker.freigaben_lesen(TEXT), text=TEXT, zaehler_zur_konf=True, zaehler_seit=JETZT - 50 * 3600,
              nutzung={"2": {"verbindungen": 9}, "3": {"verbindungen": 4}, "4": {"verbindungen": 0},
                       "5": {"verbindungen": 2}, "6": {"verbindungen": 1}, "7": {"verbindungen": 0},
                       "8": {"verbindungen": 3}, "9": {"verbindungen": 0}},
              namen_dienst=True, aufgeloest={"api.beispiel.de": {"anzahl": 0}},
              treffer=[{"art": "drop", "benutzer": "jarvis", "proto": "TCP", "port": "8443", "ziel": "198.51.100.7",
                        "namen": ["dienst.beispiel.de"], "anzahl": 12},
                       {"art": "frei", "benutzer": "root", "proto": "TCP", "port": "22", "ziel": "198.51.100.8",
                        "namen": [], "anzahl": 3}])
    st.update(k)
    return st


def arten(bef, zeile=None):
    return {b["art"] for b in bef if zeile is None or b.get("zeile") == zeile}


b = ki.befunde(status(), JETZT)
check("Positivkontrolle: Befunde entstehen", len(b) > 5, str(len(b)))
check("ungenutzt: Zeile 4 (0 Verbindungen, 50 h)", "ungenutzt" in arten(b, 4))
check("ungenutzt NICHT bei genutzter Zeile 2", "ungenutzt" not in arten(b, 2))
check("ungenutzt NICHT an einer Blockade", "ungenutzt" not in arten(b, 9))
check("ungenutzt NICHT, wenn die Zaehler erst 3 h laufen",
      "ungenutzt" not in arten(ki.befunde(status(zaehler_seit=JETZT - 3 * 3600), JETZT)))
check("ungenutzt NICHT, wenn die Zuordnung nicht zum Text passt",
      "ungenutzt" not in arten(ki.befunde(status(zaehler_zur_konf=False), JETZT)))
check("ungenutzt NICHT, wenn eine Zeile im Satz fehlt (unbekannt)",
      "ungenutzt" not in arten(ki.befunde(status(nutzung={"2": {"verbindungen": 1}}), JETZT), 4))
check("alle_benutzer an Zeile 2", "alle_benutzer" in arten(b, 2))
check("ziel_alle an Zeile 3", "ziel_alle" in arten(b, 3))
check("internet_nicht_443 an Zeile 3 (22,80 ins Internet)", "internet_nicht_443" in arten(b, 3))
check("internet_nicht_443 NICHT bei 443 ins Internet (Zeile 4)", "internet_nicht_443" not in arten(b, 4))
check("internet_nicht_443 NICHT intern auf Port 25 (Zeile 8)", "internet_nicht_443" not in arten(b, 8))
check("breites_netz an Zeile 5 (/8)", "breites_netz" in arten(b, 5))
check("alle_ports an Zeile 5", "alle_ports" in arten(b, 5))
check("breites_netz NICHT bei Einzeladresse (Zeile 2)", "breites_netz" not in arten(b, 2))
check("name_leer an Zeile 6", "name_leer" in arten(b, 6))
check("name_leer NICHT ohne Namensdienst (kein Wissen ueber Adressen)",
      "name_leer" not in arten(ki.befunde(status(namen_dienst=False), JETZT)))
d7 = [x for x in b if x["art"] == "doppelt"]
check("doppelt: Zeile 7 verweist auf Zeile 4", [(x["zeile"], x["wert"]) for x in d7] == [(7, 4)], str(d7))
vw = [x for x in b if x["art"] == "verwurf"]
check("Verwurf: nur verworfene Verbindungen, mit Anzahl und gefragtem Namen",
      len(vw) == 1 and vw[0]["wert"] == 12 and "dienst.beispiel.de" in vw[0]["text"], str(vw))

# ── [4] Vorschlaege ────────────────────────────────────────────────────────
print("[4] Vorschlaege: Code entscheidet, Risiko nachgerechnet")
ROH = [
    {"aktion": "entfernen", "zeile": 4, "grund": "ungenutzt", "risiko": "niedrig"},                 # 1 gueltig, niedrig
    {"aktion": "entfernen", "zeile": 2, "grund": "x", "risiko": "niedrig"},                         # 2 genutzt -> hoch
    {"aktion": "ersetzen", "zeile": 2, "neu": "erlaube alle udp 53 192.0.2.54", "grund": "y"},      # 3 Zeile doppelt
    {"aktion": "ersetzen", "zeile": 3, "neu": "erlaube   jarvis tcp 443 *", "grund": "enger"},      # 4 genutzt, verengt
    {"aktion": "ersetzen", "zeile": 8, "neu": "blockiere postfix tcp 25 192.0.2.25"},               # 5 genutzt -> Blockade
    {"aktion": "hinzufuegen", "neu": "erlaube jarvis tcp 8443 dienst.beispiel.de", "risiko": "niedrig"},  # 6 mittel
    {"aktion": "hinzufuegen", "neu": "erlaube jarvis tcp - dienst.beispiel.de"},                    # 7 alle Ports -> hoch
    {"aktion": "hinzufuegen", "neu": "Muell"},                                                       # 8 Format
    {"aktion": "entfernen", "zeile": 99},                                                            # 9 unbekannt
    {"aktion": "hinzufuegen", "neu": "erlaube postfix tcp 25 192.0.2.25"},                          # 10 schon da
    {"aktion": "entfernen", "zeile": 7, "risiko": "hoch"},                                          # 11 Modell hoeher
    {"aktion": "hinzufuegen", "neu": "blockiere jarvis tcp 8443 198.51.100.7"},                     # 12 Blockade
    {"aktion": "entfernen", "zeile": "4"},                                                           # 13 Zeile als Text
]
vs, _ = ki.vorschlaege_anwenden(TEXT, ROH, status())
v = {e["nr"]: e for e in vs}
check("Positivkontrolle: je Rohvorschlag ein Ergebnis", len(vs) == len(ROH), str(len(vs)))
check("1 ungenutzte Zeile entfernen: gueltig, niedrig", v[1]["gueltig"] and v[1]["risiko"] == "niedrig", str(v[1]))
check("2 genutzte Zeile entfernen: hoch, obwohl das Modell niedrig sagt", v[2]["gueltig"] and v[2]["risiko"] == "hoch",
      str(v[2]))
check("3 zweiter Vorschlag fuer dieselbe Zeile: verworfen", not v[3]["gueltig"] and v[3]["fehler"] == "zeile_doppelt",
      str(v[3]))
check("4 genutzte Zeile verengen: gueltig, normiert, HOCH (welche Ports genutzt sind, weiss der Zaehler nicht)",
      v[4]["gueltig"] and v[4]["neu"] == "erlaube jarvis tcp 443 *" and v[4]["risiko"] == "hoch", str(v[4]))
sv, _ = ki.vorschlaege_anwenden(TEXT, [{"aktion": "ersetzen", "zeile": 3, "neu": "erlaube   jarvis tcp 22,80,443 *"},
                                       {"aktion": "entfernen", "zeile": 7}], status())
bb, _ = ki.vorschlaege_anwenden(TEXT, [{"aktion": "ersetzen", "zeile": 9, "neu": "erlaube alle udp/tcp - 203.0.113.0/24"}], status())
check("ungenutzte Blockade zur gleichlautenden Freigabe: oeffnet, also nicht niedrig",
      bb and bb[0]["gueltig"] and bb[0]["risiko"] == "hoch", str(bb))
lang, _ = ki.vorschlaege_anwenden(TEXT, [{"aktion": "entfernen", "zeile": 7, "grund": "wort " * 200}], status())
check("Begruendung gekuerzt (Wortgrenze, Auslassungszeichen)", len(lang[0]["grund"]) <= ki.MAX_GRUND
      and lang[0]["grund"].endswith("wort…"), lang[0]["grund"][-20:])
check("Ersetzen durch sich selbst faellt ganz weg (DEV 09.12.: 7 von 15)",
      len(sv) == 1 and sv[0]["aktion"] == "entfernen", str(sv))
NT = "MODUS=sperre\n# Firmennetz, alle Ports:\n# Festlegung Betreiber\nerlaube jarvis tcp - 10.0.0.0/8\n\n# fern\n\nerlaube root tcp 22 * # nur Notfall\nerlaube _apt tcp 443 *\n"
check("Notizen: Block direkt darueber + Kommentar dahinter, Leerzeile trennt",
      ki.notizen(NT) == {4: "Firmennetz, alle Ports: Festlegung Betreiber", 8: "nur Notfall"}, str(ki.notizen(NT)))
sn = dict(broker.freigaben_lesen(NT), text=NT, zaehler_zur_konf=True, zaehler_seit=JETZT - 50 * 3600, nutzung={})
check("Notiz reist mit der Zeile zum Modell",
      any(z.get("notiz") == "Festlegung Betreiber" or "Festlegung" in z.get("notiz", "")
          for z in ki.modell_daten(sn, [], JETZT)["zeilen"] if z["zeile"] == 4))
check("5 genutzte Freigabe zur Blockade machen: hoch", v[5]["gueltig"] and v[5]["risiko"] == "hoch", str(v[5]))
check("6 neue enge Freigabe: mittel, nicht niedrig", v[6]["gueltig"] and v[6]["risiko"] == "mittel", str(v[6]))
check("7 neue Freigabe mit allen Ports: hoch", v[7]["gueltig"] and v[7]["risiko"] == "hoch", str(v[7]))
check("8 kaputtes Format: verworfen", not v[8]["gueltig"] and v[8]["fehler"] == "format")
check("9 unbekannte Zeile: verworfen", not v[9]["gueltig"] and v[9]["fehler"] == "zeile_unbekannt")
check("10 vorhandene Zeile noch einmal: verworfen", not v[10]["gueltig"] and v[10]["fehler"] == "schon_vorhanden")
check("11 hoeheres Risiko des Modells bleibt", v[11]["gueltig"] and v[11]["risiko"] == "hoch", str(v[11]))
check("12 Blockade hinzufuegen: niedrig", v[12]["gueltig"] and v[12]["risiko"] == "niedrig", str(v[12]))
check("13 Zeile als Text gilt nicht als Zeilenangabe", not v[13]["gueltig"], str(v[13]))
kurz = status(zaehler_seit=JETZT - 60)
check("0 Verbindungen nach einer Minute ist KEIN Beleg: Entfernen mindestens mittel (DEV 09.12.)",
      ki.vorschlaege_anwenden(TEXT, [{"aktion": "entfernen", "zeile": 4, "risiko": "niedrig"}], kurz)[0][0]["risiko"]
      in ("mittel", "hoch"))
md = {z["zeile"]: z["verbindungen"] for z in ki.modell_daten(kurz, [], JETZT)["zeilen"]}
check("Modell sieht eine fruehe 0 als unbekannt, eine Zahl > 0 als Zahl", md.get(4) is None and md.get(2) == 9, str(md))
md = {z["zeile"]: z["verbindungen"] for z in ki.modell_daten(status(), [], JETZT)["zeilen"]}
check("nach einem Tag ist die 0 ein Wert", md.get(4) == 0, str(md))
check("unbekannte Nutzung: Entfernen mindestens mittel",
      ki.vorschlaege_anwenden(TEXT, [{"aktion": "entfernen", "zeile": 4}], status(zaehler_zur_konf=False))[0][0]["risiko"]
      in ("mittel", "hoch"))

# Befund Q14: ein Netz kuerzer als /8 gilt wie "*"; was etwas oeffnet, ist markiert
q0, _ = ki.vorschlaege_anwenden(TEXT, [{"aktion": "hinzufuegen", "neu": "erlaube jarvis tcp 1-65535 0.0.0.0/0",
                                        "risiko": "niedrig"},
                                       {"aktion": "hinzufuegen", "neu": "erlaube jarvis tcp 443 0.0.0.0/1"},
                                       {"aktion": "hinzufuegen", "neu": "erlaube jarvis tcp 443 172.16.0.0/8"}], status())
check("Q14: neue Freigabe auf 0.0.0.0/0 ist hoch (wie *)", len(q0) == 3 and q0[0]["gueltig"] and q0[0]["risiko"] == "hoch",
      str(q0[:1]))
check("Q14: auch /1 ist hoch", len(q0) == 3 and q0[1]["risiko"] == "hoch", str(q0[1:2]))
check("Q14: Positivkontrolle: /8 bleibt mittel (Grenze nicht zu weit)", len(q0) == 3 and q0[2]["risiko"] == "mittel",
      str(q0[2:]))
check("Q14: breite() wertet /0 auf der Zielachse wie *",
      ki.breite(ki.zeile_lesen("erlaube jarvis tcp 443 0.0.0.0/0"))["ziel"] == 3
      and ki.breite(ki.zeile_lesen("erlaube jarvis tcp 443 10.0.0.0/8"))["ziel"] == 2)
QT = "MODUS=sperre\nerlaube jarvis tcp 22 0.0.0.0/0\nerlaube jarvis tcp 443 10.0.0.0/8\n"
qb = ki.befunde(dict(broker.freigaben_lesen(QT), text=QT, zaehler_zur_konf=False), JETZT)
check("Q14: Befund ziel_alle bei 0.0.0.0/0, nicht breites_netz", "ziel_alle" in arten(qb, 2)
      and "breites_netz" not in arten(qb, 2), str(qb))
check("Q14: 0.0.0.0/0 auf Port 22 gilt als Internet ausser 443", "internet_nicht_443" in arten(qb, 2), str(qb))
check("Q14: Positivkontrolle: /8 bleibt breites_netz, nicht ziel_alle", "breites_netz" in arten(qb, 3)
      and "ziel_alle" not in arten(qb, 3), str(qb))
check("Q14: oeffnet = neue/erweiterte Freigabe (6, 7, Blockade -> Freigabe)",
      v[6].get("oeffnet") is True and v[7].get("oeffnet") is True and bool(bb) and bb[0].get("oeffnet") is True,
      str([v[6].get("oeffnet"), v[7].get("oeffnet"), bb and bb[0].get("oeffnet")]))
check("Q14: oeffnet NICHT bei Entfernen, Verengen, Blockade (1, 4, 5, 12)",
      all(v[n].get("oeffnet") is False for n in (1, 4, 5, 12)), str([v[n].get("oeffnet") for n in (1, 4, 5, 12)]))

# ── [5] Neuer Text ─────────────────────────────────────────────────────────
print("[5] Neuer Text nur aus gueltigen Vorschlaegen")
neu = ki.text_bauen(TEXT, vs)
zl = neu.splitlines()
check("Positivkontrolle: Text endet mit Zeilenumbruch und hat MODUS", neu.endswith("\n") and zl[0] == "MODUS=sperre")
check("entfernte Zeilen fehlen", "erlaube _apt tcp 443 *" not in zl and "erlaube alle udp 53 192.0.2.53" not in zl, neu)
check("ersetzte Zeile steht an ihrer Stelle", len(zl) > 1 and zl[1] == "erlaube jarvis tcp 443 *", neu)
check("verworfene Vorschlaege fehlen", "Muell" not in neu and "192.0.2.54" not in neu)
ib = next((i for i, z in enumerate(zl) if z.startswith("blockiere alle")), -1)
ineu = next((i for i, z in enumerate(zl) if "8443 dienst.beispiel.de" in z), -1)
check("neue Freigabe steht vor den Blockaden", 0 <= ineu < ib, neu)
check("Text ohne Vorschlaege bleibt gleich", ki.text_bauen(TEXT, []) == TEXT)

# ── [6] Antwort lesen ──────────────────────────────────────────────────────
print("[6] Modellantwort lesen")
bew, lst = ki.antwort_lesen('<think>Entwurf: {"bewertung": "alt", "vorschlaege": [{"aktion":"entfernen","zeile":9}]}'
                            '</think>{"bewertung": "Eng \\"genug\\".", '
                            '"vorschlaege": [{"aktion":"entfernen","zeile":4,"grund":"a"}, {kaputt}, '
                            '{"aktion":"unsinn"}, {"aktion":"hinzufuegen","neu":"erlaube a tcp 1 b.de"}]}')
check("Bewertung gelesen (mit Escapes)", bew == 'Eng "genug".', bew)
check("kaputtes Objekt und unbekannte Aktion uebergangen, der Rest bleibt",
      [x.get("zeile") or x.get("neu") for x in lst] == [4, "erlaube a tcp 1 b.de"], str(lst))
check("Nachgedachtes zaehlt nicht", all(x.get("zeile") != 9 for x in lst))
try:
    ki.antwort_lesen("Ich kann das nicht.")
    check("ohne Antwort: Fehler", False)
except ValueError:
    check("ohne Antwort: Fehler", True)
viele = '{"vorschlaege": [' + ",".join('{"aktion":"entfernen","zeile":%d}' % i for i in range(1, 60)) + "]}"
check("hoechstens MAX_VORSCHLAEGE", len(ki.antwort_lesen(viele)[1]) == ki.MAX_VORSCHLAEGE)

# ── [7] analyse von Anfang bis Ende ────────────────────────────────────────
print("[7] analyse: internes Modell, Pruefung je Zeile, nie speichern")
from backend import llm_standort, sensibel  # noqa: E402

try:
    from google.genai import types as gtypes  # noqa: F401
except Exception:  # noqa: BLE001 - dann Attrappe in der echten Form
    g = types.ModuleType("google.genai")
    gt = types.ModuleType("google.genai.types")

    class _Part:
        def __init__(self, text=None):
            self.text = text

        @classmethod
        def from_text(cls, text):
            return cls(text=text)

    class _Content:
        def __init__(self, role=None, parts=None):
            self.role, self.parts = role, parts
    gt.Part, gt.Content = _Part, _Content
    g.types = gt
    sys.modules.setdefault("google", types.ModuleType("google")).genai = g
    sys.modules["google.genai"], sys.modules["google.genai.types"] = g, gt

AUFRUFE = []
PRUEF = {"nein": False}
MODELL = {"antwort": "", "fehler": None, "gesehen": []}
ABGELEHNT = "erlaube jarvis tcp 8443 dienst.beispiel.de"


async def call(op, args=None, *, user="", timeout=30, stream_cb=None):
    AUFRUFE.append((op, dict(args or {})))
    if op == "broker.ausgang_status":
        return dict(status(), ok=True, konfiguration=True)
    if op == "broker.ausgang":
        if args.get("aktion") != "pruefen":
            return {"ok": True}
        if PRUEF["nein"]:
            return {"ok": False, "meldung": "Zeile 3: doppelt"}
        if ABGELEHNT in args.get("text", ""):
            return {"ok": False, "meldung": "Zeile 2: Benutzer unbekannt"}
        return {"ok": True}
    return {"ok": False, "error": "unbekannte Op"}


bc = types.ModuleType("backend.broker_client")
bc.call = call
sys.modules["backend.broker_client"] = bc
import backend  # noqa: E402
backend.broker_client = bc


class Antwort:
    def __init__(self, text):
        self.parts = [types.SimpleNamespace(text=text)]


class Provider:
    async def generate_response(self, model, system_prompt, contents, tools=None, reasoning_effort=None, **kw):
        if not sensibel.aktiv():
            raise llm_standort.ExternGesperrt("extern im sensiblen Lauf")
        MODELL["gesehen"].append((system_prompt, contents[0].parts[0].text, sensibel.aktiv()))
        MODELL["denken_aus"] = getattr(self, "denken_aus", False)
        if MODELL["fehler"]:
            raise MODELL["fehler"]
        return Antwort(MODELL["antwort"])


llm = types.ModuleType("backend.llm")
llm.OpenAICompatibleProvider = Provider
llm.provider_fuer_lauf = lambda prompt_tool_calling=None: (Provider(), "haus-modell")
llm.scrub_secrets = lambda s: str(s).replace("geheim123", "***")
sys.modules["backend.llm"] = llm
backend.llm = llm

MODELL["antwort"] = json.dumps({"bewertung": "Zu breit.", "vorschlaege": [
    {"aktion": "entfernen", "zeile": 4, "grund": "ungenutzt"},
    {"aktion": "hinzufuegen", "neu": ABGELEHNT, "grund": "Verwurf"},
    {"aktion": "hinzufuegen", "neu": "blockiere jarvis tcp 8443 198.51.100.7", "grund": "gewollt"}]})
erg = asyncio.run(ki.analyse("admin", "de"))
check("Positivkontrolle: Analyse gelungen, Modell gefragt", erg.get("ok") and len(MODELL["gesehen"]) == 1, str(erg)[:300])
sp, daten, aktiv = MODELL["gesehen"][0] if MODELL["gesehen"] else ("", "", False)
check("Modell nur im sensiblen Lauf (internes Modell)", aktiv is True)
kennung = re.search(r"DATEN-([0-9a-f]{8}) ANFANG", daten)
check("Daten zwischen Marken, dieselbe Kennung im Auftrag",
      bool(kennung) and f"DATEN-{kennung.group(1)} ENDE" in daten and f"DATEN-{kennung.group(1)}" in sp)
check("Denken des Modells abgeschaltet (vLLM uebergeht reasoning_effort)", MODELL.get("denken_aus") is True)
check("Daten tragen Zeilen mit Nutzung", '"verbindungen": 0' in daten and '"zeile": 4' in daten)
check("Bewertung kommt an", erg.get("bewertung") == "Zu breit.")
vv = {v["neu"] or v["alt"]: v for v in erg.get("vorschlaege", [])}
check("vom Skript abgelehnte Zeile faellt heraus, mit Grund",
      vv.get(ABGELEHNT, {}).get("gueltig") is False and vv[ABGELEHNT].get("fehler") == "skript"
      and "unbekannt" in vv[ABGELEHNT].get("meldung", ""), str(vv.get(ABGELEHNT)))
check("neuer Text ohne die abgelehnte Zeile, als Ganzes geprueft",
      erg.get("neu_gueltig") is True and ABGELEHNT not in erg.get("neu_text", "")
      and "blockiere jarvis tcp 8443 198.51.100.7" in erg.get("neu_text", ""), str(erg)[:300])
pr = [a for o, a in AUFRUFE if o == "broker.ausgang"]
check("jede neue Zeile einzeln geprueft, dann das Ganze",
      len(pr) == 3 and pr[-1].get("text") == erg.get("neu_text"), str([a.get("text", "")[:40] for a in pr]))
check("Broker NUR mit aktion=pruefen (nie speichern/entfernen)", pr and all(a.get("aktion") == "pruefen" for a in pr),
      str([a.get("aktion") for a in pr]))
check("Befunde stehen in der Antwort", any(b["art"] == "ungenutzt" for b in erg.get("befunde", [])))

AUFRUFE.clear()
MODELL.update(fehler=llm_standort.ExternGesperrt("kein internes Profil"), gesehen=[])
erg = asyncio.run(ki.analyse("admin", "de"))
check("ohne internes Modell: Kennung, Befunde trotzdem da",
      erg.get("ok") and erg.get("ki_fehler") == "kein_internes_modell" and erg.get("befunde"), str(erg)[:200])
check("ohne Modell: nichts geprueft, nichts vorgeschlagen",
      not erg.get("vorschlaege") and not [1 for o, _ in AUFRUFE if o == "broker.ausgang"])
MODELL.update(fehler=RuntimeError("Verbindung mit geheim123 gescheitert"), gesehen=[])
erg = asyncio.run(ki.analyse("admin", "de"))
check("Modellfehler: Kennung und Grund ohne Geheimnis",
      erg.get("ki_fehler") == "modell_fehler" and "geheim123" not in erg.get("ki_detail", "")
      and "RuntimeError" in erg.get("ki_detail", ""), str(erg.get("ki_detail")))
MODELL.update(fehler=None, antwort="Keine Ahnung.", gesehen=[])
erg = asyncio.run(ki.analyse("admin", "de"))
check("unbrauchbare Antwort: Kennung modell_antwort, Anfang der Antwort als Grund",
      erg.get("ki_fehler") == "modell_antwort" and "Keine Ahnung" in erg.get("ki_detail", ""), str(erg)[:200])

# Regel am Syntaxbaum: das Modul ruft den Broker nirgends mit einer schreibenden Aktion
baum = ast.parse(KI.read_text())
ops = [n for n in ast.walk(baum) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "call"]
check("Positivkontrolle: Broker-Aufrufe im Modul gefunden", len(ops) >= 2, str(len(ops)))
argumente = [ast.unparse(a) for c in ops for a in c.args[1:2]]
check("Broker-Aufrufe im Modul: nur Status und pruefen",
      all(("'pruefen'" in a) or ("stunden" in a) for a in argumente), str(argumente))

# ── [9] Teilauswahl ────────────────────────────────────────────────────────
print("[9] Teilauswahl: Nummern, Grundlage aus dem Speicher, als Ganzes geprueft")
MODELL.update(fehler=None, gesehen=[], antwort=json.dumps({"bewertung": "Zu breit.", "vorschlaege": [
    {"aktion": "entfernen", "zeile": 4, "grund": "ungenutzt"},
    {"aktion": "hinzufuegen", "neu": ABGELEHNT, "grund": "Verwurf"},
    {"aktion": "hinzufuegen", "neu": "blockiere jarvis tcp 8443 198.51.100.7", "grund": "gewollt"}]}))
erg = asyncio.run(ki.analyse("admin", "de"))
vs = erg.get("vorschlaege") or []
nr_weg = next((v["nr"] for v in vs if v["aktion"] == "entfernen" and v["gueltig"]), None)
nr_block = next((v["nr"] for v in vs if v["neu"].startswith("blockiere") and v["gueltig"]), None)
nr_verworfen = next((v["nr"] for v in vs if v["neu"] == ABGELEHNT and not v["gueltig"]), None)
alt_weg = next((v["alt"] for v in vs if v["nr"] == nr_weg), "")
check("Positivkontrolle: zwei gueltige, ein verworfener Vorschlag, Gesamttext gueltig",
      None not in (nr_weg, nr_block, nr_verworfen) and alt_weg and erg.get("neu_gueltig") is True, str(vs)[:300])
# Die _apt-Zeile steht in TEXT zweimal (Zeile 4 und 7) – gezaehlt wird, nicht gesucht
zahl = lambda t: (t or "").splitlines().count(alt_weg)  # noqa: E731
check("Positivkontrolle: Gesamttext ohne die entfernte Zeile", zahl(erg.get("neu_text")) == zahl(TEXT) - 1,
      f"{zahl(erg.get('neu_text'))} gegen {zahl(TEXT)}")
AUFRUFE.clear()
a = asyncio.run(ki.auswahl("admin", [nr_block]))
erwartet = ki.text_bauen(str(status().get("text") or ""), [v for v in vs if v["nr"] == nr_block])
check("Teilauswahl: Text aus GENAU dieser Auswahl (wie text_bauen)", a.get("ok") and a.get("neu_text") == erwartet,
      str(a)[:300])
check("nicht gewaehlte Entfernung bleibt stehen, gewaehlte Zeile ist drin",
      zahl(a.get("neu_text")) == zahl(TEXT) and "blockiere jarvis tcp 8443 198.51.100.7" in a.get("neu_text", ""))
pr = [x for o, x in AUFRUFE if o == "broker.ausgang"]
check("als Ganzes genau einmal geprueft, nur aktion=pruefen",
      len(pr) == 1 and pr[0].get("aktion") == "pruefen" and pr[0].get("text") == a.get("neu_text"), str(pr)[:200])
check("Urteil des Skripts in der Antwort", a.get("neu_gueltig") is True and a.get("nr") == [nr_block])
PRUEF["nein"] = True
a = asyncio.run(ki.auswahl("admin", [nr_weg]))
PRUEF["nein"] = False
check("vom Skript abgelehnte Teilauswahl: ungueltig mit Grund",
      a.get("ok") and a.get("neu_gueltig") is False and "doppelt" in a.get("neu_fehler", ""), str(a)[:200])
check("verworfener Vorschlag laesst sich nicht waehlen",
      asyncio.run(ki.auswahl("admin", [nr_verworfen])).get("fehler") == "keine_auswahl")
check("nur ganze Zahlen zaehlen (Text, Kommazahl, Wahrheitswert nicht)",
      asyncio.run(ki.auswahl("admin", [str(nr_block), float(nr_block), True])).get("fehler") == "keine_auswahl")
check("keine Liste -> keine Auswahl", asyncio.run(ki.auswahl("admin", {"nr": nr_block})).get("fehler") == "keine_auswahl")
check("fremder Benutzer: Analyse eines anderen zaehlt nicht",
      asyncio.run(ki.auswahl("anderer", [nr_block])).get("fehler") == "analyse_fehlt")
_eintrag = ki._LETZTE["admin"]
ki._LETZTE["admin"] = (_eintrag[0] - ki.AUSWAHL_FRIST - 1,) + tuple(_eintrag[1:])
check("abgelaufene Analyse zaehlt nicht", asyncio.run(ki.auswahl("admin", [nr_block])).get("fehler") == "analyse_fehlt")
ki._LETZTE["admin"] = _eintrag
check("Positivkontrolle: mit frischer Analyse wieder gueltig", asyncio.run(ki.auswahl("admin", [nr_block])).get("ok") is True)

# ── [8] Endpunkt ───────────────────────────────────────────────────────────
print("[8] Endpunkt in main.py")
mbaum = ast.parse(MAIN.read_text())
fn = next((n for n in mbaum.body if isinstance(n, ast.AsyncFunctionDef) and any(
    isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "post" and d.args
    and isinstance(d.args[0], ast.Constant) and d.args[0].value == "/api/broker/ausgang/ki-analyse"
    for d in n.decorator_list)), None)
check("Positivkontrolle: POST /api/broker/ausgang/ki-analyse vorhanden", fn is not None)
if fn is not None:
    deps = [ast.unparse(d) for d in fn.args.defaults]
    check("nur Admin (require_local_auth)", any("Depends(require_local_auth)" == d for d in deps), str(deps))
    aufrufe = [ast.unparse(c.func) for c in ast.walk(fn) if isinstance(c, ast.Call)]
    check("ruft ausgang_ki.analyse", "ausgang_ki.analyse" in aufrufe, str(aufrufe))
    check("ruft den Broker nicht selbst", not any("broker_client" in a for a in aufrufe), str(aufrufe))
fn2 = next((n for n in mbaum.body if isinstance(n, ast.AsyncFunctionDef) and any(
    isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "post" and d.args
    and isinstance(d.args[0], ast.Constant) and d.args[0].value == "/api/broker/ausgang/ki-auswahl"
    for d in n.decorator_list)), None)
check("Positivkontrolle: POST /api/broker/ausgang/ki-auswahl vorhanden", fn2 is not None)
if fn2 is not None:
    deps = [ast.unparse(d) for d in fn2.args.defaults]
    check("Teilauswahl nur Admin (require_local_auth)", any("Depends(require_local_auth)" == d for d in deps), str(deps))
    aufrufe = [ast.unparse(c.func) for c in ast.walk(fn2) if isinstance(c, ast.Call)]
    check("ruft ausgang_ki.auswahl mit dem Benutzer der Sitzung", any(
        isinstance(c, ast.Call) and ast.unparse(c.func) == "ausgang_ki.auswahl" and c.args
        and ast.unparse(c.args[0]) == "user" for c in ast.walk(fn2)), str(aufrufe))
    check("Teilauswahl ruft den Broker nicht selbst", not any("broker_client" in a for a in aufrufe), str(aufrufe))

# ── [10] Gleichstand Skript <-> Python ─────────────────────────────────────
print("[10] Adressen/Netze: Skript und Python urteilen gleich (Befund Review N2)")
# (Ziel, erwartet angenommen fuer "alle", erwartet angenommen fuer ein Konto)
ZIELTABELLE = [
    ("192.0.2.0/00", False, False), ("192.0.2.0/07", False, False), ("192.0.2.0/08", False, False),
    ("192.0.2.0/008", False, False), ("192.0.2.0/33", False, False), ("192.0.2.0/-1", False, False),
    ("192.0.2.0/ 8", False, False), ("192.0.2.0/", False, False), ("010.0.0.1", False, False),
    ("192.0.02.1", False, False), ("192.0.2.256", False, False), ("192.0.2", False, False),
    ("192.0.2.0/0", False, True), ("192.0.2.0/7", False, True), ("198.51.100.1,10.0.0.0/7", False, True),
    ("192.0.2.0/8", True, True), ("192.0.2.0/32", True, True), ("0.0.0.0", True, True),
    ("198.51.100.0/24,192.0.2.1", True, True), ("*", False, True),
]


def py_angenommen(benutzer, ziel):
    """Urteil der Python-Seite: Zeile lesbar, kein ungueltiges Ziel, "alle" nie wie "*"."""
    f = ki.zeile_lesen(f"erlaube {benutzer} tcp 443 {ziel}")
    if f is None:
        return False
    ziele = f["ziele"].split(",")
    if any(z != "*" and ki._adresse_ungueltig(z) for z in ziele):
        return False
    return not (benutzer == "alle" and any(ki._wie_alle(z) for z in ziele))


def sh_angenommen(benutzer, ziel):
    rc, satz, err = zeigen(f"erlaube {benutzer} tcp 443 {ziel}\n")
    return rc == 0 and "table inet" in satz, err


# Positivkontrolle: beide Urteile kommen in der Tabelle vor und das Skript nimmt ein
# sicher gueltiges Ziel an – sonst waere der Gleichstand trivial (alles abgewiesen)
_ok, _err = sh_angenommen("root", "192.0.2.0/24")
if not _ok:
    abbruch(f"Positivkontrolle [10]: Skript nimmt 192.0.2.0/24 nicht an – {_err[-200:]}")
if not py_angenommen("root", "192.0.2.0/24"):
    abbruch("Positivkontrolle [10]: Python-Seite liest schon 192.0.2.0/24 nicht")
abweichend, falsch_sh, falsch_py = [], [], []
for ziel, soll_alle, soll_konto in ZIELTABELLE:
    for benutzer, soll in (("alle", soll_alle), ("root", soll_konto)):
        sh, err = sh_angenommen(benutzer, ziel)
        py = py_angenommen(benutzer, ziel)
        if sh != py:
            abweichend.append((benutzer, ziel, f"sh={sh}", f"py={py}", err.strip()[-120:]))
        if sh != soll:
            falsch_sh.append((benutzer, ziel, sh, err.strip()[-120:]))
        if py != soll:
            falsch_py.append((benutzer, ziel, py))
check("N2: Skript und Python urteilen ueber JEDES Ziel der Tabelle gleich", not abweichend, str(abweichend))
check("N2: Skript urteilt wie erwartet (fuehrende Null, /33, /-1 abgewiesen; /8 fuer alle an)", not falsch_sh,
      str(falsch_sh))
check("N2: Python urteilt wie erwartet", not falsch_py, str(falsch_py))
check("N2: Fehlermeldung bei /00 nennt das Ziel, keine bash-Rechenmeldung",
      (lambda e: "0.0.0.0/00" in e and "value too great" not in e)(zeigen("erlaube root tcp 443 0.0.0.0/00\n")[2]))
check("N2: kein bash-Rechenfehler bei /08 und 08.x (oktal)",
      all("value too great" not in zeigen(f"erlaube root tcp 443 {z}\n")[2] for z in ("0.0.0.0/08", "08.0.0.1")))
check("N2: breite() wertet 0.0.0.0/00 fail-closed wie *",
      ki.breite(ki.zeile_lesen("erlaube jarvis tcp 443 0.0.0.0/00"))["ziel"] == 3)

print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
