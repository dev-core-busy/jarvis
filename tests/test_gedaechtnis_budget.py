#!/usr/bin/env python3
"""Waechter: Gedaechtnis-Block im System-Prompt mit Obergrenze (backend/tools/memory.py).

Anlass (ECHT 13.12.2026, 962 Laeufe in 21 Tagen): der Gedaechtnis-Block lag im
Median bei 1.600 Zeichen, aber bei 95 % der Laeufe bis 88.000 und hoechstens
125.000 Zeichen – ``strategie_*``-Eintraege des Auto-Learnings gingen ohne
Relevanzpruefung in JEDEN Modellaufruf. Gemessen werden Eigenschaften:

  [0] Positivkontrolle: Sandkasten, kein echtes backend.config; der Testbestand
      liegt WIRKLICH ueber dem Budget (sonst waere [2]–[7] trivial).
  [1] Unter dem Budget: Block byte-gleich mit dem bisherigen Vollladen.
  [2] Ueber dem Budget: der GANZE Block (samt Ueberschriften) <= Budget, auch
      bei 108 Strategien a 1.000 Zeichen.
  [3] Passung: passender Eintrag drin, unpassender nicht; Treffer im Schluessel
      schlaegt Treffer im Wert; Beugung („Tickets“ -> „ticket“) zaehlt.
  [4] Praeferenzen: immer drin, auch ohne Passung, neueste zuerst, gedeckelt.
  [5] Zu langer Eintrag wird uebersprungen, nicht gekuerzt.
  [6] Hinweiszeile: nennt die ausgelassenen Eintraege je Art mit RICHTIGER Zahl
      und den Weg, sie zu holen.
  [7] Gleicher Bestand + gleiche Aufgabe = gleicher Block, auch bei anderer
      Einfuegereihenfolge (Prompt-Anfang stabil).
  [8] Verdrahtung: load_selective_memory nutzt die Auswahl (Wirkung, nicht Text).
  [9] Je Chat-Sitzung vereinigt (Review-Optimierung 2026-12-20): Folgerunden
      derselben Sitzung verlaengern den Block nur hinten (Prompt-Anfang
      stabil), gleiche Runde = byte-gleich; anderer Benutzer sieht nichts
      davon; ohne Sitzung und im sensiblen Lauf wie bisher; Obergrenze gilt,
      Neuaufbau erst nach SITZUNG_NEUAUFBAU_AB Runden und nur mit Gewinn;
      Speicher gedeckelt; Verdrahtung in agent.py (Chat mit, headless und
      Unter-Agent ohne Sitzung).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import random
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def check(bed, text, detail=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print("  OK   " + text)
    else:
        _fail += 1
        print("  FAIL " + text + (" – " + str(detail) if detail else ""))


def abbruch(text):
    print("ABBRUCH: " + text)
    print("\n%d OK, %d FAIL" % (_ok, _fail))
    sys.exit(2)



def abbruch_abschnitt(text):
    """Positivkontrolle eines SPAETEREN Abschnitts fehlt: gibt es schon einen
    Befund, endet der Lauf als Befund (Exit 1) – sonst verdeckte der Abbruch
    die FAILs davor (Exit 2 = "konnte nicht laufen")."""
    if _fail:
        print("ABSCHNITT ABGEBROCHEN (Befund davor): " + text)
        print("\n%d OK, %d FAIL" % (_ok, _fail))
        sys.exit(1)
    abbruch(text)

def abschnitt(t):
    print("\n── " + t)


# backend.config NUR als Stub: der echte Import schreibt die Live-settings.json.
_stub = types.ModuleType("backend.config")


class _Cfg:
    def get_setting(self, key, vorgabe=None):
        return vorgabe

    def get_skill_states(self):
        return {}


_stub.config = _Cfg()
sys.modules["backend.config"] = _stub

try:
    from backend.tools import memory as mem  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch("memory.py nicht ladbar: %s" % e)
if getattr(sys.modules.get("backend.config"), "__file__", None):
    abbruch("das ECHTE backend.config wurde geladen")
for _n in ("gedaechtnis_auswahl", "load_selective_memory", "load_memory_context",
           "GEDAECHTNIS_BUDGET", "PRAEFERENZ_BUDGET"):
    if not hasattr(mem, _n):
        abbruch("memory.%s fehlt" % _n)

_SAND = Path(tempfile.mkdtemp(prefix="gedaechtnis_budget_"))
mem._DATA_DIR = _SAND
mem.MEMORY_FILE = _SAND / "memory.json"
mem._user_caches.clear()

BUDGET = mem.GEDAECHTNIS_BUDGET
P_BUDGET = mem.PRAEFERENZ_BUDGET


def eintrag(wert, stand="2026-12-01T10:00:00"):
    return {"value": wert, "updated": stand, "quelle": "chat"}


def fueller(n, laenge=1000, praefix="strategie_allgemein"):
    """n Strategien OHNE Bezug zu den Aufgaben unten (Fuellwoerter ab 4 Zeichen,
    die in keiner Aufgabe vorkommen)."""
    out = {}
    for i in range(n):
        txt = ("Vorgehen Nummer %d: Schrittfolge sauber dokumentieren. " % i) * 40
        out["%s_%03d" % (praefix, i)] = eintrag(txt[:laenge], "2026-11-%02dT08:00:00" % (1 + i % 28))
    return out


def mit_bestand(memory, fn):
    """load_* gegen einen Bestand im Speicher – ohne Datei, ohne Cache."""
    alt = mem._load_memory_dict
    mem._load_memory_dict = lambda username="": memory
    try:
        return fn()
    finally:
        mem._load_memory_dict = alt


def eintraege_im_block(block):
    return {z[2:].split(":", 1)[0] for z in block.splitlines() if z.startswith("- ")}


GROSS = fueller(108)
GROSS["strategie_jira_ticket_suche"] = eintrag(
    "Bei Kundenfragen zuerst jira_search mit Projektschluessel, dann jira_get_issue.")
GROSS["strategie_vpn_tunnel"] = eintrag("VPN-Tunnel ueber die Firewall-Oberflaeche pruefen.")
GROSS["strategie_drucker_warteschlange"] = eintrag(
    "Warteschlange leeren; erwaehnt nebenbei Tickets im Druckerprojekt.")
GROSS["praeferenz_sprache"] = eintrag("Kurze, direkte Antworten ohne Floskeln.", "2026-12-10T09:00:00")
GROSS["praeferenz_format"] = eintrag("Tabellen statt Aufzaehlungen.", "2026-12-11T09:00:00")
AUFGABE = "Such mir die offenen Tickets des Kunden in Jira"

# ── 0 ───────────────────────────────────────────────────────────────────────
abschnitt("[0] Positivkontrolle")
voll_gross = mit_bestand(GROSS, lambda: mem.load_memory_context("k.muster"))
check(len(voll_gross) > 5 * BUDGET, "Testbestand liegt weit ueber dem Budget (%d Zeichen)" % len(voll_gross))
if len(voll_gross) <= BUDGET:
    abbruch("Testbestand unter dem Budget – [2]–[7] waeren trivial")
check(str(mem._get_memory_path("k.muster")).startswith(str(_SAND)), "Ablage im Sandkasten")

# ── 1 ───────────────────────────────────────────────────────────────────────
abschnitt("[1] Unter dem Budget: unveraendert vollstaendig")
KLEIN = {"user_name": eintrag("Kim"), "strategie_wetter": eintrag("curl wttr.in liefert Wetter"),
         "wissen_drucker": eintrag("Etage 2, Raum 204"), "praeferenz_ton": eintrag("duzen")}
k_voll = mit_bestand(KLEIN, lambda: mem.load_memory_context("k.muster"))
k_neu = mit_bestand(KLEIN, lambda: mem.load_selective_memory("voellig andere Aufgabe", "k.muster"))
check(k_voll and k_neu == k_voll, "Block byte-gleich mit dem bisherigen Vollladen",
      "%d gegen %d Zeichen" % (len(k_neu), len(k_voll)))
# Genau an der Grenze: noch vollstaendig (<=), ein Zeichen mehr: Auswahl.
rand = dict(KLEIN)
basis = len(mit_bestand(rand, lambda: mem.load_memory_context("k.muster")))
rand["notiz_rand"] = eintrag("x")
mit_notiz = len(mit_bestand(rand, lambda: mem.load_memory_context("k.muster")))
rand["notiz_rand"] = eintrag("x" * (BUDGET - mit_notiz + 1))
genau = mit_bestand(rand, lambda: mem.load_memory_context("k.muster"))
check(len(genau) == BUDGET and mit_bestand(rand, lambda: mem.load_selective_memory("", "k.muster")) == genau,
      "genau am Budget: noch vollstaendig", "%d Zeichen" % len(genau))
rand["notiz_rand"] = eintrag("x" * (BUDGET - mit_notiz + 2))
drueber = mit_bestand(rand, lambda: mem.load_selective_memory("", "k.muster"))
check(drueber != mit_bestand(rand, lambda: mem.load_memory_context("k.muster")),
      "ein Zeichen ueber dem Budget: Auswahl statt Vollladen")

# ── 2 ───────────────────────────────────────────────────────────────────────
abschnitt("[2] Ueber dem Budget: ganzer Block in der Grenze")
blk = mit_bestand(GROSS, lambda: mem.load_selective_memory(AUFGABE, "k.muster"))
check(0 < len(blk) <= BUDGET, "Block <= Budget (%d <= %d)" % (len(blk), BUDGET))
alles_passt = {k: eintrag("Ticket Kunde Jira " * 60) for k in ("strategie_ticket_%03d" % i for i in range(60))}
blk2 = mem.gedaechtnis_auswahl(alles_passt, AUFGABE)
check(len(blk2) <= BUDGET, "auch wenn ALLES passt: Block <= Budget (%d)" % len(blk2))
check(len(eintraege_im_block(blk2)) > 0, "dann aber nicht leer (Grenze fuellt, statt alles wegzulassen)")
for kleines in (300, 1200):
    b = mem.gedaechtnis_auswahl(GROSS, AUFGABE, budget=kleines)
    check(len(b) <= kleines, "kleines Budget %d eingehalten (%d)" % (kleines, len(b)))

# ── 3 ───────────────────────────────────────────────────────────────────────
abschnitt("[3] Auswahl nach Passung")
im = eintraege_im_block(blk)
check("strategie_jira_ticket_suche" in im, "passende Strategie (Schluessel) ist drin")
check("strategie_vpn_tunnel" not in im, "unpassende Strategie ist NICHT drin")
check(not any(k.startswith("strategie_allgemein_") for k in im), "Fueller ohne Bezug sind NICHT drin",
      sorted(k for k in im if k.startswith("strategie_allgemein_"))[:3])
zeilen = [z[2:].split(":", 1)[0] for z in blk.splitlines() if z.startswith("- ")]
i_schl = zeilen.index("strategie_jira_ticket_suche") if "strategie_jira_ticket_suche" in zeilen else -1
i_wert = zeilen.index("strategie_drucker_warteschlange") if "strategie_drucker_warteschlange" in zeilen else -1
check(i_wert >= 0, "Treffer nur im Wert zaehlt ebenfalls")
check(0 <= i_schl < i_wert, "Treffer im Schluessel steht vor Treffer nur im Wert", (i_schl, i_wert))
# Schluessel zaehlt doppelt: A trifft nur im Schluessel (aelter), B nur im Wert
# (neuer). Ohne Verdoppelung waere es Gleichstand, und der neuere B kaeme zuerst.
dopp = {**fueller(12),
        "strategie_firewall_regeln": eintrag("Ohne Bezug zur Sache.", "2026-11-01T00:00:00"),
        "strategie_netz_tipps": eintrag("Firewall zuerst pruefen.", "2026-12-01T00:00:00")}
z_d = [x[2:].split(":", 1)[0] for x in mem.gedaechtnis_auswahl(dopp, "Firewall oeffnen").splitlines()
       if x.startswith("- ")]
check(z_d[:2] == ["strategie_firewall_regeln", "strategie_netz_tipps"],
      "Treffer im Schluessel zaehlt doppelt (schlaegt neueren Treffer im Wert)", z_d[:2])
# Beugung: die Aufgabe sagt NUR „Kunden“, der Eintrag NUR „kunde“ – kein anderes
# Wort verbindet beide (sonst traefe die Probe auf einem zweiten Weg).
beug = {**fueller(12), "strategie_kunde_stammdaten": eintrag("Stammdaten zuerst im CRM nachsehen.")}
check("strategie_kunde_stammdaten" in eintraege_im_block(mem.gedaechtnis_auswahl(beug, "Welche Kunden fehlen?")),
      "Beugung zaehlt: Aufgabe „Kunden“ trifft Schluessel „kunde“")

# ── 4 ───────────────────────────────────────────────────────────────────────
abschnitt("[4] Praeferenzen")
blk_fremd = mem.gedaechtnis_auswahl(GROSS, "Wie spaet ist es")
im_f = eintraege_im_block(blk_fremd)
check({"praeferenz_sprache", "praeferenz_format"} <= im_f, "Praeferenzen auch ohne Passung drin")
z = [x for x in blk_fremd.splitlines() if x.startswith("- praeferenz_")]
check(len(z) == 2 and z[0].startswith("- praeferenz_format"), "neueste Praeferenz zuerst", z)
viele_p = {"praeferenz_%03d" % i: eintrag("Vorliebe %d " % i * 30, "2026-12-%02dT00:00:00" % (1 + i % 28))
           for i in range(80)}
b_p = mem.gedaechtnis_auswahl(viele_p, "")
p_teil = sum(len(x) + 1 for x in b_p.splitlines() if x.startswith("- praeferenz_"))
check(0 < p_teil <= P_BUDGET, "Praeferenzen gedeckelt (%d <= %d)" % (p_teil, P_BUDGET))

# ── 5 ───────────────────────────────────────────────────────────────────────
abschnitt("[5] Zu lang: uebersprungen, nicht gekuerzt")
lang = dict(fueller(3))
lang["strategie_jira_riesig"] = eintrag("Jira Ticket " + "Z" * (BUDGET + 500))
lang["strategie_jira_klein"] = eintrag("Jira Tickets nach Kunde filtern.")
b_l = mem.gedaechtnis_auswahl(lang, AUFGABE)
check("strategie_jira_riesig" not in eintraege_im_block(b_l), "zu langer Eintrag fehlt ganz")
check("ZZZZZZZZZZ" not in b_l, "kein abgeschnittener Rest des langen Eintrags im Block")
check("strategie_jira_klein" in eintraege_im_block(b_l), "der naechste passende Eintrag rueckt nach")

# ── 6 ───────────────────────────────────────────────────────────────────────
abschnitt("[6] Hinweiszeile")
letzte = blk.strip().splitlines()[-1] if blk.strip() else ""
check("memory_manage(action='search'" in letzte, "nennt den Weg zu den ausgelassenen Eintraegen")
geladen = eintraege_im_block(blk)
erwartet = len(GROSS) - len(geladen)
import re as _re  # noqa: E402
genannt = sum(int(n) for n in _re.findall(r"(\d+) [a-z]+", letzte.split(":", 1)[-1]))
check(genannt == erwartet, "Anzahl der ausgelassenen stimmt (%d genannt, %d erwartet)" % (genannt, erwartet))
# Auch dort, wo die Grenze NACHTRAEGLICH Eintraege herausnimmt (alles passt):
letzte2 = blk2.strip().splitlines()[-1]
genannt2 = sum(int(n) for n in _re.findall(r"(\d+) [a-z]+", letzte2.split(":", 1)[-1]))
check(genannt2 == len(alles_passt) - len(eintraege_im_block(blk2)),
      "Anzahl stimmt auch nach dem Kuerzen auf die Grenze (%d genannt, %d erwartet)"
      % (genannt2, len(alles_passt) - len(eintraege_im_block(blk2))))
# Ein passender Eintrag, der ALLEIN knapp unter die Grenze faellt: erst die
# Ueberschriften schieben den Block darueber, die Grenze nimmt ihn wieder heraus.
knapp = {**fueller(5), "strategie_jira_knapp": eintrag("Jira " + "y" * (BUDGET - 40))}
b_k = mem.gedaechtnis_auswahl(knapp, AUFGABE)
letzte3 = b_k.strip().splitlines()[-1] if b_k.strip() else ""
genannt3 = sum(int(n) for n in _re.findall(r"(\d+) [a-z]+", letzte3.split(":", 1)[-1]))
check(len(b_k) <= BUDGET and "strategie_jira_knapp" not in eintraege_im_block(b_k),
      "Eintrag, der nur ohne Ueberschriften passt, faellt heraus (%d Zeichen)" % len(b_k))
check(genannt3 == len(knapp), "und wird in der Hinweiszeile mitgezaehlt (%d genannt, %d erwartet)"
      % (genannt3, len(knapp)))
nur_klein = {"praeferenz_a": eintrag("x")}
check("Nicht geladen" not in mem.gedaechtnis_auswahl(nur_klein, ""), "nichts ausgelassen: keine Hinweiszeile")

# ── 7 ───────────────────────────────────────────────────────────────────────
abschnitt("[7] Stabil")
schluessel = list(GROSS)
random.Random(7).shuffle(schluessel)
gemischt = {k: GROSS[k] for k in schluessel}
check(mem.gedaechtnis_auswahl(gemischt, AUFGABE) == mem.gedaechtnis_auswahl(GROSS, AUFGABE),
      "andere Einfuegereihenfolge -> derselbe Block")
gleich = {"strategie_jira_a": eintrag("Jira", "2026-12-01T00:00:00"),
          "strategie_jira_b": eintrag("Jira", "2026-12-05T00:00:00")}
b_g = [x for x in mem.gedaechtnis_auswahl({**gleich, **fueller(12)}, "Jira").splitlines() if x.startswith("- ")]
check(b_g[:1] == ["- strategie_jira_b: Jira"], "bei gleicher Passung der neuere zuerst", b_g[:2])
gleichstand = {"strategie_jira_d": eintrag("Jira"), "strategie_jira_c": eintrag("Jira")}
b_s = [x for x in mem.gedaechtnis_auswahl({**gleichstand, **fueller(12)}, "Jira").splitlines() if x.startswith("- ")]
check(b_s[:2] == ["- strategie_jira_c: Jira", "- strategie_jira_d: Jira"],
      "voelliger Gleichstand: feste Folge nach Schluessel, nicht nach Einfuegen", b_s[:2])

# ── 8 ───────────────────────────────────────────────────────────────────────
abschnitt("[8] Verdrahtung (Wirkung)")
aufrufe = []
alt_aw = mem.gedaechtnis_auswahl


def _spion(memory, task_text="", budget=BUDGET):
    aufrufe.append(task_text)
    return alt_aw(memory, task_text, budget)


mem.gedaechtnis_auswahl = _spion
try:
    mit_bestand(GROSS, lambda: mem.load_selective_memory(AUFGABE, "k.muster"))
    mit_bestand(KLEIN, lambda: mem.load_selective_memory(AUFGABE, "k.muster"))
finally:
    mem.gedaechtnis_auswahl = alt_aw
check(aufrufe == [AUFGABE], "ueber dem Budget wird ausgewaehlt (mit der Aufgabe), darunter nicht", aufrufe)

# ── 9 ───────────────────────────────────────────────────────────────────────
abschnitt("[9] Je Chat-Sitzung vereinigt")
for _n in ("_sitzung_auswahl", "_sitzungen", "SITZUNG_NEUAUFBAU_AB", "SITZUNGEN_MAX", "_auswahl"):
    if not hasattr(mem, _n):
        abbruch_abschnitt("memory.%s fehlt" % _n)
AB = mem.SITZUNG_NEUAUFBAU_AB
T1, T2, T3 = AUFGABE, "Den VPN-Tunnel bitte pruefen", "Wie spaet ist es"


def runde(task, user="k.muster", sitzung="chat-1", bestand=None):
    return mit_bestand(bestand or GROSS, lambda: mem.load_selective_memory(task, user, sitzung=sitzung))


def ohne_hinweis(block):
    """Block bis vor die Hinweiszeile (ihre ANZAHL aendert sich zwangslaeufig,
    sobald ein Eintrag dazukommt)."""
    return block.split("\n\n(Nicht geladen", 1)[0]


mem._sitzungen.clear()
# Positivkontrolle: ohne Sitzung wechselt der Block mit der Nachricht – sonst
# waere "stabil" unten trivial wahr.
f1, f2 = runde(T1, sitzung=""), runde(T2, sitzung="")
if f1 == f2 or "strategie_vpn_tunnel" not in eintraege_im_block(f2) \
        or "strategie_jira_ticket_suche" in eintraege_im_block(f2):
    abbruch_abschnitt("Positivkontrolle: ohne Sitzung wechselt der Block nicht mit der Aufgabe")
check(f1 == mem.gedaechtnis_auswahl(GROSS, T1) and f2 == mem.gedaechtnis_auswahl(GROSS, T2),
      "ohne Sitzung: Block wie bisher (Auswahl je Nachricht)")
check(not mem._sitzungen, "ohne Sitzung wird nichts gemerkt", list(mem._sitzungen))
s1 = runde(T1)
s2 = runde(T2)
s3 = runde(T3)
s3b = runde(T3)
check(s1 == f1, "erste Runde der Sitzung = Auswahl wie bisher")
check(s2.startswith(ohne_hinweis(s1)) and s3.startswith(ohne_hinweis(s2)),
      "Folgerunden verlaengern den Block nur hinten (Anfang byte-gleich)")
check(eintraege_im_block(s1) <= eintraege_im_block(s2) <= eintraege_im_block(s3),
      "einmal geladene Eintraege bleiben in der Sitzung")
check("strategie_vpn_tunnel" in eintraege_im_block(s2), "neu Passendes wird angehaengt")
z2 = [z for z in s2.splitlines() if z.startswith("- ") and not z.startswith("- praeferenz_")]
check(z2 and z2[-1].startswith("- strategie_vpn_tunnel"), "und steht HINTEN", z2[-1:])
check(s3b == s3, "Runde ohne neu Passendes: Block byte-gleich (inkl. Hinweiszeile)")
check(all(len(b) <= BUDGET for b in (s1, s2, s3)), "Obergrenze gilt fuer jeden Sitzungsblock")
letzte_s = s2.strip().splitlines()[-1]
genannt_s = sum(int(n) for n in _re.findall(r"(\d+) [a-z]+", letzte_s.split(":", 1)[-1]))
check(genannt_s == len(GROSS) - len(eintraege_im_block(s2)),
      "Hinweiszeile beziffert auch in der Sitzung richtig (%d genannt, %d erwartet)"
      % (genannt_s, len(GROSS) - len(eintraege_im_block(s2))))
# Anderer Benutzer, GLEICHE Sitzungskennung: nichts von k.muster.
b1 = runde(T2, user="b.beispiel")
check(b1 == mem.gedaechtnis_auswahl(GROSS, T2) and "strategie_jira_ticket_suche" not in eintraege_im_block(b1),
      "anderer Benutzer mit gleicher Sitzungskennung sieht nichts aus der fremden Sitzung")
check(len({k[0] for k in mem._sitzungen}) == 2, "Sitzungen je Benutzer getrennt gemerkt", list(mem._sitzungen))
check(all("Ticket" not in str(v) and set(v) == {"keys", "runden"} for v in mem._sitzungen.values()),
      "gemerkt werden nur Schluessel, keine Werte")
# Andere Sitzung desselben Benutzers: beginnt frisch.
check(runde(T2, sitzung="chat-2") == mem.gedaechtnis_auswahl(GROSS, T2), "andere Sitzung beginnt frisch")
# Geloeschter Eintrag faellt aus der Sitzung.
ohne_vpn = {k: v for k, v in GROSS.items() if k != "strategie_vpn_tunnel"}
check("strategie_vpn_tunnel" not in eintraege_im_block(runde(T3, bestand=ohne_vpn)),
      "geloeschter Eintrag steht nicht mehr im Sitzungsblock")
# Sensibler Lauf: wie bisher, nichts gemerkt.
mem._sitzungen.clear()
alt_sens = mem._sensibel
mem._sensibel = lambda: True
try:
    runde(T1, sitzung="sens-1")
    sb = runde(T2, sitzung="sens-1")
finally:
    mem._sensibel = alt_sens
check(sb == mem.gedaechtnis_auswahl(GROSS, T2) and not mem._sitzungen,
      "sensibler Lauf: Auswahl je Nachricht, nichts gemerkt", list(mem._sitzungen))

# Ueberlauf: Thema A fuellt das Budget, dann Thema B.
UEBER = {}
for i in range(12):
    UEBER["strategie_jira_%02d" % i] = eintrag(("Jira Tickets Kunde Schritt %d. " % i) * 30)
    UEBER["strategie_firewall_%02d" % i] = eintrag(("Firewall Regel Port Schritt %d. " % i) * 30)
mem._sitzungen.clear()
TA, TB = "Jira Tickets des Kunden", "Firewall Regel fuer Port"
ua = runde(TA, sitzung="ue", bestand=UEBER)
if not any(k.startswith("strategie_jira_") for k in eintraege_im_block(ua)) \
        or any(k.startswith("strategie_firewall_") for k in eintraege_im_block(mem.gedaechtnis_auswahl(UEBER, TA))):
    abbruch_abschnitt("Ueberlauf-Bestand: Thema A laedt nicht oder laedt Thema B mit")
frisch_b = mem.gedaechtnis_auswahl(UEBER, TB)
if not any(k.startswith("strategie_firewall_") for k in eintraege_im_block(frisch_b)):
    abbruch_abschnitt("Ueberlauf-Bestand: Thema B wuerde frisch nichts laden – Neuaufbau nicht messbar")
bl = [runde(TB, sitzung="ue", bestand=UEBER) for _ in range(AB)]
vor_neu = bl[:AB - 1]
check(all(b == ua for b in vor_neu), "Ueberlauf: vor %d Runden kein Neuaufbau (Block byte-gleich)" % AB,
      [i for i, b in enumerate(vor_neu) if b != ua])
check(bl[AB - 1] == frisch_b, "Ueberlauf: nach %d Runden bewusst neu aufgebaut (frische Auswahl)" % AB)
check(all(len(b) <= BUDGET for b in [ua] + bl), "Ueberlauf: Obergrenze gilt in jeder Runde")
check(runde(TB, sitzung="ue", bestand=UEBER) == frisch_b, "nach dem Neuaufbau wieder stabil")
# Gleiches Thema mit mehr Passendem als Platz: nie neu aufgebaut (kein Gewinn).
mem._sitzungen.clear()
ga = [runde(TA, sitzung="gleich", bestand=UEBER) for _ in range(2 * AB + 1)]
check(len(set(ga)) == 1, "gleiches Thema ueber %d Runden: byte-gleich, kein Neuaufbau ohne Gewinn" % len(ga))
# Neuaufbau ohne Gewinn: die frische Auswahl fuer B ist eine TEILMENGE der
# vereinigten (der verdraengte grosse Eintrag passt auch frisch nicht) – ein
# Neuaufbau wuerfe nur die A-Eintraege hinaus und braeche den Prompt-Anfang.
TEIL = {**{"strategie_jira_klein_%d" % i: eintrag("Jira Tickets Kunde " * 25) for i in range(3)},
        **{"strategie_firewall_klein_%d" % i: eintrag("Firewall Regel Port " * 15) for i in range(2)},
        "strategie_notiz_gross": eintrag("Firewall " + "n" * (BUDGET - 200))}
mem._sitzungen.clear()
runde(TA, sitzung="teil", bestand=TEIL)
tb = [runde(TB, sitzung="teil", bestand=TEIL) for _ in range(2 * AB)]
_fb = eintraege_im_block(mem.gedaechtnis_auswahl(TEIL, TB))
if not (_fb and _fb <= eintraege_im_block(tb[0]) and "strategie_notiz_gross" not in eintraege_im_block(tb[0])):
    abbruch_abschnitt("Teilmengen-Bestand stellt den Fall nicht her (%s)" % sorted(_fb))
check(len(set(tb)) == 1 and any(k.startswith("strategie_jira_klein") for k in eintraege_im_block(tb[-1])),
      "frische Auswahl ohne Gewinn (Teilmenge): kein Neuaufbau, Block bleibt ueber %d Runden" % len(tb))
# Speicher gedeckelt: die am laengsten unbenutzte Sitzung faellt zuerst.
mem._sitzungen.clear()
alt_max = mem.SITZUNGEN_MAX
mem.SITZUNGEN_MAX = 3
try:
    for k in ("a", "b", "c"):
        runde(T1, sitzung=k)
    runde(T1, sitzung="a")      # a frisch benutzt
    runde(T1, sitzung="d")      # verdraengt b
    gemerkt = sorted(k[1] for k in mem._sitzungen)
finally:
    mem.SITZUNGEN_MAX = alt_max
check(gemerkt == ["a", "c", "d"], "Sitzungsspeicher gedeckelt, aelteste unbenutzte faellt", gemerkt)

# Verdrahtung in agent.py (am Syntaxbaum, Ausdruck WIRKLICH ausgewertet).
import ast  # noqa: E402
_baum = ast.parse((ROOT / "backend" / "agent.py").read_text(encoding="utf-8"))
_fns = {n.name: n for n in ast.walk(_baum) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
if "run_task" not in _fns or "_run_headless" not in _fns:
    abbruch_abschnitt("run_task/_run_headless nicht gefunden")


def _ladeaufrufe(fn):
    return [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "load_selective_memory"]


_rt = _ladeaufrufe(_fns["run_task"])
_kw = [k for c in _rt for k in c.keywords if k.arg == "sitzung"]
check(len(_rt) == 1 and len(_kw) == 1, "run_task laedt das Gedaechtnis mit Sitzung", (len(_rt), len(_kw)))
_wert = None
if _kw:
    _ausdruck = _kw[0].value
    if isinstance(_ausdruck, ast.Name):
        _zuw = [n for n in ast.walk(_fns["run_task"]) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == _ausdruck.id for t in n.targets)]
        _ausdruck = _zuw[0].value if len(_zuw) == 1 else None
    if _ausdruck is not None:
        _code = compile(ast.Expression(_ausdruck), "agent.py", "eval")
        _wert = [eval(_code, {}, {"self": types.SimpleNamespace(is_sub_agent=sub), "session_id": sid})  # noqa: S307
                 for sub, sid in ((False, "s-1"), (True, "s-1"), (False, ""))]
check(_wert == ["s-1", "", ""], "Sitzung = session_id des Chats; Unter-Agent und ohne Sitzung leer", _wert)
_hl = _ladeaufrufe(_fns["_run_headless"])
check(len(_hl) == 1 and not any(k.arg == "sitzung" for k in _hl[0].keywords),
      "headless laedt ohne Sitzung (wie bisher)")

print("\n%d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
