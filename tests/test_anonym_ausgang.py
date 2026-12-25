#!/usr/bin/env python3
"""Waechter: Anonymisierung am Ausgang (anonym_ausgang.py, anonym_export.py,
wirkung.py, agent.py, skills/email) – Auftrag des Betreibers 2026-12-22.

ZUSAGEN
  [1] Externe Modelle: maskiert auch bei Chat-Schalter AUS; der Admin-Schalter
      ``extern_immer`` hebt es auf; interne Modelle bleiben Klartext; PDF-Anhaenge
      gehen nicht hinaus; der Bericht nennt es.
  [2] Modus: vorgeschrieben = immer; ohne Oberflaeche = immer; Schalter an =
      Frage; Schalter aus = Klartext; Short Tracks nach Vorgabe.
  [3] Umfang: selbst getippte Namen, Empfaenger, Anrede und Unterschrift bleiben;
      Anhangstext und Eingefuegtes zaehlen nicht als getippt; ohne Einlesen
      nichts; Geheimnisse immer.
  [4] Dateien: docx, xlsx, pptx, csv, json, html, txt, zip, pdf, png, gif – der
      Klartext ist aus der Datei VERSCHWUNDEN, die Datei bleibt lesbar;
      Unpruefbares wird benannt; Ausfall der Namenserkennung = unpruefbar.
  [5] Auslieferung: immer / Frage (Wahl gilt fuer den Auftrag) / aus / abgelehnt.
  [6] E-Mail: vorgeschrieben = ersetzt VOR der Karte, kein Klartext-Weg; Anhaenge
      werden mit ersetzt; Erkennung faellt aus = nichts geht hinaus.

``backend.config`` nur als Stub, Presidio als Attrappe mit echter Signatur.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import io
import json
import re
import sys
import tempfile
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}" + (f"  ({str(detail)[:300]})" if detail != "" else ""))


def abbruch(grund):
    print(f"\nABBRUCH (konnte nicht laufen): {grund}")
    sys.exit(2)


_ZUSTAND: dict = {}


class _Cfg:
    profiles: list = []

    def get_setting(self, key, default=None):
        return default

    def get_skill_states(self):
        return _ZUSTAND

    def __getattr__(self, name):
        return None


_cfg_mod = types.ModuleType("backend.config")
_cfg_mod.config = _Cfg()
sys.modules["backend.config"] = _cfg_mod


def skill(enabled=True, **cfg):
    _ZUSTAND.clear()
    _ZUSTAND["anonymisierer"] = {"enabled": enabled, "config": dict(cfg)}


try:
    from google.genai import types as gt
    from PIL import Image, ImageDraw, ImageFont
    import docx
    import openpyxl
    import pdfplumber
    import pptx
    from backend import agent, wirkung
    from backend import anonym_ausgang as AUS, anonym_export as EX, anonymisierer as A
except Exception as e:  # noqa: BLE001
    abbruch(f"Import: {type(e).__name__}: {e}")

NAMEN = ("Anna Schulz", "Bernd Vogt", "Carla Wirth")


class _Helfer:
    fehler = None
    gliner_fehler = None
    # Wort -> in wie vielen der Pruefsaetze die Zusatzstufe es fuer eine Person haelt
    saetze: dict = {}
    # Was Presidio faelschlich fuer eine Person haelt – ueberall, auch in den Pruefsaetzen
    fehlgriffe: tuple = ()

    async def anfrage(self, auftrag, frist=None):
        if self.fehler:
            raise self.fehler
        if auftrag["op"] == "gliner":
            if self.gliner_fehler:
                raise self.gliner_fehler
            return {"ok": True, "treffer": [
                [{"start": t.index(w), "end": t.index(w) + len(w), "label": "person", "score": 0.6}
                 for w, n in {**dict.fromkeys((*NAMEN, "Dora Klein"), 6), **self.saetze}.items()
                 for s in AUS.PRUEFSAETZE[:n] if t == s.format(w)]
                for t in auftrag["texte"]]}
        return {"ok": True, "treffer": [
            [{"start": m.start(), "end": m.end(), "typ": "PERSON", "score": 0.85}
             for n in (*NAMEN, *self.fehlgriffe) for m in re.finditer(re.escape(n), t)] for t in auftrag["texte"]]}


HELFER = _Helfer()
A._helfer = lambda: HELFER


class Gespraech:
    """Lauf mit den ECHTEN ContextVars des Agenten."""

    def __init__(self, text="Mach mir eine Auswertung", verlauf=None, an=True,
                 eingelesen=True, kanal=None, benutzer="max.muster", oberflaeche=True, getippt=None):
        self.a = (text, verlauf, an, eingelesen, kanal, benutzer, oberflaeche)
        self.getippt = getippt

    def __enter__(self):
        text, verlauf, an, ein, kanal, benutzer, ob = self.a
        self.t1 = agent._benutzer_eingabe_cv.set({"text": text, "verlauf": verlauf})
        self.t2 = agent._fremdtext_cv.set({"gruende": set(), **({"eingelesen": True} if ein else {})})
        self.t3 = wirkung.kanal_cv.set((kanal or Kanal().k) if ob else None)
        self.kl = A.lauf(an, benutzer=benutzer, getippt=self.getippt)
        self.lf = self.kl.__enter__()
        self.lf.sensibel = True            # keine Forensik-Ablage im Test
        return self.lf

    def __exit__(self, *e):
        self.kl.__exit__(None, None, None)
        wirkung.kanal_cv.reset(self.t3)
        agent._fremdtext_cv.reset(self.t2)
        agent._benutzer_eingabe_cv.reset(self.t1)


class Kanal:
    """WebSocket-Attrappe, die jede Karte sofort beantwortet."""

    def __init__(self, erlaubt=True, ausblenden=True):
        self.karten = []
        self.antwort = (erlaubt, ausblenden)
        self.k = wirkung.Kanal(ws=self, username="max.muster", kann_bestaetigen=True)

    async def send_json(self, n):
        if n.get("type") == "bestaetigung_anfrage":
            self.karten.append(n)
            asyncio.get_running_loop().call_soon(
                lambda: wirkung.antwort(n["id"], "max.muster", self, self.antwort[0],
                                        ausblenden=self.antwort[1]))


def lauf(coro):
    return asyncio.run(coro)


def frage(text):
    return gt.Content(role="user", parts=[gt.Part.from_text(text=text)])


# ════════════════════════════════════════════════════════════════════════════
print("[1] Externe Modelle")


class Provider:
    gesehen = None

    def __init__(self, extern):
        self.extern = extern

    async def generate_response(self, model="", system_prompt="", contents=None, tools=None):
        Provider.gesehen = (system_prompt, contents)
        return types.SimpleNamespace(parts=[types.SimpleNamespace(text="Hallo «PERSON_1»", function_call=None)])


Provider.generate_response = A.umhuellen(Provider.generate_response)
A.ziel_extern = lambda p: p.extern


def senden(extern, an, contents=None):
    async def tun():
        with Gespraech(an=an):
            r = await Provider(extern).generate_response(
                contents=contents or [frage("Bericht zu Anna Schulz")])
            return str(Provider.gesehen[1]), r.parts[0].text, A.bericht()
    return lauf(tun())


skill()
g, antw, ber = senden(True, False)
check("Anna Schulz" not in g and "PERSON_1" in g, "Schalter aus, extern: maskiert", g)
check(antw == "Hallo Anna Schulz", "Antwort wieder im Klartext", antw)
check(ber and ber["nur_extern"] is True and ber["verborgen"] == 1, "Bericht nennt es", ber)
g, _a, ber = senden(False, False)
check("Anna Schulz" in g and ber is None, "Schalter aus, intern: Klartext, kein Bericht", ber)
g, _a, _b = senden(False, True)
check("Anna Schulz" not in g, "Schalter an, intern: maskiert wie bisher")
pdf_teil = gt.Content(role="user", parts=[gt.Part.from_bytes(data=b"%PDF-1.4 x", mime_type="application/pdf")])
g, _a, ber = senden(True, False, [pdf_teil])
check("%PDF" not in g and "nicht übermittelt" in g, "extern: PDF-Anhang geht nicht hinaus", g)
g, _a, _b = senden(False, False, [pdf_teil])
check("%PDF" in g, "intern: PDF-Anhang wie bisher")
skill(extern_immer=False)
g, _a, _b = senden(True, False)
check("Anna Schulz" in g, "Administrator hat es abgeschaltet: Klartext")
skill(pflicht=True, extern_immer=False)
g, _a, _b = senden(True, False)
check("Anna Schulz" not in g, "vorgeschrieben schlaegt den Schalter weiter")
skill(enabled=False)
g, _a, _b = senden(True, False)
check("Anna Schulz" in g, "Skill aus: nichts")

# ════════════════════════════════════════════════════════════════════════════
print("[2] Modus")


def modus(**kw):
    ohne = kw.pop("ohne_wahl", False)
    with Gespraech(**kw):
        if ohne:
            with AUS.ohne_wahl():
                return AUS.modus()
        return AUS.modus()


skill()
check(modus(an=True) == "frage", "Schalter an: Frage")
check(modus(an=False) == "aus", "Schalter aus: Klartext")
check(modus(an=False, oberflaeche=False) == "immer", "ohne Oberflaeche: immer")
check(modus(ohne_wahl=True, oberflaeche=False) == "aus", "Short Tracks, Vorgabe aus: Klartext")
skill(vorgabe_chat=True)
check(modus(ohne_wahl=True, oberflaeche=False) == "immer", "Short Tracks, Vorgabe an: immer")
skill(pflicht=True)
check(modus(an=False) == "immer", "vorgeschrieben: immer, auch bei Schalter aus")
check(modus(ohne_wahl=True, oberflaeche=False) == "immer", "vorgeschrieben gilt auch in Short Tracks")
skill(enabled=False)
check(modus(an=True, oberflaeche=False) == "aus", "Skill aus: aus")

# ════════════════════════════════════════════════════════════════════════════
print("[3] Umfang: nur Eingelesenes")
skill()


def text(t, empf="", **kw):
    async def tun():
        with Gespraech(**kw):
            return (await AUS.text_schuetzen(t, empf))[0]
    return lauf(tun())


check("Anna Schulz" not in text("Befund von Anna Schulz"), "eingelesener Name ersetzt")


async def vorwissen():
    with Gespraech() as lf:
        lf.tresor.platzhalter("Dora Klein", "PERSON")     # im Lauf vor dem Modell verborgen
        return (await AUS.text_schuetzen("Klein ruft an"))[0]
check("Klein" not in lauf(vorwissen()), "im Lauf schon Erkanntes gilt am Ausgang weiter")
check("Anna Schulz" in text("Befund von Anna Schulz", text="Schreib etwas ueber Anna Schulz"),
      "selbst getippter Name bleibt")
check("Anna Schulz" not in text("Befund von Anna Schulz", text="Schreib Anna eine Nachricht"),
      "nur der Vorname getippt: voller Name wird ersetzt")
check("Erika Musterfrau" in text("Info fuer Erika Musterfrau", "erika.musterfrau@beispiel.de"), "Empfaenger bleibt")
brief = "Sehr geehrte Frau Anna Schulz,\n\nBernd Vogt meldet einen Fehler.\n\nViele Grüße\nCarla Wirth"
neu = text(brief)
check("Anna Schulz" in neu and "Carla Wirth" in neu, "Anrede und Unterschrift bleiben", neu)
check("Bernd Vogt" not in neu, "Name im Text wird ersetzt", neu)
lang = "Viele Grüße\n" + "\n".join(f"Zeile {i}" for i in range(9)) + "\nBernd Vogt"
check("Bernd Vogt" not in text(lang), "Grussformel oeffnet keinen Weg fuer langen Text")
check("Bernd Vogt" not in text("Hallo Team, der Kunde ist laut Ticket. Bernd Vogt"),
      "Anrede endet am Satz")
anhang = gt.Content(role="user", parts=[gt.Part.from_text(text="Fasse zusammen"),
                                        gt.Part.from_text(text="\n\n[Angehängte Datei: a.txt]\nAnna Schulz")])
check("Anna Schulz" not in text("Befund von Anna Schulz", verlauf=[anhang], eingelesen=False),
      "Anhangstext gilt nicht als getippt – und als eingelesen")
check("Anna Schulz" in text("Befund von Anna Schulz", verlauf=[frage("hallo")], eingelesen=False),
      "nichts eingelesen: nichts ersetzt")
fr = gt.Content(role="user", parts=[gt.Part.from_function_response(name="jira_get_issue", response={"r": "x"})])
check("Anna Schulz" not in text("Befund von Anna Schulz", verlauf=[fr], eingelesen=False),
      "Werkzeugergebnis im Verlauf zaehlt als eingelesen")
fr2 = gt.Content(role="user", parts=[gt.Part.from_function_response(name="office_create_word", response={"r": "x"})])
check("Anna Schulz" in text("Befund von Anna Schulz", verlauf=[fr2], eingelesen=False),
      "reines Erzeugen zaehlt nicht als Einlesen")
# Live 2026-12-22: ``main`` stellt den Anhangstext dem Auftrag voran.
AUFTRAG = "Mach daraus eine Word-Datei fuer Bernd Vogt"
MIT_ANHANG = ("[Angehängte Datei 'meldung.txt' liegt unter: /tmp/x (per Shell lesbar).]\n"
              "[Inhalt von meldung.txt]:\nGemeldet von Anna Schulz\n\n" + AUFTRAG)
check("Anna Schulz" not in text("Befund von Anna Schulz", text=MIT_ANHANG, eingelesen=False, getippt=AUFTRAG),
      "Anhang im Auftrag: gilt als eingelesen, sein Text nicht als getippt")
check("Bernd Vogt" in text("Info: Bernd Vogt", text=MIT_ANHANG, eingelesen=False, getippt=AUFTRAG),
      "neben dem Anhang Getipptes bleibt")
check("Anna Schulz" not in text("Befund von Anna Schulz", text="ok", eingelesen=False, getippt="ok"),
      "Anhang ohne erkennbaren Vorspann: das Merkmal des Laufs genuegt")
check("Anna Schulz" not in text("Befund von Anna Schulz", verlauf=[frage(MIT_ANHANG)], eingelesen=False),
      "Folgefrage: der Anhang steht nur noch im Verlauf")


def anhang_vorspanne():
    """Womit beginnt jeder Text, den ``main`` als Anhang voranstellt (AST)?"""
    baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
    werte: dict = {}
    for k in ast.walk(baum):
        if isinstance(k, ast.Assign) and len(k.targets) == 1 and isinstance(k.targets[0], ast.Name):
            werte.setdefault(k.targets[0].id, []).append(k.value)
        if isinstance(k, ast.FunctionDef) and k.name == "_bild_als_datei":
            werte["_bild_als_datei"] = [r.value for r in ast.walk(k) if isinstance(r, ast.Return)]

    def anfang(w):
        if isinstance(w, ast.Constant) and isinstance(w.value, str):
            return [w.value]
        if isinstance(w, ast.JoinedStr):
            return ["".join(str(t.value) if isinstance(t, ast.Constant) else "x" for t in w.values)]
        if isinstance(w, ast.Name):
            return [a for v in werte.get(w.id, []) for a in anfang(v)]
        if isinstance(w, ast.Call) and isinstance(w.func, ast.Name):
            return [a for v in werte.get(w.func.id, []) for a in anfang(v)]
        return []
    stellen = [k.args[0] for k in ast.walk(baum) if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)
               and k.func.attr == "append" and isinstance(k.func.value, ast.Name)
               and k.func.value.id == "_text_prepend"]
    return [[a for a in anfang(s) if a] for s in stellen], baum


vorspanne, _baum_main = anhang_vorspanne()
if len(vorspanne) < 8:
    abbruch("Anhang-Stellen in main.py nicht gefunden")
falsch = [v[:1] for v in vorspanne if not v or not all(agent._ist_anhangstext(a) for a in v)]
check(not falsch, "jeder Anhang-Vorspann aus main.py wird als Anhang erkannt", falsch)
laeufe = [k for k in ast.walk(_baum_main) if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)
          and k.func.attr == "mit_lauf"]
check(len(laeufe) >= 2 and all(any(w.arg == "getippt" and getattr(w.value, "id", "") == "_anon_getippt"
                                   for w in k.keywords) for k in laeufe),
      "beide Chat-Laeufe geben das selbst Getippte mit")
zu = [k for k in ast.walk(_baum_main) if isinstance(k, ast.Assign) and getattr(k.targets[0], "id", "") == "_anon_getippt"]
check([getattr(k.value, "id", None) for k in zu] == [None, "task_text"], "gemerkt wird der Text vor dem Voranstellen")
geheim = "Kennwort: Xy7!abcdQ9"
check("Xy7!abcdQ9" not in text(geheim, text=geheim), "Geheimnis wird immer ersetzt")
check("max.mueller@beispiel.de" not in text("Kontakt max.mueller@beispiel.de"), "Adresse ersetzt")
check("max.mueller@beispiel.de" in text("Kontakt max.mueller@beispiel.de", text="nimm max.mueller@beispiel.de"),
      "selbst getippte Adresse bleibt")

# ════════════════════════════════════════════════════════════════════════════
print("[4] Dateien")
IBAN = "DE89 3704 0044 0532 0130 00"


def datei(name, daten, **kw):
    async def tun():
        with Gespraech(**kw):
            return await EX.schuetzen(name, daten)
    return lauf(tun())


def innen(daten):
    """Alles, was in einem ZIP-Format steht – auch das nicht Angezeigte."""
    z = zipfile.ZipFile(io.BytesIO(daten))
    return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())


def bild(texte, fmt="PNG", gif=None):
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)

    def eins(t):
        b = Image.new("RGB", (900, 160), "white")
        ImageDraw.Draw(b).text((30, 50), t, fill="black", font=font)
        return b
    rahmen = [eins(t) for t in texte]
    aus = io.BytesIO()
    if gif:
        rahmen[0].save(aus, "GIF", save_all=True, append_images=rahmen[1:], duration=200, loop=0)
    else:
        rahmen[0].save(aus, fmt)
    return aus.getvalue()


def ocr(img):
    with tempfile.TemporaryDirectory() as tmp:
        return EX._lesen(img, Path(tmp))[1]


aus = io.BytesIO()
d = docx.Document()
p = d.add_paragraph("Patientin: ")
p.add_run("An").bold = True
p.add_run("na Sch")
p.add_run("ulz").italic = True
p.add_run(", IBAN " + IBAN)
d.add_table(1, 1).cell(0, 0).text = "Bernd Vogt"
d.sections[0].header.paragraphs[0].text = "Akte Carla Wirth"
d.core_properties.title = "Befund Anna Schulz"
d.add_picture(io.BytesIO(bild(["Anna Schulz"])))
d.save(aus)
e = datei("a.docx", aus.getvalue())
check(e.status == "ersetzt", "docx: ersetzt", (e.status, e.grund))
nd = docx.Document(io.BytesIO(e.daten))
satz = nd.paragraphs[0].text
check(re.fullmatch(r"Patientin: «PERSON_\d+», IBAN «IBAN_1»", satz), "docx: Name ueber Formatgrenzen, IBAN", satz)
roh = innen(e.daten)
check(not any(w in roh for w in ("Schulz", "ulz<", "Vogt", "Wirth", "0532")), "docx: Tabelle, Kopfzeile, Titel sauber")
check(e.arten.get("PERSON") == 3, "docx: gezaehlt", e.arten)
z = zipfile.ZipFile(io.BytesIO(e.daten))
medien = [n for n in z.namelist() if "/media/" in n]
check(medien and "Schulz" not in ocr(Image.open(io.BytesIO(z.read(medien[0])))), "docx: Bild darin geschwaerzt")

wb = openpyxl.Workbook()
ws = wb.active
ws.append(["Nr", "Nachname", "Status"])
for i, n in enumerate(["Quintana", "Zimmerling", "Anna Schulz"]):
    ws.append([i, n, "offen"])
ws["D2"] = "=1+1"
ws2 = wb.create_sheet("Notiz")
ws2["A1"] = "Rueckruf bei Zimmerling am Montag"
aus = io.BytesIO()
wb.save(aus)
e = datei("a.xlsx", aus.getvalue())
roh = innen(e.daten)
check(e.status == "ersetzt" and not any(n in roh for n in ("Quintana", "Zimmerling", "Schulz")),
      "xlsx: Namensspalte ersetzt, auch in anderen Blaettern", (e.status, e.grund))
nw = openpyxl.load_workbook(io.BytesIO(e.daten))
check(nw.active["B1"].value == "Nachname" and nw.active["C2"].value == "offen" and nw.active["D2"].value == "=1+1",
      "xlsx: Kopf, uebrige Zellen und Formel unveraendert")

pr = pptx.Presentation()
f = pr.slides.add_slide(pr.slide_layouts[5])
f.shapes.title.text = "Fall Anna Schulz"
f.notes_slide.notes_text_frame.text = "Quelle Bernd Vogt"
aus = io.BytesIO()
pr.save(aus)
e = datei("a.pptx", aus.getvalue())
roh = innen(e.daten)
check(e.status == "ersetzt" and "Schulz" not in roh and "Vogt" not in roh, "pptx: Titel und Notizen", e.grund)
check("PERSON" in pptx.Presentation(io.BytesIO(e.daten)).slides[0].shapes.title.text, "pptx: weiter lesbar")

e = datei("a.csv", "Name;Ort\nQuintana;Ulm\nAnna Schulz;Bonn\n".encode())
check(e.daten.decode().startswith("Name;Ort\n") and "Quintana" not in e.daten.decode() and ";Ulm" in e.daten.decode(),
      "csv: Spaltenkopf bleibt, Namen weg", e.daten)
e = datei("a.json", json.dumps({"a": ["M Anna Schulz"], "nachname": "Quintana", "n": 1}).encode())
o = json.loads(e.daten)
check("Schulz" not in str(o) and "Quintana" not in str(o) and o["n"] == 1, "json: Werte und Namensfeld", o)
e = datei("a.html", ('<html><head><title>Anna Schulz</title><script>var d=["Bernd Vogt"];</script></head>'
                     '<body class="x"><p title="Anna Schulz">Fall &amp; Carla&#32;Wirth</p></body></html>').encode())
h = e.daten.decode()
check(not any(n in h for n in NAMEN) and "Wirth" not in h and 'class="x"' in h and "&amp;" in h,
      "html: Text, Attribut, Skriptdaten, Entitaeten", h)
e = datei("a.txt", "Anna Schulz rief für uns an".encode("cp1252"))
check(e.daten == "«PERSON_1» rief für uns an".encode("cp1252"), "txt: ersetzt, Kodierung bleibt", e.daten)
unver = "Nichts Besonderes, Umsatz 12".encode()
e = datei("a.txt", unver)
check(e.status == "sauber" and e.daten is unver, "ohne Fund: byte-gleich")

# Verschluesselte Schreibweisen und Stellen neben dem Text (Review 2026-12-22):
# jede dieser Dateien galt als "sauber" und ging mit Klarnamen hinaus.
def ohne(e, *woerter):
    return e.status == "ersetzt" and not any(w.encode() in e.daten for w in woerter)


NAMEN_ALT, NAMEN = NAMEN, NAMEN + ("Jörg Müller",)
e = datei("a.rtf", rb"{\rtf1\ansi{\fonttbl{\f0 Anna Schulz;}}Heute rief J\'f6rg M\'fcller an.\par Rest\par}")
check(ohne(e, "M\\'fcller", "J\\'f6rg") and b"PERSON_1" in e.daten and b"\\par Rest\\par}" in e.daten
      and b"{\\f0 Anna Schulz;}" in e.daten, "rtf: Umlaute als \\'xx erkannt, Rest unveraendert", e.daten)
e = datei("a.rtf", rb"{\rtf1\ansi\uc1 J\u246?rg M\u252\'fcller, \b An\b0 na {\i Schulz}\'e4 und Bernd Vogt}")
check(ohne(e, "Vogt", "rg M") and e.arten.get("PERSON") >= 2, "rtf: \\uN mit Ersatzzeichen", e.daten)
e = datei("a.rtf", rb"{\rtf1\ansi \b An\b0 na {\i Schulz} rief an}")
check(ohne(e, "Schulz") and b"rief an}" in e.daten, "rtf: Name ueber Formatgrenzen", e.daten)
e = datei("a.rtf", rb"{\rtf1{\info{\author FIRMA\\anna.beispiel}}Umsatz}")
check(ohne(e, "anna.beispiel") and b"Umsatz}" in e.daten, "rtf: Autor im Dateikopf", e.daten)
r = rb"{\rtf1\ansi Umsatz f\'fcr alle Werke\par}"
check(datei("a.rtf", r).daten is r, "rtf ohne Fund: byte-gleich")
check(datei("a.rtf", rb"{\rtf1 x{\pict\pngblip 89504e47}}").status == "unpruefbar", "rtf mit Bild: unpruefbar")

EML = "Subject: Rueckruf\nMIME-Version: 1.0\nContent-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: %s\n\n%s\n"
import base64  # noqa: E402
import quopri  # noqa: E402
satz = "Jörg Müller rief an, bitte melden."
qp = EML % ("quoted-printable", quopri.encodestring(satz.encode()).decode())
b64 = EML % ("base64", base64.b64encode(satz.encode()).decode())
for art, t in (("quoted-printable", qp), ("base64", b64)):
    for name in ("a.eml", "a.txt"):
        check(datei(name, t.encode()).status == "unpruefbar", f"{name}, {art}: mit Namen zurueckgehalten")
for davor in ("\n", "From x Mon Jan  1 00:00:00 2026\n"):
    check(datei("a.eml", (davor + b64).encode()).status == "unpruefbar",
          f"eml mit Vorlauf {davor[:5]!r}: trotzdem gelesen")
t = (EML % ("base64", base64.b64encode("Umsatz für März".encode()).decode())).encode()
check(datei("a.eml", t).daten is t, "eml ohne Fund: byte-gleich")

e = datei("a.py", b"x = 'J\\u00f6rg M\\u00fcller rief an'")
check(e.status == "unpruefbar", "Quelltext: Name nur als \\u00f6 lesbar -> zurueckgehalten", e.status)
t = b"x = 'gr\\u00fcn'  # Anna Schulz"
e = datei("a.py", t)
check(ohne(e, "Schulz") and b"\\u00fc" in e.daten, "Quelltext: lesbarer Name ersetzt, Schreibweise bleibt", e.daten)

e = datei("a.html", ("<p title='Anna Schulz' class='Anna Schulz'>x</p><a data-x=\"{&quot;n&quot;:&quot;Bernd Vogt&quot;}\">y</a>"
                     "<script>// it's Carla Wirth\nvar d=" + json.dumps(["Jörg Müller </b>"]) +
                     ", u='https://x/y', t=`Fall Bernd Vogt ${n}`;</script>").encode())
h = e.daten.decode()
check("title=\"«PERSON_" in h and "class='Anna Schulz'" in h, "html: Attribut in einfachen Anfuehrungszeichen", h)
check("fcller" not in h and "Wirth" not in h and "Vogt" not in h, "html: Skript mit \\u00f6, Kommentar, Vorlage", h)
check("u='https://x/y'" in h and "${n}`" in h and "<\\/b>" in h, "html: uebriges Skript laeuft weiter", h)
lang = "x " * 3000
e = datei("a.html", f'<p data-k="{lang}Anna Schulz">y</p><script>var a="{lang}Bernd Vogt";</script>'.encode())
check(ohne(e, "Schulz", "Vogt"), "html: auch in sehr langen Werten")
e = datei("a.xml", b"<a wer='Anna Schulz'><![CDATA[Fall Bernd Vogt]]></a>")
check(ohne(e, "Schulz", "Vogt") and e.daten.endswith(b"]]></a>"), "xml: freies Attribut, CDATA", e.daten)

from openpyxl.comments import Comment  # noqa: E402
from openpyxl.workbook.defined_name import DefinedName  # noqa: E402


def mappe(fuellen):
    w = openpyxl.Workbook()
    fuellen(w)
    a = io.BytesIO()
    w.save(a)
    return a.getvalue()


def alles(w):
    a = w.active
    a.title = "Anna Schulz"
    a["A1"] = 5
    b = w.create_sheet("Uebersicht")
    b["A1"] = "='Anna Schulz'!A1+1"
    b["A2"] = '=IF(A1>1,"Bernd Vogt","ja")'
    b["A3"] = 1
    b["A3"].comment = Comment("bitte pruefen", "Quintana")
    b.oddHeader.center.text = "Stand Carla Wirth"
    b.oddHeader.left.text = "&P"
    w.defined_names["Bereich"] = DefinedName("Bereich", attr_text="'Anna Schulz'!$A$1")
    w.properties.creator = "anna.beispiel"


e = datei("a.xlsx", mappe(alles))
roh = innen(e.daten)
check(e.status == "ersetzt" and not any(n in roh for n in ("Schulz", "anna.beispiel", "Vogt", "Wirth", "Quintana")),
      "xlsx: Blattname, Formeltext, Kopfzeile, Kommentar-Autor, Ersteller, Bereichsname",
      [n for n in ("Schulz", "anna.beispiel", "Vogt", "Wirth", "Quintana") if n in roh])
nw = openpyxl.load_workbook(io.BytesIO(e.daten))
b = nw["Uebersicht"]
blatt = nw.sheetnames[0]
check(b["A1"].value == f"='{blatt}'!A1+1" and nw.defined_names["Bereich"].attr_text == f"'{blatt}'!$A$1"
      and b.oddHeader.left.text == "&P" and str(b["A2"].value).endswith(',"ja")'),
      "xlsx: Bezuege zeigen auf den neuen Blattnamen, Steuerzeichen bleiben",
      (nw.sheetnames, b["A1"].value, b["A2"].value, b.oddHeader.left.text))
HELFER_ALT = NAMEN
# "Sheet" und "Q1" hielt die echte Namenserkennung fuer Personen; hier Namen, die
# noch in keiner Probe vorkamen (Fundspeicher).
NAMEN = NAMEN + ("Tabelle7", "KW 31")
r = mappe(lambda w: (w.active.__setitem__("A1", "='KW 31'!B2"), w.create_sheet("KW 31"),
                     w.create_sheet("Tabelle7")))
check(datei("a.xlsx", r).daten is r, "xlsx: Vorgabenamen und Zeitraeume sind keine Personen, byte-gleich")
NAMEN = HELFER_ALT
check(EX._formel("'Anna Schulz:B'!A1&Lang!A1&\"a!b\"", {"Anna Schulz": "O'X", "Lang": "N N"}, str)
      == "'O''X:B'!A1&'N N'!A1&\"a!b\"", "Formel: 3D-Bezug, Hochkomma, Bezug ohne Anfuehrungszeichen",
      EX._formel("'Anna Schulz:B'!A1&Lang!A1&\"a!b\"", {"Anna Schulz": "O'X", "Lang": "N N"}, str))
neu = EX._blattnamen(["Anna Schulz " + "x" * 19, "Anna Schulz " + "y" * 19], type("S", (), {
    "ersetzen": lambda self, t: "P" * 40})())
check(len(set(neu.values())) == 2 and all(len(n) <= 31 for n in neu.values()),
      "xlsx: Blattnamen hoechstens 31 Zeichen und eindeutig", neu)

d = docx.Document()
d.add_paragraph("Umsatz")
d.core_properties.author = "python-docx"
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
ins = OxmlElement("w:ins")
ins.set(qn("w:author"), "Quintana")
ins.set(qn("w:id"), "1")
d.paragraphs[0]._p.append(ins)
aus = io.BytesIO()
d.save(aus)
e = datei("a.docx", aus.getvalue())
check(e.status == "ersetzt" and "Quintana" not in innen(e.daten) and "python-docx" in innen(e.daten),
      "docx: Autor der Aenderungsverfolgung, Programmname bleibt", (e.status, e.grund))
NAMEN = NAMEN_ALT

# Laufzeit: jedes Muster muss linear laufen (vierfache Laenge, hoechstens ~8-fache Zeit)
import time as _zeit  # noqa: E402
for wie, muster, stueck in (("Skript", EX._SKRIPT_RE, "/*a"), ("Skript", EX._SKRIPT_RE, "`"), ("Skript", EX._SKRIPT_RE, "(/["),
                            ("Skript", EX._SKRIPT_RE, "( "), ("Skript", EX._SKRIPT_RE, "'\\"),
                            ("Tag", EX._TAG_RE, "<!--"), ("Tag", EX._TAG_RE, "<![CDATA["), ("Attribut", EX._ATTR_RE, "a"),
                            ("Attribut", EX._ATTR_RE, "a='"), ("Formel", EX._F_TEXT, '"'), ("Blatt", EX._F_BLATT, "'"),
                            ("Blatt", EX._F_BLATT, "a"), ("Schreibweise", EX._ESC_RE, "=C3"), ("Kopfzeile", EX._KF_CODE, '&"')):
    def dauer(n):
        t = stueck * n
        beste = 9.9
        for _ in range(3):
            a = _zeit.perf_counter()
            for _m in muster.finditer(t):
                pass
            beste = min(beste, _zeit.perf_counter() - a)
        return beste
    k, g = dauer(4000), dauer(16000)
    check(g < max(8 * k, 0.02), f"{wie}: linear bei {stueck!r}", (k, g))



def seite_dauer(n):
    a = _zeit.perf_counter()
    datei("a.html", b"<script>x</script>" * n)
    return _zeit.perf_counter() - a


k, g = min(seite_dauer(2000) for _ in range(2)), min(seite_dauer(8000) for _ in range(2))
check(g < 8 * k, "html: viele Skripte, linear", (k, g))
e = datei("a.html", b"<script>if (/'/.test(a)) b = 'Anna Schulz';\nvar c = 'M\\u00fcller'</script>")
check(ohne(e, "Schulz") and b"if (/'/.test(a)) b = '" in e.daten and b"M\\u00fcller" in e.daten,
      "html: Anfuehrungszeichen in einem Muster verschiebt nichts", e.daten)
e = datei("a.html", b"<script>x = y.split(/[/'\"]/); z = a / b; b = \"Anna Schulz\"; c = d / 2</script>")
check(ohne(e, "Schulz") and b"split(/[/'\"]/); z = a / b;" in e.daten and b"c = d / 2" in e.daten,
      "html: Muster mit Zeichenklasse, Division bleibt", e.daten)

aus = io.BytesIO()
with zipfile.ZipFile(aus, "w") as z:
    z.writestr("ordner/liste.csv", "Name;Ort\nQuintana;Ulm\n")
    z.writestr("Anna Schulz.txt", "x")
e = datei("a.zip", aus.getvalue())
z = zipfile.ZipFile(io.BytesIO(e.daten))
check("Quintana" not in innen(e.daten) and not any("Schulz" in n for n in z.namelist()),
      "zip: Inhalt und Dateiname", z.namelist())

Bild = bild(["Patient Anna Schulz ruft an"])
if "Anna Schulz" not in ocr(Image.open(io.BytesIO(Bild))):
    abbruch("Texterkennung liest die Probe nicht")
e = datei("a.png", Bild)
gelesen = ocr(Image.open(io.BytesIO(e.daten)))
check(e.status == "ersetzt" and "Schulz" not in gelesen and "Patient" in gelesen, "png: Name schwarz, Rest lesbar", gelesen)
e = datei("a.gif", bild(["erste Seite", "Patient Bernd Vogt"], gif=True))
g = Image.open(io.BytesIO(e.daten))
g.seek(g.n_frames - 1)
gelesen = ocr(g)
check(e.status == "ersetzt" and g.n_frames == 2 and "Vogt" not in gelesen, "gif: zweites Einzelbild", (e.status, gelesen))

seiten = [Image.open(io.BytesIO(bild(["Patient Anna Schulz"]))), Image.open(io.BytesIO(bild(["Seite zwei"])))]
aus = io.BytesIO()
seiten[0].save(aus, "PDF", save_all=True, append_images=seiten[1:])
e = datei("scan.pdf", aus.getvalue())
import pypdfium2 as pdfium  # noqa: E402


def pdf_bild(daten, nr):
    dok = pdfium.PdfDocument(daten)
    try:
        return dok[nr].render(scale=2).to_pil()
    finally:
        dok.close()


check(e.status == "ersetzt" and "Schulz" not in ocr(pdf_bild(e.daten, 0)) and "zwei" in ocr(pdf_bild(e.daten, 1)),
      "pdf (gescannt): Name schwarz, andere Seite bleibt", (e.status, e.grund))


def text_pdf(zeile):
    """Kleinstes PDF mit echter Textebene."""
    strom = f"BT /F1 18 Tf 50 700 Td ({zeile}) Tj ET".encode()
    teile = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(strom), strom),
             b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    raus, orte = b"%PDF-1.4\n", []
    for i, t in enumerate(teile, 1):
        orte.append(len(raus))
        raus += b"%d 0 obj\n%s\nendobj\n" % (i, t)
    x = len(raus)
    raus += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in orte)
    return raus + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x


probe = text_pdf("Befund Anna Schulz vom Montag")
with pdfplumber.open(io.BytesIO(probe)) as pdf:
    if "Anna Schulz" not in (pdf.pages[0].extract_text() or ""):
        abbruch("Probe-PDF hat keine Textebene")
e = datei("a.pdf", probe)
with pdfplumber.open(io.BytesIO(e.daten)) as pdf:
    ebene = pdf.pages[0].extract_text() or ""
gelesen = ocr(pdf_bild(e.daten, 0))
check(e.status == "ersetzt" and "Schulz" not in ebene and "Schulz" not in gelesen and "Befund" in gelesen,
      "pdf: Name weder in Textebene noch im Bild", (ebene, gelesen))

e = datei("a.mp3", b"ID3\x00\x01" + bytes(range(256)))
check(e.status == "unpruefbar" and e.grund, "Ton: unpruefbar mit Grund", e.grund)
e = datei("a.docx", b"PK\x03\x04kaputt")
check(e.status == "unpruefbar", "beschaedigt: unpruefbar")
HELFER.fehler = RuntimeError("weg")
e = datei("neu.txt", b"Anna Schulz rief gestern an")
check(e.status == "unpruefbar", "Namenserkennung aus: unpruefbar, nicht still durch", e.status)
HELFER.fehler = None

# Technische Namen der Vorlage sind keine Personen (ECHT 2026-12-23: zehn Funde in
# einer Praesentation ohne eine einzige Person). Das Modell der Namenserkennung ist
# hier eine Attrappe, die genau diese Fehlgriffe macht.
_echte_namen = NAMEN
NAMEN = _echte_namen + ("Title Placeholder", "Akzentstrich", "Steve Canny", "Picture Placeholder")
from pptx import Presentation as _Prs  # noqa: E402
A._ERKANNT.clear()      # fruehere Abschnitte haben "Steve Canny" als "keine Person" gemerkt


def folie(form="Title Placeholder 1", autor="Steve Canny"):
    prs = _Prs()
    f = prs.slides.add_slide(prs.slide_layouts[5])
    f.shapes.title.text = "Vorteile"
    f.shapes.title.name = form
    prs.slide_layouts[0].placeholders[0].name = "Akzentstrich"
    prs.core_properties.last_modified_by = autor
    b = io.BytesIO()
    prs.save(b)
    return b.getvalue()


e = datei("neu.pptx", folie())
check(e.status == "sauber", "Formnamen der Vorlage und Bibliotheksautor: keine Personen", (e.status, e.arten))
e = datei("neu.pptx", folie("Picture Anna Schulz"))
check(e.status == "ersetzt" and "Anna Schulz" not in innen(e.daten),
      "echter Name im Formnamen wird weiter ersetzt", (e.status, e.arten))
e = datei("neu.pptx", folie(autor="Anna Schulz"))
check(e.status == "ersetzt", "echter Name als Bearbeiter wird weiter ersetzt", (e.status, e.arten))
NAMEN = _echte_namen

# ════════════════════════════════════════════════════════════════════════════
print("[5] Auslieferung")


def liefern(name="b.txt", inhalt=b"Anna Schulz rief an", zweite=False, verborgen="Dora Klein", art="PERSON",
            luecke=False, **kw):
    """``verborgen``: was in diesem Gespraech vor dem Modell anonymisiert wurde."""
    with tempfile.TemporaryDirectory() as tmp:
        async def tun():
            with Gespraech(**kw) as lf:
                if verborgen:
                    lf.tresor.platzhalter(verborgen, art)
                if luecke:
                    lf.tresor.luecken.add("namen")
                raus = []
                for i in range(2 if zweite else 1):
                    p = Path(tmp) / f"{i}__{name}"
                    p.write_bytes(inhalt)
                    h = await EX.ausliefern(p, name)
                    raus.append((h, p.read_bytes() if p.exists() else None))
                return raus
        return lauf(tun())


skill(pflicht=True)
k = Kanal()
(h, inhalt), = liefern(kanal=k.k, an=False)
check(h.freigegeben and b"Schulz" not in inhalt and not k.karten, "vorgeschrieben: ersetzt ohne Karte", inhalt)
(h, inhalt), = liefern("b.mp3", b"ID3\x00" + bytes(range(256)))
check(not h.freigegeben and inhalt is None and "b.mp3" in h.text, "vorgeschrieben, unpruefbar: zurueckgehalten", h.text)
skill()
k = Kanal(ausblenden=True)
r = liefern(kanal=k.k, zweite=True)
check(all(h.freigegeben and b"Schulz" not in i for h, i in r) and len(k.karten) == 1,
      "Frage: ersetzt, Wahl gilt fuer den ganzen Auftrag", len(k.karten))
check(k.karten and k.karten[0]["werkzeug"] == "datei_export" and k.karten[0]["datenschutz"]["arten"] == {"PERSON": 1},
      "Karte nennt Datei und Arten", k.karten)
k = Kanal(ausblenden=False)
(h, inhalt), = liefern(kanal=k.k)
check(h.freigegeben and b"Anna Schulz" in inhalt, "Frage: Klartext gewaehlt")
k = Kanal(erlaubt=False)
(h, inhalt), = liefern(kanal=k.k)
check(not h.freigegeben and inhalt is None, "Frage: abgelehnt, Datei weg")
k = Kanal()
(h, inhalt), = liefern(kanal=k.k, an=False)
check(h.freigegeben and b"Anna Schulz" in inhalt and not k.karten, "Schalter aus: Klartext ohne Karte")
(h, inhalt), = liefern(oberflaeche=False, an=False)
check(h.freigegeben and b"Schulz" not in inhalt, "ohne Oberflaeche: ersetzt")
k = Kanal()
(h, inhalt), = liefern(kanal=k.k, eingelesen=False, verlauf=[])
check(b"Anna Schulz" in inhalt and not k.karten, "nichts eingelesen: unveraendert, keine Karte")

# Betreiber 2026-12-23: "wurde nichts anonymisiert, sollte die Frage auch nicht kommen"
k = Kanal()
(h, inhalt), = liefern(kanal=k.k, verborgen="")
check(h.freigegeben and b"Anna Schulz" in inhalt and not k.karten, "nichts anonymisiert: keine Frage", k.karten)
k = Kanal()
(h, inhalt), = liefern("b.mp3", b"ID3\x00" + bytes(range(256)), kanal=k.k, verborgen="")
check(h.freigegeben and inhalt is not None and not k.karten, "nichts anonymisiert, unpruefbar: keine Frage", k.karten)
k = Kanal()
liefern(kanal=k.k, verborgen="Dora Klein", text="Schreib etwas ueber Dora Klein")
check(not k.karten, "nur selbst Getipptes verborgen: keine Frage", k.karten)
k = Kanal()
liefern(kanal=k.k, verborgen="geheim123", art=A.GEHEIM, text="Kennwort geheim123")
check(len(k.karten) == 1, "Geheimnis verborgen: Frage, auch wenn es getippt war", k.karten)
k = Kanal()
liefern(kanal=k.k, verborgen="", luecke=True)
check(len(k.karten) == 1, "Erkennung im Lauf ausgefallen: 'nichts' gilt nicht, Frage bleibt", k.karten)
skill(pflicht=True)
k = Kanal()
(h, inhalt), = liefern(kanal=k.k, verborgen="")
check(b"Schulz" not in inhalt and not k.karten, "vorgeschrieben: ersetzt, auch wenn vorher nichts verborgen war", inhalt)
skill()

# Schon Geliefertes und Aelteres (DEV 2026-12-22: das Original beim Benutzer
# wurde von einer spaeteren Antwort ueberschrieben).
from backend import documents as DOK  # noqa: E402


def nochmal(vermerkt: bool, danach: bytes = b"", **kw):
    """Datei liegt VOR dem Auftrag; Rueckgabe (Hinweis, Original, alle Dateien)."""
    alt_dir, alt_reg = DOK.DOCS_DIR, DOK._REGISTRY
    with tempfile.TemporaryDirectory() as tmp:
        DOK.DOCS_DIR, DOK._REGISTRY = Path(tmp), Path(tmp) / ".owners.json"
        try:
            p = Path(tmp) / ("a" * 32 + "__b.txt")
            p.write_bytes(b"Anna Schulz rief an")
            if vermerkt:
                DOK.register(p.name, "alice")
                if not (DOK.ausgabe_merken(p.name) and DOK.ausgegeben(p.name)):
                    print("ABBRUCH: Ausgabe-Vermerk greift nicht"); sys.exit(2)
            if danach:
                p.write_bytes(danach)
            import time
            time.sleep(0.12)

            async def tun():
                with Gespraech(**kw) as lf:
                    lf.tresor.platzhalter("Dora Klein", "PERSON")
                    return await EX.ausliefern(p, "b.txt")
            h = lauf(tun())
            return h, p.read_bytes() if p.exists() else None, {
                f.name: f.read_bytes() for f in Path(tmp).glob("*.txt")}
        finally:
            DOK.DOCS_DIR, DOK._REGISTRY = alt_dir, alt_reg


k = Kanal(ausblenden=True)
h, orig, alle = nochmal(True, kanal=k.k)
check(h.freigegeben and not h.datei and orig == b"Anna Schulz rief an" and not k.karten,
      "schon geliefert: unveraendert, keine Karte", (h, orig))
k = Kanal(ausblenden=True)
h, orig, alle = nochmal(True, danach=b"Neu: Anna Schulz rief an", kanal=k.k)
check(len(k.karten) == 1 and h.datei and b"Schulz" not in alle.get(h.datei, b"Schulz"),
      "nach der Lieferung geaendert: wird wieder geprueft", (h, alle))
k = Kanal(ausblenden=True)
h, orig, alle = nochmal(False, kanal=k.k)
check(orig == b"Anna Schulz rief an" and re.fullmatch(r"[0-9a-f]{32}__b\.txt", h.datei or "")
      and b"Schulz" not in alle.get(h.datei, b"Schulz"), "aeltere Datei: Kopie ersetzt, Original bleibt", (h, alle))
k = Kanal(erlaubt=False)
h, orig, alle = nochmal(False, kanal=k.k)
check(not h.freigegeben and orig == b"Anna Schulz rief an", "aeltere Datei abgelehnt: Original bleibt", (h, orig))

# Laeufe ohne Chat (Kacheln SAP/VEMAS, Messenger): ``_deliver_docs`` laeuft dort
# nicht, der Link aus dem Office-Werkzeug galt trotzdem (Review 2026-12-22).
def ohne_chat(inhalt=b"Anna Schulz rief an", ext="txt", owner="alice", antwort=None, genannt=True):
    alt_dir, alt_reg = DOK.DOCS_DIR, DOK._REGISTRY
    with tempfile.TemporaryDirectory() as tmp:
        DOK.DOCS_DIR, DOK._REGISTRY = Path(tmp), Path(tmp) / ".owners.json"
        try:
            import time
            beginn = time.time() - 1
            cap = "b" * 32 + "__liste." + ext
            (Path(tmp) / cap).write_bytes(inhalt)
            DOK.register(cap, owner)
            link = f"[📥 liste.{ext} herunterladen](/api/documents/{cap})"
            ag = type("Ag", (), {"_CAP_NAME": agent.JarvisAgent._CAP_NAME, "actor_name": lambda s: "alice"})()

            async def tun():
                with Gespraech(oberflaeche=False):
                    import contextvars  # noqa: F401
                    m = A._cv.set(None)      # diese Laeufe haben keinen Lauf des Anonymisierers
                    try:
                        return await agent.JarvisAgent._dateien_schuetzen(
                            ag, ["Fertig: " + (link if genannt else "")], [link], beginn)
                    finally:
                        A._cv.reset(m)
            t = "\n".join(lauf(tun()))
            p = Path(tmp) / cap
            return t, cap, p.read_bytes() if p.exists() else None
        finally:
            DOK.DOCS_DIR, DOK._REGISTRY = alt_dir, alt_reg


skill(pflicht=True)
t, cap, inhalt = ohne_chat()
check(cap in t and inhalt is not None and b"Schulz" not in inhalt and "anonymisiert" in t,
      "ohne Chat: Datei an Ort und Stelle ersetzt, Link bleibt, Hinweis", (t, inhalt))
t, cap, inhalt = ohne_chat(genannt=False)
check(inhalt is not None and b"Schulz" not in inhalt and "🔒" not in t,
      "ohne Chat: auch eine nur vom Werkzeug genannte Datei", (t, inhalt))
t, cap, inhalt = ohne_chat(b"ID3\x00" + bytes(range(256)), "mp3")
check("/api/documents/" not in t and "herunterladen" not in t and inhalt is None and "nicht bereitgestellt" in t,
      "ohne Chat, unpruefbar: Link faellt weg, Datei auch", (t, inhalt))
t, cap, inhalt = ohne_chat(owner="bob")
check(inhalt == b"Anna Schulz rief an" and "🔒" not in t, "ohne Chat: fremde Datei bleibt unberuehrt", (t, inhalt))
skill(enabled=False)
t, cap, inhalt = ohne_chat()
check(inhalt == b"Anna Schulz rief an" and cap in t, "ohne Chat, Skill aus: unveraendert")
skill()

# Einzelne Hauptwoerter sind kein Name – ausser sie sind auch einer
# Der Hilfsprozess legt stdout beim Import auf stderr – hier zuruecknehmen, sonst
# fehlt der Gegenprobe die Bilanzzeile.
_aus = sys.stdout
from backend import anonym_helfer as AH  # noqa: E402
sys.stdout = _aus


class _Wort:
    def __init__(self, text, pos):
        self.text, self.pos_ = text, pos


def verworfen(wort, pos="NOUN"):
    return AH._nur_hauptwort(type("D", (), {"char_span": lambda s, a, b, alignment_mode="": [_Wort(wort, pos)]})(),
                             0, len(wort))


check(verworfen("Papierstau") and verworfen("Strom"), "Positivkontrolle: Fachwoerter werden verworfen")
check(not any(verworfen(w) for w in ("Brand", "Keller", "Beck", "Stahl", "Müller")), "Nachnamen bleiben Namen",
      [w for w in ("Brand", "Keller", "Beck", "Stahl", "Müller") if verworfen(w)])
check(not any(verworfen(w) for w in ("Brands", "Müllers", "BRAND", "Voss'")), "auch im Genitiv und gross geschrieben",
      [w for w in ("Brands", "Müllers", "BRAND", "Voss'") if verworfen(w)])

# Feldwerte eines Tickets sind keine Personen (ECHT 2026-12-23: "Prio: «PERSON_1»")
def als_person(text, wort):
    a = text.index(wort)
    return bool(A._person_treffer(text, [{"start": a, "end": a + len(wort)}]))


_FELD = [w for w in ("Middle", "Trivial", "Rejected", "Reopened", "Task", "Sub-task", "Zurückgestellt")
         if als_person("Status: Offen | Prio: %s\nBeschreibung: x" % w, w)]
check(_FELD == [], "Feldwerte eines Tickets gelten nicht als Person", _FELD)
check(not als_person("**Link:** https://jira.beispiel.de/x", "Link"), "Beschriftung Link ist keine Person")
check(not als_person("Jira Ticket PRJA-6", "PRJA-6"), "eine Ticketnummer ist keine Person")
_NAMEN = [(t, w) for t, w in (("PRJA-6 Schulz", "PRJA-6 Schulz"), ("Link bittet um Rückruf", "Link"), ("Link: ruft morgen an", "Link"),
                              ("Prio: Low\nMelder: Major", "Low"), ("Prio: Low\nMelder: Major", "Major"),
                              ("Bearbeiter: Anna Middle", "Anna Middle"), ("Bearbeiter: Schulz", "Schulz"))
          if not als_person(t, w)]
check(_NAMEN == [], "Positivkontrolle: Namen und mögliche Nachnamen bleiben Personen", _NAMEN)

# ════════════════════════════════════════════════════════════════════════════
print("[6] E-Mail")


def mail(kanal=None, args=None, werkzeug="email_senden", verborgen="Dora Klein", **kw):
    a = args or {"an": "kunde@beispiel.de", "betreff": "Fall Anna Schulz", "text": "Bernd Vogt meldet sich."}
    ex = dict(a)

    async def tun():
        with Gespraech(kanal=kanal.k if kanal else None, **kw) as lf:
            if verborgen:
                lf.tresor.platzhalter(verborgen, "PERSON")
            m = wirkung.auftrag_cv.set(wirkung.Auftrag("probe", True))
            try:
                return await wirkung.freigabe(werkzeug, a, wirkung.AUSSEN, ex)
            finally:
                wirkung.auftrag_cv.reset(m)
    return lauf(tun()), ex


skill(pflicht=True)
k = Kanal(ausblenden=False)
r, ex = mail(k, an=False)
check(r is None and "Schulz" not in ex["betreff"] and "Vogt" not in ex["text"], "vorgeschrieben: kein Klartext-Weg", ex)
check(k.karten and "Vogt" not in json.dumps(k.karten[0]["argumente"], ensure_ascii=False)
      and k.karten[0]["datenschutz"]["vorgeschrieben"] is True, "Karte zeigt die ersetzte Fassung", k.karten)
check(ex.get("_anonym") is True, "Merker fuer die Anhaenge gesetzt")
HELFER.fehler = RuntimeError("weg")
k = Kanal()
r, ex = mail(k, args={"an": "a@beispiel.de", "betreff": "neu", "text": "Carla Wirth kommt morgen"})
check(isinstance(r, str) and "NICHT AUSGEFÜHRT" in r and not k.karten, "Erkennung aus: nichts geht hinaus", r)
HELFER.fehler = None
r, ex = mail(Kanal(), werkzeug="jira_add_comment", args={"issue": "PRJA-1", "comment": "Anna Schulz meldet"}, an=False)
check("Schulz" not in ex["comment"], "vorgeschrieben: auch Jira ohne Wahl", ex)
skill()
k = Kanal(ausblenden=True)
r, ex = mail(k)
check("Vogt" not in ex["text"] and ex.get("_anonym") and k.karten[0]["datenschutz"]["vorgeschrieben"] is False,
      "Frage: ausgeblendet", ex)
k = Kanal(ausblenden=False)
r, ex = mail(k, args={"an": "a@beispiel.de", "betreff": "x", "text": "Bernd Vogt", "_anonym": True})
check(ex["text"] == "Bernd Vogt" and "_anonym" not in ex, "Frage: Klartext gewaehlt; Merker vom Modell zaehlt nicht", ex)
k = Kanal(ausblenden=False)
r, ex = mail(k, an=False)
check("Vogt" in ex["text"] and "datenschutz" not in k.karten[0], "Schalter aus: Klartext, kein Hinweis")
r, ex = mail(oberflaeche=False, an=False)
check(r is None and "Vogt" not in ex["text"], "ohne Oberflaeche: ersetzt")


k = Kanal()
r, ex = mail(k, {"mail_id": "1", "an": "a@beispiel.de", "text": "zur Info"}, "email_weiterleiten")
check(k.karten[0].get("datenschutz", {}).get("unveraendert") == ["weitergeleitet"],
      "Weiterleitung ohne Fund im Vorwort: Karte nennt das Original", k.karten)


# Betreiber 2026-12-23: auch bei E-Mail und Jira nur fragen, wenn vorher anonymisiert wurde.
def karte_ohne(werkzeug="email_senden", args=None, **kw):
    k = Kanal(ausblenden=False)
    r, ex = mail(k, args, werkzeug, **kw)
    return r is None and len(k.karten) == 1, k.karten and "datenschutz" in k.karten[0], ex


gesendet, wahl, ex = karte_ohne()
check(gesendet and wahl and "Anna Schulz" in ex["betreff"], "Positivkontrolle: etwas anonymisiert, Karte mit Wahl", ex)
gesendet, wahl, ex = karte_ohne(verborgen="")
check(gesendet and not wahl and "Anna Schulz" in ex["betreff"] and "_anonym" not in ex,
      "E-Mail, nichts anonymisiert: gewoehnliche Karte ohne Wahl", ex)
gesendet, wahl, ex = karte_ohne(verborgen="Kunde Beispiel", args={
    "an": "kunde.beispiel@firma.local", "betreff": "Fall Anna Schulz", "text": "x"})
check(gesendet and not wahl, "nur der Empfaenger war verborgen: keine Wahl", ex)
gesendet, wahl, ex = karte_ohne("email_weiterleiten", {"mail_id": "1", "an": "a@beispiel.de", "text": "zur Info"},
                                verborgen="")
check(gesendet and not wahl, "Weiterleitung, nichts anonymisiert: keine Wahl", ex)
JIRA = {"key": "PRJA-1", "body": "Anna Schulz meldet sich"}
gesendet, wahl, ex = karte_ohne("jira_add_comment", JIRA)
check(gesendet and wahl, "Jira, etwas anonymisiert: Karte mit Wahl")
gesendet, wahl, ex = karte_ohne("jira_add_comment", JIRA, verborgen="")
check(gesendet and not wahl and "Anna Schulz" in ex["body"], "Jira, nichts anonymisiert: keine Wahl", ex)
_r, ex = mail(None, JIRA, "jira_add_comment", oberflaeche=False, verborgen="")
check("Anna Schulz" not in ex["body"], "Jira ohne Oberflaeche: weiter ausgeblendet", ex)
skill(pflicht=True)
for wz, a in (("email_senden", None), ("jira_add_comment", JIRA)):
    k = Kanal(ausblenden=False)
    _r, ex = mail(k, a, wz, verborgen="")
    check("Schulz" not in json.dumps(ex, ensure_ascii=False), f"vorgeschrieben, {wz}: ersetzt auch ohne Vorgeschichte", ex)
skill()

# ECHT 2026-12-25: eine Mail ohne jeden Namen loeste die Frage aus – "HL7", "BSG" und "Glucose"
# galten seit der Analyse der Tickets als Personen.
print("[6b] Fehlgriffe der Namenserkennung")
_KURZ = ("HL7", "Hl7", "HbA1c", "K24", "K23/K16/K24", "BSG", "**BSG**", "CRP", "HL7 BSG",
         "https://jira.beispiel.de/browse/PRJA-1466")
_f = [w for w in _KURZ if als_person("Wert %s im Befund" % w, w)]
check(_f == [], "Kuerzel und Ticketadresse sind keine Person", _f)
_BLEIBT = ("KRAUSE", "Krause2", "ULF", "Ng", "NG", "Frau BSG", "K24 Muster", "Anna Schulz",
           "https://portal.beispiel.de/Erika.Musterfrau")
_f = [w for w in _BLEIBT if not als_person("Wert %s im Befund" % w, w)]
check(_f == [], "Positivkontrolle: was ein Name sein kann, bleibt eine Person", _f)
_ROLLE = ("Ich", "Benutzer", "Vorname des Patienten", "Nachname des Patienten", "NAME", "Login-User", "**Absender**",
          "Benutzername", "Patientinnen und Patienten")
_f = [w for w in _ROLLE if als_person("Wert %s im Befund" % w, w)]
check(_f == [], "Feld- und Rollenbezeichnungen sind keine Person", _f)
_BLEIBT = ("Benutzer Krause", "Patient Yilmaz", "Name: Vogt", "Mitarbeiterin Unruh")
_f = [w for w in _BLEIBT if not als_person("Wert %s im Befund" % w, w)]
check(_f == [], "Positivkontrolle: ein Name neben der Bezeichnung bleibt eine Person", _f)
_t = A.Tresor()
_t.platzhalter("K24 Muster", "PERSON")
check(_t.maskieren("K24 und Muster", []).startswith("K24 und «"), "Kuerzel in einem laengeren Fund zaehlt nicht allein",
      _t.maskieren("K24 und Muster", []))

import backend.gliner_modell as GM  # noqa: E402
GM.bereit = lambda name: Path("/nirgends")
FACH = {"an": "a@beispiel.de", "betreff": "Laborwerte", "text": "Glucose im Serum falsch zugeordnet, K24 betroffen"}


def fach(verborgen=("Dora Klein", "Glucose", "K24 Muster"), treffer=3, args=None, kanal=True, saetze=None,
         werkzeug="email_senden", feld="text", **kw):
    """Mail nach einer Analyse, in der ``verborgen`` als Person galt. Rueckgabe:
    (Karte mit Wahl?, was hinausgeht)."""
    A._ERKANNT.clear()
    HELFER.saetze = saetze or {"Glucose": treffer, "Kurz": treffer}
    k = Kanal(ausblenden=True)
    a = dict(args or FACH)
    ex = dict(a)

    async def tun():
        with Gespraech(kanal=k.k, oberflaeche=kanal, **kw) as lf:
            for w in verborgen:
                lf.tresor.platzhalter(w, "PERSON")
            m = wirkung.auftrag_cv.set(wirkung.Auftrag("probe", True))
            try:
                return await wirkung.freigabe(werkzeug, a, wirkung.AUSSEN, ex)
            finally:
                wirkung.auftrag_cv.reset(m)
    r = lauf(tun())
    if r is not None:
        abbruch(f"Mail nicht freigegeben: {r}")
    return bool(k.karten) and "datenschutz" in k.karten[0], ex[feld]


skill(gliner=True)
wahl, t_ = fach()
check(not wahl and t_ == FACH["text"], "nur Fachwoerter aus der Analyse in der Mail: keine Frage", (wahl, t_))
wahl, t_ = fach(treffer=4)
check(wahl and "Glucose" not in t_, "besteht das Wort die Gegenpruefung, bleibt es ein Name", (wahl, t_))
wahl, t_ = fach(args={**FACH, "text": "Glucose falsch, laut Klein und Anna Schulz"})
check(wahl and "Glucose" in t_ and "Klein" not in t_ and "Schulz" not in t_,
      "echte Namen daneben: Frage bleibt, das Fachwort wird nicht ersetzt", (wahl, t_))
wahl, t_ = fach(("Frau Kurz", "Kurz"), 0, {**FACH, "text": "Kurz ruft an"})
check(wahl and "Kurz" not in t_, "Teil eines mehrteiligen Namens: ohne Gegenpruefung ein Name", (wahl, t_))

# Zweite Meldung am selben Tag: mehrteilige Fehlgriffe und solche in der Mail SELBST.
ORTE = "K23/K16 Neudorf, Altstadt"


def text(t):
    return {**FACH, "text": t}


wahl, t_ = fach(("Dora Klein", ORTE), args=text(f"Betrifft {ORTE}."), saetze={ORTE: 2})
check(not wahl and ORTE in t_, "gemerkte Ortsliste besteht nicht: keine Frage", (wahl, t_))
wahl, t_ = fach(("Dora Klein", ORTE), args=text("Betrifft nur Neudorf."), saetze={ORTE: 2})
check(not wahl and "Neudorf" in t_, "auch ihre Teile gelten dann nicht als Name", (wahl, t_))
wahl, t_ = fach(("Dora Klein", ORTE), args=text(f"Betrifft {ORTE}."), saetze={ORTE: 3})
check(wahl and "Neudorf" not in t_, "mehrteilig ab drei Treffern: bleibt ein Name", (wahl, t_))
HELFER.fehlgriffe = ("Stornierte Fall-ID", "Becher", "Anna Becher")
_FALL = text("Die Stornierte Fall-ID fehlt.")
wahl, t_ = fach(args=_FALL, saetze={"Stornierte Fall-ID": 1})
check(not wahl and "Stornierte Fall-ID" in t_, "Fehlgriff in der Mail selbst: keine Frage, Presidio zaehlt im Pruefsatz nicht",
      (wahl, t_))
wahl, t_ = fach(args=_FALL, saetze={"Stornierte Fall-ID": 3})
check(wahl and "Stornierte" not in t_, "besteht er: Frage bleibt", (wahl, t_))
_satz = AUS.PRUEFSAETZE[0].format("Stornierte Fall-ID")
wahl, t_ = fach(args=_FALL, saetze={"Stornierte Fall-ID": 0})
check(not wahl and lauf(A.erkennen([_satz], dict(A.einstellungen(), kategorien=["person"]), A.Tresor()))[A._schluessel(_satz)],
      "das Ergebnis eines Pruefsatzes gilt nicht fuer die gewoehnliche Erkennung")
_B = text("Laut Becher ist alles gut.")
wahl, t_ = fach(args=_B, saetze={"Becher": 1})
check(not wahl and "Becher" in t_, "einzelnes Wort aus der Mail mit einem Treffer: kein Name", (wahl, t_))
wahl, t_ = fach(args=_B, saetze={"Becher": 2})
check(wahl and "Becher" not in t_, "einzelnes Wort aus der Mail ab zwei Treffern: Name", (wahl, t_))
wahl, t_ = fach(args=text("Bitte an Frau Becher geben."), saetze={"Becher": 0})
check(wahl and "Becher" not in t_, "Anrede davor: bleibt ein Name", (wahl, t_))
wahl, t_ = fach(args=text("Laut Anna Becher ist alles gut."), saetze={"Anna Becher": 0, "Becher": 0})
check(wahl and "Becher" not in t_, "bekannter Vorname: bleibt ein Name", (wahl, t_))
_J = {"key": "PRJA-1", "body": "Die Stornierte Fall-ID fehlt."}
wahl, t_ = fach(args=_J, saetze={"Stornierte Fall-ID": 1}, werkzeug="jira_add_comment", feld="body")
check(not wahl and t_ == _J["body"], "Jira: dieselbe Regel", (wahl, t_))
wahl, t_ = fach(args={**_J, "body": "Stornierte Fall-ID, laut Anna Schulz"}, saetze={"Stornierte Fall-ID": 1},
                werkzeug="jira_add_comment", feld="body")
check(wahl and "Schulz" not in t_ and "Stornierte Fall-ID" in t_, "Jira: echter Name wird ersetzt, der Fehlgriff nicht",
      (wahl, t_))
A._ERKANNT.clear()
HELFER.saetze = {"Stornierte Fall-ID": 1, "Becher": 0}
_g = [["Stornierte Fall-ID fehlt"]]
e = lauf(EX.verlauf_schuetzen(_g, [""], "", "test", True))
check(e["modus"] == "frage" and not e["arten"], "Chat-PDF: dieselbe Regel", e)
e = lauf(EX.verlauf_schuetzen([["Becher"], ["Laut Becher gut"]], ["Name", ""], "", "test", True))
check(e["gruppen"] and "Becher" not in str(e["gruppen"]), "Spaltenkopf Name belegt den Namen", e)
skill(gliner=True, pflicht=True)
A._ERKANNT.clear()
e = lauf(EX.verlauf_schuetzen(_g, [""], "", "test", True))
check(e["arten"], "Chat-PDF, vorgeschrieben: im Zweifel ersetzt", e)
skill(gliner=True)
A._ERKANNT.clear()
k = Kanal()
(h, inhalt), = liefern(inhalt=b"Stornierte Fall-ID fehlt", kanal=k.k)
check(h.freigegeben and b"Stornierte" in inhalt and not k.karten, "erzeugte Datei: Fehlgriff darin, keine Frage",
      (inhalt, k.karten))
HELFER.fehlgriffe = ()
HELFER.gliner_fehler = RuntimeError("weg")
wahl, t_ = fach()
check(wahl and "Glucose" not in t_, "Zusatzstufe faellt aus: nichts wird vergessen", (wahl, t_))
HELFER.gliner_fehler = None
skill()
wahl, t_ = fach()
check(wahl and "Glucose" not in t_, "ohne Zusatzstufe: keine Gegenpruefung", (wahl, t_))
skill(gliner=True, pflicht=True)
_w, t_ = fach()
check("Glucose" not in t_, "vorgeschrieben: im Zweifel weiter ersetzt", t_)
skill(gliner=True)
_w, t_ = fach(kanal=False)
check("Glucose" not in t_, "ohne Oberflaeche: im Zweifel weiter ersetzt", t_)
A._ERKANNT.clear()
HELFER.saetze = {}
k = Kanal()
(h, inhalt), = liefern(inhalt=b"Glucose fehlt im Befund", kanal=k.k, verborgen="Glucose")
check(h.freigegeben and b"Glucose" in inhalt and not k.karten, "erzeugte Datei: dieselbe Regel", (inhalt, k.karten))
_t = AUS.AusgangsTresor(behalten=lambda *_a: False)
_t.vormerken("K24 Muster", "PERSON")
check(not _t._bekannte("K24 hier") and _t._bekannte("Muster hier"), "Ausgang: Kuerzel in einem Namen zaehlt nicht allein")
_t.vormerken("Ofen", "PERSON")
_t.vergessen({"Ofen"})
_weg = not _t._bekannte("Ofen hier")
_t.platzhalter("Ofen", "PERSON")
check(_weg and _t._bekannte("Ofen hier"), "vergessen, dann in der Mail selbst erkannt: gilt wieder ueberall")
_zu_viele = {f"Wort{chr(97 + i)}" for i in range(AUS.PRUEF_WOERTER + 3)}


async def _deckel():
    with Gespraech():
        t = AUS.AusgangsTresor(behalten=lambda *_a: False)
        for w in _zu_viele:
            t.vormerken(w, "PERSON")
        t.gemerkt = set(_zu_viele)
        await AUS.fehlgriffe_vergessen(t, {" ".join(_zu_viele): []})
        return len(t._bekannte(" ".join(_zu_viele)))
check(lauf(_deckel()) == 3, "Obergrenze der Gegenpruefung: der Rest bleibt Name")
A._ERKANNT.clear()
skill()

import skills.email.main as SM  # noqa: E402


def entwurf(verborgen):
    k, alt = Kanal(ausblenden=True), SM._wer
    SM._wer = lambda: "max.muster"

    async def tun():
        with Gespraech(kanal=k.k) as lf:
            if verborgen:
                lf.tresor.platzhalter(verborgen, "PERSON")
            return await SM._entwurf_anonym({"an": "kunde@beispiel.de"}, {"betreff": "x", "text": "Anna Schulz"}, [])
    try:
        return lauf(tun())[0]["text"], len(k.karten)
    finally:
        SM._wer = alt


check(entwurf("Dora Klein") == ("«PERSON_1»", 1), "Entwurf, etwas anonymisiert: Frage", entwurf("Dora Klein"))
check(entwurf("") == ("Anna Schulz", 0), "Entwurf, nichts anonymisiert: keine Frage", entwurf(""))


# Destillat: der Lauf meldet, ob aus der Quelle etwas verborgen wurde, der Weg nach
# Confluence fragt nur dann. Beide Endpunkte aus main.py ausgefuehrt.
def endpunkt(name, rumpf, **welt):
    baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
    fn = next((n for n in baum.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name), None)
    if fn is None:
        print(f"ABBRUCH: {name} fehlt in main.py"); sys.exit(2)
    fn.decorator_list = []

    class Antwort:
        def __init__(self, inhalt, status_code=200):
            self.inhalt, self.status = inhalt, status_code

    class Anfrage:
        async def json(self):
            return rumpf

    async def rumpf_lesen(_r, *_a):
        return rumpf
    raum = {"Request": object, "Depends": lambda *_a: None, "require_auth": None, "JSONResponse": Antwort,
            "_destillat_erlaubt": lambda _u: True, "_skill_active": lambda _s: True,
            "_json_objekt": rumpf_lesen, "asyncio": asyncio, **welt}
    exec(compile(ast.Module([fn], []), name, "exec"), raum)  # noqa: S102
    return lauf(raum[name](Anfrage(), "max.muster"))


from backend import wissen_destillat as WD  # noqa: E402


def destillat(quelle, verbirgt, luecke=False):
    alt = WD.destilliere, WD.drossel_pruefen

    async def attrappe(*_a):
        lf = A.aktueller()
        if lf is not None and verbirgt:
            lf.sensibel = True
            lf.tresor.platzhalter(verbirgt, "PERSON")
        if lf is not None and luecke:
            lf.tresor.luecken.add("namen")
        return {"markdown": "# x"}
    WD.destilliere, WD.drossel_pruefen = attrappe, lambda _u: None
    try:
        return endpunkt("wissen_destillat_lauf", {"text": quelle}).inhalt.get("verborgen")
    finally:
        WD.destilliere, WD.drossel_pruefen = alt


check(destillat("Anna Schulz rief an", "Anna Schulz") is True, "Destillat: Name aus der Quelle verborgen")
check(destillat("Papierstau", "") is False, "Destillat: nichts verborgen")
check(destillat("Papierstau", "Glaube") is False, "Destillat: Fehlgriff im Prompt zaehlt nicht")
check(destillat("Papierstau", "", luecke=True) is True, "Destillat: ausgefallene Erkennung zaehlt nicht als nichts")
CFA = types.ModuleType("backend.confluence_accounts")
CFA.aufloesen = lambda _u: {"client": type("C", (), {"configured": False})(), "quelle": "x"}
import backend as _bk  # noqa: E402
sys.modules["backend.confluence_accounts"] = CFA
_bk.confluence_accounts = CFA


def nach_confluence(**mehr):
    return endpunkt("wissen_destillat_confluence", {
        "markdown": "Anna Schulz rief an", "space": "S", "titel": "T", **mehr}).status


check(nach_confluence() == 409 and nach_confluence(verborgen=None) == 409, "Confluence: unbekannt = Frage wie bisher")
check(nach_confluence(verborgen=False) != 409, "Confluence, nichts anonymisiert: keine Frage", nach_confluence(verborgen=False))


async def absturz():
    alt = EX._nach_format

    async def kaputt(*_a, **_k):
        raise ValueError("defekt")
    EX._nach_format = kaputt
    try:
        with Gespraech():
            return await EX.schuetzen("x.txt", b"Anna Schulz")
    finally:
        EX._nach_format = alt
check(lauf(absturz()).status == "unpruefbar", "Absturz der Pruefung gilt als unpruefbar, nie als sauber")


async def anh():
    with Gespraech():
        gut = await EX.anhaenge_schuetzen([("a.txt", b"Anna Schulz rief an"), ("b.txt", b"nichts")])
        try:
            await EX.anhaenge_schuetzen([("c.mp3", b"ID3\x00" + bytes(range(256)))])
            return gut, ""
        except A.AnonymFehler as f:
            return gut, str(f)
gut, fehler = lauf(anh())
check(b"Schulz" not in gut[0][1] and gut[1] == ("b.txt", b"nichts"), "Anhang ersetzt, sauberer unveraendert", gut)
check("c.mp3" in fehler, "unpruefbarer Anhang: Mail geht nicht hinaus", fehler)

print("[7] Chat als PDF")
GR = [["Rueckruf an ", "Anna", " Schulz", " morgen"], ["Bernd Vogt fragt"], ["Wirth"], ["Titel zu Anna Schulz"]]
KO = ["", "", "Ansprechpartner", ""]


def pdf(anonym, **k):
    return lauf(EX.verlauf_schuetzen(GR, KO, "Schreib an Bernd Vogt", "test", anonym, **k))
skill()
e = pdf(True)
flach = str(e.get("gruppen"))
check(e["modus"] == "frage" and "Schulz" not in flach and "Anna" not in flach and "Wirth" not in flach,
      "Schalter an: Frage, Namen ueber Textstuecke, Spaltenkopf und Titel ersetzt", e)
check([len(g) for g in e["gruppen"]] == [len(g) for g in GR] and e["gruppen"][0][3] == " morgen",
      "Aufteilung der Stuecke bleibt", e)
check(e["gruppen"][1] == ["Bernd Vogt fragt"], "selbst Getipptes bleibt", e)
check(pdf(False) == {"modus": "aus"}, "Schalter aus: nichts zu tun")
check(pdf(True, verborgen=False) == {"modus": "aus"}, "Chat-PDF, nichts anonymisiert: keine Frage")
skill(pflicht=True)
check(pdf(True, verborgen=False)["modus"] == "immer", "Chat-PDF, vorgeschrieben: ersetzt trotzdem")
check(pdf(False)["modus"] == "immer", "vorgeschrieben schlaegt den Schalter")
skill(enabled=False)
check(pdf(True) == {"modus": "aus"}, "Skill aus")
skill()
HELFER.fehler = RuntimeError("weg")
try:
    lauf(EX.verlauf_schuetzen([["Neuer Text ueber Carla Wirth"]], [""], "", "test", True))
    check(False, "ohne Namenserkennung: Fehler")
except A.AnonymFehler:
    check(True, "ohne Namenserkennung: Fehler")
HELFER.fehler = None

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
