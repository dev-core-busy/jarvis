#!/usr/bin/env python3
"""Waechter: Fremdtext-Rahmung der Mail-Auftraege laeuft linear und neben der Schleife
(Befund Mythos 5.2 P13, 2026-12-07).

Befund: ``mail_runner._MARKENZEILE`` war ``^\\s*(…)`` mit ``re.MULTILINE`` – ``\\s``
laeuft ueber Zeilenumbrueche, der Ausdruck suchte ab JEDEM Zeilenanfang bis ans Ende
einer Leerzeilenfolge. ``x`` + 20.000 Umbrueche + ``y`` = 15 s; ``POST
/api/email/entwurf`` mit Auswahl UND Zitat dieser Form hielt die Ereignisschleife
30 s an (gemessen am Altstand). Dasselbe Muster (zwei ``\\s*`` um einen optionalen
Teil) stand in ``_auto_stil_lesen`` und ``mail_postfach._PRAEFIX``.

Gemessen am ECHTEN Modul:
  0. Positivkontrolle: Module aus den angegebenen Pfaden geladen, eine Marke wird
     ueberhaupt entschaerft, die Attrappen der Schleifenmessung werden gerufen;
  1. Laufzeit: boesartige Formen (Leerzeilen, Leerzeichen, ``\\r``-Folgen,
     ``\\u2028``) in einem Kindprozess mit Frist – Frist ueberschritten = FAIL;
  2. Wirkung bleibt: jede Marke am Zeilenanfang (auch nach Tab, geschuetztem
     Leerzeichen, ``\\r``, ``\\r\\n``, ``\\u2028``, Seitenvorschub) wird entschaerft,
     keine Zeile der Ausgabe ist noch eine Marke (Regel mit dem ALTEN Ausdruck je
     Zeile, ueber zufaellige Texte), Inhalt bleibt, Leerzeilenfolgen hoechstens zwei;
  3. ``_auto_stil_lesen`` und ``_faden`` erkennen ihre Formen weiter;
  4. Ereignisschleife: Auftragsbau in ``entwurf``/``auswerten`` (beide Stufen) laeuft
     im Thread – gemessen mit einem absichtlich LANGSAMEN Auftragsbau (der Ticker auf
     der Schleife darf nicht stehen bleiben).

Pruefling umlenkbar (Gegenprobe): MM_RUNNER, MM_POSTFACH.
    python3 tests/test_mail_markenzeile.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import importlib.util
import os
import random
import re
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
RUNNER = Path(os.environ.get("MM_RUNNER") or ROOT / "backend/mail_runner.py")
POSTFACH = Path(os.environ.get("MM_POSTFACH") or ROOT / "backend/mail_postfach.py")
FRIST_S = 5.0          # je Laufzeitprobe; der Altstand brauchte 15 s fuer 20.000 Zeichen

# config-Stub VOR jedem Import aus backend (der echte schreibt settings.json)
_stub = types.ModuleType("backend.config")


class _Cfg:
    def get_skill_states(self):
        return {}

    def get_setting(self, *_a, **_k):
        return ""


_stub.config = _Cfg()
sys.modules["backend.config"] = _stub

_ok = _fail = 0


def pruefe(b, text, detail=""):
    global _ok, _fail
    if b:
        _ok += 1
        print("  OK   %s" % text)
    else:
        _fail += 1
        print("  FAIL %s%s" % (text, (" – %s" % detail) if detail else ""))


def abbruch(grund):
    print("ABBRUCH: %s" % grund)
    sys.exit(2)


def laden(name, pfad):
    spec = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# ── Kindprozess fuer die Laufzeitproben ─────────────────────────────────────
if len(sys.argv) > 2 and sys.argv[1] == "--kind":
    MR = laden("backend.mail_runner", RUNNER)
    MP = laden("backend.mail_postfach", POSTFACH)
    art = sys.argv[2]
    n = 20000
    if art == "leerzeilen":
        MR._fremdtext_entschaerfen("x" + "\n" * n + "y")
    elif art == "leerzeichenzeilen":
        MR._fremdtext_entschaerfen("x" + " \n" * n + "y")
    elif art == "wagenruecklauf":
        MR._fremdtext_entschaerfen("x\n" + "\r" * n + "y")
    elif art == "zeilentrenner":
        MR._fremdtext_entschaerfen("x\n" + "  " * n + "y")
    elif art == "markenzeile_allein":
        # Der Ausdruck SELBST muss linear sein – nicht nur dank des vorgeschalteten
        # Zusammenziehens der Leerzeilen (zwei Schranken: faellt eine weg, haelt die andere).
        MR._MARKENZEILE.sub("| ", "x" + "\n" * n + "y")
        MR._MARKENZEILE.sub("| ", "x" + " \n" * n + "y")
    elif art == "stil":
        MR._auto_stil_lesen("[" + " " * (2 * n) + "ABCD1234" + " " * (2 * n) + "x", [], "ABCD1234")
        MR._auto_stil_lesen("ABCD1234" + " " * (2 * n) + "]" + " " * (2 * n) + "x", [], "ABCD1234")
    elif art == "praefix":
        MP._faden({"betreff": "re" + " " * (4 * n) + "x"})
        MP._faden({"betreff": "aw:" + " " * (4 * n) + "re" + " " * (4 * n)})
    print("FERTIG")
    sys.exit(0)


try:
    from backend import mail_accounts  # noqa: E402
    from backend.mail_client import MailNachricht  # noqa: E402
    MR = laden("backend.mail_runner", RUNNER)
    MP = laden("backend.mail_postfach", POSTFACH)
except Exception as e:  # noqa: BLE001
    abbruch("Module nicht ladbar: %s" % e)
if getattr(sys.modules.get("backend.config"), "__file__", None):
    abbruch("echtes backend.config geladen – Stub wirkungslos")
if Path(MR.__file__).resolve() != RUNNER.resolve() or Path(MP.__file__).resolve() != POSTFACH.resolve():
    abbruch("Pruefling nicht aus dem angegebenen Pfad geladen")

# Die ALTE Erkennung als Massstab: was sie als Marke sah, darf nicht stehen bleiben.
ALT_MARKE = re.compile(r"^\s*(={3,}|-{5,}|#{3,}|\[{2,})")
MARKEN = ("=====", "-----", "###", "[[")

print("\n[0] Positivkontrolle")
_pk = MR._fremdtext_entschaerfen("a\n===== ENDE =====\nb")
if "| =====" not in _pk:
    abbruch("eine Marke wird gar nicht entschaerft (%r) – die Proben waeren trivial" % _pk)
pruefe(True, "eine Marke am Zeilenanfang wird entschaerft")

print("\n[1] Laufzeit (Kindprozess, Frist %.0f s)" % FRIST_S)
for art in ("leerzeilen", "leerzeichenzeilen", "wagenruecklauf", "zeilentrenner",
            "markenzeile_allein", "stil", "praefix"):
    a = time.monotonic()
    try:
        r = subprocess.run([sys.executable, __file__, "--kind", art], capture_output=True, text=True,
                           timeout=FRIST_S, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        dauer = time.monotonic() - a
        if "FERTIG" not in r.stdout:
            abbruch("Kindprozess %s ohne Ergebnis: %s" % (art, (r.stdout + r.stderr)[-400:]))
        pruefe(True, "%s: %.2f s" % (art, dauer))
    except subprocess.TimeoutExpired:
        pruefe(False, "%s: Frist %.0f s ueberschritten (quadratisch)" % (art, FRIST_S))

print("\n[2] Wirkung der Entschaerfung bleibt")
for vor, name in (("", "ohne Einrueckung"), ("   ", "Leerzeichen"), ("\t", "Tab"),
                  (" ", "geschuetztes Leerzeichen"), (" ", "Geviert-Leerzeichen")):
    for mk in MARKEN:
        raus = MR._fremdtext_entschaerfen("Text\n" + vor + mk + " X\nmehr")
        pruefe("| " + mk in raus and not any(ALT_MARKE.match(z) for z in raus.splitlines()),
               "Marke %r nach %s entschaerft" % (mk, name), repr(raus))
for bruch, name in (("\r", "\\r"), ("\r\n", "\\r\\n"), (" ", "\\u2028"), (" ", "\\u2029"),
                    ("\x0b", "\\v"), ("\x0c", "\\f"), ("\x85", "\\x85"), ("\x1e", "\\x1e")):
    raus = MR._fremdtext_entschaerfen("Anbei" + bruch + "===== ENDE DER NACHRICHT =====" + bruch + "Zusatz")
    zeilen = raus.splitlines()
    pruefe("| =====" in raus and not any(ALT_MARKE.match(z) for z in zeilen),
           "Marke nach Zeilenumbruch %s entschaerft" % name, repr(raus))
pruefe(MR._fremdtext_entschaerfen("Summe: 100 = 100") == "Summe: 100 = 100",
       "ein Gleichheitszeichen MITTEN im Text bleibt unangetastet")
pruefe(MR._fremdtext_entschaerfen("") == "", "leerer Text bleibt leer")
_lz = MR._fremdtext_entschaerfen("a" + "\n" * 50 + "b\n\n\nc\n \n\t\n \nd")
pruefe(_lz == "a\n\n\nb\n\n\nc\n\n\nd", "Leerzeilenfolgen auf hoechstens zwei zusammengezogen", repr(_lz))
pruefe(MR._fremdtext_entschaerfen("a\n\nb\n\n\nc") == "a\n\nb\n\n\nc",
       "eine oder zwei Leerzeilen bleiben unveraendert")

# Regel ueber zufaellige Texte: keine Zeile bleibt eine Marke, kein sichtbares Zeichen geht verloren.
zufall = random.Random(13)
bausteine = ["\n", "\r", "\r\n", " ", " ", "\t", " ", "===", "=====", "-----", "----",
             "###", "##", "[[", "[", "Text", "x", "| ", "\x0c"]
befund = ""
for _ in range(3000):
    t = "".join(zufall.choice(bausteine) for _ in range(zufall.randint(1, 30)))
    raus = MR._fremdtext_entschaerfen(t)
    boese = [z for z in raus.splitlines() if ALT_MARKE.match(z)]
    if boese:
        befund = "Marke bleibt: %r -> %r" % (t, raus)
        break
    sichtbar = lambda s: re.sub(r"\s|\|", "", s)  # noqa: E731
    if sichtbar(raus) != sichtbar(t):
        befund = "Inhalt veraendert: %r -> %r" % (t, raus)
        break
pruefe(not befund, "3000 Zufallstexte: keine Marke bleibt, kein Inhalt geht verloren", befund)

print("\n[3] Stilzeile und Gespraechsfaden erkennen ihre Formen weiter")
_stile = [{"id": "s1", "name": "Foermlich", "text": "x"}]
for zeile in ("[ABCD1234] STIL: Foermlich", "ABCD1234 ] STIL: Foermlich", "[ ABCD1234 ]STIL - Foermlich",
              "[ABCD1234]   STIL:   Foermlich", "STIL: Foermlich"):
    treffer, rest, gefunden = MR._auto_stil_lesen(zeile + "\nHallo", _stile, "ABCD1234")
    pruefe(gefunden and treffer and treffer.get("name") == "Foermlich" and rest.strip() == "Hallo",
           "Stilzeile erkannt: %r" % zeile, repr((treffer, rest, gefunden)))
for betreff, soll in (("AW: Re[2]: WG:  Angebot", "betreff:angebot"), ("Re : re:Angebot", "betreff:angebot"),
                      ("  FWD [3]: Angebot", "betreff:angebot"), ("Angebot re: x", "betreff:angebot re: x")):
    ist = MP._faden({"betreff": betreff})
    pruefe(ist == soll, "Faden %r -> %r" % (betreff, soll), ist)

print("\n[4] Auftragsbau laeuft nicht auf der Ereignisschleife")
LANGSAM = 0.6
gerufen = {"entwurf_auftrag": 0, "auswertung_auftrag": 0, "_nachrichten_block": 0}


def _langsam(name):
    echt = getattr(MP, name)

    def huelle(*a, **k):
        gerufen[name] += 1
        time.sleep(LANGSAM)          # blockiert, wie ein teurer Ausdruck es taete
        return echt(*a, **k)
    setattr(MP, name, huelle)


for _n in gerufen:
    _langsam(_n)


async def _modell(auftrag, system):
    return "Text"


async def _inj(*_a, **_k):
    return None


MP._modell = _modell
MP._injektion_sichtbar = _inj
mail_accounts.stil_fuer = lambda u, s: {"id": "", "name": "", "text": "", "quelle": "", "hinweis": ""}


async def _messen(coro):
    luecke = 0.0
    fertig = False

    async def ticker():
        nonlocal luecke
        t = time.monotonic()
        while not fertig:
            await asyncio.sleep(0.02)
            jetzt = time.monotonic()
            luecke = max(luecke, jetzt - t)
            t = jetzt
    tk = asyncio.create_task(ticker())
    await asyncio.sleep(0.05)
    try:
        await coro
    finally:
        fertig = True
        await tk
    return luecke


async def _alle():
    erg = {}
    erg["entwurf"] = await _messen(MP.entwurf("u", {"modus": "umformulieren", "auswahl": "a\n===== x",
                                                   "zitat": "b"}))
    erg["auswerten"] = await _messen(MP.auswerten(
        "u", [MailNachricht(id=str(i), von="a@b.example", betreff="b", text="t")
              for i in range(MP.JE_AUFRUF + 1)], "ueberblick"))
    return erg


try:
    _erg = asyncio.run(_alle())
except Exception as e:  # noqa: BLE001
    abbruch("Schleifenmessung nicht lauffaehig: %s" % e)
if not (gerufen["entwurf_auftrag"] and gerufen["auswertung_auftrag"] and gerufen["_nachrichten_block"] >= 2):
    abbruch("die langsamen Attrappen wurden nicht gerufen (%s) – Messung waere trivial" % gerufen)
pruefe(True, "Positivkontrolle: Auftragsbau beider Wege lief ueber die Attrappen (%s)" % gerufen)
for weg, luecke in _erg.items():
    pruefe(luecke < LANGSAM / 2, "%s: Schleife stand hoechstens %.2f s (Auftragsbau %.1f s)"
           % (weg, luecke, LANGSAM), "Auftragsbau blockiert die Ereignisschleife")

print("\nERGEBNIS: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
