#!/usr/bin/env python3
"""Waechter: Vorschau und Sichtpruefung erzeugter Praesentationen
(backend/folien_vorschau.py, Einbau in agent._deliver_docs).

Zusagen:
  1. Ueberlauf, Ueberdeckung und leere Folien werden GEMESSEN – und eine
     ordentliche Folie nie beanstandet.
  2. Die Vorschau entsteht nach dem Chip, aus der ausgelieferten Fassung, mit
     Eigentuemer; im Werkzeugschritt geht der Befund an das Modell, sonst an den
     Benutzer; ein fehlgeschlagenes Rendern haelt nichts auf.
  4. Masse mit Nachkommastellen werden gerundet, eine beschaedigte Datei und eine
     ohne Hausvorlage werden gemeldet (Vorfall ECHT 2026-12-23).
  3. LibreOffice sieht nur seine eine Datei: kein Netz, keine Dateien des Dienstes.

Abschnitt 3 braucht soffice, poppler und bwrap. Fehlen sie, laeuft der Rest und
die Zeile "NICHT GEMESSEN" sagt es. Exit 2 = konnte nicht laufen.
"""

import ast
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.dont_write_bytecode = True

_ok = _fail = 0


def pruefe(bedingung, text, detail=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print(f"  ✓ {text}")
    else:
        _fail += 1
        print(f"  ✗ {text}" + (f" – {str(detail)[:300]}" if detail != "" else ""))


try:
    from pptx import Presentation
    from pptx.util import Emu, Pt
    from PIL import Image
    import test_doc_delivery as TD
except ImportError as e:
    print(f"ABBRUCH: {e} – im venv ausfuehren")
    sys.exit(2)
from backend import folien_vorschau as FV  # noqa: E402
from backend import sensibel as SENS  # noqa: E402

_ablage = tempfile.TemporaryDirectory(prefix="jvtest_")
TMP = Path(_ablage.name)
# Eigener Ablageort: im gemeinsamen /tmp saehe die Pruefung auf liegen gebliebene
# Arbeitsordner die eines parallelen Laufs (Gegenprobe 2026-12-23: fast jede Probe
# "biss" dadurch zum Schein mit).
tempfile.tempdir = str(TMP)
LANG = "Die Einfuehrung des neuen Systems reduziert den manuellen Aufwand in der Sachbearbeitung deutlich. "


def deck(name, *bauer, haus=True):
    prs = Presentation()
    for b in bauer:
        b(prs)
    if haus:                               # eigenes Design statt des python-pptx-Standards
        for r in prs.slide_master.part.rels.values():
            if r.reltype.endswith("/theme"):
                r.target_part._blob += b"\n"
    prs.save(str(TMP / name))
    return TMP / name


def folie(prs, titel, text="", layout=1):
    s = prs.slides.add_slide(prs.slide_layouts[layout])
    s.shapes.title.text = titel
    if text:
        s.placeholders[1].text = text
    return s


print("\n=== 1. Messen (kuenstliche Seiten, 720 x 540 pt) ===")


def seite(*woerter):
    return ('<page width="720.0" height="540.0">\n' + "\n".join(
        f'<word xMin="{x}" yMin="{y}" xMax="{x + b}" yMax="{y + h}">{t}</word>'
        for x, y, b, h, t in woerter) + "\n</page>\n")


GUT = [(60, 60, 80, 30, "Titel"), (60, 150, 80, 20, "Text")]
eins = deck("eins.pptx", lambda p: folie(p, "Titel", "Text"))
pruefe(FV.pruefen(eins, seite(*GUT)) == [], "eine ordentliche Folie bleibt unbeanstandet")
r = FV.pruefen(eins, seite(*GUT, (680, 560, 40, 20, "raus")))
pruefe(r == ["Folie 1: Text läuft aus der Folie."], "Text unterhalb der Folie", r)
ragt = deck("ragt.pptx", lambda p: folie(p, "Titel", "Text").shapes.add_textbox(Pt(60), Pt(500), Pt(200), Pt(90)))
r = FV.pruefen(ragt, seite(*GUT, (80, 535, 40, 20, "raus")))
pruefe(r == ["Folie 1: Text läuft aus der Folie."], "…auch wenn das Textfeld selbst ueber den Rand reicht", r)
r = FV.pruefen(eins, seite(*GUT, (700, 200, 60, 20, "raus")))
pruefe(r == ["Folie 1: Text läuft aus der Folie."], "Text rechts ausserhalb", r)
r = FV.pruefen(eins, seite(*GUT, (5, 515, 20, 15, "unten")))
pruefe(r == ["Folie 1: Text läuft aus der Folie."], "Text im Fussbereich, der zu keinem Feld gehoert", r)
r = FV.pruefen(eins, seite(*GUT, (300, 512, 60, 15, "Text")))
pruefe(r == ["Folie 1: Text läuft aus der Folie."],
       "…auch an der Stelle eines Fusszeilenfelds, das nur der Master hat", r)
fuss = deck("fuss.pptx", lambda p: setattr(folie(p, "Titel", "Text").shapes.add_textbox(
    Pt(290), Pt(500), Pt(150), Pt(30)).text_frame, "text", "Fusszeile"))
r = FV.pruefen(fuss, seite(*GUT, (300, 512, 60, 15, "Fusszeile")))
pruefe(r == [], "…eine Fusszeile der Folie dagegen nicht", r)
weit = deck("weit.pptx", lambda p: folie(p, "Titel", LANG))
r = FV.pruefen(weit, seite(*GUT))
pruefe(r == ["Folie 1: Text läuft aus der Folie."], "Text, der gar nicht mehr auf der Seite steht", r)
r = FV.pruefen(weit, seite(*[(60, 60 + 25 * i, 80, 18, w) for i, w in enumerate(("Titel " + LANG).split())]))
pruefe(r == [], "…vollstaendiger Text ist keiner", r)
r = FV.pruefen(eins, seite(*GUT, (5, 300, 25, 20, "frei")))
pruefe(r == [], "Text, der nur in freie Flaeche ragt, ist kein Fehler", r)
r = FV.pruefen(eins, seite(*GUT, *[(60 + 90 * i, 252, 80, 20, f"o{i}") for i in range(3)],
                           *[(60 + 90 * i, 255, 80, 20, f"u{i}") for i in range(3)]))
pruefe(r == ["Folie 1: Texte überdecken sich."], "uebereinander liegende Texte", r)
r = FV.pruefen(eins, seite(*GUT, *[(60 + 90 * i, 252, 80, 20, f"o{i}") for i in range(3)],
                           *[(60 + 90 * i, 268, 80, 20, f"u{i}") for i in range(3)]))
pruefe(r == [], "…enge Zeilen nicht", r)

leer = deck("leer.pptx", lambda p: folie(p, "Start", layout=0), lambda p: folie(p, "Leer"),
            lambda p: folie(p, "Kapitel", layout=2), lambda p: folie(p, "Bild").shapes.add_shape(1, 0, 0, 9, 9))
r = FV.pruefen(leer, seite(GUT[0]) * 4)
pruefe(r == ["Folie 2: außer dem Titel steht nichts darauf."],
       "leer ist nur die Inhaltsfolie – nicht Titel, Kapitel oder Grafik", r)


def ausgeblendet(p):
    folie(p, "Weg")._element.set("show", "0")


versteckt = deck("versteckt.pptx", ausgeblendet, lambda p: folie(p, "Leer"))
r = FV.pruefen(versteckt, seite(GUT[0]))
pruefe(r == ["Folie 2: außer dem Titel steht nichts darauf."], "ausgeblendete Folien verschieben die Nummer nicht", r)
halb = deck("halb.pptx", lambda p: folie(p, "Leer"), lambda p: folie(p, "Gut", "Text"))
pruefe(FV.pruefen(halb, seite(*GUT)) == [], "passt die Seitenzahl nicht, wird nichts behauptet")

print("\n=== 2. Auslieferung ===")
CAP = "a" * 32 + "__deck.pptx"
gerufen = []


def ausliefern(name=CAP, ergebnis=("b" * 32 + "__deck_Vorschau.png", []), kopie="", befunde=None, ws=None):
    """Ein Durchgang der ECHTEN _deliver_docs; nur das Rendern ist gestellt."""
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        docs = Path(d) / "data" / "documents"
        docs.mkdir(parents=True)
        (docs / name).write_bytes(b"x")
        dok, stub = TD.DokStub(), TD.AgentStub(["pptx", "docx", "png"])
        stub._FOLIEN_NACHBESSERN = 1
        liefern, _ = TD.baue(Path(d), dok)
        TD._AnonExportStub.kopie = kopie
        gerufen.clear()
        echt = FV.erzeugen

        def attrappe(pptx, zielordner):
            gerufen.append((Path(pptx).name, len(stub.gesendet)))
            return ergebnis

        FV.erzeugen = attrappe
        try:
            asyncio.run(liefern(stub, ws, f"/api/documents/{name}", set(), "max.muster",
                                befunde=befunde))
        finally:
            FV.erzeugen = echt
            TD._AnonExportStub.kopie = ""
        return stub, dok


stub, dok = ausliefern()
if not any("herunterladen" in m for m in stub.gesendet):
    print(f"ABBRUCH: kein Chip – der Aufbau traegt nicht: {stub.gesendet}")
    sys.exit(2)
bild = "b" * 32 + "__deck_Vorschau.png"
pruefe(gerufen == [(CAP, 1)], "gerendert wird NACH dem Chip", gerufen)
pruefe(any(m.startswith("![Vorschau: ") and bild in m for m in stub.gesendet), "das Bild steht im Chat", stub.gesendet)
pruefe((bild, "max.muster") in dok.eintraege, "die Vorschau gehoert dem Benutzer des Laufs", dok.eintraege)
pruefe(not any("herunterladen" in m and bild in m for m in stub.gesendet), "…und ist kein zweiter Download")
kopie = "c" * 32 + "__deck.pptx"
ausliefern(kopie=kopie)
pruefe([g[0] for g in gerufen] == [kopie], "gezeigt wird die ANONYMISIERTE Fassung", gerufen)

with SENS.scope(True):
    ausliefern()
    gemerkt = set((SENS._lauf() or {}).get("ergebnisse", ()))
pruefe({CAP, bild} <= gemerkt, "im sensiblen Lauf verfaellt die Vorschau mit der Datei", gemerkt)

befunde: list = []
stub, _ = ausliefern(ergebnis=(bild, ["Folie 3: Text läuft aus der Folie."]), befunde=befunde)
pruefe(len(befunde) == 1 and "Folie 3" in befunde[0] and "nachbessern" in befunde[0]
       and not stub.dauerhaft, "im Werkzeugschritt geht der Befund an das Modell", (befunde, stub.dauerhaft))


def folge(*schritte, behalten=False):
    """Mehrere Werkzeugschritte EINES Laufs, die dieselbe Datei im Lauf-/tmp nennen.

    Je Schritt ``(Inhalt oder None = unveraendert, Befund)``. Liefert die
    ausgelieferten Inhalte, die Befunde ans Modell und die Meldungen am Ende."""
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        arbeit = Path(d) / "arbeit"
        arbeit.mkdir()
        docs = Path(d) / "data" / "documents"
        stub = TD.AgentStub(["pptx"])
        umg = {}
        exec(TD.hole("_folien_offen_melden"), umg)
        exec(TD.hole("_fassungen_nachliefern"), umg)
        konst = [k.value.value for k in ast.walk(ast.parse(TD.QUELLE)) if isinstance(k, ast.Assign)
                 and getattr(k.targets[0], "id", "") == "_FOLIEN_NACHBESSERN"]
        stub._FOLIEN_NACHBESSERN = konst[0] if konst else 0
        liefern, _ = TD.baue(Path(d), TD.DokStub(), TD.LaufTmpStub(arbeit=arbeit))
        fertig, ans_modell, inhalte = set(), [], []
        echt_erzeugen, echt_unlink = FV.erzeugen, Path.unlink
        if behalten:                       # Sandbox-Datei: der Dienst darf sie nicht entfernen
            def nicht(self, *a, **k):
                raise PermissionError(13, "gehoert dem Sandbox-Benutzer")
            Path.unlink = nicht
        try:
            for nr, (inhalt, fehler) in enumerate(schritte):
                if inhalt is not None:
                    (arbeit / "x.pptx").write_text(inhalt)
                    # Im Betrieb liegen Sekunden dazwischen; hier fielen zwei gleich
                    # grosse Fassungen in denselben Takt der Dateisystemuhr.
                    os.utime(arbeit / "x.pptx", (1_800_000_000 + nr,) * 2)

                def attrappe(pptx, zielordner):
                    inhalte.append(Path(pptx).read_text())
                    return f"{nr:032x}__x_Vorschau.png", list(fehler)

                FV.erzeugen = attrappe
                asyncio.run(liefern(stub, None, "gespeichert: /tmp/x.pptx", fertig, "max.muster",
                                    aus_werkzeug=True, befunde=ans_modell))
            stub._deliver_docs = types.MethodType(liefern, stub)
            asyncio.run(umg["_fassungen_nachliefern"](stub, None, fertig, "max.muster"))
        finally:
            FV.erzeugen, Path.unlink = echt_erzeugen, echt_unlink
        asyncio.run(umg["_folien_offen_melden"](stub, None, fertig))
        return inhalte, ans_modell, stub.dauerhaft


VOLL = ["Folie 3: Text läuft aus der Folie."]
i, m, offen = folge(("alt", VOLL), ("neu", []))
pruefe(i == ["alt", "neu"], "nach einem Befund wird die unter DEMSELBEN Pfad korrigierte Fassung ausgeliefert", i)
pruefe(len(m) == 1 and not offen, "…und danach ist nichts mehr offen", (m, offen))
i, m, offen = folge(("alt", VOLL), (None, VOLL), (None, VOLL), behalten=True)
pruefe(i == ["alt"], "eine unveraenderte Datei wird nicht noch einmal ausgeliefert", i)
pruefe(len(offen) == 1 and "Folie 3" in offen[0], "ignoriert das Modell den Befund, liest ihn der Benutzer – dauerhaft", offen)
i, m, offen = folge(("alt", []), ("mittel", VOLL), ("neu", VOLL))
pruefe(i == ["alt", "neu"], "ohne Befund kommt nur die letzte Fassung nach, am Laufende", i)
pruefe(not m and len(offen) == 1, "…auch sie wird geprueft, ihr Befund steht im Chat", (m, offen))
i, m, offen = folge(*[(f"v{n}", VOLL) for n in range(5)])
pruefe(len(m) == 2, "zum Nachbessern wird hoechstens zweimal aufgefordert", m)
pruefe(i == ["v0", "v1", "v2", "v4"] and len(offen) == 1, "…danach kommt nur noch die letzte Fassung, der Rest steht im Chat", (i, offen))
stub, _ = ausliefern(ergebnis=("", []))
pruefe(len(stub.gesendet) == 1, "ohne Vorschau bleibt der Chip, ohne Fehlermeldung", stub.gesendet)
ausliefern(name="a" * 32 + "__text.docx")
pruefe(gerufen == [], "andere Dateitypen werden nicht gerendert")
ausliefern(ws=types.SimpleNamespace(ohne_vorschau=True))
pruefe(gerufen == [], "Short Tracks bekommen keine zusaetzliche Bilddatei")
baum = ast.parse((ROOT / "backend" / "short_tracks_runner.py").read_text(encoding="utf-8"))
sammler = [k for k in baum.body if isinstance(k, ast.ClassDef) and k.name == "_Sammler"]
pruefe(any(isinstance(z, ast.Assign) and getattr(z.targets[0], "id", "") == "ohne_vorschau"
           and getattr(z.value, "value", None) is True for k in sammler for z in k.body),
       "…ihr Sammler meldet sich dafuer ab")

agent = ast.parse((ROOT / "backend" / "agent.py").read_text(encoding="utf-8"))
lauf = [f for f in ast.walk(agent) if isinstance(f, ast.AsyncFunctionDef)
        and any(getattr(getattr(k, "func", None), "attr", "") == "_folien_offen_melden" for k in ast.walk(f))]
aufrufe = [k for f in lauf[:1] for k in ast.walk(f) if isinstance(k, ast.Call)
           and getattr(k.func, "attr", "") in ("_deliver_docs", "_fassungen_nachliefern")]
mit = [k for k in aufrufe if {"aus_werkzeug", "befunde"} <= {s.arg for s in k.keywords}]
melden = [k.lineno for k in ast.walk(agent) if isinstance(k, ast.Call)
          and getattr(k.func, "attr", "") == "_folien_offen_melden"]
pruefe(len(melden) == 1 and len(aufrufe) >= 3 and all(k.lineno < melden[0] for k in aufrufe), "offene Befunde meldet der Lauf nach der letzten Auslieferung")
an_modell = [k for k in ast.walk(agent) if isinstance(k, ast.If) and getattr(k.test, "id", "") == "_befunde"
             and any(isinstance(z, ast.AugAssign) and z.target.id == "result_str" for z in k.body)]
antwort = [k.lineno for k in ast.walk(agent) if isinstance(k, ast.Call)
           and getattr(k.func, "attr", "") == "from_function_response"]
pruefe(len(mit) == 1 and len(an_modell) == 1 and mit[0].lineno < an_modell[0].lineno
       and any(0 < z - an_modell[0].lineno < 40 for z in antwort),
       "die Agentenschleife haengt den Befund an das Ergebnis, BEVOR es ans Modell geht")

print("\n=== 2b. Datei: Masse, Schaden, Hausvorlage ===")


def krumm(p):
    """Wie das Skript des Vorfalls: ``Inches(1) / 2`` als Lage eines Verbinders."""
    s = folie(p, "Ablauf 1.5", 'Fassung ="2.5" bleibt')
    v = s.shapes.add_connector(1, 0, 0, 914400, 0)
    xfrm = v._element.spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}xfrm")
    xfrm[0].set("x", "3579876.0")
    xfrm[1].set("cx", "457200.5")


schief = deck("schief.pptx", krumm)
pruefe(FV.datei_fehler(schief) == [FV.BESCHAEDIGT], "Kommazahl als Mass: die Datei gilt als beschaedigt", FV.datei_fehler(schief))
pruefe(FV.richten(schief) is True and FV.datei_fehler(schief) == [], "…nach dem Richten ist sie heil", FV.datei_fehler(schief))
f1 = Presentation(str(schief)).slides[0]
verb = [s for s in f1.shapes if not s.is_placeholder]
pruefe(len(verb) == 1 and verb[0].left == 3579876 and verb[0].width == 457200, "…Lage und Groesse bleiben, nur gerundet",
       [(s.left, s.width) for s in verb])
pruefe(f1.shapes.title.text == "Ablauf 1.5" and f1.placeholders[1].text == 'Fassung ="2.5" bleibt',
       "…Text mit Kommazahlen bleibt unberuehrt")
vorher = eins.read_bytes()
pruefe(FV.richten(eins) is False and eins.read_bytes() == vorher, "eine heile Datei wird nicht angefasst")
pruefe(not list(TMP.glob("*.neu")), "keine Hilfsdatei bleibt liegen")
kaputt = TMP / "kaputt.pptx"
kaputt.write_text("keine Praesentation")
pruefe(FV.richten(kaputt) is False and FV.datei_fehler(kaputt) == [FV.BESCHAEDIGT], "unlesbare Datei: gemeldet, kein Absturz")
nackt = deck("nackt.pptx", lambda p: folie(p, "Titel", "Text"), haus=False)
pruefe(FV.datei_fehler(nackt) == [FV.OHNE_VORLAGE], "Presentation() ohne Vorlage wird erkannt", FV.datei_fehler(nackt))
pruefe(FV.datei_fehler(eins) == [], "…ein anderes Design nicht", FV.datei_fehler(eins))
import zipfile  # noqa: E402
muster = TMP / "muster.pptx"
with zipfile.ZipFile(eins) as q, zipfile.ZipFile(muster, "w") as z:
    for n in q.namelist():
        z.writestr(n, q.read(n).replace(b"presentation.main+xml", b"template.main+xml"))
pruefe(FV.datei_fehler(muster) == [], "eine Vorlagendatei ist nicht beschaedigt", FV.datei_fehler(muster))
echt_rendern, FV._rendern = FV._rendern, lambda ordner: False
try:
    r = FV.erzeugen(kaputt, TMP)
finally:
    FV._rendern = echt_rendern
pruefe(r == ("", [FV.BESCHAEDIGT]), "der Schaden wird auch gemeldet, wenn es kein Bild gibt", r)


def geliefert():
    """Eine Datei mit krummen Massen durch die ECHTE Auslieferung."""
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        arbeit, stub, ans_modell, seen = Path(d) / "arbeit", TD.AgentStub(["pptx"]), [], []
        arbeit.mkdir()
        shutil.copy(deck("roh.pptx", krumm, haus=False), arbeit / "x.pptx")
        stub._FOLIEN_NACHBESSERN = 2
        lt = TD.LaufTmpStub(arbeit=arbeit)
        lt.VORLAGEN_PFAD = "/haus/vorlagen"
        liefern, _ = TD.baue(Path(d), TD.DokStub(), lt)
        echt = FV.erzeugen

        def attrappe(pptx, ziel):
            seen.append(FV.datei_fehler(pptx))
            return "", seen[-1]
        FV.erzeugen = attrappe
        try:
            asyncio.run(liefern(stub, None, "gespeichert: /tmp/x.pptx", set(), "max.muster",
                                aus_werkzeug=True, befunde=ans_modell))
        finally:
            FV.erzeugen = echt
        return seen, ans_modell


seen, m = geliefert()
pruefe(seen == [[FV.OHNE_VORLAGE]], "die Auslieferung richtet die Datei, bevor sie hinausgeht", seen)
pruefe(len(m) == 1 and 'Presentation("/haus/vorlagen/standard.pptx")' in m[0],
       "fehlt die Hausvorlage, bekommt das Modell ihren Pfad genannt", m)

print("\n=== 3. Echt gerendert, eingesperrt ===")
fehlt = [w for w in ("soffice", "pdftoppm", "pdftotext", "bwrap") if not shutil.which(w)]
if not fehlt and subprocess.run(FV.aufruf(str(TMP))[:-1] + ["true"], capture_output=True).returncode:
    fehlt = ["bwrap (startet hier nicht)"]
if fehlt:
    print(f"  NICHT GEMESSEN: Rendern und Einsperrung – es fehlt {', '.join(fehlt)}")
else:
    aus = TMP / "aus"
    aus.mkdir()
    voll = deck("voll.pptx", lambda p: folie(p, "Gut", "Kurz"),
                lambda p: folie(p, "Voll", "\n".join([LANG] * 9)), lambda p: folie(p, "Leer"))
    name, fehler = FV.erzeugen(voll, aus)
    pruefe(bool(name) and (aus / name).exists() and name.endswith("__voll_Vorschau.png"), "es entsteht ein Bild", name)
    if name:
        with Image.open(aus / name) as im:
            pruefe(im.width == 2 * FV.KACHEL_B + 3 * FV.RAND, "drei Folien in zwei Spalten", im.size)
    pruefe([f.split(":")[0] for f in fehler] == ["Folie 2", "Folie 3"],
           "Ueberlauf und leere Folie erkannt, die gute nicht", fehler)
    # Je Zeilenzahl endet der Text woanders; bei manchen lag KEIN Wort mehr am Rand.
    viele = deck("viele.pptx", *[lambda p, n=n: folie(p, "Voll", "\n".join([LANG] * n)) for n in range(4, 14)])
    _, fehler = FV.erzeugen(viele, aus)
    pruefe(fehler == [f"Folie {', '.join(str(n) for n in range(1, 11))}: Text läuft aus der Folie."],
           "Ueberlauf bei jeder Textmenge erkannt, in EINER Zeile", fehler)
    pruefe(not list(Path(tempfile.gettempdir()).glob("jvorschau_*")), "kein Arbeitsverzeichnis bleibt liegen")

    # Praeparierte Datei: verknuepftes Bild auf eine Datei AUSSERHALB. Knallgruen,
    # damit die Farbe nur von dort stammen kann.
    geheim = TMP / "geheim.png"
    Image.new("RGB", (300, 300), (0, 255, 0)).save(geheim)

    def verknuepft(p):
        s = p.slides.add_slide(p.slide_layouts[6])
        Image.new("RGB", (30, 30), (250, 250, 250)).save(TMP / "w.png")
        b = s.shapes.add_picture(str(TMP / "w.png"), 0, 0, Emu(p.slide_width), Emu(p.slide_height))
        rid = s.part.relate_to(geheim.as_uri(), "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                               is_external=True)
        blip = b._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
        R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
        del blip.attrib[R + "embed"]
        blip.set(R + "link", rid)

    boese = deck("boese.pptx", verknuepft)

    def gruen(png):
        with Image.open(png) as im:
            return any(g > 200 and r < 80 and b < 80 for _, (r, g, b) in im.convert("RGB").getcolors(1 << 24))

    offen = TMP / "offen"
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{TMP}/lo", "--convert-to", "pdf",
                    "--outdir", str(offen), str(boese)], capture_output=True, timeout=90)
    subprocess.run(["pdftoppm", "-r", "30", "-png", str(offen / "boese.pdf"), str(offen / "s")], capture_output=True)
    if not any(gruen(p) for p in offen.glob("s-*.png")):
        print("  NICHT GEMESSEN: diese LibreOffice-Fassung laedt verknuepfte Bilder gar nicht")
    else:
        print("  · Positivkontrolle: UNGESPERRT holt LibreOffice die fremde Datei ins Bild")
        name, _ = FV.erzeugen(boese, aus)
        pruefe(bool(name) and not gruen(aus / name), "eingesperrt kommt sie NICHT hinein", name)

    def drin(befehl):
        return subprocess.run(FV.aufruf(str(TMP))[:-1] + [befehl], capture_output=True, text=True, timeout=30)

    r = drin(f"ls {ROOT} /home /etc/passwd /etc/jarvis /opt/jarvis 2>/dev/null; echo ende")
    pruefe(r.stdout.strip() == "ende", "Projekt, /home und Konfiguration gibt es dort nicht", r.stdout[:200])
    r = drin("cat /proc/net/dev | tail -n +3 | cut -d: -f1; echo; env")
    pruefe("lo" in r.stdout and not any(x in r.stdout for x in ("eth", "enp", "wlan", "wlp", "ens")),
           "kein Netz", r.stdout[:200])
    pruefe({z.split("=")[0] for z in r.stdout.splitlines() if "=" in z} <= {"HOME", "PATH", "LC_ALL", "PWD", "SHLVL", "_", "OLDPWD"},
           "keine Umgebungsvariablen des Dienstes", r.stdout[:300])

    def hoch(p):
        p.slide_width, p.slide_height = Emu(914400), Emu(914400 * 40)
        p.slides.add_slide(p.slide_layouts[6])

    name, _ = FV.erzeugen(deck("hoch.pptx", hoch), aus)
    pruefe(bool(name), "auch eine extrem hohe Folie bekommt eine Vorschau")
    if name:
        with Image.open(aus / name) as im:
            pruefe(max(im.size) <= FV.KACHEL_B + 2 * FV.RAND, "…die nicht ins Riesenhafte waechst", im.size)

    kaputt = TMP / "kaputt.pptx"
    kaputt.write_bytes(b"PK\x03\x04 kein Archiv")
    try:
        r = FV.erzeugen(kaputt, aus)
        pruefe(isinstance(r, tuple) and r[0] == "" and r[1] == [FV.BESCHAEDIGT], "eine kaputte Datei wirft nicht und wird gemeldet", r)
    except Exception as e:  # noqa: BLE001
        pruefe(False, "eine kaputte Datei wirft nicht", repr(e))
    frist, FV.FRIST_S = FV.FRIST_S, 0.05
    try:
        pruefe(FV.erzeugen(voll, aus) == ("", []), "das Zeitlimit beendet den Lauf ohne Ergebnis")
    finally:
        FV.FRIST_S = frist
echt, FV.BWRAP = FV.BWRAP, "/gibt/es/nicht"
try:
    pruefe(FV.erzeugen(eins, TMP) == ("", []), "ohne bwrap KEINE Vorschau statt einer ungeschuetzten")
finally:
    FV.BWRAP = echt

_ablage.cleanup()
print(f"\n{'=' * 62}\nErgebnis: {_ok}/{_ok + _fail} Pruefungen bestanden")
sys.exit(1 if _fail else 0)
