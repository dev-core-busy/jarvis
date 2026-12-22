"""Erzeugte Dateien und E-Mail-Anhaenge anonymisieren (Export).

Regel und Umfang stehen in ``anonym_ausgang``; hier steht, WIE eine Datei
geprueft und ersetzt wird. Zwei Aufrufer: ``agent._deliver_docs`` (jede Datei,
die Jarvis im Chat ausliefert, gleich ob von einem Werkzeug oder einem
Shell-Skript erzeugt) und die Mail-Werkzeuge (Anhaenge).

* Word, Excel, PowerPoint: am XML der Datei, absatz- bzw. zellenweise ueber
  Formatgrenzen hinweg. Eingebettete Bilder und Dateien werden mitgeprueft.
* Text, CSV, JSON, HTML, SVG …: am Text.
* PDF: Seiten mit Fund werden als Bild neu aufgebaut, mit schwarzen Balken –
  der Text darunter ist danach nicht mehr in der Datei.
* Bilder (auch GIF): Texterkennung und schwarze Balken.
* ZIP: jede Datei darin.
Was sich nicht pruefen laesst (Ton, Film, alte Office-Formate, zu gross), gilt
als UNPRUEFBAR: bei verbindlicher Anonymisierung wird es zurueckgehalten.

EHRLICHKEIT: Texterkennung liest nicht alles, und ein Name ohne Zusammenhang in
einer Tabellenzelle ist schwer zu erkennen. Dagegen helfen die Spaltenkoepfe
("Name", "Patient") und die Namen, die in diesem Lauf schon erkannt wurden.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import html
import io
import json
import re
import secrets
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from backend import anonym_ausgang, anonymisierer

MAX_BYTES = 60 * 1024 * 1024
MAX_ENTPACKT = 300 * 1024 * 1024
MAX_TEXTE = 40_000
MAX_ZEICHEN = 4_000_000
MAX_BILDER = 60               # Seiten bzw. Einzelbilder mit Texterkennung je Datei
STAPEL = 400                  # Texte je Aufruf der Namenserkennung
FRIST_S = 900.0
PDF_DPI = 150
TIEFE_MAX = 2

TEXTFORMATE = {"txt", "md", "yaml", "yml", "ics", "vcf", "sql", "log", "rtf"}
TABELLEN = {"csv", "tsv"}
AUSZEICHNUNG = {"html", "htm", "xml", "svg"}
OOXML = {"docx", "xlsx", "pptx", "docm", "xlsm", "pptm"}
BILDER = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff"}

_KOPF_PERSON = re.compile(
    r"^(?:vor|nach|familien|zu|ruf)?-?name[n]?$|^(?:patient|kunden?|mitarbeiter|benutzer|absender|"
    r"melder|bearbeiter|kontakt|ansprechpartner)(?:in|en|innen)?-?\s*(?:name)?$|"
    r"^(?:last|first|full|given|family|user|customer|employee|patient|contact)[\s_\-]?name$|"
    r"^(?:assignee|reporter|author|autor|verfasser|arzt|ärztin|aerztin|zugewiesen(?:\s+an)?)$",
    re.IGNORECASE)
_NAMENSFORM = re.compile(r"^[^\W\d_][^\W\d_'’.\-]*(?:[ ,]+[^\W\d_][^\W\d_'’.\-]*){0,4}$")
_BUCHSTABEN = re.compile(r"[^\W\d_]{2}")


class Unpruefbar(Exception):
    """Inhalt laesst sich nicht pruefen; der Text nennt den Grund."""


@dataclass
class Ergebnis:
    status: str                 # sauber | ersetzt | unpruefbar
    daten: bytes
    arten: dict = field(default_factory=dict)
    grund: str = ""


@dataclass
class Hinweis:
    freigegeben: bool
    text: str = ""
    # Neuer Name der Capability-Datei, wenn eine KOPIE herausgeht.
    datei: str = ""


# ── Textkern ───────────────────────────────────────────────────────────────

class _Schwaerzer:
    """Sammelt Texte (1. Durchgang), erkennt alle auf einmal, ersetzt (2.).

    Zwei Durchgaenge, weil ein Name, den die Erkennung erst auf Seite 9 findet,
    auch auf Seite 1 ersetzt werden muss."""

    def __init__(self, tresor):
        self.tresor = tresor
        self.funde: dict = {}
        self.ganz: dict = {}          # ganzer Zellentext -> Art (Spaltenkopf)
        self.offen: dict = {}
        self.zeichen = 0
        self.bilder = 0

    def sammeln(self, text: str) -> None:
        if not isinstance(text, str) or len(text) < anonymisierer.MIN_LAENGE:
            return
        if text in self.funde or text in self.offen:
            return
        self.offen[text] = True
        self.zeichen += len(text)
        if len(self.offen) + len(self.funde) > MAX_TEXTE or self.zeichen > MAX_ZEICHEN:
            raise Unpruefbar("zu viel Text für die Prüfung")

    def person(self, text: str) -> None:
        """Zelle unter einem Spaltenkopf wie "Name"."""
        t = (text or "").strip()
        if len(t) >= 2 and len(t) <= 80 and _NAMENSFORM.match(t):
            self.ganz[text] = "PERSON"
            if len(t) >= anonymisierer.MIN_LAENGE:
                self.tresor.vormerken(t, "PERSON")

    async def erkennen(self) -> None:
        cfg = dict(anonymisierer.einstellungen(), ziel_extern=lambda: True)
        texte = list(self.offen)
        # Reine Zahlen und Zeichen brauchen keine Namenserkennung.
        mit = [t for t in texte if _BUCHSTABEN.search(t)]
        ohne = [t for t in texte if not _BUCHSTABEN.search(t)]
        for liste, c in ((mit, cfg), (ohne, dict(cfg, namen_erkennung=False))):
            for i in range(0, len(liste), STAPEL):
                stapel = liste[i:i + STAPEL]
                hilfe = anonymisierer.Tresor()
                cache = await anonymisierer.erkennen(stapel, c, hilfe)
                self.tresor.datum_neben_namen = hilfe.datum_neben_namen
                for t in stapel:
                    self.funde[t] = list(cache[anonymisierer._schluessel(t)])
        self.offen.clear()
        for t, funde in list(self.funde.items()):
            for f in funde:
                if (f.art == anonymisierer.GEHEIM
                        or not self.tresor.behalten(t, f.start, f.ende, f.art)):
                    self.tresor.vormerken(t[f.start:f.ende], f.art)

    def stellen(self, text: str) -> list:
        """``[(start, ende, platzhalter)]`` fuer einen gesammelten Text."""
        if not isinstance(text, str) or len(text) < 2:
            return []
        funde = list(self.funde.get(text, ()))
        if text in self.ganz:
            a = len(text) - len(text.lstrip())
            e = len(text.rstrip())
            funde.append(anonymisierer.regeln.Treffer(a, e, self.ganz[text]))
        return [(t.start, t.ende, self.tresor.platzhalter(text[t.start:t.ende], t.art))
                for t in self.tresor.stellen(text, funde)]

    def ersetzen(self, text: str) -> str:
        teile, pos = [], 0
        for a, e, ph in self.stellen(text):
            teile += [text[pos:a], ph]
            pos = e
        return text if not teile else "".join(teile) + text[pos:]


# ── Text, Tabellen, JSON, HTML ─────────────────────────────────────────────

def _dekodieren(daten: bytes) -> tuple:
    if daten[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return daten.decode("utf-16"), "utf-16"
    for kod in ("utf-8-sig" if daten[:3] == b"\xef\xbb\xbf" else "utf-8", "cp1252"):
        try:
            return daten.decode(kod), kod
        except UnicodeDecodeError:
            continue
    return daten.decode("latin-1"), "latin-1"


def _kodieren(text: str, kod: str) -> bytes:
    try:
        return text.encode(kod)
    except UnicodeEncodeError:
        return text.encode("utf-8-sig")


def _abschnitte(text: str) -> list:
    """Absaetze: die Namenserkennung rechnet je Text, und nur Absaetze einer
    ueberschaubaren Laenge nutzen den Speicher der Erkennung."""
    raus, akt, n = [], [], 0
    for z in text.splitlines(keepends=True):
        akt.append(z)
        n += len(z)
        if n > 4000 or (n > 800 and not z.strip()):
            raus.append("".join(akt))
            akt, n = [], 0
    return raus + (["".join(akt)] if akt else [])


async def _text(daten: bytes, s: _Schwaerzer) -> bytes:
    text, kod = _dekodieren(daten)
    teile = _abschnitte(text)
    for t in teile:
        s.sammeln(t)
    await s.erkennen()
    neu = "".join(s.ersetzen(t) for t in teile)
    return daten if neu == text else _kodieren(neu, kod)


def _personenspalten(zeilen: list) -> set:
    """Spalten mit einem Personen-Kopf; gesucht in den ersten Zeilen."""
    for z in zeilen[:10]:
        spalten = {i for i, w in enumerate(z)
                   if isinstance(w, str) and _KOPF_PERSON.match(w.strip().rstrip(":"))}
        if spalten:
            return spalten
    return set()


async def _tabelle(daten: bytes, s: _Schwaerzer, trenner: str = "") -> bytes:
    text, kod = _dekodieren(daten)
    if not trenner:
        try:
            trenner = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
        except csv.Error:
            trenner = ";" if text[:2000].count(";") > text[:2000].count(",") else ","
    try:
        zeilen = list(csv.reader(io.StringIO(text, newline=""), delimiter=trenner))
    except csv.Error:
        return await _text(daten, s)
    spalten = _personenspalten(zeilen)
    for z in zeilen:
        for i, w in enumerate(z):
            s.sammeln(w)
            if i in spalten and not _KOPF_PERSON.match(w.strip().rstrip(":")):
                s.person(w)
    await s.erkennen()
    neu = [[s.ersetzen(w) for w in z] for z in zeilen]
    if neu == zeilen:
        return daten
    aus = io.StringIO(newline="")
    csv.writer(aus, delimiter=trenner,
               lineterminator="\r\n" if "\r\n" in text else "\n").writerows(neu)
    return _kodieren(aus.getvalue(), kod)


async def _json(daten: bytes, s: _Schwaerzer) -> bytes:
    text, kod = _dekodieren(daten)
    try:
        obj = json.loads(text)
    except ValueError:
        return await _text(daten, s)

    def gehen(o, fn, schluessel=""):
        if isinstance(o, str):
            return fn(o, schluessel)
        if isinstance(o, dict):
            return {(fn(k, "") if isinstance(k, str) else k): gehen(v, fn, str(k)) for k, v in o.items()}
        if isinstance(o, list):
            return [gehen(v, fn, schluessel) for v in o]
        return o

    def sammeln(w, schluessel):
        s.sammeln(w)
        if _KOPF_PERSON.match(schluessel.strip()):
            s.person(w)
        return w
    gehen(obj, sammeln)
    await s.erkennen()
    neu = gehen(obj, lambda w, _k: s.ersetzen(w))
    if neu == obj:
        return daten
    return _kodieren(json.dumps(neu, ensure_ascii=False, indent=2 if "\n" in text.strip() else None), kod)


_TAG_RE = re.compile(r"<!--.*?-->|<[^<>]*>", re.DOTALL)
_ROH_RE = re.compile(r"<(script|style)\b[^<>]*>", re.IGNORECASE)
_LITERAL_RE = re.compile(r'"((?:[^"\\\n]|\\.){2,2000})"|\'((?:[^\'\\\n]|\\.){2,2000})\'')
_DATEN_URI_RE = re.compile(r"data:[\w/+.\-]{1,60};base64,[A-Za-z0-9+/=\s]{40,}")


async def _auszeichnung(daten: bytes, s: _Schwaerzer) -> bytes:
    text, kod = _dekodieren(daten)
    stuecke, pos = [], 0          # (art, roh): text | tag | roh
    while True:
        m = _TAG_RE.search(text, pos)
        if not m:
            stuecke.append(("text", text[pos:]))
            break
        stuecke.append(("text", text[pos:m.start()]))
        stuecke.append(("tag", m.group(0)))
        pos = m.end()
        r = _ROH_RE.fullmatch(m.group(0))
        if r and not m.group(0).endswith("/>"):
            ende = text.lower().find("</" + r.group(1).lower(), pos)
            ende = len(text) if ende < 0 else ende
            stuecke.append(("roh" if r.group(1).lower() == "script" else "tag", text[pos:ende]))
            pos = ende

    def literale(roh, fn):
        def eins(m):
            inhalt = m.group(1) if m.group(1) is not None else m.group(2)
            if _DATEN_URI_RE.search(inhalt):
                return m.group(0)
            neu = fn(inhalt)
            return m.group(0) if neu == inhalt else m.group(0)[0] + neu + m.group(0)[0]
        return _LITERAL_RE.sub(eins, roh)

    def merken(t):
        s.sammeln(t)
        return t

    def tag_werte(roh, fn):
        # Nur Attributwerte, die Text tragen: Klassen und Masse sind keine Namen.
        return re.sub(r'(\b(?:title|alt|aria-label|content|value|placeholder|href|data-[\w\-]+)\s*=\s*")'
                      r'([^"]{3,4000})(")',
                      lambda m: m.group(0) if _DATEN_URI_RE.search(m.group(2)) else
                      m.group(1) + html.escape(fn(html.unescape(m.group(2)))) + m.group(3), roh)

    def je_stueck(art, roh, fn):
        if art == "roh":
            return literale(roh, fn)
        if art == "tag":
            if roh.startswith("<!--"):
                return "<!--" + fn(roh[4:-3]) + "-->"
            return tag_werte(roh, fn)
        klar = html.unescape(roh)
        neu = fn(klar)
        return roh if neu == klar else html.escape(neu, quote=False)
    for art, roh in stuecke:
        je_stueck(art, roh, merken)
    await s.erkennen()
    neu = "".join(je_stueck(art, roh, s.ersetzen) for art, roh in stuecke)
    # html.escape normiert auch unveraenderte Attribute – nur ein echter Fund zaehlt.
    return _kodieren(neu, kod) if s.tresor.benutzt else daten


# ── Word, Excel, PowerPoint ────────────────────────────────────────────────

def _ort(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _xml_gruppen(wurzel) -> list:
    """Textelemente, die zusammen gelesen werden: ein Absatz bzw. eine Zelle ist
    oft auf mehrere Formatlaeufe verteilt ("An" + "na Schulz")."""
    gruppen, zuordnung = [], {}
    for el in wurzel.iter():
        name = _ort(el)
        if name in ("t", "delText") or (name == "v" and _ort(el.getparent()) == "pt"):
            if not el.text:
                continue
            behaelter = el.getparent()
            while behaelter is not None and _ort(behaelter) not in ("p", "si", "is"):
                behaelter = behaelter.getparent()
            if behaelter is None or name == "v":
                gruppen.append([el])
            elif behaelter in zuordnung:
                zuordnung[behaelter].append(el)
            else:
                # Das ELEMENT ist der Schluessel, nicht ``id()``: lxml gibt
                # Huellobjekte frei und vergibt ihre Adresse neu.
                zuordnung[behaelter] = g = [el]
                gruppen.append(g)
        elif name == "v" and _ort(el.getparent()) == "c" and el.getparent().get("t") == "str" and el.text:
            gruppen.append([el])
    return gruppen


def _teile_ersetzen(teile: list, stellen: list) -> list:
    """Stellen eines Textes, der ueber mehrere Teile verteilt steht (Fettdruck
    mitten im Namen). Von hinten ersetzt – die Laengen davor bleiben gueltig."""
    neu = list(teile)
    for a, e, ph in reversed(stellen):
        von, erster = 0, True
        for i, alt in enumerate(teile):
            bis = von + len(alt)
            if von < e and bis > a:
                neu[i] = neu[i][:max(0, a - von)] + (ph if erster else "") + neu[i][max(0, e - von):]
                erster = False
            von = bis
    return neu


def _gruppe_ersetzen(gruppe: list, stellen: list) -> None:
    alt = [el.text or "" for el in gruppe]
    for el, vor, t in zip(gruppe, alt, _teile_ersetzen(alt, stellen)):
        if t == vor:
            continue
        el.text = t
        if "drawingml" not in el.tag and _ort(el) in ("t", "delText"):
            el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _spaltenkoepfe(daten: bytes, s: _Schwaerzer) -> None:
    """Excel-Zellen unter einem Personen-Kopf vormerken."""
    import openpyxl  # noqa: PLC0415
    try:
        wb = openpyxl.load_workbook(io.BytesIO(daten), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return
    try:
        for ws in wb.worksheets:
            kopf, spalten = [], set()
            for nr, z in enumerate(ws.iter_rows(values_only=True)):
                if nr < 10 and not spalten:
                    kopf.append(z)
                    spalten = _personenspalten(kopf)
                    continue
                if not spalten:
                    break
                for i in spalten:
                    if i < len(z) and isinstance(z[i], str):
                        s.person(z[i])
    finally:
        wb.close()


_XML_TEILE = re.compile(
    r"^(?:word|ppt|xl)/(?!theme/|_rels/|fonts/|media/|styles|settings|webSettings|fontTable).*\.xml$|"
    r"^docProps/(?:core|app|custom)\.xml$")
_KERN_FELDER = {"title", "subject", "description", "keywords", "category", "Company", "Manager"}


async def _ooxml(daten: bytes, s: _Schwaerzer, tiefe: int) -> bytes:
    from lxml import etree  # noqa: PLC0415
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    quelle = _zip_oeffnen(daten)
    baeume: dict = {}

    def lesen():
        for info in quelle.infolist():
            if _XML_TEILE.match(info.filename):
                baeume[info.filename] = etree.fromstring(quelle.read(info), parser)
        if any(n.startswith("xl/worksheets/") for n in baeume):
            _spaltenkoepfe(daten, s)
    try:
        await asyncio.to_thread(lesen)
    except etree.XMLSyntaxError as e:
        raise Unpruefbar("Datei ist beschädigt") from e

    gruppen: list = []
    attribute: list = []            # (element, attributname)
    for name, wurzel in baeume.items():
        if name.startswith("docProps/"):
            gruppen += [[el] for el in wurzel.iter() if _ort(el) in _KERN_FELDER and el.text]
            continue
        gruppen += _xml_gruppen(wurzel)
        if "pivotCache" in name:
            attribute += [(el, "v") for el in wurzel.iter() if _ort(el) == "s" and el.get("v")]
        elif name.startswith("xl/tables/"):
            attribute += [(el, "name") for el in wurzel.iter()
                          if _ort(el) == "tableColumn" and el.get("name")]
    for g in gruppen:
        s.sammeln("".join(el.text or "" for el in g))
    for el, a in attribute:
        s.sammeln(el.get(a))
    # Eingebettete Bilder und Dateien zuerst: was dort steht, wird auch im Text ersetzt.
    neue_teile: dict = {}
    for info in quelle.infolist():
        endung = info.filename.rsplit(".", 1)[-1].lower()
        if "/media/" in info.filename and endung in BILDER:
            alt = quelle.read(info)
            neu = await _bild(alt, s, endung)
            if neu is not alt:
                neue_teile[info.filename] = neu
        elif "/embeddings/" in info.filename:
            if endung not in OOXML:
                raise Unpruefbar("eingebettetes Objekt lässt sich nicht lesen")
            alt = quelle.read(info)
            neu = await _nach_format(alt, endung, s, tiefe + 1)
            if neu is not alt:
                neue_teile[info.filename] = neu
    await s.erkennen()

    geaendert = set()
    for g in gruppen:
        st = s.stellen("".join(el.text or "" for el in g))
        if st:
            _gruppe_ersetzen(g, st)
            geaendert.add(id(g[0].getroottree().getroot()))
    for el, a in attribute:
        neu = s.ersetzen(el.get(a))
        if neu != el.get(a):
            el.set(a, neu)
            geaendert.add(id(el.getroottree().getroot()))
    for name, wurzel in baeume.items():
        if id(wurzel) in geaendert:
            neue_teile[name] = etree.tostring(wurzel, xml_declaration=True, encoding="UTF-8",
                                              standalone=True)
    # Mail-Verweise tragen die Adresse in den Beziehungen, nicht im Text.
    for info in quelle.infolist():
        if info.filename.endswith(".rels"):
            roh = quelle.read(info).decode("utf-8", "replace")
            neu = re.sub(r'(Target=")(mailto:|tel:)([^"]*)(")',
                         lambda m: m.group(0) if not _verweis_treffer(m.group(3), s)
                         else m.group(1) + "about:blank" + m.group(4), roh)
            if neu != roh:
                neue_teile[info.filename] = neu.encode("utf-8")
    if not neue_teile:
        return daten
    return _zip_schreiben(quelle, neue_teile)


def _verweis_treffer(ziel: str, s: _Schwaerzer) -> bool:
    ziel = html.unescape(ziel).split("?")[0]
    funde = [t for t in anonymisierer.regeln.finden(ziel, anonymisierer.einstellungen()["kategorien"])
             if t.art == anonymisierer.GEHEIM or not s.tresor.behalten(ziel, t.start, t.ende, t.art)]
    return bool(funde or s.tresor._bekannte(ziel))


# ── ZIP ────────────────────────────────────────────────────────────────────

def _zip_oeffnen(daten: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(daten))
    except zipfile.BadZipFile as e:
        raise Unpruefbar("Datei ist beschädigt") from e
    if sum(i.file_size for i in z.infolist()) > MAX_ENTPACKT:
        raise Unpruefbar("entpackt zu groß")
    if any(i.flag_bits & 1 for i in z.infolist()):
        raise Unpruefbar("mit Kennwort geschützt")
    return z


def _zip_schreiben(quelle: zipfile.ZipFile, neu: dict, namen: dict | None = None) -> bytes:
    aus = io.BytesIO()
    with zipfile.ZipFile(aus, "w", zipfile.ZIP_DEFLATED) as z:
        for info in quelle.infolist():
            ziel = zipfile.ZipInfo((namen or {}).get(info.filename, info.filename), info.date_time)
            ziel.compress_type = info.compress_type
            ziel.external_attr = info.external_attr
            z.writestr(ziel, neu.get(info.filename, quelle.read(info)))
    return aus.getvalue()


async def _archiv(daten: bytes, s: _Schwaerzer, tiefe: int) -> bytes:
    quelle = _zip_oeffnen(daten)
    neu = {}
    for info in quelle.infolist():
        if info.is_dir():
            continue
        alt = quelle.read(info)
        erg = await _nach_format(alt, info.filename.rsplit(".", 1)[-1].lower(), s, tiefe + 1)
        if erg is not alt:
            neu[info.filename] = erg
    for info in quelle.infolist():
        s.sammeln(info.filename)
    await s.erkennen()
    namen = {i.filename: re.sub(r"[«»]", "", s.ersetzen(i.filename)) for i in quelle.infolist()}
    if not neu and all(k == v for k, v in namen.items()):
        return daten
    return _zip_schreiben(quelle, neu, namen)


# ── Bilder und PDF ─────────────────────────────────────────────────────────

def _boxen(woerter: list, s: _Schwaerzer, text: str, spannen: list, abschnitte: list) -> list:
    from backend import anonymisieren  # noqa: PLC0415
    stellen = s.stellen(text)
    if not stellen:
        return []
    markiert = set(anonymisieren.treffer_zuordnen(
        spannen, [{"start": a, "end": e} for a, e, _ph in stellen]))
    return anonymisieren.balken(woerter, abschnitte, markiert)


def _schwaerzen(img, boxen: list):
    from PIL import ImageDraw  # noqa: PLC0415
    neu = img.convert("RGB")
    d = ImageDraw.Draw(neu)
    for l, t, r, b in boxen:
        d.rectangle([l - 2, t - 2, r + 2, b + 2], fill=(0, 0, 0))
    return neu


def _lesen(img, ordner: Path) -> tuple:
    """Texterkennung: ``(woerter, text, spannen, abschnitte)``."""
    from backend import anonymisieren  # noqa: PLC0415
    datei = ordner / "bild.png"
    img.convert("RGB").save(datei)
    woerter = anonymisieren._ocr(datei, ordner)
    return (woerter, *anonymisieren.zeilen_bilden(woerter))


async def _bild(daten: bytes, s: _Schwaerzer, endung: str) -> bytes:
    from PIL import Image, ImageSequence, UnidentifiedImageError  # noqa: PLC0415

    def laden():
        img = Image.open(io.BytesIO(daten))
        n = getattr(img, "n_frames", 1)
        if s.bilder + n > MAX_BILDER:
            raise Unpruefbar(f"mehr als {MAX_BILDER} Bilder")
        s.bilder += n
        rahmen, gesehen = [], {}
        with tempfile.TemporaryDirectory(prefix="jarvis-anon-") as tmp:
            for f in ImageSequence.Iterator(img):
                b = f.convert("RGBA")
                h = hashlib.sha256(b.tobytes()).digest()
                if h not in gesehen:
                    gesehen[h] = _lesen(b, Path(tmp))
                rahmen.append((b, gesehen[h], f.info.get("duration", 100)))
        return img, rahmen
    try:
        img, rahmen = await asyncio.to_thread(laden)
    except (UnidentifiedImageError, OSError, SyntaxError) as e:
        raise Unpruefbar("Bild lässt sich nicht lesen") from e
    for _b, (_w, text, *_r), _d in rahmen:
        s.sammeln(text)
    await s.erkennen()
    boxen = [_boxen(w, s, text, sp, ab) for _b, (w, text, sp, ab), _d in rahmen]
    if not any(boxen):
        return daten

    def malen():
        neu = [_schwaerzen(b, bx) if bx else b.convert("RGB") for (b, _l, _d), bx in zip(rahmen, boxen)]
        aus = io.BytesIO()
        fmt = {"jpg": "JPEG", "jpeg": "JPEG", "tif": "TIFF"}.get(endung, endung.upper())
        if len(neu) > 1:
            neu[0].save(aus, format=fmt, save_all=True, append_images=neu[1:],
                        duration=[d for _b, _l, d in rahmen], loop=img.info.get("loop", 0))
        else:
            neu[0].save(aus, format=fmt)
        return aus.getvalue()
    return await asyncio.to_thread(malen)


async def _pdf(daten: bytes, s: _Schwaerzer) -> bytes:
    import pdfplumber  # noqa: PLC0415
    import pypdfium2 as pdfium  # noqa: PLC0415
    fak = PDF_DPI / 72.0

    def lesen():
        from backend import anonymisieren  # noqa: PLC0415
        seiten = []
        dok = pdfium.PdfDocument(daten)
        try:
            with pdfplumber.open(io.BytesIO(daten)) as pdf, \
                    tempfile.TemporaryDirectory(prefix="jarvis-anon-") as tmp:
                extra = " ".join(str(v) for v in (pdf.metadata or {}).values() if isinstance(v, str))
                for nr, seite in enumerate(pdf.pages):
                    woerter = [{"text": w["text"], "l": w["x0"] * fak, "t": w["top"] * fak,
                                "w": (w["x1"] - w["x0"]) * fak, "h": (w["bottom"] - w["top"]) * fak}
                               for w in seite.extract_words()]
                    lagen = [(woerter, *anonymisieren.zeilen_bilden(woerter))]
                    # Bilder auf der Seite oder gar kein Text: zusaetzlich Texterkennung.
                    if seite.images or not woerter:
                        s.bilder += 1
                        if s.bilder > MAX_BILDER:
                            raise Unpruefbar(f"mehr als {MAX_BILDER} Seiten mit Bildern")
                        lagen.append(_lesen(dok[nr].render(scale=fak).to_pil(), Path(tmp)))
                    seiten.append(lagen)
                    seite.close()
        finally:
            dok.close()
        return seiten, extra
    try:
        seiten, extra = await asyncio.to_thread(lesen)
    except Unpruefbar:
        raise
    except Exception as e:  # noqa: BLE001 - Kennwortschutz, defekte Datei
        raise Unpruefbar("PDF lässt sich nicht lesen") from e
    for lagen in seiten:
        for _w, text, *_r in lagen:
            s.sammeln(text)
    s.sammeln(extra)
    await s.erkennen()
    boxen = [[b for w, text, sp, ab in lagen for b in _boxen(w, s, text, sp, ab)] for lagen in seiten]
    if not any(boxen) and not s.stellen(extra):
        return daten

    def bauen():
        alt, neu = pdfium.PdfDocument(daten), pdfium.PdfDocument.new()
        try:
            for nr, bx in enumerate(boxen):
                if not bx:
                    neu.import_pages(alt, [nr])
                    continue
                breite, hoehe = alt[nr].get_size()
                bild = _schwaerzen(alt[nr].render(scale=fak).to_pil(), bx)
                puffer = io.BytesIO()
                bild.save(puffer, format="JPEG", quality=88)
                puffer.seek(0)
                seite = neu.new_page(breite, hoehe)
                obj = pdfium.PdfImage.new(neu)
                obj.load_jpeg(puffer, pages=[seite], inline=True)
                obj.set_matrix(pdfium.PdfMatrix().scale(breite, hoehe))
                seite.insert_obj(obj)
                seite.gen_content()
            aus = io.BytesIO()
            neu.save(aus)
            return aus.getvalue()
        finally:
            neu.close()
            alt.close()
    return await asyncio.to_thread(bauen)


# ── Verteiler ──────────────────────────────────────────────────────────────

async def _nach_format(daten: bytes, endung: str, s: _Schwaerzer, tiefe: int = 0) -> bytes:
    """Neue Fassung – oder DASSELBE Objekt, wenn nichts zu ersetzen war."""
    if tiefe > TIEFE_MAX:
        raise Unpruefbar("zu tief verschachtelt")
    if endung in OOXML:
        return await _ooxml(daten, s, tiefe)
    if endung == "pdf":
        return await _pdf(daten, s)
    if endung in BILDER:
        return await _bild(daten, s, endung)
    if endung in TABELLEN:
        return await _tabelle(daten, s, "\t" if endung == "tsv" else "")
    if endung == "json":
        return await _json(daten, s)
    if endung in AUSZEICHNUNG:
        return await _auszeichnung(daten, s)
    if endung == "zip":
        return await _archiv(daten, s, tiefe)
    if endung in TEXTFORMATE or (b"\x00" not in daten[:4096] and _ist_text(daten)):
        return await _text(daten, s)
    raise Unpruefbar("Dateityp lässt sich nicht prüfen")


def _ist_text(daten: bytes) -> bool:
    try:
        daten[:200_000].decode("utf-8")
        return True
    except UnicodeDecodeError as e:
        return e.start > 199_990


async def schuetzen(name: str, daten: bytes, empfaenger: str = "", tresor=None) -> Ergebnis:
    """Datei pruefen und ersetzen. Wirft nie: Fehler = ``unpruefbar``."""
    t = tresor or anonym_ausgang.lauf_tresor(empfaenger)
    vorher = dict(t.benutzt)
    endung = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    try:
        if len(daten) > MAX_BYTES:
            raise Unpruefbar("Datei zu groß")
        neu = await asyncio.wait_for(_nach_format(daten, endung, _Schwaerzer(t)), FRIST_S)
    except Unpruefbar as e:
        return Ergebnis("unpruefbar", daten, grund=str(e))
    except asyncio.TimeoutError:
        return Ergebnis("unpruefbar", daten, grund="Prüfung dauerte zu lange")
    except anonymisierer.AnonymFehler:
        return Ergebnis("unpruefbar", daten, grund="Namenserkennung ist gerade nicht verfügbar")
    except Exception as e:  # noqa: BLE001 - fail-closed, der Aufrufer entscheidet
        print(f"[Anonymisierer] Export-Pruefung ({endung}) fehlgeschlagen: {type(e).__name__}: "
              f"{str(e)[:160]}", flush=True)
        return Ergebnis("unpruefbar", daten, grund="Prüfung fehlgeschlagen")
    if neu is daten:
        return Ergebnis("sauber", daten)
    arten: dict = {}
    for wert, art in t.benutzt.items():
        if wert not in vorher:
            arten[art] = arten.get(art, 0) + 1
    return Ergebnis("ersetzt", neu, arten=arten or t.arten())


# ── E-Mail-Anhaenge ────────────────────────────────────────────────────────

async def anhaenge_pruefen(roh, benutzer: str, empfaenger: str = "") -> tuple:
    """``({art: anzahl}, ungeprueft)`` fuer die Karte. Eine Datei, die sich nicht
    laden laesst, meldet das Werkzeug selbst – sie zaehlt hier nicht."""
    if roh in (None, "", []) or anonym_ausgang.nichts_eingelesen():
        return {}, False
    from backend import mail_anhang
    try:
        dateien = await asyncio.to_thread(mail_anhang.laden, roh, benutzer)
    except Exception:  # noqa: BLE001
        return {}, False
    t = anonym_ausgang.lauf_tresor(empfaenger)
    offen = False
    for eintrag in dateien:
        offen |= (await schuetzen(str(eintrag[0]), eintrag[1], tresor=t)).status == "unpruefbar"
    return t.arten(), offen


async def anhaenge_schuetzen(dateien: list, empfaenger: str = "") -> list:
    """Anhaenge anonymisiert; ``AnonymFehler``, wenn einer nicht pruefbar ist –
    dann geht die Nachricht nicht hinaus."""
    if not dateien or anonym_ausgang.nichts_eingelesen():
        return dateien
    t = anonym_ausgang.lauf_tresor(empfaenger)
    raus = []
    for eintrag in dateien:
        erg = await schuetzen(str(eintrag[0]), eintrag[1], tresor=t)
        if erg.status == "unpruefbar":
            raise anonymisierer.AnonymFehler(
                f"Nicht gesendet: Der Anhang {eintrag[0]} lässt sich nicht anonymisieren ({erg.grund}).")
        raus.append((eintrag[0], erg.daten, *eintrag[2:]))
    return raus


# ── Chat als PDF (entsteht im Browser) ─────────────────────────────────────

async def verlauf_schuetzen(gruppen: list, koepfe: list, getippt: str, benutzer: str,
                            anonym=None, sensibel: bool = False) -> dict:
    """Textstuecke eines Verlaufs fuer den PDF-Export im Browser.

    ``gruppen``: je Absatz/Zelle die Liste seiner Textstuecke, ``koepfe``: dazu
    der Spaltenkopf oder ``""``, ``getippt``: die Nachrichten des Benutzers
    (bleiben lesbar). ``anonym`` ist der Chat-Schalter; ob er gilt, entscheidet
    ``entscheiden`` – vorgeschrieben schlaegt ihn."""
    from backend import agent
    z = anonymisierer.entscheiden(anonym, sensibel)
    if not z["aktiv"] or not z["an"]:
        return {"modus": anonym_ausgang.AUS}
    m1 = agent._benutzer_eingabe_cv.set({"text": getippt, "verlauf": None})
    m2 = agent._fremdtext_cv.set({"gruende": set(), "eingelesen": True})
    try:
        with anonymisierer.lauf(anonym, sensibel=sensibel, benutzer=benutzer, kanal="export"):
            s = _Schwaerzer(anonym_ausgang.lauf_tresor())
            ganz = ["".join(g) for g in gruppen]
            for t, kopf in zip(ganz, koepfe):
                s.sammeln(t)
                if kopf and _KOPF_PERSON.match(kopf.strip().rstrip(":")):
                    s.person(t)
            await s.erkennen()
            neu = [_teile_ersetzen(g, s.stellen(t)) for g, t in zip(gruppen, ganz)]
            arten = s.tresor.arten()
    finally:
        agent._fremdtext_cv.reset(m2)
        agent._benutzer_eingabe_cv.reset(m1)
    return {"modus": anonym_ausgang.IMMER if z["gesperrt"] else anonym_ausgang.FRAGE,
            "arten": arten, "gruppen": neu if arten else []}


# ── Auslieferung im Chat ───────────────────────────────────────────────────

async def ausliefern(pfad: Path, name: str) -> Hinweis:
    """Vor dem Anzeigen einer erzeugten Datei: pruefen, ggf. fragen, ersetzen.

    ``pfad`` ist die Capability-Datei in ``data/documents``; sie wird an Ort und
    Stelle ersetzt bzw. bei Verweigerung geloescht. Die Wahl des Benutzers gilt
    fuer alle Dateien dieses Auftrags.

    An Ort und Stelle NUR, was dieser Auftrag erzeugt hat. WARUM (DEV
    2026-12-22): eine Antwort nannte eine schon im Klartext gelieferte Datei
    noch einmal – das Original beim Benutzer wurde ueberschrieben, eine
    Ablehnung haette es geloescht. Schon Ausgegebenes bleibt, wie es ist;
    Aelteres ohne Vermerk geht als Kopie hinaus."""
    m = anonym_ausgang.modus()
    if m == anonym_ausgang.AUS or anonym_ausgang.nichts_eingelesen():
        return Hinweis(True)
    pfad = Path(pfad)
    from backend import documents
    if await asyncio.to_thread(documents.ausgegeben, pfad.name):
        return Hinweis(True)
    try:
        aelter = _aelter_als_auftrag(pfad)
        daten = await asyncio.to_thread(pfad.read_bytes)
    except OSError:
        return Hinweis(True)          # keine Datei, nichts herauszugeben
    erg = await schuetzen(name, daten)
    if erg.status == "sauber":
        return Hinweis(True)
    wahl = "ausblenden"
    if m == anonym_ausgang.FRAGE:
        lf = anonymisierer.aktueller()
        wahl = getattr(lf, "export_wahl", None)
        if wahl is None or (wahl == "ausblenden" and erg.status == "unpruefbar"):
            from backend import wirkung
            wahl = await wirkung.export_fragen(name, erg.arten, erg.grund)
            if lf is not None and wahl in ("ausblenden", "klartext"):
                lf.export_wahl = wahl
    if wahl == "klartext":
        print(f"[Anonymisierer] Export {pfad.suffix}: auf Wunsch im Klartext", flush=True)
        return Hinweis(True)
    if wahl == "ausblenden" and erg.status == "ersetzt":
        neu = ""
        try:
            if aelter:
                neu = f"{secrets.token_hex(16)}__{pfad.name.split('__', 1)[-1]}"
                await asyncio.to_thread(_ersetzen, pfad, erg.daten, pfad.with_name(neu))
            else:
                await asyncio.to_thread(_ersetzen, pfad, erg.daten)
        except OSError as e:
            print(f"[Anonymisierer] Export {pfad.suffix} nicht ersetzbar: {e}", flush=True)
            if not aelter:
                await asyncio.to_thread(_loeschen, pfad)
            return Hinweis(False, f"⚠️ {name} wurde nicht bereitgestellt: "
                                  "die anonymisierte Fassung ließ sich nicht speichern.")
        n = sum(erg.arten.values())
        print(f"[Anonymisierer] Export {pfad.suffix}: {n} Angaben ersetzt "
              f"({', '.join(sorted(erg.arten))})", flush=True)
        return Hinweis(True, f"🔒 {name}: personenbezogene Angaben wurden anonymisiert.", neu)
    if not aelter:
        await asyncio.to_thread(_loeschen, pfad)
    if wahl == "ausblenden":
        return Hinweis(False, f"⚠️ {name} wurde nicht bereitgestellt: die Datei lässt sich nicht "
                              f"anonymisieren ({erg.grund}).")
    return Hinweis(False, f"⚠️ {name} wurde auf Ihren Wunsch nicht bereitgestellt.")


def _aelter_als_auftrag(pfad: Path) -> bool:
    """Lag die Datei schon vor diesem Auftrag da? Gemessen an der ctime – die
    mtime uebernimmt das Einsammeln von der Quelle. Ohne Lauf: ja (Kopie).
    Die Zugabe deckt den groberen Takt der Dateizeiten."""
    lf = anonymisierer.aktueller()
    return lf is None or pfad.stat().st_ctime + 0.05 < lf.beginn


def _ersetzen(pfad: Path, daten: bytes, ziel: Path | None = None) -> None:
    neu = pfad.with_name(pfad.name + ".anon")
    modus = pfad.stat().st_mode & 0o777
    neu.write_bytes(daten)
    neu.chmod(modus)
    neu.replace(ziel or pfad)


def _loeschen(pfad: Path) -> None:
    try:
        pfad.unlink()
    except OSError as e:
        print(f"[Anonymisierer] zurueckgehaltene Datei nicht loeschbar: {pfad.name}: {e}", flush=True)
