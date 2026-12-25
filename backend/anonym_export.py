r"""Erzeugte Dateien und E-Mail-Anhaenge anonymisieren (Export).

Regel und Umfang stehen in ``anonym_ausgang``; hier steht, WIE eine Datei
geprueft und ersetzt wird. Drei Aufrufer: ``agent._deliver_docs`` (jede Datei,
die Jarvis im Chat ausliefert, gleich ob von einem Werkzeug oder einem
Shell-Skript erzeugt), ``agent._dateien_schuetzen`` (Laeufe ohne Chat: Kacheln
SAP/VEMAS, Messenger, Cron) und die Mail-Werkzeuge (Anhaenge).

* Word, Excel, PowerPoint: am XML der Datei, absatz- bzw. zellenweise ueber
  Formatgrenzen hinweg. Eingebettete Bilder und Dateien werden mitgeprueft,
  ebenso Blattnamen, Texte in Formeln, Kopfzeilen, Autoren und Bildbeschreibungen.
* Text, CSV, JSON, HTML, SVG …: am Text. RTF an den entschluesselten Zeichen
  (``\'f6`` ist ein "ö"). Steht ein Name nur VERSCHLUESSELT da (``\u00f6``,
  ``=C3=B6``, E-Mail-Dateien), wird die Datei zurueckgehalten.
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

TEXTFORMATE = {"txt", "md", "yaml", "yml", "ics", "vcf", "sql", "log"}
TABELLEN = {"csv", "tsv"}
AUSZEICHNUNG = {"html", "htm", "xml", "svg"}
MAILDATEIEN = {"eml", "mht", "mhtml"}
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
        self.verdeckt: list = []      # (Text, entschluesselte Fassung)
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

    def autor(self, text: str) -> None:
        """Feld, das per Definition eine Person nennt (Kommentar-Autor,
        "zuletzt geaendert von") – auch in Anmeldeform ("max.muster")."""
        t = (text or "").strip()
        if len(t) < 2 or t.casefold() in _KEINE_AUTOREN or t.casefold() == _firma():
            return
        self.person(text)
        self.ganz[text] = "PERSON"

    def sammeln_verdeckt(self, text: str) -> None:
        """Wie ``sammeln``; dazu die Fassung mit aufgeloesten Zeichenschreibweisen."""
        self.sammeln(text)
        klar = _entschluesselt(text)
        if klar != text:
            self.sammeln(klar)
            self.verdeckt.append((text, klar))

    def verdeckt_pruefen(self) -> None:
        """Nach ``erkennen``: eine Angabe, die nur entschluesselt lesbar ist,
        laesst sich an Ort und Stelle nicht sicher ersetzen."""
        for text, klar in self.verdeckt:
            for a, e, _ph in self.stellen(klar):
                if klar.count(klar[a:e]) > text.count(klar[a:e]):
                    raise Unpruefbar("Angaben stehen in verschlüsselter Schreibweise in der Datei")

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
        await anonym_ausgang.fehlgriffe_vergessen(self.tresor, {t: self.funde[t] for t in texte})
        for t, funde in list(self.funde.items()):
            for f in funde:
                if f.art == "PERSON" and t[f.start:f.ende] in self.tresor.verworfen:
                    continue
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


# Namen, die Programme als Autor eintragen.
_KEINE_AUTOREN = {"openpyxl", "xlsxwriter", "python-docx", "python-pptx", "libreoffice", "jarvis",
                  "steve canny",        # Autor von python-pptx, steht in dessen Standarddatei
                  "microsoft office user", "microsoft office", "autor", "author", "user", "unknown",
                  "unbekannt", "benutzer", "administrator", "admin", "windows user", "word", "excel"}


def _firma() -> str:
    """Firmenname aus dem Branding: die Hausvorlage traegt ihn als Autor ein."""
    try:
        from backend.config import config
        st = (config.get_skill_states() or {}).get("branding") or {}
        return str((st.get("config") or {}).get("company_name") or "").strip().casefold()
    except Exception:  # noqa: BLE001
        return ""


# ── Text, Tabellen, JSON, HTML ─────────────────────────────────────────────

_ESC_RE = re.compile(r"\\u\{([0-9a-fA-F]{1,6})\}|\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})|"
                     r"((?:=[89A-Fa-f][0-9A-Fa-f])+)|((?:%[89A-Fa-f][0-9A-Fa-f])+)|(%20)|(=\r?\n)")


def _entschluesselt(text: str) -> str:
    """Zeichenschreibweisen aufloesen: ``\\u00f6``, ``\\xf6``, ``=C3=B6``,
    ``%C3%B6``, ``&ouml;`` – nur zum Erkennen, nie zum Zurueckschreiben."""
    def eins(m: re.Match) -> str:
        zahl = m.group(1) or m.group(2) or m.group(3)
        if zahl:
            n = int(zahl, 16)
            return chr(n) if n < 0x110000 and not 0xD800 <= n <= 0xDFFF else "\ufffd"
        if m.group(6):
            return " "
        if m.group(7):
            return ""
        roh = bytes.fromhex(re.sub("[=%]", "", m.group(4) or m.group(5)))
        try:
            return roh.decode("utf-8")
        except UnicodeDecodeError:
            return roh.decode("cp1252", "replace")
    return html.unescape(_ESC_RE.sub(eins, text))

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


async def _text(daten: bytes, s: _Schwaerzer, tiefe: int = 0) -> bytes:
    if _KOPFZEILE_RE.match(daten) and _MAILKOPF_RE.search(daten[:65536]):
        return await _maildatei(daten, s, tiefe)
    text, kod = _dekodieren(daten)
    teile = _abschnitte(text)
    for t in teile:
        s.sammeln_verdeckt(t)
    await s.erkennen()
    s.verdeckt_pruefen()
    neu = "".join(s.ersetzen(t) for t in teile)
    return daten if neu == text else _kodieren(neu, kod)


_KOPFZEILE_RE = re.compile(rb"\s*[A-Za-z][\w\-]*:[ \t]*\S")
_MAILKOPF_RE = re.compile(
    rb"^Content-Transfer-Encoding:[ \t]*(?:base64|quoted-printable)", re.IGNORECASE | re.MULTILINE)


async def _maildatei(daten: bytes, s: _Schwaerzer, tiefe: int = 0) -> bytes:
    """E-Mail als Datei (EML, MHT): Text und Anhaenge stehen darin verschluesselt.
    Nur geprueft, nicht umgeschrieben – mit Fund wird sie zurueckgehalten."""
    import email  # noqa: PLC0415
    from email import policy  # noqa: PLC0415
    # Leerzeilen davor machten den ganzen Kopf zum Text – samt base64-Rumpf.
    n = email.message_from_bytes(daten.lstrip(b"\xef\xbb\xbf \t\r\n"), policy=policy.default)
    texte = []
    for teil in n.walk():
        for feld in ("From", "To", "Cc", "Bcc", "Reply-To", "Sender", "Subject"):
            if teil[feld]:
                texte.append(str(teil[feld]))
        if teil.is_multipart():
            continue
        inhalt = teil.get_payload(decode=True) or b""
        name = teil.get_filename() or ""
        if name:
            texte.append(name)
        endung = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if teil.get_content_type() == "text/html":
            endung = "html"
        if teil.get_content_maintype() == "text" and endung != "html":
            kod = teil.get_content_charset() or "utf-8"
            try:
                texte += _abschnitte(inhalt.decode(kod, "replace"))
            except LookupError:
                texte += _abschnitte(inhalt.decode("latin-1"))
        elif inhalt:
            endung = endung or teil.get_content_subtype().lower()
            if await _nach_format(inhalt, endung, s, tiefe + 1) is not inhalt:
                raise Unpruefbar("E-Mail-Datei enthält personenbezogene Angaben")
    for t in texte:
        s.sammeln(t)
    await s.erkennen()
    if any(s.stellen(t) for t in texte):
        raise Unpruefbar("E-Mail-Datei enthält personenbezogene Angaben")
    return daten


# ── RTF ────────────────────────────────────────────────────────────────────

_RTF_RE = re.compile(rb"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z'])|([{}])|[\r\n]+|"
                     rb"([^\\{}\r\n]+)")
_RTF_STUMM = {b"fonttbl", b"colortbl", b"stylesheet", b"listtable", b"listoverridetable", b"rsidtbl",
              b"generator", b"themedata", b"colorschememapping", b"latentstyles", b"datastore",
              b"xmlnstbl", b"mmathPr"}
_RTF_BILD = {b"pict", b"objdata", b"bin"}
_RTF_GRENZE = {b"par", b"line", b"cell", b"nestcell", b"row", b"nestrow", b"sect", b"page", b"column"}
_RTF_AUTOR = {b"author", b"operator", b"manager", b"atnauthor", b"atnid"}
_RTF_ZIEL = _RTF_AUTOR | {b"title", b"subject", b"keywords", b"doccomm", b"company", b"category",
                          b"header", b"headerl", b"headerr", b"headerf", b"footer", b"footerl",
                          b"footerr", b"footerf", b"footnote", b"annotation", b"fldinst", b"fldrslt"}
_RTF_ZEICHEN = {b"tab": "\t", b"emdash": "—", b"endash": "–", b"lquote": "‘", b"rquote": "’",
                b"ldblquote": "“", b"rdblquote": "”", b"bullet": "•", b"emspace": " ",
                b"enspace": " ", b"qmspace": " "}


def _rtf_lesen(daten: bytes) -> list:
    """``[(ist_autor, [[start, ende, text], …]), …]``: Absaetze mit den Stellen
    ihrer Textstuecke in der Datei."""
    m = re.search(rb"\\ansicpg(\d+)", daten[:4000])
    kod = f"cp{int(m.group(1))}" if m else "cp1252"
    try:
        b"".decode(kod)
    except LookupError:
        kod = "cp1252"
    absaetze, akt, autor = [], [], False
    stapel, stumm, uc, weg = [], False, 1, 0
    roh = None                  # laufende Bytefolge [start, ende, bytes]

    def folge_zu():
        nonlocal roh
        if roh is not None:
            akt.append([roh[0], roh[1], bytes(roh[2]).decode(kod, "replace")])
            roh = None

    def absatz_zu():
        nonlocal akt
        folge_zu()
        if akt:
            absaetze.append((autor, akt))
            akt = []

    for t in _RTF_RE.finditer(daten):
        wort, zahl, hexa, zeichen, klammer, text = t.groups()
        a, e = t.span()
        if klammer == b"{":
            stapel.append((stumm, uc, autor))
            weg = 0
        elif klammer == b"}":
            if stapel:
                alt = stapel.pop()
                if alt[2] != autor or alt[0] != stumm:
                    absatz_zu()
                stumm, uc, autor = alt
            weg = 0
        elif wort is not None:
            if wort in _RTF_BILD:
                raise Unpruefbar("eingebettetes Bild oder Objekt lässt sich nicht lesen")
            if wort in _RTF_STUMM:
                absatz_zu()
                stumm = True
            elif wort == b"uc":
                uc = max(0, int(zahl or 1))
            elif wort == b"ansicpg" or stumm:
                pass
            elif wort == b"u" and zahl is not None:
                folge_zu()
                n = int(zahl) % 65536
                akt.append([a, e, "\ufffd" if 0xD800 <= n <= 0xDFFF else chr(n)])
                weg = uc
                continue
            elif weg:
                weg -= 1
            elif wort in _RTF_GRENZE:
                absatz_zu()
            elif wort in _RTF_ZIEL:
                absatz_zu()
                autor = wort in _RTF_AUTOR
            elif wort in _RTF_ZEICHEN:
                folge_zu()
                akt.append([a, e, _RTF_ZEICHEN[wort]])
        elif stumm:
            continue
        elif hexa is not None:
            if weg:
                weg -= 1
                if akt and roh is None:
                    akt[-1][1] = e      # Ersatzzeichen gehoert zu ``\\uN``
                continue
            if roh is not None and roh[1] == a:
                roh[1] = e
                roh[2] += bytes.fromhex(hexa.decode())
            else:
                folge_zu()
                roh = [a, e, bytearray(bytes.fromhex(hexa.decode()))]
        elif zeichen is not None:
            if weg:
                weg -= 1
            elif zeichen in b"\\{}~_":
                folge_zu()
                akt.append([a, e, {b"~": " ", b"_": "-"}.get(zeichen, zeichen.decode())])
            elif zeichen in b"\r\n":
                absatz_zu()
        elif text is not None:
            if weg:
                n = min(weg, len(text))
                weg -= n
                if akt and roh is None:
                    akt[-1][1] = a + n
                a, text = a + n, text[n:]
                if not text:
                    continue
            folge_zu()
            akt.append([a, e, text.decode(kod, "replace")])
    absatz_zu()
    return absaetze


def _rtf_text(text: str) -> bytes:
    aus = []
    for z in text:
        if z in "\\{}":
            aus.append("\\" + z)
        elif ord(z) < 128:
            aus.append(z)
        else:
            for n in memoryview(z.encode("utf-16-le")).cast("H"):
                aus.append("{\\uc1\\u%d?}" % (n if n < 32768 else n - 65536))
    return "".join(aus).encode("ascii")


async def _rtf(daten: bytes, s: _Schwaerzer) -> bytes:
    if not daten.lstrip().startswith(b"{\\rtf"):
        return await _text(daten, s)
    absaetze = await asyncio.to_thread(_rtf_lesen, daten)
    for autor, teile in absaetze:
        t = "".join(x[2] for x in teile)
        s.sammeln(t)
        if autor:
            s.autor(t)
    await s.erkennen()
    stuecke, pos = [], 0
    for _autor, teile in absaetze:
        alt = [x[2] for x in teile]
        st = s.stellen("".join(alt))
        if not st:
            continue
        for (a, e, vor), t in zip(teile, _teile_ersetzen(alt, st)):
            if t == vor:
                continue
            neu = _rtf_text(t)
            # Rest eines ersetzten ``\\'f6``: ohne Leerzeichen verschmoelze er mit
            # dem Steuerwort davor (``\\b`` + "rg").
            if neu[:1].isalnum() and daten[a:a + 1] == b"\\" and daten[a - 1:a].isalnum():
                neu = b" " + neu
            stuecke += [daten[pos:a], neu]
            pos = e
    return daten if not stuecke else b"".join(stuecke) + daten[pos:]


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


_TAG_RE = re.compile(r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<[^<>]*>", re.DOTALL)
_ROH_RE = re.compile(r"<(script|style)\b[^<>]*>", re.IGNORECASE)
_ROH_ENDE = {n: re.compile("</" + n, re.IGNORECASE) for n in ("script", "style")}
# Kommentare ZUERST: ein Apostroph darin ("it's") verschoebe sonst jede folgende
# Zeichenkette. Possessiv, und eine NICHT geschlossene Zeichenkette ist auch ein
# Treffer (Folgegruppe): sonst liest die Suche ab jedem Anfuehrungszeichen neu.
_SKRIPT_RE = re.compile(
    r'//[^\n]*+|/\*.*?(?:\*/|\Z)|'
    # regulaerer Ausdruck: ein Anfuehrungszeichen darin beginnt keinen Text
    r'(?:(?<=[(,=:\[!&|?{};])|(?<=return))[ \t]*+/(?:[^/\\\[\n]++|\\.?|\[(?:[^\]\\\n]++|\\.?)*+\]?)*+/?|'
    r'"((?:[^"\\\n]++|\\.?)*+)(?:"|((?=\n)|\Z))|'
    r"'((?:[^'\\\n]++|\\.?)*+)(?:'|((?=\n)|\Z))|`((?:[^`\\]++|\\.?)*+)(?:`|(\Z))", re.DOTALL)
_JS_ESC_RE = re.compile(r"\\(?:u\{([0-9a-fA-F]{1,6})\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|(\r?\n|.))",
                        re.DOTALL)
_JS_ZEICHEN = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0",
               "\n": "", "\r\n": ""}
_ATTR_RE = re.compile(r"""(?<![\w:.\-])([\w:.\-]+)(\s*=\s*)(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""")
# Diese Attribute tragen Text; alle anderen (in XML frei benannten) nur, wenn ihr
# Wert mehrere Woerter oder eine Adresse enthaelt.
_ATTR_TEXT = re.compile(r"(?:title|alt|aria-[\w\-]+|content|value|placeholder|label|summary|download|"
                        r"(?:xlink:)?href|data-[\w\-]+)", re.IGNORECASE)
_ATTR_TECHNIK = re.compile(r"(?:class|style|d|points|viewBox|transform|xmlns(?::.*)?|rel|sizes|srcset|"
                           r"font-family|stroke-\w+|[\w\-]*transform|values|keyTimes|sandbox|allow)",
                           re.IGNORECASE)


def _js_lesen(roh: str) -> str:
    def eins(m: re.Match) -> str:
        zahl = m.group(1) or m.group(2) or m.group(3)
        if zahl:
            n = int(zahl, 16)
            return chr(n) if n < 0x110000 else "\ufffd"
        return _JS_ZEICHEN.get(m.group(4), m.group(4))
    klar = _JS_ESC_RE.sub(eins, roh)
    # Zeichen jenseits von U+FFFF stehen als Paar da.
    return klar.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _js_schreiben(text: str, rand: str) -> str:
    if rand == "`":
        return text.replace("\\", "\\\\").replace("`", "\\`").replace("</", "<\\/")
    neu = json.dumps(text, ensure_ascii=False)[1:-1].replace("</", "<\\/")
    return neu if rand == '"' else neu.replace('\\"', '"').replace("'", "\\'")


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
            zu = _ROH_ENDE[r.group(1).lower()].search(text, pos)
            ende = zu.start() if zu else len(text)
            stuecke.append(("roh" if r.group(1).lower() == "script" else "tag", text[pos:ende]))
            pos = ende

    def ohne_bilder(t, fn):
        """Eingebettete Bilddaten (``data:``) bleiben, der Text daneben nicht."""
        aus, stelle = [], 0
        for m in _DATEN_URI_RE.finditer(t):
            aus += [fn(t[stelle:m.start()]), m.group(0)]
            stelle = m.end()
        return "".join(aus) + fn(t[stelle:]) if aus else fn(t)

    def literale(roh, fn):
        def eins(m):
            g = next((i for i in (1, 3, 5) if m.group(i) is not None), 0)
            if not g:
                return fn(m.group(0))              # Kommentar, Muster
            if m.group(g + 1) is not None:
                return fn(m.group(0))              # nicht geschlossen (z. B. in /'/)
            klar = _js_lesen(m.group(g))
            neu = ohne_bilder(klar, fn)
            rand = m.group(0)[0]
            return m.group(0) if neu == klar else rand + _js_schreiben(neu, rand) + rand
        return _SKRIPT_RE.sub(eins, roh)

    def merken(t):
        s.sammeln_verdeckt(t)
        return t

    def tag_werte(roh, fn):
        def eins(m):
            wert = next((w for w in m.groups()[2:] if w is not None), "")
            klar = html.unescape(wert)
            if not _ATTR_TEXT.fullmatch(m.group(1)) and (
                    _ATTR_TECHNIK.fullmatch(m.group(1)) or not _BUCHSTABEN.search(klar)
                    or not ("@" in klar or " " in klar.strip())):
                return m.group(0)
            neu = ohne_bilder(klar, fn)
            return m.group(0) if neu == klar else f'{m.group(1)}{m.group(2)}"{html.escape(neu)}"'
        return _ATTR_RE.sub(eins, roh)

    def je_stueck(art, roh, fn):
        if art == "roh":
            return literale(roh, fn)
        if art == "tag":
            for auf, zu in (("<!--", "-->"), ("<![CDATA[", "]]>")):
                if roh.startswith(auf):
                    innen = roh[len(auf):]
                    zu = zu if innen.endswith(zu) else ""
                    return auf + fn(innen[:len(innen) - len(zu)]) + zu
            return tag_werte(roh, fn)
        klar = html.unescape(roh)
        neu = fn(klar)
        return roh if neu == klar else html.escape(neu, quote=False)
    for art, roh in stuecke:
        je_stueck(art, roh, merken)
    await s.erkennen()
    s.verdeckt_pruefen()
    neu = "".join(je_stueck(art, roh, s.ersetzen) for art, roh in stuecke)
    return daten if neu == text else _kodieren(neu, kod)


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
            while behaelter is not None and _ort(behaelter) not in ("p", "si", "is", "text"):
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
        elif name in ("instrText", "text") and el.text:      # Feldcode, Kommentar (Excel)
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
_KERN_FELDER = {"title", "subject", "description", "keywords", "category", "Company", "lpwstr"}
_KERN_AUTOREN = {"creator", "lastModifiedBy", "Manager"}
# Anmeldeform ("max.muster", "FIRMA\\max.muster"): die Namenserkennung liest sie nicht.
_ANMELDEFORM = re.compile(r"(?:[\w.\-]+\\)?[^\W\d_]{2,}\.[^\W\d_]{2,}")
# Namen, die Office und unsere Vorlagen Formen geben ("Title Placeholder 1"). Die
# Namenserkennung hielt sie fuer Personen: jede Praesentation auf der Hausvorlage
# galt als Datei mit neun Namen (ECHT 2026-12-23).
_FORMWORTE = frozenset(
    "title subtitle content text textbox date footer header slide number picture image chart table media "
    "vertical placeholder rectangle rounded oval line arrow connector straight elbow group shape graphic frame "
    "titel untertitel inhalt inhaltsplatzhalter textplatzhalter bildplatzhalter datumsplatzhalter "
    "fußzeilenplatzhalter foliennummernplatzhalter platzhalter textfeld rechteck ellipse linie pfeil gerade "
    "verbinder gruppe gruppieren grafik bild tabelle diagramm beschriftung akzentstrich".split())


def _formname(text: str) -> bool:
    worte = re.findall(r"[^\W\d_]+", (text or "").casefold())
    return bool(worte) and _FORMWORTE.issuperset(worte)


# Attribute, die eine Person nennen: Kommentare, Aenderungsverfolgung, Pivot.
_AUTOR_ATTR = {"author", "refreshedBy", "userName"}
_FORMELN = {"f", "formula", "formula1", "formula2", "definedName"}
_KOPFFUSS = {"oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"}
_KF_CODE = re.compile(r'(&(?:"[^"]*"|\d+|K[0-9A-Fa-f]{6}|K\d\d[+\-]\d{3}|[A-Za-z]))')
_F_TEXT = re.compile(r'"((?:[^"]++|"")*+)"')
# Auch ohne "!" ein Treffer – sonst liest die Suche ab jedem Hochkomma neu.
_F_BLATT = re.compile(r"'((?:[^']++|'')*+)(?:'(!)?|\Z)|(?<![\w.\]'])((?:\[\d+\])?[^\W\d][\w.]*+)!")


# Vorgabenamen und Zeitraeume: die Namenserkennung hielt "Sheet" (Vorgabe von
# openpyxl) und "Q1" fuer Personen – jede Mappe waere umbenannt worden.
_BLATT_VORGABE = re.compile(r"(?:sheet|tabelle|blatt|feuil|blad|chart|diagramm|table)[ _]?\d*|"
                            r"[qh]\d|kw[ _]?\d+", re.IGNORECASE)


def _blattnamen(alt: list, s: _Schwaerzer) -> dict:
    """``{alt: neu}`` fuer Blattnamen mit Fund – hoechstens 31 Zeichen, eindeutig."""
    neu, belegt = {}, {n.casefold() for n in alt}
    for n in alt:
        k = s.ersetzen(n)
        if k == n:
            continue
        k = re.sub(r"[\[\]:*?/\\']", " ", k)[:31].strip() or "Blatt"
        basis, i = k, 2
        while k.casefold() in belegt:
            k, i = f"{basis[:27]} {i}", i + 1
        belegt.add(k.casefold())
        neu[n] = k
    return neu


def _formel(text: str, blaetter: dict, fn) -> str:
    """Textkonstanten und Blattbezuege einer Excel-Formel ersetzen."""
    def blatt(m: re.Match) -> str:
        if m.group(1) is not None and not m.group(2):
            return m.group(0)
        roh = m.group(1).replace("''", "'") if m.group(1) is not None else m.group(3)
        teile = roh.split(":")                    # 'Januar:Maerz'!A1
        neu = [blaetter.get(t, t) for t in teile]
        return m.group(0) if neu == teile else "'" + ":".join(neu).replace("'", "''") + "'!"

    def konstante(m: re.Match) -> str:
        klar = m.group(1).replace('""', '"')
        neu = fn(klar)
        return m.group(0) if neu == klar else '"' + neu.replace('"', '""') + '"'
    aus, pos = [], 0
    for m in _F_TEXT.finditer(text):
        aus += [_F_BLATT.sub(blatt, text[pos:m.start()]), konstante(m)]
        pos = m.end()
    return "".join(aus) + _F_BLATT.sub(blatt, text[pos:])


def _kopfzeile(text: str, fn) -> str:
    """Kopf-/Fusszeile: Steuerzeichen (``&C``, ``&"Arial,Fett"``) stehen direkt
    am Text – "&CAnna" ist nicht "CAnna"."""
    return "".join(t if i % 2 else fn(t.replace("&&", "&")).replace("&", "&&")
                   for i, t in enumerate(_KF_CODE.split(text)))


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
    kuerzel: list = []              # Namenskuerzel neben einem Autor
    formeln, kopfzeilen = [], []
    # Blattnamen stehen im Verzeichnis der Mappe, in Formeln, Diagrammen, Pivot-
    # Quellen, Verweisen und noch einmal in docProps/app.xml.
    mappe = baeume.get("xl/workbook.xml")
    blatt_el = [el for el in (mappe.iter() if mappe is not None else ())
                if _ort(el) == "sheet" and el.get("name")
                and not _BLATT_VORGABE.fullmatch(el.get("name"))]
    for el in blatt_el:
        s.sammeln(el.get("name"))
    for name, wurzel in baeume.items():
        if name.startswith("docProps/"):
            gruppen += [[el] for el in wurzel.iter()
                        if _ort(el) in _KERN_FELDER | _KERN_AUTOREN and el.text
                        and not (_ort(el) in _KERN_AUTOREN and el.text.strip().casefold() in _KEINE_AUTOREN)]
            for el in wurzel.iter():
                if _ort(el) in _KERN_AUTOREN and el.text and _ANMELDEFORM.fullmatch(el.text.strip()):
                    s.autor(el.text)
            continue
        gruppen += _xml_gruppen(wurzel)
        for el in wurzel.iter():
            ort = _ort(el)
            if ort in ("c", "v", "t", "row"):     # die Masse einer Tabelle
                continue
            if ort == "author" and el.text:
                s.autor(el.text)
                gruppen.append([el])
            elif ort in _FORMELN and el.text:
                formeln.append(el)
            elif ort in _KOPFFUSS and el.text:
                kopfzeilen.append(el)
            elif ort in ("docPr", "cNvPr"):
                attribute += [(el, a) for a in ("descr", "title", "name")
                               if el.get(a) and not (a == "name" and _formname(el.get(a)))]
            for a in el.attrib:
                kurz = a.rsplit("}", 1)[-1]
                if kurz in _AUTOR_ATTR or (
                        kurz == "name" and ort in ("cmAuthor", "author")) or (
                        kurz in ("displayName", "userId") and ort in ("person", "presenceInfo")):
                    s.autor(el.get(a))
                    attribute.append((el, a))
                elif kurz == "initials" and el.get(a):
                    kuerzel.append((el, a))
        if "pivotCache" in name:
            attribute += [(el, "v") for el in wurzel.iter() if _ort(el) == "s" and el.get("v")]
        elif name.startswith("xl/tables/"):
            attribute += [(el, "name") for el in wurzel.iter()
                          if _ort(el) == "tableColumn" and el.get("name")]
    for g in gruppen:
        s.sammeln("".join(el.text or "" for el in g))
    for el, a in attribute:
        s.sammeln(el.get(a))

    def merken(t):
        s.sammeln(t)
        return t
    for el in formeln:
        _formel(el.text, {}, merken)
    for el in kopfzeilen:
        _kopfzeile(el.text, merken)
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
            for k, b in kuerzel:
                if k is el:
                    el.set(b, "")
    blaetter = _blattnamen([el.get("name") for el in blatt_el], s)

    def setzen(el, a, neu):
        if a is None:
            el.text = neu
        else:
            el.set(a, neu)
        geaendert.add(id(el.getroottree().getroot()))
    for el in formeln:
        if (neu := _formel(el.text, blaetter, s.ersetzen)) != el.text:
            setzen(el, None, neu)
    for el in kopfzeilen:
        if (neu := _kopfzeile(el.text, s.ersetzen)) != el.text:
            setzen(el, None, neu)
    if blaetter:
        for el in blatt_el:
            if el.get("name") in blaetter:
                setzen(el, "name", blaetter[el.get("name")])
        for name, wurzel in baeume.items():
            for el in wurzel.iter():
                ort = _ort(el)
                if ort == "worksheetSource" and el.get("sheet") in blaetter:
                    setzen(el, "sheet", blaetter[el.get("sheet")])
                elif ort == "hyperlink" and el.get("location"):
                    neu = _formel(el.get("location"), blaetter, str)
                    if neu != el.get("location"):
                        setzen(el, "location", neu)
                elif ort == "lpstr" and name == "docProps/app.xml" and el.text:
                    neu = blaetter.get(el.text) or _formel(el.text, blaetter, str)
                    if neu != el.text:
                        setzen(el, None, neu)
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
    if endung == "rtf" or daten[:5] == b"{\\rtf":
        return await _rtf(daten, s)
    if endung in MAILDATEIEN:
        return await _maildatei(daten, s, tiefe)
    if endung in TEXTFORMATE or (b"\x00" not in daten[:4096] and _ist_text(daten)):
        return await _text(daten, s, tiefe)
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
                            anonym=None, sensibel: bool = False, verborgen=None) -> dict:
    """Textstuecke eines Verlaufs fuer den PDF-Export im Browser.

    ``gruppen``: je Absatz/Zelle die Liste seiner Textstuecke, ``koepfe``: dazu
    der Spaltenkopf oder ``""``, ``getippt``: die Nachrichten des Benutzers
    (bleiben lesbar). ``anonym`` ist der Chat-Schalter; ob er gilt, entscheidet
    ``entscheiden`` – vorgeschrieben schlaegt ihn. ``verborgen`` meldet der
    Chat: ``False`` = in keiner Antwort wurde etwas anonymisiert, dann keine
    Frage; ``None`` = unbekannt (Verlauf von vor dem 2026-12-23)."""
    from backend import agent
    z = anonymisierer.entscheiden(anonym, sensibel)
    if not z["aktiv"] or not z["an"] or (verborgen is False and not z["gesperrt"]):
        return {"modus": anonym_ausgang.AUS}
    m1 = agent._benutzer_eingabe_cv.set({"text": getippt, "verlauf": None})
    m2 = agent._fremdtext_cv.set({"gruende": set(), "eingelesen": True})
    try:
        with anonymisierer.lauf(anonym, sensibel=sensibel, benutzer=benutzer, kanal="export"):
            s = _Schwaerzer(anonym_ausgang.lauf_tresor())
            s.tresor.wahl = not z["gesperrt"]      # hier gibt es keinen Chat-Kanal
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

async def ausliefern(pfad: Path, name: str, beginn: float | None = None) -> Hinweis:
    """Vor dem Anzeigen einer erzeugten Datei: pruefen, ggf. fragen, ersetzen.

    ``pfad`` ist die Capability-Datei in ``data/documents``; sie wird an Ort und
    Stelle ersetzt bzw. bei Verweigerung geloescht. Die Wahl des Benutzers gilt
    fuer alle Dateien dieses Auftrags. ``beginn``: Start des Auftrags, wenn es
    keinen Lauf des Anonymisierers gibt (Laeufe ohne Chat).

    An Ort und Stelle NUR, was dieser Auftrag erzeugt hat. WARUM (DEV
    2026-12-22): eine Antwort nannte eine schon im Klartext gelieferte Datei
    noch einmal – das Original beim Benutzer wurde ueberschrieben, eine
    Ablehnung haette es geloescht. Schon Ausgegebenes bleibt, wie es ist;
    Aelteres ohne Vermerk geht als Kopie hinaus."""
    m = anonym_ausgang.modus()
    if m == anonym_ausgang.AUS or anonym_ausgang.nichts_eingelesen():
        return Hinweis(True)
    if m == anonym_ausgang.FRAGE and not anonym_ausgang.etwas_verborgen():
        return Hinweis(True)
    pfad = Path(pfad)
    from backend import documents
    if await asyncio.to_thread(documents.ausgegeben, pfad.name):
        return Hinweis(True)
    try:
        aelter = _aelter_als_auftrag(pfad, beginn)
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


def _aelter_als_auftrag(pfad: Path, beginn: float | None = None) -> bool:
    """Lag die Datei schon vor diesem Auftrag da? Gemessen an der ctime – die
    mtime uebernimmt das Einsammeln von der Quelle. Ohne Lauf: ja (Kopie).
    Die Zugabe deckt den groberen Takt der Dateizeiten."""
    lf = anonymisierer.aktueller()
    seit = lf.beginn if lf is not None else beginn
    return seit is None or pfad.stat().st_ctime + 0.05 < seit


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
