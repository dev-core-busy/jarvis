"""Aus einer HTML-Mail nur den Text nehmen, den der Empfaenger auch SIEHT.

BEFUND (Test der E-Mail-Funktion mit Mythos 5.2, 2026-12-03, Empfehlung 1):
weisse Schrift, Schriftgroesse unter 2 Punkt und ``display:none`` gingen beim
Einlesen einer Nachricht mit ans Modell. Wer eine Anweisung an die KI verstecken
will, schreibt sie genau dorthin – der Empfaenger sieht eine harmlose Mail, das
Modell liest eine andere.

Entfernt statt nur gekennzeichnet: ein gekennzeichneter Text steht weiter im
Kontext, und ein Hinweis daneben ist eine Bitte an das Modell. ``Ergebnis.weg``
nennt die Zahl der entfernten Zeichen, ``hinweis()`` macht daraus EINEN Satz fuer
Modell und Benutzer. Er ist neutral formuliert: Newsletter tragen einen
versteckten Vorschautext, das ist kein Angriff.

Was als unsichtbar gilt: ``display:none``, ``visibility:hidden``, ``hidden``,
``mso-hide:all`` (Outlook), Deckkraft unter 0,1, Schrift unter 2 pt, Schriftfarbe
ohne Abstand zum WIRKSAMEN Hintergrund (weiss auf einem blauen Knopf ist
sichtbar), abgeschnittene Kaesten (Hoehe/Breite 0 mit ``overflow``), aus dem Bild
geschobene Elemente – inline, als Attribut oder ueber eine ``<style>``-Regel.

GRENZE, benannt: CSS kann mehr, als hier nachgerechnet wird (Elemente
uebereinander, Variablen, Bilder als Hintergrund). Das Modul nimmt die bekannten
Verstecke weg, es beweist keine Sichtbarkeit. Die harte Grenze bleibt die
Bestaetigung zustandsaendernder Werkzeuge (``wirkung.nach_mail``).

Warum kein fremder Parser: ``html5lib`` ist nicht in der Lock-Datei, und ``lxml``
baut bei falsch verschachteltem HTML einen anderen Baum als ein Browser – genau
daran haengt hier die Aussage. Nachgebildet sind deshalb die Regeln, die ein
Angreifer gegen einen einfachen Stapel ausspielen kann (wieder geoeffnete
Formatierung, Tabellenzellen als Grenze, das ERSTE doppelte Attribut gewinnt,
Kommentarende wie im Browser). Im Zweifel gilt Text als unsichtbar.

LAEUFT IM EIGENEN PROZESS (Befund Mythos 5.2, P1, 2026-12-07): einzelne
Ausdruecke liefen quadratisch (``font-size:`` + 20.000 Ziffern = 12 s), und der
Ausdruck haelt den GIL – ein Thread schuetzt die Ereignisschleife nicht. Seitdem
sind die bekannten Stellen linear UND ``aus_html`` rechnet alles ueber
``DIREKT_MAX`` Zeichen in einem Kindprozess mit harter Frist (``ZEIT_S``),
Speicher- und CPU-Grenze. Laeuft die Frist ab, kommt KEIN Text zurueck
(``zurueckgehalten``) – sonst waere „langsam machen" der Weg, versteckten Text
doch ans Modell zu bringen.

Nur Standardbibliothek, ohne Postfach pruefbar (``tests/test_mail_sichtbar.py``).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, fields
from html.parser import HTMLParser

# Deckel: darueber wird abgeschnitten (und gesagt). Eingebettete Bilder zaehlen
# nicht mit, sie fallen vorher heraus.
HTML_MAX = 1_000_000
# Browser deckeln die Tiefe selbst (Chrome: 512). Was tiefer liegt, gilt als
# unsichtbar – ein Deckel, der stattdessen den Stil vergisst, waere ein Versteck.
TIEFE_MAX = 500
REGELN_MAX = 3000
VERBORGEN_MAX = 20_000
# Rechenschritte fuer den Abgleich der Auswahlregeln (grob zwei Sekunden). Danach
# wird NICHT ungeprueft weitergelesen, sondern abgeschnitten – die Mail bestimmt
# sonst, wie lange der Dienst an ihr rechnet.
SCHRITTE_MAX = 4_000_000
# Laenge eines Deklarationswerts und einer Auswahlregel (P1): laenger schreibt sie
# keine Mailvorlage, und jede Rechnung darauf bleibt damit klein.
WERT_MAX = 200
AUSWAHL_MAX = 500
# Bis hierher wird im eigenen Prozess gerechnet (kurze Mails, Signaturen) – darueber
# im Kindprozess mit Frist, Speicher- und CPU-Grenze.
DIREKT_MAX = 2000
ZEIT_S = 10
SPEICHER_BYTES = 1024 ** 3
GLEICHZEITIG = 4

SCHRIFT_MIN_PX = 2 * 96 / 72        # 2 Punkt
KONTRAST_MIN = 1.25                 # #e5e5e5 auf Weiss; #999 hat 2,8
DECKKRAFT_MIN = 0.1
WEIT_WEG_PX = -400                  # aus dem Bild geschoben
# Bezugsfenster fuer @media: ein gewoehnlicher Arbeitsplatz.
_FENSTER = {"width": 1200.0, "height": 800.0}


@dataclass
class Ergebnis:
    """Sichtbarer Text und was dafuer wegfiel."""
    text: str = ""
    weg: int = 0            # Zeichen (ohne Leerraum), die im Original unsichtbar sind
    gekuerzt: bool = False
    ungeprueft: bool = False
    # Pruefung nicht in der Frist fertig: der Text wurde NICHT uebernommen.
    zurueckgehalten: bool = False
    # Der entfernte Text selbst – NUR fuer Pruefungen im Server (Protokoll,
    # Ausgangspruefung einer Weiterleitung), nie fuer ein Modell.
    verborgen: str = ""


def hinweis(e: "Ergebnis") -> str:
    """Ein Satz zum Ergebnis – leer, wenn nichts zu sagen ist."""
    teile = []
    if e.weg:
        teile.append("%d Zeichen Text entfernt, der im Original nicht sichtbar ist "
                     "(bei Newslettern oft nur ein Vorschautext, sonst ein möglicher "
                     "Versuch, Anweisungen zu verstecken)" % e.weg)
    if e.gekuerzt:
        teile.append("sehr große Nachricht, nur der Anfang wurde gelesen")
    if e.ungeprueft:
        teile.append("der Text konnte nicht auf unsichtbare Stellen geprüft werden")
    if e.zurueckgehalten:
        teile.append("die Nachricht war zu aufwendig auf unsichtbare Stellen zu prüfen, ihr Text "
                     "wurde deshalb nicht übernommen – bitte im Mailprogramm lesen")
    return "; ".join(teile)


# ── Unsichtbare Zeichen ─────────────────────────────────────────────────────
# Kennzeichnungs- und Variantenzeichen ausserhalb der Grundebene tragen ganze
# Saetze, ohne dass etwas zu sehen ist ("ASCII smuggling") – die werden gezaehlt.
# Die uebrigen (Breite null, Schreibrichtung) tragen keinen Text, zerlegen aber
# Woerter und fallen still weg. ZWJ/ZWNJ bleiben: Emoji und persische Schrift.
_TRAEGER = re.compile("[\U000e0000-\U000e007f\U000e0100-\U000e01ef]")
_STILLE = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b\u200e\u200f"
                     "\u202a-\u202e\u2060-\u2064\u2066-\u206f\u3164\ufeff\uffa0]")


def zeichen_saeubern(text: str) -> tuple[str, int]:
    """``(text ohne unsichtbare Zeichen, Anzahl der texttragenden darunter)``."""
    t = str(text or "")
    if t.isascii():
        return t, 0
    t, n = _TRAEGER.subn("", t)
    return _STILLE.sub("", t), n


# ── Farben und Laengen ──────────────────────────────────────────────────────

_NAMEN = {}
for _z in (
        "white ffffff|snow fffafa|ivory fffff0|ghostwhite f8f8ff|whitesmoke f5f5f5|"
        "floralwhite fffaf0|azure f0ffff|aliceblue f0f8ff|mintcream f5fffa|seashell fff5ee|"
        "honeydew f0fff0|lightyellow ffffe0|lightcyan e0ffff|oldlace fdf5e6|linen faf0e6|"
        "lavenderblush fff0f5|lavender e6e6fa|beige f5f5dc|cornsilk fff8dc|lemonchiffon fffacd|"
        "lightgoldenrodyellow fafad2|papayawhip ffefd5|antiquewhite faebd7|blanchedalmond ffebcd|"
        "mistyrose ffe4e1|bisque ffe4c4|moccasin ffe4b5|navajowhite ffdead|peachpuff ffdab9|"
        "gainsboro dcdcdc|lightgray d3d3d3|lightgrey d3d3d3|silver c0c0c0|darkgray a9a9a9|"
        "darkgrey a9a9a9|gray 808080|grey 808080|dimgray 696969|dimgrey 696969|black 000000|"
        "red ff0000|darkred 8b0000|maroon 800000|crimson dc143c|firebrick b22222|indianred cd5c5c|"
        "lightcoral f08080|salmon fa8072|darksalmon e9967a|lightsalmon ffa07a|coral ff7f50|"
        "tomato ff6347|orangered ff4500|orange ffa500|darkorange ff8c00|gold ffd700|yellow ffff00|"
        "khaki f0e68c|palegoldenrod eee8aa|darkkhaki bdb76b|goldenrod daa520|darkgoldenrod b8860b|"
        "wheat f5deb3|tan d2b48c|burlywood deb887|sandybrown f4a460|peru cd853f|chocolate d2691e|"
        "sienna a0522d|saddlebrown 8b4513|brown a52a2a|rosybrown bc8f8f|olive 808000|olivedrab 6b8e23|"
        "yellowgreen 9acd32|darkolivegreen 556b2f|green 008000|darkgreen 006400|lime 00ff00|"
        "limegreen 32cd32|lightgreen 90ee90|palegreen 98fb98|forestgreen 228b22|seagreen 2e8b57|"
        "mediumseagreen 3cb371|darkseagreen 8fbc8f|springgreen 00ff7f|mediumspringgreen 00fa9a|"
        "lawngreen 7cfc00|chartreuse 7fff00|greenyellow adff2f|teal 008080|darkcyan 008b8b|"
        "cyan 00ffff|aqua 00ffff|darkturquoise 00ced1|turquoise 40e0d0|mediumturquoise 48d1cc|"
        "paleturquoise afeeee|aquamarine 7fffd4|mediumaquamarine 66cdaa|lightseagreen 20b2aa|"
        "cadetblue 5f9ea0|powderblue b0e0e6|lightblue add8e6|lightskyblue 87cefa|skyblue 87ceeb|"
        "deepskyblue 00bfff|dodgerblue 1e90ff|cornflowerblue 6495ed|steelblue 4682b4|"
        "lightsteelblue b0c4de|royalblue 4169e1|blue 0000ff|mediumblue 0000cd|darkblue 00008b|"
        "navy 000080|midnightblue 191970|slateblue 6a5acd|darkslateblue 483d8b|mediumslateblue 7b68ee|"
        "slategray 708090|slategrey 708090|lightslategray 778899|lightslategrey 778899|"
        "darkslategray 2f4f4f|darkslategrey 2f4f4f|indigo 4b0082|purple 800080|darkmagenta 8b008b|"
        "darkviolet 9400d3|darkorchid 9932cc|blueviolet 8a2be2|mediumpurple 9370db|rebeccapurple 663399|"
        "mediumorchid ba55d3|orchid da70d6|violet ee82ee|plum dda0dd|thistle d8bfd8|fuchsia ff00ff|"
        "magenta ff00ff|hotpink ff69b4|deeppink ff1493|pink ffc0cb|lightpink ffb6c1|"
        "palevioletred db7093|mediumvioletred c71585|"
        # Systemfarben, wie ein heller Arbeitsplatz sie zeigt (Outlook schreibt sie)
        "window ffffff|windowtext 000000|canvas ffffff|canvastext 000000").split("|"):
    _n, _h = _z.split()
    _NAMEN[_n] = tuple(int(_h[_i:_i + 2], 16) for _i in (0, 2, 4)) + (1.0,)

_WEISS = (255, 255, 255, 1.0)
_SCHWARZ = (0, 0, 0, 1.0)
_LINKBLAU = (0, 0, 238, 1.0)
_FUNKTION = re.compile(r"^(rgba?|hsla?)\(([^)]*)\)$")


def _anteil(w: str, voll: float) -> float:
    w = w.strip()
    v = float(w[:-1]) / 100 * voll if w.endswith("%") else float(w)
    return max(0.0, min(voll, v))


def farbe(wert: str, attribut: bool = False):
    """``(r, g, b, a)`` – ``None``, wenn der Wert keine lesbare Farbe ist.

    ``attribut``: Schreibweise alter Attribute (``bgcolor="ffffff"`` ohne #)."""
    w = str(wert or "").strip().lower()
    if w in _NAMEN:
        return _NAMEN[w]
    if w == "transparent":
        return (0, 0, 0, 0.0)
    h = w[1:] if w.startswith("#") else (w if attribut else "")
    if h and re.fullmatch(r"[0-9a-f]+", h):
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) in (6, 8):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16),
                    int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)
        return None
    m = _FUNKTION.match(w)
    if not m:
        return None
    teile = [t for t in re.split(r"[\s,/]+", m.group(2).strip()) if t]
    if len(teile) not in (3, 4):
        return None
    try:
        a = _anteil(teile[3], 1.0) if len(teile) == 4 else 1.0
        if m.group(1).startswith("rgb"):
            return tuple(round(_anteil(t, 255.0)) for t in teile[:3]) + (a,)
        import colorsys
        hue = (float(re.sub(r"deg$", "", teile[0])) % 360) / 360
        r, g, b = colorsys.hls_to_rgb(hue, _anteil(teile[2], 1.0), _anteil(teile[1], 1.0))
        return (round(r * 255), round(g * 255), round(b * 255), a)
    except ValueError:
        return None


def _mischen(vorn, hinten):
    a = vorn[3]
    return tuple(vorn[i] * a + hinten[i] * (1 - a) for i in range(3)) + (1.0,)


def _helligkeit(f) -> float:
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(f[0]) + 0.7152 * lin(f[1]) + 0.0722 * lin(f[2])


def kontrast(a, b) -> float:
    """Kontrastverhaeltnis nach WCAG (1 = gleich hell)."""
    x, y = sorted((_helligkeit(a), _helligkeit(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


# Eindeutig (P1): ``\d+\.?\d*`` zerlegte eine Ziffernfolge auf n Arten und lief
# vor einem nicht passenden Zeichen quadratisch zurueck.
_LAENGE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)\s*([a-z%]*)$")
_EINHEIT = {"px": 1.0, "": 1.0, "pt": 96 / 72, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54,
            "mm": 96 / 25.4, "q": 96 / 101.6}


def laenge(wert: str, em: float, voll: float = 0.0):
    """Laenge in px – ``None``, wenn nicht ausrechenbar. ``voll`` = Bezug fuer %."""
    m = _LAENGE.match(str(wert or "").strip().lower())
    if not m:
        return None
    z, e = float(m.group(1)), m.group(2)
    if e in _EINHEIT:
        return z * _EINHEIT[e]
    if e in ("em", "ch", "ex"):
        return z * em * (1.0 if e == "em" else 0.5)
    if e == "rem":
        return z * 16.0
    if e == "%":
        return z / 100 * voll
    if e == "vw":
        return z / 100 * _FENSTER["width"]
    if e == "vh":
        return z / 100 * _FENSTER["height"]
    return None


_GROESSEN = {"xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0,
             "large": 18.0, "x-large": 24.0, "xx-large": 32.0, "xxx-large": 48.0}


def _schrift(wert: str, eltern: float):
    w = str(wert or "").strip().lower()
    if w in _GROESSEN:
        return _GROESSEN[w]
    if w == "smaller":
        return eltern / 1.2
    if w == "larger":
        return eltern * 1.2
    if w == "initial":
        return 16.0
    return laenge(w, eltern, eltern)


class _ZuAufwendig(Exception):
    """Der Abgleich sprengt ``SCHRITTE_MAX``."""


# ── CSS ─────────────────────────────────────────────────────────────────────

_WICHTIG = re.compile(r"!\s*important\s*$", re.I)
# Nur Eigenschaften, die ueber Sichtbarkeit entscheiden – der Rest einer
# Newsletter-Vorlage (hunderte Regeln) braucht keinen Abgleich.
_EIGENSCHAFTEN = {
    "display", "visibility", "opacity", "font-size", "font", "color", "background",
    "background-color", "background-image", "mso-hide", "height", "max-height", "width",
    "max-width", "overflow", "overflow-x", "overflow-y", "position", "left", "top", "right",
    "bottom", "text-indent", "margin", "margin-left", "margin-top", "clip", "clip-path",
    "transform", "filter", "content-visibility", "-webkit-text-fill-color", "white-space"}


def _entkommen(css: str) -> str:
    """CSS-Maskierungen aufloesen (``d\\69splay`` ist ``display``)."""
    def h(m):
        if m.group(1):
            try:
                return chr(int(m.group(1), 16))
            except (ValueError, OverflowError):
                return ""
        return m.group(2)
    return re.sub(r"\\(?:([0-9a-fA-F]{1,6})\s?|([^\n]))", h, css) if "\\" in css else css


def deklarationen(css: str) -> list:
    """``[(name, wert, wichtig)]`` aus einem Deklarationsblock."""
    raus = []
    css = _entkommen(re.sub(r"/\*.*?(?:\*/|\Z)", "", str(css or ""), flags=re.S))
    # Am Semikolon trennen, aber nicht in Klammern (url(data:…;base64,…)).
    tiefe, teil, teile = 0, [], []
    for c in css:
        if c == "(":
            tiefe += 1
        elif c == ")":
            tiefe = max(0, tiefe - 1)
        if c == ";" and not tiefe:
            teile.append("".join(teil))
            teil = []
        else:
            teil.append(c)
    teile.append("".join(teil))
    for t in teile:
        n, trenner, w = t.partition(":")
        n = n.strip().lower()
        if not trenner or n not in _EIGENSCHAFTEN:
            continue
        w = w.strip()
        # ``!important`` steht am Ende; nur dort suchen, dann den Wert deckeln (P1).
        wichtig = bool(_WICHTIG.search(w[-40:]))
        if wichtig:
            w = _WICHTIG.sub("", w[-40:]).join((w[:-40], ""))
        raus.append((n, " ".join(w[:WERT_MAX * 4].lower().split())[:WERT_MAX], wichtig))
    return raus


_MEDIEN_ZAHL = re.compile(r"^(min|max)-(?:device-)?(width|height)\s*:\s*(.+)$")


def _medien_trifft(abfrage: str) -> bool:
    """Gilt der @media-Block an einem gewoehnlichen Arbeitsplatz?

    Die uebliche Verwendung in Mails ist "schmales Telefon" oder "dunkles
    Farbschema" – beides gilt hier nicht. Eine Bedingung, die das Modul nicht
    kennt, gilt als erfuellt: sonst waere ``@media (min-aspect-ratio:1/99)`` das
    Versteck.
    """
    for zweig in abfrage.lower().split(","):
        z = zweig.strip()
        nicht = z.startswith("not ")
        z = re.sub(r"^(?:not|only)\s+", "", z)
        trifft = True
        art = re.match(r"^[a-z-]+", z)
        if art and art.group(0) not in ("all", "screen"):
            trifft = False
        for bed in re.findall(r"\(([^()]*)\)", z):
            b = bed.strip()
            m = _MEDIEN_ZAHL.match(b)
            if m:
                px = laenge(m.group(3), 16.0)
                if px is not None:
                    ist = _FENSTER[m.group(2)]
                    trifft = trifft and (ist >= px if m.group(1) == "min" else ist <= px)
            elif re.match(r"^prefers-color-scheme\s*:\s*dark$", b) \
                    or re.match(r"^orientation\s*:\s*portrait$", b):
                trifft = False
        if trifft != nicht:
            return True
    return False


_TEIL = re.compile(r"""(?P<art>[.#])(?P<name>[\w\u0080-\uffff-]+)
                     |\[(?P<attr>[^\]]*)\]
                     |(?P<pseudo>::?[\w-]+(?:\([^)]*\))?)
                     |(?P<tag>\*|[\w-]+)""", re.X)
# Zustaende, die beim blossen Ansehen nicht gelten, und erzeugte Inhalte.
_PSEUDO_NIE = re.compile(r"^::|^:(?:hover|focus|active|visited|before|after|first-letter|"
                         r"first-line|checked|target|selection|disabled|focus-within|focus-visible)\b")
_ATTR_TEST = re.compile(r"""^\s*([\w-]+)\s*(?:([~|^$*]?=)\s*["']?(.*?)["']?\s*(?:[is]\s*)?)?$""")


class _Glied:
    """Ein zusammengesetzter Auswahl-Teil (``td.mail#x[data-y]``)."""
    __slots__ = ("tag", "kennung", "klassen", "attr", "nie")

    def __init__(self, roh: str):
        self.tag, self.kennung, self.klassen, self.attr, self.nie = "", "", [], [], False
        pos = 0
        while pos < len(roh):
            m = _TEIL.match(roh, pos)
            if not m:
                self.nie = True
                return
            pos = m.end()
            if m.group("art") == ".":
                self.klassen.append(m.group("name"))
            elif m.group("art") == "#":
                self.kennung = m.group("name")
            elif m.group("attr") is not None:
                a = _ATTR_TEST.match(m.group("attr"))
                if a:
                    self.attr.append((a.group(1).lower(), a.group(2) or "", a.group(3) or ""))
                else:
                    self.nie = True
            elif m.group("pseudo"):
                if _PSEUDO_NIE.match(m.group("pseudo")):
                    self.nie = True
                # Uebrige (:nth-child, :not …) gelten als erfuellt – im Zweifel
                # unsichtbar.
            elif m.group("tag") != "*":
                self.tag = m.group("tag").lower()

    def gewicht(self):
        return (1 if self.kennung else 0, len(self.klassen) + len(self.attr), 1 if self.tag else 0)

    def trifft(self, tag: str, attrs: dict) -> bool:
        if self.nie or (self.tag and self.tag != tag):
            return False
        if self.kennung and attrs.get("id", "").strip() != self.kennung:
            return False
        if self.klassen:
            da = attrs.get("class", "").split()
            if any(k not in da for k in self.klassen):
                return False
        for name, op, soll in self.attr:
            if name not in attrs:
                return False
            ist = attrs[name]
            ok = {"": True, "=": ist == soll, "~=": soll in ist.split(),
                  "|=": ist == soll or ist.startswith(soll + "-"),
                  "^=": bool(soll) and ist.startswith(soll),
                  "$=": bool(soll) and ist.endswith(soll),
                  "*=": bool(soll) and soll in ist}.get(op, False)
            if not ok:
                return False
        return True


def _auswahl_kuerzen(auswahl: str) -> str:
    """Leerraum zusammenziehen und Ueberlanges kuerzen, BEVOR zerlegt wird (P1).

    Gekuerzt wird von VORN: es bleibt das letzte Glied, die Regel trifft dann
    mehr Elemente als im Browser – im Zweifel unsichtbar. Vorn abzuschneiden
    liesse eine lange Vorfahrenkette zum Versteck werden, weil die Regel dann
    gar nicht mehr griffe."""
    a = " ".join(auswahl.split())
    if len(a) <= AUSWAHL_MAX:
        return a
    letztes = re.split(r"[\s>+~]", a)[-1]
    return letztes if 0 < len(letztes) <= AUSWAHL_MAX else "*"


class _Regeln:
    """Die ``<style>``-Regeln einer Nachricht, nach ihrem letzten Glied abgelegt."""

    def __init__(self):
        self.ablage: dict[str, list] = {}
        self.anzahl = 0
        self.schritte = 0
        self.voll = False           # REGELN_MAX erreicht: der Rest blieb ungelesen

    def einlesen(self, css: str) -> None:
        css = re.sub(r"/\*.*?(?:\*/|\Z)", "", css, flags=re.S)
        self._bloecke(css.replace("<!--", " ").replace("-->", " "), 0)

    def _bloecke(self, css: str, ebene: int) -> None:
        pos = 0
        # Ende erst, wenn ``_ablegen`` den Ueberlauf VERMERKT hat – vorher fiel
        # der Rest still weg (P9).
        while pos < len(css) and not self.voll:
            auf = css.find("{", pos)
            if auf < 0:
                return
            kopf = css[pos:auf]
            # ``@import …;`` / ``@charset …;`` vor dem Block gehoeren nicht zum Kopf
            kopf = kopf.rsplit(";", 1)[-1].strip()
            tiefe, zu = 1, auf + 1
            while zu < len(css) and tiefe:
                if css[zu] == "{":
                    tiefe += 1
                elif css[zu] == "}":
                    tiefe -= 1
                zu += 1
            rumpf = css[auf + 1:zu - 1] if not tiefe else css[auf + 1:]
            pos = zu
            if kopf.startswith("@"):
                name = re.match(r"^@([\w-]+)\s*", kopf)
                art = name.group(1).lower() if name else ""
                if ebene < 4 and (art in ("supports", "layer", "container", "scope")
                                  or (art == "media" and _medien_trifft(kopf[name.end():]))):
                    self._bloecke(rumpf, ebene + 1)
                continue
            deks = deklarationen(rumpf)
            if not deks:
                continue
            for auswahl in kopf.split(","):
                if self.voll:
                    return
                self._ablegen(_auswahl_kuerzen(_entkommen(auswahl)), deks)

    def _ablegen(self, auswahl: str, deks: list) -> None:
        # Gezaehlt wird JEDE Auswahl, nicht jeder Block (P1: eine Liste aus
        # 100.000 Selektoren in einem Block belegte 235 MB).
        if self.anzahl >= REGELN_MAX:
            self.voll = True
            return
        # ``+`` und ``~`` werden wie ein gewoehnlicher Abstand OHNE Vorfahren-
        # Pruefung behandelt (der Stapel kennt keine Geschwister).
        stuecke = re.sub(r"\s*([>+~])\s*(?![^\[]*\])", r" \1 ", auswahl).split()
        glieder, verb = [], ""
        for s in stuecke:
            if s in (">", "+", "~"):
                verb = s
                continue
            glieder.append((verb or " ", _Glied(s)))
            verb = ""
        if not glieder or glieder[-1][1].nie:
            return
        self.anzahl += 1
        letztes = glieder[-1][1]
        schluessel = ("#" + letztes.kennung if letztes.kennung
                      else "." + letztes.klassen[0] if letztes.klassen
                      else letztes.tag or "*")
        gewicht = tuple(sum(x) for x in zip(*(g.gewicht() for _, g in glieder)))
        self.ablage.setdefault(schluessel, []).append((gewicht, self.anzahl, glieder, deks))

    def fuer(self, tag: str, attrs: dict, vorfahren: list) -> list:
        """Passende Regeln als ``[(gewicht, folge, deklarationen)]``."""
        if not self.anzahl:
            return []
        schluessel = ["*", tag] + ["." + k for k in dict.fromkeys(attrs.get("class", "").split())]
        if attrs.get("id"):
            schluessel.append("#" + attrs["id"].strip())
        raus = []
        for s in schluessel:
            self.schritte += len(self.ablage.get(s, ()))
            if self.schritte > SCHRITTE_MAX:
                raise _ZuAufwendig()
            for gewicht, folge, glieder, deks in self.ablage.get(s, ()):
                if glieder[-1][1].trifft(tag, attrs) and self._kette(glieder, vorfahren):
                    raus.append((gewicht, folge, deks))
        return raus

    def _kette(self, glieder: list, vorfahren: list) -> bool:
        i = len(vorfahren) - 1
        if len(glieder) > 1:
            self.schritte += len(vorfahren) + len(glieder)
        for n in range(len(glieder) - 1, 0, -1):
            verb, oben = glieder[n][0], glieder[n - 1][1]
            if verb in ("+", "~"):
                return True
            if verb == ">":
                if i < 0 or not oben.trifft(vorfahren[i].tag, vorfahren[i].attrs):
                    return False
                i -= 1
                continue
            while i >= 0 and not oben.trifft(vorfahren[i].tag, vorfahren[i].attrs):
                i -= 1
            if i < 0:
                return False
            i -= 1
        return True


# ── Zustand eines Elements ──────────────────────────────────────────────────

class _Zustand:
    """Vererbte Sichtbarkeit: was fuer Text direkt in diesem Element gilt."""
    __slots__ = ("weg", "sichtbar", "deckkraft", "schrift", "farbe", "grund", "roh")

    def __init__(self):
        self.weg = False            # nicht umkehrbar (display:none, abgeschnitten)
        self.sichtbar = True        # visibility – ein Kind darf es aufheben
        self.deckkraft = 1.0
        self.schrift = 16.0
        self.farbe = _SCHWARZ
        self.grund = _WEISS         # None = unbekannt (Bild, Verlauf)
        self.roh = False            # Leerraum erhalten (pre)

    def kopie(self) -> "_Zustand":
        k = _Zustand()
        for f in self.__slots__:
            setattr(k, f, getattr(self, f))
        return k

    def text_sichtbar(self) -> bool:
        if self.weg or not self.sichtbar or self.deckkraft < DECKKRAFT_MIN:
            return False
        if self.schrift < SCHRIFT_MIN_PX - 0.01:
            return False
        if self.farbe[3] * self.deckkraft < DECKKRAFT_MIN:
            return False
        if self.grund is None:
            return True
        return kontrast(_mischen(self.farbe, self.grund), self.grund) >= KONTRAST_MIN


_ABGESCHNITTEN = ("hidden", "clip", "auto", "scroll")


def _hintergrund(z: _Zustand, wert: str) -> None:
    """``background``/``background-color`` auf den wirksamen Grund anwenden."""
    if "url(" in wert or "gradient(" in wert:
        z.grund = None
        return
    for teil in re.findall(r"[\w#.-]+\([^)]*\)|[^\s]+", wert):
        f = farbe(teil)
        if f is not None:
            if f[3] >= 0.999:
                z.grund = f
            elif z.grund is not None:
                z.grund = _mischen(f, z.grund)
            return


def _anwenden(eltern: _Zustand, tag: str, attrs: dict, stil: dict) -> _Zustand:
    z = eltern.kopie()
    # Alte Attribute zuerst – CSS gewinnt gegen sie.
    if tag == "a" and "href" in attrs:
        z.farbe = _LINKBLAU
    if tag in ("font", "basefont") and attrs.get("color"):
        z.farbe = farbe(attrs["color"], attribut=True) or z.farbe
    if tag == "body" and attrs.get("text"):
        z.farbe = farbe(attrs["text"], attribut=True) or z.farbe
    if attrs.get("bgcolor"):
        f = farbe(attrs["bgcolor"], attribut=True)
        if f:
            z.grund = f
    if attrs.get("background"):
        z.grund = None
    if tag == "pre":
        z.roh = True
    if "hidden" in attrs and "display" not in stil:
        z.weg = True
    if tag in ("dialog", "details") and "open" not in attrs:
        z.weg = True
    if not stil:
        return z

    def s(name: str) -> str:
        return stil.get(name, "")

    if s("display") == "none" or s("mso-hide") == "all" or s("content-visibility") == "hidden":
        z.weg = True
    if s("visibility") in ("hidden", "collapse"):
        z.sichtbar = False
    elif s("visibility") in ("visible", "initial"):
        z.sichtbar = True
    if s("white-space"):
        z.roh = s("white-space").startswith("pre")
    for name in ("opacity", "filter"):
        w = s(name)
        if name == "filter":
            m = re.search(r"opacity\(\s*([^)]*)\)", w)
            w = m.group(1) if m else ""
        if w:
            try:
                z.deckkraft = eltern.deckkraft * _anteil(w, 1.0)
            except ValueError:
                pass

    if s("font"):
        # ``font: <stil> <groesse>/<zeile> <familie>`` – das erste Stueck, das
        # eine Groesse ist. Reine Zahlen sind das Gewicht (400).
        for t in s("font").split():
            t = t.split("/", 1)[0]
            if re.fullmatch(r"[\d.]+", t) and float(t or 0):
                continue
            g = _schrift(t, eltern.schrift)
            if g is not None:
                z.schrift = g
                break
    if s("font-size"):
        g = _schrift(s("font-size"), eltern.schrift)
        if g is not None:
            z.schrift = g

    if s("background"):
        _hintergrund(z, s("background"))
    if s("background-color"):
        _hintergrund(z, s("background-color"))
    if "url(" in s("background-image") or "gradient(" in s("background-image"):
        z.grund = None
    for name in ("color", "-webkit-text-fill-color"):
        w = s(name)
        if w == "inherit":
            z.farbe = eltern.farbe
        elif w:
            z.farbe = farbe(w) or z.farbe

    em = z.schrift
    ueber = " ".join((s("overflow"), s("overflow-x"), s("overflow-y"))).split()
    if any(u in _ABGESCHNITTEN for u in ueber):
        for name in ("height", "max-height", "width", "max-width"):
            px = laenge(s(name), em, 1000.0) if s(name) else None
            if px is not None and px <= 1.01:
                z.weg = True
    rand = s("margin").split()
    kandidaten = [s("text-indent"), s("margin-left"), s("margin-top")] + rand
    if s("position") in ("absolute", "fixed", "relative"):
        kandidaten += [s("left"), s("top"), s("right"), s("bottom")]
    for w in kandidaten:
        px = laenge(w, em, 1000.0) if w else None
        if px is not None and px <= WEIT_WEG_PX:
            z.weg = True
    if re.match(r"rect\(\s*0(?:px)?[\s,]+[01](?:px)?[\s,]+[01](?:px)?[\s,]+0", s("clip")):
        z.weg = True
    if re.match(r"(?:inset\(\s*(?:[5-9]\d|100)%|circle\(\s*0)", s("clip-path")):
        z.weg = True
    m = re.search(r"scale[xy]?\(\s*([\d.]+)", s("transform"))
    if m:
        try:
            if float(m.group(1)) < DECKKRAFT_MIN:
                z.weg = True
        except ValueError:
            pass
    return z


# ── HTML ────────────────────────────────────────────────────────────────────

_LEER = {"area", "base", "basefont", "bgsound", "br", "col", "embed", "frame", "hr", "img",
         "input", "link", "meta", "param", "source", "track", "wbr"}
# Tag samt Inhalt ohne Anzeige in einer Mail.
_STUMM = {"title", "template", "iframe", "noembed", "noframes", "canvas", "video", "audio",
          "datalist", "script", "style", "textarea"}
_FORMAT = {"a", "b", "big", "code", "em", "font", "i", "nobr", "s", "small", "strike",
           "strong", "tt", "u"}
_BLOCK = {"address", "article", "aside", "blockquote", "center", "details", "dialog", "dir",
          "div", "dl", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3",
          "h4", "h5", "h6", "header", "hgroup", "main", "menu", "nav", "ol", "p", "pre",
          "section", "summary", "ul", "li", "dd", "dt", "listing"}
_TABELLE = {"table", "caption", "thead", "tbody", "tfoot", "tr", "td", "th", "colgroup"}
_BESONDERS = _BLOCK | _TABELLE | {"html", "body", "object", "marquee", "applet", "select"}
# An diesen Elementen endet die Suche nach einem offenen Element.
_GRENZE = {"table", "caption", "td", "th", "object", "marquee", "applet"}
_ZELLE = {"td", "th", "caption"}
_ZEILE = _BLOCK | {"tr", "table", "caption", "hr"}

# Kommentare, Deklarationen und Rohtext-Elemente in EINEM Durchgang, links vor
# rechts wie im Browser. Ein Kommentar endet dort an ``-->``, ``--!>`` oder gleich
# bei ``<!-->``; Pythons Parser liess je nach Version auch ``-- >`` gelten – was
# dahinter steht, ist im Browser noch Kommentar.
# Jeder Zweig darf am Textende enden (``\\Z``): ein Muster, das dort scheitert,
# beginnt an der naechsten Stelle von vorn – eine praeparierte Mail aus
# ``<title <title …`` haette den Dienst minutenlang beschaeftigt.
_ROH = re.compile(
    r"<!--(?:-?>|.*?(?:--!?>|\Z))"
    r"|<(?P<tag>style|script|title|iframe|noembed|noframes|textarea)(?=[\s/>])"
    r"(?:=\s*(?:\"[^\"]*(?:\"|\Z)|'[^']*(?:'|\Z))|[^>])*"
    r"(?:>(?P<inhalt>.*?)(?:</(?P=tag)(?=[\s/>])[^>]*(?:>|\Z)|\Z)|\Z)"
    r"|<[!?][^>]*(?:>|\Z)"
    r"|</[^a-zA-Z][^>]*(?:>|\Z)",
    re.I | re.S)
_EINGEBETTET = re.compile(r"data:[a-z]+/[^\"'\s)>]{60,}", re.I)


class _Element:
    __slots__ = ("tag", "attrs", "zustand", "pfad")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.zustand, self.pfad = tag, attrs, None, 0


class _Leser(HTMLParser):
    def __init__(self, regeln: _Regeln):
        super().__init__(convert_charrefs=True)
        self.regeln = regeln
        self.grund = _Zustand()
        self.stapel: list[_Element] = []
        self.offen: dict[str, int] = {}     # offene Elemente je Tag
        self.stumm = ""             # offenes Element ohne Anzeige
        self.stumm_tiefe = 0
        self.zu_tief = False
        self.aus: list[str] = []
        self.weg = 0
        self.verborgen: list[str] = []
        self.verborgen_laenge = 0
        # Zustand je PFAD: zwei Zellen derselben Tabelle mit denselben Attributen
        # sehen gleich aus. Ohne das prueft jede von tausend Zeilen eines
        # Newsletters jede Regel neu (gemessen 23 s statt 1 s).
        self.pfade: dict[tuple, tuple] = {}

    # -- Stil -----------------------------------------------------------
    def _stil(self, tag: str, attrs: dict, vorfahren: list) -> dict:
        """Kaskade: Regeln nach Gewicht und Folge, dann inline, dann !important."""
        treffer = sorted(self.regeln.fuer(tag, attrs, vorfahren), key=lambda r: (r[0], r[1]))
        eigene = deklarationen(attrs.get("style", "")) if attrs.get("style") else []
        stil: dict[str, str] = {}
        for wichtig in (False, True):
            for _, _, deks in treffer:
                for n, w, i in deks:
                    if i == wichtig:
                        stil[n] = w
            for n, w, i in eigene:
                if i == wichtig:
                    stil[n] = w
        return stil

    def _rechnen(self, i: int) -> None:
        """Zustand des Elements an Stelle ``i`` aus seinem Elternteil."""
        e = self.stapel[i]
        oben = self.stapel[i - 1] if i else None
        schluessel = (oben.pfad if oben else 0, e.tag, tuple(e.attrs.items()))
        da = self.pfade.get(schluessel)
        if da is None:
            z = _anwenden(oben.zustand if oben else self.grund, e.tag, e.attrs,
                          self._stil(e.tag, e.attrs, self.stapel[:i]))
            da = self.pfade[schluessel] = (len(self.pfade) + 1, z)
        e.pfad, e.zustand = da

    def _neu_rechnen(self, ab: int) -> None:
        for i in range(ab, len(self.stapel)):
            self._rechnen(i)

    # -- Stapel ---------------------------------------------------------
    def _auf(self, tag: str, attrs: dict) -> None:
        if len(self.stapel) >= TIEFE_MAX:
            self.zu_tief = True
            return
        self.stapel.append(_Element(tag, attrs))
        self.offen[tag] = self.offen.get(tag, 0) + 1
        self._rechnen(len(self.stapel) - 1)

    def _weg_vom_stapel(self, von: int, bis: int) -> None:
        for e in self.stapel[von:bis]:
            self.offen[e.tag] -= 1
        del self.stapel[von:bis]

    def _bis(self, i: int) -> None:
        """Den Stapel bis einschliesslich ``i`` schliessen. Formatierung, die
        dabei nur MITgeschlossen wird, oeffnet der Browser danach wieder – ausser
        eine Tabellenzelle endet."""
        oben = self.stapel[i + 1:]
        zelle = max([n for n, e in enumerate(oben) if e.tag in _ZELLE], default=-1)
        offen = [] if self.stapel[i].tag in _ZELLE | {"table", "tr"} else \
            [e for e in oben[zelle + 1:] if e.tag in _FORMAT]
        self._weg_vom_stapel(i, len(self.stapel))
        for e in offen:
            self._auf(e.tag, e.attrs)

    def _suche(self, tags, grenze) -> int:
        if not any(self.offen.get(x) for x in tags):
            return -1
        for i in range(len(self.stapel) - 1, -1, -1):
            if self.stapel[i].tag in tags:
                return i
            if self.stapel[i].tag in grenze:
                return -1
        return -1

    def _schliesse(self, tags, grenze) -> None:
        i = self._suche(tags, grenze)
        if i >= 0:
            self._bis(i)

    # -- Ereignisse -----------------------------------------------------
    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if self.stumm:
            if t == self.stumm:
                self.stumm_tiefe += 1
            return
        if t in _STUMM:
            self.stumm, self.stumm_tiefe = t, 1
            return
        # Bei doppelten Attributen gewinnt im Browser das ERSTE.
        a: dict[str, str] = {}
        for n, w in attrs:
            a.setdefault((n or "").lower(), "" if w is None else str(w))
        if t in ("html", "body"):
            # Nie auf den Stapel: ihr Ende-Tag beendet im Browser nichts.
            stil = self._stil(t, a, [])
            self.grund = _anwenden(self.grund, t, a, stil)
            self.pfade.clear()
            self._neu_rechnen(0)
            return
        if t == "head":
            return
        if t == "br":
            self.aus.append("\n")
            return
        if t in _LEER:
            if t == "hr":
                self._schliesse({"p"}, _GRENZE | {"button"})
                self.aus.append("\n")
            return
        if t in _BLOCK:
            # ``<table>`` steht bewusst NICHT hier: ohne Doctype bleibt sie im
            # offenen ``<p>`` – im Zweifel gilt der Zustand des Absatzes weiter.
            self._schliesse({"p"}, _GRENZE | {"button"})
        if t == "li":
            self._schliesse({"li"}, _GRENZE | {"ul", "ol", "menu", "dir"})
        elif t in ("dd", "dt"):
            self._schliesse({"dd", "dt"}, _GRENZE | {"dl"})
        elif t in ("td", "th"):
            self._schliesse({"td", "th"}, {"table"})
        elif t == "tr":
            self._schliesse({"tr"}, {"table"})
        elif t in ("thead", "tbody", "tfoot", "caption", "colgroup"):
            self._schliesse({"thead", "tbody", "tfoot", "caption", "colgroup"}, {"table"})
        elif t == "option":
            self._schliesse({"option"}, {"select"})
        elif t == "a":
            self._schliesse({"a"}, _GRENZE)
        if t in _ZEILE:
            self.aus.append("\n")
        elif t in ("td", "th"):
            self.aus.append(" ")
        self._auf(t, a)
        if t == "li":
            self._schreibe("- ", zaehlen=False)

    def handle_startendtag(self, tag, attrs):
        # ``<div/>`` ist im Browser ein OFFENES div.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        t = tag.lower()
        if self.stumm:
            if t == self.stumm:
                self.stumm_tiefe -= 1
                if self.stumm_tiefe <= 0:
                    self.stumm = ""
            return
        if t == "br":
            self.aus.append("\n")
            return
        if t in _LEER or t in ("html", "body", "head"):
            return
        if t in _ZEILE:
            self.aus.append("\n")
        if t in _FORMAT:
            i = self._suche({t}, _GRENZE)
            if i < 0:
                return
            # Bloecke DARIN bleiben offen, nur die Formatierung endet.
            rest = [e for e in self.stapel[i + 1:]]
            if any(e.tag in _BESONDERS for e in rest):
                self._weg_vom_stapel(i, i + 1)
                self._neu_rechnen(i)
            else:
                self._bis(i)
            return
        if t in _TABELLE:
            i = self._suche({t}, set() if t == "table" else {"table"})
        elif t in _BLOCK or t in ("object", "marquee", "applet", "select"):
            ziel = {"h1", "h2", "h3", "h4", "h5", "h6"} if re.fullmatch(r"h[1-6]", t) else {t}
            i = self._suche(ziel, _GRENZE - {t})
        else:
            # ``</span>`` & Co.: an einem Block endet die Suche, das Ende-Tag
            # verfaellt – ``<span style="display:none"><div></span>`` bleibt zu.
            i = self._suche({t}, _BESONDERS)
        if i >= 0:
            self._bis(i)

    def handle_data(self, data):
        self._schreibe(data)

    def _schreibe(self, text: str, zaehlen: bool = True) -> None:
        if not text:
            return
        z = self.stapel[-1].zustand if self.stapel else self.grund
        if self.stumm:
            # ``<template>``, ``<video>`` …: nichts davon wird angezeigt.
            self._verstecken(text)
            return
        if self.zu_tief or not z.text_sichtbar():
            if zaehlen:
                self._verstecken(text)
            return
        self.aus.append(text if z.roh else re.sub(r"[ \t\r\n\f\v]+", " ", text))


    def _verstecken(self, text: str) -> None:
        n = _zaehlen(text)
        self.weg += n
        if n and self.verborgen_laenge < VERBORGEN_MAX:
            self.verborgen.append(text)
            self.verborgen_laenge += len(text)


_FUELLER = re.compile("[\\s\u00a0\u00ad\u034f\u200b-\u200f\u2007\u2060\ufeff\u2800]+")


def _zaehlen(text: str) -> int:
    """Zeichen ohne Leerraum und Fuellzeichen (Newsletter fuellen den
    Vorschautext mit hunderten davon auf – das ist kein Text)."""
    return len(_FUELLER.sub("", text))


def _glaetten(t: str) -> str:
    t = t.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t\f\v]+", " ", t)
    t = re.sub(r" ?\n ?", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _grob(roh: str) -> str:
    """Text ohne Pruefung, in LINEARER Zeit (``<[^>]+>`` und ``.*?</\\1>``
    liefen bei vielen offenen ``<`` quadratisch)."""
    import html as _h
    raus, pos, klein = [], 0, roh.lower()
    while True:
        m = re.compile(r"<(script|style|head)\b").search(klein, pos)
        if not m:
            raus.append(roh[pos:])
            break
        raus.append(roh[pos:m.start()])
        ende = klein.find("</" + m.group(1), m.end())
        if ende < 0:
            break
        pos = klein.find(">", ende)
        pos = len(roh) if pos < 0 else pos + 1
    t = " ".join(raus)
    t = re.sub(r"(?i)<\s*(br|/p|/div|/tr)\s*/?>", "\n", t)
    t = re.sub(r"<[^<>]*>", " ", t).replace("<", " ")
    return _glaetten(_h.unescape(t))


def _aus_html_direkt(html: str) -> Ergebnis:
    """Die eigentliche Pruefung im EIGENEN Prozess – nur ueber ``aus_html``."""
    roh = str(html or "")
    if not roh.strip():
        return Ergebnis()
    e = Ergebnis()
    try:
        roh = _EINGEBETTET.sub("data:,", roh.replace("\x00", ""))
        if len(roh) > HTML_MAX:
            roh, e.gekuerzt = roh[:HTML_MAX], True
        regeln = _Regeln()

        def ersatz(m):
            if (m.group("tag") or "").lower() == "style":
                regeln.einlesen(m.group("inhalt") or "")
            return ""
        leser = _Leser(regeln)
        try:
            leser.feed(_ROH.sub(ersatz, roh))
            leser.close()
        except _ZuAufwendig:
            e.gekuerzt = True
        if regeln.voll:
            # Regeln nach der ``REGELN_MAX``-ten blieben ungelesen – sagen (P9).
            e.ungeprueft = True
        e.text, n = zeichen_saeubern(_glaetten("".join(leser.aus)))
        e.weg = leser.weg + n
        e.verborgen = _glaetten(" ".join(leser.verborgen))[:VERBORGEN_MAX]
    except Exception as f:  # noqa: BLE001
        print("[Mail] Sichtbarkeit nicht pruefbar (%s: %s) – Text ohne Pruefung."
              % (type(f).__name__, f), flush=True)
        e.text, e.weg = zeichen_saeubern(_grob(roh))
        e.ungeprueft = True
    return e


_plaetze = threading.BoundedSemaphore(GLEICHZEITIG)


def _zurueck(grund: str) -> Ergebnis:
    print("[Mail] Sichtbarkeit: %s – Text zurueckgehalten." % grund, flush=True)
    return Ergebnis(zurueckgehalten=True)


def aus_html(html: str) -> Ergebnis:
    """Sichtbarer Text einer HTML-Nachricht. Wirft nicht.

    Scheitert das Lesen, kommt der Text OHNE Pruefung zurueck (``ungeprueft``,
    Grund im Journal): eine Mail, die sich gar nicht lesen laesst, ist fuer den
    Benutzer der groessere Schaden – und der Hinweis sagt es. Braucht die
    Pruefung laenger als ``ZEIT_S``, kommt KEIN Text zurueck
    (``zurueckgehalten``): das kann ein Absender herbeifuehren, ein Scheitern
    beim Lesen nicht.

    Blockiert bis zu ``ZEIT_S`` (Warten auf den Kindprozess, ohne GIL) – aus der
    Ereignisschleife nur ueber ``asyncio.to_thread``.
    """
    roh = str(html or "")
    if len(roh) <= DIREKT_MAX:
        return _aus_html_direkt(roh)
    if not _plaetze.acquire(timeout=ZEIT_S):
        return _zurueck("alle %d Plaetze belegt" % GLEICHZEITIG)
    try:
        p = subprocess.run(
            [sys.executable, "-I", os.path.abspath(__file__), str(SPEICHER_BYTES), str(ZEIT_S)],
            input=roh.encode("utf-8", "surrogatepass"), stdout=subprocess.PIPE,
            stderr=None, timeout=ZEIT_S, check=False)
    except subprocess.TimeoutExpired:
        return _zurueck("Frist von %d s abgelaufen" % ZEIT_S)
    except OSError as f:
        return _zurueck("Pruefprozess nicht startbar (%s)" % f)
    finally:
        _plaetze.release()
    if p.returncode != 0:
        return _zurueck("Pruefprozess endete mit %s" % p.returncode)
    try:
        d = json.loads(p.stdout.decode("utf-8", "surrogatepass"))
        return Ergebnis(**{f.name: d[f.name] for f in fields(Ergebnis)})
    except (ValueError, KeyError, TypeError) as f:
        return _zurueck("Antwort des Pruefprozesses unlesbar (%s)" % f)


def aus_text(text: str) -> Ergebnis:
    """Reiner Text: nur die unsichtbaren Zeichen fallen weg."""
    t, n = zeichen_saeubern(text)
    return Ergebnis(text=t, weg=n)


def _kind(argv: list) -> int:
    """Kindprozess: HTML auf stdin, ``Ergebnis`` als JSON auf stdout.

    Grenzen setzt das Kind SELBST vor dem ersten Lesen (kein ``preexec_fn`` – im
    Dienst laufen Threads). Der CPU-Deckel gilt auch dann, wenn der Dienst
    stirbt und niemand mehr die Frist durchsetzt."""
    import resource
    speicher, zeit = int(argv[0]), int(argv[1])
    resource.setrlimit(resource.RLIMIT_AS, (speicher, speicher))
    resource.setrlimit(resource.RLIMIT_CPU, (zeit, zeit + 2))
    aus = sys.stdout
    sys.stdout = sys.stderr      # Journalzeilen nicht in die Antwort
    roh = sys.stdin.buffer.read().decode("utf-8", "surrogatepass")
    e = _aus_html_direkt(roh)
    aus.write(json.dumps(asdict(e), ensure_ascii=True))
    aus.flush()
    return 0


if __name__ == "__main__":
    sys.exit(_kind(sys.argv[1:]))
