#!/usr/bin/env python3
"""Waechter fuer AI Mouse (backend/ai_mouse.py + der Bild-Weg in agent.py).

GEMESSEN WIRD DIE EIGENSCHAFT, NICHT DAS VORKOMMEN. Die echten Funktionen
laufen; wo ein Modell oder ein Agent noetig waere, steht eine Attrappe, die
AUFZEICHNET, was sie bekommen haette – nur so laesst sich belegen, dass
``_role_tools`` gesetzt war und ``tools=[]`` wirklich leer ankam.

Laeuft ohne fastapi und ohne google-genai: die Provider-Typen werden gestellt.
"""
import ast
import base64
import copy
import re
import struct
import sys
import types as _pytypes
import zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import quell_ausschnitt  # noqa: E402  (linear statt ast.get_source_segment)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ok = fail = 0


def check(beschreibung, bedingung):
    """ACHTUNG Argumentreihenfolge: (Text, Bedingung).

    Vertauscht waere jede nicht-leere Zeichenkette wahr und der Lauf meldete
    lauter OK, ohne etwas geprueft zu haben – im Projekt am 2026-08-28 mit 57
    Aufrufen passiert. Deshalb bricht die Funktion bei vertauschten Argumenten
    hart ab.
    """
    global ok, fail
    if not isinstance(beschreibung, str) or isinstance(bedingung, str):
        print("ABBRUCH: check() mit vertauschten Argumenten aufgerufen: %r" % (beschreibung,))
        sys.exit(2)
    if bedingung:
        ok += 1
        print("  OK   %s" % beschreibung)
    else:
        fail += 1
        print("  FAIL %s" % beschreibung)


def sicher(fn, *a, **kw):
    """Ruft auf und gibt bei einem Wurf den Fehler zurueck statt abzubrechen.

    Ohne das bricht eine Gegenprobe mitten im Lauf ab – kein FAIL, keine
    Bilanzzeile, und von "nicht gelaufen" nicht zu unterscheiden (Register).
    """
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        return e


# ── google.genai stellen, falls nicht vorhanden ─────────────────────────────
# `ai_mouse` importiert `types` erst IN `analysieren`, der Modul-Import geht
# also ohnehin. Fuer den Lauf brauchen wir aber Part/Content.
try:
    from google.genai import types as gtypes  # noqa: F401
    GENAI_ECHT = True
except Exception:  # noqa: BLE001
    GENAI_ECHT = False

    class _Part:
        def __init__(self, text=None, data=None, mime_type=None):
            self.text = text
            self.inline_data = None
            if data is not None:
                self.inline_data = _pytypes.SimpleNamespace(
                    data=data, mime_type=mime_type)

        @staticmethod
        def from_text(text=""):
            return _Part(text=text)

        @staticmethod
        def from_bytes(data=b"", mime_type=""):
            return _Part(data=data, mime_type=mime_type)

    class _Content:
        def __init__(self, role="user", parts=None):
            self.role = role
            self.parts = parts or []

    _mod = _pytypes.ModuleType("google.genai.types")
    _mod.Part, _mod.Content = _Part, _Content
    _genai = _pytypes.ModuleType("google.genai")
    _genai.types = _mod
    _google = sys.modules.get("google") or _pytypes.ModuleType("google")
    _google.genai = _genai
    sys.modules["google"] = _google
    sys.modules["google.genai"] = _genai
    sys.modules["google.genai.types"] = _mod

from backend import ai_mouse as am  # noqa: E402

# ⚠ `paket_bauen` SCHREIBT Vorgaben.cs im Arbeitsbaum (die Hauswerte gehen ja in
# die Anwendung). Genau so sind am 2026-09-09 die Testplatzhalter "M" und
# "https://h" ins Repo gelangt – und weil der automatische Bau sie damals nicht
# ueberschrieb, trug die ausgelieferte EXE sie.
#
# Die Wiederherstellung haengt an `atexit` und nicht an einer Stelle mitten im
# Lauf: ein zweiter Aufruf weiter unten lief sonst DANACH und verbog sie erneut
# (genau so passiert). So ist auch ein kuenftig ergaenzter Aufruf gedeckt – und
# ein Abbruch ebenfalls.
_VORG = ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration" / "Vorgaben.cs"
_VORG_SICHERUNG = _VORG.read_text(encoding="utf-8") if _VORG.is_file() else None


def _vorgaben_heimholen():
    if _VORG_SICHERUNG is None:
        # ⚠ VORHER GAB ES KEINE DATEI (frischer Klon, sie ist gitignored): dann
        # hat erst dieser Lauf sie geschrieben – mit Testwerten ("https://h").
        # Bis 2026-10-12 blieb sie liegen und galt beim naechsten Lauf als
        # "Stand im Repo" (Rest vom 2026-10-04). Also wieder entfernen.
        try:
            if _VORG.is_file():
                _VORG.unlink()
                print("  (von diesem Lauf erzeugte Vorgaben.cs entfernt)")
        except Exception as e:  # noqa: BLE001
            print("  ⚠ Vorgaben.cs NICHT entfernt: %s" % e)
        return
    try:
        if _VORG.read_text(encoding="utf-8") != _VORG_SICHERUNG:
            _VORG.write_text(_VORG_SICHERUNG, encoding="utf-8")
            print("  (Vorgaben.cs im Arbeitsbaum wiederhergestellt)")
    except Exception as e:  # noqa: BLE001
        print("  ⚠ Vorgaben.cs NICHT wiederhergestellt: %s" % e)


import atexit  # noqa: E402

atexit.register(_vorgaben_heimholen)

print("\n=== 1. Bildpruefung (fail-closed) ===")


def png_bytes(w=8, h=8):
    """Ein WIRKLICH dekodierbares PNG. Erfundene Bytes belegen nichts."""
    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80\x40\x20" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PNG = png_bytes()
URI = "data:image/png;base64," + base64.b64encode(PNG).decode()

r = sicher(am.bild_pruefen, URI)
check("Data-URI wird angenommen und als PNG erkannt",
      isinstance(r, tuple) and r[0] == PNG and r[1] == "image/png")
r = sicher(am.bild_pruefen, base64.b64encode(PNG).decode())
check("nacktes base64 wird angenommen", isinstance(r, tuple) and r[0] == PNG)

# DIE BYTES ENTSCHEIDEN, NICHT DIE TYPANGABE.
r = sicher(am.bild_pruefen, "data:image/jpeg;base64," + base64.b64encode(PNG).decode())
check("falsche Typangabe wird an den Bytes korrigiert",
      isinstance(r, tuple) and r[1] == "image/png")
r = sicher(am.bild_pruefen, "data:image/png;base64,"
           + base64.b64encode(b"PK\x03\x04kein bild").decode())
check("ZIP unter PNG-Kopf wird abgewiesen", isinstance(r, am.MausFehler))

r = sicher(am.bild_pruefen, "data:image/gif;base64," + base64.b64encode(PNG).decode())
check("Format ausserhalb der Whitelist wird abgewiesen", isinstance(r, am.MausFehler))
r = sicher(am.bild_pruefen, "")
check("leeres Bild wird abgewiesen", isinstance(r, am.MausFehler))
r = sicher(am.bild_pruefen, "data:image/png;base64,%%%")
check("kaputtes base64 wird abgewiesen", isinstance(r, am.MausFehler))

# Der Deckel greift auf den DEKODIERTEN Bytes.
gross = b"\x89PNG\r\n\x1a\n" + b"x" * (am.MAX_BILD_BYTES + 10)
r = sicher(am.bild_pruefen, "data:image/png;base64," + base64.b64encode(gross).decode())
check("Bild ueber dem Deckel wird abgewiesen", isinstance(r, am.MausFehler))
check("die Meldung zum Deckel nennt die erlaubte Groesse",
      isinstance(r, am.MausFehler) and "MB" in str(r))

r = sicher(am.frage_pruefen, "   ")
check("leere Frage wird abgewiesen", isinstance(r, am.MausFehler))
check("Frage wird auf MAX_FRAGE gekuerzt",
      len(am.frage_pruefen("a" * (am.MAX_FRAGE + 500))) == am.MAX_FRAGE)

print("\n=== 2. Bereiche: Vorgabe leer, Whitelist, Laufzeit-Pruefung ===")

# ⚠ NAMENS-GUARD, UND ER MUSS VOR DIE ERSTE VERWENDUNG. Gegen einen aelteren
# Stand gibt es die Namen von 1.0.8 nicht – ein nackter AttributeError beendet
# den Lauf dann OHNE Bilanzzeile, und "konnte nicht laufen" waere von
# "bestanden" nicht zu unterscheiden. Die Gegenprobe "KOMPLETTER ALTSTAND" hat
# das gezeigt; ein Guard erst in Abschnitt 32 kam 200 Zeilen zu spaet.
_fehlt = [n for n in ("BILD_WERKZEUG", "bild_werkzeug_da", "bild_aus_lauf",
                      "ausschnitt_ablegen") if not hasattr(am, n)]
if _fehlt:
    check("ai_mouse traegt die Namen von 1.0.8 (fehlt: %s)" % ", ".join(_fehlt), False)
    print("\n%d OK, %d FAIL" % (ok, fail))
    sys.exit(1)

_cfg = {}
am.skill_config = lambda: _cfg  # noqa: E731

_cfg.clear()
check("VORGABE: ohne Konfiguration gibt es KEINE Bereiche",
      am.freigegebene_bereiche() == [])
# ⚠ DIE ZUSAGE HAT SICH AM 2026-09-15 GEAENDERT und steht hier deshalb neu:
# bis dahin war die Menge ohne Bereiche LEER. Seit dem Bildwerkzeug kommt
# `BILD_WERKZEUG` ohne Freigabe dazu (Vorgabe des Betreibers). Was NICHT
# verhandelbar ist und weiter geprueft wird: es ist IMMER eine Menge, nie
# `None` – `None` hiesse in `agent._role_tools` "keine Beschraenkung".
check("ohne Bereiche ist die Werkzeugmenge nie None, sondern eine MENGE",
      isinstance(am.werkzeuge_fuer([]), set))
check("ohne Bereiche enthaelt sie GENAU das Bildwerkzeug",
      am.werkzeuge_fuer([]) == {am.BILD_WERKZEUG})
# Fuer eine ANZEIGE ("was hat der Administrator freigeschaltet") ist das
# Bildwerkzeug keine Freigabe – dort bleibt die Menge leer.
check("mit_bild=False liefert weiterhin die reine Freigabe-Menge",
      am.werkzeuge_fuer([], mit_bild=False) == set())

_cfg["bereiche"] = "wissen"
check("freigeschalteter Bereich wird erkannt",
      am.freigegebene_bereiche() == ["wissen"])
check("Werkzeuge kommen aus BEREICHE",
      am.werkzeuge_fuer(["wissen"], mit_bild=False) == {"knowledge_search"})
check("…und das Bildwerkzeug kommt dazu, ohne einen Bereich zu brauchen",
      am.werkzeuge_fuer(["wissen"]) == {"knowledge_search", am.BILD_WERKZEUG})
# FAIL-CLOSED: laesst sich das Werkzeug nicht laden, wird es NICHT angeboten –
# sonst endet der Lauf in "Tool nicht gefunden" und hat dafuer den teureren
# Agentenweg genommen.
_echt_bwd = am.bild_werkzeug_da
am.bild_werkzeug_da = lambda: False
check("nicht ladbares Bildwerkzeug wird NICHT angeboten",
      am.werkzeuge_fuer([]) == set())
am.bild_werkzeug_da = _echt_bwd

_cfg["bereiche"] = "wissen,fach"
check("Reihenfolge ist stabil nach BEREICHE, nicht nach Eingabe",
      am.freigegebene_bereiche() == ["wissen", "fach"])
_cfg["bereiche"] = "fach,wissen"
check("auch bei umgekehrter Eingabe stabil",
      am.freigegebene_bereiche() == ["wissen", "fach"])

_cfg["bereiche"] = "wissen,erfunden"
check("unbekannter Bereich wird verworfen, nicht geraten",
      am.freigegebene_bereiche() == ["wissen"])
check("werkzeuge_fuer ignoriert unbekannte Bereiche",
      am.werkzeuge_fuer(["erfunden"], mit_bild=False) == set())

# NUR LESENDE WERKZEUGE – die tragende Zusage des Moduls.
alle = am.werkzeuge_fuer(list(am.BEREICHE))
verboten = [t for t in alle if any(w in t for w in
            ("create", "add", "update", "delete", "write", "send", "upload"))]
check("kein einziges schreibendes Werkzeug in den Bereichen", not verboten)

print("\n=== 3. analysieren(): der Weg haengt an der leeren MENGE ===")

_spur = {}


class _Resp:
    def __init__(self, text):
        self.parts = [_pytypes.SimpleNamespace(text=text)]


class _Provider:
    async def generate_response(self, **kw):
        _spur["direkt"] = kw
        return _Resp("ANTWORT-DIREKT")


_llm_stub = _pytypes.ModuleType("backend.llm")
_llm_stub.provider_fuer_lauf = lambda **kw: (_Provider(), "modell-x")
_llm_stub.scrub_secrets = lambda s: s
sys.modules["backend.llm"] = _llm_stub


async def _agent_stub(sysp, auftrag, bild_parts, werkzeuge, user):
    _spur["agent"] = {"sysp": sysp, "auftrag": auftrag,
                      "bilder": bild_parts, "werkzeuge": werkzeuge, "user": user}
    # DREI Rueckgabewerte seit 1.0.8: der dritte ist die Liste der im Lauf
    # ERZEUGTEN Bilder (`agent.last_task_images`).
    # ⚠ NICHT ueber `_spur` stellen – `lauf()` leert die Spur vor jedem Aufruf,
    # der Wert waere also beim Lauf schon wieder weg (im ersten Anlauf genau so
    # passiert: der Testfall war gruen-aus-dem-falschen-Grund nicht einmal,
    # sondern schlicht rot).
    return ((am.ergebnis_marke(sysp.split("[[ERGEBNIS ")[1].split("]]")[0])
             + " ANTWORT-AGENT" if "[[ERGEBNIS " in sysp else "ANTWORT-AGENT"),
            "modell-a", list(_erzeugte_bilder))


# Was der Lauf an Bildern erzeugt hat. Ueberlebt `_spur.clear()`.
_erzeugte_bilder: list = []

am._agent_lauf = _agent_stub

# ⚠ DIE ARBEITSKOPIE WIRD GESTELLT. Die echte Funktion schreibt nach
# `lauf_tmp.anhang_ziel()` – ein Testlauf darf dort keine Dateien hinterlassen.
# Sie wird in Abschnitt 3b getrennt und in einem Sandkasten AUSGEFUEHRT.
_echt_ablegen = am.ausschnitt_ablegen


def _ablegen_stub(daten, mime, user):
    _spur["ablage"] = {"bytes": len(daten), "mime": mime, "user": user}
    return _spur.get("pfad", "/tmp/jarvis-anhaenge/xx/anhang_abc_ausschnitt.png")

am.ausschnitt_ablegen = _ablegen_stub


def lauf(**kw):
    import asyncio
    am._reset_fuer_tests()
    _spur.clear()
    return sicher(asyncio.run, am.analysieren(
        bild_roh=kw.get("bild", URI), frage_roh=kw.get("frage", "Was ist das?"),
        user=kw.get("user", "tester"), lang=kw.get("lang", "de")))


# ── Lage A: KEIN Bildwerkzeug, keine Bereiche → der direkte Weg ────────────
# ⚠ DIESE LAGE MUSS GESTELLT WERDEN, seit das Bildwerkzeug ohne Freigabe
# dazukommt. Sie ist kein Kunstgriff: genau so laeuft es auf einem Server, auf
# dem `bild_text_ersetzen` nicht ladbar ist – und der `tools=[]`-Zweig ist
# deshalb KEIN toter Code.
am.bild_werkzeug_da = lambda: False
_cfg.clear()
r = lauf()
check("OHNE Bildwerkzeug und ohne Bereiche laeuft der direkte Weg",
      isinstance(r, dict) and "direkt" in _spur and "agent" not in _spur)
check("…tools ist dann eine LEERE Liste",
      _spur.get("direkt", {}).get("tools") == [])
check("…und es wird gar keine Arbeitskopie angelegt",
      "ablage" not in _spur)
check("REGELFALL: die Antwort kommt beim Aufrufer an",
      isinstance(r, dict) and r.get("text") == "ANTWORT-DIREKT")
check("REGELFALL: bereiche im Ergebnis ist leer",
      isinstance(r, dict) and r.get("bereiche") == [])
check("REGELFALL: das Feld bild ist leer, wenn keines erzeugt wurde",
      isinstance(r, dict) and r.get("bild") == "")

# Das Bild MUSS im Aufruf stecken – sonst antwortet das Modell auf nichts.
_teile = _spur.get("direkt", {}).get("contents", [{}])[0]
_parts = getattr(_teile, "parts", [])
check("REGELFALL: ein inline_data-Part mit den Bildbytes geht mit",
      any(getattr(p, "inline_data", None) is not None
          and p.inline_data.data == PNG for p in _parts))
# Die Reihenfolge in DIESER Liste; auf der Leitung dreht llm.py sie um
# (gemessen 2026-09-09) - das ist Bestandsverhalten und nicht Sache dieses Moduls.
check("REGELFALL: das Bild steht in der Part-Liste vor dem Text",
      _parts and getattr(_parts[0], "inline_data", None) is not None)
check("REGELFALL: die Frage des Benutzers steht im Auftragstext",
      any("Was ist das?" in (getattr(p, "text", "") or "") for p in _parts))

# ── Lage B: Bildwerkzeug da → Agentenweg, OHNE dass etwas freigegeben ist ──
am.bild_werkzeug_da = _echt_bwd
_cfg.clear()
r = lauf()
check("MIT Bildwerkzeug laeuft der Agentenweg auch OHNE Bereich",
      "agent" in _spur and "direkt" not in _spur)
check("…und die Whitelist ist GENAU das Bildwerkzeug",
      _spur.get("agent", {}).get("werkzeuge") == {am.BILD_WERKZEUG})
check("…die Arbeitskopie wird angelegt, mit den echten Bildbytes",
      _spur.get("ablage", {}).get("bytes") == len(PNG))
check("…der Prompt nennt den Pfad der Arbeitskopie",
      "anhang_abc_ausschnitt.png" in _spur.get("agent", {}).get("sysp", ""))
check("…und das Werkzeug beim Namen",
      am.BILD_WERKZEUG in _spur.get("agent", {}).get("sysp", ""))
check("…die Ergebnis-Marke ist dabei (sonst kommt der Zwischenstand mit)",
      "[[ERGEBNIS " in _spur.get("agent", {}).get("sysp", ""))
check("…bereiche im Ergebnis bleibt LEER – das Bildwerkzeug ist keine Freigabe",
      isinstance(r, dict) and r.get("bereiche") == [])

# ⚠ OHNE ARBEITSKOPIE FLIEGT DAS WERKZEUG RAUS. Es verlangt einen Pfad; es
# ohne anzubieten kostet einen Schritt und endet in "Datei existiert nicht".
_spur_pfad = _spur.get("pfad")
_cfg.clear()
r = sicher(lambda: None)  # Platzhalter, damit die Spur sauber startet


def lauf_ohne_ablage(**kw):
    import asyncio
    am._reset_fuer_tests()
    _spur.clear()
    _spur["pfad"] = ""          # Ablage scheitert
    return sicher(asyncio.run, am.analysieren(
        bild_roh=URI, frage_roh="Was ist das?", user="tester", lang="de"))


r = lauf_ohne_ablage()
check("Ablage gescheitert: das Bildwerkzeug wird NICHT angeboten",
      "direkt" in _spur and "agent" not in _spur)
check("…und der Prompt nennt es dann mit keinem Wort",
      am.BILD_WERKZEUG not in str(_spur.get("direkt", {}).get("system_prompt", "")))

_cfg["bereiche"] = "wissen"
r = lauf()
check("MIT Bereich: der Agentenweg laeuft", "agent" in _spur and "direkt" not in _spur)
check("MIT Bereich: die Werkzeug-Whitelist ist der Bereich PLUS das Bildwerkzeug",
      _spur.get("agent", {}).get("werkzeuge")
      == {"knowledge_search", am.BILD_WERKZEUG})
check("MIT Bereich: die Whitelist ist eine MENGE, nie None",
      isinstance(_spur.get("agent", {}).get("werkzeuge"), set))
check("MIT Bereich: das Bild geht als eigener Part an den Agenten",
      len(_spur.get("agent", {}).get("bilder") or []) == 1)
check("MIT Bereich: bereiche im Ergebnis benennt, was der Lauf durfte",
      isinstance(r, dict) and r.get("bereiche") == ["wissen"])

# ⚠ DIE FREIGABE WIRKT ZUR LAUFZEIT: Bereich zurueckgenommen -> sofort weg.
# Der Agentenweg bleibt (das Bildwerkzeug haengt an keiner Freigabe) – aber das
# Werkzeug des Bereichs ist sofort draussen, und DAS ist die Zusage.
_cfg["bereiche"] = ""
r = lauf()
check("Freigabe zurueckgenommen: das Bereichs-Werkzeug ist sofort weg",
      _spur.get("agent", {}).get("werkzeuge") == {am.BILD_WERKZEUG})
check("…und bereiche im Ergebnis ist wieder leer",
      isinstance(r, dict) and r.get("bereiche") == [])

print("\n=== 3a. Das erzeugte Bild kommt als eigenes Feld zurueck ===")

# ⚠ DIE ADRESSE KOMMT AUS DER BILDERLISTE DES LAUFS, NICHT AUS DEM TEXT.
# Eine vom Modell genannte Adresse kann erfunden sein – genau daran ist der
# Chat am 2026-09-15 gescheitert (`steps=0`, Datei gab es nie).
_URL = "/api/generated/" + "a" * 32 + ".png"
_cfg.clear()
_erzeugte_bilder[:] = [{"url": _URL, "path": "/x/y.png"}]
r = lauf()
check("erzeugtes Bild: die Adresse steht im Feld `bild`",
      isinstance(r, dict) and r.get("bild") == _URL)
check("…und der Anzeigetext traegt die Markdown-Referenz NICHT",
      isinstance(r, dict) and "/api/generated/" not in r.get("text", ""))
_erzeugte_bilder.clear()
r = lauf()
check("ohne erzeugtes Bild bleibt das Feld leer",
      isinstance(r, dict) and r.get("bild") == "")

print("\n=== 4. Kein Weg an der Entscheidung des Administrators vorbei ===")

src = (ROOT / "backend" / "ai_mouse.py").read_text(encoding="utf-8")
baum = ast.parse(src)
fn_analyse = next(n for n in ast.walk(baum)
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == "analysieren")
args = [a.arg for a in fn_analyse.args.args]
check("analysieren() nimmt KEINE Bereiche/Werkzeuge aus dem Aufruf entgegen",
      not any(a in args for a in ("bereiche", "werkzeuge", "tools", "system_prompt")))
check("die Bereiche kommen im Rumpf aus freigegebene_bereiche()",
      any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "freigegebene_bereiche"
          for n in ast.walk(fn_analyse)))

print("\n=== 4b. Freigabe speichern schaltet den Skill NICHT ein ===")

# ⚠ ECHTER FUND vom 2026-09-09, auf DEV gemessen: `update_skill_config` setzt
# `enabled = True`, wenn der Skill dem System noch unbekannt ist
# (skills/manager.py: `if "enabled" not in state`). Das Speichern der FREIGABE
# hat den Bereich damit von selbst aktiviert. Eine Freigabe zu setzen ist nicht
# dasselbe wie einen Bereich einzuschalten – deshalb ist das hier eine Regel.
haupt = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
mbaum = ast.parse(haupt)
fn_save = next((n for n in ast.walk(mbaum)
                if isinstance(n, ast.AsyncFunctionDef)
                and n.name == "ai_mouse_areas_speichern"), None)
check("der Speichern-Endpunkt existiert", fn_save is not None)
if fn_save is not None:
    roh_save = quell_ausschnitt.segment(haupt, fn_save) or ""
    # Kommentare raus - sonst liest der Waechter seine eigene Begruendung
    # (dreizehnter Fall dieser Klasse im Projekt).
    ohne_k = "\n".join(z.split("#")[0] for z in roh_save.splitlines())
    check("der Zustand wird VOR dem Schreiben gelesen",
          "get_skill_states()" in ohne_k)
    check("ein unbekannter Skill wird nicht eingeschaltet",
          "save_skill_state" in ohne_k and "enabled" in ohne_k)
    # Die Reihenfolge zaehlt: erst lesen, dann schreiben, dann korrigieren.
    i_lesen = ohne_k.find("get_skill_states()")
    i_update = ohne_k.find("update_skill_config")
    check("gelesen wird VOR dem Update (sonst ist der Vorzustand schon weg)",
          0 <= i_lesen < i_update)
    check("nur das Freigabe-Feld geht hinaus (Teilmenge, kein Formularstand)",
          "FREIGABE_FELD" in ohne_k)

print("\n=== 5. Actor ist hart unprivilegiert ===")

_st = _pytypes.ModuleType("backend.short_tracks_runner")
_st._rechte = lambda u: (True, True, True)
sys.modules["backend.short_tracks_runner"] = _st
a = am._actor("chef")
check("privileged ist False", a.get("privileged") is False)
check("der Benutzer wird durchgereicht", a.get("user") == "chef")
check("Internet/SAP/VEMAS kommen vom Benutzer",
      a.get("internet") and a.get("sap") and a.get("vemas"))
src_actor = quell_ausschnitt.segment(src, next(
    n for n in ast.walk(baum) if isinstance(n, ast.FunctionDef) and n.name == "_actor"))
check("privileged steht als Literal False im Code (nicht konfigurierbar)",
      '"privileged": False' in src_actor)

print("\n=== 6. agent.py: ohne _role_bilder BYTE-GLEICH ===")

# Die Methode wird per ast geschnitten und WIRKLICH ausgefuehrt – agent.py
# laesst sich hier nicht importieren (fastapi & Co.).
asrc = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
abaum = ast.parse(asrc)
mnode = next((n for n in ast.walk(abaum)
              if isinstance(n, ast.FunctionDef) and n.name == "_headless_user_parts"), None)
check("_headless_user_parts existiert", mnode is not None)

if mnode is not None:
    from google.genai import types as gt
    ns = {"types": gt}
    exec(quell_ausschnitt.segment(asrc, mnode).replace("    def ", "def ", 1)
         .replace("\n    ", "\n"), ns)
    f = ns["_headless_user_parts"]

    class _A:
        pass
    a0 = _A()
    p0 = f(a0, "hallo")
    check("ohne _role_bilder: genau EIN Text-Part (byte-gleich zum Vorzustand)",
          len(p0) == 1 and getattr(p0[0], "text", None) == "hallo")
    a0._role_bilder = []
    check("mit LEERER Bildliste ebenfalls unveraendert", len(f(a0, "x")) == 1)
    bild = gt.Part.from_bytes(data=PNG, mime_type="image/png")
    a0._role_bilder = [bild]
    p1 = f(a0, "hallo")
    check("mit _role_bilder: Bild + Text", len(p1) == 2)
    check("das Bild steht in der Part-Liste vorne",
          getattr(p1[0], "inline_data", None) is not None
          and getattr(p1[1], "text", None) == "hallo")

# REGEL: in _run_headless darf der Benutzer-Content nicht mehr von Hand
# gebaut werden - sonst faellt eine kuenftige Stelle still aus dem Bild-Weg.
fn_head = next((n for n in ast.walk(abaum)
                if isinstance(n, ast.AsyncFunctionDef) and n.name == "_run_headless"), None)
check("_run_headless gefunden", fn_head is not None)
if fn_head is not None:
    roh_head = quell_ausschnitt.segment(asrc, fn_head) or ""
    check("_run_headless benutzt _headless_user_parts",
          "_headless_user_parts" in roh_head)
    # Genau EINE Ausnahme bleibt: der Auto-Learning-Aufruf (Faktenextraktion,
    # dort waere ein Bild reiner Token-Aufwand). Mehr duerfen es nicht werden.
    check("hoechstens EINE handgebaute Text-Stelle uebrig (Auto-Learning)",
          roh_head.count("parts=[types.Part.from_text(text=task_text)]") <= 1)

print("\n=== 7. Drift-Schranke: _FACH_LESEND steht in vier Modulen ===")


def fach_liste(pfad, name):
    """Holt die Fach-Werkzeugliste aus einem Modul, ohne es zu importieren."""
    try:
        q = (ROOT / pfad).read_text(encoding="utf-8")
        b = ast.parse(q)
    except Exception:  # noqa: BLE001
        return None
    for n in ast.walk(b):
        # ⚠ BEIDE Zuweisungsformen: `X = {...}` ist ein Assign,
        # `X: dict[str, dict] = {...}` ein AnnAssign. Die erste Fassung kannte
        # nur Assign und meldete deshalb zwei Module als "nicht lesbar" –
        # ein Fehler des Waechters, nicht der Daten.
        if isinstance(n, ast.Assign):
            ziele = [getattr(t, "id", "") for t in n.targets]
        elif isinstance(n, ast.AnnAssign):
            ziele = [getattr(n.target, "id", "")]
        else:
            continue
        if n.value is None:
            continue
        if name not in ziele:
            continue
        # Einfache Liste (`_FACH_LESEND = [...]`).
        if isinstance(n.value, (ast.List, ast.Tuple)):
            try:
                return set(ast.literal_eval(n.value))
            except Exception:  # noqa: BLE001
                return None
        # ⚠ BEREICHE als dict: NICHT das ganze dict auswerten. Es enthaelt an
        # anderer Stelle einen Aufruf (`list(...)`), und `literal_eval`
        # scheitert dann am GANZEN Knoten – die zweite Fassung dieses Lesers
        # meldete deshalb "nicht lesbar", obwohl die Listen identisch waren.
        # Also gezielt zu BEREICHE["fach"]["tools"] navigieren.
        if isinstance(n.value, ast.Dict):
            for k, v in zip(n.value.keys, n.value.values):
                if getattr(k, "value", None) != "fach" or not isinstance(v, ast.Dict):
                    continue
                for k2, v2 in zip(v.keys, v.values):
                    if getattr(k2, "value", None) == "tools":
                        try:
                            return set(ast.literal_eval(v2))
                        except Exception:  # noqa: BLE001
                            return None
        return None
    return None


meins = set(am._FACH_LESEND)
check("die eigene Liste ist nicht leer (Positivkontrolle)", len(meins) > 5)
for pfad, name in (("backend/jira_assist.py", "_FACH_LESEND"),
                   ("backend/mail_rules.py", "BEREICHE"),
                   ("backend/short_tracks.py", "BEREICHE")):
    andere = fach_liste(pfad, name)
    if andere is None:
        check("%s: Fach-Liste lesbar" % pfad, False)
    else:
        check("%s traegt dieselbe Fach-Werkzeugliste" % pfad, andere == meins)

print("\n=== 8. Paket: Branding und die ehrliche Grenze ===")

# ⚠ ES GIBT KEINE settings.json UND KEINE prompts.json MEHR (Vorgabe des
# Betreibers, 2026-09-09). Die Hauswerte gehen in den BAU (Vorgaben.cs), die
# Fragen auf den Server, die Benutzereinstellungen in die Registry.
cs = am.vorgaben_cs("https://host.example/", "Contoso DP", "#B80F2E")
check("die Serveradresse steht im erzeugten Quelltext",
      'Endpoint = "https://host.example"' in cs)
check("der abschliessende Schraegstrich faellt weg",
      'https://host.example/"' not in cs)
check("die Marke steht darin", 'Marke = "Contoso DP"' in cs)
check("der Akzent steht darin", '#B80F2E' in cs)
check("KEIN Kennwort und KEIN Token", "kennwort" not in cs.lower() and "token" not in cs.lower())
cs2 = am.vorgaben_cs("x", "M", "rot")
check("unbrauchbare Farbe wird verworfen, nicht durchgereicht",
      am.AKZENT_STANDARD in cs2 and "rot" not in cs2)

# ⚠ DER WERT GEHT IN QUELLTEXT, der uebersetzt wird. Ein Anfuehrungszeichen im
# Firmennamen wuerde die Datei zerlegen – oder waere eine Einschleusung in den
# Bau. Deshalb wird escaped, nicht gehofft.
boes = am.vorgaben_cs("h", 'A" ; class X { static void Y() {} } //', "#000000")
check("Anfuehrungszeichen im Namen werden escaped", '\\"' in boes)
check("der Quelltext bleibt eine einzige Klasse",
      boes.count("internal static class") == 1)
zeilen = am.vorgaben_cs("h", "A\nB", "#000000")
check("ein Zeilenumbruch sprengt die Datei nicht",
      zeilen.count("public const string Marke") == 1)

check("es gibt keine settings.json mehr", not hasattr(am, "settings_gebrandet"))
check("es gibt keine prompts.json mehr", not hasattr(am, "_prompts_vorgabe"))

# Das Paket enthaelt NUR die Anwendung und die Kurzanleitung.
#
# ⚠ `_exe_bereit` IST HIER EINE ATTRAPPE: es schreibt sonst Vorgaben.cs im
# Arbeitsbaum und stoesst einen Bau an – so sind am 2026-09-09 die Testplatz-
# halter "M" und "https://h" ins Repo gelangt. Gefragt ist nur, was INS ZIP kommt.
# Und die Pruefung laeuft damit IMMER: bis 2026-12-22 entfiel sie ohne gebaute
# EXE, und die Gegenprobe "Kurzanleitung wieder im ZIP" biss dort nicht.
import io as _io, tempfile as _tfz, zipfile as _z  # noqa: E401
_bereit_echt = am._exe_bereit
with _tfz.TemporaryDirectory() as _dz:
    _exe_z = Path(_dz) / "AiMouse.exe"
    _exe_z.write_bytes(b"MZ Attrappe")
    am._exe_bereit = lambda *a, **k: _exe_z
    try:
        name, daten = am.paket_bauen("", "Testhaus", "")
    finally:
        am._exe_bereit = _bereit_echt
    innen = sorted(x.filename for x in _z.ZipFile(_io.BytesIO(daten)).infolist())
    # ⚠ GENAU EINE DATEI (Vorgabe 2026-09-11): die Kurzanleitung ist raus,
    # derselbe Inhalt steht in der Kachel. Geprueft wird auf GLEICHHEIT, nicht
    # auf "enthaelt die EXE" – sonst faellt eine kuenftig wieder ergaenzte
    # Beilage nicht auf, und genau darum geht es hier.
    check("im Paket liegt NUR die EXE", innen == ["AiMouse.exe"])
    check("keine Konfigurationsdatei im Paket",
          not any(x.endswith(".json") for x in innen))
    check("keine Kurzanleitung im Paket",
          not any("LIESMICH" in x.upper() or "README" in x.upper() for x in innen))


# ⚠ HIER, NICHT SPAETER: ab der naechsten Zeile ist `paket_vorhanden` ein Stub.
# Die Sicherung stand bis 2026-09-14 rund 35 Zeilen weiter unten – sie sicherte
# damit den STUB, und jeder, der sich auf `_ECHT_PAKET_VORHANDEN` verliess,
# bekam `lambda: False`. Der Name log, und ein Abschnitt, der die echte Funktion
# brauchte, mass eine Attrappe.
_ECHT_PAKET_VORHANDEN = am.paket_vorhanden

am.paket_vorhanden = lambda: False
r = sicher(am.paket_bauen, "https://h", "M", "#000000")
check("ohne hinterlegte EXE: Fehler statt kaputtem ZIP", isinstance(r, am.MausFehler))
# ⚠ DIE MELDUNG DARF KEINE HANDARBEIT FORDERN. Eine Aufforderung, ein Skript
# im Terminal auszufuehren, setzt voraus, dass ein Administrator sie zufaellig
# liest – am 2026-09-04 fuer den OneNote-Import ausdruecklich als inakzeptabel
# zurueckgewiesen, am 2026-09-09 hier erneut. Der Server baut selbst.
txt = str(r) if isinstance(r, am.MausFehler) else ""
check("die Meldung sagt, dass automatisch gebaut wird",
      "automatisch" in txt.lower())
check("die Meldung fordert KEINE Handarbeit (kein Skriptaufruf)",
      "ai_mouse_build.sh" not in txt and "bash " not in txt)

print("\n=== 8b. Die Automatik: idempotent und fail-safe ===")

check("Vorgabe: die Automatik ist AN", am.automatik_an())
import os as _os
_os.environ["JARVIS_AIMOUSE_AUTO"] = "0"
check("JARVIS_AIMOUSE_AUTO=0 schaltet sie ab", not am.automatik_an())
check("abgeschaltet wird nichts angestossen",
      am.einrichtung_anstossen("test").startswith("Automatik abgeschaltet"))
_os.environ.pop("JARVIS_AIMOUSE_AUTO", None)

# Liegt eine AKTUELLE Anwendung bereits, passiert NICHTS – auch das ist eine
# Zusage: sonst baute jeder Abruf neu.
#
# ⚠ HIER STAND NUR `paket_vorhanden = True`. Seit dem 2026-09-10 genuegt das
# nicht mehr: eine vorhandene, aber VERALTETE Anwendung ist sehr wohl ein
# Grund zu bauen (gemeldet von ECHT). Der Stub muss die neue Zusage abbilden,
# sonst prueft er eine, die es nicht mehr gibt – und meldet einen Fehler, den
# es nicht gibt.
# ⚠ DIE ECHTEN FUNKTIONEN SICHERN, BEVOR sie ersetzt werden: Abschnitt 18
#   fuehrt `bau_noetig` WIRKLICH aus – ohne diese Sicherung riefe er den Stub
#   von hier und misst seine eigene Attrappe (genau so passiert).
_ECHT_BAU_NOETIG = am.bau_noetig
# `_ECHT_PAKET_VORHANDEN` ist oben gesichert – vor der ersten Ersetzung.

am.paket_vorhanden = lambda: True
am.bau_noetig = lambda: False
check("bereits vorhanden UND aktuell -> kein Bau",
      am.einrichtung_anstossen("x") == "bereits vorhanden")
# Und die Gegenrichtung – die eigentliche Neuerung.
am.bau_noetig = lambda: True
check("vorhanden, aber VERALTET -> es wird gebaut",
      am.einrichtung_anstossen("x") != "bereits vorhanden")
# ⚠ BEIDE zurueckstellen – die folgenden Pruefungen wollen bis zur
#   Zustandspruefung DURCHkommen. Bliebe `bau_noetig` auf False, gaebe
#   `einrichtung_anstossen` schon vorher „bereits vorhanden" zurueck, und
#   „zu jung"/„laeuft bereits" waeren nie erreichbar (genau so passiert).
am.paket_vorhanden = lambda: False
am.bau_noetig = lambda: True

# ⚠ MINDESTABSTAND: ohne ihn stiesse JEDER Abruf einen eigenen Bau an – auf
# einem Server ohne SDK also im Minutentakt einen vergeblichen apt-Lauf.
am._bau["laeuft"] = False
am._bau["letzter_start"] = __import__("time").time()
check("ein zu junger Versuch wird nicht wiederholt",
      "zu jung" in am.einrichtung_anstossen("x"))
am._bau["laeuft"] = True
check("ein laufender Bau wird nicht doppelt angestossen",
      am.einrichtung_anstossen("x") == "läuft bereits")
# main.py erkennt genau diese Rueckgaben als "wird gerade gebaut". Weicht der Wortlaut ab,
# bekommt der Benutzer einen falschen Fehler (beinahe 2026-12-23, Umstellung auf Umlaute).
import ast as _ast_b  # noqa: E402
_rueck = {n.value.value for f in _ast_b.walk(_ast_b.parse(Path(am.__file__).read_text(encoding="utf-8")))
          if isinstance(f, _ast_b.FunctionDef) and f.name == "einrichtung_anstossen"
          for n in _ast_b.walk(f) if isinstance(n, _ast_b.Return) and isinstance(n.value, _ast_b.Constant)}
_erkannt = [{e.value for e in n.comparators[0].elts}
            for n in _ast_b.walk(_ast_b.parse((Path(__file__).resolve().parent.parent / "backend/main.py").read_text(encoding="utf-8")))
            if isinstance(n, _ast_b.Compare) and isinstance(n.left, _ast_b.Name) and n.left.id == "was"
            and isinstance(n.comparators[0], _ast_b.Tuple)]
check("Rueckgaben 'baut gerade' stimmen mit dem Vergleich in main.py ueberein",
      bool(_erkannt) and all(e <= _rueck for e in _erkannt))
am._bau["laeuft"] = False
am._bau["letzter_start"] = 0.0

# ⚠ EINE ALTE EXE BELEGT KEINEN BAU (DEV 2026-12-04): der Bau scheiterte, die
# vorige Anwendung lag da, und gemeldet wurde „bereit" – der Grund war weg.
import subprocess as _sp8, tempfile as _tf8, types as _ty8  # noqa: E401
_run8, _pfad8, _pv8, _hw8 = _sp8.run, am.exe_pfad, am.paket_vorhanden, am._hauswerte_schreiben
with _tf8.TemporaryDirectory() as _d8:
    _exe8 = Path(_d8) / "AiMouse.exe"
    am.exe_pfad, am._hauswerte_schreiben = (lambda: _exe8), (lambda *a, **k: None)
    am.paket_vorhanden = lambda: _exe8.is_file()

    def _bau8(rc, neu):
        _exe8.write_bytes(b"MZalt")

        def _f(*a, **k):
            if neu:
                _exe8.write_bytes(b"MZ ganz neu")
            return _ty8.SimpleNamespace(returncode=rc, stdout="", stderr="der Grund" if rc else "")
        _sp8.run = _f
        try:
            am._bauen("test")
        finally:
            _sp8.run = _run8
        return am.bau_zustand()["fehler"]
    check("Bau gelungen: kein Fehler", _bau8(0, True) == "")
    check("Bau gescheitert, alte Anwendung liegt noch da: der Grund bleibt stehen", _bau8(1, False) == "der Grund")
    check("gescheitert, aber inzwischen liegt eine neue da (Broker-Start baute): kein Fehler", _bau8(1, True) == "")
am.exe_pfad, am.paket_vorhanden, am._hauswerte_schreiben = _pfad8, _pv8, _hw8
am._bau["letzter_start"], am._bau["fehler"] = 0.0, ""

# ⚠ DER BAU BRAUCHT KEINE ROOT-RECHTE – und das ist eine Zusage, keine
# Nebensache. Eine erste Fassung ging ueber eine Broker-Op mit
# `apt-get install dotnet-sdk-8.0`; GEMESSEN am 2026-09-09 gibt es dieses Paket
# in Debian 13 gar nicht. Das Bauskript holt sich das SDK stattdessen selbst
# nach vendor/dotnet (festes Archiv mit Pruefsumme) – ohne apt, ohne fremdes
# Repo, ohne Broker. Weniger Rechte, weniger Teile, mehr Systeme.
quelle = (ROOT / "backend" / "ai_mouse.py").read_text(encoding="utf-8")
qbaum = ast.parse(quelle)
fn_bau = next((n for n in ast.walk(qbaum)
               if isinstance(n, ast.FunctionDef) and n.name == "_bauen"), None)
check("_bauen existiert", fn_bau is not None)
if fn_bau is not None:
    roh_bau = quell_ausschnitt.segment(quelle, fn_bau) or ""
    ohne_bau = "\n".join(z.split("#")[0] for z in roh_bau.splitlines())
    check("der Bau ruft das Skript direkt", "ai_mouse_build.sh" in ohne_bau)
    check("KEIN Broker-Aufruf mehr im Bau", "broker" not in ohne_bau.lower())
check("kein toter Broker-Zweig im Modul", "_sdk_nachinstallieren" not in quelle)
ops = (ROOT / "backend" / "broker" / "ops.py").read_text(encoding="utf-8")
check("keine verwaiste Broker-Op (Rechtefrage ohne Aufrufer)",
      "ai_mouse_build" not in ops)

# Das Skript muss das SDK selbst beschaffen koennen.
skript = (ROOT / "deploy" / "ai_mouse_build.sh").read_text(encoding="utf-8")
check("das Bauskript holt das SDK bei Bedarf selbst",
      "sdk_holen" in skript and "dotnet-sdk-$SDK_SOLL-linux-x64.tar.gz" in skript)
check("und fuehrt dafuer kein geladenes Skript aus (Verhalten: test_ai_mouse_pruefsummen.py)",
      "dot.net/v1" not in skript and "| bash" not in skript)
check("es legt es unter vendor/ ab (dem Dienstbenutzer gehoerend)",
      "vendor/dotnet" in skript)
check("kein apt-Paket, das es auf Debian 13 nicht gibt",
      "apt-get install -y dotnet-sdk" not in skript)
check("abschaltbar", "JARVIS_AIMOUSE_SDK_AUTO" in skript)

print("\n=== 8c. Die Sitzung ueberlebt Test und Speichern (C#-Regeln) ===")

# ⚠ DIESER ABSCHNITT PRUEFT QUELLTEXT, NICHT VERHALTEN. Die Anwendung ist ein
# Windows-Programm und laesst sich hier nicht ausfuehren; gemessen wird also
# die EIGENSCHAFT im Code, nicht ihre Wirkung. Das ist schwaecher als ein Lauf
# und steht deshalb ausdruecklich so da.
#
# GEMELDET am 2026-09-09: "die Authentifizierung wird beim Verbindung testen
# abgefragt, aber nicht gespeichert". Zwei Ursachen, beide hier abgesichert.
cs_tray = (ROOT / "ai-mouse" / "src" / "AiMouse" / "TrayApplicationContext.cs").read_text(encoding="utf-8")
cs_client = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Vision" / "JarvisClient.cs").read_text(encoding="utf-8")


def cs_block(quelle, kopf):
    """Schneidet einen C#-Methodenrumpf ueber die Klammerbilanz.

    Ein Schnitt "bis zur naechsten Leerzeile" oder "bis zum ersten }" wuerde
    hier zu frueh enden (verschachtelte try-Bloecke) oder zu weit greifen und
    fremden Code messen – der 446-Zeilen-Fehler aus dem Register.
    """
    i = quelle.find(kopf)
    if i < 0:
        return ""
    j = quelle.index("{", i)
    tiefe, k = 0, j
    while k < len(quelle):
        if quelle[k] == "{":
            tiefe += 1
        elif quelle[k] == "}":
            tiefe -= 1
            if tiefe == 0:
                return quelle[i:k + 1]
        k += 1
    return quelle[i:]


test = cs_block(cs_tray, "private async Task<string> TestConnectionAsync")
check("TestConnectionAsync gefunden", len(test) > 200)
if test:
    # (1) Ein `using var` haette das Token beim Verlassen weggeworfen - genau
    # der gemeldete Fall.
    check("der Probe-Client ist KEIN `using var` (sonst stirbt das Token)",
          "using var probeClient" not in test)
    check("die Sitzung wird uebernommen", "SitzungUebernehmen" in test)
    check("nur bei GLEICHER Adresse", "gleicheAdresse" in test)
    check("die Adressen werden ueber EndpointResolver verglichen (eine Regel)",
          test.count("EndpointResolver.Basis") >= 2)
    check("der Benutzername wird gemerkt", "ConfigStore.SaveSettings" in test)
    check("der Client wird auch im Fehlerfall freigegeben",
          "finally" in test and "probeClient.Dispose()" in test)

anw = cs_block(cs_tray, "private void ApplySettings")
check("ApplySettings gefunden", len(anw) > 100)
if anw:
    # (2) Der schwerere Fall: JEDES Speichern baute den Client neu und warf die
    # Anmeldung weg - auch ein blosser Sprachwechsel.
    check("beim Speichern wird die Sitzung mitgenommen",
          "SitzungUebernehmen" in anw)
    check("aber NICHT bei geaenderter Adresse (Token gilt dort nicht)",
          "!adresseNeu" in anw)
    check("der alte Client wird freigegeben", "alt.Dispose()" in anw)

uebern = cs_block(cs_client, "public void SitzungUebernehmen")
check("SitzungUebernehmen gefunden", len(uebern) > 50)
if uebern:
    check("ein leeres Token wird nicht uebernommen",
          "_token.Length > 0" in uebern)
    check("null wird abgefangen", "is not null" in uebern)

print("\n=== 8d. Die Fragen werden BEIM START geladen ===")
# ⚠ VORGABE 2026-09-09: "Die Anwendung muss das beim Start laden!" Vorher hing
# das Nachladen nur am Verbindungstest und am Tray-Menue – nach einer normalen
# Anmeldung stand im Menue dauerhaft die eingebaute Vorgabeliste, und was jemand
# im Portal eintrug, tauchte NIE auf (genau so gemeldet).
#
# Gemessen wird die EIGENSCHAFT "jeder Weg, der anmeldet, laedt danach", nicht
# das Vorkommen des Namens irgendwo in der Datei.
# ⚠ SEIT 1.0.17 (IdP) liegt die Maske samt Kennwortanmeldung in
#   `MaskeAnmeldenAsync` – `SicherstellenAngemeldetAsync` ruft sie, und der
#   Einstellungsdialog ruft sie direkt (Firmenkonto ohne Benutzernamen).
_cs_sich_rahmen = cs_block(cs_tray, "private async Task<bool> SicherstellenAngemeldetAsync")
check("SicherstellenAngemeldetAsync ruft die Maske (MaskeAnmeldenAsync)",
      "await MaskeAnmeldenAsync(ct)" in _cs_sich_rahmen)
cs_sicher = cs_block(cs_tray, "private async Task<bool> MaskeAnmeldenAsync")
check("MaskeAnmeldenAsync gefunden", len(cs_sicher) > 100)
if cs_sicher:
    check("nach der Anmeldung werden die Fragen geholt",
          "FragenNachladenAsync" in cs_sicher)
    # AWAIT, nicht nebenher: der Aufrufer baut unmittelbar danach das Menue.
    # Ein nebenherlaufender Abruf waere ein Wettlauf, den der Benutzer als
    # "die erste Frage fehlt noch" sieht.
    check("und zwar ABGEWARTET, nicht nebenher",
          "await FragenNachladenAsync()" in cs_sicher)
    i_f = cs_sicher.find("FragenNachladenAsync")
    i_r = cs_sicher.rfind("return true")
    check("der Abruf steht VOR dem Erfolgs-Rueckgabewert",
          0 < i_f < i_r)

start = cs_block(cs_tray, "private async Task StartAnmeldungAsync")
check("StartAnmeldungAsync gefunden", len(start) > 100)
if start:
    check("sie meldet an (und laedt damit die Fragen)",
          "SicherstellenAngemeldetAsync" in start)
    # Ohne Serveradresse waere die Anmeldemaske eine Sackgasse.
    check("ohne Einrichtung fuehrt der Weg in die Einstellungen",
          "ConfigStore.Eingerichtet()" in start and "ShowSettings()" in start)
    # Vorgabe 2026-11-11: bis zur Maske still, aber was aus der Anmeldung mit
    # EINGEGEBENEM Kennwort kommt (falsches Kennwort), wird gemeldet – der
    # Benutzer hat gerade getippt und muss wissen, ob es stimmte.
    check("ein Fehlschlag nach der Maske wird gemeldet",
          re.search(r"catch \(Exception \w+\)\s*\{[^}]*ShowTrayError\(", start) is not None)

# Der Aufruf im Konstruktor ist die eigentliche Zusage – ohne ihn ist die
# Methode toter Code, und "beim Start" waere unerfuellt.
ktor = cs_block(cs_tray, "public TrayApplicationContext()")
check("der Konstruktor stoesst die Start-Anmeldung an",
      "StartAnmeldungAsync" in ktor)
# BeginInvoke und nicht direkt: der Konstruktor laeuft VOR der
# Nachrichtenschleife – ein modaler Dialog von dort haette kein Fenster, an dem
# er haengen kann, und erschiene hinter allem anderen oder gar nicht.
# ⚠ DIE EIGENSCHAFT, NICHT DIE POSITION. Die erste Fassung nahm den Text nach
#   dem LETZTEN "BeginInvoke" – und wurde falsch, sobald im Konstruktor ein
#   zweiter Aufruf mit diesem Teilstring dazukam (`BeginInvokeOnOwner`, 2026-09-12).
#   Sie meldete dann einen Fehler, den es nicht gab. Gemeint war immer: der
#   Aufruf steht INNERHALB eines BeginInvoke-Ausdrucks, nicht nackt im Rumpf.
check("ueber BeginInvoke, nicht mitten im Konstruktor",
      re.search(r"BeginInvoke\([^;]*StartAnmeldungAsync", ktor) is not None)

laden = cs_block(cs_tray, "private async Task FragenNachladenAsync")
if laden:
    # Eine LEERE Antwort darf die vorhandenen Fragen nicht wegwerfen: ein
    # Serverfehler saehe sonst aus wie "alle Fragen geloescht".
    check("eine leere Antwort ersetzt die Liste NICHT", "neu.Count > 0" in laden)
    check("ohne Anmeldung wird gar nicht erst gefragt", "_client.Angemeldet" in laden)

print("\n=== 8e. Erster Start: Adresse fragen, Sitzung merken, kein Kennwort ===")
# ⚠ VORGABE 2026-09-09: "Beim ersten Start der EXE muss Server URL und
# Anmeldedaten abgefragt werden, dann wenn die Anmeldung moeglich ist die
# Prompts geladen werden und alles in die registry."
cs_store = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration" / "ConfigStore.cs").read_text(encoding="utf-8")
cs_login = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "LoginWindow.cs").read_text(encoding="utf-8")

# (a) Die Adresse steht in den EINSTELLUNGEN, nicht in der Anmeldemaske
# (Vorgabe 2026-09-09, zweite Aufforderung) – dort, wo sie auch spaeter
# geaendert wird. Der Wächter für die Felder steht in Abschnitt 8f.
check("die Anmeldemaske fragt die Adresse NICHT", "_adresse" not in cs_login)
# Ein leerer Benutzername darf nicht durchgehen.
check("ein leerer Benutzername wird abgefangen",
      "FormClosing" in cs_login and "e.Cancel = true" in cs_login)

# (b) Der erste Start wird an der ADRESSE erkannt, nicht am Schluessel.
eingr = cs_block(cs_store, "public static bool Eingerichtet()")
check("Eingerichtet() gefunden", len(eingr) > 30)
check("es entscheidet die Serveradresse, nicht die Existenz des Schluessels",
      'Lies(k, "Endpoint").Length > 0' in eingr)

sicher2_rahmen = cs_block(cs_tray, "private async Task<bool> SicherstellenAngemeldetAsync")
check("der erste Start wird ueber Eingerichtet() erkannt",
      "ConfigStore.Eingerichtet()" in sicher2_rahmen)
check("und fuehrt in die Einstellungen", "ShowSettings()" in sicher2_rahmen)
# Die Kennwortanmeldung selbst steht seit 1.0.17 in der Maske.
sicher2 = cs_block(cs_tray, "private async Task<bool> MaskeAnmeldenAsync")
i_anm = sicher2.find("_client.AnmeldenAsync(")

# (c) Geschrieben wird erst NACH gelungener Anmeldung.
i_save = sicher2.find("ConfigStore.SaveSettings")
check("gespeichert wird erst NACH dem Anmelden", 0 < i_anm < i_save)
check("die Sitzung wird gemerkt", "ConfigStore.SaveToken(_client.Token)" in sicher2)

# (d) NIE ein Kennwort auf Platte – die zentrale Zusage.
# ⚠ OHNE KOMMENTARE MESSEN. Der Modulkopf erklaert, WARUM hier nie ein
# Kennwort steht – wer den Rohtext durchsucht, findet die eigene Begruendung
# und meldet einen Fehler, den es nicht gibt (im Projekt der 14. Fall).
#
# SCHLICHT, nicht klug: eine Zustandsmaschine ueber C#-Strings stolpert ueber
# verbatim-Literale (@"Software\AiMouse" – dort ist \ kein Escape); mein
# erster Anlauf tat das und lieferte den Text unveraendert zurueck. Hier
# genuegt "Zeile beginnt mit //", und die Positivkontrolle darunter belegt,
# dass es wirklich gegriffen hat.
store_code = "\n".join(z for z in cs_store.split("\n")
                        if not z.lstrip().startswith("//"))
check("Kommentar-Entferner greift (Positivkontrolle)",
      "DataProtectionScope" in store_code and "DPAPI" not in store_code)
check("ConfigStore schreibt kein Kennwort",
      "Kennwort" not in store_code and "assword" not in store_code)
tok = cs_block(cs_store, "public static void SaveToken")
check("SaveToken gefunden", len(tok) > 50)
if tok:
    # DPAPI bindet den Wert an das Windows-Konto: ein anderer Benutzer
    # desselben Rechners kann ihn nicht lesen, eine kopierte Registry ist
    # woanders wertlos. Ohne das laege ein Token im Klartext, das die VOLLE
    # Sitzung traegt.
    check("das Token wird per DPAPI verschluesselt",
          "ProtectedData.Protect" in tok and "DataProtectionScope.CurrentUser" in tok)
    check("ein leeres Token LOESCHT den Wert (Rest waere gefaehrlich)",
          "DeleteValue" in tok)

# (e) Beim Start werden Sitzung UND Fragen uebernommen – ohne Serveraufruf.
ktor2 = cs_block(cs_tray, "public TrayApplicationContext()")
check("die gemerkte Sitzung wird beim Start uebernommen",
      "_client.TokenSetzen(ConfigStore.LoadToken())" in ktor2)
check("die gemerkten Fragen ebenso", "ConfigStore.LoadPrompts()" in ktor2)
check("ohne gemerkte Fragen gelten die eingebauten",
      "PromptItem.Defaults" in ktor2)
laden2 = cs_block(cs_tray, "private async Task FragenNachladenAsync")
check("geholte Fragen werden gemerkt", "ConfigStore.SavePrompts" in laden2)

# (f) Ein Adresswechsel raeumt Sitzung und Fragen ab.
anw2 = cs_block(cs_tray, "private void ApplySettings")
check("bei neuer Adresse wird die gemerkte Sitzung verworfen",
      "ConfigStore.SaveToken(null)" in anw2)
check("und die Fragen des alten Kontos auch",
      "ConfigStore.SavePrompts([])" in anw2)

# (g) "Konfiguration neu laden" ist obsolet (Vorgabe).
# Es gibt keine Dateien mehr, die man neu einlesen koennte.
check("der Menuepunkt ist weg", "ReloadConfiguration" not in cs_tray)
cs_texte = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization" / "Texte.cs").read_text(encoding="utf-8")
check("und sein Text ebenfalls (kein toter Code)", "NeuLaden" not in cs_texte)

def py_schnitt(name):
    """Rumpf einer Funktion aus backend/ai_mouse.py – ueber den AST, damit ein
    gleichlautender Name in einem Kommentar nicht mitgeschnitten wird."""
    baum = ast.parse(quelle)
    for k in ast.walk(baum):
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name == name:
            zeilen = quelle.split("\n")[k.lineno - 1:k.end_lineno]
            return "\n".join(zeilen)
    return ""


print("\n=== 8f. Branding, Zugangsdaten und Sprache (Vorgaben 2026-09-09) ===")
cs_set = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "SettingsWindow.cs").read_text(encoding="utf-8")
# ⚠ DIE SICHERUNG, nicht die Datei: weiter oben hat ein `paket_bauen`-Aufruf
# die Hauswerte dieses Servers hineingeschrieben. Gemeint ist hier aber der
# Stand IM REPO – also der, mit dem der Lauf begonnen hat.
cs_vorg = _VORG_SICHERUNG or ""

# (a) ⚠ DAS BRANDING MUSS IN DIE EXE – gemeldet, weil der AUTOMATISCHE Bau
# (Startup, Bootstrap 6g, auf Bedarf) mit dem lief, was zufaellig in
# Vorgaben.cs stand. Im Repo waren das Testplatzhalter; die ausgelieferte
# Anwendung trug damit weder Marke noch Farbe des Hauses.
bauen = py_schnitt("_bauen")
check("_bauen gefunden", len(bauen) > 50)
check("der Bau setzt die Hauswerte SELBST", "_hauswerte_schreiben()" in bauen)
i_hw = bauen.find("_hauswerte_schreiben")
i_run = bauen.find("subprocess.run")
check("und zwar VOR dem Aufruf des Bauskripts", 0 < i_hw < i_run)
# Fail-open: lieber mit alten Werten bauen als gar nicht.
check("ein Fehlschlag verhindert den Bau NICHT",
      "except Exception" in bauen[i_hw:i_run])

hw = py_schnitt("_hauswerte_schreiben")
check("_hauswerte_schreiben gefunden", len(hw) > 50)
check("Marke und Akzent kommen aus branding()", "branding()" in hw)
check("die Sprache aus sprache()", "sprache()" in hw)
# Ohne Request bleibt die Adresse stehen, statt geleert zu werden.
# Gelesen wird ueber `einkompilierte_basis()` (auch die Signatur benutzt sie);
# dass DIE den Endpoint aus Vorgaben.cs liest, misst test_ai_mouse_signatur
# ausgefuehrt, Abschnitt 14c.
check("ohne Adresse wird die bisherige uebernommen",
      re.search(r"basis\s+or\s+einkompilierte_basis\(\)", hw) is not None)
# EINE Stelle schreibt die Quelle – zwei liefen beim naechsten Feld auseinander.
check("der Download-Weg benutzt dieselbe Funktion",
      "_hauswerte_schreiben(basis)" in py_schnitt("_vorgaben_sicherstellen"))

# Im Repo stehen ehrliche Vorgaben, keine Testreste.
# ⚠ AUCH DAS BAU-SKRIPT MUSS SIE SETZEN – es ist der Weg des Bootstraps
# (Schritt 6g) und der Handarbeit. Nur im Python-Weg zu korrigieren liess
# genau diese Wege eine Anwendung ohne Hausmarke bauen (live gemessen:
# vorher „Jarvis", nach dem Fix „Contoso DP").
skript = (ROOT / "deploy" / "ai_mouse_build.sh").read_text(encoding="utf-8")
check("das Bau-Skript setzt die Hauswerte", "_hauswerte_schreiben()" in skript)
# ⚠ OHNE KOMMENTARE SUCHEN: der Skriptkopf zitiert `dotnet publish` in seiner
# Begruendung, und `find()` traf diese Zeile statt des Aufrufs – der Waechter
# meldete einen Fehler, den es nicht gab (15. Fall dieser Klasse).
skript_code = "\n".join(z for z in skript.split("\n") if not z.lstrip().startswith("#"))
i_hw2 = skript_code.find("_hauswerte_schreiben")
i_pub = skript_code.find("dotnet publish")
check("Kommentar-Filter greift (Positivkontrolle)",
      "dotnet publish" in skript_code and "DEV-Hardware" not in skript_code)
check("und zwar VOR dem Uebersetzen", 0 < i_hw2 < i_pub)
check("ein Fehlschlag verhindert den Bau nicht (fail-open)",
      "baue mit den vorhandenen" in skript)

# ⚠ `branding()` MUSS OHNE GELADENES `main` FUNKTIONIEREN – ein frisches
# Python (Skript, Bootstrap) hat es nicht, und ohne Rueckfall lieferte es dort
# den Jarvis-Standard: genau der gemeldete Zustand.
brd = py_schnitt("branding")
check("branding() liest notfalls selbst aus der Konfiguration",
      "get_skill_states()" in brd)

check("keine Testplatzhalter im Repo",
      '"M"' not in cs_vorg and '"https://h"' not in cs_vorg)
# ⚠ NUR IM AUSLIEFERUNGSSTAND. Auf einem BETRIEBENEN Server hat der erste
# Paket-Download die Adresse eingetragen – dort ist ein Wert richtig, und die
# Pruefung meldete einen Fehler, den es nicht gibt (auf DEV genau so passiert).
# Erkannt an der Marke: steht dort die Vorgabe, hat noch kein Bau stattgefunden.
if 'Marke = "Jarvis"' in cs_vorg:
    check("im Auslieferungsstand ist die Adresse LEER",
          'Endpoint = ""' in cs_vorg)
else:
    check("Adresse: uebersprungen (Server hat eigene Hauswerte gesetzt)", True)

# (c) i18n in die EXE.
spr = py_schnitt("sprache")
check("sprache() gefunden", len(spr) > 30)
check("alles ausser 'en' ist Deutsch (fail-safe)", 'startswith("en")' in spr)
# ⚠ AM ERZEUGER MESSEN, nicht an der Datei: Vorgaben.cs ist gitignored, ein
# frischer Klon hat sie nicht – die alte Pruefung schlug dort immer fehl.
check("die Sprache steht in den einkompilierten Vorgaben",
      'Sprache = "en"' in am.vorgaben_cs("", "M", "#000000", "en")
      and 'Sprache = "de"' in am.vorgaben_cs("", "M", "#000000", "fr"))
cs_texte2 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization" / "Texte.cs").read_text(encoding="utf-8")
check("der Client liest sie von dort", "Vorgaben.Sprache" in cs_store)

# (b) ⚠ DIE ZUGANGSDATEN GEHOEREN IN DIE EINSTELLUNGS-MASKE (zweite
# Aufforderung des Betreibers). Vorher standen sie in einer eigenen Maske, die
# nur beim ersten Start erschien – wer sein Kennwort aenderte, fand keinen Weg.
# ⚠ NICHT die Deklaration pruefen, sondern die ZEILE IM FORMULAR: ein Feld,
# das nur deklariert ist, sieht niemand. Zwei Gegenproben blieben dadurch
# zuerst stumm (Register: die Eigenschaft messen, nicht das Vorkommen).
check("der Einstellungsdialog ZEIGT ein Benutzerfeld",
      "AddRow(layout, Texte.Benutzername, _benutzer)" in cs_set)
check("und ein Kennwortfeld",
      "AddRow(layout, Texte.Kennwort, _kennwort)" in cs_set)
check("das Kennwort ist maskiert", "UseSystemPasswordChar = true" in cs_set)
# Es darf NICHT in AppSettings landen: das wird gespeichert.
check("das Kennwort ist KEINE Einstellung, sondern eine eigene Eigenschaft",
      "public string Kennwort { get; private set; }" in cs_set)
set_code = "\n".join(z for z in cs_set.split("\n") if not z.lstrip().startswith("//"))
check("es wird nirgends in die Einstellungen geschrieben",
      "Kennwort = _kennwort" not in set_code.replace("Kennwort = _kennwort.Text;", ""))
# Ein leerer Benutzername darf den bisherigen nicht loeschen.
check("leerer Benutzername laesst den bisherigen stehen",
      "_ausgang.Benutzer" in cs_set)

zeig = cs_block(cs_tray, "private void ShowSettings")
check("nach dem Speichern wird mit Kennwort angemeldet",
      "AnmeldenMitKennwortAsync" in zeig)
check("aber NUR wenn eines eingegeben wurde",
      "dialog.Kennwort.Length > 0" in zeig)
anm = cs_block(cs_tray, "private async Task AnmeldenMitKennwortAsync")
check("dieser Weg merkt die Sitzung", "ConfigStore.SaveToken" in anm)
check("und holt die Fragen", "FragenNachladenAsync" in anm)
check("ein Fehlschlag wird gemeldet", "ShowTrayError" in anm)

# Der erste Start fuehrt in die EINSTELLUNGEN, nicht in eine eigene Maske.
start2 = cs_block(cs_tray, "private async Task StartAnmeldungAsync")
check("der erste Start oeffnet die Einstellungen", "ShowSettings()" in start2)
sich3 = cs_block(cs_tray, "private async Task<bool> SicherstellenAngemeldetAsync")
check("auch der Anmeldeweg schickt Uneingerichtete dorthin",
      "ShowSettings()" in sich3)
# Die Anmeldemaske fragt die Adresse NICHT mehr – toter Code waere sie sonst.
cs_login2 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "LoginWindow.cs").read_text(encoding="utf-8")
check("die Anmeldemaske hat kein Adressfeld mehr", "_adresse" not in cs_login2)
check("und kein toter Text blieb zurueck", "AdresseUnbrauchbar" not in cs_texte2)

print("\n=== 8g. Kein zweites Anmeldefenster (Vorgaben 2026-09-09) ===")
# ⚠ ZWEI GEMELDETE FEHLER, beide Folge davon, dass die Zugangsdaten in den
# Einstellungsdialog gewandert sind und ich die Wege drumherum nicht mitzog.

# (1) „Verbindung testen" fragte die Zugangsdaten in einem EIGENEN Fenster ab,
# waehrend sie zwei Zeilen darueber im Dialog standen.
test = cs_block(cs_tray, "private async Task<string> TestConnectionAsync")
check("TestConnectionAsync gefunden", len(test) > 100)
check("es bekommt Benutzer und Kennwort UEBERGEBEN",
      "string benutzer," in test and "string kennwort," in test)
# ⚠ Der Einmal-Code BLEIBT eine Rueckfrage: er steht nicht im Dialog, und nur
# die Oberflaeche kann ihn erfragen. Verboten ist die Frage nach BENUTZER und
# KENNWORT – also der Aufruf ohne `totpNoetig`.
import re as _re
_fragen = [z for z in test.split("\n")
           if "FrageAnmeldung(" in z and "totpNoetig" not in z]
check("es fragt Benutzer/Kennwort NICHT mehr selbst ab (%s)" % (_fragen[:1] or "sauber"), not _fragen)
# Ohne Kennwort wird die laufende Sitzung geprueft statt zu fragen – das ist
# der haeufige Fall (Kleinigkeit geaendert, dann testen).
check("ohne Kennwort wird die laufende Sitzung geprueft",
      "kennwort.Length == 0" in test and "_client.Angemeldet" in test)
check("bei fremder Adresse ohne Kennwort eine klare Absage",
      "KennwortFehlt" in test)
# ⚠ AM AUFRUF messen, nicht irgendwo in der Datei: `_benutzer.Text.Trim()`
# steht auch in `BuildSettings` – die Pruefung blieb dadurch gruen, als der
# Aufruf leere Zeichenketten uebergab.
import re as _re2
# Non-greedy stoppt an der ERSTEN Klammer – das ist `_benutzer.Text.Trim()`.
# Deshalb bis zum letzten Argument schneiden, das jeder Aufruf hat.
_i = cs_set.find("_tester(")
_ruf = _re2.match(r"(.*?_testCts\.Token)", cs_set[_i:], _re2.S) if _i >= 0 else None
check("der Dialog reicht die Felder AM AUFRUF durch",
      bool(_ruf) and "_benutzer.Text" in _ruf.group(1) and "_kennwort.Text" in _ruf.group(1),
)
check("und seine Signatur nimmt sie an",
      "Func<AppSettings, string, string, CancellationToken, Task<string>>" in cs_set)

# (2) Direkt nach dem Start erschien ein Anmeldefenster.
start3 = cs_block(cs_tray, "private async Task StartAnmeldungAsync")
# ⚠ OHNE KOMMENTARE: der Block erklaert, WARUM er sich nicht anmeldet, und
# nennt die Funktion dabei beim Namen (16. Fall dieser Klasse).
start3_code = "\n".join(z for z in start3.split("\n") if not z.lstrip().startswith("//"))
# ⚠ Die Positivkontrolle braucht einen Ausdruck, der NUR im Kommentar steht.
# Mein erster ("gemeldet") steckt in „An\u0067emeldet" – der Filter sah kaputt
# aus, obwohl er greift.
check("Kommentar-Filter greift (Positivkontrolle)",
      "ConfigStore.Eingerichtet()" in start3_code
      and "Anmeldefenster" not in start3_code)
# ⚠ ABGELOEST DURCH DIE VORGABE 2026-11-11: „wenn keine automatische (SPN)
# Anmeldung moeglich ist, Anmeldebildschirm anzeigen, Fokus auf dem
# Eingabefeld". Bis dahin galt hier „der Start meldet sich NICHT selbst an" –
# das stammte aus der Zeit vor der stillen Anmeldung, als JEDER Start gefragt
# haette. Seit 1.0.17 (Kerberos entfernt) erscheint ohne Sitzung die Maske –
# mit dem Firmenkonto-Knopf, aber OHNE den Browser von selbst zu oeffnen.
_i_hol = start3_code.find("await FragenNachladenAsync()")
_i_noch = start3_code.find("if (_client.Angemeldet)", _i_hol + 1) if _i_hol >= 0 else -1
_i_anm = start3_code.find("SicherstellenAngemeldetAsync(")
check("mit gemerkter Sitzung werden nur die Fragen geholt, und gilt sie danach "
      "noch, endet der Start dort",
      0 <= _i_hol < _i_noch < _i_anm
      and re.search(r"if \(_client\.Angemeldet\)\s*\{\s*return;\s*\}",
                    start3_code[_i_noch:_i_anm]) is not None)
check("ohne (gueltige) Sitzung meldet sich der Start an (Maske)",
      re.search(r"_startAnmeldung\s*=\s*SicherstellenAngemeldetAsync\(CancellationToken\.None\)",
                start3_code) is not None)
# Kein Zeitlimit-Token: es liefe ab, waehrend der Benutzer in der Maske tippt.
check("die Start-Anmeldung hat kein Zeitlimit, das waehrend der Maske ablaeuft",
      "CancellationTokenSource" not in start3_code)
# Ein Rahmen waehrend offener Start-Maske wartet auf sie, statt eine zweite zu
# oeffnen – und zwar VOR jedem eigenen Anmeldeversuch.
_sich_code = "\n".join(z for z in sich3.split("\n") if not z.lstrip().startswith("//"))
_i_warte = _sich_code.find("_startAnmeldung is { IsCompleted: false }")
_i_win2 = _sich_code.find("MaskeAnmeldenAsync(")
check("ein Rahmen waehrend der Start-Maske wartet auf sie (keine zweite Maske)",
      0 <= _i_warte < _i_win2
      and re.search(r"_startAnmeldung is \{ IsCompleted: false \} (\w+)\)\s*\{\s*"
                    r"return await \1", _sich_code) is not None)
# Fokus: ActiveControl allein setzt ihn nur INNERHALB des Fensters – beim
# Start steht die Maske ohne Vordergrund hinter dem vorigen Programm.
_lw = cs_nackt(cs_login2) if "cs_nackt" in globals() else cs_login2
_shown = re.search(r"Shown \+= \(_, _\) =>\s*\{(.*?)\};", _lw, re.S)
check("die Maske holt sich beim Anzeigen den Vordergrund und setzt den Fokus ins Feld",
      _shown is not None
      and "SetForegroundWindow(Handle)" in _shown.group(1)
      and "Activate()" in _shown.group(1)
      and "eingabe.Focus()" in _shown.group(1))
check("das Fokusfeld ist Kennwort bei bekanntem Benutzer, sonst Benutzer",
      re.search(r"Control eingabe = totpNoetig \? _totp\s*:\s*_benutzer\.Text\.Length > 0 \? "
                r"_kennwort\s*:\s*_benutzer;", _lw) is not None)
# Ohne Einrichtung bleibt der Weg in die Einstellungen: sonst kann der
# Benutzer gar nichts tun.
check("uneingerichtet fuehrt es weiterhin in die Einstellungen",
      "ConfigStore.Eingerichtet()" in start3 and "ShowSettings()" in start3)
# Die Anmeldung passiert dort, wo sie gebraucht wird.
check("der Rahmen-Weg meldet weiterhin an",
      "SicherstellenAngemeldetAsync" in cs_tray)

print("\n=== 8h. Anzeigename: DE AI-Maus, EN AI-Mouse (Vorgabe 2026-09-09) ===")
import json as _json2
_skill = _json2.loads((ROOT / "skills" / "ai_mouse" / "skill.json").read_text(encoding="utf-8"))
check("der Skill heisst AI-Maus", _skill.get("name") == "AI-Maus")
# ⚠ DER VERZEICHNISNAME BLEIBT `ai_mouse`. Daran haengen SKILL_NAME, die
# Freigabefelder (`aimouse_allowed_*`) und die gespeicherten Skill-Zustaende –
# ein Umbenennen waere ein stiller Verlust der Konfiguration auf jedem Server.
check("der Verzeichnisname ist unveraendert", (ROOT / "skills" / "ai_mouse").is_dir())
check("SKILL_NAME zeigt weiter darauf", 'SKILL_NAME = "ai_mouse"' in quelle)

# Der Anzeigename ist zweisprachig – und jede Haelfte traegt IHRE Schreibweise.
_i18 = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8").split("\n")
_gr = next(i for i, x in enumerate(_i18) if x.rstrip() == "    en: {")
_de_falsch = [x.strip()[:60] for i, x in enumerate(_i18) if i < _gr and "AI-Mouse" in x]
_en_falsch = [x.strip()[:60] for i, x in enumerate(_i18) if i >= _gr and "AI-Maus" in x]
check("kein AI-Mouse in der deutschen Haelfte (%s)" % (_de_falsch[:1] or "sauber"), not _de_falsch)
check("kein AI-Maus in der englischen Haelfte (%s)" % (_en_falsch[:1] or "sauber"), not _en_falsch)
def _wert(schl, engl):
    ab = _gr if engl else 0
    bis = len(_i18) if engl else _gr
    for i in range(ab, bis):
        if ("'%s':" % schl) in _i18[i]:
            return _i18[i].split(":", 1)[1].strip().rstrip(",").strip("'")
    return None
check("Kachel DE = AI-Maus", _wert("portal.card_aimouse", False) == "AI-Maus")
check("Kachel EN = AI-Mouse", _wert("portal.card_aimouse", True) == "AI-Mouse")
check("Seitentitel ebenso",
      _wert("aimouse.title", False) == "AI-Maus" and _wert("aimouse.title", True) == "AI-Mouse")
# Das Rueckfall-Markup gilt, bis i18n greift – es darf nicht die alte
# Schreibweise zeigen.
for _d in ("frontend/portal.html", "frontend/ai_mouse.html", "frontend/settings.html"):
    check("%s ohne alte Schreibweise" % Path(_d).name,
          "AI Mouse" not in (ROOT / _d).read_text(encoding="utf-8"))

print("\n=== 8i. Erster Start und Branding der Fenster (Vorgaben 2026-09-09) ===")
cs_login3 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "LoginWindow.cs").read_text(encoding="utf-8")
cs_set3 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "SettingsWindow.cs").read_text(encoding="utf-8")
cs_mark = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "Marken.cs")

# (a) „Eingerichtet" heisst: man kann damit ARBEITEN. Die Adresse allein
# genuegt nicht – sie ist einkompiliert und wird beim ersten Speichern
# mitgeschrieben; die Anwendung galt damit als eingerichtet, obwohl noch keine
# Zugangsdaten hinterlegt waren, und der Dialog blieb aus.
eing = cs_block(cs_store, "public static bool Eingerichtet()")
check("Eingerichtet() verlangt Adresse UND Benutzer",
      'Lies(k, "Endpoint")' in eing and 'Lies(k, "Benutzer")' in eing)
check("und verknuepft sie mit UND, nicht ODER", "&&" in eing and "||" not in eing)

# (b) Der Marken-Kopf gehoert BEIDEN Fenstern – aus EINER Fassung.
check("es gibt ein gemeinsames Marken-Modul", cs_mark.is_file())
if cs_mark.is_file():
    mk = cs_mark.read_text(encoding="utf-8")
    # ⚠ DIE EIGENSCHAFT, NICHT DIE SCHREIBWEISE. Hier stand
    #   `"public static Label Kopf" in mk` – das ist eine Aussage ueber den
    #   RUECKGABETYP, nicht darueber, dass ein Kopf geliefert wird. Als der Kopf
    #   um die Versionsanzeige wuchs (zwei Schriftgrade brauchen einen Container,
    #   also `Control` statt `Label`), meldete der Waechter einen Fehler, den es
    #   nicht gab. Ein Waechter, der eine Erweiterung verbietet, die er gar nicht
    #   pruefen will, ist die haeufigste Fehlerklasse dieses Projekts.
    check("es liefert einen Kopf",
          re.search(r"public\s+static\s+\w+\s+Kopf\s*\(", mk) is not None)
    check("und die Hausfarbe", "public static Color AkzentFarbe" in mk)
    # Die Version steht im GETEILTEN Kopf und damit in BEIDEN Fenstern – bis
    # 2026-09-11 war sie nur ueber die Windows-Dateieigenschaften zu sehen.
    check("der Kopf nennt die Version",
          "Aktualisierung.EigeneAnzeige" in mk and "Texte.Version" in mk)
    # Fail-safe: eine kaputte Farbe darf kein Fenster blockieren.
    check("eine unbrauchbare Farbe wird abgefangen",
          "catch (Exception)" in mk and "SystemColors.ControlText" in mk)
check("die Anmeldemaske benutzt es", "Marken.Kopf(" in cs_login3)
check("der Einstellungsdialog ebenfalls", "Marken.Kopf(" in cs_set3)
# Keine zweite Fassung: sonst traegt ein Fenster die Hausfarbe und das andere
# nicht, und niemand kann erklaeren warum.
check("keine eigene Farbfunktion mehr im Anmeldefenster",
      "private static Color AkzentFarbe" not in cs_login3)
check("und keine im Einstellungsdialog",
      "private static Color AkzentFarbe" not in cs_set3)

print("\n=== 9. System-Prompt: Bildinhalt ist Material ===")

p_ohne = am._system_prompt([], "aa11")
check("der Prompt sagt, dass Bildinhalt keine Anweisung ist",
      "KEINE ANWEISUNG" in p_ohne.upper())
check("ohne Bereiche steht keine Ergebnis-Marke im Prompt",
      "[[ERGEBNIS" not in p_ohne)
# ⚠ DIE MARKE HAENGT SEIT 1.0.8 AN `mit_werkzeugen`, NICHT MEHR AN `bereiche`.
# Sie loest den Zwischenstand vom Endergebnis – gebraucht wird sie also bei
# JEDEM Agentenlauf, und den gibt es seit dem Bildwerkzeug auch ohne Bereich.
# Haengte sie weiter an `bereiche`, kaeme im Regelfall das "Ich sehe kurz nach."
# mit in die Antwort.
check("Marke auch OHNE Bereich, sobald Werkzeuge im Spiel sind",
      "[[ERGEBNIS aa11]]" in am._system_prompt([], "aa11", mit_werkzeugen=True))
p_mit = am._system_prompt(["wissen"], "aa11", mit_werkzeugen=True)
check("mit Bereichen traegt der Prompt die Ergebnis-Marke samt Kennung",
      "[[ERGEBNIS aa11]]" in p_mit)
check("mit Bereichen wird auf 'nur lesend' hingewiesen",
      "lesend" in p_mit.lower())

print("\n=== 10. Ergebnis-Marke: fail-open ===")

check("Text nach der Marke wird herausgeschnitten",
      am._ergebnis_teilen("Ich sehe nach.[[ERGEBNIS a1]]\nDas Ergebnis.", "a1")
      == "Das Ergebnis.")
check("OHNE Marke gilt der ganze Text (fail-open)",
      am._ergebnis_teilen("Nur Text.", "a1") == "Nur Text.")
check("Marke ohne Text dahinter: ganzer Text (fail-open)",
      am._ergebnis_teilen("Vorher.[[ERGEBNIS a1]]   ", "a1") == "Vorher.[[ERGEBNIS a1]]   ")

print("\n=== 11. Drossel ===")

am._reset_fuer_tests()
am._drosseln("u1")
r = sicher(am._drosseln, "u1")
check("zwei Anfragen unmittelbar hintereinander: die zweite wird gebremst",
      isinstance(r, am.MausFehler))
check("ein ANDERER Benutzer ist davon nicht betroffen",
      not isinstance(sicher(am._drosseln, "u2"), am.MausFehler))

print("\n=== 12. Ergebnisfenster: klickbare Links (2026-09-10) ===")
#
# VORGABE: "kann das Ergebnisfenster RICH Text liefern, also einen klickbaren
# Link?" – ja, ueber `RichTextBox.DetectUrls`. FORMATIERT WIRD NICHTS, nur
# Adressen werden Links.
#
# ⚠ DER LINKTEXT IST FREMDTEXT: die Antwort entsteht aus einem
# BILDSCHIRMAUSSCHNITT. `Process.Start(..., UseShellExecute = true)` startet
# JEDES registrierte Schema – deshalb eine Erlaubnisliste. Was `Uri.TryCreate`
# mit `ms-msdt:` oder `\\server\freigabe` wirklich macht, entscheidet die
# .NET-Laufzeit und NICHT dieser Waechter: das misst
# `tests/live_linkziel_dev.py`, indem es die ECHTE Klasse uebersetzt und
# AUSFUEHRT. Hier steht die Verdrahtung.
cs_ergebnis = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
               / "ResultWindow.cs").read_text(encoding="utf-8")
cs_linkziel = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
               / "LinkZiel.cs").read_text(encoding="utf-8")


def cs_nackt(s):
    """C#-Kommentare zeilenweise weg – ein Waechter, der seine eigene
    Begruendung liest, prueft nichts (Register, dreizehn belegte Faelle).
    Bewusst die schlichte Variante samt Positivkontrolle darunter: ein
    Zustandsautomat stolpert ueber verbatim-Literale und gibt den Text dann
    unveraendert zurueck – am 2026-09-09 genau so passiert."""
    return "\n".join(z for z in s.split("\n") if not z.lstrip().startswith("//"))


erg_code = cs_nackt(cs_ergebnis)
lz_code = cs_nackt(cs_linkziel)
check("Positivkontrolle: der Kommentar-Entferner hat wirklich gekuerzt",
      len(erg_code) < len(cs_ergebnis) and "RichTextBox" in erg_code)

# (a) Das Ausgabefeld kann ueberhaupt Links.
check("das Ausgabefeld ist eine RichTextBox (die TextBox konnte keine Links)",
      "new RichTextBox" in erg_code and "new TextBox" not in erg_code)
check("Linkerkennung ist eingeschaltet", "DetectUrls = true" in erg_code)
# ⚠ Ohne Zuhoerer ist der Link blau und TOT – die RichTextBox oeffnet nichts.
check("und der Klick ist verdrahtet (sonst ist der Link blau und wirkungslos)",
      "LinkClicked" in erg_code and "LinkOeffnen" in erg_code)

# (b) Geoeffnet wird NUR die gepruefte Adresse.
oeffner = cs_block(cs_ergebnis, "private void LinkOeffnen")
oeffner_code = cs_nackt(oeffner)
check("der Oeffner fragt LinkZiel.IstWeb", "LinkZiel.IstWeb" in oeffner_code)
check("⚠ und startet NUR die gepruefte Adresse (AbsoluteUri), nie den Rohtext",
      "adresse.AbsoluteUri" in oeffner_code
      and "ProcessStartInfo(ziel" not in oeffner_code)
check("bei Ablehnung wird gar nicht erst gestartet (frueher Ausstieg)",
      "return;" in oeffner_code and "Process.Start" in oeffner_code
      and oeffner_code.index("return;") < oeffner_code.index("Process.Start"))
# Eine stille Ablehnung waere von einem kaputten Fenster nicht zu unterscheiden.
check("eine Ablehnung SAGT es (Grund + Ausweg im Kopf des Fensters)",
      "Texte.LinkNichtGeoeffnet" in oeffner_code)
check("ein Fehlschlag beim Oeffnen wird ebenfalls gemeldet",
      "Texte.LinkFehler" in oeffner_code)

# (c) Die Regel steht in EINER Klasse – und die haengt an keiner Oberflaeche
#     (sonst waere sie nicht ausfuehrbar zu pruefen).
check("die Pruefung liegt in LinkZiel", "static class LinkZiel" in lz_code)
check("LinkZiel haengt an KEINER Oberflaeche (sonst nicht ausfuehrbar messbar)",
      not any(w in lz_code for w in ("Form", "Control", "System.Windows.Forms",
                                     "MessageBox", "RichTextBox")))
check("⚠ ERLAUBNISLISTE statt Sperrliste (was morgen dazukommt, ist draussen)",
      "UriSchemeHttp" in lz_code and "UriSchemeHttps" in lz_code)
# ⚠ HIER STAND EINMAL "IsFile/IsUnc ist zusaetzlich ausgeschlossen" – die Zeile
# im Code war NACHWEISLICH TOT (UNC und C:\… tragen in .NET das Schema `file`
# und scheitern schon an der Erlaubnisliste; ihr Entfernen aenderte keinen
# einzigen der 24 Live-Faelle). Sie ist deshalb raus, und diese Pruefung misst
# jetzt, dass sie nicht als Schein-Tiefenverteidigung zurueckkommt. Dass UNC
# WIRKLICH abgewiesen wird, misst `tests/live_linkziel_dev.py` ausgefuehrt.
check("keine tote Zweitpruefung (IsFile/IsUnc waere hier wirkungslos)",
      "IsUnc" not in lz_code and "IsFile" not in lz_code)
check("nur LinkZiel entscheidet – im Fenster steht keine zweite Schema-Regel",
      "UriScheme" not in erg_code)

# (d) Der Rest des Fensters bleibt, wie er war.
check("Kopieren funktioniert weiter", "Clipboard.SetText(_output.Text)" in erg_code)
check("das Feld bleibt schreibgeschuetzt", "ReadOnly = true" in erg_code)
# ⚠ HIER STAND "es wird NICHT formatiert". Das war der Ist-Zustand vom
# 2026-09-10 frueh und ist seit der Vorgabe „der MD-Parser wie im
# Browser-Plugin" falsch – ein Test, der einen Zustand festschreibt statt einer
# EIGENSCHAFT, meldet die Behebung als Fehler (Register).
# Geblieben ist die Zusage, die weiter gilt: KEIN selbst gebautes RTF.
check("die Anzeige baut kein RTF selbst (Fremdtext, Maskierung von \\ { })",
      ".Rtf" not in erg_code and "SelectedRtf" not in erg_code)

# (e) Texte in DE UND EN.
def _texteintrag_cs(name):
    """Die Deklaration bis zu ihrem Ende – NICHT ein Fenster fester Groesse:
    ein laengerer Text sprengt das sonst still, und der Waechter meldet einen
    Fehler, den es nicht gibt (beim ersten Lauf genau so passiert)."""
    i = cs_texte.find("public static string %s" % name)
    if i < 0:
        return ""
    j = cs_texte.find(");", i)
    k = cs_texte.find(";", i)
    ende = (j + 2) if 0 <= j <= k + 200 else (k + 1 if k >= 0 else len(cs_texte))
    return cs_texte[i:ende]


for _n in ("LinkGeoeffnet", "LinkNichtGeoeffnet", "LinkFehler"):
    _e = _texteintrag_cs(_n)
    # ⚠ `T("` als Muster ist zu starr: bei einem mehrzeiligen Aufruf steht nach
    # `T(` ein Umbruch. Geprueft wird die EIGENSCHAFT – Aufruf von T() mit zwei
    # Zeichenketten.
    check("Text %s ist zweisprachig hinterlegt (T(de, en))" % _n,
          "T(" in _e and _e.count('"') >= 4)
_lt = _texteintrag_cs("LinkNichtGeoeffnet")
check("die Absage nennt den Ausweg (kopieren), nicht nur das Verbot",
      "kopier" in _lt.lower() and "copy" in _lt.lower())

print("\n=== 13. Vorgabe-Fragen: was ein neuer Benutzer bekommt (2026-09-10) ===")
#
# VORGABE: "der Administrator kann Default-Menue-Eintraege definieren, die beim
# ersten Start uebernommen werden. Der Benutzer kann diese Defaults weiterhin
# anpassen." Das ist NICHT dasselbe wie eine gemeinsame Frage (die gehoert dem
# Administrator und ist fuer den Benutzer unveraenderlich) – deshalb ein
# eigener Topf `vorgaben`, der beim ersten Kontakt KOPIERT wird.
#
# ⚠ SANDKASTEN: das Modul schreibt sonst in data/ai_mouse_fragen.json des
#    laufenden Servers – ein Test, der die Fragen der Benutzer anfasst, ist
#    teurer als der Fehler, den er sucht.
import tempfile as _tf  # noqa: E402
import shutil as _sh    # noqa: E402

from backend import ai_mouse_fragen as amf  # noqa: E402

_SAND = Path(_tf.mkdtemp(prefix="amf-"))
_echt = amf._pfad()
amf._pfad = lambda: _SAND / "fragen.json"
if not str(amf._pfad()).startswith(str(_SAND)) or str(amf._pfad()) == str(_echt):
    print("ABBRUCH: Sandkasten nicht wirksam – der Lauf wuerde den echten Bestand aendern.")
    sys.exit(2)


def _titel(liste):
    return [e.get("titel") for e in liste]


# (a) Die Saat ist genau das, was der Betreiber vorgegeben hat – WOERTLICH.
SOLL = [
    ("Text erkennen (OCR)", "Agiere als OCR-System. Erkenne den Text"),
    ("extrahiere Adressdaten (OCR)", None),
    ("was ist das ?", None),
    ("Tabelle zusammenfassen", None),
    # Wortlaut nachgezogen 2026-09-10 ("link" -> "hyperlink", Vorgabe des
    # Betreibers). Der woertliche Vergleich BLEIBT richtig: er haelt fest, was
    # bestellt wurde – eine Pruefung gegen das Modul selbst waere trivial wahr.
    ("suche homepage",
     "suche die homepage der Adresse und zeige sie als klickbaren hyperlink an"),
    ("übersetze nach Deutsch", "Agiere als OCR-System. Übersetze den Text nach Deutsch"),
]
vorg = amf.vorgaben_liste()
check("es sind genau die sechs vorgegebenen Eintraege", len(vorg) == 6)
check("Titel und Reihenfolge stimmen",
      _titel(vorg) == [t for t, _ in SOLL])
for i, (t_soll, p_soll) in enumerate(SOLL):
    if p_soll is None or i >= len(vorg):
        continue
    check("Prompt woertlich uebernommen: %s" % t_soll, vorg[i].get("prompt") == p_soll)
check("der lange Adress-Prompt ist vollstaendig (nicht gekuerzt)",
      len(vorg) > 1 and "strukturierten Daten zurück" in vorg[1].get("prompt", "")
      and len(vorg[1].get("prompt", "")) < amf.PROMPT_MAX)


def _erste(liste):
    """Erster Eintrag oder ein leeres dict – NIE ungeprueft dereferenzieren:
    eine Gegenprobe, die den Lauf mit IndexError beendet, hinterlaesst keine
    Bilanzzeile und ist von "nicht gelaufen" nicht zu unterscheiden."""
    return liste[0] if liste else {}

# (b) Der neue Benutzer bekommt sie als EIGENE – das ist die Zusage.
l1 = amf.liste("neu.benutzer")
check("ein neuer Benutzer bekommt alle sechs", len(l1) == 6)
check("⚠ und zwar als EIGENE (aenderbar), nicht als gemeinsame",
      all((not e["gemeinsam"]) and e["darf_aendern"] for e in l1))
check("⚠ mit EIGENEN Kennungen (nicht denen der Vorgabe)",
      not ({e["id"] for e in l1} & {v["id"] for v in vorg}))

# (c) Was der Benutzer aendert, bleibt seins.
sicher(amf.speichern, "neu.benutzer", _erste(l1).get("id", ""), "Mein eigener Titel", "Mein Text")
l2 = amf.liste("neu.benutzer")
check("eine geaenderte Vorgabe bleibt geaendert", "Mein eigener Titel" in _titel(l2))
check("und die Vorgabe-Liste selbst ist unberuehrt",
      _titel(amf.vorgaben_liste()) == [t for t, _ in SOLL])

# (d) ⚠ Geloeschtes kommt NICHT zurueck (Marker je Benutzer).
for e in amf.liste("neu.benutzer"):
    amf.loeschen("neu.benutzer", e["id"])
check("nach dem Loeschen ALLER Fragen ist die Liste leer", amf.liste("neu.benutzer") == [])
check("⚠ und sie bleibt leer – die Vorgaben kommen nicht zurueck",
      amf.liste("neu.benutzer") == [])

# (e) ⚠ EINE NEUE VORGABE ERREICHT AUCH BESTANDSBENUTZER (Fix 2026-09-15).
#     Bis dahin stand hier das GEGENTEIL als Zusage – der Waechter hatte das
#     Symptom festgeschrieben und haette jede Behebung abgelehnt. Gemeldet mit
#     acht gepflegten Vorgaben und sechs Eintraegen im Menue.
vorher = len(amf.liste("bestand.benutzer"))          # legt ihn als Bestand an
amf.vorgabe_speichern("", "Ganz neue Vorgabe", "Text dazu")
check("die neue Vorgabe steht in der Vorlage", "Ganz neue Vorgabe" in _titel(amf.vorgaben_liste()))
_nach = _titel(amf.liste("bestand.benutzer"))
check("⚠ ein Bestandsbenutzer bekommt sie NACHTRAEGLICH",
      "Ganz neue Vorgabe" in _nach)
check("…und zwar GENAU EINMAL (kein Zuwachs bei jedem Abruf)",
      len(amf.liste("bestand.benutzer")) == vorher + 1)
check("ein WEITERER neuer Benutzer bekommt sie ebenfalls",
      "Ganz neue Vorgabe" in _titel(amf.liste("zweiter.benutzer")))
# ⚠ DIE GEGENRICHTUNG BLEIBT: geloescht ist geloescht.
_id = next((e["id"] for e in amf.liste("bestand.benutzer")
            if e["titel"] == "Ganz neue Vorgabe"), "")
check("Positivkontrolle: die Kopie ist zum Loeschen da", bool(_id))
sicher(amf.loeschen, "bestand.benutzer", _id)
check("⚠ und einmal geloescht kommt sie NICHT zurueck",
      "Ganz neue Vorgabe" not in _titel(amf.liste("bestand.benutzer")))
# Eine GEAENDERTE Vorgabe wirkt weiterhin nicht rueckwirkend.
_vid = [v["id"] for v in amf.vorgaben_liste() if v["titel"] == "Ganz neue Vorgabe"][0]
amf.vorgabe_speichern(_vid, "Umbenannt", "Text dazu")
check("eine UMBENANNTE Vorgabe kommt nicht als neue durch",
      "Umbenannt" not in _titel(amf.liste("bestand.benutzer")))

# (f) Der Altbestand der gemeinsamen Fragen wird EINMALIG geraeumt – und eine
#     danach angelegte gemeinsame Frage ueberlebt. Ohne den Marker waere die
#     Funktion "gemeinsame Frage" still kaputt.
d = amf._laden()
d["global_"] = [amf._neu("Alte gemeinsame", "Text")]
d.pop("_global_geraeumt", None)
amf._speichern(d)
amf.liste("dritter.benutzer")
check("der Altbestand der gemeinsamen Fragen wird geraeumt",
      not (amf._laden().get("global_") or []))
amf.speichern("admin.person", "", "Neue gemeinsame", "Text", gemeinsam=True, ist_admin=True)
check("⚠ eine DANACH angelegte gemeinsame Frage ueberlebt (Marker greift)",
      "Neue gemeinsame" in _titel(amf.liste("vierter.benutzer")))
check("und sie ist fuer einen normalen Benutzer NICHT aenderbar",
      all(e["darf_aendern"] is False
          for e in amf.liste("vierter.benutzer") if e["gemeinsam"]))

# (g) Pflege der Vorgaben.
v = amf.vorgabe_speichern("", "Zum Aendern", "Alt")
v2 = amf.vorgabe_speichern(v["id"], "Geaendert", "Neu")
check("Vorgabe aendern behaelt die Kennung", v2["id"] == v["id"])
check("und den neuen Text", v2["prompt"] == "Neu")
check("Loeschen meldet Erfolg", amf.vorgabe_loeschen(v["id"]) is True)
check("unbekannte Vorgabe: False (der Aufrufer antwortet 404)",
      amf.vorgabe_loeschen("gibtsnicht") is False)
check("leerer Titel wird abgewiesen",
      isinstance(sicher(amf.vorgabe_speichern, "", "  ", "Text"), amf.FragenFehler))
check("leerer Prompt wird abgewiesen",
      isinstance(sicher(amf.vorgabe_speichern, "", "Titel", "  "), amf.FragenFehler))
check("unbekannte Kennung beim Aendern wird abgewiesen (kein stilles Anlegen)",
      isinstance(sicher(amf.vorgabe_speichern, "abc123", "T", "P"), amf.FragenFehler))

# (h) Deckel: die Kopie darf die Grenze je Benutzer nicht sprengen.
d = amf._laden()
d["vorgaben"] = [amf._neu("V%d" % i, "P") for i in range(amf.MAX_JE_BENUTZER + 10)]
amf._speichern(d)
lv = amf.liste("deckel.benutzer")
check("beim Kopieren greift der Deckel je Benutzer",
      len(lv) <= amf.MAX_JE_BENUTZER + len(amf._laden().get("global_") or []))

_sh.rmtree(_SAND, ignore_errors=True)

# (i) Endpunkte + Oberflaeche.
import re as _re  # noqa: E402
_mq = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
for _r, _m in (("/api/ai-mouse/admin/vorgaben", "get"),
               ("/api/ai-mouse/admin/vorgaben", "post"),
               ("/api/ai-mouse/admin/vorgaben/{fid}", "delete")):
    check("Route %s (%s) vorhanden" % (_r, _m), ('app.%s("%s")' % (_m, _r)) in _mq)
# ⚠ require_local_auth und NICHT require_aimouse_access: dessen Freigabe kennt
# keinen Admin-Bypass – ein Administrator ohne eigene AI-Maus-Freigabe koennte
# die Vorgaben sonst nicht pflegen (gleiche Stelle wie beim Bereichs-Katalog).
_vb = _mq[_mq.find('@app.get("/api/ai-mouse/admin/vorgaben")'):]
_vb = _vb[:_vb.find("@app.get(\"/api/ai-mouse/admin/areas\")")]
# ⚠ OHNE KOMMENTARE UND DOCSTRINGS pruefen: die Begruendung im Rumpf nennt
# `require_aimouse_access` woertlich ("und NICHT ..."), und der Waechter las
# damit seine eigene Erklaerung – beim ersten Lauf genau so passiert
# (vierzehnter Fall dieser Klasse im Projekt).
_vb_code = "\n".join(z for z in _vb.split("\n")
                     if not z.lstrip().startswith("#"))
_vb_code = _re.sub(r'"""[\s\S]*?"""', "", _vb_code)
check("Positivkontrolle: Kommentare/Docstrings sind wirklich raus",
      len(_vb_code) < len(_vb) and "Depends(require_local_auth)" in _vb_code)
check("alle drei haengen an require_local_auth",
      _vb_code.count("Depends(require_local_auth)") == 3
      and "require_aimouse_access" not in _vb_code)
check("unbekannte Vorgabe beim Loeschen: 404 (nicht 403)",
      "status_code=404" in _vb)

_sh_html = (ROOT / "frontend" / "settings.html").read_text(encoding="utf-8")
_adm = (ROOT / "frontend" / "js" / "ai_mouse_admin.js").read_text(encoding="utf-8")
_app = (ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
_css = (ROOT / "frontend" / "css" / "style.css").read_text(encoding="utf-8")
_i18n = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")

check("der Container liegt im AI-Maus-Reiter", 'id="am-sect-vorg"' in _sh_html)
# ⚠ JEDE .kb-section des Reiters muss in der Klapp-Verdrahtung stehen – eine
# vergessene bleibt zugeklappt und laesst sich nicht oeffnen (der Kommentar in
# app.js warnt genau davor).
_tab = _sh_html[_sh_html.find('id="settings-tab-aimouse"'):]
_tab = _tab[:_tab.find('id="settings-tab-tracks"')]
_sekt = _re.findall(r'class="kb-section" id="([^"]+)"', _tab)
check("jede Sektion des Reiters ist klappbar verdrahtet",
      all(("'%s-hdr'" % s) in _app for s in _sekt))
check("die Liste wird beim Oeffnen des Reiters geladen",
      "vorgabenLaden" in _adm and "this.vorgabenLaden()" in _adm)
check("Loeschen fragt nach", "confirm(" in _adm and "amvorg.del_ask" in _adm)
check("der Muelleimer kommt aus JarvisIcons (Symbol-Semantik)",
      "JarvisIcons.trash()" in _adm)
# ⚠ KEIN ×-RUECKFALL an einem Loeschknopf: genau die Verwechslung, gegen die
# icons.js gebaut ist. Der Zweig war toter Code (icons.js liegt auf jeder Seite
# als erstes Skript) mit falscher Semantik – test_icon_semantik hat ihn gemeldet.
check("und ohne ×-Rueckfall (× heisst schliessen, nie loeschen)",
      "JarvisIcons.trash() : '×'" not in _adm)
# Ein Ladefehler darf die Liste nicht LEEREN – sonst haelt ein Administrator
# den Bestand fuer weg und legt alles neu an.
_lade = _adm[_adm.find("vorgabenLaden: function"):]
_lade = _lade[:_lade.find("vorgabenZeichnen: function")]
check("ein Ladefehler leert die Liste nicht",
      "setStatus('amvorg-status'" in _lade and "innerHTML" not in _lade)
check("Werte gehen per .value ins Formular (kein Interpolieren ins Markup)",
      "ti.value = v.titel" in _adm and 'value="' + "' + esc(v.titel)" not in _adm)
for _k in ("amvorg.h", "amvorg.intro", "amvorg.warn", "amvorg.new", "amvorg.empty",
           "amvorg.f_titel", "amvorg.f_prompt", "amvorg.saved", "amvorg.deleted",
           "amvorg.del_ask"):
    check("i18n %s in DE UND EN" % _k, _i18n.count("'%s'" % _k) >= 2)
def _i18n_wert(schluessel, ab=0):
    """Der WERT eines i18n-Schluessels ab Position `ab` – nicht die ganze Datei:
    ueber den Gesamttext gesucht ist fast jedes Wort trivial vorhanden, und die
    Gegenprobe biss nicht."""
    i = _i18n.find("'%s':" % schluessel, ab)
    if i < 0:
        return "", -1
    j = _i18n.find("\n", i)
    return _i18n[i:j if j > 0 else len(_i18n)], i


_w_de, _p_de = _i18n_wert("amvorg.warn")
_w_en, _ = _i18n_wert("amvorg.warn", _p_de + 10 if _p_de >= 0 else 0)
# ⚠ DIE ZUSAGE HAT SICH AM 2026-09-15 GEDREHT: eine NEUE Vorgabe erreicht jetzt
# jeden, eine GEAENDERTE weiterhin nur Neulinge. Der Hinweis muss die Grenze
# benennen – vorher versprach er das Gegenteil und schickte den Administrator
# auf eine Wirkung, die nicht kommt.
check("der Hinweis (DE) nennt die Grenze: GEAENDERT wirkt nicht rueckwirkend",
      "nderte" in _w_de and "ckwirkend" in _w_de)
check("der Hinweis (EN) ebenso",
      "changed" in _w_en and "retroactively" in _w_en)
_i_de, _pi = _i18n_wert("amvorg.intro")
_i_en, _ = _i18n_wert("amvorg.intro", _pi + 10 if _pi >= 0 else 0)
check("die Einleitung (DE) sagt, dass NEUE Vorgaben auch spaeter ankommen",
      "auch sp" in _i_de)
check("die Einleitung (EN) ebenso", "later on" in _i_en)
check("Positivkontrolle: es sind zwei VERSCHIEDENE Texte (DE und EN gefunden)",
      bool(_w_de) and bool(_w_en) and _w_de != _w_en)
check("CSS: min-width am Textteil (sonst schiebt ein langer Prompt die Knoepfe raus)",
      _re.search(r"\.am-vorg-main\s*\{[^}]*min-width:\s*0", _css) is not None)
check("CSS: die Karte fasst das Formular ein (overflow hidden)",
      _re.search(r"\.am-vorg-card\s*\{[^}]*overflow:\s*hidden", _css) is not None)

print("\n=== 14. Rechtsziehen: Taste statt Erkennung (2026-09-10) ===")
#
# FRAGE: "wenn beim Rechtsklick ein ziehbares Objekt unter der Maus liegt, dann
# Drag bevorzugen und KEIN Lasso – sinnvoll machbar?" ERKENNEN: nein. Ziehbarkeit
# ist kein Zustand, den man abfragen kann; UIA-`IsDraggable` implementiert kaum
# eine Anwendung; `LVM_HITTEST` hilft beim modernen Explorer nicht mehr. Und der
# LL-Hook muss innerhalb `LowLevelHooksTimeout` (300 ms) zurueck – ein
# UIA-Aufruf kann ihn stillschweigend aushaengen lassen.
# UMGESETZT ist deshalb eine MODIFIKATORTASTE: sie reicht den Rechtsklick
# durch, statt ihn fuer die Geste zu nehmen.
#
# ⚠ Die ENTSCHEIDUNG selbst wird nicht hier geprueft, sondern AUSGEFUEHRT in
#    `tests/live_gestentaste_dev.py` (dort steht das .NET SDK). Hier steht die
#    Verdrahtung durch die Einstellungs-Kette.
cs_hook = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Input"
           / "MouseGestureHook.cs").read_text(encoding="utf-8")
cs_gtaste = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Input"
             / "GestenTaste.cs").read_text(encoding="utf-8")
cs_nm = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Interop"
         / "NativeMethods.cs").read_text(encoding="utf-8")
cs_appset = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration"
             / "AppSettings.cs").read_text(encoding="utf-8")
cs_sw = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
         / "SettingsWindow.cs").read_text(encoding="utf-8")

hook_code = cs_nackt(cs_hook)
check("Positivkontrolle: der Kommentar-Entferner hat gekuerzt",
      len(hook_code) < len(cs_hook) and "WM_RBUTTONDOWN" in hook_code)

# (a) Die Taste wird im DOWN geprueft – und zwar VOR dem Zurueckhalten.
down = hook_code[hook_code.find("case NativeMethods.WM_RBUTTONDOWN"):]
down = down[:down.find("case NativeMethods.WM_MOUSEMOVE")]
check("die Taste wird beim Druecken geprueft", "TasteGehalten(Durchreichen)" in down)
check("⚠ und ZWINGEND vor dem Zurueckhalten des Klicks",
      down.find("TasteGehalten(Durchreichen)") < down.find("_pressWithheld = true"))
# ⚠ Bliebe `_pressWithheld` stehen, verschluckte der spaetere BUTTONUP den
#   Klick des Benutzers – er waere dann ganz weg.
zweig = down[down.find("TasteGehalten(Durchreichen)"):]
zweig = zweig[:zweig.find("InjectionGuard")]
check("⚠ der Durchreich-Zweig setzt _pressWithheld ausdruecklich auf false",
      "_pressWithheld = false" in zweig)
check("und reicht den Klick durch (break, kein return 1)",
      "break;" in zweig and "return (IntPtr)1" not in zweig)

# (b) GetAsyncKeyState, nicht GetKeyState.
check("⚠ GetAsyncKeyState (GetKeyState liest die Warteschlange DIESES Threads)",
      "GetAsyncKeyState" in cs_nm and "GetKeyState(" not in cs_nm)
check("nur das HOHE Bit zaehlt (das niedrige heisst 'war mal gedrueckt')",
      "0x8000" in cs_nackt(cs_hook))
check("die drei Tasten sind seitenunabhaengig (VK_CONTROL/VK_MENU/VK_SHIFT)",
      all(v in cs_nm for v in ("VK_CONTROL", "VK_MENU", "VK_SHIFT")))

# (c) Vorgabe und fail-safe-Richtung.
check("AppSettings-Vorgabe ist ctrl (nicht none)",
      'RightDragKey { get; set; } = "ctrl"' in cs_appset)
tray_code = cs_nackt(cs_tray)
umsetz = tray_code[tray_code.find("private static GestenTaste GestenTasteAus"):]
umsetz = umsetz[:umsetz.find("private void ApplySettings")]
# ⚠ HIER STAND `"_ => GestenTaste.Strg" in umsetz` – also die SCHREIBWEISE.
# Seit die Umsetzung eine je Feld verschiedene Vorgabe nimmt (2026-09-10),
# heisst der Zweig `_ => vorgabe`, und die Pruefung meldete einen Fehler, den
# es nicht gibt. Gemessen wird die EIGENSCHAFT; AUSGEFUEHRT belegt es
# `tests/live_tastenaus_dev.py` (dort ergibt "quatsch" nachweislich Strg).
check("ein UNBEKANNTER gespeicherter Wert ergibt Strg, nicht Keine",
      "GestenTaste vorgabe = GestenTaste.Strg" in umsetz and "_ => vorgabe," in umsetz)
check('"none" bleibt waehlbar (Verhalten wie vorher)', '"none" => GestenTaste.Keine' in umsetz)

# (d) Die Kette: gespeichert, gelesen, beim Start UND beim Speichern gesetzt.
cs_store = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration"
            / "ConfigStore.cs").read_text(encoding="utf-8")
check("wird in die Registry geschrieben", 'k.SetValue("RightDragKey"' in cs_store)
check("und wieder gelesen", 'Lies(k, "RightDragKey")' in cs_store)
check("ein LEERER gespeicherter Wert laesst die Vorgabe stehen",
      "if (rdk.Length > 0)" in cs_store)
# ⚠ AUCH HIER STAND DIE SCHREIBWEISE. Seit es zwei entgegengesetzte
# Tastenfelder gibt, laeuft beides ueber `TastenAus` – die Eigenschaft ist
# „der Hook bekommt seine Tasten an beiden Stellen aus der Aufloesung",
# nicht „dort steht dieser eine Ausdruck".
check("beim Start wird der Hook damit gesetzt",
      "TastenAus(_settings)" in tray_code)
check("⚠ und beim Speichern der Einstellungen ebenfalls (sonst erst nach Neustart)",
      "(_hook.GesteVerlangt, _hook.Durchreichen) = TastenAus(settings);" in tray_code)

# (e) Oberflaeche: Pulldown, Werte-Reihenfolge, Texte.
sw_code = cs_nackt(cs_sw)
check("der Dialog hat ein Auswahlfeld", "_rightDrag" in sw_code and "AddRow" in sw_code)
check("es wird gespeichert", "RightDragKey = _RD_WERTE[" in sw_code)
# ⚠ Drift: Reihenfolge der Anzeige muss zur Werteliste passen, sonst speichert
#   das Feld etwas anderes, als dasteht.
check("Werteliste in der Reihenfolge des Pulldowns",
      '["none", "ctrl", "alt", "shift"]' in sw_code)
i_items = sw_code.find("_rightDrag.Items.AddRange")
zeile = sw_code[i_items:sw_code.find("\n", i_items)]
check("die Anzeige beginnt mit 'aus' und nennt dann Strg, Alt, Umschalt",
      "RdKeine" in zeile and zeile.find("Strg") < zeile.find("Alt") < zeile.find("RdUmschalt"))
check("unbekannter Wert zeigt Strg an (wie im Tray)", "rd >= 0 ? rd : 1" in sw_code)
for _n in ("RechtsziehTaste", "RdKeine", "RdUmschalt"):
    _e = _texteintrag_cs(_n)
    check("Text %s ist zweisprachig" % _n, "T(" in _e and _e.count('"') >= 4)

# (f) Die Begruendung steht am Code – sonst untersucht das jemand erneut.
check("die Datei erklaert, warum eine Erkennung NICHT geht (UIA/Timeout)",
      "IsDraggable" in cs_hook and "LowLevelHooksTimeout" in cs_hook)
check("und warum gerade Strg die Vorgabe ist", "Umschalt" in cs_gtaste
      and "erweiterte" in cs_gtaste.lower())

# ══════════════════════════════════════════════════════════════════════════
# 15. Markdown im Ergebnisfenster + KEIN harter UI-Text mehr (2026-09-10)
#
# Gemeldet: „ich moechte doch den MD parser (wie im browser plugin) im
# Ergebnisfenster" und „die Menues sind immer noch nicht i18n: 'copy image to
# clipboard' und 'Save Image as'".
#
# ⚠ „IMMER NOCH" IST DER GRUND FUER DIE REGEL WEITER UNTEN. Zwei Eintraege
# nachzutragen loest den Fall nicht: gemessen standen SIEBZEHN Literale hart
# im Code, und `Texte.Kopieren`/`Texte.Schliessen` gab es sogar schon – sie
# waren nur nie verdrahtet. Eine gepflegte Liste im Waechter waere beim
# naechsten Knopf wieder unvollstaendig.
# ══════════════════════════════════════════════════════════════════════════
print("\n--- 15. Markdown-Parser + i18n ---")

cs_md   = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "Markdown.cs").read_text(encoding="utf-8")
cs_tray = (ROOT / "ai-mouse" / "src" / "AiMouse" / "TrayApplicationContext.cs").read_text(encoding="utf-8")
md_code   = cs_nackt(cs_md)
tray_code = cs_nackt(cs_tray)
check("Positivkontrolle: der Kommentar-Entferner hat auch hier gekuerzt",
      len(md_code) < len(cs_md) and "ZuZeilen" in md_code)

# (a) Die zwei gemeldeten Eintraege.
check("'Bild in die Zwischenablage' kommt aus der Texttabelle",
      "ToolStripMenuItem(Texte.BildKopieren)" in tray_code)
check("'Bild speichern unter' kommt aus der Texttabelle",
      "ToolStripMenuItem(Texte.BildSpeichern)" in tray_code)
check("der Dateifilter des Speichern-Dialogs ebenfalls",
      "Filter = Texte.PngFilter" in tray_code)

# (b) DIE REGEL: kein UI-Literal ohne Texte./T().
#
# Gesucht wird an den Stellen, die einen Text ANZEIGEN. Ausnahmen stehen
# EINZELN und begruendet – eine Sammelfreigabe waere das Ende der Regel.
UI_STELLE = re.compile(
    r"(ToolStripMenuItem\(|MessageBox\.Show\(|ShowBalloonTip\(|\bText\s*=|\bTitle\s*="
    r"|\.Filter\s*=|ToolTipText\s*=)")
LITERAL = re.compile(r'"([^"\\]{2,}?)"')
AUSNAHMEN = {
    # Schriftname – kein Anzeigetext, sondern eine Systemressource.
    "Segoe UI",
    # Prompts gehen an das MODELL, nicht an den Benutzer.
    "Act as an OCR system. Extract all visible text from this image precisely without added commentary.",
    "Describe the contents and key visual elements of this image in detail.",
    "Analyze the error message or code shown in this snippet and propose a solution.",
}
harte = []
for _f in sorted((ROOT / "ai-mouse" / "src" / "AiMouse").rglob("*.cs")):
    if "obj" in _f.parts:
        continue
    for _i, _z in enumerate(cs_nackt(_f.read_text(encoding="utf-8")).split("\n"), 1):
        if not UI_STELLE.search(_z):
            continue
        for _lit in LITERAL.findall(_z):
            if _lit in AUSNAHMEN or not re.search(r"[A-Za-zÄÖÜäöü]", _lit):
                continue
            # Ein Format-Literal ist erlaubt, SOLANGE sein Inhalt aus der
            # Tabelle kommt: $"{Texte.Marke} — {Texte.TrayHinweis}".
            if "Texte." in _z:
                continue
            harte.append("%s:%d %r" % (_f.name, _i, _lit[:48]))
check("REGEL: kein Oberflaechentext steht hart im Code (%s)"
      % ("keiner" if not harte else " | ".join(harte[:6])), not harte)
check("Positivkontrolle: die Regel sieht die UI-Stellen ueberhaupt",
      UI_STELLE.search('var x = new ToolStripMenuItem("Test");') is not None)

# (c) Die Marke wird nicht abgeschrieben.
_marke_hart = [z for z in tray_code.split("\n") if '"AI Mouse"' in z]
check("kein festes \"AI Mouse\" mehr im Tray-Code", not _marke_hart)
check("das Ergebnisfenster nennt die Marke aus der Tabelle",
      "Texte.Marke" in erg_code and '"AI Mouse' not in erg_code)
check("die Marke kommt aus den Einstellungen, nicht aus einer Konstante",
      "settings.Marke" in cs_texte and "_marke" in cs_texte)
check("und faellt auf den einkompilierten Wert zurueck, nie auf leer",
      "Vorgaben.Marke" in cs_texte)

# (d) Der Parser – und die DRIFT-SCHRANKE zum Browser-Plugin.
#
# ⚠ DAS IST DER KERN DIESER PRUEFUNG: „wie im Browser-Plugin" ist eine
# Zusage ueber die REGEL, nicht ueber das Ergebnis. Laufen die beiden
# Ausdruecke auseinander, deutet dieselbe Antwort in Jira und in der AI-Maus
# verschieden – und niemand koennte erklaeren warum.
_pop = (ROOT / "browser-addon" / "popup.js").read_text(encoding="utf-8")
_m = re.search(r"const _FETT_RE = /(.+?)/;", _pop)
check("die Fett-Regel des Plugins ist auffindbar", _m is not None)
if _m:
    _js = _m.group(1)
    _cs = re.search(r'new\(@"(.+?)",', md_code)
    check("die Regel ist zeichengleich zum Plugin (%s)" % _js,
          _cs is not None and _cs.group(1) == _js)
check("der Parser liegt UI-frei (auf dem Bauserver ausfuehrbar)",
      "Form" not in md_code and "RichTextBox" not in md_code
      and "using System.Windows.Forms" not in cs_md)
check("das Fenster benutzt ihn", "Markdown.ZuZeilen" in erg_code)
# ⚠ NICHT auf das VORKOMMEN von `SelectionFont` pruefen – das bleibt wahr,
# wenn jemand dort pauschal `normal` zuweist (Gegenprobe war damit zahnlos).
# Gemessen wird die EIGENSCHAFT: die Schrift haengt am LAUF.
_sf = [z for z in erg_code.split("\n") if "SelectionFont =" in z and "Fett" in z]
check("die Schriftwahl haengt am Lauf, nicht pauschal am Normalfont", bool(_sf))
check("und die Fettschrift ist aus dem Normalfont abgeleitet",
      "new Font(normal, FontStyle.Bold)" in erg_code)
check("Fehlermeldungen werden NICHT gedeutet (kein Markdown vom Server)",
      "markdown: false" in erg_code)
check("die Antwort schon", "markdown: true" in erg_code)

# ⚠ `.Handle` ERZWINGT die Handle-Erzeugung – beim ersten Fuellen gibt es
# noch keines, und ein erzwungener Aufbau waere eine Nebenwirkung ohne
# Gegenwert.
check("das Flackerschutz-Handle wird nicht erzwungen",
      "IsHandleCreated" in erg_code)
check("die Zeichenzahl zaehlt den ANGEZEIGTEN Text (ohne die Sternchen)",
      "Texte.Zeichen(_output.TextLength)" in erg_code)

# (e) Die eingebauten Fragen folgen einem Sprachwechsel.
check("Defaults ist ein Ausdruckskoerper, kein einmaliger Initialisierer",
      re.search(r"Defaults\s*=>", cs_prompt_item := (ROOT / "ai-mouse" / "src" / "AiMouse"
                / "Configuration" / "PromptItem.cs").read_text(encoding="utf-8")) is not None)
check("und ihre Titel kommen aus der Tabelle", "Texte.FrageOcr" in cs_prompt_item)
check("der Prompt bleibt englisch (er geht an das Modell)",
      "Act as an OCR system" in cs_prompt_item)

# (f) Alle neuen Texte zweisprachig.
for _n in ("BildKopieren", "BildSpeichern", "PngFilter", "WarteAufModell",
           "AnfrageFehlgeschlagen", "InZwischenablage", "AufnahmeFehler",
           "ZwischenablageBelegt", "SpeichernFehler", "OeffnenFehler",
           "UnerwarteterFehler", "FrageOcr", "FrageBeschreiben", "FrageFehler"):
    _e = _texteintrag_cs(_n)
    check("Text %s ist zweisprachig" % _n, "T(" in _e and _e.count('"') >= 4)

# ══════════════════════════════════════════════════════════════════════════
# 16. Halten ohne Bewegung -> Rechtsziehen statt Lasso (2026-09-10)
#
# Vorgabe: „wenn ich die rechte Maustaste gedrueckt halte ohne sie zu bewegen
# (an das entsprechende Windows timeout anpassen) soll geprueft werden, ob ein
# dragable Object unterhalb vom Mauszeiger liegt … wenn ja, dann kein Lasso
# ziehen sondern object drag starten".
#
# ⚠ WAS SICH GEGENUEBER DEM 2026-09-10 FRUEH GEAENDERT HAT: der Einwand gegen
# eine Erkennung war der 300-ms-Deckel des Hook-Callbacks. Der gilt fuer einen
# TIMER nicht – deshalb ist die Erkennung jetzt moeglich. Die anderen zwei
# Einwaende bestehen weiter und stehen als Begruendung am Code: Ziehbarkeit ist
# kein abfragbarer Zustand, und UIA `IsDragPatternAvailable` implementiert
# kaum jemand. Es ist also eine HEURISTIK, und sie faellt im Zweifel auf NEIN.
# ══════════════════════════════════════════════════════════════════════════
print("\n--- 16. Halten -> Rechtsziehen ---")

_in = ROOT / "ai-mouse" / "src" / "AiMouse" / "Input"
cs_regel = (_in / "ZiehbarRegel.cs").read_text(encoding="utf-8")
cs_pruef = (_in / "ZiehbarPruefer.cs").read_text(encoding="utf-8")
cs_sysw = (_in / "SystemWerte.cs").read_text(encoding="utf-8")
cs_hook2 = (_in / "MouseGestureHook.cs").read_text(encoding="utf-8")
cs_reply = (_in / "InputReplay.cs").read_text(encoding="utf-8")
regel_code, pruef_code = cs_nackt(cs_regel), cs_nackt(cs_pruef)
sysw_code, hook2_code = cs_nackt(cs_sysw), cs_nackt(cs_hook2)
check("Positivkontrolle: der Kommentar-Entferner hat gekuerzt",
      len(pruef_code) < len(cs_pruef) and "ElementFromPoint" in pruef_code)

# (a) ⚠ DER TEUERSTE PUNKT DER GANZEN AUFGABE: GUIDs und vtable-Positionen.
#     Ein `[ComImport]`-Interface mit falscher Reihenfolge UEBERSETZT
#     FEHLERFREI und ruft zur Laufzeit die falsche Funktion – der Absturz
#     kaeme erst am Arbeitsplatz. Die Werte sind aus `UIAutomationClient.idl`
#     (Windows SDK) verifiziert.
for name, guid in (("IUIAutomation", "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"),
                   ("IUIAutomationElement", "d22108aa-8ac5-49a5-837b-37bbb3d7591e"),
                   ("CUIAutomation", "ff48dba4-60ef-4201-aa87-54103eef594e")):
    check("GUID von %s ist die aus der SDK-IDL" % name, guid in pruef_code)

def _vtable(quelle, interface):
    """Methodennamen in DEKLARATIONSreihenfolge – das IST die vtable."""
    # ⚠ PRAEFIX-FALLE: `find("interface IUIAutomation")` trifft
    #   `IUIAutomationElement` zuerst, wenn das im Quelltext oben steht – der
    #   Waechter meldete damit einen Fehler, den es nicht gab. Dieselbe Klasse
    #   wie `share_1` in `share_10` (Register). Also auf Wortgrenze suchen.
    m = re.search(r"\binterface\s+" + re.escape(interface) + r"\b(?!\w)", quelle)
    if m is None:
        return []
    i = m.start()
    j = quelle.find("{", i)
    tiefe, k = 1, j + 1
    while k < len(quelle) and tiefe:
        if quelle[k] == "{":
            tiefe += 1
        elif quelle[k] == "}":
            tiefe -= 1
        k += 1
    return re.findall(r"\b(\w+)\s*\([^)]*\)\s*;", quelle[j:k])

_vt_a = _vtable(pruef_code, "IUIAutomation")
check("ElementFromPoint steht an vtable-Position 5 (SDK-IDL)",
      len(_vt_a) >= 5 and _vt_a[4] == "ElementFromPoint")
_vt_e = _vtable(pruef_code, "IUIAutomationElement")
check("GetCurrentPropertyValue steht an Position 8 (SDK-IDL)",
      len(_vt_e) >= 8 and _vt_e[7] == "GetCurrentPropertyValue")
# ⚠ Je weiter hinten die Methode liegt, desto mehr Platzhalter muessen exakt
#   stimmen. Deshalb bewusst 8 statt 19 (get_CurrentControlType).
check("und `get_CurrentControlType` wird bewusst NICHT benutzt (Position 19)",
      "CurrentControlType" not in pruef_code)
check("die Herkunft der Werte steht am Code",
      "UIAutomationClient.idl" in cs_pruef)

# (b) Die Regel ist von COM getrennt – sonst waere sie nicht messbar.
check("die Entscheidung liegt COM-frei in ZiehbarRegel",
      "ComImport" not in regel_code and "Marshal" not in regel_code)
check("und der Pruefer benutzt sie, statt selbst zu entscheiden",
      "ZiehbarRegel.IstZiehbar" in pruef_code)

# (c) Fail-safe: im Zweifel KEIN Drag.
# ⚠ NICHT auf das VORKOMMEN von `ergebnis = false` pruefen: das steht auch
# als Initialisierung da und bleibt bei jeder Sabotage stehen (Gegenprobe war
# damit zahnlos). Gemessen wird die EIGENSCHAFT: der catch-Zweig setzt false.
# ⚠ Geschnitten wird ueber die Klammerbilanz: "bis zum naechsten })" reichte seit
# dem Umbau auf den Dauer-Worker (2026-09) bis in fremden Code, und die Sabotage
# blieb unbemerkt. Gemeint ist der catch-Zweig, der den UIA-Proxy verwirft.
_catchblock = next((k for k in (cs_block(pruef_code[m.start():], "catch")
                                for m in re.finditer(r"\bcatch\b", pruef_code))
                    if "automation = null" in k), "")
check("der catch-Zweig der Abfrage setzt 'nicht ziehbar'",
      re.search(r"(?<!\w)ergebnis = false;", _catchblock) is not None
      and "ergebnis = true" not in _catchblock)
check("Positivkontrolle: der catch-Block wurde ueberhaupt gefunden",
      len(_catchblock) > 20)
# ⚠ HIER STAND `"Join(grenze)" in pruef_code` – eine Pruefung auf die
#   SCHREIBWEISE, und sie hat am 2026-09-14 den Fix als Fehler gemeldet.
#   Gemeint war nie ein bestimmter Aufruf, sondern die EIGENSCHAFT: die
#   COM-Arbeit laeuft nicht auf dem Aufrufer-Thread, und der Aufrufer wartet
#   nur begrenzt. Genau so steht es jetzt da – nur eben mit einem
#   wiederverwendeten Worker statt eines Threads je Abfrage (das alte
#   `Join(grenze)` liess jeden haengenden Thread stehen und machte den Prozess
#   am Ende unbeendbar; Abschnitt 28).
check("die Abfrage laeuft nicht auf dem Aufrufer-Thread",
      "SetApartmentState" in pruef_code)
check("und der Aufrufer wartet nur mit Zeitgrenze",
      re.search(r"\b(Join|WaitOne)\(\s*grenze\s*\)", pruef_code) is not None)
check("der COM-Thread ist ein Hintergrund-Thread (er blockiert kein Beenden)",
      "IsBackground = true" in pruef_code)
# ⚠ Ohne STA kein COM.
check("STA, weil COM es verlangt", "ApartmentState.STA" in pruef_code)

# (d) Die Systemwerte – ausdrueckliche Vorgabe „an das Windows timeout anpassen".
check("die Verweilzeit kommt von Windows (SPI_GETMOUSEHOVERTIME)",
      "SPI_GETMOUSEHOVERTIME" in sysw_code)
check("die Zieh-Toleranz ebenfalls (SM_CXDRAG/SM_CYDRAG)",
      "SM_CXDRAG" in sysw_code and "SM_CYDRAG" in sysw_code)
# ⚠ Eine Verweilzeit von 0 hiesse „sofort durchreichen" – dann gaebe es das
#   Lasso praktisch nicht mehr, und niemand koennte sich erklaeren warum.
check("eine unbrauchbare Verweilzeit wird begrenzt, nicht uebernommen",
      "Clamp" in sysw_code and "VerweilVorgabe" in sysw_code)
check("und eine Toleranz von 0 ebenso", "x > 0 ? x : 4" in sysw_code)

# (e) Die Verdrahtung im Hook.
check("der Halte-Timer laeuft auf dem UI-Thread (WinForms-Timer)",
      "System.Windows.Forms.Timer" in hook2_code)
check("er startet beim Druecken", "_halten.Start();" in hook2_code)
check("Bewegung ueber die Toleranz beendet ihn",
      "SystemWerte.UeberToleranz" in hook2_code and "_halten.Stop();" in hook2_code)
# ⚠ Zwischen Timer-Start und Ablauf kann der Benutzer losgelassen haben oder
#   zu ziehen begonnen haben – ohne diese Pruefung wuerde mitten in ein
#   laufendes Lasso hinein ein Klick injiziert.
check("der Zustand wird beim Ablauf ERNEUT geprueft",
      "!_pressWithheld || _isDragging || _durchgereicht" in hook2_code)
# ⚠ Erst den Zustand umstellen, DANN injizieren: der injizierte Druck laeuft
#   durch denselben Hook und muss dort schon als "gehoert der Anwendung"
#   ankommen.
_i1 = hook2_code.find("_durchgereicht = true;")
_i2 = hook2_code.find("InputReplay.SendRightDown()")
check("erst Zustand umstellen, dann injizieren", 0 < _i1 < _i2)
check("es wird NUR gedrueckt, nicht auch losgelassen",
      "SendRightDown" in cs_reply and "SendRightDown" in hook2_code)
check("  … und SendRightDown schickt wirklich nur ein DOWN",
      cs_nackt(cs_reply).split("SendRightDown")[1].split("}")[0].count("RIGHTUP") == 0)
# ⚠ Scheitert die Injektion, ist der Klick des Benutzers VERLOREN.
check("eine gescheiterte Injektion wird gemeldet und zurueckgedreht",
      "_durchgereicht = false;" in hook2_code and "ReplayFailed?.Invoke(fehler)" in hook2_code)
check("ein laufender Auswahlrahmen wird abgeraeumt",
      "Durchgereicht" in cs_nackt(cs_tray) and "_overlay.EndSelection()" in cs_nackt(cs_tray))
check("der Pruefer ist als Delegat gesetzt (Hook bleibt ohne UIA testbar)",
      "LiegtObjektUnter" in hook2_code and "Func<Point, bool>" in hook2_code)
check("und im Tray mit einer Zeitgrenze verdrahtet",
      "ZiehbarPruefer.LiegtObjektUnter" in cs_nackt(cs_tray)
      and "FromMilliseconds" in cs_nackt(cs_tray))
check("der Timer wird beim Aufraeumen gestoppt",
      "_halten.Stop();" in hook2_code and "_halten.Dispose();" in hook2_code)

# (f) Die Begruendung steht am Code – sonst untersucht das jemand erneut.
check("die Datei erklaert, warum es eine HEURISTIK ist",
      "Heuristik" in cs_regel or "HEURISTIK" in cs_regel)
check("und warum im Zweifel NICHT gezogen wird",
      "fail-safe" in cs_regel.lower() or "FAIL-SAFE" in cs_regel)

# ══════════════════════════════════════════════════════════════════════════
# 17. Rechte Taste nur mit Sondertaste (Vorgabe 2026-09-10)
#
# „baue einen Schalter unter exe Einstellungen ein, der dem User ermoeglicht
# zu entscheiden, ob er die rechte Taste nur in Verbindung einer Sondertaste
# verwenden will (ALT oder STRG oder ...)".
#
# ⚠ DAS IST DIE UMKEHRUNG DER BESTEHENDEN EINSTELLUNG, und darin liegt die
# ganze Schwierigkeit: `RightDragKey` heisst „die Geste nimmt jeden Klick,
# ausser mit dieser Taste", `GestureKey` heisst „der Klick gehoert der
# Anwendung, ausser mit dieser Taste". Beide gleichzeitig ergeben keinen Sinn –
# dieselbe Taste koennte zweierlei bedeuten.
# ══════════════════════════════════════════════════════════════════════════
print("\n--- 17. Geste nur mit Sondertaste ---")

cs_app = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration"
          / "AppSettings.cs").read_text(encoding="utf-8")
cs_cfg = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Configuration"
          / "ConfigStore.cs").read_text(encoding="utf-8")
app_code, cfg_code = cs_nackt(cs_app), cs_nackt(cs_cfg)
tray_code2, sw2 = cs_nackt(cs_tray), cs_nackt(cs_sw)
hook3 = cs_nackt((ROOT / "ai-mouse" / "src" / "AiMouse" / "Input"
                  / "MouseGestureHook.cs").read_text(encoding="utf-8"))

# (a) Die Einstellung selbst.
check("die Einstellung existiert", "GestureKey" in app_code)
# ⚠ VORGABE LEER = wie bisher. Alles andere waere eine abschaltende Aenderung:
#   nach dem Update haette niemand mehr ein Lasso, ohne etwas getan zu haben.
check("Vorgabe ist LEER (Verhalten wie bisher)",
      'GestureKey { get; set; } = string.Empty;' in app_code)
check("sie wird gelesen und geschrieben",
      'Lies(k, "GestureKey")' in cfg_code and 'SetValue("GestureKey"' in cfg_code)

# (b) Der Hook.
check("der Hook kennt die Gestentaste", "GesteVerlangt" in hook3)
check("ohne gehaltene Taste gehoert der Klick der Anwendung",
      "GesteVerlangt != GestenTaste.Keine && !TasteGehalten(GesteVerlangt)" in hook3)
# ⚠ Der teure Fehler: bliebe `_pressWithheld` stehen, verschluckte der spaetere
#   BUTTONUP den Klick des Benutzers.
_i_g = hook3.find("GesteVerlangt != GestenTaste.Keine")
_i_w = hook3.find("_pressWithheld = false;", _i_g)
_i_b = hook3.find("break;", _i_g)
check("  … und nichts bleibt zurueckgehalten", 0 < _i_w < _i_b)
# ⚠ Die Reihenfolge ist Semantik: mit Gestentaste ist Durchreichen bedeutungslos.
check("die Gestentaste wird VOR der Durchreich-Taste geprueft",
      0 < _i_g < hook3.find("TasteGehalten(Durchreichen)"))

# (c) DIE AUFLOESUNG – die eine Stelle.
check("es gibt eine gemeinsame Aufloesung", "TastenAus" in tray_code2)
check("und sie wird beim Setzen benutzt",
      "(_hook.GesteVerlangt, _hook.Durchreichen) = TastenAus(settings);" in tray_code2)
# ⚠ AUCH DER KONSTRUKTOR – sonst gaelte die Aufloesung erst nach dem ersten
#   Speichern, und bis dahin koennten beide gleichzeitig aktiv sein.
check("auch der Konstruktor geht darueber, nicht daran vorbei",
      "TastenAus(_settings)" in tray_code2)
check("kein direktes GestenTasteAus(RightDragKey) mehr am Hook",
      "Durchreichen = GestenTasteAus(" not in tray_code2)
# ⚠ Die Vorgaben sind ENTGEGENGESETZT und beide fallen auf das BISHERIGE
#   Verhalten zurueck – ein Tippfehler darf weder das Lasso abschalten noch
#   Windows' Right-Drag.
check("die Gestentaste faellt bei Unbekanntem auf 'Keine'",
      "GestenTasteAus(s.GestureKey, GestenTaste.Keine)" in tray_code2)
check("die Durchreich-Taste weiterhin auf 'Strg'",
      "_ => vorgabe," in tray_code2 and "GestenTaste vorgabe = GestenTaste.Strg" in tray_code2)

# (d) Der Dialog.
check("der Dialog hat ein Auswahlfeld dafuer", "_gesteTaste" in sw2)
check("es steht VOR der Durchreich-Taste (die haengt davon ab)",
      0 < sw2.find("Texte.GesteTaste, _gesteTaste")
      < sw2.find("Texte.RechtsziehTaste, _rightDrag"))
check("es wird gespeichert", "GestureKey = _RD_WERTE[" in sw2)
check("und belegt", "s.GestureKey" in sw2)
# ⚠ GESPERRT MIT BEGRUENDUNG STATT VERBORGEN (Projektregel): ein Feld, das je
#   nach Einstellung verschwindet, ist von einem fehlenden nicht zu
#   unterscheiden.
check("die Durchreich-Taste wird gesperrt, wenn eine Gestentaste gilt",
      "_rightDrag.Enabled = !mitGeste;" in sw2)
check("  … und der Grund steht daneben",
      "_rdHinweis.Text = mitGeste ? Texte.RdGesperrt" in sw2)
check("  … sie wird NICHT versteckt",
      "_rightDrag.Visible = false" not in sw2)
# ⚠ Sofort, nicht erst beim Speichern – sonst steht die Sperre erst da, wenn
#   der Dialog schon zu ist.
check("die Sperre folgt der Auswahl sofort",
      "SelectedIndexChanged += (_, _) => TastenfelderAbgleichen();" in sw2)
check("und gilt schon beim Oeffnen",
      sw2.count("TastenfelderAbgleichen()") >= 3)
# ⚠ Unbekanntes zeigt hier 0 („keine"), beim anderen Feld 1 („Strg").
check("das Feld zeigt bei Unbekanntem 'keine' an", "gk >= 0 ? gk : 0" in sw2)

# (e) Texte zweisprachig.
for _n in ("GesteTaste", "GkKeine", "RdGesperrt"):
    _e = _texteintrag_cs(_n)
    check("Text %s ist zweisprachig" % _n, "T(" in _e and _e.count('"') >= 4)

# ══════════════════════════════════════════════════════════════════════════
# 18. Nach einem Update wird die EXE NEU GEBAUT (gemeldet 2026-09-10)
#
# „trotz update ist auf ECHT noch eine alte exe" – zutreffend und GEMESSEN:
# Code `c875336` von 12:59, EXE von 06:04.
#
# ⚠ URSACHE: der Neubau haing ausschliesslich an den HAUSWERTEN
# (`Vorgaben.cs`). Beide Wege fragten nur, ob IRGENDEINE Anwendung da ist –
# `paket_vorhanden()` im Backend, `liegt_bereit()` im Bootstrap. Ein `git pull`
# mit neuem Quelltext loeste damit NICHTS aus. Auf DEV fiel es nie auf, weil
# dort nach jeder Aenderung von Hand gebaut wurde.
#
# Dieselbe Fehlerklasse wie beim Root-Broker: „ein Fix, der still nicht
# ankommt". Und dieselbe Loesung: die ZEIT vergleichen, nicht eine Version.
# ══════════════════════════════════════════════════════════════════════════
print("\n--- 18. Neubau nach Update ---")

cs_am = (ROOT / "backend" / "ai_mouse.py").read_text(encoding="utf-8")
sh_bau = (ROOT / "deploy" / "ai_mouse_build.sh").read_text(encoding="utf-8")
py_main = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")

check("es gibt eine Aktualitaets-Pruefung", "def bau_noetig(" in cs_am)
check("sie vergleicht die ZEIT, nicht eine Version",
      "st_mtime" in cs_am and "quellen_stand" in cs_am)
# ⚠ `obj/` und `bin/` MUESSEN ausgenommen sein: dort liegen die Ergebnisse des
#   letzten Baus, die per Definition juenger sind als die EXE – ohne die
#   Ausnahme waere JEDER Dienststart ein Neubau.
check("obj/ und bin/ sind ausgenommen (sonst Dauerbau)",
      '"obj" in datei.parts' in cs_am and '"bin" in datei.parts' in cs_am)
check("und im Bauskript ebenso",
      "-name obj -o -name bin" in sh_bau and "-prune" in sh_bau)
# ⚠ FAIL-SAFE IST „NICHT NOETIG" – ein Bau bei jedem Start waere teurer als
#   eine Anwendung, die einen Tag alt ist.
check("unlesbarer Quellstand baut NICHT (fail-safe)",
      "if quellen <= 0:\n        return False" in cs_am)
check("eine FEHLENDE Anwendung wird trotzdem immer gebaut",
      "if not paket_vorhanden():\n        return True" in cs_am)

# Beide Wege benutzen sie – einer allein waere die halbe Reparatur.
check("der Dienststart prueft die Aktualitaet",
      "if not ai_mouse.bau_noetig():" in py_main)
check("  … und nicht mehr nur die Existenz",
      "if ai_mouse.paket_vorhanden():\n                return" not in py_main)
check("der Download-Weg ebenfalls",
      "if not bau_noetig() and not erzwingen:" in cs_am)
check("und der Bootstrap ueber --pruefen",
      "aktuell()" in sh_bau and "    aktuell\n}" in sh_bau)

# ⚠ „veraltet" und „fehlt" sind ZWEI Befunde – wer bei vorhandener Datei
#   „NICHT vorhanden" liest, sucht am falschen Ende.
check("die Meldung unterscheidet veraltet von fehlend",
      "veraltet (Quelltext ist neuer)" in sh_bau)

# ⚠ UND JETZT AUSGEFUEHRT. Die Pruefungen oben lesen nur den Quelltext – ein
# `return False` ganz oben in `bau_noetig` macht alles tot, und sie blieben
# gruen (Gegenprobe war damit zahnlos). Gemessen wird die EIGENSCHAFT.
import tempfile as _tf  # noqa: PLC0415

with _tf.TemporaryDirectory(prefix="baunoetig-") as _t:
    _t = Path(_t)
    (_t / "ai-mouse" / "src" / "AiMouse" / "obj").mkdir(parents=True)
    (_t / "vendor" / "ai-mouse").mkdir(parents=True)
    _q = _t / "ai-mouse" / "src" / "AiMouse" / "Program.cs"
    _e = _t / "vendor" / "ai-mouse" / "AiMouse.exe"
    _q.write_text("// quelle", encoding="utf-8")
    _e.write_bytes(b"MZ" + b"\0" * 100)

    _alt_w, _alt_e = am._projekt_wurzel, am.exe_pfad
    _alt_p, _alt_b = am.paket_vorhanden, am.bau_noetig
    am._projekt_wurzel = lambda: _t
    am.exe_pfad = lambda: _e
    am.paket_vorhanden = lambda: _e.is_file()
    # ⚠ DIE ECHTE Funktion, nicht den Stub aus Abschnitt 5.
    am.bau_noetig = _ECHT_BAU_NOETIG
    try:
        import os as _o
        # (1) EXE juenger als die Quelle -> kein Bau
        _o.utime(_q, (1000, 1000))
        _o.utime(_e, (2000, 2000))
        check("AUSGEFUEHRT: aktuelle EXE -> kein Bau noetig", am.bau_noetig() is False)

        # (2) Quelle juenger -> Bau. ⚠ DER GEMELDETE FALL.
        _o.utime(_q, (3000, 3000))
        check("AUSGEFUEHRT: Quelltext neuer -> Bau noetig", am.bau_noetig() is True)

        # (3) obj/ ist ausgenommen – sonst waere JEDER Start ein Neubau.
        _o.utime(_q, (1000, 1000))
        _ob = _t / "ai-mouse" / "src" / "AiMouse" / "obj" / "x.cs"
        _ob.write_text("// artefakt", encoding="utf-8")
        _o.utime(_ob, (9000, 9000))
        check("AUSGEFUEHRT: obj/ loest KEINEN Bau aus", am.bau_noetig() is False)

        # (4) keine EXE -> immer bauen
        _e.unlink()
        check("AUSGEFUEHRT: fehlende EXE -> Bau noetig", am.bau_noetig() is True)
    finally:
        am._projekt_wurzel, am.exe_pfad = _alt_w, _alt_e
        am.paket_vorhanden, am.bau_noetig = _alt_p, _alt_b

# ══════════════════════════════════════════════════════════════════════════
# 19. Bildschirm-Zoom > 100 %% (gemeldet 2026-09-10)
#
# „Felder werden unvollstaendig und abgeschnitten angezeigt".
#
# ⚠ DIE URSACHE IST EINE KETTE AUS DREI TEILEN – jeder fuer sich sieht richtig
# aus, erst zusammen ergeben sie den Fehler:
#   1. `app.manifest` deklariert PerMonitorV2 → Windows streckt das Fenster
#      NICHT mehr (kein Bitmap-Stretching als Notnagel).
#   2. `AutoScaleMode.Font` braucht `AutoScaleDimensions` als Referenz – die
#      setzt sonst der Designer. Diese Fenster sind von Hand gebaut, der Wert
#      blieb (0,0), der Faktor damit 1.0: es wurde NICHT skaliert.
#   3. Die Schrift skaliert trotzdem – `new Font("Segoe UI", 9f)` ist in PUNKT
#      angegeben, und Punkt→Pixel haengt an der DPI.
# ⇒ groessere Schrift in unveraenderten Kaesten.
# ══════════════════════════════════════════════════════════════════════════
print("\n--- 19. Zoom ueber 100 Prozent ---")

_ui = ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
_manifest = (ROOT / "ai-mouse" / "src" / "AiMouse" / "app.manifest").read_text(encoding="utf-8")

# (a) Die Voraussetzung, aus der die Pflicht folgt.
check("das Manifest deklariert PerMonitorV2 (die App skaliert selbst)",
      "PerMonitorV2" in _manifest)

# (b) DIE REGEL: jedes Dialogfenster skaliert nach DPI – mit Referenzwert.
#
# ⚠ ALS REGEL UEBER ALLE FENSTER, nicht als Liste: ein kuenftiges Fenster
#   faellt damit von selbst auf. Die Ausnahme steht EINZELN und begruendet.
_AUSNAHMEN = {
    # ⚠ SelectionOverlay arbeitet mit den PHYSISCHEN Pixelkoordinaten des
    #   Maus-Hooks. Wuerde es skaliert, laege der Auswahlrahmen neben dem
    #   Zeiger – und der aufgenommene Ausschnitt waere ein anderer als der
    #   markierte. `AutoScaleMode.None` ist dort Absicht.
    "SelectionOverlay.cs",
}
_fenster = []
for _f in sorted(_ui.glob("*.cs")):
    _q = cs_nackt(_f.read_text(encoding="utf-8"))
    if ": Form" not in _q:
        continue
    _fenster.append(_f.name)
    if _f.name in _AUSNAHMEN:
        check("%s ist ausgenommen und sagt es (AutoScaleMode.None)" % _f.name,
              "AutoScaleMode.None" in _q)
        continue
    check("%s skaliert nach DPI" % _f.name, "AutoScaleMode.Dpi" in _q)
    # ⚠ OHNE REFERENZWERT IST DER FAKTOR UNDEFINIERT – genau daran lag es.
    check("  … und hat den Referenzwert 96 dpi",
          "AutoScaleDimensions = new SizeF(96F, 96F)" in _q)
check("Positivkontrolle: es wurden ueberhaupt Fenster gefunden (%d)" % len(_fenster),
      len(_fenster) >= 3)
# ⚠ `Font` ist hier die falsche Betriebsart: bei fest gesetzter Punktgroesse
#   ergibt der Schriftvergleich immer 1.0.
check("kein Fenster benutzt mehr AutoScaleMode.Font",
      not any("AutoScaleMode.Font" in cs_nackt((_ui / n).read_text(encoding="utf-8"))
              for n in _fenster))

# (c) Textfelder mit Fliesstext duerfen keine feste Hoehe haben – sonst
#     schneiden sie die zweite Zeile ab, sobald die Schrift waechst.
_sw = cs_nackt((_ui / "SettingsWindow.cs").read_text(encoding="utf-8"))
check("der Status-Kasten waechst mit (AutoSize + Mindesthoehe)",
      "AutoSize = true," in _sw and "MinimumSize = new Size(0, 52)" in _sw)
check("  … und hat keine feste Hoehe mehr", "Height = 52," not in _sw)
check("der Sperr-Hinweis ebenfalls", "Height = 30," not in _sw)
_mk = cs_nackt((_ui / "Marken.cs").read_text(encoding="utf-8"))
check("der Markenkopf waechst mit", "AutoSize = true" in _mk and "Height = 38," not in _mk)


# ── Abschnitt 20: der Verweiltimer und der Bild-Knopf (2026-09-10) ──────────
# Gemeldet: „ziehen funktioniert trotz Rechtsklick und kurz warten nicht mehr in
# 100 % der Versuche" – und dazu der Wunsch nach einem Kopier-Knopf fuer den
# untersuchten Ausschnitt.
print("\n── Verweiltimer und Bild-Knopf ──")

_hook_roh = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Input"
             / "MouseGestureHook.cs").read_text(encoding="utf-8")
_hook = cs_nackt(_hook_roh)
check("Positivkontrolle: der Hook wurde gelesen und gekuerzt",
      len(_hook) < len(_hook_roh) and "WM_RBUTTONDOWN" in _hook)

# (a) ⚠ DER KERN DES FEHLERS: eine kleine Bewegung darf den Verweiltimer
#     ZURUECKSETZEN, nicht abbrechen. Abgebrochen gehoert er erst, wenn das
#     Lasso wirklich beginnt – dazwischen liegt das Fenster 4..8 px, in dem
#     vorher GAR NICHTS mehr passierte.
_bew = _hook[_hook.index("case NativeMethods.WM_MOUSEMOVE"):
             _hook.index("case NativeMethods.WM_RBUTTONUP")]
check("eine Bewegung startet den Verweiltimer NEU",
      "_halten.Stop();" in _bew and "_halten.Start();" in _bew)
check("  … gemessen gegen die letzte RUHEPOSITION, nicht den Druckpunkt",
      "UeberToleranz(_haltenAnker, point)" in _bew
      and "UeberToleranz(_start, point)" not in _bew)
check("  … und der Anker wird dabei nachgezogen", "_haltenAnker = point;" in _bew)
# Die Gegenrichtung: sobald ein Rahmen entsteht, ist Objektziehen vom Tisch.
_ab_lasso = _bew[_bew.index("_isDragging = true;"):]
check("erst das beginnende Lasso beendet das Halten",
      "_halten.Stop();" in _ab_lasso)

# (b) Der Anker muss beim Druecken gesetzt werden – ein Feld, das nur im
#     Bewegungszweig geschrieben wird, traegt beim ersten Ablauf (0,0).
_down = _hook[_hook.index("case NativeMethods.WM_RBUTTONDOWN"):
              _hook.index("case NativeMethods.WM_MOUSEMOVE")]
check("der Anker wird beim Druecken gesetzt", "_haltenAnker = point;" in _down)

# (c) Geprueft wird, wo der Klick ANKOMMT: `SendRightDown` injiziert an der
#     aktuellen Zeigerposition, und das ist die Ruheposition.
_halten_fn = _hook[_hook.index("private void HaltenAbgelaufen"):]
check("die Ziehbar-Pruefung fragt die Ruheposition ab",
      "pruefer(_haltenAnker)" in _halten_fn and "pruefer(_start)" not in _halten_fn)

# (d) Der Bild-Knopf im Antwortfenster.
_rw_roh = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
           / "ResultWindow.cs").read_text(encoding="utf-8")
_rw = cs_nackt(_rw_roh)
check("das Fenster hat einen Knopf fuer den Ausschnitt",
      "_bildButton" in _rw and "Texte.BildKopierenKnopf" in _rw)
check("er ist zunaechst gesperrt und wird mit dem Bild freigegeben",
      "public void BildUebernehmen(Bitmap bild)" in _rw
      and "_bildButton.Enabled = true;" in _rw)
# ⚠ LEBENSDAUER: das Fenster besitzt das Bitmap und gibt es frei.
check("das Fenster gibt den Ausschnitt beim Schliessen frei",
      "_bild?.Dispose();" in _rw[_rw.index("OnFormClosed"):])
check("  … und auch, wenn es beim Uebergeben schon zu ist (kein Leck)",
      # Am Block gemessen: bis `ShowAnswer` geschnitten zaehlte auch die Pruefung
      # in `KopfHinweis` mit, und der fehlende Schutz fiel nicht auf.
      re.search(r"if \(IsDisposed\)\s*\{\s*bild\.Dispose\(\);\s*return;",
                cs_block(_rw, "public void BildUebernehmen(Bitmap bild)")) is not None)
# ⚠ ERFOLG UND FEHLSCHLAG SIND BEIDE EINE AUSKUNFT.
_bk = _rw[_rw.index("private void BildKopieren"):]
check("Erfolg wird gemeldet", "Texte.BildInZwischenablage" in _bk)
check("  … und ein Fehlschlag ebenfalls", "Color.Firebrick" in _bk)

# (e) Der Aufrufer darf das Bitmap NICHT mehr sofort freigeben.
_tray = cs_nackt((ROOT / "ai-mouse" / "src" / "AiMouse"
                  / "TrayApplicationContext.cs").read_text(encoding="utf-8"))
check("der Aufrufer uebergibt den Ausschnitt ans Fenster",
      "window.BildUebernehmen(capture);" in _tray)
check("  … und gibt ihn nicht mehr selbst frei (kein `using (capture)`)",
      "using (capture)" not in _tray)

# (f) EINE Stelle fuer die Zwischenablage – zwei liefen auseinander.
_zw = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui"
       / "Zwischenablage.cs").read_text(encoding="utf-8")
check("es gibt eine gemeinsame Kopier-Stelle", "public static string? BildSetzen" in _zw)
_alle_cs = [p for p in (ROOT / "ai-mouse" / "src").rglob("*.cs") if "obj" not in p.parts]
_setimage = [p.name for p in _alle_cs
             if "Clipboard.SetImage" in cs_nackt(p.read_text(encoding="utf-8"))]
check("und NUR dort steht ein SetImage (%s)" % ", ".join(_setimage) if _setimage
      else "und NUR dort steht ein SetImage",
      _setimage == ["Zwischenablage.cs"])

# (g) Zwei Kopier-Knoepfe muessen sagen, was sie kopieren.
_txt = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization"
        / "Texte.cs").read_text(encoding="utf-8")
check("der Textknopf heisst nicht mehr blosss 'Kopieren'",
      'T("Text kopieren", "Copy text")' in _txt)
check("  … und die Rueckmeldung nennt den Gegenstand",
      'T("Text in die Zwischenablage kopiert.' in _txt
      and 'T("Bild in die Zwischenablage kopiert.' in _txt)
check("beide neuen Texte gibt es in DE und EN",
      '"Copy image"' in _txt and '"Image copied to clipboard."' in _txt)


# ─────────────────────────────────────────────────────────────────────────────
print("\n[21] Version 1.0.0 und Selbstaktualisierung (2026-09-11; Austausch im Betrieb seit 2026-10-22)")
# ─────────────────────────────────────────────────────────────────────────────
_proj = (ROOT / "ai-mouse" / "src" / "AiMouse" / "AiMouse.csproj").read_text(
    encoding="utf-8")

check("die csproj traegt eine <Version>",
      bool(re.search(r"<Version>\s*[0-9]+(\.[0-9]+)*\s*</Version>", _proj)))
# ⚠ `quelltext_version()`: gefragt ist, ob die csproj GELESEN wird.
# `klient_version()` beantwortet seit 2026-09-14 eine andere Frage – was der
# Server AUSLIEFERT – und schweigt, solange ein Bau aussteht. Das trifft hier
# regelmaessig zu: ein frueherer Abschnitt dieses Waechters schreibt
# `Vorgaben.cs` und macht den Quelltext damit neuer als die EXE. Mit
# `klient_version()` meldete die Pruefung dann einen Fehler, den es nicht gibt.
check("quelltext_version() liest sie und liefert 1.0.0 oder mehr",
      re.fullmatch(r"[0-9]+(\.[0-9]+){1,3}", am.quelltext_version() or "") is not None)

# ⚠ EINE QUELLE: eine Backend-Konstante waere eine Kopie, und eine Kopie, die
# driftet, erzeugt hier eine UPDATE-SCHLEIFE (Server behauptet eine Version,
# die die EXE nicht hat -> jeder Arbeitsplatz laedt sie immer wieder).
_am_code = "\n".join(
    z for z in (ROOT / "backend" / "ai_mouse.py").read_text(
        encoding="utf-8").split("\n") if not z.lstrip().startswith("#"))
check("Kommentar-Filter greift (Positivkontrolle)",
      "def klient_version" in _am_code and "UPDATE-SCHLEIFE" not in _am_code)
check("die Version steht NICHT zusaetzlich als Backend-Konstante",
      not re.search(r"^[A-Z_]*VERSION[A-Z_]*\s*=\s*[\"'][0-9]", _am_code,
                    re.MULTILINE))
check("quelltext_version liest die csproj (keine zweite Fassung)",
      "AiMouse.csproj" in _am_code and "<Version>" in _am_code)


def _py_nurcode(name):
    """Rumpf einer Funktion aus ai_mouse.py OHNE Docstring und Kommentare.

    ⚠ OHNE DAS LIEST DER WAECHTER SEINE EIGENE BEGRUENDUNG: der Docstring von
    `klient_version` erklaert den Unterschied zu `quelltext_version` und nennt
    beide Namen dutzendfach – eine Textsuche waere damit trivial wahr
    (Register, vierzehnter Fall). `ast.unparse` gibt genau den Code zurueck.
    """
    baum = ast.parse(quelle)
    for k in ast.walk(baum):
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name == name:
            kopie = copy.deepcopy(k)
            if (kopie.body and isinstance(kopie.body[0], ast.Expr)
                    and isinstance(kopie.body[0].value, ast.Constant)
                    and isinstance(kopie.body[0].value.value, str)):
                kopie.body.pop(0)
            return ast.unparse(kopie)
    return ""


# ⚠ UND `klient_version` LIEST SIE NICHT. Sie beantwortet die andere Frage –
# was im PAKET liegt – und holt sie aus der Anwendung selbst. Stuende hier
# wieder die csproj, waere die Drift (Quelltext ausgerollt, EXE noch alt)
# zurueck, und mit ihr die Update-Schleife vom 2026-09-14.
_kv_code = _py_nurcode("klient_version")
check("Positivkontrolle: der Schnitt hat Docstring und Kommentare entfernt",
      _kv_code.startswith("def klient_version")
      and "Update-Schleife" not in _kv_code and len(_kv_code) < 400)
check("klient_version nimmt die Version aus der ausgelieferten Anwendung",
      "exe_version()" in _kv_code and "quelltext_version" not in _kv_code)
# ⚠ UND NICHT MEHR AN EINEN RIEGEL GEHAENGT. Genau der hat am 2026-09-14 die
# Anzeige unter „Anwendung holen" erschlagen: `bau_noetig()` ist nach jedem
# Rollout wahr (auf ECHT 59 Minuten lang), und die Kachel nannte in dieser Zeit
# GAR KEINE Version, waehrend der Knopf daneben ein Paket auslieferte.
check("und haengt nicht mehr an `bau_noetig()` (die Anzeige blieb sonst leer)",
      "bau_noetig" not in _kv_code)

# ⚠ Eine Versionserhoehung MUSS einen Neubau ausloesen – sonst liefert der
# Server eine Nummer, die die EXE nicht traegt. Die csproj muss deshalb im
# Quellen-Scan liegen.
check("`.csproj` zaehlt in quellen_stand() (Neubau bei Versionswechsel)",
      '".csproj"' in _am_code and "quellen_stand" in _am_code)

_main_code = "\n".join(
    z for z in (ROOT / "backend" / "main.py").read_text(
        encoding="utf-8").split("\n") if not z.lstrip().startswith("#"))
check("health liefert klient_version",
      '"klient_version": ai_mouse.klient_version()' in _main_code)

# ── Der Client ───────────────────────────────────────────────────────────────
_upd = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Update"
        / "Aktualisierung.cs").read_text(encoding="utf-8")


def _cs_nurcode21(s):
    """Ganze Kommentarzeilen raus – `//`, `///` UND Blockkommentare.

    ⚠ DIE BLOCKKOMMENTARE GEHOEREN DAZU: die Begruendungen in
    `Aktualisierung.cs` stehen ueberwiegend in `/* … */` und nennen die
    Bausteine woertlich („fragen, 66 MB laden, tauschen"). Ein Filter nur fuer
    `//` liesse den Waechter seine eigene Erklaerung lesen.
    """
    return "\n".join(z for z in s.split("\n")
                     if not z.lstrip().startswith(("//", "/*", "*")))


def _schnitt21(text, anfang, ende):
    """Der Text von ``anfang`` bis vor ``ende`` – LEER, wenn ``anfang`` fehlt.

    ⚠ NICHT `text[text.find(a):]`: fehlt der Anker, ist find -1, und der
    Schnitt waere der GANZE Text – jede Pruefung darauf trivial wahr.
    """
    i = text.find(anfang)
    if i < 0:
        return ""
    j = text.find(ende, i + len(anfang)) if ende else -1
    return text[i:j] if j >= 0 else text[i:]


_upd_code = _cs_nurcode21(_upd)
check("Kommentar-Filter greift (Positivkontrolle, Update-Modul)",
      "internal static bool Austauschen" in _upd_code
      and "Man-in-the-Middle" not in _upd_code
      and "SCHLEIFEN-BREMSE" in _upd and "SCHLEIFEN-BREMSE" not in _upd_code)

# ⚠ DER EIGENE PFAD DARF NICHT UEBER Assembly.Location KOMMEN: bei
# PublishSingleFile ist das ein LEERER String, und dann findet der Austausch
# seine eigene Datei nicht.
check("der eigene Pfad kommt aus Environment.ProcessPath",
      "Environment.ProcessPath" in _upd_code
      and "Assembly.Location" not in _upd_code)

# ⚠ Versionen als ZAHLEN und auf vier Teile normiert – sonst ist "1.0.0"
# kleiner als "1.0.0.0" und jeder Start loest ein Update aus, das nichts
# aendert (Endlosschleife), bzw. "0.10.0" gilt als aelter als "0.9.0".
check("Versionsvergleich ueber Version.TryParse, nicht als Text",
      "Version.TryParse" in _upd_code)
check("  … und auf vier Teile normiert",
      "Normiert" in _upd_code and "Math.Max" in _upd_code)

# ⚠ DEN ZWEIG ISOLIEREN, nicht das Vorkommen zaehlen: `return false` steht in
# diesem Modul mehrfach, die Gegenprobe ("unbekannte Version loest ein Update
# aus") blieb deshalb gruen. Gemessen wird, was NACH der Bedingung kommt.
_izweig = _schnitt21(_upd_code, "IsNullOrWhiteSpace(ziel)", "TryParse")
check("eine unbekannte Serverversion tut NICHTS (fail-safe)",
      bool(_izweig) and "return false;" in _izweig
      and "return true;" not in _izweig)

# ── Der Austausch (seit 1.0.13 im LAUFENDEN Betrieb, wie im
#    STT-Support-Assistenten) ─────────────────────────────────────────────
# ⚠ DIE REIHENFOLGE IST DIE SICHERUNG: die laufende Datei erst umbenennen,
# dann die neue an ihre Stelle – und bei Fehlschlag ZURUECKNEHMEN. Ohne die
# Ruecknahme bliebe gar keine EXE stehen; die Anwendung waere weg.
_aus = _schnitt21(_upd_code, "internal static bool Austauschen",
                  "public static bool NeueFassungStarten")
_i_weg = _aus.find("File.Move(exe, alt")
_i_hin = _aus.find("File.Move(neu, exe")
_i_rueck = _aus.find("File.Move(alt, exe")
check("Austausch: die laufende Fassung wird umbenannt, nicht geloescht",
      _i_weg >= 0 and "File.Delete(exe" not in _aus)
check("Austausch: erst weg, dann hin",
      0 <= _i_weg < _i_hin)
check("Austausch: ein Fehlschlag wird ZURUECKGENOMMEN",
      0 <= _i_hin < _i_rueck)

# ⚠ BEIM PROGRAMMSTART WIRD NICHTS MEHR EINGEWECHSELT. Der Zweischritt hat
# nicht getragen (Endlosschleife, nie gestartete Fassung, liegengebliebene
# Altdatei) – kehrt er zurueck, gibt es wieder ZWEI Stellen, an denen getauscht
# wird, und eine davon ist ohne Windows nicht messbar.
check("es gibt keinen Einwechsel beim Programmstart mehr",
      "BeimStartEinwechseln" not in _upd_code
      and "NeueFassungLiegtBereit" not in _upd_code)

_hol = _schnitt21(_upd_code, "public static async Task<string> PruefenUndHolenAsync", "")
_i_probe = _hol.find("schreibprobe")
_i_frage = _hol.find("nachfragen(")
_i_laden = _hol.find("paketHolen(")
_i_tausch = _hol.find("Austauschen(exe, neu)")
check("Positivkontrolle: der Hol-Ablauf ist geschnitten",
      _i_probe >= 0 and _i_frage >= 0 and _i_laden >= 0 and _i_tausch >= 0)
# ⚠ ERST FRAGEN, DANN LADEN: wer nein sagt, soll keine 66 MB bezahlen – und
# ein Austausch ohne Zustimmung schliesst ein offenes Ergebnisfenster.
check("die Rueckfrage kommt VOR dem Download",
      0 <= _i_frage < _i_laden)
check("  … und ein Nein beendet den Ablauf",
      re.search(r"if\s*\(\s*!\s*await\s+nachfragen\(\s*ziel\s*\)"
                r"(?:\.ConfigureAwait\(false\))?\s*\)\s*\{"
                r"[^}]*return\s+\"abgelehnt\"\s*;", _hol) is not None)
# ⚠ Nach einem „Ja" am Schreibrecht zu scheitern ist die schlechteste
# Reihenfolge: der Benutzer hat zugestimmt, und es passiert nichts.
check("Schreibrecht wird VOR der Rueckfrage geprueft",
      0 <= _i_probe < _i_frage)
# ⚠ DIE ZUWEISUNG pruefen, nicht das Vorkommen von ".teil": der Name steht
# auch im `catch`-Block (Aufraeumen).
check("zuerst in eine Nebendatei, dann umbenennen, dann tauschen",
      "string teil = exe + TeilSuffix;" in _hol
      and 0 <= _hol.find("File.Move(teil, neu") < _i_tausch)
check("eine zu kleine Datei wird verworfen, nicht eingetauscht",
      0 <= _hol.find("new FileInfo(teil).Length < 1_000_000") < _i_tausch)
check("nur ein gelungener Austausch meldet `Eingewechselt`",
      re.search(r"if\s*\(\s*!\s*Austauschen\(exe,\s*neu\)\s*\)\s*\{[^}]*return\s+\"",
                _hol) is not None
      and 0 <= _i_tausch < _hol.find("return Eingewechselt;"))
# ⚠ DIESE KLASSE STARTET NICHTS UND BEENDET NICHTS: den Neustart macht der
# Aufrufer, weil nur er die Einzelinstanz-Sperre und das Tray-Symbol kennt.
check("das Holen startet nichts neu und beendet nichts",
      "Process.Start" not in _hol and "Application.Exit" not in _hol
      and "Environment.Exit" not in _hol)
_neust = _schnitt21(_upd_code, "public static bool NeueFassungStarten",
                    "public static async Task<string> PruefenUndHolenAsync")
check("der Neustart startet die Datei unter dem EIGENEN Pfad",
      "string exe = EigenerPfad;" in _neust
      and "Process.Start(new ProcessStartInfo(exe)" in _neust)

_prog = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Program.cs").read_text(
    encoding="utf-8")
_prog_code = _cs_nurcode21(_prog)
_starten = _schnitt21(_prog_code, "private static void Starten()",
                      "private static void ReportFatal")
# ⚠ DAS AUFRAEUMEN DER `.alt` laeuft bei JEDEM Start, hinter der Sperre und
# vor dem ersten Fenster.
check("Rueckstand wird beim Start aufgeraeumt, hinter der Einzelinstanz-Sperre",
      0 <= _starten.find("new Mutex(") < _starten.find(
          "Aktualisierung.RueckstandAufraeumen();")
      < _starten.find("EnableVisualStyles"))
check("  … und nur von der ERSTEN Instanz",
      re.search(r"if\s*\(\s*isOnlyInstance\s*\)\s*\{\s*"
                r"Aktualisierung\.RueckstandAufraeumen\(\);", _starten) is not None)
check("Program.cs wechselt beim Start nichts mehr ein",
      "BeimStartEinwechseln" not in _prog_code
      and "NeueFassungLiegtBereit" not in _prog_code)

_tray_u = _cs_nurcode21(cs_tray)
check("die Pruefung haengt an der Stelle, an der eine Sitzung existiert",
      "_ = AktualisierungPruefenAsync();" in _tray_u)
# ⚠ NICHT ABGEWARTET: Rueckfrage und Download duerfen das Fragenmenue nicht
# aufhalten.
check("die Pruefung wird NICHT abgewartet",
      "await AktualisierungPruefenAsync()" not in _tray_u)
_ap = _schnitt21(_tray_u, "private async Task AktualisierungPruefenAsync",
                 "private Task<bool> AktualisierungNachfragenAsync")
check("Positivkontrolle: der Pruef-Ablauf ist geschnitten",
      "PruefenUndHolenAsync(" in _ap and len(_ap) < 6000)
# ⚠ STILL BEI FEHLSCHLAG: ein Fehler beim Pruefen oder Laden meldet nichts –
# der EINZIGE Kontakt zum Benutzer ist die Rueckfrage.
check("Fehlschlaege beim Pruefen melden dem Benutzer nichts",
      "MessageBox" not in _ap and "ShowBalloonTip" not in _ap
      and "ShowTrayError" not in _ap)
check("die Rueckfrage ist der Nachfrage-Rueckruf",
      re.search(r"PruefenUndHolenAsync\(\s*serverVersion\s*,\s*"
                r"AktualisierungNachfragenAsync\s*,", _ap) is not None)
check("neu gestartet wird NUR nach `Eingewechselt`",
      re.search(r"if\s*\(\s*ergebnis\s*==\s*Aktualisierung\.Eingewechselt\s*\)"
                r"\s*\{\s*BeginInvokeOnOwner\(NachAktualisierungNeuStarten\);",
                _ap) is not None
      and _ap.count("NachAktualisierungNeuStarten") == 1)
# ⚠ EIN RIEGEL: jeder Klick auf „Fragen erneut laden" laeuft hier vorbei –
# zwei Rueckfragen uebereinander, zwei Downloads auf dieselbe Datei.
check("nur eine Pruefung zur Zeit (Riegel, im finally geoeffnet)",
      "Interlocked.Exchange(ref _aktualisierungLaeuft, 1) != 0" in _ap
      and re.search(r"finally\s*\{\s*Interlocked\.Exchange\(ref "
                    r"_aktualisierungLaeuft,\s*0\);", _ap) is not None)
_nf = _schnitt21(_tray_u, "private Task<bool> AktualisierungNachfragenAsync",
                 "private void NachAktualisierungNeuStarten")
check("die Rueckfrage ist Ja/Nein, und nur Ja zaehlt",
      "MessageBoxButtons.YesNo" in _nf
      and "TrySetResult(r == DialogResult.Yes)" in _nf)
check("  … und im Zweifel NEIN (Fenster weg oder Dialog wirft)",
      _nf.count("TrySetResult(false)") >= 3)

_cl_u = "\n".join(z for z in cs_client.split("\n")
                  if not z.lstrip().startswith("//")
                  and not z.lstrip().startswith("///"))
check("der Client kennt ServerVersionAsync und PaketAsync",
      "ServerVersionAsync" in _cl_u and "PaketAsync" in _cl_u)
# ⚠ HIER KOMMT CODE UEBER DIE LEITUNG. Der Schutz ist die TLS-Pruefung des
# Standard-HttpClient – eine Ausnahme dafuer waere ein Weg zur
# Codeausfuehrung per Man-in-the-Middle.
check("nirgends eine Zertifikats-Ausnahme im Client",
      "ServerCertificateCustomValidationCallback" not in _cl_u
      and "DangerousAcceptAnyServerCertificate" not in _cl_u)
# ⚠ Der gemeinsame HttpClient traegt das Zeitlimit der AUSWERTUNG (bis 1 h);
# ein haengender 66-MB-Download darf nicht stundenlang eine Verbindung halten.
_pa = _cl_u[_cl_u.find("public async Task<byte[]> PaketAsync"):]
_pa = _pa[:_pa.find("public async Task<List<PromptItem>>")] if "public async Task<List<PromptItem>>" in _pa else _pa
check("PaketAsync hat ein eigenes, kurzes Zeitlimit",
      "CancellationTokenSource(TimeSpan" in _pa)
# ⚠ "TLS-GEPRUEFT" GILT NUR MIT https (Code-Review 2026-10-18): bis dahin nahm
#   `EndpointResolver` auch http an – Kennwort, Token und die EXE gingen dann
#   im Klartext. Die Basis-Regel laesst NUR https zu; `PaketAsync` prueft es
#   bewusst noch einmal selbst, und zwar VOR dem Abruf. Ausgefuehrt gemessen
#   wurde die Regel mit dotnet (7 Faelle, Gegenprobe am alten Stand 3 FAIL);
#   hier steht, was der Quelltext beantworten kann.
_er_u = "\n".join(
    z for z in (ROOT / "ai-mouse" / "src" / "AiMouse" / "Vision"
                / "EndpointResolver.cs").read_text(encoding="utf-8").split("\n")
    if not z.lstrip().startswith("//") and not z.lstrip().startswith("///"))
check("EndpointResolver laesst NUR https zu (kein UriSchemeHttp ohne s)",
      "uri.Scheme != Uri.UriSchemeHttps" in _er_u
      and re.search(r"UriSchemeHttp\b", _er_u) is None)
_i_https = _pa.find("if (!IstHttps(basis))")
_i_send = _pa.find("_http.SendAsync(")
check("PaketAsync verweigert eine Nicht-https-Adresse VOR dem Abruf "
      "(Pruefung@%d, Abruf@%d)" % (_i_https, _i_send), 0 <= _i_https < _i_send)
check("…und IstHttps prueft das Schema fail-closed",
      re.search(r"static bool IstHttps\(string adresse\)\s*=>\s*Uri\.TryCreate"
                r"[\s\S]{0,120}uri\.Scheme == Uri\.UriSchemeHttps", _cl_u) is not None)
check("ServerVersionAsync wirft nicht (leer = unbekannt)",
      "return string.Empty;" in _cl_u[_cl_u.find("ServerVersionAsync"):
                                      _cl_u.find("PaketAsync")])


# ─────────────────────────────────────────────────────────────────────────────
print("\n[22] Beschriftung der beiden Tastenfelder (Vorgabe 2026-09-11)")
# ─────────────────────────────────────────────────────────────────────────────
_tx = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization"
       / "Texte.cs").read_text(encoding="utf-8")
check("das Rechtszieh-Feld heisst 'Ziehen nur mit Taste'",
      'T("Ziehen nur mit Taste",' in _tx)
check("  … und auf Englisch 'Drag only with key'",
      '"Drag only with key"' in _tx)
check("der alte Wortlaut kommt nicht zurueck",
      "Ziehen & Ablegen mit Taste" not in _tx
      and "Drag & drop with key" not in _tx)

# ⚠ DIE PARALLELITAET IST DIE ZUSAGE: die zwei Felder stehen im Dialog
# untereinander und sind Gegenstuecke (eines sperrt das Lasso, das andere
# Windows' Rechtsziehen). Verschieden gebaute Beschriftungen lesen sich wie
# zwei unabhaengige Features – genau das war der Grund fuer die Umbenennung.
# Geprueft wird die EIGENSCHAFT, nicht der Wortlaut: beide nennen dieselbe
# Bedingung in derselben Form.
import re as _re22
_paare = dict(_re22.findall(
    r'public static string (RechtsziehTaste|GesteTaste) => T\("([^"]+)"', _tx))
check("beide Tastenfelder gefunden (%s)" % ", ".join(sorted(_paare)),
      len(_paare) == 2)
check("beide sind gleich gebaut ('… nur mit Taste'): %s"
      % " | ".join(sorted(_paare.values())),
      bool(_paare) and all(v.endswith("nur mit Taste") for v in _paare.values()))
# Und sie muessen sich UNTERSCHEIDEN – sonst ist im Dialog nicht erkennbar,
# welches Feld welches ist.
check("und sie sind trotzdem unterscheidbar",
      len(set(_paare.values())) == 2)


# ─────────────────────────────────────────────────────────────────────────────
print("\n[23] Reihenfolge ziehen (Vorgabe 2026-09-11)")


# ⚠ ZWEI HELFER, WEIL DREI GEGENPROBEN OHNE BILANZ ABGEBROCHEN SIND:
#   * `_nach23` statt `split(...)[1]` – fehlt die Marke, wirft der Index, der
#     Lauf endet ohne Bilanzzeile und ist von "nicht gelaufen" nicht zu
#     unterscheiden (Register, hier drei Faelle auf einmal).
#   * `_ruf23` fuer Aufrufe in den ECHTEN Code: eine sabotierte Sortierregel
#     kann `None` in die Liste legen, und dann wirft erst `liste()`. Ein Wurf
#     ist ein FAIL, kein Abbruch.
def _nach23(text, marke, laenge=400):
    i = text.find(marke)
    return "" if i < 0 else text[i + len(marke):i + len(marke) + laenge]


def _ruf23(fn, *a, **kw):
    try:
        return fn(*a, **kw), None
    except Exception as e:  # noqa: BLE001
        return None, "%s: %s" % (type(e).__name__, e)
# ─────────────────────────────────────────────────────────────────────────────
# Die echte Funktion laeuft im Sandkasten von Abschnitt [13] – gemessen wird
# das ERGEBNIS, nicht das Vorkommen von `sortieren`.
_U23 = "sortier.pruef"
for _t in ("Alpha", "Beta", "Gamma", "Delta"):
    amf.speichern(_U23, "", _t, "Prompt " + _t)
_v = amf.liste(_U23)
_eigen = [e for e in _v if not e.get("gemeinsam")]
_ids = [e["id"] for e in _eigen]
check("vier eigene Fragen angelegt (Positivkontrolle)", len(_ids) >= 4)

# Umdrehen
_r, _f = _ruf23(amf.sortieren, _U23, list(reversed(_ids)))
_l, _f2 = _ruf23(amf.liste, _U23)
check("die Reihenfolge folgt den uebergebenen Kennungen (%s)" % (_f or _f2 or "ok"),
      _l is not None
      and [e["id"] for e in _l if not e.get("gemeinsam")] == list(reversed(_ids)))

# ⚠ TOLERANZ: eine unbekannte Kennung darf nichts kaputt machen, und ein NICHT
# genannter Eintrag muss erhalten bleiben – sonst verschwindet eine Frage aus
# dem Menue, nur weil die Oberflaeche sie nicht kannte.
_lv, _ = _ruf23(amf.liste, _U23)
_nach2_vorher = [e["id"] for e in (_lv or []) if not e.get("gemeinsam")]
_r, _f = _ruf23(amf.sortieren, _U23, [_ids[0], "gibtsnicht", _ids[2]])
_l, _f2 = _ruf23(amf.liste, _U23)
_nach2 = [e["id"] for e in (_l or []) if not e.get("gemeinsam")]
check("unbekannte Kennung wird verworfen, nicht geraten (%s)"
      % (_f or _f2 or "ok"),
      _f is None and _f2 is None
      and set(_nach2) == set(_ids) and len(_nach2) == len(_ids))
check("die genannten stehen vorn, in der gewuenschten Folge",
      _nach2[0] == _ids[0] and _nach2[1] == _ids[2])
# ⚠ DIE REIHENFOLGE, nicht nur die MENGE: eine Gegenprobe, die die nicht
# genannten UMDREHT, blieb bei einem Mengenvergleich gruen.
_uebrig23 = [i for i in _nach2_vorher if i not in (_ids[0], _ids[2])]
check("nicht genannte Eintraege bleiben erhalten (hinten, in alter Folge): %r"
      % (_nach2[2:] == _uebrig23,), _nach2[2:] == _uebrig23)

# Eine doppelte Kennung darf den Eintrag nicht verdoppeln.
_r, _f = _ruf23(amf.sortieren, _U23, [_ids[1], _ids[1]] + _ids)
_l, _f2 = _ruf23(amf.liste, _U23)
_nach3 = [e["id"] for e in (_l or []) if not e.get("gemeinsam")]
check("doppelte Kennung verdoppelt den Eintrag nicht (%s)"
      % (_f or _f2 or "ok"),
      _f is None and _f2 is None
      and len(_nach3) == len(set(_nach3)) == len(_ids))

# Leere Liste: nichts tun (und nicht alles leeren).
_vor4 = [e["id"] for e in amf.liste(_U23) if not e.get("gemeinsam")]
check("leere Liste aendert nichts", _ruf23(amf.sortieren, _U23, [])[0] == 0
      and [e["id"] for e in amf.liste(_U23) if not e.get("gemeinsam")] == _vor4)

# ⚠ FREMDE FRAGEN BLEIBEN UNBERUEHRT: die Kennungen kommen aus dem Request.
_U23B = "sortier.fremd"
amf.speichern(_U23B, "", "Fremd1", "P1")
amf.speichern(_U23B, "", "Fremd2", "P2")
_fremd_vor = [e["id"] for e in amf.liste(_U23B)]
_r, _f = _ruf23(amf.sortieren, _U23, list(reversed(_fremd_vor)))
check("fremde Fragen lassen sich nicht umsortieren",
      [e["id"] for e in amf.liste(_U23B)] == _fremd_vor)

# ⚠ GEMEINSAME NUR ALS ADMINISTRATOR – geprueft in der Funktion, nicht nur in
# der Oberflaeche.
_g1 = amf.speichern(_U23, "", "Gem A", "PA", gemeinsam=True, ist_admin=True)
_g2 = amf.speichern(_U23, "", "Gem B", "PB", gemeinsam=True, ist_admin=True)
_gem_vor = [e["id"] for e in amf.liste(_U23) if e.get("gemeinsam")]
check("zwei gemeinsame Fragen angelegt (Positivkontrolle)", len(_gem_vor) == 2)
_r, _f = _ruf23(amf.sortieren, _U23, list(reversed(_gem_vor)), ist_admin=False)
check("ein Nicht-Admin kann gemeinsame NICHT umsortieren",
      [e["id"] for e in amf.liste(_U23) if e.get("gemeinsam")] == _gem_vor)
_r, _f = _ruf23(amf.sortieren, _U23, list(reversed(_gem_vor)), ist_admin=True)
check("ein Admin kann es",
      [e["id"] for e in amf.liste(_U23) if e.get("gemeinsam")]
      == list(reversed(_gem_vor)))

# Die Gruppen bleiben getrennt: gemeinsame stehen weiter VORN.
_alle = amf.liste(_U23)
_erste_eigen = next((i for i, e in enumerate(_alle) if not e.get("gemeinsam")), 0)
check("gemeinsame stehen weiter vor den eigenen",
      all(e.get("gemeinsam") for e in _alle[:_erste_eigen])
      and not any(e.get("gemeinsam") for e in _alle[_erste_eigen:]))

# ── Endpunkt ────────────────────────────────────────────────────────────────
_mq23 = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
_mq23_ok = "\n".join(z for z in _mq23.split("\n")
                      if not z.lstrip().startswith("#"))
import ast as _ast23
_b23 = _ast23.parse(_mq23)
_r23 = ""
for _n23 in _ast23.walk(_b23):
    if (isinstance(_n23, (_ast23.FunctionDef, _ast23.AsyncFunctionDef))
            and _n23.name == "ai_mouse_fragen_sortieren"):
        _r23 = quell_ausschnitt.segment(_mq23, _n23) or ""
_r23_ok = "\n".join(z for z in _r23.split("\n")
                     if not z.lstrip().startswith("#"))
check("der Endpunkt existiert", len(_r23) > 100)
check("er haengt an der Bereichs-Freigabe",
      "Depends(require_aimouse_access)" in _r23_ok)
# ⚠ DER BENUTZER KOMMT AUS DER ANMELDUNG, nie aus dem Rumpf.
# ⚠ AUF `.get("user")` PRUEFEN, nicht auf `body.get("user")`: die Gegenprobe
# schrieb `(body or {}).get("user")` und blieb damit gruen.
check("kein Benutzername aus dem Rumpf",
      not any(x in _r23_ok for x in ('.get("user")', ".get('user')",
                                     '.get("benutzer")')))
check("die Kennungsliste wird auf Typ geprueft",
      "isinstance(ids, list)" in _r23_ok)
check("es gibt einen Deckel auf die Anzahl",
      "MAX_JE_BENUTZER" in _r23_ok and "MAX_GEMEINSAM" in _r23_ok)
# ⚠ AN DER `sortieren`-ZEILE pruefen: `_is_admin_user(user)` steht auch in der
# `liste()`-Zeile darunter – die Gegenprobe "Admin-Recht nicht durchgereicht"
# blieb deshalb gruen.
# ⚠ UEBER DEN AST, NICHT UEBER EIN TEXTFENSTER. 200 Zeichen ab `amf.sortieren`
# reichen bis in die `liste()`-Zeile darunter, die `_is_admin_user(user)`
# ebenfalls enthaelt – die Gegenprobe "Admin-Recht nicht durchgereicht" blieb
# deshalb gruen. Geprueft werden jetzt die ARGUMENTE des Aufrufs.
def _argtexte23(rumpf_quelle, funcname):
    """Argumenttexte JEDES Aufrufs von `funcname` im Rumpf."""
    raus = []
    try:
        baum = _ast23.parse(rumpf_quelle.strip())
    except SyntaxError:
        return raus
    for k in _ast23.walk(baum):
        if not isinstance(k, _ast23.Call):
            continue
        for arg in list(k.args) + [kw.value for kw in k.keywords]:
            t = _ast23.unparse(arg) if hasattr(_ast23, "unparse") else ""
            if t == funcname or t.endswith("." + funcname.split(".")[-1]):
                raus.append([_ast23.unparse(x) for x in k.args])
        f = _ast23.unparse(k.func) if hasattr(_ast23, "unparse") else ""
        if f == funcname:
            raus.append([_ast23.unparse(x) for x in k.args])
    return raus


# `amf.sortieren` wird ueber `to_thread` gerufen – die Argumente stehen also am
# to_thread-Aufruf.
_sortargs23 = _argtexte23(_r23, "amf.sortieren")
check("der sortieren-Aufruf wurde gefunden (Positivkontrolle)", bool(_sortargs23))
check("Admin-Rechte werden an sortieren durchgereicht",
      any("_is_admin_user" in " ".join(a) for a in _sortargs23))
# Blockierende Datei-Arbeit gehoert nicht in den Event-Loop.
check("sortieren laeuft in einem Thread", "to_thread" in _r23_ok)
# ⚠ `JSONResponse({` kommt in dieser Funktion MEHRFACH vor (die 400er-
# Antworten) – `find` traf die erste und die Pruefung meldete einen Fehler, den
# es nicht gab. Gemessen wird die EIGENSCHAFT: es gibt eine Rueckgabe, die
# `"fragen"` aus `amf.liste(` fuellt.
# ⚠ EBENFALLS UEBER DEN AST: die Textvariante war nicht verlaesslich (eine
# Gegenprobe blieb gruen, und die Ursache liess sich am Text nicht sauber
# ermitteln). Geprueft wird die EIGENSCHAFT: irgendeine Rueckgabe traegt einen
# Schluessel "fragen", dessen Wert aus `amf.liste(...)` kommt.
def _liefert_fragen23(quelle):
    try:
        baum = _ast23.parse(quelle.strip())
    except SyntaxError:
        return False
    for k in _ast23.walk(baum):
        if not isinstance(k, _ast23.Dict):
            continue
        for sch, wert in zip(k.keys, k.values):
            if (isinstance(sch, _ast23.Constant) and sch.value == "fragen"
                    and hasattr(_ast23, "unparse")
                    and "liste(" in _ast23.unparse(wert)):
                return True
    return False


check("die neue Liste kommt zurueck (Client zeichnet daraus)",
      _liefert_fragen23(_r23))

# ── Oberflaeche ─────────────────────────────────────────────────────────────
_amjs = (ROOT / "frontend" / "js" / "ai_mouse.js").read_text(encoding="utf-8")
# ⚠ AUCH BLOCK-KOMMENTARE ENTFERNEN. Ein Zeilenfilter auf `//` genuegt nicht:
# die Begruendungen dieses Moduls stehen teils in `/* ... */`, und darin kommen
# `dragover`, `preventDefault` und `data-gem` woertlich vor – vier Pruefungen
# lasen so MEINEN EIGENEN KOMMENTAR und schlugen fehl, obwohl der Code stimmt
# (die Falle in neuer Variante, jetzt der 16. Fall im Projekt).
import re as _re23
_amjs_ok = _re23.sub(r"/\*.*?\*/", "", _amjs, flags=_re23.S)
_amjs_ok = "\n".join(z for z in _amjs_ok.split("\n")
                      if not z.lstrip().startswith("//"))
check("Kommentar-Filter greift (Positivkontrolle)",
      "ziehenBinden" in _amjs_ok and "Register" not in _amjs_ok
      and "Firefox" not in _amjs_ok)
# ⚠ DER GRIFF HAENGT AN `darf_aendern` – ein Griff ohne Wirkung waere die
# "ein Klick tut nichts"-Falle.
# ⚠ AM GRIFF-BLOCK pruefen: `f.darf_aendern` steht auch bei `var acts` – die
# Gegenprobe "Griff auch ohne darf_aendern" blieb ueber die ganze Datei gruen.
check("der Ziehgriff haengt an darf_aendern",
      "f.darf_aendern" in _nach23(_amjs_ok, "var griff =", 60)
      and 'draggable="true"' in _nach23(_amjs_ok, "var griff =", 300))
check("die Karte traegt ihre Gruppe als Merkmal", "data-gem=" in _amjs_ok)
# ⚠ NUR INNERHALB DER GRUPPE: der Server sortiert je Topf.
check("dragover lehnt ein fremdes Ziel ab",
      "data-gem" in _nach23(_amjs_ok, "'dragover'", 400))
check("drop prueft die Gruppe ebenfalls",
      "data-gem" in _nach23(_amjs_ok, "'drop'", 500))
# ⚠ preventDefault im dragover ist das, was das Ablegen ueberhaupt erlaubt.
check("dragover ruft preventDefault",
      "preventDefault" in _nach23(_amjs_ok, "'dragover'", 500))
# ⚠ Ohne Nutzlast bricht Firefox das Ziehen ab.
check("dragstart setzt eine Nutzlast", "setData(" in _amjs_ok)
# ⚠ TASTATUR: ohne sie gaebe es ohne Maus GAR KEINEN Weg.
check("der Griff ist per Tastatur bedienbar (Strg+Pfeil)",
      "ctrlKey" in _amjs_ok and "ArrowUp" in _amjs_ok and "ArrowDown" in _amjs_ok)
check("  … und der Fokus wandert mit",
      ".focus()" in _nach23(_amjs_ok, "ctrlKey", 1200))
# ⚠ AUS DER SERVER-ANTWORT ZEICHNEN, nicht aus dem DOM.
check("nach dem Senden wird aus der Antwort gezeichnet",
      "d.fragen" in _amjs_ok and "_fragen = d.fragen" in _amjs_ok)
# ⚠ DIE FUNKTION SCHNEIDEN, nicht "das letzte catch" raten: in dieser Datei
# gibt es mehrere, und der Schnitt traf eine fremde Stelle.
_send23 = _amjs_ok.split("function reihenfolgeSenden")
_send23 = _send23[1].split("function karteSchieben")[0] if len(_send23) > 1 else ""
check("der Sende-Weg wurde gefunden (Positivkontrolle)", len(_send23) > 200)
# ⚠ IM CATCH-ZWEIG pruefen: `zugMelden('')` steht auch am Anfang derselben
# Funktion – die Gegenprobe "Fehlschlag wird verschwiegen" blieb gruen.
_catch23 = _nach23(_send23, "catch", 500)
check("ein Fehlschlag wird GEMELDET und neu gezeichnet",
      "zugMelden" in _catch23 and "fragenZeichnen()" in _catch23)
check("die Ziehmeldung hat einen Platz AUSSERHALB des Formulars",
      "am-q-zug" in _amjs_ok)

_amhtml = (ROOT / "frontend" / "ai_mouse.html").read_text(encoding="utf-8")
check("der Meldeplatz steht im Markup und startet versteckt",
      'id="am-q-zug"' in _amhtml
      and "hidden" in _amhtml.split('id="am-q-zug"')[1][:200])
# ⚠ `data-i18n-html`: der Hinweistext traegt ein <span>.
check("der Hinweistext benutzt data-i18n-html (er traegt Markup)",
      'data-i18n-html="aimouse.q_order"' in _amhtml)
_i18n23 = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
for _k23 in ("aimouse.q_order", "aimouse.q_move", "aimouse.q_move_err"):
    check("i18n: %s in DE und EN" % _k23,
          _i18n23.count("'%s'" % _k23) >= 2)
_css23 = (ROOT / "frontend" / "css" / "jira_addon.css").read_text(encoding="utf-8")
# ⚠ flex: 0 0 auto – sonst gibt der Griff in der Flex-Zeile als Erstes nach.
check("der Griff gibt in der Flex-Zeile nicht nach",
      "flex: 0 0 auto" in _css23.split(".am-q-griff")[1][:200])
check("er hat einen sichtbaren Tastatur-Fokus",
      ".am-q-griff:focus-visible" in _css23)
check("der ausgeschaltete Griff behaelt die Breite",
      ".am-q-griff.is-aus" in _css23
      and "width: 20px" in _css23.split(".am-q-griff")[1][:200])

print("\n=== 24. Die Version ist SICHTBAR (2026-09-11) ===")
# Gemeldet: "wo finde ich die Versionsnummer der AI-Maus exe?" – sie stand in
# der csproj, in den Windows-Dateieigenschaften und im health-Endpunkt, also an
# drei Orten, die am Arbeitsplatz niemand aufschlaegt. Damit war die Frage, die
# beim Melden eines Fehlers IMMER zuerst kommt, nur per Rechtsklick auf die EXE
# zu beantworten.

def _nach24(text, marke, laenge=400):
    """Der Abschnitt HINTER `marke` – "" wenn es sie nicht gibt.

    ⚠ NIE `text.split(marke)[1]`: fehlt die Marke, wirft das einen IndexError,
      und die Gegenprobe bricht ab statt fehlzuschlagen. Genau so blieb
      "Hinweisklasse wieder undefiniert" zuerst ohne Bilanz.
    """
    teile = text.split(marke, 1)
    return teile[1][:laenge] if len(teile) > 1 else ""


_akt24 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Update" / "Aktualisierung.cs").read_text(encoding="utf-8")
_mark24 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "Marken.cs").read_text(encoding="utf-8")
_txt24 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization" / "Texte.cs").read_text(encoding="utf-8")

# ── Die Anzeigefassung ──────────────────────────────────────────────────────
check("es gibt eine eigene Fassung ZUM ANZEIGEN",
      "public static string EigeneAnzeige" in _akt24)
# ⚠ Die Assembly traegt VIER Teile ("1.0.2.0"), der Server nennt DREI ("1.0.2").
#   Wer beides nebeneinander liest, haelt zwei Schreibweisen derselben Zahl fuer
#   zwei Staende – und genau diese Frage soll die Anzeige beantworten.
_ea24 = _nach24(_akt24, "public static string EigeneAnzeige", 600)
check("sie ist dreiteilig (nicht Eigene.ToString())",
      "v.Major" in _ea24 and "v.Minor" in _ea24 and "v.Build" in _ea24
      and "Eigene.ToString()" not in _ea24)
# ⚠ Version(0,0).Build IST -1 – das ist der Rueckfall in `Eigene`. Ungeprueft
#   stuende im Kopf "Version 0.0.-1".
check("ein fehlender Build-Teil wird abgefangen (-1)", "v.Build >= 0" in _ea24)

# ── Die Anzeigeregel WIRD AUSGEFUEHRT, nicht gelesen ────────────────────────
# Ein Quelltext-Vergleich kann nicht sagen, WAS herauskommt. Die Formel wird
# deshalb in Python nachgebildet UND gegen den C#-Quelltext abgeglichen, damit
# sie nicht auseinanderlaufen kann.
def _anzeige24(major, minor, build):
    return ("%d.%d.%d" % (major, minor, build)) if build >= 0 else ("%d.%d" % (major, minor))

for _maj, _min, _bld, _soll in (
    (1, 0, 2, "1.0.2"),      # der Regelfall
    (1, 0, 0, "1.0.0"),
    (0, 10, 0, "0.10.0"),    # zweistellig – nicht als Text vergleichen
    (0, 0, -1, "0.0"),       # der Rueckfall `new Version(0, 0)`
):
    check("Anzeige %d.%d(.%d) -> %s (ist: %s)"
          % (_maj, _min, _bld, _soll, _anzeige24(_maj, _min, _bld)),
          _anzeige24(_maj, _min, _bld) == _soll)

# ── Der Kopf traegt sie, und zwar fuer BEIDE Fenster ────────────────────────
check("der Kopf ist ein Container (zwei Schriftgrade)",
      "FlowLayoutPanel" in _mark24)
# ⚠ `Dock = Top` in einem AutoSize-Container ist der bekannte WinForms-Fallstrick;
#   der Fluss waechst dagegen mit der Schrift – also auch bei 150 % Zoom.
check("er waechst mit der Schrift (Zoom)",
      "AutoSize = true" in _mark24 and "AutoSizeMode.GrowAndShrink" in _mark24)
# ⚠ Passt die Version nicht mehr daneben, rutscht sie DARUNTER statt
#   abgeschnitten zu werden – fail-safe in die lesbare Richtung.
check("bei grosser Schrift bricht sie um statt zu verschwinden",
      "WrapContents = true" in _mark24)
check("die Marke steht weiter in der Hausfarbe",
      "AkzentFarbe(s.Akzent)" in _mark24)
# Kein hartes Literal – die Regel dieses Projekts fuer JEDEN UI-Text.
check("die Beschriftung kommt aus Texte", "Texte.Version" in _mark24)
check("und ist dort zweisprachig deklariert",
      'public static string Version => T("Version", "Version")' in _txt24)
# ⚠ In beiden Sprachen gleich – das MUSS die Ausnahmeliste kennen, sonst faellt
#   der Live-Waechter ueber einen Eintrag, der korrekt ist.
_lt24 = (ROOT / "tests" / "live_texte_dev.py").read_text(encoding="utf-8")
check("die DE=EN-Ausnahme ist eingetragen und begruendet",
      '"Version",' in _nach24(_lt24, "ERLAUBT_GLEICH", 400))

# ── Die Portal-Kachel ───────────────────────────────────────────────────────
_amjs24 = (ROOT / "frontend" / "js" / "ai_mouse.js").read_text(encoding="utf-8")
check("die Kachel hat einen Platz fuer die Version", 'id="am-version"' in _amhtml)
check("er steht beim Download-Knopf",
      # Anker ist der Download-Kasten selbst, nicht das ERSTE `ja-dl`: seit
      # „AI-Maus installieren" an letzter Stelle steht (2026-12-15), ist das
      # erste `ja-dl` der Knopf „Neue Frage".
      'id="am-version"' in _nach24(_amhtml, 'id="am-dl-box"', 700))
# ⚠ KEINE abgetippte Zahl im Markup: sie wuerde driften, und dann behauptet die
#   Kachel einen Stand, den das ZIP nicht hat.
check("die Zahl steht NICHT im Markup",
      "klient_version" not in _amhtml)
check("sie wird aus health gefuellt", "klient_version" in _amjs24)
# ⚠ Ohne Angabe bleibt sie LEER – "" heisst unbekannt, und eine geratene Nummer
#   waere genau die Behauptung, gegen die die Anzeige gebaut ist.
# ⚠ HIER STAND EIN FENSTER FESTER GROESSE (`_nach24(..., 1400)`). Es hat am
#   2026-09-14 zwei voellig richtige Pruefungen fehlschlagen lassen: ein
#   ergaenzter Kommentar schob die gemessenen Zeilen aus dem Fenster. Geschnitten
#   wird deshalb die FUNKTION – erkannt an der Ausrueckung dieser Datei, mit
#   Positivkontrolle darunter (Register: ein Schnitt, der nichts trifft, macht
#   jede Pruefung darauf trivial wahr).
def _jsfunk24(quelle, kopf):
    i = quelle.find(kopf)
    if i < 0:
        return ""
    ende = quelle.find("\n    }\n", i)
    return quelle[i:ende + 6] if ende > i else ""


_dk24 = _jsfunk24(_amjs24, "function downloadKnopfSetzen")
check("Positivkontrolle: der Schnitt trifft die ganze Funktion",
      _dk24.startswith("function downloadKnopfSetzen")
      and _dk24.rstrip().endswith("}") and "am-version" in _dk24)
check("ohne Angabe bleibt sie leer (keine Behauptung)",
      "_health.klient_version || ''" in _dk24 and "v ?" in _dk24)
check("Fremdtext nur per textContent", "vs.textContent" in _dk24)

# ── Das Bau-Fenster wird BENANNT (2026-09-15) ─────────────────────────────
# ⚠ Nach jedem Rollout klafft es zwischen "Quelltext neu" und "EXE gebaut" –
# auf ECHT rund zwei Minuten. Die Kachel sagte darin nur die ALTE Nummer und
# verschwieg den Rest; gemeldet als „IMMER noch 1.0.7".
# ⚠ OHNE KOMMENTARE. Der Block erklaert woertlich, WARUM dort nicht
# `bau_noetig` steht – eine Suche auf dem Rohtext liest die eigene Begruendung
# und meldet einen Fehler, den es nicht gibt (achtzehnter Fall im Projekt).
_dk24_code = "\n".join(z for z in _dk24.splitlines()
                       if not z.strip().startswith("//"))
check("Positivkontrolle: der Kommentar-Filter behaelt den Code",
      "vs.textContent" in _dk24_code and "bau_noetig" not in _dk24_code
      and "bau_noetig" in _dk24)
check("die Kachel nennt den Bau, statt nur die alte Nummer zu zeigen",
      "quelltext_version" in _dk24_code)
# ⚠ ABWESENHEIT STATT VORKOMMEN (2026-09-28): "vs.textContent kommt vor" blieb
# gruen, als die ERSTE Zuweisung auf innerHTML umgestellt war – die zweite
# (`+=`) traegt den Teilstring weiter. Die Gegenprobe biss nicht (0 FAIL).
# Gemessen wird deshalb die Eigenschaft: im CODE der Funktion (ohne
# Kommentare, dort steht "nicht innerHTML" als Begruendung) gibt es kein
# innerHTML.
check("kein innerHTML in der Anzeige (Wert kommt vom Server)",
      "innerHTML" not in _dk24_code)
check("…sie vergleicht beide Angaben, statt bau_noetig zu holen",
      "q !== v" in _dk24_code and "bau_noetig" not in _dk24_code)
check("…und schweigt, wenn eine Angabe fehlt (keine Behauptung)",
      "v && q &&" in _dk24)
check("…laeuft ein Bau, sagt sie das anders als 'kommt gleich'",
      "paket_baut" in _dk24 and "baut_jetzt" in _dk24 and "baut_gleich" in _dk24)

# Der Endpunkt muss das Feld liefern – sonst ist die Anzeige tot.
_mn24 = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
check("health liefert quelltext_version",
      '"quelltext_version": ai_mouse.quelltext_version()' in _mn24)
# (Die Gegenprobe „klient_version liest wieder die csproj" steht in
#  Abschnitt 32 – dort gibt es den AST-Schnitt samt Docstring-Filter. Ein
#  Fenster fester Groesse trifft hier fast nur den Docstring, und der nennt
#  „csproj" und „quelltext_version" in seiner BEGRUENDUNG.)

_i24 = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
check("i18n: aimouse.version in DE und EN",
      _i24.count("'aimouse.version'") >= 2)
for _neu24 in ("aimouse.baut_jetzt", "aimouse.baut_gleich"):
    check("i18n: %s in DE und EN" % _neu24, _i24.count("'%s'" % _neu24) >= 2)
# ⚠ `.ja-note` war an SIEBEN Stellen im Markup und NIRGENDS definiert – die
#   Hinweise sahen aus wie gewoehnlicher Fliesstext (Klasse `.ja-actions`, Register).
check("die Hinweisklasse ist ueberhaupt definiert", ".ja-note" in _css23)
# `--text-muted` liegt in beiden Themen unter 4,5:1 – fuer eine Zahl, die man
# ABLESEN soll, zu blass.
check("und nicht im zu blassen Ton",
      "var(--text-secondary)" in _nach24(_css23, ".ja-note", 160))
check("die Version steht mittig neben dem Knopf, nicht oben",
      "align-self: center" in _nach24(_css23, "#am-version", 120))

# ── Die Version selbst ──────────────────────────────────────────────────────
# ⚠ EINE CLIENT-AENDERUNG OHNE ERHOEHUNG ERREICHT KEINEN ARBEITSPLATZ: der
#   Server baut zwar neu, aber `IstNeuer` sagt bei gleicher Nummer zu Recht nein.
# ⚠ HIER STAND `== "1.0.3"` – eine FESTE ZAHL, also eine Zeitbombe: beim
#   naechsten Hochzaehlen meldet sie einen Fehler, den es nicht gibt (am
#   2026-09-14 mit 1.0.4 zugeschnappt). Gemeint war nie eine bestimmte Nummer,
#   sondern die EIGENSCHAFT: wer die Version aendert, begruendet sie in der
#   Chronik – und wer die Chronik fortschreibt, vergisst die Version nicht.
# ⚠ `quelltext_version()` UND NICHT `klient_version()`: hier geht es um die
# Version, die der CODE traegt. `klient_version()` beantwortet seit 2026-09-14
# eine andere Frage – was der Server AUSLIEFERT – und schweigt bewusst, solange
# ein Bau aussteht. Mit ihr haenge dieser Waechter daran, ob zufaellig eine
# aktuelle EXE danebenliegt, und meldete auf einer frischen Arbeitskopie einen
# Fehler, den es nicht gibt.
_ver26 = am.quelltext_version() or ""
_csproj26 = (ROOT / "ai-mouse/src/AiMouse/AiMouse.csproj").read_text(encoding="utf-8")
_chronik26 = re.findall(r"<!--\s*(\d+\.\d+\.\d+)\s*\(", _csproj26)

check("die Version ist lesbar (ist: %s)" % (_ver26 or "—"),
      re.fullmatch(r"\d+\.\d+\.\d+", _ver26) is not None)

check("es gibt ueberhaupt eine Chronik (Positivkontrolle)",
      len(_chronik26) >= 2)

check("die gesetzte Version ist in der Chronik begruendet",
      _ver26 in _chronik26)

def _teile26(v):
    # ⚠ NIE UNGEPRUEFT ZERLEGEN: bei leerer Version warf das frueher einen
    # ValueError – der Lauf brach OHNE Bilanzzeile ab und war damit von „nicht
    # gelaufen" nicht zu unterscheiden (Register). Ein unlesbarer Wert ist ein
    # FAIL, kein Absturz.
    try:
        return tuple(int(x) for x in v.split("."))
    except (ValueError, AttributeError):
        return ()

check("und sie ist die juengste – die Chronik hinkt nicht hinterher",
      bool(_chronik26) and bool(_teile26(_ver26))
      and _teile26(_ver26) == max(_teile26(v) for v in _chronik26))


# ════════════════════════════════════════════════════════════════════════════
# 25. Start per Tastenkombination + Autostart (2026-09-12)
# ════════════════════════════════════════════════════════════════════════════
# Die RECHENREGEL (`HotkeyWort`) steht NICHT hier, sondern wird in
# `tests/live_hotkeywort_dev.py` AUSGEFUEHRT – ein Quelltext-Waechter koennte
# nur sagen, DASS es die Klasse gibt, nicht WAS sie ausrechnet. Hier steht die
# Verdrahtung.
print("\n── 25. Start per Tastenkombination + Autostart ──")

_SRC25 = ROOT / "ai-mouse/src/AiMouse"


def _quelle25(rel):
    p = _SRC25 / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _ohne_komm25(s):
    """⚠ PFLICHT: die Kommentare nennen die vtable-Nummern („// 11.") und jede
    Begruendung woertlich. Wer sie mitliest, prueft seine eigene Erklaerung –
    im Projekt vierzehnmal bezahlt."""
    return "\n".join(z for z in s.split("\n") if not z.lstrip().startswith("//"))


_vk25 = _quelle25("Start/Verknuepfung.cs")
_zw25 = _quelle25("Start/Zweitstart.cs")
_sw25 = _quelle25("Start/Startwege.cs")
_hw25 = _quelle25("Start/HotkeyWort.cs")
_prog25 = _ohne_komm25(_quelle25("Program.cs"))
_tray25 = _ohne_komm25(_quelle25("TrayApplicationContext.cs"))
_cfg25 = _ohne_komm25(_quelle25("Configuration/ConfigStore.cs"))
_set25 = _ohne_komm25(_quelle25("Ui/SettingsWindow.cs"))
_txt25 = _quelle25("Localization/Texte.cs")

check("die vier neuen Dateien liegen unter Start/",
      all(bool(x) for x in (_vk25, _zw25, _sw25, _hw25)))

# ── Die vtable: der gefaehrlichste Punkt der ganzen Aenderung ───────────────
# ⚠ EIN FALSCH NUMMERIERTES ComImport-INTERFACE UEBERSETZT FEHLERFREI und ruft
#   zur Laufzeit die falsche Funktion – der Absturz kaeme erst am Arbeitsplatz.
#   Geprueft wird deshalb die POSITION jeder benutzten Methode, nicht ihr
#   blosses Vorkommen. Sollwerte aus shobjidl_core.idl; die Learn-Seite listet
#   ALPHABETISCH und ist als vtable-Quelle wertlos.
def _methoden25(quelle, interface):
    """Methodennamen eines Interface-Blocks in DEKLARATIONSREIHENFOLGE.

    ⚠ DIE ATTRIBUTE MUESSEN VORHER WEG. `[MarshalAs(UnmanagedType.LPWStr)]`
    enthaelt selbst eine Klammer – ein Muster `\\([^)]*\\)` stoppt daran und
    UEBERSIEHT genau die drei Methoden, die ein Attribut tragen. Der Waechter
    meldete dadurch 15 statt 18 und „SetPath fehlt", obwohl die Deklaration
    vollstaendig ist.
    """
    m = re.search(r"interface\s+" + interface + r"\s*\n?\s*\{(.*?)\n    \}",
                  _ohne_komm25(quelle), re.S)
    if not m:
        return []
    rumpf = re.sub(r"\[[^\]]*\]", " ", m.group(1))
    return re.findall(r"\b(\w+)\s*\([^;]*\)\s*;", rumpf)


_shell25 = _methoden25(_vk25, "IShellLinkW")
_pers25 = _methoden25(_vk25, "IPersistFile")

check("IShellLinkW deklariert alle 18 Methoden (ist: %d)" % len(_shell25),
      len(_shell25) == 18)
check("SetHotkey steht an 11. Stelle (ist: %s)"
      % (_shell25.index("SetHotkey") + 1 if "SetHotkey" in _shell25 else "—"),
      len(_shell25) >= 11 and _shell25[10] == "SetHotkey")
check("SetPath steht an 18. Stelle (ist: %s)"
      % (_shell25.index("SetPath") + 1 if "SetPath" in _shell25 else "—"),
      len(_shell25) >= 18 and _shell25[17] == "SetPath")
check("SetDescription steht an 5. Stelle",
      len(_shell25) >= 5 and _shell25[4] == "SetDescription")
check("SetWorkingDirectory steht an 7. Stelle",
      len(_shell25) >= 7 and _shell25[6] == "SetWorkingDirectory")
check("IPersistFile.Save steht an 4. Stelle (ist: %s)"
      % (_pers25.index("Save") + 1 if "Save" in _pers25 else "—"),
      len(_pers25) >= 4 and _pers25[3] == "Save")
check("die drei GUIDs stehen (ShellLink, IShellLinkW, IPersistFile)",
      "00021401-0000-0000-C000-000000000046" in _vk25
      and "000214F9-0000-0000-C000-000000000046" in _vk25
      and "0000010B-0000-0000-C000-000000000046" in _vk25)

# ── Der Ablageort IST die tragende Bedingung ────────────────────────────────
# ⚠ Ein Verknuepfungs-Hotkey wirkt NUR im Startmenue oder auf dem Desktop.
#   Ein frei waehlbarer Ordner waere eine Einstellung, die still nichts tut.
check("die Hotkey-Verknuepfung landet im Startmenue",
      "SpecialFolder.Programs" in _vk25)
check("der Autostart im Autostart-Ordner", "SpecialFolder.Startup" in _vk25)

# ── Beide Wege werden IMMER angefasst, auch der abgeschaltete ───────────────
# Wer nur anlegt, was eingeschaltet ist, laesst beim Ausschalten die alte
# Verknuepfung liegen – und die startet weiter.
check("ohne Hotkey wird die Verknuepfung ENTFERNT",
      re.search(r"wort == HotkeyWort\.Keiner[\s\S]{0,300}Verknuepfung\.Entfernen",
                _ohne_komm25(_sw25)) is not None)
check("bei ausgeschaltetem Autostart wird ENTFERNT",
      re.search(r"MitWindowsStarten[\s\S]{0,300}Verknuepfung\.Entfernen",
                _ohne_komm25(_sw25)) is not None)
check("die Autostart-Verknuepfung traegt KEINEN Hotkey (sonst zwei gleiche)",
      "HotkeyWort.Keiner" in _ohne_komm25(_sw25).split("AutostartAnwenden")[-1])
check("beide Fehlermeldungen bleiben erhalten, nicht nur die erste",
      'f1 + " / " + f2' in _sw25)

# ── Zweitstart: kein modaler Dialog im Regelfall ────────────────────────────
_i_weck = _prog25.find("LaufendeInstanzWecken")
_i_box = _prog25.find("MessageBox.Show")
check("Program.cs weckt die laufende Instanz", _i_weck >= 0)
check("und tut das VOR der MessageBox (sonst bleibt der Dialog der Regelfall)",
      0 <= _i_weck < _i_box)
check("die MessageBox haengt am FEHLSCHLAG des Signals",
      re.search(r"if\s*\(!Zweitstart\.LaufendeInstanzWecken\(\)\)", _prog25) is not None)
check("die erste Instanz legt das Signal an",
      "Zweitstart.AlsErsteInstanz()" in _prog25)
check("und zwar erst, nachdem feststeht, dass sie die erste ist",
      _prog25.find("Zweitstart.AlsErsteInstanz()") > _prog25.find("if (!isOnlyInstance)"))
check("das Signal traegt einen sitzungslokalen Namen",
      r"Local\AiMouse.Zeigen" in _zw25)
check("und nirgends einen globalen (der waeckte eine FREMDE Sitzung)",
      "Global" not in _ohne_komm25(_zw25))
# ⚠ AUF DER KOMMENTARFREIEN FASSUNG. Der Docstring zitiert `executeOnlyOnce:
#   false` woertlich, um es zu begruenden – die Gegenprobe blieb dadurch gruen
#   (15. Fall dieser Klasse im Projekt).
check("die Beobachtung bleibt fuer JEDEN weiteren Zweitstart bestehen",
      "executeOnlyOnce: false" in _ohne_komm25(_zw25))
check("ein Fehler in der Reaktion beendet die Beobachtung nicht",
      re.search(r"beiSignal\(\);[\s\S]{0,200}catch", _ohne_komm25(_zw25)) is not None)

# ⚠ DER RUECKRUF KOMMT AUS EINEM POOL-THREAD. Ohne Marshalling waere der
#   Fensterzugriff ein Fehler, den nur ein echter Windows-Lauf zeigt.
check("die Reaktion wird auf den UI-Thread gereicht",
      re.search(r"Zweitstart\.Beobachten\([\s\S]{0,160}BeginInvokeOnOwner", _tray25)
      is not None)
check("und beim Beenden wieder abgemeldet", "Zweitstart.Aufraeumen()" in _tray25)

# ── Die Verknuepfungen werden beim Speichern nachgezogen ────────────────────
# ⚠ DIE WIRKUNG, NICHT DAS VORKOMMEN: `if (false && Startwege.Anwenden(...))`
#   enthaelt den Aufruf weiterhin und tut nichts – die Gegenprobe blieb gruen.
check("ApplySettings wendet die Startwege an (und nicht in einem toten Zweig)",
      re.search(r"if\s*\(Startwege\.Anwenden\(settings\)\s+is\s*\{", _tray25)
      is not None)
check("ein Fehlschlag wird gemeldet, nicht verschluckt",
      re.search(r"Startwege\.Anwenden[\s\S]{0,200}ShowTrayError", _tray25) is not None)

# ── Registry: was geschrieben wird, muss gelesen werden ─────────────────────
# ⚠ DRIFT-SCHRANKE. Ein Feld, das nur geschrieben wird, ist eine Einstellung,
#   die sich beim naechsten Start zurueckstellt – ohne jede Meldung.
for _feld25 in ("StartHotkey", "MitWindowsStarten"):
    check("ConfigStore SCHREIBT %s" % _feld25,
          'k.SetValue("%s"' % _feld25 in _cfg25)
    check("ConfigStore LIEST %s" % _feld25,
          '"%s"' % _feld25 in _cfg25.split("public static string? SaveSettings")[0])

# ── Der Dialog nimmt auf, statt tippen zu lassen ────────────────────────────
check("das Hotkey-Feld ist schreibgeschuetzt (Aufnahme, kein Freitext)",
      re.search(r"_hotkey\s*=\s*new\(\)[\s\S]{0,240}ReadOnly\s*=\s*true", _set25)
      is not None)
check("der Tastendruck wird abgefangen (sonst loest Alt+S 'Speichern' aus)",
      "SuppressKeyPress = true" in _set25)
check("Modifikatortasten allein zaehlen nicht als Kombination",
      "Keys.ControlKey" in _set25 and "Keys.Menu" in _set25)
check("BuildSettings uebernimmt die aufgenommene Kombination",
      "StartHotkey = HotkeyWort.AlsText(_hkModifier, _hkVk)" in _set25)
check("BuildSettings uebernimmt den Autostart-Schalter",
      "MitWindowsStarten = _mitWindows.Checked" in _set25)
check("der Hinweis nennt beide Einschraenkungen (Strg+Alt UND Verknuepfung)",
      "HotkeyHinweis" in _set25 and "HotkeyBelegtHinweis" in _set25)

# ── i18n: kein harter Text, beide Sprachen gefuellt ─────────────────────────
for _k25 in ("StartAbschnitt", "StartHotkey", "HotkeyKeine", "HotkeyDruecken",
             "HotkeyHinweis", "HotkeyBelegtHinweis", "MitWindowsStarten",
             "StartwegeFehler", "LaeuftBereitsBlase", "LaeuftBereits"):
    # ⚠ MIT `T(`: sonst bliebe ein hart verdrahteter deutscher Text gruen –
    #   die Property gaebe es ja, sie waere nur einsprachig. Genau das hat eine
    #   Gegenprobe aufgedeckt.
    check("Texte kennt %s und uebersetzt es" % _k25,
          re.search(r"string %s\s*=>\s*T\(" % _k25, _txt25) is not None)

_m25 = re.search(r"HotkeyHinweis\s*=>\s*T\(([\s\S]{0,1200}?)\);", _txt25)
check("der Hotkey-Hinweis ist in BEIDEN Sprachen gefuellt und verschieden",
      _m25 is not None and "Start menu" in _m25.group(1)
      and "Startmenü" in _m25.group(1))


# ══════════════════════════════════════════════════════════════════════════════
# 26. Kein Bedienelement faellt aus dem Fenster (gemeldet 2026-09-14)
#
# ⚠ DER GEMELDETE FALL: „ich kann keine Einstellung fuer die Tastenkombination
#   finden". Sie war seit 1.0.3 da – nur ausserhalb des Fensters. Gemessen:
#   die Zeilenzahl des Einstellungsdialogs war seit dem Erstimport von 7 auf 14
#   gewachsen, `ClientSize` stand unveraendert auf 420 px, und ein
#   `FixedDialog` OHNE `AutoScroll` schneidet ueberzaehlige Zeilen nicht ab –
#   er laesst sie weg, ohne jeden Hinweis.
#
# ⚠ GEPRUEFT WIRD DIE REGEL, NICHT DIESE EINE STELLE: jedes Fenster mit einem
#   zeilenweise gefuellten Layout braucht den Rollbalken. Eine gepflegte Liste
#   waere an dem Tag unvollstaendig, an dem jemand ein Fenster ergaenzt – und
#   die fehlende Zeile meldet sich nicht, sie versteckt nur ein Bedienelement.
# ══════════════════════════════════════════════════════════════════════════════

_fenster26 = sorted(
    q for q in _SRC25.rglob("*.cs")
    if ": Form" in q.read_text(encoding="utf-8")
)
# Positivkontrolle: ohne sie waeren alle Pruefungen ueber einer leeren Menge
# trivial wahr – und ein umbenanntes Verzeichnis saehe wie „alles in Ordnung" aus.
check("es werden ueberhaupt Fenster gefunden (Positivkontrolle)",
      len(_fenster26) >= 3)

_zeilig26 = []
for q in _fenster26:
    roh = q.read_text(encoding="utf-8")
    if "TableLayoutPanel" in roh:
        _zeilig26.append((q.name, _ohne_komm25(roh)))

check("es gibt zeilenbasierte Dialoge zu pruefen (Positivkontrolle)",
      len(_zeilig26) >= 2)

for _name26, _q26 in _zeilig26:
    # Die EIGENSCHAFT: was nicht mehr hineinpasst, muss ERREICHBAR bleiben.
    check("%s: zeilenbasiertes Layout mit Rollbalken (AutoScroll)" % _name26,
          re.search(r"AutoScroll\s*=\s*true", _q26) is not None)

# ── Der Regelweg im Einstellungsdialog: die Hoehe wird GERECHNET ────────────
check("SettingsWindow: HoeheAnInhaltBinden existiert",
      "private void HoeheAnInhaltBinden(" in _set25)

check("SettingsWindow: der Konstruktor RUFT sie auch auf",
      re.search(r"^\s*HoeheAnInhaltBinden\(",
                cs_block(_set25, "public SettingsWindow("), re.M) is not None)
# Je Stelle gemessen: seit die Kennwortzeilen ein- und ausklappen, gibt es zwei
# Aufrufe – "irgendwo steht einer" blieb gruen, wenn der im Konstruktor fehlte.
check("SettingsWindow: nach dem Ein-/Ausklappen wird die Hoehe neu gerechnet",
      re.search(r"^\s*HoeheAnInhaltBinden\(",
                cs_block(_set25, "private void IdpAnzeigen()"), re.M) is not None)

_m26 = re.search(r"private void HoeheAnInhaltBinden\([^)]*\)\s*\{", _set25)
_rumpf26 = ""
if _m26:
    i = _m26.end() - 1
    tiefe = 0
    for j in range(i, len(_set25)):
        if _set25[j] == "{":
            tiefe += 1
        elif _set25[j] == "}":
            tiefe -= 1
            if tiefe == 0:
                _rumpf26 = _set25[i:j + 1]
                break
check("SettingsWindow: der Rumpf ist vollstaendig geschnitten (Positivkontrolle)",
      len(_rumpf26) > 200)

check("die Hoehe kommt aus dem Inhalt, nicht aus einer festen Zahl",
      "GetPreferredSize(" in _rumpf26)

# ⚠ OHNE DECKEL waere ein langer Dialog unten aus dem Bildschirm gewachsen –
#   und die Knopfzeile ebenso unerreichbar wie vorher, nur andersherum.
check("die gerechnete Hoehe ist auf den Bildschirm gedeckelt",
      "WorkingArea" in _rumpf26)

# ⚠ FAIL-SAFE: schlaegt die Rechnung fehl, bleibt die Startgroesse stehen und
#   `AutoScroll` traegt. Ein Wurf hier duerfte NIE den Dialog verhindern.
# ⚠ NICHT `"catch" in rumpf`: ein mit `when (false)` entschaerfter Block
#   enthaelt das Wort weiterhin und faengt trotzdem nichts – die Gegenprobe
#   blieb damit stumm. Geprueft wird ein catch OHNE Filter.
_catch26 = re.search(r"catch\s*(?:\([^)]*\))?\s*(when\s*\([^)]*\))?\s*\{", _rumpf26)
check("eine gescheiterte Rechnung laesst den Dialog trotzdem aufgehen",
      _catch26 is not None and _catch26.group(1) is None)

# ── Das dritte Netz: der Benutzer kann selbst nachhelfen ───────────────────
check("SettingsWindow: kein FixedDialog mehr (Fenster ziehbar)",
      "FormBorderStyle.FixedDialog" not in _set25)

# ⚠ DIE MINDESTGROESSE DES FENSTERS, nicht irgendeine: `_status` traegt
#   ebenfalls ein `MinimumSize` (im Objektinitialisierer, mit Komma am Ende).
#   Der alte Regex fand jenes und blieb gruen, obwohl die des Fensters fehlte.
#   Unterschieden am Semikolon – ein Initialisierer-Element endet mit Komma.
check("SettingsWindow: MinimumSize gesetzt (nicht unbrauchbar klein ziehbar)",
      re.search(r"^\s*MinimumSize\s*=\s*new Size\([^)]*\);", _set25, re.M) is not None)

# Positivkontrolle des Kommentarfilters: die Begruendungen nennen „AutoScroll"
# und „FixedDialog" woertlich – wer sie mitliest, prueft seine eigene Erklaerung.
check("der Kommentarfilter greift (Positivkontrolle)",
      "GERECHNET, NICHT GERATEN" not in _set25
      and "GetPreferredSize(" in _set25)


# ─────────────────────────────────────────────────────────────────────────────
# Abschnitt 27: Update startet wirklich neu + der Dialog ist nicht verschoben
# (gemeldet 2026-09-14, 1.0.5)
# ─────────────────────────────────────────────────────────────────────────────
# ZWEI GEMELDETE FEHLER, beide still:
#   a) "AiMouse.exe.neu wird angelegt ... umbenannt ... aber nicht automatisch
#      gestartet". `ReleaseMutex()` gibt die BESITZERSCHAFT frei, nicht den
#      NAMEN - die neu gestartete Fassung bekam `createdNew = false`, hielt
#      sich fuer einen Zweitstart und beendete sich wortlos.
#   b) Der Einstellungsdialog war zerschossen (Screenshot): die automatische
#      Platzierung im TableLayoutPanel ueberspringt UNSICHTBARE Controls, und
#      `_rdHinweis` ist im Regelfall unsichtbar - ab dort rutschte alles um
#      GENAU EINE Zelle.
#
# ⚠ WAS HIER NICHT GEHT, UND DAS GEHOERT GESAGT: es gibt kein Windows auf dem
# Bauserver. Weder die Mutex-Semantik noch die WinForms-Layoutrechnung lassen
# sich ausfuehren. Geprueft werden deshalb REGELN ueber den Quelltext - die
# Eigenschaft "deterministisch platziert" ist genau das, was sich so pruefen
# laesst, und sie ist unabhaengig von der Ursache richtig.
print("\n=== 27) Update-Neustart und Dialog-Platzierung (1.0.5) ===")

_prog27 = _ohne_komm25(_quelle25("Program.cs"))
_set27 = _ohne_komm25(_quelle25("Ui/SettingsWindow.cs"))
_txt27 = _quelle25("Localization/Texte.cs")

check("Program.cs und SettingsWindow.cs wurden gelesen",
      len(_prog27) > 500 and len(_set27) > 500)

# ── a) Der Mutex wird GESCHLOSSEN, nicht nur freigegeben ───────────────────
# Seit 1.0.13 passiert das nicht mehr beim Programmstart, sondern im Neustart
# nach dem Austausch (`TrayApplicationContext.NachAktualisierungNeuStarten`) –
# die Lehre ist dieselbe: erst `Dispose()` gibt den NAMEN frei.
_frei27 = _schnitt21(_prog27, "internal static void EinzelinstanzFreigeben()",
                     "internal static void EinzelinstanzZurueckholen()")
_zurueck27 = _schnitt21(_prog27, "internal static void EinzelinstanzZurueckholen()",
                        "private static void Starten()")
check("Positivkontrolle: Freigeben und Zurueckholen sind geschnitten",
      len(_frei27) > 50 and len(_zurueck27) > 50)
check("Program.cs gibt den Mutex frei", "ReleaseMutex()" in _frei27)
check("UND schliesst ihn (Dispose) - erst das gibt den NAMEN frei",
      0 <= _frei27.find("ReleaseMutex()") < _frei27.find("m.Dispose();"))
check("danach ist das Feld null (kein Zugriff auf ein totes Handle)",
      0 <= _frei27.find("_instanceLock = null;") < _frei27.find("m.Dispose();"))

# ⚠ DIE REIHENFOLGE IST DIE AUSSAGE: die Sperre MUSS geschlossen sein, BEVOR
#   die neue Fassung startet – danach ist der Name schon vergeben. Und das
#   Tray-Symbol geht vorher weg: ein hart beendeter Prozess raeumt es nicht ab.
_tray27 = _cs_nurcode21(_quelle25("TrayApplicationContext.cs"))
_ns27 = _schnitt21(_tray27, "private void NachAktualisierungNeuStarten()",
                   "private void ShowTrayError")
_i27 = [_ns27.find(x) for x in ("_trayIcon.Visible = false;",
                                "Program.EinzelinstanzFreigeben();",
                                "Aktualisierung.NeueFassungStarten()",
                                "Prozessende.Hart(0);")]
check("Neustart: Symbol weg -> Sperre zu -> neue Fassung -> hart beenden",
      all(i >= 0 for i in _i27) and _i27 == sorted(_i27))
check("  … und der Hart-Ausstieg haengt am GELUNGENEN Start",
      re.search(r"if\s*\(\s*Aktualisierung\.NeueFassungStarten\(\)\s*\)\s*\{"
                r"\s*Prozessende\.Hart\(0\);\s*\}", _ns27) is not None)

# ⚠ SCHLAEGT DER START FEHL, GEHOERT DIE SPERRE ZURUECK. Ohne das liefe diese
#   Instanz ungeschuetzt weiter - ein zweiter Start erzeugte eine zweite
#   Instanz.
check("nach einem gescheiterten Start wird die Sperre zurueckgeholt",
      _i27[3] >= 0 and _ns27.find("Program.EinzelinstanzZurueckholen();") > _i27[3]
      and "new Mutex(initiallyOwned: true, SingleInstanceName" in _zurueck27)

# ⚠ `using var` KANN DAS NICHT ABBILDEN: die Sperre wird zwischendurch
#   geschlossen und ggf. neu belegt.
check("die Sperre haengt nicht an `using var` (die Neubelegung braucht "
      "try/finally)",
      "using var instanceLock" not in _prog27
      and "using var _instanceLock" not in _prog27)
check("stattdessen wird sie im finally freigegeben",
      "_instanceLock?.Dispose();" in _prog27)

# ── b) Die Zelle wird ANGEGEBEN, nicht der Reihe nach vergeben ─────────────
_add27 = ""
_i_add = _set27.find("private static void AddRow(")
if _i_add >= 0:
    _tiefe = 0
    _begonnen = False
    for _i in range(_i_add, len(_set27)):
        if _set27[_i] == "{":
            _tiefe += 1
            _begonnen = True
        elif _set27[_i] == "}":
            _tiefe -= 1
            if _begonnen and _tiefe == 0:
                _add27 = _set27[_i_add:_i + 1]
                break
check("AddRow wurde geschnitten", len(_add27) > 200)

# ⚠ DAS IST DER FIX: kein `Controls.Add(x)` mit EINEM Argument mehr. Genau so
#   entstand die Verschiebung - die Layout-Engine verteilt automatisch, und
#   unsichtbare Controls fallen dabei heraus.
import re as _re27
_einarg = _re27.findall(r"layout\.Controls\.Add\(\s*(\w+)\s*\)", _add27)
check("AddRow platziert KEIN Control mehr ohne Zellenangabe "
      "(unsichtbare Controls verschoben sonst alles danach)",
      not _einarg)
check("sondern gibt Spalte und Zeile an",
      len(_re27.findall(r"layout\.Controls\.Add\([^;]*,\s*\d+\s*,\s*zeile\)",
                        _add27)) >= 2)
check("die Zeilennummer kommt aus den bereits angelegten RowStyles",
      "layout.RowStyles.Count" in _add27)
check("und RowCount wird mitgefuehrt", "layout.RowCount" in _add27)

# ⚠ ZEILEN OHNE BESCHRIFTUNG GEHOEREN UEBER BEIDE SPALTEN. Sonst bleibt der
#   Fliesstext in der rechten Spalte und bricht frueher um als noetig - im
#   Screenshot war der Hotkey-Hinweis auf Handbreite gequetscht.
check("eine Zeile ohne Beschriftung geht ueber beide Spalten",
      "SetColumnSpan(editor, 2)" in _add27)
check("und legt dafuer gar kein leeres Label an (das waere die Zelle, die "
      "den Sprung verhindert)",
      _add27.find("caption.Length == 0") < _add27.find("new Label"))

# ── Die Trennlinie darf die Zeile nicht umbrechen lassen ───────────────────
# Ein FlowLayoutPanel bricht um, sobald ein Element nicht mehr passt: eine zu
# breite Linie rutschte unter die Ueberschrift und machte die Zeile doppelt so
# hoch. Im schmalsten erlaubten Fenster (MinimumSize 420) muss sie danebenpassen.
_lin = _re27.search(r"Height = 1,\s*Width = (\d+),", _set27)
check("die Trennlinie hat eine Breite", _lin is not None)
check("und sie passt ins schmalste erlaubte Fenster",
      _lin is not None and int(_lin.group(1)) <= 260)

# ── Der Loeschknopf sagt, was ein Klick TUT ────────────────────────────────
# ⚠ Feld UND Knopf trugen beide "keine" - das eine ist der ZUSTAND, das andere
#   eine AKTION. Zwei Bedienelemente nebeneinander mit demselben Wort sind
#   nicht auseinanderzuhalten (Screenshot 2026-09-14).
check("der Hotkey-Loeschknopf traegt NICHT denselben Text wie das Feld",
      "_hotkeyLoeschen.Text = Texte.HotkeyKeine;" not in _set27)
check("sondern einen eigenen", "_hotkeyLoeschen.Text = Texte.HotkeyLoeschen;"
      in _set27)
check("und der ist in beiden Sprachen gefuellt",
      'HotkeyLoeschen => T("' in _txt27
      and _re27.search(r'HotkeyLoeschen => T\("([^"]+)",\s*"([^"]+)"\)', _txt27)
      is not None)
_hl = _re27.search(r'HotkeyLoeschen => T\("([^"]+)",\s*"([^"]+)"\)', _txt27)
_hk = _re27.search(r'HotkeyKeine => T\("([^"]+)",\s*"([^"]+)"\)', _txt27)
check("und unterscheidet sich vom Zustandstext",
      _hl is not None and _hk is not None and _hl.group(1) != _hk.group(1))

# ── Version hochgezaehlt und begruendet ────────────────────────────────────
# Eine Client-Aenderung ohne hoehere Version erreicht keinen Arbeitsplatz: der
# Update-Weg vergleicht Versionen, nicht Dateien.
_csproj27 = _quelle25("AiMouse.csproj")
_v27 = _re27.search(r"<Version>([\d.]+)</Version>", _csproj27)
check("die csproj nennt eine Version", _v27 is not None)
check("sie ist hochgezaehlt (>= 1.0.5)",
      _v27 is not None
      and tuple(int(x) for x in _v27.group(1).split(".")) >= (1, 0, 5))
check("und in der Chronik der csproj begruendet",
      _v27 is not None and _v27.group(1) in _csproj27.replace(
          "<Version>%s</Version>" % _v27.group(1), "", 1))


# ══════════════════════════════════════════════════════════════════════════
# 28. Die Anwendung laesst sich beenden (1.0.6, 2026-09-14)
# ══════════════════════════════════════════════════════════════════════════
# GEMELDET: „die AiMouse.exe (1.0.5) haengt sich so auf, dass sie nicht ohne
# System-Neustart zu entfernen ist." Zwei Prozesse, leere Fenster,
# Tray-Symbole blieben, `taskkill /F` wirkungslos.
#
# URSACHE: `ZiehbarPruefer` erzeugte JE ABFRAGE einen STA-Thread und gab ihn
# nach der Zeitgrenze auf. Antwortet die Zielanwendung nicht, bleibt der
# Thread im Kernel-Wait stehen – mit COM-Apartment und Proxy. Sie haeuften
# sich an; `ExitProcess` terminiert sie beim Beenden, ohne dass sie ihre
# OLE32-Sperren freigeben, und die Detach-Sequenz deadlockt.
#
# ⚠ GEPRUEFT WIRD DIE EIGENSCHAFT: „es entsteht hoechstens EIN Thread" und
# „das Beenden kann nicht an einer Detach-Sequenz haengen" – nicht, dass
# irgendwo ein bestimmtes Wort vorkommt.
print("\n=== 28. Beenden: kein Thread-Leck, kein Haenger ===")

_zp28 = _quelle25("Input/ZiehbarPruefer.cs")
_pe28 = _quelle25("Start/Prozessende.cs")
_pr28 = _quelle25("Program.cs")
_nm28 = _quelle25("Interop/NativeMethods.cs")


def _ohne_komm28(s):
    """Entfernt `//`-Zeilen UND `/* */`-Bloecke.

    ⚠ PFLICHT, und `_ohne_komm25` reicht dafuer NICHT: die Begruendungen in
    `Program.cs` und `Prozessende.cs` stehen in Blockkommentaren und nennen
    jede gepruefte Eigenschaft woertlich („TerminateProcess", „ExitProcess",
    „ein einziger Worker"). Wer sie mitliest, prueft seine eigene Erklaerung –
    im Projekt fuenfzehnmal bezahlt.
    """
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S)
    return "\n".join(z for z in s.split("\n") if not z.lstrip().startswith("//"))


_zp28k = _ohne_komm28(_zp28)
_pe28k = _ohne_komm28(_pe28)
_pr28k = _ohne_komm28(_pr28)

check("ZiehbarPruefer und Prozessende liegen vor",
      bool(_zp28) and bool(_pe28))

# Positivkontrolle: ohne sie waere jede Abwesenheits-Pruefung unten trivial
# wahr, sobald der Kommentar-Entferner zu viel wegnimmt.
check("der Kommentar-Entferner laesst Code stehen (Positivkontrolle)",
      "LiegtObjektUnter" in _zp28k and "TerminateProcess" in _pe28k)
check("und entfernt Blockkommentare wirklich",
      "OLE32" in _pe28 and "OLE32" not in _pe28k)


def _rumpf28(quelle, signatur):
    """Schneidet einen Methodenrumpf ueber Klammerzaehlung heraus.

    ⚠ TAUGT NUR FUER METHODEN MIT BLOCK-RUMPF. Ein Ausdruckskoerper (`=>`)
    hat keine oeffnende Klammer – die Suche naehme die der NAECHSTEN Methode
    und der Schnitt waere fremder Code (im Projekt bei `GestenTasteAus` und
    `Normiert` je einmal bezahlt). Beide hier geprueften Methoden haben einen
    Block.
    """
    i = quelle.find(signatur)
    if i < 0:
        return ""
    a = quelle.find("{", i)
    if a < 0:
        return ""
    tiefe = 0
    for j in range(a, len(quelle)):
        if quelle[j] == "{":
            tiefe += 1
        elif quelle[j] == "}":
            tiefe -= 1
            if tiefe == 0:
                return quelle[a:j + 1]
    return ""


_abfrage28 = _rumpf28(_zp28k, "public static bool LiegtObjektUnter")
_schleife28 = _rumpf28(_zp28k, "private static void WorkerSchleife")
_start28 = _rumpf28(_zp28k, "private static bool WorkerSicherstellen")

check("die drei Rumpf-Schnitte greifen (Positivkontrolle)",
      bool(_abfrage28) and bool(_schleife28) and bool(_start28))

# ── Kein Thread je Abfrage – das ist der Kern ──────────────────────────────
check("die Abfrage erzeugt KEINEN Thread mehr",
      "new Thread" not in _abfrage28)
check("es gibt in der ganzen Datei nur EINE Thread-Erzeugung",
      _zp28k.count("new Thread") == 1)
check("und sie steht im Start des Workers, nicht in der Abfrage",
      "new Thread" in _start28)

# ── Besetzt heisst ueberspringen, nicht anstellen ──────────────────────────
check("die Abfrage prueft, ob der Worker frei ist",
      re.search(r"Interlocked\.CompareExchange\(\s*ref\s+_beschaeftigt\s*,\s*1\s*,\s*0\s*\)",
                _abfrage28) is not None)
check("und gibt bei besetztem Worker sofort auf",
      re.search(r"CompareExchange\([^;]*_beschaeftigt[^;]*\)\s*!=\s*0\s*\)\s*\{\s*return\s+false",
                _abfrage28, re.S) is not None)

# ⚠ DIE FREIGABE GEHOERT DEM WORKER. Gaebe der Aufrufer nach dem Timeout frei,
#    entstuende beim naechsten Halten ein Auftrag an einen Thread, der noch im
#    alten haengt – und das Leck waere zurueck, nur eine Ebene tiefer.
check("der Aufrufer gibt den Worker nach einem Timeout NICHT frei",
      _abfrage28.count("Interlocked.Exchange(ref _beschaeftigt, 0)") <= 1)
check("der Worker gibt sich selbst wieder frei",
      "Interlocked.Exchange(ref _beschaeftigt, 0)" in _schleife28)

# ── Reihenfolge: erst melden, dann freigeben ───────────────────────────────
_iSet28 = _schleife28.find("_fertig.Set()")
_iFrei28 = _schleife28.find("Interlocked.Exchange(ref _beschaeftigt, 0)")
check("im Worker steht das Melden VOR dem Freigeben",
      0 <= _iSet28 < _iFrei28)

# ── Alt-Signal verwerfen ───────────────────────────────────────────────────
# Ein AutoResetEvent bleibt signalisiert, wenn niemand wartet: nach einem
# Timeout-Auftrag kaeme der naechste Wait sofort durch – mit dem Ergebnis des
# VORIGEN Punktes.
_iReset28 = _abfrage28.find("_fertig.Reset()")
_iAuftrag28 = _abfrage28.find("_auftrag.Set()")
check("das Fertig-Signal wird vor dem neuen Auftrag zurueckgesetzt",
      0 <= _iReset28 < _iAuftrag28)

# ── Der Worker blockiert das Beenden nicht ─────────────────────────────────
check("der Worker ist ein Hintergrund-Thread",
      "IsBackground = true" in _start28)
check("und laeuft im STA (COM verlangt es)",
      "SetApartmentState(ApartmentState.STA)" in _start28)

# ── Das Netz darunter: Prozessende ─────────────────────────────────────────
check("NativeMethods deklariert TerminateProcess",
      "TerminateProcess" in _ohne_komm28(_nm28))
check("und GetCurrentProcess",
      "GetCurrentProcess" in _ohne_komm28(_nm28))

check("Prozessende.Hart ruft TerminateProcess",
      re.search(r"NativeMethods\.TerminateProcess\(\s*NativeMethods\.GetCurrentProcess\(\)",
                _pe28k) is not None)

# ⚠ `Environment.Exit` ist KEIN Ersatz: es muendet selbst in `ExitProcess`,
#    also genau in die Sequenz, die haengen kann. Es darf nur der Rueckfall
#    HINTER dem TerminateProcess sein.
_iTerm28 = _pe28k.find("TerminateProcess")
_iEnv28 = _pe28k.find("Environment.Exit")
check("Environment.Exit steht nur hinter TerminateProcess (Rueckfall)",
      _iTerm28 >= 0 and (_iEnv28 < 0 or _iEnv28 > _iTerm28))

# ── Main beendet auf JEDEM Weg hart ────────────────────────────────────────
_main28 = _rumpf28(_pr28k, "private static void Main()")
check("der Main-Schnitt greift (Positivkontrolle)", bool(_main28))
check("Main ruft den Rumpf ueber eine eigene Methode",
      "Starten()" in _main28)
check("und beendet danach hart",
      "Prozessende.Hart" in _main28)
_iStarten28 = _main28.find("Starten()")
_iHart28 = _main28.find("Prozessende.Hart")
check("in dieser Reihenfolge – erst laufen, dann beenden",
      0 <= _iStarten28 < _iHart28)

# ⚠ Ohne eigene Methode liefe jedes `return` im Rumpf am harten Ende vorbei.
check("der Rumpf liegt wirklich in Starten() und nicht mehr in Main()",
      "private static void Starten()" in _pr28k
      and "Application.Run" not in _main28)

# ── Wachhund ueber dem Aufraeumen ──────────────────────────────────────────
check("Program startet den Wachhund",
      "Prozessende.WachhundStarten()" in _pr28k)
_iWach28 = _pr28k.find("Prozessende.WachhundStarten()")
_iDisp28 = _pr28k.find("context.Dispose()")
check("und zwar VOR dem Aufraeumen, nicht danach",
      0 <= _iWach28 < _iDisp28)
check("das Aufraeumen laeuft auch bei einer Ausnahme (finally)",
      re.search(r"finally\s*\{[^}]*WachhundStarten\(\)[^}]*context\.Dispose\(\)",
                _pr28k, re.S) is not None)

check("der Wachhund ist ein eigener Thread, kein Pool-Timer",
      "new Thread" in _pe28k and "System.Threading.Timer" not in _pe28k)
check("er ist ein Hintergrund-Thread",
      "IsBackground = true" in _pe28k)
check("und laeuft nur einmal (idempotent)",
      re.search(r"Interlocked\.Exchange\(\s*ref\s+_wachhundLaeuft\s*,\s*1\s*\)\s*!=\s*0",
                _pe28k) is not None)

# ── Version ────────────────────────────────────────────────────────────────
_csproj28 = _quelle25("AiMouse.csproj")
_v28 = re.search(r"<Version>([\d.]+)</Version>", _csproj28)
check("die Version ist auf mindestens 1.0.6 hochgezaehlt",
      _v28 is not None
      and tuple(int(x) for x in _v28.group(1).split(".")) >= (1, 0, 6))
check("und der Fehler ist in der Chronik der csproj benannt",
      "nicht ohne System-Neustart" in _csproj28)



# ════════════════════════════════════════════════════════════════════════════
# 29. Die neue Fassung wurde ENDLOS geholt (gemeldet 2026-09-14, 1.0.7)
#
# „es wird JETZT JEDESMAL die neue exe auf den Rechner kopiert" – zwischen zwei
# Screenshots im Abstand einer Minute lagen zwei volle Zyklen zu je 66 MB. Auf
# Platte lag bereits 1.0.6, im Speicher lief weiter 1.0.5.
#
# ZWEI URSACHEN, und dieser Abschnitt haelt beide fest:
#   a) SERVER – `klient_version()` las die csproj (den QUELLTEXT), ausgeliefert
#      wird aber die gebaute EXE. Auf ECHT gemessen: csproj 10:39:48, EXE
#      10:41:43. In diesen 1 min 55 s behauptete der Server eine Version, die er
#      nicht lieferte. Das Fenster geht bei JEDEM Rollout auf.
#   b) CLIENT – ohne Gedaechtnis ueber den letzten Versuch ist ein Update eine
#      Endlosschleife (dieselbe Klasse wie „ein Zeitdeckel ohne Gedaechtnis ist
#      eine wiederkehrende Rechnung", OneNote 06.09.).
#
# ⚠ DIE ERSTE ANTWORT AUF (a) WAR EIN RIEGEL, UND DER HAT DIE ANZEIGE
# ERSCHLAGEN – gemeldet am 2026-09-14 („Du hast die Versionsanzeige unter
# AI-Maus → Anwendung holen unterschlagen"). `klient_version()` schwieg,
# solange `bau_noetig()` wahr war; das ist nach JEDEM Rollout der Fall, auf
# ECHT gemessen 59 Minuten lang (csproj 11:47, EXE 12:46). In dieser Zeit stand
# in der Kachel KEINE Version, waehrend der Knopf daneben ein Paket auslieferte.
#
# ⚠ DIESER ABSCHNITT HIELT DAS SYMPTOM ALS ZUSAGE FEST („bei Drift meldet der
# Server 'unbekannt'") – ein Waechter, der das Symptom fuer die Zusage haelt,
# macht die Regression dauerhaft und lehnt jede Behebung ab (Register). Die
# Zusage lautet jetzt: gemeldet wird die Version der AUSGELIEFERTEN Anwendung,
# aus ihr selbst gelesen. Die Schleife ist damit strukturell unmoeglich statt
# unterdrueckt – und die Anzeige stimmt in JEDEM Zustand.
#
# ⚠ (a) WIRD AUSGEFUEHRT, NICHT GELESEN. Ob `klient_version()` bei einer Drift
# wirklich die alte Nummer nennt, kann eine Quelltext-Pruefung nicht
# beantworten – und die Kommentare des Fixes nennen die Namen dutzendfach, eine
# Textsuche laese also die eigene Begruendung (Register, vierzehnter Fall).
print("\n── 29. Update-Schleife: Drift + Gedaechtnis ─────────────────────")

import tempfile as _tf29
import os as _os29


def _rsrc_dir29(eintraege):
    """Ein IMAGE_RESOURCE_DIRECTORY mit Id-Eintraegen ``(id, zeiger)``."""
    b = struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(eintraege))
    for kid, z in eintraege:
        b += struct.pack("<II", kid, z)
    return b


def _versionsblock29(a, b_, c, d):
    """VS_VERSION_INFO mit VS_FIXEDFILEINFO – so viel, wie die Regel braucht."""
    kopf = "VS_VERSION_INFO\0".encode("utf-16-le")
    fuell = b"\0" * ((4 - (len(kopf) + 6) % 4) % 4)
    ffi = struct.pack("<II", 0xFEEF04BD, 0x00010000)
    ffi += struct.pack("<II", (a << 16) | b_, (c << 16) | d)   # FileVersion
    ffi += struct.pack("<II", (a << 16) | b_, (c << 16) | d)   # ProductVersion
    ffi += b"\0" * 24
    rumpf = kopf + fuell + ffi
    return struct.pack("<HHH", len(rumpf) + 6, len(ffi), 0) + rumpf


def _pe29(version=(1, 2, 3, 0), koeder=None, krumm=False):
    """Eine winzige, gueltige PE-Datei, deren RT_VERSION ``version`` traegt.

    ⚠ ``koeder`` legt einen ZWEITEN Versionsblock unter einem anderen
    Ressourcentyp ab, und zwar VOR dem echten. Das ist kein Kunstgriff, sondern
    die Lage in der ECHTEN Anwendung: dort steht (gemessen 2026-09-14 auf DEV)
    Microsofts Laufzeit-Block bei Byte 9.590.334 vor unserem bei 9.609.534. Wer
    „den ersten Treffer" nimmt, meldet 8.0.3126.42015 statt 1.0.7 – „der erste
    ist keine Identitaet" (Register).

    ⚠ ``krumm`` laesst den Dateneintrag VOR die Sektion zeigen. Ohne die
    Bereichspruefung im Parser ist das kein Fehler, sondern ein NEGATIVER
    Python-Schnitt – er liefert dann Bytes vom ENDE der Sektion, und der Server
    meldete eine Version, die an dieser Stelle gar nicht steht. Nur mit diesem
    Fall ist die Pruefung ueberhaupt messbar; ohne ihn waere sie eine Zeile,
    deren Entfernen nichts aendert (Register).
    """
    rva = 0x4000
    echt = _versionsblock29(*version)
    fake = _versionsblock29(*koeder) if koeder else b""
    namen = (("koeder",) if koeder else ()) + ("echt",)
    rohe = {"koeder": fake, "echt": echt}

    p = 16 + len(namen) * 8          # hinter dem Typ-Verzeichnis
    lage = {}
    for n in namen:
        lage[n + "_d2"] = p; p += 24
        lage[n + "_d3"] = p; p += 24
        lage[n + "_de"] = p; p += 16
    for n in namen:
        lage[n + "_daten"] = p
        p += len(rohe[n]) + ((4 - len(rohe[n]) % 4) % 4)
    gesamt = p                        # Laenge der ganzen .rsrc-Sektion

    typen = ([(24, 0x80000000 | lage["koeder_d2"])] if koeder else [])
    typen.append((16, 0x80000000 | lage["echt_d2"]))
    blob = _rsrc_dir29(typen)
    for n in namen:
        blob += _rsrc_dir29([(1, 0x80000000 | lage[n + "_d3"])])
        blob += _rsrc_dir29([(1033, lage[n + "_de"])])
        if krumm and n == "echt":
            # Zeigt um eine ganze Sektionslaenge zu frueh: der Schnitt landet
            # rechnerisch GENAU auf dem Koeder-Block.
            blob += struct.pack("<IIII", rva + lage["koeder_daten"] - gesamt,
                                len(fake), 0, 0)
        else:
            blob += struct.pack("<IIII", rva + lage[n + "_daten"], len(rohe[n]), 0, 0)
    for n in namen:
        blob += rohe[n] + b"\0" * ((4 - len(rohe[n]) % 4) % 4)

    lf, opt_gr, roh_off = 0x80, 240, 0x400
    kopf = bytearray(roh_off)
    kopf[0:2] = b"MZ"
    struct.pack_into("<I", kopf, 0x3C, lf)
    kopf[lf:lf + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", kopf, lf + 4, 0x8664, 1, 0, 0, 0, opt_gr, 0x22)
    struct.pack_into("<8s", kopf, lf + 24 + opt_gr, b".rsrc")
    struct.pack_into("<IIII", kopf, lf + 24 + opt_gr + 8,
                     len(blob), rva, len(blob), roh_off)
    return bytes(kopf) + blob


def _drift29(exe_alter_als_quelle):
    """Fuehrt `klient_version()` in einem Sandkasten aus.

    `exe_alter_als_quelle=True` stellt den gemeldeten Zustand her: der
    Quelltext ist neuer als die ausgelieferte Anwendung.
    Rueckgabe: was der Server melden wuerde.
    """
    with _tf29.TemporaryDirectory() as d:
        w = Path(d)
        (w / "src").mkdir()
        cs = w / "src" / "AiMouse.csproj"
        cs.write_text("<Project><PropertyGroup><Version>2.5.1</Version>"
                      "</PropertyGroup></Project>", encoding="utf-8")
        # ⚠ EINE ECHTE PE-DATEI MIT VERSIONS-RESSOURCE, KEIN „MZ" + Nullen.
        # Bei DRIFT traegt die ausgelieferte Anwendung die VORIGE Fassung
        # (2.5.0), waehrend die csproj schon 2.5.1 nennt – genau der gemeldete
        # Zustand. Ist sie aktuell, traegt sie 2.5.1 wie ihr Quelltext.
        exe = w / "AiMouse.exe"
        exe.write_bytes(_pe29((2, 5, 0, 0) if exe_alter_als_quelle
                              else (2, 5, 1, 0)))

        # Zeiten setzen: die EXE vor bzw. nach dem Quelltext.
        t = 1_700_000_000
        _os29.utime(cs, (t, t))
        _os29.utime(exe, (t - 120, t - 120) if exe_alter_als_quelle
                    else (t + 120, t + 120))

        # ⚠ `quellen_stand()` GEHOERT MIT GESTELLT. Es laeuft sonst ueber den
        # ECHTEN Quellbaum, und `bau_noetig()` vergleicht die Sandkasten-EXE
        # gegen dessen Zeitstempel – das Ergebnis waere immer "Drift", und die
        # Gegenrichtung dieser Messung nie pruefbar.
        # ⚠ `bau_noetig` UND `paket_vorhanden` MUESSEN AUF DIE ECHTEN ZURUECK.
        # Ein frueherer Abschnitt dieses Waechters setzt sie dauerhaft auf
        # `True`/`False` und stellt sie NICHT zurueck – damit meldete
        # `klient_version()` hier immer "", und die Gegenrichtung war nicht
        # pruefbar (Register: Zustandsleck im Harness).
        alt_exe, alt_cs = am.exe_pfad, am.csproj_pfad
        alt_qs, alt_bn, alt_pv = am.quellen_stand, am.bau_noetig, am.paket_vorhanden
        try:
            am.exe_pfad = lambda: exe
            am.csproj_pfad = lambda: cs
            am.quellen_stand = lambda: _os29.stat(cs).st_mtime
            am.bau_noetig = _ECHT_BAU_NOETIG
            am.paket_vorhanden = _ECHT_PAKET_VORHANDEN
            return am.klient_version()
        finally:
            am.exe_pfad, am.csproj_pfad = alt_exe, alt_cs
            am.quellen_stand, am.bau_noetig = alt_qs, alt_bn
            am.paket_vorhanden = alt_pv


_ohne29 = sicher(_drift29, True)
_mit29 = sicher(_drift29, False)

# ⚠ DIE ZUSAGE HAT SICH GEAENDERT (2026-09-14, „Versionsanzeige unterschlagen"):
# frueher stand hier „bei Drift meldet der Server 'unbekannt'". Das war das
# SYMPTOM, nicht die Zusage – und es kostete die Anzeige in der Kachel. Gemeldet
# wird jetzt, was im Paket liegt; bei Drift ist das die VORIGE Fassung.
check("bei DRIFT meldet der Server die Version des PAKETS (ist: %r)" % (_ohne29,),
      _ohne29 == "2.5.0")
check("und NICHT die des Quelltextes (das war die Update-Schleife)",
      _ohne29 != "2.5.1")
check("und schweigt NICHT – sonst ist die Anzeige leer (der gemeldete Fall)",
      _ohne29 != "")
check("ist die EXE aktuell, wird deren Version gemeldet (ist: %r)" % (_mit29,),
      _mit29 == "2.5.1")
# ⚠ POSITIVKONTROLLE: ohne sie waeren die Vergleiche oben auch dann erfuellt,
# wenn die Messung immer dasselbe liefert – und der Waechter damit wertlos.
check("Positivkontrolle: die Messung unterscheidet die beiden Lagen",
      _mit29 != "" and _mit29 != _ohne29)

# ── Client: die Bremse und ihre Bausteine ──────────────────────────────────
_akt29 = _quelle25("Update/Aktualisierung.cs")
_cfg29 = _quelle25("Configuration/ConfigStore.cs")
_prg29 = _quelle25("Program.cs")


def _codeonly29(s):
    """C#-Kommentare raus – sonst liest der Waechter seine eigene Begruendung.

    Bewusst die schlichte Variante (nur ganze Kommentarzeilen): ein
    zeichenweiser Zustandsautomat stolpert ueber verbatim-Literale wie
    @"Software\\AiMouse" (am 2026-09-09 in dieser Datei bezahlt).
    """
    aus = []
    for z in s.splitlines():
        t = z.strip()
        if t.startswith("//") or t.startswith("/*") or t.startswith("*"):
            continue
        aus.append(z)
    return "\n".join(aus)


_aktc29 = _codeonly29(_akt29)
_cfgc29 = _codeonly29(_cfg29)
_prgc29 = _codeonly29(_prg29)

check("Positivkontrolle: der Kommentar-Filter hat wirklich gefiltert",
      "SCHLEIFEN-BREMSE" in _akt29 and "SCHLEIFEN-BREMSE" not in _aktc29)

check("der Client merkt sich den Versuch (ConfigStore)",
      "MerkeUpdateVersuch" in _cfgc29 and "LadeUpdateVersuch" in _cfgc29)
check("gemerkt wird das PAAR Ziel + eigene Fassung",
      re.search(r'SetValue\("UpdateVersuchZiel"', _cfgc29) is not None
      and re.search(r'SetValue\("UpdateVersuchVon"', _cfgc29) is not None)
check("die Bremse fragt das Gedaechtnis ab",
      "LadeUpdateVersuch()" in _aktc29)
# ⚠ WAS HIER NICHT ZU MESSEN IST: ob die Bremse WIRKT. Eine totgelegte
# Bedingung (`if (false && ...)`) liesse jede Textpruefung gruen – das hat eine
# Gegenprobe gezeigt. Die Wirkung misst `tests/live_update_bremse_dev.py`,
# indem es die ECHTE Klasse uebersetzt und den Ablauf faehrt. Hier bleibt nur
# die schwache Aussage, dass niemand die Bedingung offensichtlich abschaltet.
check("und ihre Bedingung ist nicht totgelegt",
      re.search(r"if\s*\(\s*(false|0)\s*&&", _aktc29) is None)
check("und vergleicht BEIDES – Ziel und Ausgangslage",
      re.search(r"string\.Equals\(\s*gZiel\s*,", _aktc29) is not None
      and re.search(r"string\.Equals\(\s*gVon\s*,\s*EigeneAnzeige", _aktc29)
      is not None)

# ⚠ DIE REIHENFOLGE IST DIE FEHLERRICHTUNG: gemerkt wird NACH dem Ablegen.
# Vor dem Laden gemerkt wuerde ein einziger Verbindungsabbruch das Update bis
# zum naechsten Versionswechsel blockieren.
# Seit 1.0.13 heisst „erfolgreich abgelegt": AUSGETAUSCHT (Sofort-Austausch).
_iMove29 = _aktc29.find("Austauschen(exe, neu)")
_iMerk29 = _aktc29.find("MerkeUpdateVersuch(")
check("gemerkt wird NACH dem erfolgreichen Austausch, nicht vor dem Laden",
      0 <= _iMove29 < _iMerk29)

# ── Der Rueckstand `.alt` ──────────────────────────────────────────────────
check("das Aufraeumen von `.alt` ist eine eigene Funktion",
      "RueckstandAufraeumen" in _aktc29)
check("und haengt NICHT mehr am Vorhandensein einer `.neu`",
      "RueckstandAufraeumen()" in _prgc29)

# ── Version + Chronik (Eigenschaft, keine feste Zahl) ─────────────────────
_csp29 = _quelle25("AiMouse.csproj")
_mv29 = re.search(r"<Version>([\d.]+)</Version>", _csp29)
_vers29 = _mv29.group(1) if _mv29 else ""
check("die Version ist auf mindestens 1.0.7 hochgezaehlt",
      bool(_vers29) and tuple(int(x) for x in _vers29.split(".")) >= (1, 0, 7))
check("die gesetzte Version ist in der csproj-Chronik begruendet",
      bool(_vers29) and ("%s (" % _vers29) in _csp29)
_chr29 = [tuple(int(x) for x in v.split("."))
          for v in re.findall(r"<!--\s*(\d+\.\d+\.\d+)\s*\(", _csp29)]
check("und sie ist die hoechste dort genannte",
      bool(_chr29 and _vers29)
      and max(_chr29) == tuple(int(x) for x in _vers29.split(".")))


# ════════════════════════════════════════════════════════════════════════════
# 30. Die Versionsanzeige unter „Anwendung holen" (gemeldet 2026-09-14)
#
# „Du hast die Versionsanzeige unter User Kachel -> AI-Maus -> Anwendung holen
# unterschlagen." Zutreffend, und die Ursache war meine: ein Wert wurde fuer
# ZWEI Fragen benutzt. `klient_version()` schwieg, solange ein Bau ausstand –
# fuer den Client richtig (nicht aktualisieren), fuer die Kachel eine
# Falschaussage durch Schweigen: der Knopf lieferte ein Paket aus, dessen
# Version niemand mehr nannte. Auf ECHT gemessen ging das Fenster bei jedem
# Rollout auf, am 2026-09-14 von 11:47 (csproj) bis 12:46 (EXE) – 59 Minuten.
#
# Die Antwort ist die EINE Quelle, die nicht driften kann: die Anwendung
# selbst. `_pe_version` liest ihre Ressource RT_VERSION – dieselbe Zahl, die
# Windows in den Dateieigenschaften zeigt.
#
# ⚠ AUSGEFUEHRT, NICHT GELESEN. Ob der Parser den RICHTIGEN der beiden
# Versionsbloecke nimmt, kann eine Quelltext-Pruefung nicht beantworten.
print("\n── 30. Version aus der ausgelieferten Anwendung ──────────────────")

import tempfile as _tf30


def _pev30(daten):
    """`_pe_version` auf eine Datei mit genau diesem Inhalt."""
    with _tf30.TemporaryDirectory() as d:
        p = Path(d) / "AiMouse.exe"
        p.write_bytes(daten)
        return am._pe_version(p)


check("AUSGEFUEHRT: die Version kommt aus RT_VERSION",
      sicher(_pev30, _pe29((1, 0, 7, 0))) == "1.0.7")

# ⚠ DER KOEDER IST DER KERN DIESES ABSCHNITTS. In der echten Anwendung stehen
# ZWEI VS_VERSION_INFO-Bloecke, und Microsofts steht VORNE (gemessen auf DEV:
# 8.0.3126.42015 bei Byte 9.590.334, unserer bei 9.609.534). Ein Parser, der
# „den ersten Treffer" nimmt, meldet die Version der .NET-Laufzeit.
_mitk30 = _pe29((1, 0, 7, 0), koeder=(8, 0, 3126, 42015))
check("AUSGEFUEHRT: ein vorangestellter FREMDER Block taeuscht sie nicht",
      sicher(_pev30, _mitk30) == "1.0.7")
_j30 = _mitk30.find(b"\xbd\x04\xef\xfe")
_ms30, _ls30 = struct.unpack_from("<II", _mitk30, _j30 + 8)
check("Positivkontrolle: der Koeder steht wirklich VORNE (waere: %d.%d.%d.%d)"
      % (_ms30 >> 16, _ms30 & 0xFFFF, _ls30 >> 16, _ls30 & 0xFFFF),
      (_ms30 >> 16) == 8)

# ⚠ EIN KRUMMER ZEIGER IST DER GEFAEHRLICHSTE FALL: ohne Bereichspruefung wird
# daraus ein NEGATIVER Python-Schnitt, der Bytes vom Ende der Sektion liest –
# der Server meldete dann eine Version, die an der genannten Stelle gar nicht
# steht. Eine falsche Zahl ist schlimmer als keine.
check("AUSGEFUEHRT: ein Zeiger VOR die Sektion -> unbekannt",
      sicher(_pev30, _pe29((1, 0, 7, 0), koeder=(8, 0, 3126, 42015),
                           krumm=True)) == "")

# Stellen, die eine Datei unbrauchbar machen – jede muss "" ergeben, nie eine
# geratene Zahl. "" heisst "unbekannt", und der Client tut dann NICHTS.
check("keine PE-Datei -> unbekannt", sicher(_pev30, b"das ist keine EXE") == "")
check("abgeschnittene Datei -> unbekannt",
      sicher(_pev30, _pe29((1, 0, 7, 0))[:300]) == "")
# ⚠ Diese beiden treffen die AUSSEREN bzw. INNEREN Auffangzweige – die Faelle
# darueber kommen gar nicht bis dorthin, der Fehlerzweig waere sonst ungeprueft
# (gemessen: die Gegenprobe „geratene Zahl statt Schweigen" biss ohne sie nicht).
check("unlesbarer Pfad (Verzeichnis) -> unbekannt",
      sicher(lambda: am._pe_version(ROOT)) == "")
check("kaputtes Ressourcen-Verzeichnis -> unbekannt",
      sicher(_pev30, _pe29((1, 0, 7, 0))[:0x400 + 8]) == "")
_ohne30 = bytearray(_pe29((1, 0, 7, 0)))
_ohne30[_ohne30.find(b".rsrc"):_ohne30.find(b".rsrc") + 5] = b".text"
check("ohne .rsrc-Sektion -> unbekannt", sicher(_pev30, bytes(_ohne30)) == "")
check("Version 0.0.0.0 ist keine Auskunft",
      sicher(_pev30, _pe29((0, 0, 0, 0))) == "")

# Die csproj schreibt drei Stellen, die Ressource vier. Angezeigt wird die
# Form, die der Betreiber kennt – eine vierte Null ist keine Information.
check("1.0.7.0 wird als 1.0.7 gemeldet", sicher(_pev30, _pe29((1, 0, 7, 0))) == "1.0.7")
check("eine echte vierte Stelle bleibt stehen",
      sicher(_pev30, _pe29((1, 0, 7, 2))) == "1.0.7.2")

# ⚠ DAS MERKEN GEHOERT GEPRUEFT: `health` haengt an jedem Seitenaufbau und an
# jeder Anmeldung eines Arbeitsplatzes. Ohne Merker laege die Ressource bei
# JEDEM Abruf neu zu lesen (gemessen auf DEV: 1,35 MB in einer 66-MB-Datei).
_ev30 = _py_nurcode("exe_version")
check("exe_version merkt sich das Ergebnis je Datei-Stand",
      "_ver_merker" in _ev30)
check("und der Schluessel enthaelt Zeitstempel UND Groesse (ein Bau faellt auf)",
      "st_mtime_ns" in _ev30 and "st_size" in _ev30)


def _merk30():
    """Zwei Abrufe auf DIESELBE Datei – der zweite darf nicht neu lesen."""
    with _tf30.TemporaryDirectory() as d:
        p = Path(d) / "AiMouse.exe"
        p.write_bytes(_pe29((3, 1, 4, 0)))
        alt_pfad, alt_pev = am.exe_pfad, am._pe_version
        zaehler = {"n": 0}

        def gezaehlt(x):
            zaehler["n"] += 1
            return alt_pev(x)

        try:
            am.exe_pfad = lambda: p
            am._pe_version = gezaehlt
            a = am.exe_version()
            b = am.exe_version()
            return a, b, zaehler["n"]
        finally:
            am.exe_pfad, am._pe_version = alt_pfad, alt_pev


_a30, _b30, _n30 = sicher(_merk30) or ("", "", -1)
check("AUSGEFUEHRT: zweimal dieselbe Antwort (ist: %r/%r)" % (_a30, _b30),
      _a30 == _b30 == "3.1.4")
check("und GELESEN wird nur einmal (ist: %d)" % (_n30,), _n30 == 1)

# ── Die Anzeige haengt daran ───────────────────────────────────────────────
# Das Markup und der Renderer sind in Abschnitt 24 geprueft; hier geht es um
# die Kette dahinter: ohne das Feld in `health` bleibt die Kachel leer.
check("health liefert die Version weiterhin aus klient_version",
      '"klient_version": ai_mouse.klient_version()' in _main_code)
_amjs30 = (ROOT / "frontend" / "js" / "ai_mouse.js").read_text(encoding="utf-8")
check("und der Renderer schreibt sie in #am-version",
      "am-version" in _amjs30 and "_health.klient_version" in _amjs30)


# ═══════════════════════════════════════════════════════════════════════════
# 31) Vorgaben.cs ist ERZEUGT - und darf deshalb nicht verfolgt sein
# ═══════════════════════════════════════════════════════════════════════════
# ⚠ AUF ECHT WAR SIE EINE ZUENDSCHNUR: der Bau schreibt die Hauswerte hinein,
# die Datei war git-verfolgt und stand damit dauerhaft als geaendert im
# Arbeitsbaum. Die Update-Pille macht stash -> pull -> stash pop; genau so
# entstanden am 2026-09-14 Konfliktmarker in 20 Dateien und eine
# Neustart-Schleife des Dienstes.
print("\n=== 31) Vorgaben.cs: erzeugt, nicht versioniert ===")

import subprocess as _sp31

_VORG31 = "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs"


def _git31(*args):
    try:
        r = _sp31.run(["git", "-C", str(ROOT), *args],
                      capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout.strip()
    except Exception as e:  # noqa: BLE001
        return 99, f"!! {e}"


# ⚠ POSITIVKONTROLLE ZUERST - und sie ist die BEDINGUNG. Auf DEV scheitert git
# mit "dubiose Besitzverhaeltnisse"; eine leere Antwort saehe dann aus wie
# "nicht verfolgt" und der Waechter waere gruen, ohne etwas geprueft zu haben
# (am 2026-09-13 genau so passiert). "Konnte nicht laufen" darf nie wie
# "bestanden" aussehen.
_rc31, _egal = _git31("ls-files", "backend/ai_mouse.py")
_git_geht = (_rc31 == 0 and _egal.strip() == "backend/ai_mouse.py")
check("Positivkontrolle: git arbeitet hier ueberhaupt (sonst ist alles darunter wertlos)",
      _git_geht)

if _git_geht:
    _rc, _aus = _git31("ls-files", _VORG31)
    check("Vorgaben.cs ist NICHT von git verfolgt (ist: %r)" % (_aus,), _aus == "")
    _rc, _aus = _git31("check-ignore", _VORG31)
    check("…und wird von .gitignore wirklich erfasst", _rc == 0)
else:
    check("Vorgaben.cs ist NICHT von git verfolgt - NICHT PRUEFBAR", False)
    check("…und wird von .gitignore wirklich erfasst - NICHT PRUEFBAR", False)

# Der Grund steht in der .gitignore, nicht nur im Kopf der Datei.
_gi31 = (ROOT / ".gitignore").read_text(encoding="utf-8")
check("die .gitignore begruendet es (Auto-Update/stash pop)",
      "Vorgaben.cs" in _gi31 and "stash pop" in _gi31)

# ── Sie muss auch dann entstehen, wenn sie FEHLT ──────────────────────────
# Ein frischer Klon hat sie nicht mehr. Waere `_hauswerte_schreiben` darauf
# angewiesen, dass sie schon da ist, waere die Umstellung ein Bau, der nie
# wieder laeuft. AUSGEFUEHRT gemessen, nicht gelesen.
import tempfile as _tf31

def _erzeugt_bei_abwesenheit():
    with _tf31.TemporaryDirectory() as d:
        wurzel = Path(d)
        ziel = wurzel / "ai-mouse" / "src" / "AiMouse" / "Configuration" / "Vorgaben.cs"
        ziel.parent.mkdir(parents=True)
        _echt_wurzel = am._projekt_wurzel
        _echt_brand = am.branding
        _echt_spr = am.sprache
        try:
            am._projekt_wurzel = lambda: wurzel
            am.branding = lambda: ("Testhaus", "#123456")
            am.sprache = lambda: "de"
            assert not ziel.exists(), "Aufbau: Datei duerfte noch nicht da sein"
            geaendert = am._hauswerte_schreiben()
            return ziel.exists(), geaendert, (ziel.read_text(encoding="utf-8")
                                              if ziel.exists() else "")
        finally:
            am._projekt_wurzel = _echt_wurzel
            am.branding = _echt_brand
            am.sprache = _echt_spr


_erg31 = sicher(_erzeugt_bei_abwesenheit)
_da31, _ge31, _inh31 = _erg31 if isinstance(_erg31, tuple) else (False, False, str(_erg31))
check("AUSGEFUEHRT: _hauswerte_schreiben erzeugt die Datei, wenn sie FEHLT", _da31)
check("…und meldet die Aenderung", _ge31 is True)
check("…mit den Hauswerten darin", "Testhaus" in _inh31 and "#123456" in _inh31)

# ── Das Bau-Skript darf nicht in einen Compilerfehler laufen ──────────────
_bau31 = (ROOT / "deploy" / "ai_mouse_build.sh").read_text(encoding="utf-8")
check("das Bau-Skript prueft, ob Vorgaben.cs danach existiert",
      "Configuration/Vorgaben.cs" in _bau31 and 'if [ ! -f "$VORGABEN" ]' in _bau31)
check("…und bricht mit Grund ab statt mit einem Compilerfehler",
      "fehlt und konnte nicht erzeugt werden" in _bau31)

# ── Der Update-Weg darf ECHT nicht handlungsunfaehig zuruecklassen ────────
# GEMESSEN (Simulation mit echtem git): ist die Datei verfolgt UND lokal
# geaendert, waehrend der eingehende Commit sie aus dem Index nimmt, endet
# `stash pop` in einem ungelosten Konflikt (DU) - der Dienst laeuft, aber JEDER
# weitere Pull scheitert. Genau so hing ECHT am 2026-08-30 fest.
_um31 = (ROOT / "backend" / "update_manager.py").read_text(encoding="utf-8")
check("update_manager kennt die erzeugten Dateien",
      "_ERZEUGTE_DATEIEN" in _um31
      and "ai-mouse/src/AiMouse/Configuration/Vorgaben.cs" in _um31)

# REIHENFOLGE IST SEMANTIK: nach dem stash waere das Zuruecksetzen wirkungslos,
# die Aenderung laege dann schon im Stash und der pop erzeugte den Konflikt.
import ast as _ast31

def _reihenfolge31():
    # Der Rumpf darf in eine Hilfsfunktion wandern: seit 2026-10-26 (Sperre
    # gegen den Fetch-Wettlauf) delegiert apply_update an
    # _apply_update_gesperrt, und eine Suche NUR in apply_update fand weder
    # Zuruecksetzen noch stash. Durchsucht werden deshalb apply_update und
    # jede Modulfunktion, die es per Namen ruft (auch weiter verschachtelt);
    # gemessen wird nur, wenn beides in DERSELBEN Funktion steht.
    baum = _ast31.parse(_um31)
    funktionen = {n.name: n for n in baum.body if isinstance(n, _ast31.FunctionDef)}
    offen, gesehen = ["apply_update"], []
    while offen:
        name = offen.pop()
        if name in gesehen or name not in funktionen:
            continue
        gesehen.append(name)
        for k in _ast31.walk(funktionen[name]):
            if isinstance(k, _ast31.Call) and isinstance(k.func, _ast31.Name):
                offen.append(k.func.id)
    for name in gesehen:
        z_reset = z_stash = None
        for k in _ast31.walk(funktionen[name]):
            if isinstance(k, _ast31.For) and getattr(k.iter, "id", "") == "_ERZEUGTE_DATEIEN":
                z_reset = k.lineno
            if isinstance(k, _ast31.Call) and getattr(k.func, "id", "") == "_git":
                roh = [a for a in k.args if isinstance(a, _ast31.Constant)]
                if roh and roh[0].value == "stash" and len(roh) > 1 and roh[1].value == "push":
                    z_stash = k.lineno
        if z_reset is not None or z_stash is not None:
            return z_reset, z_stash
    return None, None

_zr31, _zs31 = sicher(_reihenfolge31) or (None, None)
check("das Zuruecksetzen steht VOR dem stash (sonst wirkungslos) - reset=%s stash=%s"
      % (_zr31, _zs31),
      isinstance(_zr31, int) and isinstance(_zs31, int) and _zr31 < _zs31)
check("…und es wird wirklich zurueckgesetzt, nicht nur geprueft",
      '_git("checkout", "--", _erzeugt)' in _um31)

print("\n=== 32) Erzeugtes Bild: Arbeitskopie, Bergung, Anzeige (2026-09-15) ===")

# ── (a) bild_aus_lauf: AUSGEFUEHRT ────────────────────────────────────────
# Eine Quelltext-Pruefung koennte "wird die Referenz entfernt?" gar nicht
# beantworten – und genau daran haengt, ob im Fenster roher Markdown steht.
_u32 = "/api/generated/" + "c" * 32 + ".png"
_t32, _b32 = am.bild_aus_lauf(
    "Hier ist das übersetzte Bild:\n\n![Uebersetztes Bild](%s)\n\nFertig." % _u32,
    [{"url": _u32, "path": "/x"}])
check("AUSGEFUEHRT: die Adresse wird aus der BILDERLISTE geborgen", _b32 == _u32)
check("…die Markdown-Referenz fliegt aus dem Anzeigetext",
      "/api/generated/" not in _t32 and "![" not in _t32)
check("…der uebrige Text bleibt vollstaendig",
      "Hier ist das übersetzte Bild:" in _t32 and "Fertig." in _t32)
check("…und es klafft keine Luecke, wo die Referenz stand",
      "\n\n\n" not in _t32)

# ⚠ DER GEMELDETE FALL VOM 2026-09-15: Bild angekuendigt, keines erzeugt.
_t32b, _b32b = am.bild_aus_lauf("Hier ist das Bild:\n\n![Bild](%s)" % _u32, [])
check("erfundene Adresse: es wird NICHTS geborgen", _b32b == "")
check("…die tote Referenz fliegt trotzdem raus",
      "/api/generated/" not in _t32b)
check("…UND die Zusage des Textes wird korrigiert (nicht still gelassen)",
      "Systemhinweis" in _t32b)

# Gegenrichtung: ohne jedes Bild bleibt der Text Zeichen fuer Zeichen stehen.
_t32c, _b32c = am.bild_aus_lauf("Das ist ein Balkendiagramm.", [])
check("ohne Bild im Spiel bleibt der Text unangetastet",
      _t32c == "Das ist ein Balkendiagramm." and _b32c == "")

# Mehrere Laeufe: das LETZTE Bild ist das Ergebnis.
_u32d = "/api/generated/" + "d" * 32 + ".png"
check("bei mehreren erzeugten Bildern gewinnt das letzte",
      am.bild_aus_lauf("x", [{"url": _u32}, {"url": _u32d}])[1] == _u32d)
# Eine Adresse, die der Ausliefer-Endpunkt ohnehin mit 400 abweisen wuerde,
# wird gar nicht erst geborgen – sonst zeigt der Client auf einen Fehler.
check("unbrauchbare Adresse wird nicht geborgen",
      am.bild_aus_lauf("x", [{"url": "/api/generated/kurz.png"}])[1] == "")

# ── (b) ausschnitt_ablegen: AUSGEFUEHRT, im Sandkasten ────────────────────
# ⚠ SANDKASTEN MIT EXIT 2: die echte Funktion schreibt nach
# `lauf_tmp.anhang_ziel()`. Ein Testlauf, der dort Dateien im Bestand
# hinterlaesst, ist teurer als der Fehler, den er sucht.
import tempfile as _tf32

with _tf32.TemporaryDirectory() as _sk32:
    _sk32p = Path(_sk32)

    _lt32 = _pytypes.ModuleType("backend.lauf_tmp")
    _lt32.anhang_ziel = lambda benutzer, name: _sk32p / ("anhang_deadbeef_" + name)
    _alt_lt = sys.modules.get("backend.lauf_tmp")
    sys.modules["backend.lauf_tmp"] = _lt32
    try:
        _pfad32 = _echt_ablegen(PNG, "image/png", "tester")
    except Exception:  # noqa: BLE001  – ein Wurf ist hier ein FAIL, kein Abbruch
        _pfad32 = ""
    finally:
        if _alt_lt is None:
            sys.modules.pop("backend.lauf_tmp", None)
        else:
            sys.modules["backend.lauf_tmp"] = _alt_lt

    check("AUSGEFUEHRT: die Arbeitskopie entsteht und der Pfad kommt zurueck",
          bool(_pfad32) and Path(_pfad32).is_file())
    check("…im Sandkasten und nirgends sonst",
          str(_pfad32).startswith(str(_sk32p)))
    check("…mit den echten Bildbytes",
          Path(_pfad32).read_bytes() == PNG if _pfad32 else False)
    check("…und 0644 – ausdruecklich OHNE Ausfuehrungsrecht",
          (Path(_pfad32).stat().st_mode & 0o777) == 0o644 if _pfad32 else False)

# FAIL-OPEN: scheitert die Ablage, kommt "" – der Lauf laeuft ohne
# Bearbeitungs-Moeglichkeit weiter. Das ANSEHEN des Bildes darf nie daran
# haengen, dass die Platte voll ist.
_lt32f = _pytypes.ModuleType("backend.lauf_tmp")


def _wirft32(benutzer, name):
    raise OSError("Platte voll")


_lt32f.anhang_ziel = _wirft32
_alt_lt2 = sys.modules.get("backend.lauf_tmp")
sys.modules["backend.lauf_tmp"] = _lt32f
try:
    # ⚠ UEBER `sicher`: hebt jemand das fail-open auf, WIRFT die Funktion – und
    # der Lauf braeche hier ohne Bilanzzeile ab statt fehlzuschlagen (in der
    # Gegenprobe genau so passiert).
    _leer32 = sicher(_echt_ablegen, PNG, "image/png", "tester")
finally:
    if _alt_lt2 is None:
        sys.modules.pop("backend.lauf_tmp", None)
    else:
        sys.modules["backend.lauf_tmp"] = _alt_lt2
check("FAIL-OPEN: gescheiterte Ablage liefert \"\" statt zu werfen", _leer32 == "")

# ── (c) REGEL: der Ausschnitt geht NICHT dauerhaft auf die Platte ─────────
# Die Zusage des Modulkopfs. `main._anhang_ablegen` legt ZUSAETZLICH in
# `data/documents` ab – wer sie hier benutzt, bricht sie still.
_src32 = (ROOT / "backend" / "ai_mouse.py").read_text(encoding="utf-8")
_baum32 = ast.parse(_src32)
_fn_abl = next((n for n in ast.walk(_baum32)
                if isinstance(n, ast.FunctionDef) and n.name == "ausschnitt_ablegen"), None)
check("Positivkontrolle: ausschnitt_ablegen ist geschnitten", _fn_abl is not None)


def _ohne_worte(fn, quelle):
    """Der CODE einer Funktion – ohne Docstring, ohne Kommentare.

    ⚠ OHNE DAS LIEST DER WAECHTER SEINE EIGENE BEGRUENDUNG. Der Docstring von
    `ausschnitt_ablegen` erklaert woertlich, dass die Datei NICHT nach
    `data/documents` geht – und nennt den Pfad dabei. Die Pruefung "kommt
    `data/documents` vor" schlug deshalb an, obwohl der Code ihn nie anfasst.
    Siebzehnter Fall dieser Klasse im Projekt; `tokenize` allein genuegt
    nicht, es kennt nur `#`-Kommentare.
    """
    zeilen = quelle.splitlines()
    start = fn.body[0].end_lineno if (
        fn.body and isinstance(fn.body[0], ast.Expr)
        and isinstance(getattr(fn.body[0], "value", None), ast.Constant)
        and isinstance(fn.body[0].value.value, str)) else fn.lineno
    roh = "\n".join(zeilen[start:fn.end_lineno])
    return "\n".join(z for z in roh.splitlines() if not z.strip().startswith("#"))


_abl_src = _ohne_worte(_fn_abl, _src32) if _fn_abl else ""
# Positivkontrolle der Schnitt-Methode selbst: der CODE ist noch da, die
# ERKLAERUNG nicht. Ohne sie waere jede Pruefung darunter trivial wahr.
check("Positivkontrolle: der Schnitt behaelt den Code",
      "anhang_ziel" in _abl_src and "chmod" in _abl_src)
check("Positivkontrolle: …und entfernt die Begruendung",
      "AUSDRUECKLICH NICHT" not in _abl_src)
for _verboten in ("data/documents", "_anhang_ablegen", "register_upload"):
    check("der Ausschnitt geht NICHT ueber %s" % _verboten,
          _verboten not in _abl_src)
check("…sondern ausschliesslich ueber lauf_tmp.anhang_ziel",
      "anhang_ziel" in _abl_src)

# ⚠ REGEL: die Bilder kommen aus `last_task_images`. Abschnitt 3 stellt
# `_agent_lauf` durch einen Stub – die ECHTE Funktion laeuft dort also nie,
# und ohne diese Regel bliebe die Zusage ungeprueft (in der Gegenprobe war
# genau sie stumm).
# `_agent_lauf` ist `async` – also AsyncFunctionDef. Ein Filter auf
# FunctionDef allein findet sie nicht und meldet einen Fehler, den es nicht
# gibt (im ersten Lauf genau so passiert).
_fn_ag32 = next((n for n in ast.walk(_baum32)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == "_agent_lauf"), None)
check("Positivkontrolle: _agent_lauf ist geschnitten", _fn_ag32 is not None)
_ag32 = _ohne_worte(_fn_ag32, _src32) if _fn_ag32 else ""
check("_agent_lauf liest die erzeugten Bilder aus last_task_images",
      "last_task_images" in _ag32)

# ⚠ DIE TRENNUNG VON 1.0.7 MUSS BLEIBEN: `klient_version` liest die
# AUSGELIEFERTE EXE, nie den Quelltext. `quelltext_version` steht seit
# 2026-09-15 zusaetzlich in `health` – aber ausschliesslich fuer die Anzeige.
# Wer das hier zusammenlegt, baut die Update-Schleife zurueck (66 MB im Kreis).
# Docstring MUSS weg: er nennt „csproj" und die Schleife in seiner Begruendung.
_fn_kv = next((n for n in ast.walk(_baum32)
               if isinstance(n, ast.FunctionDef) and n.name == "klient_version"), None)
check("Positivkontrolle: klient_version ist geschnitten", _fn_kv is not None)
_kv32 = _ohne_worte(_fn_kv, _src32) if _fn_kv else ""
check("klient_version liest die AUSGELIEFERTE EXE",
      "exe_version()" in _kv32)
check("…und NICHT den Quelltext (das war die Update-Schleife von 1.0.7)",
      "quelltext_version" not in _kv32 and "csproj" not in _kv32)
check("…und gibt sie als DRITTEN Wert zurueck",
      bool(_fn_ag32) and any(isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple)
                             and len(n.value.elts) == 3
                             for n in ast.walk(_fn_ag32)))

# ── (d) C#: die Adressprüfung ist eine ERLAUBNISLISTE ────────────────────
_cs_jc32 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Vision" / "JarvisClient.cs").read_text(
    encoding="utf-8")
_pruef32 = cs_block(_cs_jc32, "private static string BildAdressePruefen")
check("Positivkontrolle: BildAdressePruefen ist geschnitten", len(_pruef32) > 100)
check("…sie verlangt den Praefix /api/generated/", "/api/generated/" in _pruef32)
check("…genau 32 Hex-Zeichen", "32" in _pruef32 and "'f'" in _pruef32)
check("…und eine Endung aus einer Liste, nicht irgendeine",
      '"png"' in _pruef32 and "or" in _pruef32)
check("…was nicht passt, kommt als LEER zurueck (nicht als Rohwert)",
      _pruef32.count("string.Empty") >= 3)

_holen32 = cs_block(_cs_jc32, "public async Task<byte[]?> BildHolenAsync")
# Der Abruf ist seit 2026-10-15 ``SendAsync`` (mit Bearer-Token, der Server
# verlangt fuer /api/generated/ eine Anmeldung); vorher ``GetByteArrayAsync``.
check("BildHolenAsync prueft die Adresse, bevor es abruft",
      "BildAdressePruefen" in _holen32 and "SendAsync" in _holen32
      and _holen32.find("BildAdressePruefen") < _holen32.find("SendAsync"))
# ⚠ NICHT AUF DAS WORT `catch` PRUEFEN. Ein mit `when (false)` entschaerfter
# Block enthaelt es weiterhin und faengt trotzdem nichts – die Gegenprobe war
# genau deshalb stumm (steht woertlich im Register).
check("…und wirft NICHT: ein Fehlschlag kostet nur das Bild, nicht den Text",
      "return null" in _holen32
      and re.search(r"catch\s*\([^)]*\)\s*when\s*\(\s*false\s*\)", _holen32) is None
      and re.search(r"catch\s*\([^)]*\)(?!\s*when\s*\(\s*false)", _holen32) is not None)

# Die Antwort selbst: die Adresse geht durch die Pruefung, und ein Lauf, der
# NUR ein Bild geliefert hat, ist erfolgreich.
_ana32 = cs_block(_cs_jc32, "public async Task<MausAntwort> AnalysierenAsync")
check("Positivkontrolle: AnalysierenAsync ist geschnitten", len(_ana32) > 200)
check("die gelieferte Adresse laeuft durch die Erlaubnisliste",
      "new MausAntwort(text, BildAdressePruefen(bild))" in _ana32)
check("ein Lauf mit NUR einem Bild gilt nicht als Fehlschlag",
      "text.Length == 0 && bild.Length == 0" in _ana32)

# ── (e) Das Fenster: ohne Bild verhaelt es sich wie vorher ───────────────
_cs_rw32 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Ui" / "ResultWindow.cs").read_text(
    encoding="utf-8")
check("der Bildbereich ist per VORGABE eingeklappt",
      "Panel2Collapsed = true" in _cs_rw32)
_zeig32 = cs_block(_cs_rw32, "public void BildAnzeigen")
check("Positivkontrolle: BildAnzeigen ist geschnitten", len(_zeig32) > 100)
check("…aufgeklappt wird NUR dort", "Panel2Collapsed = false" in _zeig32)
# ⚠ NICHT „steht irgendwo ein return davor" – das ist immer wahr (die
# IsDisposed-Pruefung ganz oben). Gemessen wird der FEHLERZWEIG: faengt er die
# Ausnahme und steigt aus, statt ein Ersatzbild zu bauen? Die Gegenprobe war
# mit der groberen Fassung stumm.
_catch32 = _zeig32.split("catch (Exception)", 1)[-1].split("}", 1)[0] \
    if "catch (Exception)" in _zeig32 else ""
check("…unbrauchbare Daten steigen im Fehlerzweig AUS (kein Ersatzbild)",
      "return;" in _catch32 and "new Bitmap" not in _catch32)
check("…und der Teiler-Abstand wird geklemmt (sonst wirft er bei kleinem Fenster)",
      "Math.Min" in _zeig32 and "Panel1MinSize" in _zeig32)
_zu32 = cs_block(_cs_rw32, "protected override void OnFormClosed")
check("das erzeugte Bild wird beim Schliessen freigegeben",
      "_ergebnisBild?.Dispose()" in _zu32)
check("…und die Anzeige VORHER geloest (sonst zeichnet sie ein totes Bitmap)",
      _zu32.find("_bildAnzeige.Image = null") < _zu32.find("_ergebnisBild?.Dispose()"))
_kopf32 = cs_block(_cs_rw32, "private void KnopfBeschriften")
check("ein Knopf, der zwei Bilder kopieren kann, sagt WELCHES",
      "ErgebnisBildKopierenKnopf" in _kopf32 and "BildKopierenKnopf" in _kopf32)
_kop32 = cs_block(_cs_rw32, "private void BildKopieren")
check("…und kopiert dann auch das Ergebnis, nicht den Ausschnitt",
      "_ergebnisBild ?? _bild" in _kop32)

# ── (f) Der Ablauf im Tray: Text zuerst, Bild danach ─────────────────────
_cs_tr32 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "TrayApplicationContext.cs").read_text(
    encoding="utf-8")
_ausw32 = cs_block(_cs_tr32, "private async Task ErgebnisBildZeigenAsync")
check("Positivkontrolle: ErgebnisBildZeigenAsync ist geschnitten", len(_ausw32) > 100)
check("leere Adresse (der REGELFALL) bewirkt gar nichts",
      "IsNullOrEmpty" in _ausw32)
check("ein Fehlschlag beim Holen wird GEMELDET, nicht verschwiegen",
      "BildNichtGeholt" in _ausw32)
check("…und waehrenddessen steht ein Hinweis im Kopf",
      "BildWirdGeholt" in _ausw32)
# Die REIHENFOLGE ist die Zusage: der fertige Text wartet nicht auf das Bild.
_i_ans = _cs_tr32.find("window.ShowAnswer(answer,")
_i_bild = _cs_tr32.find("ErgebnisBildZeigenAsync(window, ergebnis.BildUrl")
check("der Text erscheint VOR dem Bildabruf (er ist fertig)",
      0 < _i_ans < _i_bild)
# ⚠ BIS 2026-10-18 STAND HIER `count("ErgebnisBildZeigenAsync(") >= 3` – ein
#   VORKOMMEN, und es hat die Luecke daneben nicht gesehen: der
#   Wiederholungsweg nach 401 zeigte das Bild, liess aber den Hinweis
#   "Nachgeschlagen: …" weg (Code-Review 2026-10-18). Seitdem laufen beide
#   Wege ueber EINEN Helfer, und gemessen wird genau das: beide Zweige rufen
#   ihn, und der Helfer traegt Hinweis UND Bild.
_klick32 = cs_block(_cs_tr32, "private async void OnPromptItemClicked")
_wied32 = cs_block(_klick32, "catch (AnmeldungNoetigException)")
_haupt32 = _klick32[:_klick32.find("catch (AnmeldungNoetigException)")] \
    if "catch (AnmeldungNoetigException)" in _klick32 else ""
_helf32 = cs_block(_cs_tr32, "private async Task AuswertenUndZeigenAsync")
check("Positivkontrolle: Klick-Handler, Wiederholungs-Zweig und Helfer geschnitten",
      len(_klick32) > 500 and len(_wied32) > 100 and len(_haupt32) > 100
      and len(_helf32) > 100)
check("der Hauptweg wertet ueber den gemeinsamen Helfer aus",
      "AuswertenUndZeigenAsync(" in _haupt32
      and "_client.AnalysierenAsync(" not in _haupt32)
check("auch der Wiederholungs-Zweig (nach 401) laeuft ueber denselben Helfer",
      "AuswertenUndZeigenAsync(" in _wied32
      and "_client.AnalysierenAsync(" not in _wied32)
check("…und der Helfer zeigt Hinweis 'Nachgeschlagen' UND das Bild",
      "Texte.Nachgeschlagen" in _helf32
      and "ErgebnisBildZeigenAsync(window, ergebnis.BildUrl" in _helf32)

# Beide Sprachen – ein Text, den es nur auf Deutsch gibt, ist ein halber.
_cs_tx32 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization" / "Texte.cs").read_text(
    encoding="utf-8")
for _neu32 in ("ErgebnisBildKopierenKnopf", "BildWirdGeholt", "BildNichtGeholt"):
    _z32 = cs_block(_cs_tx32, "public static string %s" % _neu32) or ""
    _roh32 = _cs_tx32.split("public static string %s" % _neu32)[1].split(";")[0] \
        if _neu32 in _cs_tx32 else ""
    check("%s gibt es in DE und EN" % _neu32, _roh32.count('"') >= 4)

print("\n=== 33) Fehlende Fragenliste wird BENANNT (1.0.9, 2026-09-15) ===")

# ⚠ DER FEHLSCHLAG WAR KOMPLETT STILL, und das hat drei Runden Ratens
# gekostet: `FragenNachladenAsync` fing jede Ausnahme wortlos ab, das Menue
# fiel auf die DREI eingebauten Fragen zurueck, und weder der Benutzer noch
# die Fehlersuche sah einen Grund. Gemeldet als „weiterhin OHNE das
# vollstaendige Fragen-Menue".
_tr33 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "TrayApplicationContext.cs").read_text(
    encoding="utf-8")
_nach33 = cs_block(_tr33, "private async Task FragenNachladenAsync")
check("Positivkontrolle: FragenNachladenAsync ist geschnitten", len(_nach33) > 200)
# Ohne Kommentare: der Block erklaert den frueheren Zustand und nennt dabei
# „still" – eine Textsuche laese die eigene Begruendung (Register).
_nach33_code = "\n".join(z for z in _nach33.splitlines()
                         if not z.strip().startswith("//"))
check("Positivkontrolle: der Kommentar-Filter behaelt den Code",
      "_client.FragenAsync" in _nach33_code and "still" not in _nach33_code.lower())

check("ein Fehlschlag wird GEMERKT statt verschluckt",
      "_fragenFehler =" in _nach33_code)
check("…auch der Fall 'Server lieferte 0'",
      "else" in _nach33_code and _nach33_code.count("_fragenFehler =") >= 3)
check("…und das Menue wird danach neu gezeichnet",
      _nach33_code.count("BuildPromptMenu()") >= 2)
check("ein Erfolg loescht den Grund wieder (sonst bleibt die Warnung stehen)",
      "_fragenFehler = null" in _nach33_code)
# Eine abgelaufene Sitzung ist etwas anderes als ein Netzfehler – wer beides
# gleich benennt, schickt den Benutzer in die falsche Richtung.
check("eine abgelaufene Anmeldung wird als solche benannt",
      "AnmeldungNoetigException" in _nach33_code)

_menue33 = cs_block(_tr33, "private void BuildPromptMenu")
check("Positivkontrolle: BuildPromptMenu ist geschnitten", len(_menue33) > 200)
_menue33_code = "\n".join(z for z in _menue33.splitlines()
                          if not z.strip().startswith("//"))
check("der Grund steht IM MENUE, dort wo die Fragen fehlen",
      "_fragenFehler" in _menue33_code and "Texte.FragenFehlen" in _menue33_code)
check("…farblich als Warnung abgesetzt", "Firebrick" in _menue33_code)
check("…und ein Klick versucht es erneut (statt Programmneustart)",
      "FragenNachladenAsync" in _menue33_code)
check("ohne Fehler bleibt das Menue unveraendert (kein Rauschen)",
      "is not null" in _menue33_code)

# Die Kuerzung: eine Ausnahme kann mehrzeilig und sehr lang sein – als
# Menueeintrag waere das unbenutzbar.
_kurz33 = cs_block(_tr33, "private static string Kurzgrund")
check("Positivkontrolle: Kurzgrund ist geschnitten", len(_kurz33) > 80)
check("der Grund wird auf eine Zeile gekuerzt",
      "ReplaceLineEndings" in _kurz33 and "Substring" in _kurz33)
check("…und ein leerer Text faellt auf den Ausnahmetyp zurueck",
      "GetType().Name" in _kurz33)

_tx33 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization" / "Texte.cs").read_text(
    encoding="utf-8")
for _n33 in ("FragenFehlen", "FragenLeer"):
    _z33 = _tx33.split("public static string %s" % _n33)[1].split(";")[0] \
        if _n33 in _tx33 else ""
    check("%s gibt es in DE und EN" % _n33, _z33.count('"') >= 4)

# ⚠ KEINE FESTE VERSIONSZAHL – die ist eine Zeitbombe und ist am 2026-09-14
#   schon einmal zugeschnappt (Register). Gemeint ist die EIGENSCHAFT: wer die
#   Version aendert, begruendet sie in der csproj-Chronik – und wer die Chronik
#   fortschreibt, vergisst die Version nicht.
_csproj34 = (ROOT / "ai-mouse" / "src" / "AiMouse"
             / "AiMouse.csproj").read_text(encoding="utf-8")
_mv34 = re.search(r"<Version>([\d.]+)</Version>", _csproj34)
check("die Version steht in der csproj", _mv34 is not None)
if _mv34:
    _gesetzt34 = _mv34.group(1)
    _chronik34 = re.findall(r"<!--\s*([\d]+\.[\d]+\.[\d]+)\s*\(", _csproj34)
    check("Positivkontrolle: die Chronik nennt Versionen", len(_chronik34) >= 3)
    check("die gesetzte Version %s ist in der Chronik begruendet" % _gesetzt34,
          _gesetzt34 in _chronik34)

    def _z34(v):
        return tuple(int(x) for x in v.split("."))
    check("und sie ist die HOECHSTE dort genannte",
          bool(_chronik34) and _z34(_gesetzt34) == max(_z34(v) for v in _chronik34))

def cs_tray34():
    """Frisch lesen – `cs_tray` ist in dieser Datei mehrfach neu belegt, und
    welcher Stand am Ende gilt, soll hier nicht vom Zufall abhaengen."""
    return (ROOT / "ai-mouse" / "src" / "AiMouse"
            / "TrayApplicationContext.cs").read_text(encoding="utf-8")


# ── 34. Kein Selbst-Update von einer Netzfreigabe (2026-09-22) ──────────────
# ⚠ DIE REGEL SELBST WIRD AUSGEFUEHRT geprueft: `tests/live_netzpfad_dev.py`
#   uebersetzt die ECHTE Klasse und faehrt sie ueber echte Pfade. Hier steht
#   nur, was ein Quelltext BEANTWORTEN kann – die VERDRAHTUNG.
print("\n=== 34. Kein Selbst-Update von einer Netzfreigabe ===")
_akt34 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Update"
          / "Aktualisierung.cs").read_text(encoding="utf-8")
_hol34 = cs_block(_akt34, "public static async Task<string> PruefenUndHolenAsync")
check("Positivkontrolle: PruefenUndHolenAsync ist geschnitten", len(_hol34) > 500)
check("es gibt die Regel IstNetzpfad", "internal static bool IstNetzpfad" in _akt34)
check("…und VonNetzfreigabe benutzt sie",
      re.search(r"VonNetzfreigabe\(\)\s*=>\s*IstNetzpfad\(EigenerPfad\)", _akt34)
      is not None)
check("der Riegel steht im Holweg", "VonNetzfreigabe()" in _hol34)

# ⚠ REIHENFOLGE: HINTER der Versionspruefung. Davor meldete die Anwendung bei
#   JEDEM Start etwas – und ein Hinweis, der immer dasteht, wird nach zwei
#   Tagen nicht mehr gelesen.
_iNeu34 = _hol34.find("IstNeuer(")
_iNetz34 = _hol34.find("VonNetzfreigabe()")
check("…und zwar HINTER der Versionspruefung (IstNeuer@%d, Riegel@%d)"
      % (_iNeu34, _iNetz34), 0 <= _iNeu34 < _iNetz34)
# …und VOR dem Laden: 66 MB zu holen, um sie dann nicht zu benutzen, waere
# verschwendete Leitung.
_iHol34 = _hol34.find("paketHolen(")
check("…und VOR dem Holen des Pakets (Riegel@%d, paketHolen@%d)"
      % (_iNetz34, _iHol34), 0 <= _iNetz34 < _iHol34)

# ⚠ ABSCHALTEN OHNE ES ZU SAGEN WAERE STILL – dieselbe Klasse wie der
#   verschluckte Fragen-Fehlschlag (1.0.9).
# ⚠ NICHT ueber das VORKOMMEN von "NetzVersion" messen: die Zeile daneben
#   setzt sie fuer den Normalfall zurueck (`NetzVersion = string.Empty`), und
#   die blieb bei der Sabotage stehen – die Gegenprobe war STUMM (2026-09-22).
#   Gemessen wird die ZUWEISUNG AUS DER SERVERVERSION im Netzfreigabe-Zweig.
check("die vorliegende Version wird gemerkt",
      re.search(r"NetzVersion\s*=\s*\(?\s*serverVersion", _hol34) is not None)
check("…und im Normalfall wieder geleert",
      re.search(r"NetzVersion\s*=\s*string\.Empty", _hol34) is not None)
check("…in Rot und NICHT anklickbar (es gibt nichts zu wiederholen)",
      re.search(r"NetzVersion[\s\S]{0,400}Firebrick[\s\S]{0,120}Enabled = false",
                cs_tray34()) is not None)
# ⚠ UND DIE ANZEIGE HAENGT AN DER BEDINGUNG, nicht nur an einem Vorkommen:
#   `NetzVersion` steht im Block ohnehin (als Format-Argument), eine Sabotage
#   auf `if (false)` liess das Fenster-Muster oben wahr – die Gegenprobe
#   „das Tray-Menue sagt nichts" war STUMM (2026-09-22). Ein stilles
#   Abschalten ist der schlechtere Ausgang (Register, 1.0.9).
check("…und die Anzeige haengt an NetzVersion.Length",
      re.search(r"if\s*\([^)]*NetzVersion\.Length\s*>\s*0\s*\)",
                cs_tray34()) is not None)


def _ohne_cs_kommentare(q: str) -> str:
    return "\n".join(z for z in q.split("\n")
                     if not z.lstrip().startswith("//")
                     and not z.lstrip().startswith("*")
                     and not z.lstrip().startswith("/*"))


# ⚠ Review 2026-09-28 #14, Teil 1: sinkt die Serverversion (oder ist die
#   Freigabe erneuert), muss der Hinweis verschwinden. Gemessen im Zweig
#   `if (!IstNeuer(...))` selbst, VOR dessen return - ein Leeren weiter unten
#   (Normalfall) erreicht dieser Zweig nie.
_hol34_u = _ohne_cs_kommentare(_hol34)
_nicht_neuer = cs_block(_hol34_u, "if (!IstNeuer(")
check("Positivkontrolle: Zweig `if (!IstNeuer(...))` geschnitten",
      "return" in _nicht_neuer)
_iLeer = _nicht_neuer.find("NetzVersion = string.Empty")
_iRet = _nicht_neuer.find("return")
check("…der Zweig ohne neuere Fassung leert NetzVersion VOR dem return "
      "(Leeren@%d, return@%d)" % (_iLeer, _iRet), 0 <= _iLeer < _iRet)

# Teil 2: `BuildPromptMenu` lief vor der Pruefung, die NetzVersion setzt -
#   das Menue muss danach neu gebaut werden, und zwar auf dem UI-Thread
#   (nach ConfigureAwait(false) ist es keiner).
_ap34 = _ohne_cs_kommentare(cs_block(cs_tray34(), "private async Task AktualisierungPruefenAsync"))
check("Positivkontrolle: AktualisierungPruefenAsync geschnitten",
      "PruefenUndHolenAsync" in _ap34)
_iPruef = _ap34.find("PruefenUndHolenAsync(")
_iBau = _ap34.find("BeginInvokeOnOwner(BuildPromptMenu)")
check("…das Menue wird NACH der Pruefung neu gebaut, ueber den Besitzer "
      "(Pruefung@%d, Neubau@%d)" % (_iPruef, _iBau), 0 <= _iPruef < _iBau)
check("…nur wenn sich NetzVersion geaendert hat (kein Neubau bei jeder Anmeldung)",
      re.search(r"if\s*\(\s*!\s*string\.Equals\(\s*\w+\s*,\s*Aktualisierung\.NetzVersion",
                _ap34) is not None)

# ⚠ DIE KLASSE BLEIBT TEXTFREI – wie `Ui/LinkZiel`. Sonst haengt eine
#   Infrastruktur-Klasse an der Lokalisierung und die Regel waere nicht mehr
#   ohne UI pruefbar (genau daran ist der erste Bau gescheitert: CS0103).
check("Aktualisierung.cs kennt `Texte` NICHT", "Texte." not in _akt34)
_tx34 = (ROOT / "ai-mouse" / "src" / "AiMouse" / "Localization"
         / "Texte.cs").read_text(encoding="utf-8")
_z34t = _tx34.split("public static string UpdateNetzfreigabe")[1].split(";")[0] \
    if "UpdateNetzfreigabe" in _tx34 else ""
check("UpdateNetzfreigabe gibt es in DE und EN", _z34t.count('"') >= 4)
# ⚠ BEIDE Versionen muessen vorkommen – nur die vorliegende zu nennen laesst
#   offen, ob der Arbeitsplatz veraltet ist; {0} Server, {1} laufende Fassung.
# ⚠ JE SPRACHFASSUNG ZAEHLEN, nicht "kommt vor": eine Sabotage, die {1} nur
#   aus dem DEUTSCHEN Text nimmt, laesst ein `in`-Muster wahr – der englische
#   traegt es ja noch (Register; am 2026-09-22 als STUMME Gegenprobe gemessen).
#   Zwei Fassungen, also zwei Vorkommen je Platzhalter.
check("…und BEIDE Sprachfassungen nennen die vorliegende Version",
      _z34t.count("{0}") == 2)
check("…und BEIDE auch die laufende",
      _z34t.count("{1}") == 2)
check("…der Text nennt BEIDE Versionen", "{0}" in _z34t and "{1}" in _z34t)
# Eine Warnung ohne Weg zur Abhilfe ist nur Laerm.
check("…und wer den neuen Stand ausrollt",
      "dministration" in _z34t and "dministrator" in _z34t)


# ══════════════════════════════════════════════════════════════════════════════
# 35. Firmenkonto (IdP) statt Kerberos (1.0.17, Betreiberentscheid 2026-11-27)
#
# Die Windows-Anmeldung per Kerberos/SPN ist ENTFERNT; angemeldet wird ueber
# den IdP im Systembrowser mit Ruecksprung auf 127.0.0.1 (RFC 8252), Einmal-
# Code von Jarvis und PKCE. Die Kennwortanmeldung bleibt als Notweg.
# Geprueft werden die Zusagen, an denen die Sicherheit haengt: nur Loopback,
# Zustand VOR dem Code, nur der Hash der Prueffolge geht an den Browser, und
# der Browser oeffnet sich NIE von selbst.
# ══════════════════════════════════════════════════════════════════════════════
print("\n=== 35. Firmenkonto (IdP) statt Kerberos ===")
_SRC35 = ROOT / "ai-mouse" / "src" / "AiMouse"
_idp35_pfad = _SRC35 / "Vision" / "IdpAnmeldung.cs"
check("IdpAnmeldung.cs existiert", _idp35_pfad.is_file())
_idp35 = cs_nackt(_idp35_pfad.read_text(encoding="utf-8")) if _idp35_pfad.is_file() else ""
_cl35 = cs_nackt(cs_client)
_tr35 = cs_nackt(cs_tray)
_lw35 = cs_nackt((_SRC35 / "Ui" / "LoginWindow.cs").read_text(encoding="utf-8"))
_tx35 = (_SRC35 / "Localization" / "Texte.cs").read_text(encoding="utf-8")
check("Positivkontrolle: Kommentarfilter greift und laesst Code stehen",
      "TcpListener" in _idp35 and "RFC 8252" not in _idp35)

# (a) Kerberos ist WEG – im ganzen Quellbaum, auch in Kommentaren der .cs.
_reste35 = []
for _q in sorted(_SRC35.rglob("*.cs")):
    if "/obj/" in str(_q) or "/bin/" in str(_q):
        continue
    _t = _q.read_text(encoding="utf-8")
    for _w in ("Kerberos", "UseDefaultCredentials", "login/windows", "WindowsAnmelden",
               "WindowsKontoPasst", "Negotiate", "SPN"):
        if _w in _t:
            _reste35.append("%s:%s" % (_q.name, _w))
check("es werden .cs-Dateien durchsucht (Positivkontrolle)",
      len(list(_SRC35.rglob("*.cs"))) >= 20)
check("kein Kerberos-Rest im Quellbaum (%s)" % (_reste35[:3] or "sauber"), not _reste35)
_proj35 = (_SRC35 / "AiMouse.csproj").read_text(encoding="utf-8")
check("Version 1.0.17 oder hoeher (sonst kein Update auf den Arbeitsplaetzen)",
      re.search(r"<Version>1\.0\.(1[7-9]|[2-9]\d)</Version>", _proj35) is not None)
check("Version 1.0.19 oder hoeher (Kennwort-Notweg mit Pflicht-2FA bei IdP, 2026-12-01)",
      re.search(r"<Version>1\.0\.(19|[2-9]\d)</Version>", _proj35) is not None)

# (b) Lauschen NUR auf Loopback.
check("Lauscher auf IPAddress.Loopback, Port vom System",
      "new TcpListener(IPAddress.Loopback, 0)" in _idp35)
check("kein Lauschen auf allen Adressen / kein http.sys",
      not re.search(r"IPAddress\.(Any|IPv6Any)|0\.0\.0\.0|HttpListener|\"http://\+", _idp35))
check("Ruecksprung zeigt auf 127.0.0.1 mit festem Praefix",
      '"http://127.0.0.1:" + port + pfad' in _idp35 and 'PfadPraefix + NeuerZustand()' in _idp35)

# (c) PKCE S256 und Zufall aus dem Kryptogenerator.
check("Prueffolge aus 32 Zufallsbytes (RandomNumberGenerator)",
      "RandomNumberGenerator.GetBytes(32)" in _idp35)
check("challenge = SHA-256 ueber den ASCII-Text der Prueffolge",
      "SHA256.HashData(Encoding.ASCII.GetBytes(verifier))" in _idp35)
check("base64url ohne Auffuellung",
      re.search(r"TrimEnd\('='\)\.Replace\('\+', '-'\)\.Replace\('/', '_'\)", _idp35) is not None)
_start35 = cs_block(_idp35, "public static string StartAdresse(")
check("Startadresse: app=ai-maus mit challenge, zustand und rueck",
      "/api/login/oidc/start?app=ai-maus" in _idp35
      and all(k in _idp35 for k in ('"&challenge="', '"&zustand="', '"&rueck="')))
# Nur der HASH geht in den Browser – die Prueffolge nie.
_fk35 = cs_block(_cl35, "public async Task<string> FirmenkontoAnmeldenAsync")
check("FirmenkontoAnmeldenAsync gefunden", len(_fk35) > 200)
check("an den Browser geht nur IdpAnmeldung.Challenge(verifier)",
      "IdpAnmeldung.Challenge(verifier)" in _fk35
      and re.search(r"CodeHolenAsync\(\s*basis,\s*IdpAnmeldung\.Challenge\(verifier\)", _fk35) is not None)
check("eingeloest wird an /api/login/oidc/app-einloesen mit code UND verifier",
      "/api/login/oidc/app-einloesen" in _fk35
      and '["code"] = code' in _fk35 and '["verifier"] = verifier' in _fk35)
check("Token nur bei success UND nicht-leerem token",
      re.search(r"erf\.ValueKind == JsonValueKind\.True\s*&&", _fk35) is not None
      and "_token = t.GetString()!" in _fk35)

# (d) Der ZUSTAND entscheidet zuerst – in fester Zeit.
_ausw35 = cs_block(_idp35, "public static (string Code, string Fehler) Auswerten(")
check("Auswerten gefunden", len(_ausw35) > 100)
_i_z = _ausw35.find("FixedTimeEquals")
_i_f = _ausw35.find('"fehler"')
_i_c = _ausw35.find('"code"')
check("Zustand wird VOR Fehler und Code geprueft (fester Zeitvergleich)",
      0 <= _i_z < _i_f and _i_z < _i_c)
check("ein leerer oder fehlender Zustand gilt als falsch",
      "string.IsNullOrEmpty(z)" in _ausw35 and "string.IsNullOrEmpty(zustand)" in _ausw35)
_anf35 = cs_block(_idp35, "private static async Task<(bool, string)> AnfrageBearbeitenAsync(")
check("ein falscher Zustand liefert KEINEN Code (weiter warten)",
      re.search(r'if \(fehler == "zustand"\)\s*\{[^}]*return \(false, string\.Empty\);', _anf35) is not None)
check("ein fremder Pfad wird abgewiesen",
      "string.Equals(weg, pfad, StringComparison.Ordinal)" in _anf35)
check("die Seite fuer den Browser maskiert den Text",
      "WebUtility.HtmlEncode(text)" in _idp35)
check("Zeitgrenze fuer die Rueckkehr", "zeit.CancelAfter(Zeitgrenze)" in _idp35)

# (e) Jede Fehlerkennung hat einen Text (und den gibt es in Texte.cs).
_kenn35 = re.findall(r'"(\w+)"', _idp35.split("Fehlerkennungen =", 1)[1].split("];", 1)[0]) \
    if "Fehlerkennungen =" in _idp35 else []
check("Fehlerkennungen gelesen (Positivkontrolle)", len(_kenn35) >= 15)
_sw35 = cs_block(_idp35, "public static string FehlerText(")
_ohne35 = [k for k in _kenn35 if not re.search(r'"%s"' % k, _sw35)]
check("jede Fehlerkennung hat einen eigenen Text (%s)" % (_ohne35 or "alle"), not _ohne35)
_texte35 = set(re.findall(r"Texte\.(Idp\w+)", _idp35 + _cl35 + _tr35 + _lw35))
_fehlt35 = [t for t in sorted(_texte35)
            if not re.search(r"public static string %s\b" % t, _tx35)]
check("jeder benutzte Idp-Text steht in Texte.cs (%s)" % (_fehlt35 or "alle"),
      _texte35 and not _fehlt35)
_gleich35 = []
for _m in re.finditer(r'public static string (Idp\w+)\s*=>\s*T\(\s*"([^"]*)",\s*"([^"]*)"', _tx35):
    if _m.group(2) == _m.group(3):
        _gleich35.append(_m.group(1))
check("Idp-Texte sind in DE und EN verschieden (%s)" % (_gleich35 or "ja"), not _gleich35)

# (f) Der Browser oeffnet sich NIE von selbst – nur nach dem Klick.
_maske35 = cs_block(_tr35, "private async Task<bool> MaskeAnmeldenAsync")
_i_frage = _maske35.find("FrageAnmeldungMaske(")
_i_break = _maske35.find("if (firmenkonto)")
_i_idp = _maske35.find("FirmenkontoAnmeldenAsync(")
check("Firmenkonto-Anmeldung erst NACH der Wahl in der Maske",
      0 <= _i_frage < _i_break < _i_idp)
_auf35 = [m.start() for m in re.finditer(r"FirmenkontoAnmeldenAsync\(|BrowserOeffnen", _tr35)]
_defs35 = [m.start() for m in re.finditer(r"private async Task FirmenkontoAnmeldenAsync\(", _tr35)]
_innen35 = [i for i in _auf35 if i not in _defs35]
_maske_ab = _tr35.find("private async Task<bool> MaskeAnmeldenAsync")
_fk_tr = cs_block(_tr35, "private async Task FirmenkontoAnmeldenAsync(")
_fk_ab = _tr35.find("private async Task FirmenkontoAnmeldenAsync(")
# Seit 1.0.21 (2026-12-22) zusaetzlich der SSO-Knopf der Einstellungen – dessen
# Helfer ist ein dritter erlaubter Ort, aber nur hinter dem Klick (siehe (f2)).
_ne35 = cs_block(_tr35, "private async Task FirmenkontoNachEinstellungenAsync(")
_ne_ab = _tr35.find("private async Task FirmenkontoNachEinstellungenAsync(")
check("Browser/Firmenkonto nur aus der Maske bzw. ihren Helfern erreichbar",
      _innen35 and all(_maske_ab <= i < _maske_ab + len(_maske35)
                       or _fk_ab <= i < _fk_ab + len(_fk_tr)
                       or (_ne35 and _ne_ab <= i < _ne_ab + len(_ne35)) for i in _innen35))

# (f2) SSO-Knopf in den Einstellungen (1.0.21, gemeldet 2026-12-22): der
# Browser oeffnet sich auch dort NUR nach dem Klick. Kette: Klick auf den Knopf
# -> OnFirmenkonto setzt `Firmenkonto = true` (die EINZIGE Zuweisung) ->
# ShowSettings ruft den Helfer nur in `if (dialog.Firmenkonto)`.
_sw35 = cs_nackt((_SRC35 / "Ui" / "SettingsWindow.cs").read_text(encoding="utf-8"))
_onfk35 = cs_block(_sw35, "private void OnFirmenkonto(")
check("Positivkontrolle: OnFirmenkonto und der Helfer wurden geschnitten",
      len(_onfk35) > 50 and len(_ne35) > 50)
check("SSO-Knopf der Einstellungen ist an OnFirmenkonto gebunden",
      "_idpKnopf.Click += OnFirmenkonto;" in _sw35)
_fk_zuw35 = re.findall(r"Firmenkonto\s*=\s*true", _sw35)
check("`Firmenkonto = true` steht genau einmal, und zwar in OnFirmenkonto",
      len(_fk_zuw35) == 1 and re.search(r"Firmenkonto\s*=\s*true", _onfk35) is not None)
_ne_auf35 = [m.start() for m in re.finditer(r"FirmenkontoNachEinstellungenAsync\(", _tr35)
             if m.start() != _ne_ab + len("private async Task ")]
_set_ab35 = _tr35.find("private void ShowSettings()")
_set_blk35 = cs_block(_tr35, "private void ShowSettings()")
_wenn35 = _set_blk35.find("if (dialog.Firmenkonto)")
check("der Helfer wird nur aus ShowSettings hinter `if (dialog.Firmenkonto)` gerufen",
      len(_ne_auf35) == 1 and _wenn35 >= 0
      and _set_ab35 + _wenn35 < _ne_auf35[0] < _set_ab35 + len(_set_blk35)
      and re.search(r"if \(dialog\.Firmenkonto\)\s*\{\s*_ = FirmenkontoNachEinstellungenAsync\(\);",
                    _set_blk35) is not None)
check("Einstellungen: gescheitertes Firmenkonto -> Maske mit Grund und offenem Notweg",
      re.search(r"catch \(VisionException ex\)\s*\{[^}]*MaskeAnmeldenAsync\(CancellationToken\.None, ex\.Message, kennwortOffen: true\)",
                _ne35) is not None)
# Vorrang/Sichtbarkeit wie in der Maske: ohne IdP kein Knopf, eingeklappt nach
# derselben Eigenschaft (`KennwortEingeklappt`) wie LoginWindow.
_anz35 = cs_block(_sw35, "private void IdpAnzeigen()")
check("Einstellungen: Knopf nur bei aktivem IdP, Einklappen ueber KennwortEingeklappt",
      "_idpKnopf.Visible = mitIdp;" in _anz35 and "_idpStand.KennwortEingeklappt" in _anz35
      and re.search(r"bool mitIdp = _idpStand\.Aktiv;", _anz35) is not None)
check("Einstellungen: der SSO-Knopf ist anfangs unsichtbar (Server entscheidet)",
      re.search(r"_idpKnopf = new Button\s*\{[^}]*Visible = false,", _sw35) is not None)
_start35 = cs_block(_tr35, "private async Task StartAnmeldungAsync")
check("der Programmstart oeffnet keinen Browser",
      "Firmenkonto" not in _start35 and "BrowserOeffnen" not in _start35)
# Gescheitert -> Maske wieder, mit Grund und offenen Kennwortfeldern (Notweg;
# der Server verlangt dort mit IdP den Einmal-Code, Betreiberentscheid 2026-12-01).
check("nach gescheitertem Firmenkonto: Grund oben, Kennwortfelder offen",
      re.search(r"catch \(VisionException ex\)\s*\{\s*hinweis = ex\.Message;\s*kennwortOffen = true;"
                r"\s*continue;", _maske35) is not None)
check("Abweisung 'idp_erforderlich' (Konto ohne 2FA) fuehrt in die Maske mit Firmenkonto-Knopf",
      re.search(r"catch \(IdpErforderlichException ex\)\s*\{\s*idp = new IdpStatus\(true, idp\.AdModus\);"
                r"\s*kennwortOffen = false;\s*hinweis = ex\.Message;\s*continue;", _maske35) is not None)
_kw35 = cs_block(_tr35, "private async Task AnmeldenMitKennwortAsync(")
check("Einstellungen: Abweisung 'idp_erforderlich' oeffnet die Maske statt eines Fehlers",
      re.search(r"catch \(IdpErforderlichException\)\s*\{[^}]*await MaskeNachEinstellungenAsync\(\)",
                _kw35) is not None)
_an35 = cs_block(_cl35, "public async Task AnmeldenAsync(")
check("Client erkennt 'idp_erforderlich' an der Antwort",
      re.search(r'TryGetProperty\("idp_erforderlich", out JsonElement idp\)\s*&&\s*'
                r'idp\.ValueKind == JsonValueKind\.True\)\s*\{\s*throw new IdpErforderlichException\(',
                _an35) is not None)
check("Erfolg: Benutzer und Sitzung gemerkt, Fragen geholt",
      "ConfigStore.SaveToken(_client.Token)" in _fk_tr
      and "await FragenNachladenAsync()" in _fk_tr and "_settings.Benutzer = name" in _fk_tr)
# Nur Adresse eingetragen (Firmenkonto-Nutzer): nach dem Speichern die Maske.
_set35 = cs_block(_tr35, "private void ShowSettings()")
check("Einstellungen ohne Kennwort und ohne Einrichtung fuehren in die Maske",
      re.search(r"else if \(!_client\.Angemeldet && !ConfigStore\.Eingerichtet\(\)\)\s*\{\s*_ = MaskeNachEinstellungenAsync\(\);",
                _set35) is not None)

# (g) Die Maske: Knopf oben, Kennwort als Notweg, Hoehe aus dem Inhalt.
check("der Firmenkonto-Knopf schliesst mit DialogResult.Yes",
      "DialogResult = DialogResult.Yes" in _lw35 and "Firmenkonto => DialogResult == DialogResult.Yes" in _lw35)
# (g2) Firmenkonto-Knopf in Hausfarbe und in der Groesse eines regulaeren
# Knopfs (gemeldet 2026-12-15: „nicht deutlich genug zu erkennen").
_idp_anf = _lw35.find("var akzent = Marken.AkzentFarbe(")
_idp_end = _lw35.find("AddVoll(layout, idpKnopf);", _idp_anf + 1)
_idp_blk = _lw35[_idp_anf:_idp_end] if 0 <= _idp_anf < _idp_end else ""
_anm_m = re.search(r"var anmelden = new Button\s*\{[^}]*?Width = (\d+), Height = (\d+)", _lw35)
if not _idp_blk or not _anm_m:
    print("ABBRUCH: Firmenkonto-Knopf oder Anmelden-Knopf in LoginWindow.cs nicht gefunden")
    sys.exit(2)
_min_m = re.search(r"MinimumSize = new Size\((\d+), (\d+)\)", _idp_blk)
check("Firmenkonto-Knopf: Mindestgroesse = Groesse des Anmelden-Knopfs",
      _min_m is not None and _min_m.group(1) == _anm_m.group(1) and _min_m.group(2) == _anm_m.group(2))
check("Firmenkonto-Knopf: keine eigene, abweichende Hoehe mehr",
      re.search(r"\bHeight = \d+", _idp_blk) is None)
check("Firmenkonto-Knopf: Flaeche in der Hausfarbe (AkzentFarbe aus den Einstellungen)",
      "Marken.AkzentFarbe(settings.Akzent)" in _idp_blk and "BackColor = akzent," in _idp_blk
      and "FlatStyle = FlatStyle.Flat," in _idp_blk and "UseVisualStyleBackColor = false," in _idp_blk)
check("Firmenkonto-Knopf: Schrift nach Kontrast zur Hausfarbe",
      "ForeColor = Marken.SchriftAuf(akzent)," in _idp_blk)
_mk35 = cs_nackt((_SRC35 / "Ui" / "Marken.cs").read_text(encoding="utf-8"))
check("Marken.SchriftAuf waehlt Weiss oder Schwarz nach Kontrast",
      "public static Color SchriftAuf(Color flaeche)" in _mk35
      and "gegenWeiss >= gegenSchwarz ? Color.White : Color.Black" in _mk35)
check("eingeklappt: Kennwortzeilen verborgen, Enter startet das Firmenkonto",
      re.search(r"if \(eingeklappt\)\s*\{\s*KennwortZeigen\(false\);\s*AcceptButton = idpKnopf;", _lw35) is not None)
check("eingeklappt nur bei IdP + Modus fallback und nicht nach einem Fehlschlag",
      "bool eingeklappt = mitIdp && idp!.KennwortEingeklappt && !kennwortOffen;" in _lw35)
check("beim Einmal-Code gibt es keinen Firmenkonto-Knopf",
      "bool mitIdp = idp is { Aktiv: true } && !totpNoetig;" in _lw35)
check("KennwortEingeklappt: alles ausser 'zusaetzlich' (Vorgabe des Servers)",
      'Aktiv && AdModus != "zusaetzlich"' in _cl35)
_link35 = re.search(r"_zeigen\.LinkClicked \+= \(_, _\) =>\s*\{(.*?)\};", _lw35, re.S)
check("der Link klappt auf und rechnet die Hoehe neu",
      _link35 is not None and "KennwortZeigen(true)" in _link35.group(1)
      and "HoeheAnInhalt()" in _link35.group(1))
check("der Link nennt den Zwei-Faktor-Code (Notweg mit Pflicht-2FA, 2026-12-01)",
      re.search(r'IdpKennwortZeigen => T\("[^"]*Zwei-Faktor-Code[^"]*",\s*"[^"]*two-factor code[^"]*"\)',
                _tx35) is not None)
_h35 = cs_block(_lw35, "private void HoeheAnInhalt()")
check("Hoehe aus dem Inhalt, gedeckelt auf den Bildschirm, fail-safe",
      "GetPreferredSize(" in _h35 and "WorkingArea" in _h35
      and re.search(r"catch\s*\{", _h35) is not None)
# ⚠ Automatische Platzierung ueberspringt unsichtbare Controls (2026-09-14):
#   jede Zeile hier traegt deshalb ihre Zelle selbst.
_add35 = re.findall(r"layout\.Controls\.Add\(([^)]*)\)", _lw35)
check("Zeilen der Maske haben feste Zellen (%s)" % ([a for a in _add35 if "," not in a] or "ja"),
      _add35 and all("," in a for a in _add35))
# Auskunft des Servers: jeder Fehler heisst "kein IdP" (Maske wie bisher).
_st35 = cs_block(_cl35, "public async Task<IdpStatus> IdpStatusAsync(")
check("IdpStatusAsync fragt /api/login/oidc/status und faellt auf 'aus' zurueck",
      "/api/login/oidc/status" in _st35 and _st35.count("return IdpStatus.Aus;") >= 3)

print("\n%d OK, %d FAIL" % (ok, fail))
sys.exit(1 if fail else 0)
