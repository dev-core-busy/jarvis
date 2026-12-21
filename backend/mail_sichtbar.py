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

NACHGERECHNET STATT UEBERSPRUNGEN (Befund Mythos 5.2, P9, 2026-12-07): ein Wert,
den das Modul nicht ausrechnen konnte (``calc(0px)``, ``opacity:calc(0)``,
``hwb()``/``lab()``, ``var(--x)``), galt als "keine Angabe" – und damit als
sichtbar. Seitdem rechnet es ``calc``/``min``/``max``/``clamp``, die Farbraeume
aus CSS Color 4, Eigenschaften mit ``--`` samt ``var()`` (aufgeloest am
definierenden Element wie im Browser) und die Farbangabe alter Attribute nach
dem Verfahren des HTML-Standards. Was danach immer noch nicht berechenbar ist,
gilt bei einer Eigenschaft, die ueber Sichtbarkeit entscheidet, als UNSICHTBAR.
``transform``, ``scale``, ``translate``, ``rotate`` und ``zoom`` gehen als
Massstab bzw. Verschiebung ein; Inhalte, die kein Browser zeigt (``<rp>``,
``<meter>``, ``<progress>``, ``<desc>`` u. a. in SVG/MathML), gelten als stumm.

WIE DER BROWSER VERWERFEN, IM ZWEIFEL VERSTECKEN (Befunde Mythos 5.2, Q7–Q9,
2026-12-14): eine Ausnahme beim Pruefen gab den Text UNGEPRUEFT weiter – jetzt
wird er zurueckgehalten wie bei der Frist. Eine ungueltige Angabe
(``display:none;display:foo``) ueberschrieb die gueltige davor – jetzt wird sie
verworfen (``_gueltig``). Regeln, deren Geltung das Modul nicht nachrechnet
(``:not()``, Geschwister, ``@supports``/``@container``/``@scope``/``@layer``,
unbekannte @media-Bedingungen, verschachtelte Regeln), galten immer und hoben
so Verstecke auf – jetzt gelten sie nur, wo sie verstecken. Dazu: Deklarationen
hinter einer verschachtelten Regel, logische Eigenschaften (``block-size``,
``inset``), ``clip``/``clip-path``/Masken, eine Abschneidehoehe relativ zur
Schrift und Text in SVG (stumm). Welcher MIME-Teil der Rumpf ist, entscheidet
``darstellung`` (Anhaenge und angehaengte Nachrichten nie).

IM ZWEIFEL BEIDE FASSUNGEN (Befund R4, 2026-12-21, gegen Chrome nachgestellt:
70 Faelle unsichtbar und doch beim Modell): (1) eine Angabe hebt ein Versteck
nur auf, wenn sie in der engen Form von ``_streng`` steht (ein display-Wort,
strikte Zahl, einheitenlos nur 0, strikte Farbformen) – sonst wird mit UND
ohne sie gerechnet; (2) ungewisse Regeln und unsichere Angaben werden einzeln
UND gemeinsam gerechnet (``_fassungen``), jedes Element hat dafuer mehrere
moegliche Zustaende, die an die Kinder vererbt werden – Text ist nur sichtbar,
wenn er es in JEDEM Zustand ist; (3) eine Selektorliste mit einem nicht
gelesenen Glied und eine nicht genau gelesene @media-Abfrage sind ungewiss;
(4) ``@layer`` geht mit Rang in die Kaskade ein; (5) unbekannte Einheit: 0
bleibt 0, sonst unsichtbar; (6) ``REGELN_MAX`` ueberschritten = zurueckgehalten.
Der Abschneidekasten eines Vorfahren gilt auch fuer Kinder mit groesserer
Schrift. Die Faelle stehen in ``tests/lib/mail_sichtbar_faelle.py``, ihre
Einteilung misst ``tests/test_mail_sichtbar_chrome.py`` im echten Browser.

Nur Standardbibliothek, ohne Postfach pruefbar (``tests/test_mail_sichtbar.py``).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import subprocess
import sys
import threading
import time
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
# Plaetze je Benutzer und fuer den Regel-Laeufer (Befund R5, Rest von Q11): bis
# dahin belegte EIN Benutzer alle vier (eine 690-KB-Mail haelt einen Platz 10 s),
# und jede andere Mail – auch die der Regel-Automatik – wurde sofort
# zurueckgehalten. Jetzt hoechstens PLAETZE_JE_BENUTZER je Benutzer, und
# PLAETZE_REGEL bleiben fuer den Regel-Laeufer frei.
PLAETZE_JE_BENUTZER = 2
PLAETZE_REGEL = 1
# Zeitbudget einer Anfrage fuer ALLE ihre Pruefungen zusammen (Q11): eine
# Auswertung bringt bis zu 30 Nachrichten mit – je ZEIT_S waeren das Minuten.
BUDGET_S = 30
# Eigener Pool fuer die Add-in-Wege (Q11, wie P11 bei der Sprachausgabe):
# hoechstens so viele Auftraege warten zusaetzlich zu den laufenden, je Benutzer
# hoechstens JE_BENUTZER (laufend + wartend). Darueber ``Ausgelastet``.
POOL_GROESSE = 2
WARTEND_MAX = 6
JE_BENUTZER = 2

SCHRIFT_MIN_PX = 2 * 96 / 72        # 2 Punkt
KONTRAST_MIN = 1.25                 # #e5e5e5 auf Weiss; #999 hat 2,8
DECKKRAFT_MIN = 0.1
WEIT_WEG_PX = -400                  # aus dem Bild geschoben
WEIT_RECHTS_PX = 2000               # rechts aus dem Bild (Fensterbreite 1200)
UNSCHARF_PX = 4.0                   # filter:blur ab hier unlesbar
# Eigene Eigenschaften (``--x``): hoechstens so viele Namen je Element-Kette, so
# tief verschachtelte ``var()`` und so lang darf ein eingesetzter Wert werden.
# Was darueber liegt, gilt als nicht berechenbar – im Zweifel unsichtbar.
VARIABLEN_MAX = 200
VAR_TIEFE = 8
VAR_LAENGE = WERT_MAX * 4
# Ungewisse Teile je Element, bis zu denen JEDE Kombination gerechnet wird, und
# Zustaende je Element, die an die Kinder weitergehen (R4).
KOMBI_MAX = 5
ZUSTAENDE_MAX = 16
# Mehr ungewisse Teile an EINEM Element schreibt keine Mailvorlage – das
# Element gilt dann als versteckt (im Zweifel unsichtbar), statt dass die Mail
# bestimmt, wie lange gerechnet wird.
TEILE_MAX = 32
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
    # Fiel versteckter Text weg, weil die Sammelstelle voll war (``VERBORGEN_MAX``)?
    # Ein eigenes Merkmal (2026-12-18): die Laenge von ``verborgen`` sagt es nicht –
    # gezaehlt wird beim Sammeln die ROHE Laenge, gekuerzt nach ``_glaetten``. Ein
    # Zeichen plus VERBORGEN_MAX Leerzeichen fuellte die Stelle, wurde geglaettet
    # kurz, und alles danach Versteckte ging ungesehen in eine Weiterleitung.
    verborgen_abgeschnitten: bool = False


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
        teile.append("die Nachricht ließ sich nicht auf unsichtbare Stellen prüfen (zu aufwendig, "
                     "nicht lesbar oder die Prüfung war gerade ausgelastet), ihr Text wurde deshalb nicht übernommen – bitte im "
                     "Mailprogramm lesen")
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
        # Systemfarben, wie ein heller Arbeitsplatz sie zeigt (Outlook schreibt sie).
        # VOLLSTAENDIG (Q9): seit ungueltige Werte verworfen werden, waere eine
        # fehlende Systemfarbe "ungueltig" – und die Angabe davor bliebe stehen.
        "window ffffff|windowtext 000000|canvas ffffff|canvastext 000000|"
        "buttonface f0f0f0|buttontext 000000|buttonborder 767676|field ffffff|fieldtext 000000|"
        "graytext 6d6d6d|highlight 0078d7|highlighttext ffffff|linktext 0000ee|"
        "visitedtext 551a8b|activetext ff0000|mark ffff00|marktext 000000|"
        "selecteditem 0078d7|selecteditemtext ffffff|accentcolor 0078d7|accentcolortext ffffff|"
        "activeborder ffffff|activecaption ffffff|appworkspace ffffff|background ffffff|"
        "buttonhighlight f0f0f0|buttonshadow f0f0f0|captiontext 000000|inactiveborder ffffff|"
        "inactivecaption ffffff|inactivecaptiontext 6d6d6d|infobackground ffffff|"
        "infotext 000000|menu ffffff|menutext 000000|scrollbar ffffff|threeddarkshadow 767676|"
        "threedface f0f0f0|threedhighlight 767676|threedlightshadow 767676|"
        "threedshadow 767676|windowframe 767676").split("|"):
    _n, _h = _z.split()
    _NAMEN[_n] = tuple(int(_h[_i:_i + 2], 16) for _i in (0, 2, 4)) + (1.0,)

_WEISS = (255, 255, 255, 1.0)
_SCHWARZ = (0, 0, 0, 1.0)
_LINKBLAU = (0, 0, 238, 1.0)
# Farbe, die das Modul nicht berechnen kann (``color-mix()``, ``light-dark()``,
# relative Farben, ein nicht aufloesbares ``var()``): Text darin bzw. darauf gilt
# als unsichtbar, bis ein Kind eine bekannte Farbe setzt (P9).
_UNKLAR = (-1, -1, -1, -1.0)
_FUNKTION = re.compile(r"^([a-z0-9-]+)\((.*)\)$", re.S)


def _anteil(w: str, voll: float) -> float:
    w = w.strip()
    if w == "none":
        return 0.0
    v = float(w[:-1]) / 100 * voll if w.endswith("%") else float(w)
    return max(0.0, min(voll, v))


def _zahl(w: str, prozent: float = 1.0) -> float:
    """Komponente einer Farbe ohne Begrenzung (``%`` bezogen auf ``prozent``)."""
    w = w.strip()
    if w == "none":
        return 0.0
    return float(w[:-1]) / 100 * prozent if w.endswith("%") else float(w)


_WINKEL = {"deg": 1.0, "grad": 0.9, "rad": 180 / 3.141592653589793, "turn": 360.0, "": 1.0}


def _winkel(w: str):
    """Winkel in Grad – ``None``, wenn nicht lesbar."""
    m = re.fullmatch(r"([+-]?(?:\.\d+|\d+(?:\.\d*)?)(?:e[+-]?\d+)?)(deg|grad|rad|turn)?", w.strip())
    if not m:
        return 0.0 if w.strip() == "none" else None
    return float(m.group(1)) * _WINKEL[m.group(2) or ""]


def _gamma(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _linear(c: float) -> float:
    return c / 12.92 if abs(c) <= 0.04045 else ((abs(c) + 0.055) / 1.055) ** 2.4 * (1 if c >= 0 else -1)


def _mal(m, v):
    return [m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3)]


# Matrizen aus CSS Color 4 (Anhang "Sample code for color conversions").
_XYZ65_SRGB = ((3.2409699419045226, -1.537383177570094, -0.4986107602930034),
               (-0.9692436362808796, 1.8759675015077202, 0.04155505740717559),
               (0.05563007969699366, -0.20397695888897652, 1.0569715142428786))
_D50_D65 = ((0.955473421488075, -0.02309845494876471, 0.06325924320057072),
            (-0.0283697093338637, 1.0099953980813041, 0.021041441191917323),
            (0.012314014864481998, -0.020507649298898964, 1.330365926242124))
_P3_XYZ65 = ((0.4865709486482162, 0.26566769316909306, 0.1982172852343625),
             (0.2289745640697488, 0.6917385218365064, 0.079286914093745),
             (0.0, 0.04511338185890264, 1.043944368900976))
_D50_WEISS = (0.3457 / 0.3585, 1.0, (1.0 - 0.3457 - 0.3585) / 0.3585)


def _aus_linear(rgb, a):
    return tuple(round(_gamma(c) * 255) for c in rgb) + (a,)


def _lab(l, a, b):
    """CIE Lab (D50) -> lineares sRGB."""
    k, e = 24389 / 27, 216 / 24389
    f1 = (l + 16) / 116
    f0, f2 = a / 500 + f1, f1 - b / 200
    x = f0 ** 3 if f0 ** 3 > e else (116 * f0 - 16) / k
    y = ((l + 16) / 116) ** 3 if l > k * e else l / k
    z = f2 ** 3 if f2 ** 3 > e else (116 * f2 - 16) / k
    xyz50 = [x * _D50_WEISS[0], y * _D50_WEISS[1], z * _D50_WEISS[2]]
    return _mal(_XYZ65_SRGB, _mal(_D50_D65, xyz50))


def _oklab(l, a, b):
    """OKLab -> lineares sRGB."""
    l_ = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return [4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
            -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
            -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_]


def _polar(c, h):
    import math
    return c * math.cos(math.radians(h)), c * math.sin(math.radians(h))


def _funktion_farbe(name: str, teile: list):
    """Farbfunktionen aus CSS Color 4 – ``None``, wenn unbekannt oder unlesbar."""
    a = 1.0
    if name == "color":
        if len(teile) not in (4, 5):
            return None
        raum, teile = teile[0], teile[1:]
    elif len(teile) not in (3, 4):
        return None
    if len(teile) == 4:
        a = _anteil(teile[3], 1.0)
    w = teile[:3]
    if name in ("rgb", "rgba"):
        return tuple(round(_anteil(t, 255.0)) for t in w) + (a,)
    if name in ("hsl", "hsla", "hwb"):
        import colorsys
        h = _winkel(w[0])
        if h is None:
            return None
        if name == "hwb":
            weiss, schwarz = _anteil(w[1], 100.0) / 100, _anteil(w[2], 100.0) / 100
            if weiss + schwarz >= 1:
                g = round(weiss / (weiss + schwarz) * 255)
                return (g, g, g, a)
            r, g, b = colorsys.hls_to_rgb((h % 360) / 360, 0.5, 1.0)
            return tuple(round((c * (1 - weiss - schwarz) + weiss) * 255) for c in (r, g, b)) + (a,)
        r, g, b = colorsys.hls_to_rgb((h % 360) / 360, _anteil(w[2], 1.0), _anteil(w[1], 1.0))
        return (round(r * 255), round(g * 255), round(b * 255), a)
    if name in ("lab", "lch"):
        l = max(0.0, min(100.0, _zahl(w[0], 100.0)))
        if name == "lab":
            x, y = _zahl(w[1], 125.0), _zahl(w[2], 125.0)
        else:
            h = _winkel(w[2])
            if h is None:
                return None
            x, y = _polar(max(0.0, _zahl(w[1], 150.0)), h)
        return _aus_linear(_lab(l, x, y), a)
    if name in ("oklab", "oklch"):
        l = max(0.0, min(1.0, _zahl(w[0], 1.0)))
        if name == "oklab":
            x, y = _zahl(w[1], 0.4), _zahl(w[2], 0.4)
        else:
            h = _winkel(w[2])
            if h is None:
                return None
            x, y = _polar(max(0.0, _zahl(w[1], 0.4)), h)
        return _aus_linear(_oklab(l, x, y), a)
    if name == "color":
        v = [_zahl(t, 1.0) for t in w]
        if raum == "srgb":
            return tuple(round(max(0.0, min(1.0, c)) * 255) for c in v) + (a,)
        if raum == "srgb-linear":
            return _aus_linear(v, a)
        if raum == "display-p3":
            return _aus_linear(_mal(_XYZ65_SRGB, _mal(_P3_XYZ65, [_linear(c) for c in v])), a)
        if raum in ("xyz", "xyz-d65"):
            return _aus_linear(_mal(_XYZ65_SRGB, v), a)
        if raum == "xyz-d50":
            return _aus_linear(_mal(_XYZ65_SRGB, _mal(_D50_D65, v)), a)
    return None


def _alt_farbe(w: str):
    """Farbangabe eines ALTEN Attributs (``bgcolor``, ``<font color>``) nach dem
    Verfahren des HTML-Standards ("rules for parsing a legacy colour value") –
    ``color="chucknorris"`` ist im Browser ein dunkles Rot, ``"fffffz"`` fast
    weiss. Wer das nicht nachrechnet, haelt beides fuer "keine Farbe" (P9)."""
    w = w.strip()
    if not w or w.lower() == "transparent":
        return None
    if w.lower() in _NAMEN:
        return _NAMEN[w.lower()]
    if len(w) == 4 and w[0] == "#" and re.fullmatch(r"[0-9a-fA-F]{3}", w[1:]):
        return tuple(int(c * 2, 16) for c in w[1:]) + (1.0,)
    w = "".join("00" if ord(c) > 0xFFFF else c for c in w)[:128]
    if w.startswith("#"):
        w = w[1:]
    w = "".join(c if c in "0123456789abcdefABCDEF" else "0" for c in w)
    while not w or len(w) % 3:
        w += "0"
    n = len(w) // 3
    teile = [w[:n], w[n:2 * n], w[2 * n:]]
    if n > 8:
        teile, n = [s[n - 8:] for s in teile], 8
    while n > 2 and all(s[0] == "0" for s in teile):
        teile, n = [s[1:] for s in teile], n - 1
    if n > 2:
        teile = [s[:2] for s in teile]
    return tuple(int(s, 16) for s in teile) + (1.0,)


def farbe(wert: str, attribut: bool = False):
    """``(r, g, b, a)`` – ``None``, wenn der Wert keine lesbare Farbe ist.

    ``attribut``: Farbangabe alter Attribute (``bgcolor="ffffff"`` ohne #)."""
    if attribut:
        return _alt_farbe(str(wert or ""))
    w = str(wert or "").strip().lower()
    if w in _NAMEN:
        return _NAMEN[w]
    if w == "transparent":
        return (0, 0, 0, 0.0)
    h = w[1:] if w.startswith("#") else ""
    if h and re.fullmatch(r"[0-9a-f]+", h):
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) in (6, 8):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16),
                    int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)
        return None
    m = _FUNKTION.match(w)
    if not m or "(" in m.group(2) or " from " in " " + m.group(2):
        return None
    teile = [t for t in re.split(r"[\s,/]+", m.group(2).strip()) if t]
    try:
        f = _funktion_farbe(m.group(1), teile)
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    if f is None:
        return None
    return tuple(max(0, min(255, c)) for c in f[:3]) + (max(0.0, min(1.0, f[3])),)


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
    """Laenge in px – ``None``, wenn nicht ausrechenbar. ``voll`` = Bezug fuer %.

    ``calc()``, ``min()``, ``max()`` und ``clamp()`` werden gerechnet (P9:
    ``font-size:calc(0px)`` galt als "keine Angabe")."""
    w = str(wert or "").strip().lower()
    if "(" in w:
        r = _rechnen(w, em, voll, "px")
        return r[0] if r else None
    m = _LAENGE.match(w)
    if not m:
        return None
    return _einheit(float(m.group(1)), m.group(2), em, voll)


# Bezugsgroessen der Fenster- und Zeilen-Einheiten (R4: ``font-size:0vmin``,
# ``left:-999vmax`` – unbekannt fiel die Angabe weg, der Text galt als sichtbar).
# Container-Einheiten ohne Container rechnet der Browser wie das kleine Fenster.
_FENSTER_EINHEIT = {}
for _vor in ("", "s", "l", "d"):
    _FENSTER_EINHEIT.update({_vor + "vw": "width", _vor + "vh": "height", _vor + "vi": "width",
                             _vor + "vb": "height", _vor + "vmin": "min", _vor + "vmax": "max"})
_FENSTER_EINHEIT.update({"cqw": "width", "cqh": "height", "cqi": "width", "cqb": "height",
                         "cqmin": "min", "cqmax": "max"})
# Vielfache der Schrift (``em``) bzw. der Wurzelschrift (16 px).
_SCHRIFT_EINHEIT = {"em": 1.0, "ex": 0.5, "ch": 0.5, "cap": 0.7, "ic": 1.0, "lh": 1.2}
_WURZEL_EINHEIT = {"rem": 1.0, "rex": 0.5, "rch": 0.5, "rcap": 0.7, "ric": 1.0, "rlh": 1.2}
_BEKANNT = set(_EINHEIT) | set(_FENSTER_EINHEIT) | set(_SCHRIFT_EINHEIT) | set(_WURZEL_EINHEIT) | {"%"}
# Eine Zahl, wie CSS sie schreibt: keine Ziffer zu wenig (``1.`` ist KEINE Zahl).
_ZAHL_STRENG = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?"
_LAENGE_STRENG = re.compile(r"^(" + _ZAHL_STRENG + r")([a-z]+|%)?$")


def _einheit(z: float, e: str, em: float, voll: float):
    if e in _EINHEIT:
        return z * _EINHEIT[e]
    if e in _SCHRIFT_EINHEIT:
        return z * em * _SCHRIFT_EINHEIT[e]
    if e in _WURZEL_EINHEIT:
        return z * 16.0 * _WURZEL_EINHEIT[e]
    if e == "%":
        return z / 100 * voll
    if e in _FENSTER_EINHEIT:
        a = _FENSTER_EINHEIT[e]
        bezug = min(_FENSTER.values()) if a == "min" else max(_FENSTER.values()) if a == "max" \
            else _FENSTER[a]
        return z / 100 * bezug
    # Unbekannte Einheit (R4): eine Null bleibt null, alles andere ist nicht
    # berechenbar (``_unberechenbar``) und gilt im Zweifel als unsichtbar.
    return 0.0 if z == 0 and re.fullmatch(r"[a-z]+", e or "") else None


def _laenge_streng(w: str, negativ: bool = True) -> bool:
    """Laenge in der Form, die der Browser sicher annimmt: Zahl ohne Leerraum
    zur Einheit, bekannte Einheit, einheitenlos nur ``0`` (R4: ``50`` und
    ``12 px`` verwirft der Browser – das Modul las beide als Laenge)."""
    m = _LAENGE_STRENG.match(w)
    if not m or (negativ is False and w.startswith("-")):
        return False
    if m.group(2) is None:
        return float(m.group(1)) == 0
    return m.group(2) in _BEKANNT


def _unbekannte_einheit(w: str) -> bool:
    """Zahl mit einer Einheit, die das Modul nicht kennt (und nicht null)."""
    m = _LAENGE_STRENG.match(w)
    return bool(m and m.group(2) and m.group(2) not in _BEKANNT and float(m.group(1)) != 0)


# Bausteine fuer ``calc()``: jedes Stueck ist eindeutig, die Zerlegung linear.
_RECHEN_STUECK = re.compile(r"\s*(?:(?P<zahl>(?:\.\d+|\d+(?:\.\d*)?)(?:e[+-]?\d+)?)(?P<einheit>%|[a-z]+)?"
                            r"|(?P<fn>[a-z-]+)\(|(?P<op>[-+*/(),]))")
_RECHEN_FN = {"calc", "min", "max", "clamp"}


def _rechnen(wert: str, em: float, voll: float, art: str):
    """``calc()`` & Co. -> ``(zahl, art)``; ``art`` ist ``"px"`` (Laenge) oder
    ``"zahl"``. ``None``, wenn nicht berechenbar (unbekannte Funktion, ``var()``,
    falsche Einheiten). ``%`` gilt bei ``art="px"`` als Anteil von ``voll``, sonst
    als Hundertstel."""
    stuecke, pos = [], 0
    while pos < len(wert):
        m = _RECHEN_STUECK.match(wert, pos)
        if not m or m.end() == pos:
            if wert[pos:].strip():
                return None
            break
        pos = m.end()
        if m.group("zahl") is not None:
            z, e = float(m.group("zahl")), m.group("einheit") or ""
            if e == "%":
                stuecke.append((z / 100 * voll, "px") if art == "px" else (z / 100, "zahl"))
            elif e:
                px = _einheit(z, e, em, voll)
                if px is None:
                    return None
                stuecke.append((px, "px"))
            else:
                stuecke.append((z, "zahl"))
        elif m.group("fn"):
            if m.group("fn") not in _RECHEN_FN:
                return None
            stuecke.append(("fn", m.group("fn")))
        else:
            stuecke.append(("op", m.group("op")))
    if len(stuecke) > 200:
        return None
    i = [0]

    def nimm():
        x = stuecke[i[0]] if i[0] < len(stuecke) else None
        i[0] += 1
        return x

    def schau():
        return stuecke[i[0]] if i[0] < len(stuecke) else None

    def summe(tiefe):
        a = produkt(tiefe)
        while a is not None and schau() in (("op", "+"), ("op", "-")):
            op = nimm()[1]
            b = produkt(tiefe)
            if b is None or b[1] != a[1]:
                return None
            a = (a[0] + b[0] if op == "+" else a[0] - b[0], a[1])
        return a

    def produkt(tiefe):
        a = einzel(tiefe)
        while a is not None and schau() in (("op", "*"), ("op", "/")):
            op = nimm()[1]
            b = einzel(tiefe)
            if b is None:
                return None
            if op == "*":
                if a[1] == "px" and b[1] == "px":
                    return None
                a = (a[0] * b[0], "px" if "px" in (a[1], b[1]) else "zahl")
            else:
                if b[1] != "zahl" or b[0] == 0:
                    return None
                a = (a[0] / b[0], a[1])
        return a

    def einzel(tiefe):
        if tiefe > 20:
            return None
        x = nimm()
        if x is None:
            return None
        if x == ("op", "-"):
            y = einzel(tiefe + 1)
            return (-y[0], y[1]) if y else None
        if x == ("op", "+"):
            return einzel(tiefe + 1)
        if x == ("op", "("):
            y = summe(tiefe + 1)
            return y if y is not None and nimm() == ("op", ")") else None
        if x[0] == "fn":
            werte = [summe(tiefe + 1)]
            while werte[-1] is not None and schau() == ("op", ","):
                nimm()
                werte.append(summe(tiefe + 1))
            if None in werte or nimm() != ("op", ")") or len({w[1] for w in werte}) != 1:
                return None
            zahlen = [w[0] for w in werte]
            if x[1] == "calc" and len(zahlen) == 1:
                return werte[0]
            if x[1] in ("min", "max"):
                return ((min if x[1] == "min" else max)(zahlen), werte[0][1])
            if x[1] == "clamp" and len(zahlen) == 3:
                return (max(zahlen[0], min(zahlen[1], zahlen[2])), werte[0][1])
            return None
        if x[0] == "op":
            return None
        return x

    r = summe(0)
    if r is None or i[0] != len(stuecke):
        return None
    if art == "px" and r[1] == "zahl":
        # Eine nackte Zahl ist nur als 0 eine Laenge.
        return (0.0, "px") if r[0] == 0 else None
    if art == "zahl" and r[1] != "zahl":
        return None
    return r


def _stuecke(wert: str) -> list:
    """Wert an Leerraum zerlegen, aber nicht in Klammern (``calc(1px + 2px)``)."""
    raus, teil, tiefe = [], [], 0
    for c in wert:
        if c == "(":
            tiefe += 1
        elif c == ")":
            tiefe = max(0, tiefe - 1)
        if c.isspace() and not tiefe:
            if teil:
                raus.append("".join(teil))
                teil = []
        else:
            teil.append(c)
    if teil:
        raus.append("".join(teil))
    return raus


def _unberechenbar(wert: str) -> bool:
    """Ein Funktionswert, den das Modul nicht ausrechnen kann (P9), oder eine
    Laenge mit unbekannter Einheit (R4)."""
    return "(" in wert or _unbekannte_einheit(wert)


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
    g = laenge(w, eltern, eltern)
    if g is None and _unberechenbar(w):
        # Groesse, die das Modul nicht ausrechnen kann – im Zweifel unsichtbar (P9).
        return 0.0
    return g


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
    "transform", "filter", "content-visibility", "-webkit-text-fill-color", "white-space",
    "zoom", "scale", "translate", "rotate",
    # Masken schneiden wie clip-path (Q9)
    "mask", "mask-image", "-webkit-mask", "-webkit-mask-image"}

# Logische Eigenschaften (Q9): ``block-size:0;overflow:hidden`` versteckt wie
# ``height:0``. Abgebildet fuer waagrechte Schrift; die Schwellen gelten in beide
# Richtungen gleich (Breite wie Hoehe, links wie rechts), eine andere
# Schreibrichtung aendert das Urteil deshalb nicht.
_LOGISCH = {
    "block-size": "height", "inline-size": "width", "max-block-size": "max-height",
    "max-inline-size": "max-width", "inset-block-start": "top", "inset-block-end": "bottom",
    "inset-inline-start": "left", "inset-inline-end": "right",
    "margin-block-start": "margin-top", "margin-inline-start": "margin-left",
    "overflow-block": "overflow-y", "overflow-inline": "overflow-x"}
# Kurzformen: Wert-Stuecke -> physische Eigenschaften (wie bei ``margin``).
_KURZ = {
    "inset": ("top", "right", "bottom", "left"),
    "inset-block": ("top", "bottom"), "inset-inline": ("left", "right"),
    "margin-block": ("margin-top",), "margin-inline": ("margin-left",)}

_GLOBAL = {"inherit", "initial", "unset", "revert", "revert-layer"}
_ZAHL = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?")
_DISPLAY = {
    "none", "contents", "block", "inline", "inline-block", "flex", "inline-flex", "grid",
    "inline-grid", "table", "inline-table", "table-row-group", "table-header-group",
    "table-footer-group", "table-row", "table-cell", "table-column-group", "table-column",
    "table-caption", "list-item", "flow", "flow-root", "run-in", "ruby", "ruby-base",
    "ruby-text", "ruby-base-container", "ruby-text-container", "math", "-webkit-box",
    "-webkit-inline-box", "-ms-flexbox", "-ms-inline-flexbox", "-ms-grid", "-moz-box"}
_GROESSEN_WORT = {"auto", "min-content", "max-content", "fit-content", "stretch",
                  "-webkit-fill-available", "-moz-available", "-webkit-min-content",
                  "-webkit-max-content", "-moz-min-content", "-moz-max-content"}
_UEBERLAUF = {"visible", "hidden", "clip", "scroll", "auto", "overlay"}
_WEISSRAUM = {"normal", "pre", "nowrap", "pre-wrap", "pre-line", "break-spaces", "collapse",
              "preserve", "preserve-breaks", "preserve-spaces", "wrap", "discard",
              "trim-inner", "discard-before", "discard-after"}
_KASTEN = {"margin-box", "border-box", "padding-box", "content-box", "fill-box", "stroke-box",
           "view-box"}
_SCHRIFT_SYSTEM = {"caption", "icon", "menu", "message-box", "small-caption", "status-bar"}
_SCHRIFT_VOR = {"normal", "italic", "oblique", "small-caps", "bold", "bolder", "lighter",
                "ultra-condensed", "extra-condensed", "condensed", "semi-condensed",
                "semi-expanded", "expanded", "extra-expanded", "ultra-expanded"}
_GRUND_WORT = {"none", "left", "right", "top", "bottom", "center", "repeat", "repeat-x",
               "repeat-y", "no-repeat", "space", "round", "scroll", "fixed", "local", "auto",
               "cover", "contain", "border-box", "padding-box", "content-box", "text", "/", ","}


def _ist_laenge(w: str, negativ: bool = True) -> bool:
    # Eine unbekannte Einheit gilt (R4): verworfen liesse sie die Angabe davor
    # stehen – die Auswertung liest sie als unsichtbar.
    if _unbekannte_einheit(w):
        return negativ or not w.startswith("-")
    px = laenge(w, 16.0, 100.0)
    return px is not None and (negativ or px >= 0)


def _ist_zahl(w: str, prozent: bool = True) -> bool:
    if prozent and w.endswith("%"):
        w = w[:-1]
    return bool(_ZAHL.fullmatch(w))


def _schrift_kurz_gueltig(w: str) -> bool:
    """``font``: ``[stil variante gewicht breite] groesse[/zeile] familie`` oder
    eine Systemschrift."""
    if w in _SCHRIFT_SYSTEM:
        return True
    t = _stuecke(re.sub(r"\s*/\s*", "/", w))
    for i, x in enumerate(t):
        groesse, _, zeile = x.partition("/")
        if groesse in _GROESSEN or groesse in ("smaller", "larger") \
                or ((not _ZAHL.fullmatch(groesse) or float(groesse) == 0) and _ist_laenge(groesse, False)):
            if zeile and not (zeile == "normal" or _ist_zahl(zeile) or _ist_laenge(zeile, False)):
                return False
            return i + 1 < len(t)          # dahinter muss eine Familie stehen
        if not (x in _SCHRIFT_VOR or (_ZAHL.fullmatch(x) and 1 <= float(x) <= 1000)
                or _winkel(x) is not None and x[-1:].isalpha()):
            return False
    return False


def _grund_gueltig(w: str) -> bool:
    """``background``-Kurzform: jedes Stueck muss ein Baustein sein, eine Farbe
    hoechstens einmal und nur in der letzten Ebene."""
    ebenen = [e for e in re.split(r",(?![^(]*\))", w)]
    for n, ebene in enumerate(ebenen):
        farben = 0
        for x in _stuecke(ebene.replace("/", " / ")):
            if x in _GRUND_WORT or "(" in x or _ist_laenge(x):
                continue
            if x == "currentcolor" or farbe(x) is not None:
                farben += 1
                if farben > 1 or n < len(ebenen) - 1:
                    return False
                continue
            return False
    return True


def _gueltig(n: str, w: str) -> bool:
    """Ist der Wert fuer die Eigenschaft gueltig? Ein Browser VERWIRFT eine
    ungueltige Deklaration – die fruehere bleibt stehen (Q9: mit
    ``display:none;display:foo`` galt die zweite, und der Text als sichtbar).

    Werte mit einer Funktion (``calc()``, ``env()``, unbekannte) gelten hier als
    gueltig: die Auswertung darunter behandelt, was sie nicht ausrechnen kann,
    als unsichtbar – verworfen haette sie eine versteckende Angabe davor
    wieder freigegeben UND eine gueltige versteckende uebergangen."""
    if not w:
        return False
    if w in _GLOBAL or "(" in w:
        return True
    t = w.split()
    if n == "display":
        return 0 < len(t) <= 3 and all(x in _DISPLAY for x in t)
    if n == "visibility":
        return w in ("visible", "hidden", "collapse")
    if n == "opacity":
        return _ist_zahl(w)
    if n == "font-size":
        return w in _GROESSEN or w in ("smaller", "larger", "math") or _ist_laenge(w, False)
    if n == "font":
        return _schrift_kurz_gueltig(w)
    if n in ("color", "-webkit-text-fill-color", "background-color"):
        return w == "currentcolor" or farbe(w) is not None
    if n == "background":
        return _grund_gueltig(w)
    if n == "background-image":
        return w == "none"
    if n == "mso-hide":
        return w in ("all", "none")
    if n in ("height", "width", "max-height", "max-width"):
        return w in _GROESSEN_WORT or (w == "none" and n.startswith("max-")) or _ist_laenge(w, False)
    if n == "overflow":
        return 0 < len(t) <= 2 and all(x in _UEBERLAUF for x in t)
    if n in ("overflow-x", "overflow-y"):
        return w in _UEBERLAUF
    if n == "position":
        return w in ("static", "relative", "absolute", "fixed", "sticky", "-webkit-sticky")
    if n in ("left", "top", "right", "bottom", "margin-left", "margin-top"):
        return w == "auto" or _ist_laenge(w)
    if n == "margin":
        return 0 < len(t) <= 4 and all(x == "auto" or _ist_laenge(x) for x in t)
    if n == "text-indent":
        return sum(1 for x in t if _ist_laenge(x)) == 1 \
            and all(_ist_laenge(x) or x in ("hanging", "each-line") for x in t)
    if n == "clip":
        return w == "auto"
    if n == "clip-path":
        return w == "none" or all(x in _KASTEN for x in t)
    if n in ("transform", "filter"):
        return w == "none"
    if n == "content-visibility":
        return w in ("visible", "hidden", "auto")
    if n == "white-space":
        return all(x in _WEISSRAUM for x in t)
    if n == "zoom":
        return w in ("normal", "reset") or (_ist_zahl(w) and not w.startswith("-"))
    if n == "scale":
        return w == "none" or (0 < len(t) <= 3 and all(_ist_zahl(x) for x in t))
    if n == "translate":
        return w == "none" or (0 < len(t) <= 3 and all(_ist_laenge(x) for x in t))
    if n == "rotate":
        return w == "none" or (0 < len(t) <= 4 and _winkel(t[-1]) is not None
                               and all(x in ("x", "y", "z") or _ist_zahl(x, False) for x in t[:-1]))
    # Masken: jede Angabe ausser ``none`` versteckt ohnehin.
    return True


# ── Positivliste: welche Angabe darf ein Versteck AUFHEBEN (R4) ─────────────
#
# Befund R4 (2026-12-21): ``_gueltig`` nahm mehr an als der Browser
# (``opacity:1.``, ``font-size:12 px``, ``display:block block``,
# ``color:rgb(0 0 0 1)``, ``font:bold bold 12px a``). Der Browser verwirft so
# eine Angabe, das Modul liess sie das Versteck davor aufheben. Eine zweite,
# noch genauere Nachbildung des Browsers waere wieder an einer Stelle zu
# grosszuegig. Deshalb die Umkehrung: was nicht in der engen Form unten steht,
# ist UNSICHER – die Auswertung rechnet dann mit und ohne die Angabe, und der
# Text gilt als versteckt, wenn eine der beiden Fassungen ihn versteckt.

_DISPLAY_AUSSEN = {"block", "inline", "run-in"}
_DISPLAY_INNEN = {"flow", "flow-root", "table", "flex", "grid", "ruby", "math"}
_N = _ZAHL_STRENG
_NP = r"(?:%s%%?|none)" % _N
_W = r"%s(?:deg|grad|rad|turn)?" % _N
_FARB_STRENG = re.compile(
    r"^(?:rgba?\(\s*(?:{n}\s*,\s*{n}\s*,\s*{n}|{n}%\s*,\s*{n}%\s*,\s*{n}%)(?:\s*,\s*{n}%?)?\s*\)"
    r"|rgba?\(\s*{np}\s+{np}\s+{np}(?:\s*/\s*{np})?\s*\)"
    r"|hsla?\(\s*{w}\s*,\s*{n}%\s*,\s*{n}%(?:\s*,\s*{n}%?)?\s*\)"
    r"|(?:hsla?|hwb)\(\s*(?:{w}|none)\s+{np}\s+{np}(?:\s*/\s*{np})?\s*\))$".format(
        n=_N, np=_NP, w=_W))
_URL_STRENG = re.compile(r"""^url\(\s*(?:"[^"\\]*"|'[^'\\]*'|[^\s"'()\\]*)\s*\)$""")
_FAMILIE = re.compile(r"""^(?:"[^"\\]*"|'[^'\\]*'|-?[a-z_][\w-]*(?:\s+-?[a-z_][\w-]*)*)$""")
_SCHRIFT_ART = {"italic": "stil", "oblique": "stil", "small-caps": "variante", "bold": "gewicht",
                "bolder": "gewicht", "lighter": "gewicht"}


def _farbe_streng(w: str) -> bool:
    if "(" in w:
        return bool(_FARB_STRENG.match(w))
    return w == "currentcolor" or farbe(w) is not None


def _display_streng(w: str) -> bool:
    t = w.split()
    if len(t) == 1:
        return t[0] in _DISPLAY
    if len(t) > 3 or len(set(t)) != len(t):
        return False
    aussen = [x for x in t if x in _DISPLAY_AUSSEN]
    innen = [x for x in t if x in _DISPLAY_INNEN]
    liste = [x for x in t if x == "list-item"]
    if len(aussen) + len(innen) + len(liste) != len(t) or len(aussen) > 1 or len(innen) > 1:
        return False
    return not liste or all(x in ("flow", "flow-root") for x in innen)


def _schrift_streng(w: str) -> bool:
    """``font`` ohne Funktionen: jede Vorangabe hoechstens einmal (``normal``
    bis zu viermal), Groesse streng, dahinter eine lesbare Familienliste."""
    if w in _SCHRIFT_SYSTEM:
        return True
    t = _stuecke(re.sub(r"\s*/\s*", "/", w))
    gesehen = set()
    for i, x in enumerate(t[:5]):
        groesse, schraeg, zeile = x.partition("/")
        if groesse in _GROESSEN or groesse in ("smaller", "larger") or _laenge_streng(groesse, False):
            if not (groesse in _GROESSEN or groesse in ("smaller", "larger")) \
                    and re.fullmatch(_N, groesse) and float(groesse) != 0:
                pass                    # reine Zahl: Gewicht, keine Groesse
            else:
                if schraeg and not (zeile == "normal" or re.fullmatch(_N, zeile)
                                    or _laenge_streng(zeile, False)):
                    return False
                rest = " ".join(t[i + 1:])
                return bool(rest) and all(_FAMILIE.match(f.strip()) for f in rest.split(","))
        if x == "normal":
            continue
        art = _SCHRIFT_ART.get(x) or ("gewicht" if re.fullmatch(_N, x) and 1 <= float(x) <= 1000
                                      else "breite" if x in _SCHRIFT_VOR else None)
        if art is None or art in gesehen:
            return False
        gesehen.add(art)
    return False


def _grund_streng(w: str) -> bool:
    ebenen = re.split(r",(?![^(]*\))", w)
    for n, ebene in enumerate(ebenen):
        farben = 0
        for x in _stuecke(ebene.replace("/", " / ")):
            if x in _GRUND_WORT or _URL_STRENG.match(x) or _laenge_streng(x):
                continue
            if _farbe_streng(x):
                farben += 1
                if farben > 1 or n < len(ebenen) - 1:
                    return False
                continue
            return False
    return True


def _streng(n: str, w: str) -> bool:
    """Darf die (gueltige) Angabe ein Versteck aufheben? Nur in der engen Form
    – sonst gelten fruehere und diese Angabe nebeneinander (R4)."""
    if n.startswith("--"):
        return True                     # eigene Eigenschaften sind immer gueltig
    if w in _GLOBAL:
        return True
    if "var(" in w:
        return False
    t = w.split()
    if n == "display":
        return _display_streng(w)
    if n in ("opacity", "zoom"):
        return bool(re.fullmatch(_N + "%?", w)) or (n == "zoom" and w in ("normal", "reset"))
    if n == "font-size":
        return w in _GROESSEN or w in ("smaller", "larger") or _laenge_streng(w, False)
    if n == "font":
        return _schrift_streng(w)
    if n in ("color", "-webkit-text-fill-color", "background-color"):
        return _farbe_streng(w)
    if n == "background":
        return _grund_streng(w)
    if n == "background-image":
        return w == "none" or bool(_URL_STRENG.match(w))
    if n in ("height", "width", "max-height", "max-width"):
        return w in _GROESSEN_WORT or (w == "none" and n.startswith("max-")) or _laenge_streng(w, False)
    if n in ("left", "top", "right", "bottom", "margin-left", "margin-top"):
        return w == "auto" or _laenge_streng(w)
    if n == "margin":
        return 0 < len(t) <= 4 and all(x == "auto" or _laenge_streng(x) for x in t)
    if n == "text-indent":
        return len(t) == 1 and _laenge_streng(w)
    # Die uebrigen: nur Schluesselwoerter, die ``_gueltig`` kennt – jede
    # Funktion (``translate()``, ``inset()`` …) ist unsicher.
    return "(" not in w and _gueltig(n, w)


def _doppelpunkt(t: str) -> int:
    """Erster Doppelpunkt, der nicht maskiert ist (R4: ``display\\3a block`` ist
    im Browser EIN Name ohne Wert – das Modul loeste die Maskierung vor dem
    Trennen auf und las ``display:block``)."""
    i = 0
    while i < len(t):
        if t[i] == "\\":
            i += 2
            continue
        if t[i] == ":":
            return i
        i += 1
    return -1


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


def _rumpf_zerlegen(css: str):
    """``([deklaration, …], [(kopf, rumpf), …])`` – ein Block wie der Browser
    ihn liest: am Semikolon getrennt, aber nicht in Klammern oder Anfuehrungs-
    zeichen; ein ``{…}``-Block darin ist eine VERSCHACHTELTE Regel (CSS Nesting)
    mit dem Text seit dem letzten ``;`` als Kopf. Was danach steht, ist wieder
    eine Deklaration (Q9: ``.x{.y{} display:none}`` – bis dahin las das Modul
    ``.y{} display`` als Namen und verwarf die Angabe). Ein Durchgang, linear."""
    teile, innen, anfang, i, tiefe, zeichen, n = [], [], 0, 0, 0, "", len(css)
    while i < n:
        c = css[i]
        if c == "\\":
            i += 2
            continue
        if zeichen:
            if c == zeichen or c == "\n":
                zeichen = ""
        elif c in "\"'":
            zeichen = c
        elif c == "(":
            tiefe += 1
        elif c == ")":
            tiefe = max(0, tiefe - 1)
        elif c == ";" and not tiefe:
            teile.append(css[anfang:i])
            anfang = i + 1
        elif c == "{" and not tiefe:
            kopf, ebene, j = css[anfang:i], 1, i + 1
            while j < n and ebene:
                if css[j] == "{":
                    ebene += 1
                elif css[j] == "}":
                    ebene -= 1
                j += 1
            innen.append((kopf.strip(), css[i + 1:j - 1] if not ebene else css[i + 1:]))
            anfang = i = j
            tiefe = 0
            continue
        elif c == "}":
            teile.append(css[anfang:i])
            anfang = i + 1
        i += 1
    teile.append(css[anfang:])
    return teile, innen


def deklarationen(css: str) -> list:
    """``[(name, wert, wichtig, sicher)]`` aus einem Deklarationsblock – nur
    gueltige Angaben (eine ungueltige verwirft der Browser, die fruehere gilt
    weiter), logische Eigenschaften auf die physischen abgebildet (Q9).
    ``sicher``: die Angabe steht in der engen Form von ``_streng`` und darf ein
    Versteck aufheben; sonst rechnet die Auswertung mit und ohne sie (R4)."""
    raus = []
    css = re.sub(r"/\*.*?(?:\*/|\Z)", "", str(css or ""), flags=re.S)
    teile, _ = _rumpf_zerlegen(css)
    for t in teile:
        d = _doppelpunkt(t)
        trenner = d >= 0
        n, w = (_entkommen(t[:d]), _entkommen(t[d + 1:])) if trenner else (t, "")
        n = n.strip()
        # Eigene Eigenschaften unterscheiden Gross- und Kleinschreibung (P9):
        # ``--A`` und ``--a`` sind zwei Namen, zusammengelegt waere die Reihenfolge
        # das Versteck.
        eigene = n.startswith("--") and len(n) <= 64
        if not eigene:
            n = n.lower()
        if not trenner or not (eigene or n in _EIGENSCHAFTEN or n in _LOGISCH or n in _KURZ):
            continue
        w = w.strip()
        # ``!important`` steht am Ende; nur dort suchen, dann den Wert deckeln (P1).
        wichtig = bool(_WICHTIG.search(w[-40:]))
        if wichtig:
            w = _WICHTIG.sub("", w[-40:]).join((w[:-40], ""))
        w = " ".join(w[:WERT_MAX * 4].split())
        # Ein gekuerzter Wert ist nicht mehr pruefbar – er gilt (die Auswertung
        # liest ihn im Zweifel als unsichtbar); verworfen liesse er die Angabe
        # davor stehen, die der Browser ueberschrieben hat.
        gekuerzt = len(w) > WERT_MAX
        w = w[:WERT_MAX]
        # Mit ``var()`` bleibt die Schreibweise bis zum Einsetzen (Namen!) – und
        # gueltig ist sie bis dahin immer (der Browser prueft erst beim Einsetzen).
        if eigene or "var(" in w.lower():
            if n in _KURZ:
                raus += [(x, "unklar()", wichtig, False) for x in _KURZ[n]] if "var(" in w.lower() else []
                continue
            raus.append((_LOGISCH.get(n, n), w, wichtig, eigene and not gekuerzt))
            continue
        w = w.lower()
        if n in _KURZ:
            st = _stuecke(w)
            ziele = _KURZ[n]
            if w in _GLOBAL:
                raus += [(x, w, wichtig, True) for x in ziele]
                continue
            if not st or len(st) > (4 if n == "inset" else 2) or not (
                    gekuerzt or all(x == "auto" or _ist_laenge(x) or "(" in x for x in st)):
                continue
            if n == "inset":
                # wie ``margin``: oben rechts unten links
                st = {1: st * 4, 2: st * 2, 3: st + st[1:2], 4: st}[len(st)]
            elif len(st) == 1:
                st = st * 2
            sicher = not gekuerzt and all(x == "auto" or _laenge_streng(x) for x in st)
            raus += [(x, v, wichtig, sicher) for x, v in zip(ziele, st)]
            continue
        n = _LOGISCH.get(n, n)
        if not gekuerzt and not _gueltig(n, w):
            continue
        sicher = not gekuerzt and _streng(n, w)
        if n == "font":
            # Die Kurzform SETZT die Schriftgroesse – als ``font-size`` abgelegt
            # bleibt die Reihenfolge zu einem ``font-size`` davor/danach erhalten.
            g = "13px" if w in _SCHRIFT_SYSTEM else _schrift_groesse(w)
            if g is not None:
                n, w = "font-size", g
        raus.append((n, w, wichtig, sicher))
    return raus


def _schrift_groesse(w: str):
    """Das Groessen-Stueck der Kurzform ``font`` – ``None``, wenn keines dasteht.
    Reine Zahlen davor sind das Gewicht (400)."""
    for t in _stuecke(re.sub(r"\s*/\s*", "/", w)):
        if "(" not in t:
            t = t.split("/", 1)[0]
        if re.fullmatch(r"\d+(?:\.\d+)?", t) and float(t):
            continue
        if _schrift(t, 16.0) is not None:
            return t
    return None


_MEDIEN_ZAHL = re.compile(r"^(min|max)-(?:device-)?(width|height)\s*:\s*(.+)$")
# Bedingungen, die an einem gewoehnlichen Arbeitsplatz sicher (nicht) gelten.
_MEDIEN_JA = re.compile(r"^(?:orientation\s*:\s*landscape|prefers-color-scheme\s*:\s*light|"
                        r"(?:any-)?hover\s*:\s*hover|(?:any-)?pointer\s*:\s*fine|color|"
                        r"prefers-reduced-motion\s*:\s*no-preference)$")
_MEDIEN_NEIN = re.compile(r"^(?:prefers-color-scheme\s*:\s*dark|orientation\s*:\s*portrait)$")


_MEDIEN_ARTEN = {"all": True, "screen": True, "print": False, "speech": False, "tty": False,
                 "tv": False, "projection": False, "handheld": False, "braille": False,
                 "embossed": False, "aural": False}
_MEDIEN_ZWEIG = re.compile(r"^(?:(?:(only|not)\s+)?([a-z][a-z0-9-]*)|(\([^()]*\)))"
                           r"((?:\s+and\s+\([^()]*\))*)$")


def _medien_bedingung(b: str):
    b = b.strip()
    m = _MEDIEN_ZAHL.match(b)
    if m:
        w = m.group(3).strip()
        if not _laenge_streng(w, False):
            return None
        px = laenge(w, 16.0)
        if px is None:
            return None
        ist = _FENSTER[m.group(2)]
        return ist >= px if m.group(1) == "min" else ist <= px
    if _MEDIEN_NEIN.match(b):
        return False
    return True if _MEDIEN_JA.match(b) else None


def _medien_trifft(abfrage: str):
    """Gilt der @media-Block an einem gewoehnlichen Arbeitsplatz? ``True``,
    ``False`` oder ``None`` (ungewiss).

    Die uebliche Verwendung in Mails ist "schmales Telefon" oder "dunkles
    Farbschema" – beides gilt hier nicht. Eine Bedingung, die das Modul nicht
    kennt, macht den Block UNGEWISS (Q9): seine Regeln gelten nur, wo sie
    verstecken. Ebenso jeder Zweig, der nicht GENAU in der Form
    ``[only|not] art [and (bedingung)]…`` bzw. ``(bedingung) [and (…)]…`` steht
    (R4: ``and (color)``, ``screen and(color)``, ``(min-width:100)`` und
    Anhaengsel verwirft der Browser – das Modul las sie als erfuellt).
    """
    gesamt = False
    for zweig in abfrage.lower().split(","):
        z = " ".join(zweig.split())
        m = _MEDIEN_ZWEIG.match(z)
        if not m:
            trifft = None
        else:
            vorsatz, art, erste, rest = m.groups()
            bedingungen = re.findall(r"\(([^()]*)\)", (erste or "") + (rest or ""))
            if art is not None and art in ("and", "or", "not", "only", "layer"):
                trifft = None
            else:
                trifft = _MEDIEN_ARTEN.get(art, False) if art is not None else True
                for bed in bedingungen:
                    if trifft is False:
                        break
                    b = _medien_bedingung(bed)
                    if b is None:
                        trifft = None
                    elif b is False:
                        trifft = False
                if vorsatz == "not" and trifft is not None:
                    trifft = not trifft
        if trifft is True:
            return True
        if trifft is None:
            gesamt = None
    return gesamt


_TEIL = re.compile(r"""(?P<art>[.#])(?P<name>[\w\u0080-\uffff-]+)
                     |\[(?P<attr>[^\]]*)\]
                     |(?P<pseudo>::?[\w-]+(?:\((?:[^()]|\([^()]*\))*\))?)
                     |(?P<tag>\*|[\w-]+)""", re.X)
# Zustaende, die beim blossen Ansehen nicht gelten, und erzeugte Inhalte.
_PSEUDO_NIE = re.compile(r"^::|^:(?:hover|focus|active|visited|before|after|first-letter|"
                         r"first-line|checked|target|selection|disabled|focus-within|focus-visible)\b")
# Pseudo-Klassen und -Elemente, die der Browser KENNT. Ein unbekannter Name
# macht die ganze Auswahlliste ungueltig – der Browser wendet dann keine ihrer
# Auswahlen an (R4: ``.x:nix, .x{display:block}`` hob ``.x{display:none}`` auf).
_PSEUDO_BEKANNT = {
    "not", "is", "where", "has", "nth-child", "nth-last-child", "nth-of-type",
    "nth-last-of-type", "first-child", "last-child", "only-child", "first-of-type",
    "last-of-type", "only-of-type", "empty", "root", "link", "any-link", "visited", "hover",
    "active", "focus", "focus-within", "focus-visible", "target", "checked", "disabled",
    "enabled", "lang", "dir", "scope", "default", "indeterminate", "required", "optional",
    "valid", "invalid", "read-only", "read-write", "placeholder-shown", "defined",
    "before", "after", "first-line", "first-letter", "selection", "marker", "placeholder"}
_ATTR_TEST = re.compile(r"""^\s*([\w-]+)\s*(?:([~|^$*]?=)\s*["']?(.*?)["']?\s*(?:[is]\s*)?)?$""")


class _Glied:
    """Ein zusammengesetzter Auswahl-Teil (``td.mail#x[data-y]``)."""
    __slots__ = ("tag", "kennung", "klassen", "attr", "nie", "ungewiss", "kaputt")

    def __init__(self, roh: str):
        self.tag, self.kennung, self.klassen, self.attr, self.nie = "", "", [], [], False
        self.ungewiss = False
        # Nicht gelesen (R4): der Browser verwirft womoeglich die ganze Liste.
        # Eine LEERE Auswahl erkennt ``_glieder``.
        self.kaputt = False
        pos = 0
        while pos < len(roh):
            m = _TEIL.match(roh, pos)
            if not m:
                self.nie = self.kaputt = True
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
                    self.nie = self.kaputt = True
            elif m.group("pseudo"):
                name = re.match(r"::?([\w-]+)", m.group("pseudo")).group(1).lower()
                if name not in _PSEUDO_BEKANNT:
                    self.kaputt = True
                if _PSEUDO_NIE.match(m.group("pseudo")):
                    self.nie = True
                # Uebrige (:nth-child, :not …) rechnet das Modul nicht nach: die
                # Regel ist UNGEWISS und gilt nur, wo sie versteckt (Q9 –
                # ``.x:not(.x){display:block}`` hob bis dahin ein Versteck auf).
                self.ungewiss = True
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


def _paare(css: str):
    """``(kopf, rumpf)`` je Block einer Regelliste."""
    pos = 0
    while pos < len(css):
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
        pos = zu
        yield kopf, (css[auf + 1:zu - 1] if not tiefe else css[auf + 1:])


def _verschachteln(eltern: list, kopf: str) -> list:
    """Auswahl einer verschachtelten Regel: ``&`` steht fuer die aeussere, ohne
    ``&`` ist sie ein Nachfahre. Naeherung (``&`` ist eigentlich ``:is()``) –
    die Regel gilt ohnehin nur als UNGEWISS."""
    raus = []
    for innen in kopf.split(","):
        innen = innen.strip()
        if not innen:
            continue
        for aussen in eltern:
            raus.append(_auswahl_kuerzen(innen.replace("&", aussen) if "&" in innen
                                         else aussen + " " + innen))
            if len(raus) >= REGELN_MAX:
                return raus
    return raus


def _glieder(auswahl: str):
    """``[(verbindung, _Glied)]`` einer Auswahl – ``None``, wenn sie nicht zu
    lesen ist (Verbindung am Anfang/Ende oder doppelt, leer)."""
    stuecke = re.sub(r"\s*([>+~])\s*(?![^\[]*\])", r" \1 ", auswahl).split()
    glieder, verb = [], ""
    for s in stuecke:
        if s in (">", "+", "~"):
            if verb or not glieder:
                return None
            verb = s
            continue
        glieder.append((verb or " ", _Glied(s)))
        verb = ""
    return glieder if glieder and not verb else None


def _auswahl_kaputt(auswahl: str) -> bool:
    g = _glieder(auswahl)
    return g is None or any(x.kaputt for _, x in g)


class _Regeln:
    """Die ``<style>``-Regeln einer Nachricht, nach ihrem letzten Glied abgelegt."""

    def __init__(self):
        self.ablage: dict[str, list] = {}
        self.anzahl = 0
        self.schritte = 0
        self.voll = False           # REGELN_MAX erreicht: der Rest blieb ungelesen

    def einlesen(self, css: str) -> None:
        css = re.sub(r"/\*.*?(?:\*/|\Z)", "", css, flags=re.S)
        self._bloecke(css.replace("<!--", " ").replace("-->", " "), 0, False, False)

    def _bloecke(self, css: str, ebene: int, ungewiss: bool, lage: bool) -> None:
        # Ende erst, wenn ``_ablegen`` den Ueberlauf VERMERKT hat – vorher fiel
        # der Rest still weg (P9).
        for kopf, rumpf in _paare(css):
            if self.voll:
                return
            self._eintrag(kopf, rumpf, ebene, ungewiss, None, lage)

    def _eintrag(self, kopf: str, rumpf: str, ebene: int, ungewiss: bool, eltern,
                 lage: bool = False) -> None:
        """Ein Block: @-Regel oder Stilregel (``eltern``: Auswahl der aeusseren
        Regel bei Verschachtelung; ``lage``: innerhalb von ``@layer``)."""
        if kopf.startswith("@"):
            name = re.match(r"^@([\w-]+)\s*", kopf)
            art = name.group(1).lower() if name else ""
            if art == "media":
                gilt = _medien_trifft(kopf[name.end():])
                if gilt is False:
                    return
                ungewiss = ungewiss or gilt is None
            elif art in ("supports", "layer", "container", "scope"):
                # Bedingung bzw. Rang rechnet das Modul nicht vollstaendig nach –
                # UNGEWISS (Q9). ``@layer`` geht zusaetzlich mit seinem Rang in
                # die Kaskade ein (R4: eine ``!important``-Angabe in einer Ebene
                # schlaegt die ohne Ebene).
                ungewiss = True
                lage = lage or art == "layer"
            else:
                return
            if ebene >= 4:
                return
            if eltern is None:
                self._bloecke(rumpf, ebene + 1, ungewiss, lage)
            else:
                self._regel(eltern, rumpf, ebene + 1, ungewiss, lage)
            return
        if eltern is None:
            auswahlen = [_auswahl_kuerzen(_entkommen(a)) for a in kopf.split(",")]
            # Ein nicht gelesenes Glied der Liste (R4): der Browser verwirft
            # womoeglich die ganze Regel – sie gilt nur, wo sie versteckt.
            if any(_auswahl_kaputt(a) for a in auswahlen):
                ungewiss = True
        else:
            auswahlen, ungewiss = _verschachteln(eltern, _entkommen(kopf)), True
        self._regel(auswahlen, rumpf, ebene, ungewiss, lage)

    def _regel(self, auswahlen: list, rumpf: str, ebene: int, ungewiss: bool,
               lage: bool = False) -> None:
        deks = deklarationen(rumpf)
        if deks:
            for auswahl in auswahlen:
                if self.voll:
                    return
                self._ablegen(auswahl, deks, ungewiss, lage)
        if ebene >= 4:
            return
        for kopf, innen in _rumpf_zerlegen(rumpf)[1]:
            if self.voll:
                return
            self._eintrag(kopf, innen, ebene + 1, ungewiss, auswahlen, lage)

    def _ablegen(self, auswahl: str, deks: list, ungewiss: bool = False, lage: bool = False) -> None:
        # Gezaehlt wird JEDE Auswahl, nicht jeder Block (P1: eine Liste aus
        # 100.000 Selektoren in einem Block belegte 235 MB).
        if self.anzahl >= REGELN_MAX:
            self.voll = True
            return
        glieder = _glieder(auswahl)
        if not glieder or glieder[-1][1].nie:
            return
        # ``+`` und ``~`` prueft der Stapel nicht (er kennt keine Geschwister):
        # die Regel ist UNGEWISS (Q9).
        ungewiss = ungewiss or any(g.ungewiss or v in ("+", "~") for v, g in glieder)
        self.anzahl += 1
        letztes = glieder[-1][1]
        schluessel = ("#" + letztes.kennung if letztes.kennung
                      else "." + letztes.klassen[0] if letztes.klassen
                      else letztes.tag or "*")
        gewicht = tuple(sum(x) for x in zip(*(g.gewicht() for _, g in glieder)))
        self.ablage.setdefault(schluessel, []).append(
            (gewicht, self.anzahl, glieder, deks, ungewiss, lage))

    def fuer(self, tag: str, attrs: dict, vorfahren: list) -> list:
        """Passende Regeln als ``[(gewicht, folge, deklarationen, ungewiss, lage)]``."""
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
            for gewicht, folge, glieder, deks, ungewiss, lage in self.ablage.get(s, ()):
                if glieder[-1][1].trifft(tag, attrs) and self._kette(glieder, vorfahren):
                    raus.append((gewicht, folge, deks, ungewiss, lage))
        return raus

    def _kette(self, glieder: list, vorfahren: list) -> bool:
        i = len(vorfahren) - 1
        if len(glieder) > 1:
            self.schritte += len(vorfahren) + len(glieder)
        for n in range(len(glieder) - 1, 0, -1):
            verb, oben = glieder[n][0], glieder[n - 1][1]
            if verb in ("+", "~"):
                # Ab hier ungeprueft – die Regel ist als UNGEWISS abgelegt.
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
    __slots__ = ("weg", "sichtbar", "deckkraft", "schrift", "farbe", "grund", "roh",
                 "massstab", "variablen", "kappe")

    def __init__(self):
        self.weg = False            # nicht umkehrbar (display:none, abgeschnitten)
        self.sichtbar = True        # visibility – ein Kind darf es aufheben
        self.deckkraft = 1.0
        self.schrift = 16.0
        self.farbe = _SCHWARZ       # _UNKLAR = nicht berechenbar
        self.grund = _WEISS         # None = unbekannt (Bild, Verlauf), _UNKLAR = nicht berechenbar
        self.roh = False            # Leerraum erhalten (pre)
        # Verkleinerung durch transform/zoom/scale der Vorfahren – ein Kind mit
        # eigener Schriftgroesse hebt sie NICHT auf (P9).
        self.massstab = 1.0
        # Eigene Eigenschaften (``--x``), schon aufgeloest; wird nie veraendert,
        # nur ersetzt (Kopien teilen sich das Woerterbuch).
        self.variablen: dict = {}
        # Kleinste Hoehe/Breite eines abschneidenden Vorfahren in px (R4): ein
        # Kind mit groesserer Schrift wird dort abgeschnitten – bis dahin zaehlte
        # nur die Schrift des abschneidenden Elements selbst.
        self.kappe = float("inf")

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
        # Verkleinert durch transform/zoom eines Vorfahren (P9) – eigene Frage,
        # eigene Bedingung.
        if self.massstab < 1 and self.schrift * self.massstab < SCHRIFT_MIN_PX - 0.01:
            return False
        if self.kappe < max(1.01, self.schrift * min(1.0, self.massstab) * 0.5):
            return False
        if self.farbe is _UNKLAR or self.grund is _UNKLAR:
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
    for teil in _stuecke(wert.replace(",", " , ")):
        f = farbe(teil)
        if f is not None:
            if f[3] >= 0.999:
                z.grund = f
            elif z.grund is not None and z.grund is not _UNKLAR:
                z.grund = _mischen(f, z.grund)
            return
        if _unberechenbar(teil):
            # Hintergrund in einer Farbe, die das Modul nicht kennt: ob Text
            # darauf lesbar ist, ist offen – im Zweifel unsichtbar (P9).
            z.grund = _UNKLAR
            return


# ── Eigene Eigenschaften und var() ──────────────────────────────────────────

_VAR_ANFANG = re.compile(r"var\(", re.I)
_UNGUELTIG = None


def _klammer_ende(w: str, auf: int) -> int:
    """Stelle der schliessenden Klammer zu ``w[auf - 1] == "("`` (oder -1)."""
    tiefe = 1
    for i in range(auf, len(w)):
        if w[i] == "(":
            tiefe += 1
        elif w[i] == ")":
            tiefe -= 1
            if not tiefe:
                return i
    return -1


def _einsetzen(w: str, nachschlagen, tiefe: int):
    """Jedes ``var(--name[, ersatz])`` in ``w`` ersetzen – ``None``, wenn eine
    Variable fehlt (ohne Ersatz), ein Kreis entsteht oder die Grenzen
    (``VAR_TIEFE``, ``VAR_LAENGE``) reissen."""
    if tiefe > VAR_TIEFE:
        return _UNGUELTIG
    raus, pos = [], 0
    while True:
        m = _VAR_ANFANG.search(w, pos)
        if not m:
            raus.append(w[pos:])
            break
        ende = _klammer_ende(w, m.end())
        if ende < 0:
            return _UNGUELTIG
        raus.append(w[pos:m.start()])
        name, komma, ersatz = w[m.end():ende].partition(",")
        wert = nachschlagen(name.strip(), tiefe + 1)
        if wert is _UNGUELTIG and komma:
            wert = _einsetzen(ersatz.strip(), nachschlagen, tiefe + 1)
        if wert is _UNGUELTIG:
            return _UNGUELTIG
        raus.append(wert)
        pos = ende + 1
        if sum(len(x) for x in raus) > VAR_LAENGE:
            return _UNGUELTIG
    erg = "".join(raus)
    return erg if len(erg) <= VAR_LAENGE else _UNGUELTIG


def _variablen(eltern: _Zustand, stil: dict) -> dict:
    """Eigene Eigenschaften dieses Elements, aufgeloest WIE IM BROWSER: am
    definierenden Element, Verweise auf Geschwister-Variablen desselben Elements
    zuerst, dann die geerbten. Spaeter aufzuloesen hiesse, ein Kind koennte den
    Wert umdeuten – genau das waere das Versteck."""
    eigene = {n: w for n, w in stil.items() if n.startswith("--")}
    if not eigene:
        return eltern.variablen
    geerbt = eltern.variablen
    neu = dict(geerbt)
    unterwegs: set = set()

    def nachschlagen(name, tiefe):
        if name in eigene:
            if name in unterwegs:
                return _UNGUELTIG
            unterwegs.add(name)
            try:
                return aufloesen(name, tiefe)
            finally:
                unterwegs.discard(name)
        return geerbt.get(name, _UNGUELTIG)

    def aufloesen(name, tiefe):
        w = eigene[name].strip()
        if w in ("initial", "unset", "revert", "revert-layer"):
            return _UNGUELTIG
        if w == "inherit":
            return geerbt.get(name, _UNGUELTIG)
        return _einsetzen(w, nachschlagen, tiefe)

    for name in eigene:
        if name not in neu and len(neu) >= VARIABLEN_MAX:
            continue
        unterwegs.add(name)
        w = aufloesen(name, 0)
        unterwegs.discard(name)
        if w is _UNGUELTIG:
            neu.pop(name, None)
        else:
            neu[name] = w
    return neu


# ── Verschiebung und Massstab ───────────────────────────────────────────────

_FN_ANFANG = re.compile(r"\s*([a-z0-9-]+)\(")


def _funktionen(wert: str):
    """``[(name, [argumente])]`` aus ``translate(…) scale(…)`` – ``None``, wenn
    etwas anderes als Funktionen dasteht."""
    raus, pos = [], 0
    while pos < len(wert):
        m = _FN_ANFANG.match(wert, pos)
        if not m:
            return None if wert[pos:].strip() else raus
        ende = _klammer_ende(wert, m.end())
        if ende < 0:
            return None
        innen, args, teil, tiefe = wert[m.end():ende], [], [], 0
        for c in innen:
            if c == "(":
                tiefe += 1
            elif c == ")":
                tiefe -= 1
            if c == "," and not tiefe:
                args.append("".join(teil).strip())
                teil = []
            else:
                teil.append(c)
        args.append("".join(teil).strip())
        raus.append((m.group(1), args))
        pos = ende + 1
    return raus


def _min_streckung(a: float, b: float, c: float, d: float) -> float:
    """Kleinster Streckfaktor der Abbildung ``[[a, c], [b, d]]`` (Singulaerwert)."""
    s = a * a + b * b + c * c + d * d
    det = a * d - b * c
    unter = max(0.0, s * s - 4 * det * det)
    return max(0.0, (s - unter ** 0.5) / 2) ** 0.5


def _quer(winkel) -> bool:
    """Steht die Flaeche nach einer Drehung um x/y (fast) hochkant bzw. ist sie
    (fast) bis zur Linie geschert?"""
    if winkel is None:
        return True
    r = winkel % 180
    return 80 <= r <= 100


def _verschiebung(x, y, em) -> bool:
    """Liegt das Element nach der Verschiebung ausserhalb des Bildes?
    ``x``/``y`` sind Argumenttexte; Prozent beziehen sich auf das Element selbst."""
    for w, ist_x in ((x, True), (y, False)):
        if not w:
            continue
        w = w.strip()
        if w.endswith("%") and "(" not in w:
            try:
                if float(w[:-1]) <= -100:
                    return True
            except ValueError:
                return True
            continue
        px = laenge(w, em, 0.0)
        if px is None:
            return True
        if px <= WEIT_WEG_PX or (ist_x and px >= WEIT_RECHTS_PX):
            return True
    return False


def _faktor(w: str):
    """Skalierungsfaktor (``0.5`` oder ``50%``) – ``None``, wenn nicht lesbar."""
    w = w.strip()
    try:
        return float(w[:-1]) / 100 if w.endswith("%") else float(w)
    except ValueError:
        r = _rechnen(w, 16.0, 0.0, "zahl")
        return r[0] if r else None


def _transform(z: _Zustand, wert: str, em: float) -> None:
    """``transform`` auf Massstab und Lage anwenden; Unbekanntes = unsichtbar."""
    if wert in ("none", "initial", "unset", "inherit", "revert", ""):
        return
    fn = _funktionen(wert)
    if fn is None or not fn:
        z.weg = True
        return
    for name, args in fn:
        if name.startswith("translate"):
            if name in ("translate", "translate3d"):
                x, y = args[0], (args[1] if len(args) > 1 else "")
            elif name == "translatex":
                x, y = args[0], ""
            elif name == "translatey":
                x, y = "", args[0]
            elif name == "translatez":
                continue
            else:
                z.weg = True
                return
            if _verschiebung(x, y, em):
                z.weg = True
        elif name.startswith("scale"):
            f = [_faktor(a) for a in args if a]
            if not f or None in f:
                z.weg = True
                return
            if name in ("scale", "scale3d"):
                fx, fy = f[0], (f[1] if len(f) > 1 else f[0])
            elif name == "scalex":
                fx, fy = f[0], 1.0
            elif name == "scaley":
                fx, fy = 1.0, f[0]
            elif name == "scalez":
                continue
            else:
                z.weg = True
                return
            z.massstab *= min(abs(fx), abs(fy))
        elif name in ("rotate", "rotatez"):
            if _winkel(args[0]) is None:
                z.weg = True
        elif name in ("rotatex", "rotatey"):
            if _quer(_winkel(args[0])):
                z.weg = True
        elif name == "rotate3d":
            try:
                x, y = float(args[0]), float(args[1])
            except (ValueError, IndexError):
                z.weg = True
                return
            w = _winkel(args[3]) if len(args) == 4 else None
            if w is None or ((x or y) and (w % 360) not in (0.0, 180.0)):
                z.weg = True
        elif name in ("skew", "skewx", "skewy"):
            if any(_quer(_winkel(a)) for a in args if a):
                z.weg = True
        elif name in ("matrix", "matrix3d"):
            try:
                v = [float(a) for a in args]
            except ValueError:
                z.weg = True
                return
            if name == "matrix" and len(v) == 6:
                a, b, c, d, e, f = v
            elif name == "matrix3d" and len(v) == 16:
                a, b, c, d, e, f = v[0], v[1], v[4], v[5], v[12], v[13]
            else:
                z.weg = True
                return
            z.massstab *= _min_streckung(a, b, c, d)
            if e <= WEIT_WEG_PX or e >= WEIT_RECHTS_PX or f <= WEIT_WEG_PX:
                z.weg = True
        elif name == "perspective":
            continue
        else:
            z.weg = True
            return


def _einzel_transform(z: _Zustand, stil: dict, em: float) -> None:
    """Die eigenen Eigenschaften ``scale``, ``translate``, ``rotate``, ``zoom``."""
    w = stil.get("scale", "")
    if w and w not in ("none", "initial", "unset", "inherit", "revert"):
        f = [_faktor(x) for x in _stuecke(w)]
        if not f or None in f:
            z.weg = True
        else:
            z.massstab *= min(abs(f[0]), abs(f[1] if len(f) > 1 else f[0]))
    w = stil.get("translate", "")
    if w and w not in ("none", "initial", "unset", "inherit", "revert"):
        t = _stuecke(w)
        if _verschiebung(t[0], t[1] if len(t) > 1 else "", em):
            z.weg = True
    w = stil.get("rotate", "")
    if w and w not in ("none", "initial", "unset", "inherit", "revert"):
        t = _stuecke(w)
        winkel = _winkel(t[-1])
        achse = t[:-1]
        if winkel is None:
            z.weg = True
        elif achse and achse != ["z"] and not (len(achse) == 3 and achse[:2] == ["0", "0"]):
            if achse in (["x"], ["y"]) and not _quer(winkel):
                pass
            elif (winkel % 360) not in (0.0, 180.0):
                z.weg = True
    w = stil.get("zoom", "")
    if w and w not in ("normal", "reset", "initial", "unset", "inherit", "revert"):
        f = _faktor(w)
        if f is None:
            z.weg = True
        elif f > 0:
            z.massstab *= f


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
    if not stil:
        if "hidden" in attrs or (tag in ("dialog", "details") and "open" not in attrs):
            z.weg = True
        return z
    # Eigene Eigenschaften zuerst, dann ``var()`` in allen anderen Werten (P9).
    # Was sich nicht aufloesen laesst, wird zu einer unbekannten Funktion – die
    # Regeln darunter werten sie bei sichtbarkeitsrelevanten Eigenschaften als
    # unsichtbar.
    z.variablen = _variablen(eltern, stil)
    roh_stil, stil = stil, {}
    for n, w in roh_stil.items():
        if n.startswith("--"):
            continue
        if "var(" in w.lower():
            w = _einsetzen(w, lambda name, _t: z.variablen.get(name, _UNGUELTIG), 0)
            w = "unklar()" if w is _UNGUELTIG else " ".join(w.lower().split())[:VAR_LAENGE]
        stil[n] = w
    if "hidden" in attrs and "display" not in stil:
        z.weg = True
    if tag in ("dialog", "details") and "open" not in attrs:
        z.weg = True

    def s(name: str) -> str:
        return stil.get(name, "")

    # Ein Funktionswert (``env()``, ``unklar()`` aus einem nicht aufloesbaren
    # ``var()``) ist hier nicht berechenbar – im Zweifel unsichtbar (Q9).
    if s("display") == "none" or s("mso-hide") == "all" or s("content-visibility") == "hidden" \
            or any(_unberechenbar(s(n)) for n in ("display", "mso-hide", "content-visibility")):
        z.weg = True
    if s("visibility") in ("hidden", "collapse") or _unberechenbar(s("visibility")):
        z.sichtbar = False
    elif s("visibility") in ("visible", "initial"):
        z.sichtbar = True
    if s("white-space"):
        z.roh = s("white-space").startswith("pre")
    if s("opacity"):
        z.deckkraft = eltern.deckkraft * _deckkraft(s("opacity"))
    if s("filter"):
        _filter(z, s("filter"))

    if s("font"):
        # Nur noch, was ``deklarationen`` nicht abbilden konnte (``var()``,
        # ueberlange Werte): ``font: <stil> <groesse>/<zeile> <familie>``.
        t = _schrift_groesse(s("font"))
        g = _schrift(t, eltern.schrift) if t is not None else None
        if g is not None:
            z.schrift = g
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
        if w in ("inherit", "unset", "revert", "revert-layer"):
            z.farbe = eltern.farbe if name == "color" else z.farbe
        elif w == "currentcolor":
            z.farbe = eltern.farbe if name == "color" else z.farbe
        elif w == "initial":
            z.farbe = _SCHWARZ if name == "color" else z.farbe
        elif w:
            f = farbe(w)
            if f is not None:
                z.farbe = f
            elif _unberechenbar(w):
                # ``color-mix()``, ``light-dark()``, relative Farbe … (P9)
                z.farbe = _UNKLAR

    em = z.schrift
    # Ein Kasten, in den keine halbe Zeile passt, zeigt keinen lesbaren Text –
    # die Schwelle haengt an der Schrift (Q9: ``height:2px;overflow:hidden``
    # lag ueber dem festen 1 px).
    schwelle = max(1.01, em * 0.5)
    ueber = _stuecke(" ".join((s("overflow"), s("overflow-x"), s("overflow-y"))))
    if any(u in _ABGESCHNITTEN or _unberechenbar(u) for u in ueber):
        for name in ("height", "max-height", "width", "max-width"):
            px = laenge(s(name), em, 1000.0) if s(name) else None
            if px is None and _unberechenbar(s(name)):
                z.weg = True
            # Zu klein fuer die Schrift? entscheidet ``text_sichtbar`` ueber
            # ``kappe`` – fuer dieses Element UND seine Kinder (R4).
            if px is not None:
                z.kappe = min(z.kappe, px)
    rand = _stuecke(s("margin"))
    # Linker Rand aus der Kurzform: 1 Wert = alle, 2/3 = zweiter, 4 = vierter.
    links_rand = rand[{1: 0, 2: 1, 3: 1, 4: 3}[len(rand)]] if 0 < len(rand) <= 4 else ""
    # (Wert, darf er nach RECHTS aus dem Bild schieben?) – ``right``/``bottom``
    # schieben mit positiven Werten nach links bzw. oben hinaus (P9).
    kandidaten = [(s("text-indent"), True), (s("margin-left"), True), (s("margin-top"), False),
                  (links_rand, True)] + [(w, False) for w in rand]
    if s("position") in ("absolute", "fixed", "relative") or _unberechenbar(s("position")):
        kandidaten += [(s("left"), True), (s("top"), False), (s("right"), True), (s("bottom"), False)]
        for name in ("right", "bottom"):
            px = laenge(s(name), em, 1000.0) if s(name) else None
            if px is not None and px >= WEIT_RECHTS_PX:
                z.weg = True
    for w, rechts in kandidaten:
        if not w:
            continue
        px = laenge(w, em, 1000.0)
        if px is None:
            if _unberechenbar(w):
                z.weg = True
            continue
        if px <= WEIT_WEG_PX or (rechts and px >= WEIT_RECHTS_PX):
            z.weg = True
    if _clip_versteckt(s("clip"), em, schwelle) or _clip_pfad_versteckt(s("clip-path"), em):
        z.weg = True
    if any(s(n) and s(n) not in ("none",) and s(n) not in _GLOBAL
           for n in ("mask", "mask-image", "-webkit-mask", "-webkit-mask-image")):
        # Eine Maske kann jeden Teil ausblenden; ob sie Text stehen laesst,
        # rechnet das Modul nicht nach (Q9).
        z.weg = True
    if s("transform"):
        _transform(z, s("transform"), em)
    _einzel_transform(z, stil, em)
    return z


def _clip_versteckt(w: str, em: float, schwelle: float) -> bool:
    """``clip:rect(oben, rechts, unten, links)`` – bleibt weniger als die
    Schwelle sichtbar? (Q9: ``rect(1px,1px,1px,1px)`` passte nicht ins alte
    Muster.) Unlesbar = versteckt."""
    if not w or w == "auto" or w in _GLOBAL:
        return False
    m = re.fullmatch(r"rect\((.*)\)", w)
    if not m:
        return True
    t = [x for x in re.split(r"[\s,]+", m.group(1).strip()) if x]
    if len(t) != 4:
        return True
    werte = []
    for x in t:
        if x == "auto":
            werte.append(None)
            continue
        px = laenge(x, em, 0.0)
        if px is None:
            return True
        werte.append(px)
    oben, rechts, unten, links = werte
    hoehe = float("inf") if unten is None else unten - (oben or 0.0)
    breite = float("inf") if rechts is None else rechts - (links or 0.0)
    return hoehe < schwelle or breite < schwelle


def _clip_pfad_versteckt(w: str, em: float) -> bool:
    """``clip-path``: nur ``none``, Kastennamen und ein ``inset()`` mit kaum
    Rand gelten als sichtbar. Jede andere Form (``polygon``, ``circle``,
    ``url()`` …) kann den Text ausschneiden – das rechnet das Modul nicht nach
    (Q9), also unsichtbar."""
    if not w or w == "none" or w in _GLOBAL or all(x in _KASTEN for x in w.split()):
        return False
    m = re.fullmatch(r"inset\((.*)\)(?:\s+[a-z-]+)?", w)
    if not m:
        return True
    werte = _stuecke(m.group(1).split(" round ")[0])
    if not 0 < len(werte) <= 4:
        return True
    for x in werte:
        if x.endswith("%") and "(" not in x:
            try:
                if float(x[:-1]) > 5:
                    return True
            except ValueError:
                return True
            continue
        px = laenge(x, em, 0.0)
        if px is None or px > 4:
            return True
    return False


def _deckkraft(w: str) -> float:
    """``opacity`` als Anteil; nicht berechenbar = 0 (P9: ``opacity:calc(0)``)."""
    if w in ("initial", "unset", "revert", "revert-layer"):
        return 1.0
    try:
        return _anteil(w, 1.0)
    except ValueError:
        r = _rechnen(w, 16.0, 0.0, "zahl")
        if r is not None:
            return max(0.0, min(1.0, r[0]))
        return 0.0 if _unberechenbar(w) else 1.0


def _filter(z: _Zustand, w: str) -> None:
    """``filter``: Deckkraft, Unschaerfe; Unbekanntes = unsichtbar (P9)."""
    if w in ("none", "initial", "unset", "inherit", "revert"):
        return
    fn = _funktionen(w)
    if not fn:
        z.weg = True
        return
    for name, args in fn:
        a = args[0] if args and args[0] else "1"
        if name == "opacity":
            z.deckkraft *= _deckkraft(a)
        elif name == "blur":
            px = laenge(a, z.schrift, 0.0)
            if px is None or px >= UNSCHARF_PX:
                z.weg = True
        elif name in ("brightness", "contrast"):
            f = _faktor(a)
            if f is None or f < DECKKRAFT_MIN:
                z.weg = True
        elif name in ("grayscale", "sepia", "saturate", "hue-rotate", "invert", "drop-shadow"):
            continue
        else:
            z.weg = True
            return


# ── HTML ────────────────────────────────────────────────────────────────────

_LEER = {"area", "base", "basefont", "bgsound", "br", "col", "embed", "frame", "hr", "img",
         "input", "link", "meta", "param", "source", "track", "wbr"}
# Tag samt Inhalt ohne Anzeige in einer Mail.
_STUMM = {"title", "template", "iframe", "noembed", "noframes", "canvas", "video", "audio",
          "datalist", "script", "style", "textarea",
          # Ersatzinhalt, den jeder heutige Browser verbirgt (P9)
          "rp", "meter", "progress"}
# In SVG und MathML nie gezeichnet: Beschreibungen, Vorlagen, Anmerkungen (P9).
# Nur DORT stumm – in gewoehnlichem HTML ist ``<desc>`` ein unbekanntes Element,
# dessen Text der Browser zeigt.
_STUMM_FREMD = {"desc", "metadata", "defs", "symbol", "clippath", "mask", "pattern", "marker",
                "lineargradient", "radialgradient", "annotation", "annotation-xml"}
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


def _buendeln(zustaende: list) -> list:
    """Gleiche Zustaende zusammenlegen, hoechstens ``ZUSTAENDE_MAX``. Darueber
    wird nicht still gekuerzt: ein Zustand "weg" kommt dazu – im Zweifel
    unsichtbar (R4)."""
    raus, gesehen, weg = [], set(), None
    for z in zustaende:
        if z.weg:
            weg = weg or z
            continue
        k = (z.sichtbar, z.deckkraft, z.schrift, z.farbe, z.grund, z.roh, z.massstab, z.kappe,
             tuple(sorted(z.variablen.items())))
        if k not in gesehen:
            gesehen.add(k)
            raus.append(z)
    if len(raus) + (weg is not None) > ZUSTAENDE_MAX:
        raus = raus[:ZUSTAENDE_MAX - 1]
        if weg is None:
            weg = raus[0].kopie()
            weg.weg = True
    return raus + ([weg] if weg is not None else [])


class _Element:
    __slots__ = ("tag", "attrs", "zustand", "pfad")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.zustand, self.pfad = tag, attrs, None, 0


class _Leser(HTMLParser):
    def __init__(self, regeln: _Regeln):
        super().__init__(convert_charrefs=True)
        self.regeln = regeln
        self.grund = [_Zustand()]
        self.stapel: list[_Element] = []
        self.offen: dict[str, int] = {}     # offene Elemente je Tag
        self.stumm = ""             # offenes Element ohne Anzeige
        self.stumm_tiefe = 0
        self.zu_tief = False
        self.aus: list[str] = []
        self.weg = 0
        self.verborgen: list[str] = []
        self.verborgen_laenge = 0
        self.verborgen_abgeschnitten = False
        # Zustand je PFAD: zwei Zellen derselben Tabelle mit denselben Attributen
        # sehen gleich aus. Ohne das prueft jede von tausend Zeilen eines
        # Newsletters jede Regel neu (gemessen 23 s statt 1 s).
        self.pfade: dict[tuple, tuple] = {}

    # -- Stil -----------------------------------------------------------
    @staticmethod
    def _kaskade(treffer: list, eigene: list, an=frozenset()) -> dict:
        """Regeln nach Rang, Gewicht und Folge, dann inline, dann !important.

        ``an``: welche UNGEWISSEN Teile in dieser Fassung gelten – Regeln
        (``("r", folge)``) und unsichere Angaben (``("d", folge, i)`` in einer
        Regel, ``("i", i)`` inline). Regeln aus ``@layer`` verlieren ohne
        ``!important`` gegen alle ohne Ebene und gewinnen mit (R4)."""
        stil: dict[str, str] = {}
        for wichtig in (False, True):
            # Ebenen-Rang: ohne !important zuerst die Ebenen, mit !important
            # zuletzt und in umgekehrter Folge (Naeherung: Folge der Regel).
            reihe = sorted(treffer, key=lambda r: (
                (1, r[0], -r[1]) if r[4] else (0, r[0], r[1])) if wichtig
                else ((0, r[0], r[1]) if r[4] else (1, r[0], r[1])))
            for gewicht, folge, deks, ungewiss, lage in reihe:
                if ungewiss and ("r", folge) not in an:
                    continue
                for i, (n, w, imp, sicher) in enumerate(deks):
                    if imp == wichtig and (sicher or ("d", folge, i) in an):
                        stil[n] = w
            for i, (n, w, imp, sicher) in enumerate(eigene):
                if imp == wichtig and (sicher or ("i", i) in an):
                    stil[n] = w
        return stil

    @staticmethod
    def _fassungen(teile: list) -> list:
        """Welche Kombinationen ungewisser Teile gerechnet werden: bis
        ``KOMBI_MAX`` Teile alle, darueber keiner, alle, jeder einzeln und alle
        bis auf einen (R4: zwei Regeln verstecken erst ZUSAMMEN)."""
        n = len(teile)
        if n <= KOMBI_MAX:
            return [frozenset(t for b, t in enumerate(teile) if maske >> b & 1)
                    for maske in range(1 << n)]
        alle = frozenset(teile)
        return [frozenset(), alle] + [frozenset((t,)) for t in teile] + [alle - {t} for t in teile]

    def _zustand(self, eltern: list, tag: str, attrs: dict, vorfahren: list) -> list:
        """Moegliche Zustaende eines Elements – eine Liste, weil das Modul nicht
        jede Regel sicher nachrechnet. Text ist nur sichtbar, wenn ER IN JEDEM
        Zustand sichtbar ist.

        Q9: Regeln mit UNGEWISSER Geltung (``:not()``, Geschwister,
        ``@supports``, ``@layer``, unbekannte @media-Bedingung, Verschachtelung)
        gelten nur, wo sie verstecken. R4: das galt nur je Regel einzeln und nur
        fuer das Element selbst – zwei Regeln, die erst zusammen verstecken, und
        eine Regel am Elternteil, deren Wirkung erst das Kind versteckt
        (weisse Schrift auf schwarzem Grund, das Kind setzt Weiss als Grund),
        gingen durch. Jetzt: jede Kombination (``_fassungen``) aus jedem
        Zustand des Elternteils, alle Ergebnisse vererbt. Unsichere Angaben
        (``_streng``) zaehlen wie ungewisse Regeln."""
        treffer = self.regeln.fuer(tag, attrs, vorfahren)
        eigene = deklarationen(attrs["style"]) if attrs.get("style") else []
        teile = []
        for gewicht, folge, deks, ungewiss, lage in treffer:
            if ungewiss:
                teile.append(("r", folge))
            teile += [("d", folge, i) for i, d in enumerate(deks) if not d[3]]
        teile += [("i", i) for i, d in enumerate(eigene) if not d[3]]
        if len(teile) > TEILE_MAX:
            weg = []
            for p in eltern:
                z = p.kopie()
                z.weg = True
                weg.append(z)
            return _buendeln(weg)
        stile, gesehen = [], set()
        for an in (self._fassungen(teile) if teile else [frozenset()]):
            if teile:
                self.regeln.schritte += 10 * (len(treffer) + len(eigene)) + 20
                if self.regeln.schritte > SCHRITTE_MAX:
                    raise _ZuAufwendig()
            st = self._kaskade(treffer, eigene, an)
            k = tuple(sorted(st.items()))
            if k not in gesehen:
                gesehen.add(k)
                stile.append(st)
        raus = []
        for p in eltern:
            for st in stile:
                if teile:
                    self.regeln.schritte += 50
                    if self.regeln.schritte > SCHRITTE_MAX:
                        raise _ZuAufwendig()
                raus.append(_anwenden(p, tag, attrs, st))
        return _buendeln(raus)

    def _rechnen(self, i: int) -> None:
        """Zustaende des Elements an Stelle ``i`` aus seinem Elternteil."""
        e = self.stapel[i]
        oben = self.stapel[i - 1] if i else None
        schluessel = (oben.pfad if oben else 0, e.tag, tuple(e.attrs.items()))
        da = self.pfade.get(schluessel)
        if da is None:
            z = self._zustand(oben.zustand if oben else self.grund, e.tag, e.attrs,
                              self.stapel[:i])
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
        if self.stumm == "rp" and t in ("rt", "rp"):
            # ``</rp>`` darf fehlen: ein folgendes ``<rt>``/``<rp>`` beendet es.
            self.stumm = ""
        if self.stumm:
            if t == self.stumm:
                self.stumm_tiefe += 1
            return
        if t in _STUMM or (t in _STUMM_FREMD and (self.offen.get("svg") or self.offen.get("math"))):
            self.stumm, self.stumm_tiefe = t, 1
            return
        # Bei doppelten Attributen gewinnt im Browser das ERSTE.
        a: dict[str, str] = {}
        for n, w in attrs:
            a.setdefault((n or "").lower(), "" if w is None else str(w))
        if t in ("html", "body"):
            # Nie auf den Stapel: ihr Ende-Tag beendet im Browser nichts.
            self.grund = self._zustand(self.grund, t, a, [])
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
        if self.stumm == "rp" and t == "ruby":
            self.stumm = ""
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
        # Text in SVG (``<text>``, ``<foreignObject>``) zeichnet der Browser mit
        # eigenen Regeln (``fill``, ``x``/``y``, ``font-size``-Attribut) – das
        # rechnet das Modul nicht nach: stumm (Q9). Mailprogramme zeigen SVG
        # ohnehin selten.
        if self.zu_tief or not all(x.text_sichtbar() for x in z) or self.offen.get("svg"):
            if zaehlen:
                self._verstecken(text)
            return
        self.aus.append(text if any(x.roh for x in z) else re.sub(r"[ \t\r\n\f\v]+", " ", text))


    def _verstecken(self, text: str) -> None:
        n = _zaehlen(text)
        self.weg += n
        if n and self.verborgen_laenge < VERBORGEN_MAX:
            self.verborgen.append(text)
            self.verborgen_laenge += len(text)
        elif n:
            self.verborgen_abgeschnitten = True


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
            # Regeln nach der ``REGELN_MAX``-ten blieben ungelesen (P9). Bis R4
            # ging der Text dann mit dem Vermerk ``ungeprueft`` weiter – 3.001
            # Fuellregeln vor ``.x{display:none}`` brachten das Versteck ans
            # Modell. Jetzt wie bei Frist und Ausnahme: KEIN Text.
            return _zurueck("zu viele Stilregeln (mehr als %d)" % REGELN_MAX)
        e.text, n = zeichen_saeubern(_glaetten("".join(leser.aus)))
        e.weg = leser.weg + n
        geglaettet = _glaetten(" ".join(leser.verborgen))
        e.verborgen = geglaettet[:VERBORGEN_MAX]
        e.verborgen_abgeschnitten = leser.verborgen_abgeschnitten or len(geglaettet) > VERBORGEN_MAX
    except Exception as f:  # noqa: BLE001
        # Wie bei abgelaufener Frist: KEIN Text (Befund Mythos 5.2, Q7,
        # 2026-12-14). Eine Ausnahme kann ein Absender herbeifuehren
        # (``font:1.2.3 x`` liess ``float()`` werfen) – mit einem Rueckfall auf
        # den ungeprueften Text waere sie der Weg, Verstecktes ans Modell zu
        # bringen.
        return _zurueck("Pruefung gescheitert (%s: %s)" % (type(f).__name__, f))
    return e


# ── Grenzen im Dienst (Befund Mythos 5.2, Q11, 2026-12-14) ───────────────────
#
# Bis dahin wartete ``aus_html`` bis zu ZEIT_S auf einen freien Platz und lief
# danach bis zu ZEIT_S – in einem Thread des GEMEINSAMEN Pools von
# ``asyncio.to_thread``. 6 gleichzeitige Aufrufe zu je 3 langsamen Nachrichten
# liessen ein fremdes ``to_thread`` 29,5 s warten. Jetzt:
#   * ein belegter Platz haelt den Text SOFORT zurueck (kein Warten im Thread),
#   * ``budget()`` setzt eine Frist fuer alle Pruefungen einer Anfrage; ist sie
#     aufgebraucht, wird ohne Kindprozess zurueckgehalten,
#   * die Add-in-Wege rechnen ueber ``ausfuehren`` in einem EIGENEN kleinen Pool
#     mit gedeckelter Warteschlange, gesamt und je Benutzer.
class _Plaetze:
    """Die GLEICHZEITIG Plaetze fuer Kindprozesse, gedeckelt je Benutzer und mit
    Reserve fuer den Regel-Laeufer (R5). Nimmt NIE wartend: ``nehmen`` gibt
    ``None`` (genommen) oder den Grund der Abweisung."""

    def __init__(self):
        self._sperre = threading.Lock()
        self.belegt = 0
        self.regel = 0
        self.je: dict = {}

    def nehmen(self, wer: str, regel: bool):
        with self._sperre:
            if self.belegt >= GLEICHZEITIG:
                return "alle %d Plaetze belegt" % GLEICHZEITIG
            if regel:
                # Der Laeufer arbeitet je Regel nacheinander; er zaehlt nicht
                # gegen den Deckel des Besitzers – sonst saehe ein Benutzer,
                # der seine eigenen Plaetze belegt, seine Regel stehen.
                self.regel += 1
            else:
                if self.belegt - self.regel >= GLEICHZEITIG - PLAETZE_REGEL:
                    return "freie Plaetze nur fuer den Regel-Laeufer"
                if self.je.get(wer, 0) >= PLAETZE_JE_BENUTZER:
                    return "Benutzer belegt schon %d Plaetze" % PLAETZE_JE_BENUTZER
                self.je[wer] = self.je.get(wer, 0) + 1
            self.belegt += 1
            return None

    def geben(self, wer: str, regel: bool) -> None:
        with self._sperre:
            self.belegt = max(0, self.belegt - 1)
            if regel:
                self.regel = max(0, self.regel - 1)
                return
            rest = self.je.get(wer, 1) - 1
            if rest > 0:
                self.je[wer] = rest
            else:
                self.je.pop(wer, None)


_plaetze = _Plaetze()
# Wer prueft: (Benutzer, Regel-Laeufer?). Gesetzt ueber ``fuer``; ohne Angabe
# gilt der Postfach-Inhaber aus ``mail_accounts.current_mail_user`` (Werkzeuge
# im Chat), sonst ein gemeinsamer Schluessel "?" (wie ein Benutzer gedeckelt).
_inhaber: contextvars.ContextVar = contextvars.ContextVar("mail_sichtbar_inhaber", default=None)


@contextlib.contextmanager
def fuer(benutzer: str, regel: bool = False):
    """Pruefungen im Block zaehlen fuer ``benutzer``; ``regel=True`` nur fuer
    den Regel-Laeufer der Automatik (nicht fuer Testlauf oder Add-in – das sind
    Handlungen des Benutzers). ``asyncio.to_thread`` reicht den Kontext weiter."""
    marke = _inhaber.set((str(benutzer or "").strip().lower(), bool(regel)))
    try:
        yield
    finally:
        _inhaber.reset(marke)


def _wer() -> tuple:
    w = _inhaber.get()
    if w is not None and w[0]:
        return w
    try:
        from backend import mail_accounts  # noqa: PLC0415
        u = str(mail_accounts.current_mail_user.get() or "").strip().lower()
    except Exception:  # noqa: BLE001
        u = ""
    return (u or "?", bool(w and w[1]))
# Monotone Endzeit des laufenden Budgets (``None`` = keins). ``asyncio.to_thread``
# und ``ausfuehren`` reichen den Kontext in den Thread weiter.
_frist: contextvars.ContextVar = contextvars.ContextVar("mail_sichtbar_frist", default=None)


class Ausgelastet(Exception):
    """Warteschlange der Pruefung voll (``voll``) oder Benutzer hat schon
    JE_BENUTZER Auftraege offen (``benutzer``)."""

    def __init__(self, grund: str):
        super().__init__(grund)
        self.grund = grund


@contextlib.contextmanager
def budget(sekunden: float = BUDGET_S):
    """Zeitbudget fuer alle Pruefungen innerhalb des Blocks. Ein aeusseres,
    knapperes Budget bleibt massgeblich (verschachtelt wird nie verlaengert)."""
    ende = time.monotonic() + float(sekunden)
    alt = _frist.get()
    if alt is not None:
        ende = min(ende, alt)
    marke = _frist.set(ende)
    try:
        yield
    finally:
        _frist.reset(marke)


_pool = None
_pool_sperre = threading.Lock()
_offen_gesamt = 0
_offen_je: dict = {}


def _pool_holen():
    global _pool
    with _pool_sperre:
        if _pool is None:
            from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
            _pool = ThreadPoolExecutor(max_workers=POOL_GROESSE,
                                       thread_name_prefix="jarvis-sichtbar")
        return _pool


async def ausfuehren(fn, *args, benutzer: str = "", sekunden: float = BUDGET_S):
    """``fn(*args)`` (blockierend, ruft ``aus_html``) im eigenen Pool unter einem
    Budget von ``sekunden`` ausfuehren – nie per ``asyncio.to_thread`` (Q11).

    Wirft ``Ausgelastet``, BEVOR etwas wartet. Zaehlen und Pruefen liegen ohne
    ``await`` dazwischen in der Ereignisschleife – also ohne Wettlauf. Das Budget
    beginnt, wenn der Auftrag im Pool anlaeuft (die Wartezeit ist gedeckelt)."""
    import asyncio  # noqa: PLC0415 – nicht im Kindprozess laden
    global _offen_gesamt
    schluessel = str(benutzer or "").strip().lower()
    if _offen_je.get(schluessel, 0) >= JE_BENUTZER:
        raise Ausgelastet("benutzer")
    if _offen_gesamt >= POOL_GROESSE + WARTEND_MAX:
        raise Ausgelastet("voll")
    _offen_gesamt += 1
    _offen_je[schluessel] = _offen_je.get(schluessel, 0) + 1

    def lauf():
        with budget(sekunden), fuer(schluessel or "?"):
            return fn(*args)
    try:
        kontext = contextvars.copy_context()
        return await asyncio.get_running_loop().run_in_executor(
            _pool_holen(), kontext.run, lauf)
    finally:
        _offen_gesamt -= 1
        rest = _offen_je.get(schluessel, 1) - 1
        if rest > 0:
            _offen_je[schluessel] = rest
        else:
            _offen_je.pop(schluessel, None)


def _zurueck(grund: str) -> Ergebnis:
    print("[Mail] Sichtbarkeit: %s – Text zurueckgehalten." % grund, flush=True)
    return Ergebnis(zurueckgehalten=True)


def aus_html(html: str) -> Ergebnis:
    """Sichtbarer Text einer HTML-Nachricht. Wirft nicht.

    Scheitert die Pruefung oder braucht sie laenger als ``ZEIT_S``, kommt KEIN
    Text zurueck (``zurueckgehalten``, Grund im Journal, der Hinweis sagt es
    dem Benutzer): beides kann ein Absender herbeifuehren (Q7, 2026-12-14 –
    bis dahin ging der Text nach einer Ausnahme ungeprueft weiter).

    Blockiert bis zu ``ZEIT_S`` bzw. bis zum Ende des laufenden ``budget()``
    (Warten auf den Kindprozess, ohne GIL), wartet aber NIE auf einen freien
    Platz: sind alle GLEICHZEITIG belegt, die des Benutzers voll oder nur noch
    die Reserve des Regel-Laeufers frei, wird sofort zurueckgehalten (Q11, R5).
    Aus der Ereignisschleife nur ueber ``ausfuehren`` oder ``asyncio.to_thread``.
    """
    roh = str(html or "")
    if len(roh) <= DIREKT_MAX:
        return _aus_html_direkt(roh)
    frist = float(ZEIT_S)
    ende = _frist.get()
    if ende is not None:
        frist = min(frist, ende - time.monotonic())
        if frist <= 0.1:
            return _zurueck("Zeitbudget der Anfrage aufgebraucht")
    wer, regel = _wer()
    grund = _plaetze.nehmen(wer, regel)
    if grund:
        return _zurueck(grund)
    try:
        p = subprocess.run(
            [sys.executable, "-I", os.path.abspath(__file__), str(SPEICHER_BYTES), str(ZEIT_S)],
            input=roh.encode("utf-8", "surrogatepass"), stdout=subprocess.PIPE,
            stderr=None, timeout=frist, check=False)
    except subprocess.TimeoutExpired:
        return _zurueck("Frist von %.1f s abgelaufen" % frist)
    except OSError as f:
        return _zurueck("Pruefprozess nicht startbar (%s)" % f)
    finally:
        _plaetze.geben(wer, regel)
    if p.returncode != 0:
        return _zurueck("Pruefprozess endete mit %s" % p.returncode)
    try:
        d = json.loads(p.stdout.decode("utf-8", "surrogatepass"))
        return Ergebnis(**{f.name: d[f.name] for f in fields(Ergebnis)})
    except (ValueError, KeyError, TypeError) as f:
        return _zurueck("Antwort des Pruefprozesses unlesbar (%s)" % f)


def darstellung(teil, art, kinder, anhang, tiefe: int = 0):
    """``(html_teil, text_teil)`` – den Rumpf, den ein Mailprogramm ZEIGT (Q8,
    Mythos 5.2, 2026-12-14). Fuer IMAP (``email.message``) und Gmail (JSON)
    dieselbe Regel; ``art``/``kinder``/``anhang`` lesen den jeweiligen Teil.

    - Anhaenge (``Content-Disposition: attachment`` oder Dateiname) zaehlen nie.
    - In eine angehaengte Nachricht (``message/rfc822``) wird nicht abgestiegen.
    - Nur in ``multipart/alternative`` gilt die LETZTE Fassung (HTML vor Text);
      in ``mixed`` und allen anderen der ERSTE Teil, der einen Rumpf traegt,
      in ``related`` die Wurzel (erster Teil).
    Bis dahin gewann jeder HTML-Teil ohne Dateinamen – ein namenloser HTML-
    Anhang oder eine angehaengte .eml ersetzte den Rumpf, den der Empfaenger
    sieht."""
    if teil is None or tiefe > 20 or anhang(teil):
        return None, None
    a = str(art(teil) or "").lower()
    if a == "text/html":
        return teil, None
    if a == "text/plain":
        return None, teil
    if not a.startswith("multipart/"):
        return None, None
    k = list(kinder(teil) or [])
    if a == "multipart/alternative":
        text = None
        for t in reversed(k):
            h, x = darstellung(t, art, kinder, anhang, tiefe + 1)
            if h is not None:
                return h, None
            text = text or x
        return None, text
    if a == "multipart/related":
        k = k[:1]
    for t in k:
        h, x = darstellung(t, art, kinder, anhang, tiefe + 1)
        if h is not None or x is not None:
            return h, x
    return None, None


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
