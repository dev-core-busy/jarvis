#!/usr/bin/env python3
"""Waechter Befund R2 (2026-12-21): die DLP haelt den Dienst nicht mehr an.

ANLASS: nach Q1 liefen die Muster linear, aber (a) die Schalter-Muster kosteten
1,2–3,6 s je MB ("curl " x N, "net -U a" x N), und ein Suchlauf des re-Moduls
gibt den GIL nicht ab – ``asyncio.to_thread(dlp.antwort, …)`` mit 8 MB legte die
Ereignisschleife 10,9 s still, 32 MB 43,6 s; die WebSocket-Schwaerzung lief ohne
Groessengrenze IN der Schleife; zwei Routen, die ihre Eingabe zurueckgeben,
hatten keine Rumpfgrenze. (b) Ein eigenes hinterlegtes Kennwort "!" x 64.000
gegen 1 MB "!" kostete 48 s (Wertlaenge x Textlaenge).

Gemessen wird die WIRKUNG, ohne feste Sekundengrenzen (die haengen an Maschine
und Last – Register: „EINE LAUFZEITPROBE MIT FESTER SEKUNDENGRENZE BEISST NUR
OHNE LAST“):
  [A] Stillstand der Ereignisschleife waehrend ``dlp.antwort`` im Thread: der
      groesste einzelne Stillstand im VERHAELTNIS zur Gesamtdauer (frueher war
      er die Gesamtdauer – ein einziger C-Aufruf).
  [B] Kosten je MB fuer die Eingaben des Befunds und fuer Wiederholungen JEDES
      Programmnamens der Schalter (per Introspektion aus ``_SCHALTER_PROG``) im
      Verhaeltnis zu gleich langem Fliesstext.
  [C] Stueckweise Suche == ganze Suche: Geheimnisse an jeder Fenstergrenze, ein
      langer Wert ueber mehrere Fenster, ueberlappende Geheimnisse vereint.
  [D] Hinterlegte Werte: mit Eigentuemer hoechstens ``WERT_MAX`` Zeichen, ohne
      (Server) laenger; Mailkennwort beim Speichern gedeckelt (gleiche Zahl).
  [E] WebSocket: grosse Nachricht im Thread (Schleife laeuft weiter), Reihenfolge
      bleibt, kleine Nachricht unveraendert in der Schleife.
  [F] Rumpfgrenze der Verlaufsrouten (Ankuendigung UND gezaehlter Rumpf).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import json
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# backend.config nie echt importieren (schreibt die Live-settings.json zurueck)
sys.modules["backend.config"] = types.ModuleType("backend.config")

from backend import anonym_regeln as R  # noqa: E402
from backend import dlp  # noqa: E402

dlp._settings_cache = (time.monotonic() + 1e9, frozenset())

OK = FAIL = 0


def check(bed, text, info=None):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + ("" if info is None else "  – " + str(info)[:300]))


def abbruch(grund: str):
    print("ABBRUCH: " + grund)
    sys.exit(2)


def _auf(t: str, n: int) -> str:
    return (t * (n // len(t) + 1))[:n]


FLIESS = "Das ist ein ganz normaler Satz mit Woertern. "
MAIN = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
MAIN_BAUM = ast.parse(MAIN)


def _fn(baum, name):
    for n in ast.walk(baum):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


# ════════════════════════════════════════════════════════════════════════════
print("── [A] Stillstand der Ereignisschleife: dlp.antwort im Thread ──")


async def _stillstand(f, *args):
    """(Gesamtdauer, groesster einzelner Stillstand) – ein Ticker in der
    Schleife misst, wie lange er ueber seine 5 ms hinaus warten musste."""
    stopp, groesster = False, 0.0

    async def ticker():
        nonlocal groesster
        while not stopp:
            t0 = time.monotonic()
            await asyncio.sleep(0.005)
            groesster = max(groesster, time.monotonic() - t0 - 0.005)

    tk = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    t0 = time.monotonic()
    await asyncio.to_thread(f, *args)
    dauer = time.monotonic() - t0
    stopp = True
    await tk
    return dauer, groesster


def _ein_aufruf(n: int):
    """Positivkontrolle: EIN Suchlauf ohne Fenster ueber den ganzen Text – so
    lief es vor R2. Muss als Stillstand erkannt werden."""
    t = _auf("curl ", n)
    return lambda: list(R._SCHALTER_PROG.finditer(t)) and list(R._GEHEIM_PRAEFIX.finditer(t))


N_STILL = 4 * 1024 * 1024
_d, _g = asyncio.run(_stillstand(_ein_aufruf(N_STILL)))
if _d < 0.05:
    abbruch("Positivkontrolle: der Suchlauf dauert nur %.3f s – zu kurz, um einen Stillstand zu messen" % _d)
if _g < 0.5 * _d:
    abbruch("Positivkontrolle: EIN Suchlauf ueber %d MB (%.2f s) zeigt nur %.0f ms Stillstand – "
            "die Messung sieht den GIL nicht" % (N_STILL >> 20, _d, _g * 1000))
print("  OK   Positivkontrolle: ein Suchlauf am Stueck haelt die Schleife an (%.2f s, Stillstand %.2f s)" % (_d, _g))

for _name, _e in (("curl -u", "curl -u "), ("net -U a", "net -U a "), ("mysql", "mysql "),
                  ("Fliesstext", FLIESS), ("Kennwort + langer Wert", None)):
    _t = ("Kennwort: " + "ä" * N_STILL) if _e is None else _auf(_e, N_STILL)
    _roh = json.dumps({"text": _t}, ensure_ascii=False).encode()
    _d, _g = asyncio.run(_stillstand(dlp.antwort, _roh, "/api/x", ""))
    # Der Rest des Stillstands ist json.loads/dumps (ein C-Aufruf je Antwort) –
    # er waechst mit der Groesse, die Schwaerzung selbst darf nicht dazukommen
    check(_g < 0.25 * _d, "%s (%d MB): groesster Stillstand %.0f ms von %.2f s" % (
        _name, N_STILL >> 20, _g * 1000, _d))

# ════════════════════════════════════════════════════════════════════════════
print("\n── [B] Kosten je MB gegen Fliesstext ──")
_N = 256 * 1024      # zwei Fenster; darunter kippt das Verhaeltnis ins Rauschen


def _zeit(f, t, wdh=3):
    best = None
    for _i in range(wdh):
        t0 = time.thread_time()
        f(t)
        d = time.thread_time() - t0
        best = d if best is None else min(best, d)
    return best


def _finden(t):
    return R.finden(t, ("geheimnis",))


_basis = _zeit(_finden, _auf(FLIESS, _N))
if _basis <= 0:
    abbruch("Fliesstext-Messung ergab 0 s – Uhr zu grob")
# Positivkontrolle: das alte Schalter-Muster (ein Muster je Programm, Abstand als
# fauler Quantor) MUSS als zu teuer erkannt werden
import re  # noqa: E402

_ALT_CURL = re.compile(r"(?i)\b(?:curl|wget)\b[^\n|;&]{0,300}?(?<!\S)(?:-u|--user|--http-user)"
                       r"(?:[ \t]{1,3}|=)?[\"']?[^\s:\"']{1,64}:(?P<w>[^\s\"',;]{3,})")
_t_alt = _zeit(lambda t: (_finden(t), list(_ALT_CURL.finditer(t))), _auf("curl ", _N))
FAKTOR = 3.0
if _t_alt <= FAKTOR * _basis:
    abbruch("Positivkontrolle: das alte curl-Muster kostet nur %.1fx Fliesstext – die Messung "
            "unterscheidet nicht" % (_t_alt / _basis))
print("  OK   Positivkontrolle: altes curl-Muster %.1fx Fliesstext (Grenze %.0fx)" % (_t_alt / _basis, FAKTOR))

_proben = {"curl ": "curl ", "curl -u ": "curl -u ", "net -U a ": "net -U a ", "mysql -p": "mysql -p ",
           "Kennwort: ": "Kennwort: ", "password=": "password= "}
# Jeder Programmname der Schalter, aus dem Muster gelesen (ein neues Programm ist
# automatisch dabei)
_namen = re.findall(r"[a-z][a-z-]+", R._SCHALTER_PROG.pattern.replace("(?i)", ""))
_namen = sorted({w for w in _namen if len(w) >= 3})
if len(_namen) < 6:
    abbruch("Programmnamen aus _SCHALTER_PROG nicht lesbar: %r" % _namen)
for _w in _namen:
    _proben[_w + " -x"] = _w + " -x "
for _name, _e in sorted(_proben.items()):
    _mal = _zeit(_finden, _auf(_e, _N), wdh=2) / _basis
    if _mal > FAKTOR:
        # Kurze Texte streuen unter Last: ueber einen Befund entscheidet die
        # laengere Messung, beide Seiten frisch und mit doppelter Laenge
        _mal = _zeit(_finden, _auf(_e, 2 * _N)) / _zeit(_finden, _auf(FLIESS, 2 * _N))
    check(_mal <= FAKTOR, "%r x N: %.1fx Fliesstext" % (_name, _mal))
# Liegt regulaer bei gut 2x – mit _N Zeichen kaeme Rauschen unter Last ueber die
# Grenze (4 von 32 Messungen), deshalb hier die doppelte Laenge
_k = _zeit(lambda t: dlp.treffer(t, ""), _auf("curl -u a:bcd ", 2 * _N))
_mal = _k / _zeit(lambda t: dlp.treffer(t, ""), _auf(FLIESS, 2 * _N))
check(_mal <= FAKTOR, "dlp.treffer mit vielen echten curl-Treffern bleibt im Rahmen (%.1fx)" % _mal)

# ════════════════════════════════════════════════════════════════════════════
print("\n── [C] Stueckweise Suche findet dasselbe wie die ganze ──")


def _ganz(text):
    """Dieselbe Suche ohne Fenster: alle_treffer auf finditer zurueckgestellt."""
    alt = R.alle_treffer
    R.alle_treffer = lambda m, t: m.finditer(t)
    try:
        return [(x.start, x.ende, x.art) for x in R.finden(text)]
    finally:
        R.alle_treffer = alt


GEHEIM = ["Kennwort: Geheim99!", "password=hunter2xyz", "mysql -u root -pS3cretX",
          "curl -u bob:pa55word http://x", "smbclient //h/s -U bob%Pa55w", "ldapsearch -x -w Lda9pw",
          "redis-cli -a R3dispw", "sshpass -p Ssh9pw ssh h", "Bearer abcdefghijklmnop",
          "https://u:Pw12345@host/x", "AKIA" + "A" * 16,
          "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJtYXgifQ.c2lnbmF0dXJlX19fXw",
          "| Benutzer | Kennwort |\n|---|---|\n| bert | Tab3llePw |\n",
          "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\n-----END PRIVATE KEY-----",
          "IBAN DE89370400440532013000", "Herr Max Mustermann", "max@beispiel.de",
          "geboren am 01.02.1980", "token: " + "x" * 20000, "Kennwort: " + "y" * 300000]
if R.STUECK + R.UEBERLAPP >= 400_000:
    abbruch("Fenster groesser als die Probetexte – [C] mess nichts")
# Hinter dem Geheimnis nur so viel Text, dass sein Fenster nicht das letzte ist
# (sonst schneidet nichts ab) – bis 2026-12-22 standen dort drei leere Fenster,
# 150 von 216 s des Waechters. Am Ende steht ein ZWEITES Geheimnis: wer nach
# einem abgeschnittenen Treffer den Rest auslaesst, faellt damit auf.
_NACH = " Kennwort: Nachher7! max@beispiel.de "
_abw = []
_n_faelle = 0
_kuerzester = None
for _g in GEHEIM:
    for _ziel in (R.STUECK - len(_g) // 2, R.STUECK - 1, R.STUECK, 2 * R.STUECK - 3,
                  R.STUECK + R.UEBERLAPP - 10, 5):
        _vor = _auf(FLIESS, max(0, _ziel))
        _nach = 2 * R.UEBERLAPP + (R.STUECK if _ziel < R.STUECK // 2 else 0)
        _t = _vor + _g + " " + _auf(FLIESS, _nach) + _NACH + FLIESS
        _n_faelle += 1
        _kuerzester = len(_t) if _kuerzester is None else min(_kuerzester, len(_t))
        _a = _ganz(_t)
        _b = [(x.start, x.ende, x.art) for x in R.finden(_t)]
        if _a != _b or not any(x[0] > len(_t) - len(_NACH + FLIESS) for x in _b):
            _abw.append((_g[:24], _ziel, sorted(set(_a) ^ set(_b))[:2]))
check(_kuerzester > R.STUECK + R.UEBERLAPP, "Positivkontrolle: jeder Probetext ist laenger als ein Fenster",
      _kuerzester)
check(not _abw, "%d Faelle an Fenstergrenzen: stueckweise == ganz" % _n_faelle, _abw[:3])
_lang = "x " + "Kennwort: " + "z" * (3 * R.STUECK) + " danach"
_g = dlp.text(_lang, betrachter="")
check(_g == "x Kennwort: " + dlp.MARKE + " danach", "Wert ueber drei Fenster: ganz geschwaerzt", _g[:60])
# Ein Treffer endet spaetestens NEU_LESEN_MAX Zeichen nach seinem Anfang (ein
# einzelner Aufruf ueber den ganzen Rest hielte den GIL)
_sehr = "Kennwort: " + "z" * (R.NEU_LESEN_MAX + 3 * R.STUECK)
_tr = [t for t in R.finden(_sehr, ("geheimnis",))]
check(bool(_tr) and _tr[0].start < 20 and _tr[0].ende - _tr[0].start <= R.NEU_LESEN_MAX,
      "Neulesen ohne Fenster hoechstens NEU_LESEN_MAX", [(t.start, t.ende) for t in _tr][:3])
# base64-Pruefung ueber mehrere Stuecke: Text hinter langem base64 bleibt Lesetext
_b64 = "QUJD" * (3 * dlp._DATEN_STUECK // 4)
check(dlp.ist_daten(_b64), "Positivkontrolle: langes base64 gilt als Daten")
check(not dlp.ist_daten(_b64 + " Kennwort: Geheim99!"), "Text hinter langem base64 ist kein Datum")
check(not dlp.ist_daten("data:image/png;base64," + _b64 + " Kennwort: Geheim99!"),
      "data:-Adresse mit Text hinter dem Rumpf ist kein Datum")
# Ueberlappende Geheimnisse werden vereint (sonst blieb der Rest des kuerzeren sichtbar)
_v = R.bereinigen([R.Treffer(0, 10, "GEHEIMNIS"), R.Treffer(5, 30, "GEHEIMNIS"), R.Treffer(28, 40, "GEHEIMNIS")])
check([(t.start, t.ende) for t in _v] == [(0, 40)], "bereinigen: ueberlappende Geheimnisse vereint", _v)
_t = "ldapsearch -x -w Lda9pwAKIAAAAAAAAAAAAAAAAA-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\n-----END PRIVATE KEY-----"
_g = dlp.text(_t, betrachter="")
check("MIIEvQ" not in _g and "Lda9pw" not in _g, "Schalterwert, der in einen Schluessel reicht: beides geschwaerzt", _g)
_t = "curl -u a:Erst1pw -u b:Zweit2pw http://x"
_g = dlp.text(_t, betrachter="")
check("Erst1pw" not in _g and "Zweit2pw" not in _g, "zwei -u in einer curl-Zeile: beide geschwaerzt", _g)
for _t, _soll in (("mkdir -p abcdef", False), ("ssh -p2222 host", False), ("curl x | grep -u a:bcd", False),
                  ("mysql\n-pGeheim1", False), ("ldapsearch -W x -w Geh3im", True), ("ldapsearch -W Geh3im", False),
                  ("net use -U bob%Geh3im", True), ("echo net; -U bob%Geh3im", False),
                  ("mysql a-pGeheim1", False), ("mysql " + "x " * 99 + "-pGeheim1", True),
                  ("mysql " + "x " * 101 + "-pGeheim1", False),
                  ("curl " + "x " * 149 + "-u a:Geheim1", True), ("curl " + "x " * 151 + "-u a:Geheim1", False)):
    check(bool(R.schalter_werte(_t)) == _soll, "%r %s" % (_t, "trifft" if _soll else "trifft nicht"))

# ════════════════════════════════════════════════════════════════════════════
print("\n── [D] Hinterlegte Werte: Laengendeckel ──")
dlp._zuruecksetzen_fuer_test()
dlp._settings_cache = (time.monotonic() + 1e9, frozenset())
dlp.bekannt("!" * dlp.WERT_MAX, "anna", bereich="mail")
dlp.bekannt("?" * (dlp.WERT_MAX + 1), "anna", bereich="mail")
dlp.bekannt("S" * (dlp.WERT_MAX + 50) + "1", None)
_e = dlp._erkenner("anna")
check("!" * dlp.WERT_MAX in _e.eigen, "Positivkontrolle: eigener Wert mit WERT_MAX Zeichen gilt")
check("?" * (dlp.WERT_MAX + 1) not in _e.eigen, "eigener Wert ueber WERT_MAX wird nicht hinterlegt")
check(("S" * (dlp.WERT_MAX + 50) + "1") in _e.server, "Server-Wert ueber WERT_MAX gilt weiter")
# Aufwand: eigener Wert aus "!" gegen Text aus "!" (der Befund) – im Rahmen eines
# gleich langen Fliesstexts mit demselben Erkenner
_t1, _t2 = _auf("!", 256 * 1024), _auf(FLIESS, 256 * 1024)
_k1 = _zeit(lambda t: dlp.treffer(t, "anna"), _t1, wdh=2)
_k2 = _zeit(lambda t: dlp.treffer(t, "anna"), _t2, wdh=2)
check(_k1 <= 20 * _k2 + 0.05, "\"!\" x WERT_MAX gegen \"!\"-Text: %.2f s gegen %.2f s Fliesstext" % (_k1, _k2))
check(dlp.text("x " + "!" * dlp.WERT_MAX + " y", betrachter="anna") == "x " + dlp.MARKE + " y",
      "Positivkontrolle: der eigene Wert wird geschwaerzt")
# Hinterlegter Wert ueber einer Fenstergrenze der Suche
_srv = "S" * (dlp.WERT_MAX + 50) + "1"
for _pos in (R.STUECK - 10, R.STUECK - len(_srv) // 2, 2 * R.STUECK - 1):
    _t = _auf(FLIESS, _pos) + " " + _srv + " " + _auf(FLIESS, 2 * R.STUECK)
    check(_srv not in dlp.text(_t, betrachter="anna"), "Server-Wert an Fenstergrenze %d geschwaerzt" % _pos)

dlp._zuruecksetzen_fuer_test()

# Mailkennwort: gleiche Grenze, beim Speichern abgewiesen (Wirkung am Ausschnitt)
MA = ast.parse((ROOT / "backend" / "mail_accounts.py").read_text(encoding="utf-8"))
_k = [n for n in MA.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "KENNWORT_MAX" for t in n.targets)]
check(bool(_k) and isinstance(_k[0].value, ast.Constant) and _k[0].value.value == dlp.WERT_MAX,
      "mail_accounts.KENNWORT_MAX == dlp.WERT_MAX")
_sp = _fn(MA, "speichern")
if _sp is None:
    abbruch("mail_accounts.speichern nicht gefunden")


class MailFehler(Exception):
    def __init__(self, text, art=""):
        super().__init__(text)


def _speichern_mit(pw):
    gesetzt = []
    ns = {"MailFehler": MailFehler, "norm_user": lambda u: u, "_laden": lambda: {},
          "_leer": lambda u: {}, "AENDERBAR": {"passwort"}, "KENNWORT_MAX": dlp.WERT_MAX,
          "verschluesseln": lambda w: gesetzt.append(w) or "enc", "re": re,
          # seit R3 (427e4d81) liest ``speichern`` vor dem Verschluesseln den
          # Bewaehrt-Stand; ohne die Namen brach der Ausschnitt mit NameError ab
          "bewaehrt": lambda k: False, "_abdruck": lambda k: "", "_anmeldename": lambda k: ""}
    exec(compile(ast.Module(body=[_sp], type_ignores=[]), "mail_speichern", "exec"), ns)
    try:
        ns["speichern"]("anna", {"passwort": pw})
    except MailFehler as e:
        return "abgewiesen", str(e)
    except Exception as e:  # noqa: BLE001 - spaetere Schritte fehlen im Ausschnitt
        return ("gespeichert" if gesetzt else "fehler"), repr(e)
    return ("gespeichert" if gesetzt else "fehler"), ""


_r = _speichern_mit("a" * dlp.WERT_MAX)
check(_r[0] == "gespeichert", "Positivkontrolle: Kennwort mit WERT_MAX Zeichen wird gespeichert", _r)
_r = _speichern_mit("a" * (dlp.WERT_MAX + 1))
check(_r[0] == "abgewiesen", "Kennwort ueber WERT_MAX wird abgewiesen", _r)

# ════════════════════════════════════════════════════════════════════════════
print("\n── [E] WebSocket: grosse Nachricht im Thread, Reihenfolge bleibt ──")
_ws_fn = _fn(MAIN_BAUM, "_dlp_ws_einhaengen")
if _ws_fn is None:
    abbruch("_dlp_ws_einhaengen fehlt in main.py")
_ns = {"_ws_client_types": {}, "_ws_usernames": {}}
exec(compile(ast.Module(body=[_ws_fn], type_ignores=[]), "main_ausschnitt", "exec"), _ns)


class _WS:
    def __init__(self):
        self.gesendet = []

    async def send_json(self, data, mode="text"):
        self.gesendet.append(data)

    async def send_text(self, data):
        self.gesendet.append(data)


async def _ws_probe():
    ws = _WS()
    _ns["_dlp_ws_einhaengen"](ws)
    gross = {"type": "response", "message": _auf("curl -u ", 4 * 1024 * 1024)}
    klein = {"type": "status", "message": "Kennwort: Geheim99!"}
    stopp, groesster = False, 0.0

    async def ticker():
        nonlocal groesster
        while not stopp:
            t0 = time.monotonic()
            await asyncio.sleep(0.005)
            groesster = max(groesster, time.monotonic() - t0 - 0.005)

    tk = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    t0 = time.monotonic()
    a = asyncio.create_task(ws.send_json(gross))
    await asyncio.sleep(0)
    b = asyncio.create_task(ws.send_json(klein))
    await asyncio.gather(a, b)
    dauer = time.monotonic() - t0
    stopp = True
    await tk
    return ws, dauer, groesster


_ws, _d, _g = asyncio.run(_ws_probe())
check(len(_ws.gesendet) == 2, "Positivkontrolle: beide Nachrichten gesendet", len(_ws.gesendet))
check(_d > 0.05, "Positivkontrolle: die grosse Nachricht kostet messbar Zeit (%.2f s)" % _d)
check(_g < 0.25 * _d, "grosse Nachricht: groesster Stillstand %.0f ms von %.2f s" % (_g * 1000, _d))
check([m.get("type") for m in _ws.gesendet] == ["response", "status"],
      "Reihenfolge bleibt: die kleine Nachricht ueberholt die grosse nicht",
      [m.get("type") for m in _ws.gesendet])
check(len(_ws.gesendet) == 2 and "Geheim99!" not in _ws.gesendet[1]["message"],
      "kleine Nachricht geschwaerzt", _ws.gesendet[1:])
check(dlp.umfang({"a": ["x" * 10, {"b": "y" * 5}]}) == 1 + 1 + 2 + 10 + 1 + 1 + 5,
      "umfang zaehlt Zeichen und Elemente", dlp.umfang({"a": ["x" * 10, {"b": "y" * 5}]}))
# Die Zaehlung endet, sobald die Grenze ueberschritten ist (ein Container zaehlt
# dabei mit seiner Laenge auf einmal): weit unter der Gesamtgroesse von 101.000
_u = dlp.umfang(["x" * 100] * 1000, grenze=500)
check(500 < _u < 2000, "umfang endet kurz ueber der Grenze statt alles zu zaehlen", _u)

# ════════════════════════════════════════════════════════════════════════════
print("\n── [F] Rumpfgrenze der Verlaufsrouten ──")
_rg = _fn(MAIN_BAUM, "_rumpf_gedeckelt")
_jo = _fn(MAIN_BAUM, "_json_objekt")
if _rg is None or _jo is None:
    abbruch("_rumpf_gedeckelt/_json_objekt fehlen in main.py")


class HTTPException(Exception):
    def __init__(self, status, detail=""):
        super().__init__(detail)
        self.status_code = status


class _Req:
    def __init__(self, teile, laenge=None):
        self._teile = teile
        self.headers = {} if laenge is None else {"content-length": str(laenge)}
        self.gelesen = 0

    async def stream(self):
        for t in self._teile:
            self.gelesen += len(t)
            yield t

    async def json(self):
        return json.loads(b"".join(self._teile))


_ns = {"HTTPException": HTTPException, "json": json, "Request": object,
       "_rumpf_grenze_mod": types.SimpleNamespace(_text_zu_gross=lambda g: "zu gross")}
_zg = next((n for n in MAIN_BAUM.body if isinstance(n, ast.ClassDef) and n.name == "_RumpfZuGross"), None)
if _zg is None:
    abbruch("_RumpfZuGross fehlt in main.py")
exec(compile(ast.Module(body=[_zg, _rg, _jo], type_ignores=[]), "main_ausschnitt", "exec"), _ns)


async def _rumpf(req, grenze):
    try:
        return await _ns["_json_objekt"](req, grenze)
    except HTTPException as e:
        return e.status_code


_r = asyncio.run(_rumpf(_Req([b'{"messages": [', b'"a"]}']), 1000))
check(_r == {"messages": ["a"]}, "Positivkontrolle: kleiner Rumpf wird gelesen", _r)
_q = _Req([b"x" * 600, b"x" * 600], laenge=1200)
check(asyncio.run(_rumpf(_q, 1000)) == 413 and _q.gelesen == 0,
      "angekuendigt zu gross: 413, ohne zu lesen", _q.gelesen)
_q = _Req([b"x" * 600, b"x" * 600, b"x" * 600])
check(asyncio.run(_rumpf(_q, 1000)) == 413 and _q.gelesen <= 1200,
      "ohne Ankuendigung zu gross: 413, Lesen bricht ab", _q.gelesen)
_q = _Req([b"x" * 600, b"x" * 600], laenge=10)
check(asyncio.run(_rumpf(_q, 1000)) == 413, "falsche Ankuendigung: gezaehlt wird trotzdem")
for _route in ("chat_history_append", "chat_history_replace", "chat_sessions_save_transcript"):
    _f = _fn(MAIN_BAUM, _route)
    _aufrufe = [c for c in ast.walk(_f) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_json_objekt"] \
        if _f else []
    _roh = [c for c in ast.walk(_f) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "json"] if _f else []
    check(bool(_aufrufe) and all(len(c.args) == 2 and getattr(c.args[1], "id", "") == "VERLAUF_RUMPF_MAX"
                                 for c in _aufrufe) and not _roh,
          "%s liest den Rumpf nur gedeckelt" % _route)

print("\nErgebnis: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
