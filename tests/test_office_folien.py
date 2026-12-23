#!/usr/bin/env python3
"""Waechter fuer die Folien-Bausteine von office_create_powerpoint
(skills/office/folien.py + main.py::_folie_bauen).

ANLASS (2026-12-23, an einem gerenderten Probedeck gemessen): eine Tabelle ergab
eine LEERE Folie, ein Bild fiel weg, zwei von neun langen Punkten liefen unten
aus der Folie, der Zweispalter hatte eine groessere Schrift als jede andere
Folie – und das Werkzeug meldete jedes Mal nur „wurde erstellt".

Gemessen wird die ERZEUGTE DATEI. Die zwei Zusagen dahinter:
  1. Jeder geschickte Text steht auf einer Folie ODER wird als fehlend genannt.
  2. Kein Textfeld enthaelt mehr, als hineinpasst.

Alles laeuft in einem Wegwerf-Verzeichnis (Vorlagen, Dokumente, Bilder);
``backend.config`` ist eine Attrappe. Exit 2 = konnte nicht laufen.
"""

import asyncio
import re
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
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
    from pptx.enum.dml import MSO_THEME_COLOR
    from PIL import Image
except ImportError as e:
    print(f"ABBRUCH: {e} – im venv ausfuehren")
    sys.exit(2)

_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(get_skill_states=lambda: {})
_cfg.PROJECT_ROOT = ROOT
sys.modules["backend.config"] = _cfg
_mn = types.ModuleType("backend.main")
_mn._branding_logo_path = lambda *a, **k: None
sys.modules["backend.main"] = _mn

from skills.office import folien as F, main as M, vorlage as V  # noqa: E402

_ablage = tempfile.TemporaryDirectory(prefix="jfolien_")
TMP = Path(_ablage.name)
V.VORLAGEN_DIR = TMP / "vorlagen"
M.DOCS_DIR = TMP / "docs"
M.DOCS_DIR.mkdir()


def erzeuge(slides, **kw):
    """(Antwort, Presentation) – die Datei wird an ihrem ECHTEN Ablageort gelesen."""
    antwort = asyncio.run(M.CreatePowerPointTool().execute(filename="probe", slides=slides, **kw))
    m = re.search(r"/api/documents/([0-9a-f]{32}__[^)\s]+)", antwort)
    if not m or not (M.DOCS_DIR / m.group(1)).exists():
        print(f"ABBRUCH: keine Datei im Sandkasten – {antwort[:200]}")
        sys.exit(2)
    return antwort, Presentation(str(M.DOCS_DIR / m.group(1)))


def texte(prs):
    raus = []
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                raus += [p.text for p in sh.text_frame.paragraphs]
            if getattr(sh, "has_table", False) and sh.has_table:
                raus += [c.text for r in sh.table.rows for c in r.cells]
    return raus


def titel(prs):
    return [s.shapes.title.text if s.shapes.title is not None else "" for s in prs.slides]


def tabellen(prs):
    return [sh for s in prs.slides for sh in s.shapes if getattr(sh, "has_table", False) and sh.has_table]


def bilder(slide):
    return [sh for sh in slide.shapes if sh.name == "Bild"]


# Eigene, GROBE Messung – absichtlich nicht die des Prueflings: mittlere
# Zeichenbreite einer Helvetica (0,5 em) und 1,2-facher Zeilenabstand.
def zu_voll(prs, toleranz=1.12):
    raus = []
    for nr, s in enumerate(prs.slides, 1):
        if s.slide_layout.name not in ("Titel und Inhalt", "Zwei Inhalte", "Vergleich"):
            continue
        for ph in s.placeholders:
            if ph == s.shapes.title or not ph.text_frame.text.strip():
                continue
            hoehe = 0.0
            for p in ph.text_frame.paragraphs:
                pt = V.TYPO_BODY[p.level] / 100
                spalten = max(1, int((ph.width / 12700 - 14) / (pt * 0.5)))
                hoehe += (-(-len(p.text) // spalten)) * pt * 1.2 + 6 + (7 if p.level == 0 else 0)
            if hoehe > ph.height / 12700 * toleranz:
                raus.append((nr, ph.name, round(hoehe), round(ph.height / 12700)))
    return raus


LANG = ("Die Einführung des neuen Systems reduziert den manuellen Aufwand in der Sachbearbeitung "
        "deutlich und schafft Transparenz über alle offenen Vorgänge")

print("\n=== 1. Zu viel Text: weitere Folie statt Ueberlauf ===")
# Positivkontrolle: die eigene Messung erkennt eine ueberfuellte Folie.
_p = Presentation(str(V.sicherstellen()))
_s = _p.slides.add_slide(M._layout(_p, "inhalt"))
M._fuelle(M._text_platzhalter(_s)[0], bullets=[f"{LANG} {i}" for i in range(9)])
if not zu_voll(_p):
    print("ABBRUCH: die Messung erkennt eine ueberfuellte Folie nicht")
    sys.exit(2)
print("  · Positivkontrolle: neun lange Punkte auf EINER Folie gelten als zu voll")

a, prs = erzeuge([{"title": "Voll", "bullets": [f"{LANG} ({i})" for i in range(1, 10)]}])
pruefe(len(prs.slides) == 2, "neun lange Punkte ergeben zwei Folien", len(prs.slides))
pruefe(not zu_voll(prs), "keine davon laeuft ueber", zu_voll(prs))
pruefe(all(any(f"({i})" in t for t in texte(prs)) for i in range(1, 10)), "alle neun Punkte sind da")
pruefe(titel(prs) == ["Voll (1/2)", "Voll (2/2)"], "die Titel zaehlen mit", titel(prs))
pruefe("auf 2 (nichts zu tun)" in a, "das Aufteilen steht im Ergebnis", a)
# Ein Punkt mehr, als auf eine Folie passt: ohne Ausgleich bliebe er allein.
_stil = F.Stil(M._text_platzhalter(M._layout(prs, "inhalt"))[0])
_box = (V.INHALT_B, V.INHALT_H)
_n = next(n for n in range(1, 40) if len(F._fuellen([[(LANG, 0)]] * n, _stil, lambda i: _box)) == 2)
a, prs = erzeuge([{"title": "Rest", "bullets": [f"{LANG} ({i})" for i in range(_n)]}])
je = [len(M._text_platzhalter(s)[0].text_frame.paragraphs) for s in prs.slides]
pruefe(len(je) == 2 and max(je) - min(je) <= 1, "gleichmaessig verteilt, kein einzelner Rest", je)

a, prs = erzeuge([{"title": "Kurz", "bullets": ["Eins", "Zwei"]}])
pruefe(len(prs.slides) == 1 and titel(prs) == ["Kurz"] and "Hinweis" not in a,
       "eine normale Folie bleibt EINE, ohne Zaehler und ohne Hinweis", a)

# Mit 0 bis 5 Zeilen Vorlauf: irgendwo dazwischen faellt der Seitenwechsel
# genau zwischen Haupt- und Unterpunkt.
erste, seiten = [], []
for vorlauf in range(6):
    punkte = [f"Vorlauf {i}" for i in range(vorlauf)]
    for i in range(8):
        punkte += [f"Hauptpunkt {i}", f"> {LANG} {i}"]
    a, prs = erzeuge([{"title": "Gruppen", "bullets": punkte}])
    seiten.append(len(prs.slides))
    erste += [M._text_platzhalter(s)[0].text_frame.paragraphs[0].level for s in prs.slides]
pruefe(min(seiten) > 1 and not any(erste), "ein Unterpunkt bleibt bei seinem Hauptpunkt", (seiten, erste))

a, prs = erzeuge([{"title": "Roman", "content": " ".join(f"Satz {i} sagt: {LANG}." for i in range(30))}])
alles = " ".join(texte(prs))
pruefe(len(prs.slides) > 1 and not zu_voll(prs), "ein einziger Riesenabsatz wird ebenfalls geteilt",
       (len(prs.slides), zu_voll(prs)))
pruefe(all(f"Satz {i} sagt" in alles for i in range(30)), "…ohne einen Satz zu verlieren")
pruefe(all(t.rstrip().endswith(".") for s in prs.slides
           for t in [M._text_platzhalter(s)[0].text_frame.text]), "…und am Satzende")

a, prs = erzeuge([{"title": "Zwei", "layout": "zwei", "bullets": [f"{LANG} ({i})" for i in range(16)]}])
pruefe(len(prs.slides) > 1 and not zu_voll(prs), "auch der Zweispalter laeuft nicht ueber",
       (len(prs.slides), zu_voll(prs)))
pruefe(all(any(f"({i})" in t for t in texte(prs)) for i in range(16)), "…und behaelt alle Punkte")

a, prs = erzeuge([{"title": "Diagramm", "bullets": [f"{LANG} ({i})" for i in range(6)],
                   "chart": {"kategorien": ["A", "B"], "werte": [1.5, 2]}}])
feld = M._text_platzhalter(prs.slides[0])[0]
dia = [sh for sh in prs.slides[0].shapes if sh.has_chart]
pruefe(len(dia) == 1 and feld.left + feld.width <= dia[0].left, "Text liegt NEBEN dem Diagramm, nicht darunter")
pruefe(not zu_voll(prs), "…und passt in seine halbe Breite", zu_voll(prs))
pruefe(dia and "#,##0.0#" in dia[0].chart._chartSpace.xml, "1,5 bleibt 1,5 (Nachkommastelle in der Beschriftung)")

print("\n=== 2. Nichts verschwindet still ===")
a, prs = erzeuge([{"title": "T", "bullets": ["B"], "content": "C-Text"}])
pruefe({"B", "C-Text"} <= set(texte(prs)), "'content' UND 'bullets' kommen an", texte(prs))
a, prs = erzeuge([{"title": "T", "bullets": "- Eins\n- Zwei"}])
pruefe({"Eins", "Zwei"} <= set(texte(prs)), "'bullets' als Text wird gelesen", texte(prs))
a, prs = erzeuge([{"title": "T", "bullets": ["Oben", ["Unten a", "Unten b"], {"titel": "X", "text": "y"}, "- 5 %"]}])
pruefe({"Oben", "Unten a", "Unten b", "X: y", "- 5 %"} <= set(texte(prs)),
       "verschachtelte Listen und Objekte kommen an, ein Minus bleibt", texte(prs))
a, prs = erzeuge([{"titel": "Deutsch", "punkte": ["P"]}])
pruefe(titel(prs) == ["Deutsch"] and "P" in texte(prs), "deutsche Feldnamen gelten")
a, prs = erzeuge([{"title": "T", "bullets": ["B"], "farbe": "rot", "leer": ""}])
pruefe("'farbe'" in a and "NICHT übernommen" in a, "ein unbekanntes Feld wird beim Namen genannt", a)
pruefe("'leer'" not in a, "…ein leeres nicht")
a, prs = erzeuge([{"title": "T", "bullets": ["B"], "layout": "kacheln"}])
pruefe("'kacheln' gibt es nicht" in a, "ein unbekanntes Layout wird genannt", a)
a, prs = erzeuge([{"bullets": ["B"]}])
pruefe("Überschrift FEHLT" in a, "eine Folie ohne Titel wird genannt", a)
a, prs = erzeuge([{"title": "T", "bullets": ["B"]}, {"layout": "leer", "bullets": []}])
pruefe("Überschrift FEHLT" not in a, "…mit Titel oder als Leerfolie nicht", a)
a, prs = erzeuge([{"title": "Nur das"}])
pruefe("keinen Inhalt" in a, "eine Folie nur mit Titel wird genannt", a)
a, prs = erzeuge([{"title": "K", "layout": "abschnitt"}])
pruefe("Hinweis" not in a, "…ein Kapiteltrenner nicht", a)
a, prs = erzeuge([{"title": "D", "chart": {"kategorien": []}}])
pruefe("Diagramm FEHLT" in a, "ein unbrauchbares Diagramm wird genannt", a)
a, prs = erzeuge([{"title": "D", "schaubild": ["Eins", "Zwei", "Drei"]}])
pruefe({"Eins", "Zwei", "Drei"} <= set(texte(prs)), "ein Schaubild als blosse Liste wird gezeichnet")
a, prs = erzeuge([{"title": "D", "bullets": ["B"]}], farbschema="rot")
pruefe("'farbschema'" in a, "ein unbekannter Parameter des Werkzeugs wird genannt", a)
a, prs = erzeuge([{"title": "F", "bullets": ["Das ist **wichtig** hier"]}])
laeufe = [(r.text, bool(r.font.bold)) for p in M._text_platzhalter(prs.slides[0])[0].text_frame.paragraphs for r in p.runs]
pruefe(("wichtig", True) in laeufe and "**" not in "".join(t for t, _ in laeufe),
       "**fett** wird fett statt Sternchen", laeufe)

a, prs = erzeuge([{"title": "D", "chart": {"kategorien": ["A", "B"], "werte": [[7], [9]]}}])
pruefe("FEHLT" not in a and [tuple(sh.chart.plots[0].series[0].values) for sh in prs.slides[0].shapes if sh.has_chart]
       == [(7.0, 9.0)], "einzeln verpackte Werte [[7], [9]] werden gelesen", a)
a, prs = erzeuge([{"chart": {"titel": "Verlauf", "kategorien": ["A"], "werte": [1]}}])
pruefe(titel(prs) == ["Verlauf"], "ein Titel in der Grafik wird zum Folientitel", titel(prs))
a, prs = erzeuge([{"title": "# Raute", "content": "## Zwischen\nText #1"}])
pruefe(titel(prs) == ["Raute"] and {"Zwischen", "Text #1"} <= set(texte(prs)), "Markdown-Rauten fallen weg", texte(prs))

# Falsch gezaehlte Klammern, so wie das echte Modell sie geschickt hat (2026-12-23).
VGL = ('{"layout": "vergleich", "links": {"title": "Heute", "bullets": ["a } b"]}, '
       '"rechts": {"title": "Neu", "bullets": ["c"]}')
for was, text, soll in [
    ("eine zu viel VOR dem Titel", '[' + VGL + '}, "title": "V"}, {"title": "N", "bullets": ["x"]}]', ["V", "N"]),
    ("eine zu viel am Folienende", '[' + VGL + ', "title": "V"}}, {"title": "N", "bullets": ["x"]}]', ["V", "N"]),
    ("das letzte ] fehlt", '[{"title": "V", "bullets": ["a } b"]}, {"title": "N", "bullets": ["x"]}', ["V", "N"]),
    ("eine Folie nicht geschlossen", '[{"title": "V", "bullets": ["a } b"]}, {"title": "N", "bullets": ["x"]]', ["V", "N"]),
]:
    folien, fehler = M._slides_normalisieren(text)
    pruefe(not fehler and [x.get("title") for x in folien] == soll and "a } b" in str(folien)
           and all(len(x) > 1 for x in folien), f"Klammerfehler behoben: {was}", (fehler or folien))
for was, text in [("mitten im Text", '[{"title": "V", "bullets": ["a"]}, {"title": "N'),
                  ("mitten in der Folie", '[{"title": "V", "bullets": ["a"]}, {"title": "N", "bullets": ["x"'),
                  ("gar kein Foliensatz", "Bitte }}}} fuenf ]]] Folien")]:
    folien, fehler = M._slides_normalisieren(text)
    pruefe(bool(fehler) and not folien, f"abgerissen bleibt ein Fehler: {was}", folien)

print("\n=== 3. Tabelle ===")
KOPF, ZEILEN = ["Variante", "Kosten"], [["A", "10.000 €"], ["B", "20.000 €"]]
for name, spec in [
    ("spalten/zeilen", {"spalten": KOPF, "zeilen": ZEILEN}),
    ("headers/rows", {"headers": KOPF, "rows": ZEILEN}),
    ("Liste von Listen", [KOPF] + ZEILEN),
    ("Liste von Objekten", [dict(zip(KOPF, z)) for z in ZEILEN]),
    ("Markdown", "| Variante | Kosten |\n|---|---|\n| A | 10.000 € |\n| B | 20.000 € |"),
    ("JSON-Text", '{"spalten": ["Variante", "Kosten"], "zeilen": [["A", "10.000 €"], ["B", "20.000 €"]]}'),
]:
    a, prs = erzeuge([{"title": "T", "tabelle": spec}])
    t = tabellen(prs)
    ist = [[c.text for c in r.cells] for r in t[0].table.rows] if t else None
    pruefe(ist == [KOPF] + ZEILEN and "Hinweis" not in a, f"gelesen: {name}", ist)
a, prs = erzeuge([{"title": "T", "spalten": KOPF, "zeilen": ZEILEN}])
pruefe(len(tabellen(prs)) == 1, "Tabellenfelder direkt an der Folie gelten auch")
a, prs = erzeuge([{"title": "T", "table": {"headers": KOPF, "rows": ZEILEN}}])
t = tabellen(prs)
if t:
    kopf, z1 = t[0].table.cell(0, 0), t[0].table.cell(1, 1)
    pruefe(kopf.fill.fore_color.theme_color == MSO_THEME_COLOR.ACCENT_1,
           "der Kopf nimmt die THEME-Farbe (folgt dem Branding)")
    pruefe("srgbClr" not in t[0]._element.xml, "nirgends eine feste Farbe")
    pruefe(z1.text_frame.paragraphs[0].alignment is not None
           and t[0].table.cell(1, 0).text_frame.paragraphs[0].alignment is None,
           "Zahlenspalte rechtsbuendig, Textspalte nicht")
else:
    pruefe(False, "'table' (englisch) wird gezeichnet")
a, prs = erzeuge([{"title": "T", "tabelle": {"zeilen": 7}}])
pruefe("Tabelle war nicht lesbar und FEHLT" in a, "eine unlesbare Tabelle wird genannt", a)

viele = [[str(i), f"Thema {i} mit einer laengeren Beschreibung", "offen"] for i in range(1, 41)]
a, prs = erzeuge([{"title": "Lang", "content": "Einleitung", "tabelle": {"spalten": ["Nr", "Thema", "Status"], "zeilen": viele}}])
t = tabellen(prs)
nummern = [r.cells[0].text for x in t for r in list(x.table.rows)[1:]]
pruefe(len(t) > 1 and nummern == [str(i) for i in range(1, 41)],
       "40 Zeilen laufen vollstaendig und in Reihenfolge ueber mehrere Folien", (len(t), nummern[-1:]))
pruefe(len(t) > 1 and all(x.table.cell(0, 1).text == "Thema" for x in t), "der Kopf wiederholt sich")
unten = V.INHALT_Y + V.INHALT_H
pruefe(t and all(x.top + sum(r.height for r in x.table.rows) <= unten + 12700 for x in t),
       "keine Tabelle ragt aus dem Satzspiegel")
pruefe(t and all(sum(c.width for c in x.table.columns) <= V.INHALT_B + 12700 for x in t), "…auch nicht seitlich")
pruefe(min((l.font.size.pt for x in t for r in x.table.rows for c in r.cells
           for p in c.text_frame.paragraphs for l in p.runs), default=0) >= 12, "nicht kleiner als 12 pt")
feld = M._text_platzhalter(prs.slides[0])
pruefe(feld and t and feld[0].top + feld[0].height <= t[0].top, "der Einleitungstext steht UEBER der Tabelle")
a, prs = erzeuge([{"title": "Riese", "tabelle": {"spalten": ["Nr"], "zeilen": [[i] for i in range(500)]}}])
da = sum(len(list(x.table.rows)) - 1 for x in tabellen(prs))
pruefe(len(tabellen(prs)) == F.TABELLE_MAX_FOLIEN and f"{500 - da} von 500" in a and "FEHLEN" in a,
       "der Deckel fuer Riesentabellen nennt die fehlende Zeilenzahl", a[-250:])

print("\n=== 4. Bild ===")
bild = TMP / "b.png"
Image.new("RGB", (1200, 600), (10, 120, 200)).save(bild)
a, prs = erzeuge([{"title": "B", "bild": str(bild)}])
b = bilder(prs.slides[0])
pruefe(len(b) == 1 and abs(b[0].width / b[0].height - 2) < 0.01, "das Bild steht unverzerrt auf der Folie")
pruefe(b and b[0].left >= V.RAND_LINKS - 1 and b[0].top >= V.INHALT_Y - 1
       and b[0].left + b[0].width <= V.RAND_LINKS + V.INHALT_B + 1 and b[0].top + b[0].height <= unten + 1,
       "…innerhalb des Satzspiegels")
pruefe(b and 'descr="B"' in b[0]._element.xml, "…mit Alternativtext")
a, prs = erzeuge([{"title": "B", "image": {"path": str(bild), "caption": "Abbildung 1"}, "bullets": ["Text"]}])
b, feld = bilder(prs.slides[0]), M._text_platzhalter(prs.slides[0])
pruefe(b and feld and feld[0].left + feld[0].width <= b[0].left, "neben Text rueckt es in die rechte Haelfte")
pruefe("Abbildung 1" in texte(prs), "die Beschriftung steht darunter")
webp, dreh = TMP / "w.webp", TMP / "d.jpg"
Image.new("RGB", (400, 200)).save(webp)
_x = Image.Exif()
_x[0x0112] = 6
Image.new("RGB", (400, 200)).save(dreh, exif=_x)
gelesen, _ = F.bild_lesen(str(webp), Path)
pruefe(gelesen and gelesen["daten"].getvalue().startswith(b"\x89PNG"),
       "WebP wird umgewandelt (PowerPoint-tauglich)")
a, prs = erzeuge([{"title": "D", "bild": str(dreh)}])
b = bilder(prs.slides[0])
pruefe(b and b[0].height > b[0].width, "ein gedrehtes Handyfoto steht aufrecht")
text = TMP / "geheim.txt"
text.write_text("kein Bild")
for was, ziel, grund in [("Internet-Adresse", "https://beispiel.de/x.png", "nicht geladen"),
                         ("fehlende Datei", str(TMP / "fehlt.png"), "nicht gefunden"),
                         ("Nicht-Bild", str(text), "kein lesbares Bild")]:
    a, prs = erzeuge([{"title": "B", "bild": ziel, "bullets": ["Text"]}])
    pruefe("das Bild FEHLT" in a and grund in a and "Text" in texte(prs), f"{was}: genannt, der Text bleibt", a)

# Der Pfad kommt vom Modell: ohne Freigabe darf keine Folie eine Datei holen.
gefragt = []
echt = M._sichtbar
M._sichtbar = lambda p: gefragt.append(p) or None
try:
    a, prs = erzeuge([{"title": "B", "bild": str(bild)}])
finally:
    M._sichtbar = echt
pruefe(gefragt and not bilder(prs.slides[0]) and "nicht gefunden" in a,
       "eine nicht freigegebene Datei gilt als nicht vorhanden", a)

print("\n=== 5. Vergleich, Schriftgroessen, Titel ===")
L, R = {"title": "Heute", "bullets": ["Papier"]}, {"title": "Künftig", "bullets": ["digital"]}
a, prs = erzeuge([{"title": "V", "links": L, "rechts": R}])
s = prs.slides[0]
lage = {p.text_frame.text: p for p in s.placeholders}
pruefe(s.slide_layout.name == "Vergleich" and {"Heute", "Papier", "Künftig", "digital"} <= set(lage),
       "vier Felder gefuellt", list(lage))
if {"Heute", "Papier", "Künftig", "digital"} <= set(lage):
    pruefe(lage["Heute"].left == lage["Papier"].left < lage["Künftig"].left == lage["digital"].left
           and lage["Heute"].top < lage["Papier"].top, "jede Ueberschrift steht ueber ihrer Spalte")
a, prs = erzeuge([{"title": "V", "links": L, "rechts": R, "bullets": ["Papier"]}])
pruefe("Hinweis" not in a and texte(prs).count("Papier") == 1, "derselbe Text noch einmal in 'bullets' steht nur einmal da", a)
a, prs = erzeuge([{"title": "V", "links": L, "rechts": R, "bullets": ["Extra"]}])
pruefe("Extra" in texte(prs) and "links angefügt" in a, "…anderer Text bleibt erhalten und wird genannt", a)
a, prs = erzeuge([{"title": "V", "rechts": R}])
lage = {p.text_frame.text: p for p in prs.slides[0].placeholders}
pruefe("digital" in lage and lage["digital"].left > V.BREITE_16_9 // 2 - V.SPALTEN_LUFT,
       "nur 'rechts' geschickt steht rechts")
a, prs = erzeuge([{"title": "V", "layout": "vergleich", "links": L, "rechts": R, "bild": str(bild)}])
pruefe("'links'/'rechts' FEHLEN" in a, "Vergleich neben einer Grafik: der Verlust wird genannt", a)
a, prs = erzeuge([{"title": "V", "layout": "vergleich", "bullets": ["Allein"]}])
pruefe("Allein" in texte(prs) and prs.slides[0].slide_layout.name == "Titel und Inhalt",
       "ein einzelner Punkt landet nicht in einer Spaltenueberschrift")


def groesse(prs, layout, feld):
    l = next(x for x in prs.slide_layouts if x.name == layout)
    return F.Stil(V._koerper_und_titel(l)[1][feld]).ebenen[0][0]


neu = Presentation(str(V.sicherstellen()))
pruefe(groesse(neu, "Titel und Inhalt", 0) == groesse(neu, "Zwei Inhalte", 0) == groesse(neu, "Vergleich", 2) == 18,
       "Inhalt, Zweispalter und Vergleich haben dieselbe Schriftgroesse")
# Bestand: eine Vorlage OHNE die Korrektur (so liegt sie auf den Servern).
echt = V.spaltengroessen
V.spaltengroessen = lambda prs: None
try:
    V.erzeuge(V.VORLAGEN_DIR / "alt.pptx")
finally:
    V.spaltengroessen = echt
alt = Presentation(str(V.VORLAGEN_DIR / "alt.pptx"))
if groesse(alt, "Zwei Inhalte", 0) == 18:
    print("ABBRUCH: der Altbestand laesst sich nicht nachstellen")
    sys.exit(2)
a, prs = erzeuge([{"title": "Z", "layout": "zwei", "bullets": ["A", "B"]}], template="alt.pptx")
pruefe(groesse(prs, "Zwei Inhalte", 0) == 18, "…auch mit einer schon vorhandenen Vorlage")

LANGER = ("Ein sehr langer Folientitel, der als vollständige Aussage formuliert ist und über "
          "mehrere Zeilen läuft, weil Modelle das so tun")
a, prs = erzeuge([{"title": LANGER, "bullets": ["P"]}, {"title": "Kurzer Titel", "bullets": ["P"]}])
t0, t1 = prs.slides[0].shapes.title, prs.slides[1].shapes.title
m = re.search(r'fontScale="(\d+)"', t0._element.xml)
pruefe(m and 60000 <= int(m.group(1)) < 100000, "ein langer Titel wird eingepasst")
pruefe(t0.top >= 0 and t0.top + t0.height <= V.INHALT_Y, "…und bleibt ueber dem Inhalt", (t0.top, t0.height))
pruefe("fontScale" not in t1._element.xml, "ein kurzer bleibt unveraendert")
a, prs = erzeuge([{"title": LANGER * 3, "bullets": ["P"]}])
pruefe("Titel ist zu lang" in a, "ein nicht mehr einpassbarer Titel wird genannt", a[-200:])
a, prs = erzeuge([{"title": "K", "layout": "abschnitt", "subtitle": "Eine Unterzeile, die etwas laenger ist als der Kasten breit, und noch mehr"}])
pruefe(len(prs.slides) == 1, "ein Kapiteltrenner wird nie aufgeteilt", len(prs.slides))

for schritte, b_emu, soll in [([("Auslöser", ""), ("Prüfung", "")], 2300000, 20),
                              ([("Benachrichtigung", "")], 1500000, 0)]:
    gross, _ = F.kastenschrift(schritte, b_emu, 1500000)
    passt = F.laengstes_wort(schritte[0][0], gross, True) <= b_emu / 12700 - 7.2
    pruefe(passt and (not soll or gross == soll), f"Kastenschrift nutzt den Platz: {gross} pt", schritte)

print("\n=== 6. Fremde Vorlage, Beschreibung, Prompt ===")
Presentation().save(str(V.VORLAGEN_DIR / "fremd.pptx"))         # 4:3, englische Namen
a, prs = erzeuge([{"title": "F", "bullets": [f"{LANG} {i}" for i in range(9)]},
                  {"title": "T", "tabelle": [KOPF] + ZEILEN}, {"title": "V", "links": L, "rechts": R},
                  {"title": "C", "bullets": ["x"], "chart": {"kategorien": ["A"], "werte": [1]}}],
                 template="fremd.pptx")
ueber = [(sh.name, sh.left + sh.width) for s in prs.slides for sh in s.shapes
         if sh.left + sh.width > prs.slide_width]
pruefe(not ueber, "auf einer 4:3-Fremdvorlage ragt nichts ueber den Rand", ueber)
# Deutsche Firmenvorlage: DIESELBEN Layoutnamen wie unsere, aber nicht unsere.
_f = Presentation()
for _l, _name in zip(_f.slide_layouts, ("Titelfolie", "Titel und Inhalt", "Abschnitt", "Zwei Inhalte", "Vergleich")):
    _l.name = _name
_f.save(str(V.VORLAGEN_DIR / "fremd_de.pptx"))
a, prs = erzeuge([{"title": "Z", "layout": "zwei", "bullets": ["A", "B"]}], template="fremd_de.pptx")
pruefe(groesse(prs, "Zwei Inhalte", 0) == 28, "ihre eigenen Schriftgroessen bleiben unangetastet",
       groesse(prs, "Zwei Inhalte", 0))

BESCHR = M.CreatePowerPointTool().description
for feld in ("'tabelle'", "'bild'", "'vergleich'", "'links'", "'rechts'", "'chart'", "'schaubild'"):
    pruefe(feld in BESCHR, f"die Werkzeug-Beschreibung nennt {feld}")
for beispiel in re.findall(r"\{ '(tabelle|bild|chart|schaubild)':", BESCHR):
    pruefe(beispiel in M._FELD_ZU, f"…und '{beispiel}' wird auch gelesen")
AGENT = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
zeile = next((z for z in AGENT.splitlines() if z.lstrip().startswith("- DATEN-CHARTS")), "")
pruefe("IN EINER PRAESENTATION" in zeile and "'chart'" in zeile,
       "der Prompt schickt Diagramme fuer Folien nicht mehr zu matplotlib", zeile[:200])

_ablage.cleanup()
print(f"\n{'=' * 62}\nErgebnis: {_ok}/{_ok + _fail} Pruefungen bestanden")
sys.exit(1 if _fail else 0)
