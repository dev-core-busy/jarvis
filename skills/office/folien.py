"""Bausteine fuer ``office_create_powerpoint``: Text messen und umbrechen,
Tabellen, Bilder, Vergleich.

ANLASS (2026-12-23): ein Probedeck wurde gerendert statt nur erzeugt. Eine
Tabelle ergab eine LEERE Folie, ein Bild fiel weg, von neun langen Punkten
liefen zwei unten aus der Folie – und das Werkzeug meldete jedes Mal „wurde
erstellt". Seitdem gilt hier: was nicht auf die Folie kommt, wird genannt, und
was nicht auf EINE Folie passt, bekommt eine zweite.

Gemessen wird mit den Zeichenbreiten der Helvetica (AFM). Die Hausschrift ist
eine Helvetica, auf dem Server aber nicht installiert – eine Messung ueber die
installierten Schriften ergaebe die Breiten der Ersatzschrift.
"""

import ast
import json
import math
import re
import unicodedata

EMU_PT = 12700
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"

ZEILENHOEHE = 1.2            # Zeilenabstand „einfach" in Vielfachen der Schriftgroesse
FETT = 1.07                  # Fettschnitt laeuft breiter
RESERVE = 0.97               # nutzbarer Anteil der Zeile (Schriftunterschiede)

# ─────────────────────────────────────────────────────────────────────────
# Text messen
# ─────────────────────────────────────────────────────────────────────────
_BREITE_JE_ZEICHEN = {
    " ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667, "'": 191,
    "(": 333, ")": 333, "*": 389, "+": 584, ",": 278, "-": 333, ".": 278, "/": 278,
    ":": 278, ";": 278, "<": 584, "=": 584, ">": 584, "?": 556, "@": 1015,
    "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778, "H": 722,
    "I": 278, "J": 500, "K": 667, "L": 556, "M": 833, "N": 722, "O": 778, "P": 667,
    "Q": 778, "R": 722, "S": 667, "T": 611, "U": 722, "V": 667, "W": 944, "X": 667,
    "Y": 667, "Z": 611, "_": 556,
    "c": 500, "f": 278, "i": 222, "j": 222, "k": 500, "l": 222, "m": 833, "r": 333,
    "s": 500, "t": 278, "v": 500, "w": 722, "x": 500, "y": 500, "z": 500,
    "ß": 611, "–": 556, "—": 1000, "…": 1000, "€": 556, "•": 350, "\u00a0": 278,
}


def _zeichen(z: str) -> int:
    b = _BREITE_JE_ZEICHEN.get(z)
    if b is not None:
        return b
    if unicodedata.east_asian_width(z) in ("W", "F"):
        return 1000
    grund = unicodedata.normalize("NFD", z)[0]      # 'Ä' ist so breit wie 'A'
    return _BREITE_JE_ZEICHEN.get(grund, 556)


def textbreite(text: str, pt: float, fett: bool = False) -> float:
    """Breite einer Zeile in Punkt."""
    return sum(_zeichen(z) for z in text) / 1000.0 * pt * (FETT if fett else 1.0)


def zeilenzahl(text: str, breite_pt: float, pt: float, fett: bool = False) -> int:
    """Wie viele Zeilen ``text`` in einer Box der Breite ``breite_pt`` belegt."""
    nutz = max(breite_pt * RESERVE, 1.0)
    luecke = textbreite(" ", pt, fett)
    n = 0
    for teil in str(text).split("\n"):
        n += 1
        voll = 0.0
        for wort in teil.split():
            w = textbreite(wort, pt, fett)
            if voll and voll + luecke + w > nutz:
                n += 1
                voll = 0.0
            if w > nutz:                       # bricht mitten im Wort um
                n += math.ceil(w / nutz) - 1
                w = w % nutz
            voll += (luecke if voll else 0.0) + w
    return n


def laengstes_wort(text: str, pt: float, fett: bool = False) -> float:
    return max((textbreite(w, pt, fett) for w in str(text).split()), default=0.0)


# ─────────────────────────────────────────────────────────────────────────
# Eintraege (Aufzaehlung, Freitext)
# ─────────────────────────────────────────────────────────────────────────
_PUNKT_ZEICHEN = re.compile(r"^(?:[•·▪◦]\s*|[-*–]\s+(?=\D))")
_FETT_MARKE = re.compile(r"\*\*(\S(?:[^*]*\S)?)\*\*")
_RAUTE = re.compile(r"^#{1,6}\s+")
MAX_EBENE = 4


def ohne_marken(text) -> str:
    """Text ohne Markdown-Fettmarken (fuer Titel und Messung)."""
    return _FETT_MARKE.sub(r"\1", _RAUTE.sub("", str(text or "")))


def _ganzzahl(wert):
    try:
        return int(wert or 0)
    except (TypeError, ValueError):
        return None


def eintraege(bullets=None, text="") -> list:
    """Bringt Aufzaehlung UND Freitext auf ``[(Text, Ebene), …]``.

    Beides zusammen, Freitext zuerst: bis 2026-12-23 gewann die Aufzaehlung und
    ein daneben geschickter 'content' fiel wortlos weg. Ein als Text
    geschicktes 'bullets' ging ebenso verloren."""
    raus = []

    def dazu(s, ebene):
        s = str(s).strip()
        tiefe = 0
        # '> ' am Anfang = eine Ebene tiefer (bequeme Schreibweise fuer das
        # Modell, das sonst verschachtelte Objekte bauen muesste).
        while s.startswith(">"):
            tiefe += 1
            s = s[1:].lstrip()
        s = _RAUTE.sub("", _PUNKT_ZEICHEN.sub("", s))
        if s:
            raus.append((s, max(0, min(ebene + tiefe, MAX_EBENE))))

    def gehen(wert, ebene):
        if wert is None or ebene > MAX_EBENE + 1:
            return
        if isinstance(wert, dict):
            titel = wert.get("titel") or wert.get("title") or wert.get("name") or ""
            inhalt = wert.get("text") or wert.get("content") or wert.get("beschreibung") or ""
            e = ebene + (_ganzzahl(wert.get("level") or wert.get("ebene")) or 0)
            dazu(f"{titel}: {inhalt}" if titel and inhalt else (titel or inhalt), e)
            for feld in ("unterpunkte", "punkte", "bullets", "children", "sub"):
                if wert.get(feld):
                    gehen(wert[feld], e + 1)
        elif isinstance(wert, (list, tuple)):
            for w in wert:
                if (isinstance(w, (list, tuple)) and len(w) == 2 and isinstance(w[0], str)
                        and not isinstance(w[1], bool) and isinstance(w[1], int)):
                    dazu(w[0], ebene + w[1])               # ('Text', 1)
                elif isinstance(w, (list, tuple)):
                    gehen(w, ebene + 1)
                else:
                    gehen(w, ebene)
        else:
            for zeile in str(wert).splitlines():
                dazu(zeile, ebene)

    gehen(text or None, 0)
    gehen(bullets, 0)
    return raus


def schreibe(absatz, text: str) -> None:
    """Setzt den Text eines Absatzes; ``**fett**`` wird zu einem fetten Lauf."""
    text = str(text)
    if not _FETT_MARKE.search(text):
        absatz.text = text
        return
    for i, stueck in enumerate(_FETT_MARKE.split(text)):
        if stueck:
            lauf = absatz.add_run()
            lauf.text = stueck
            if i % 2:
                lauf.font.bold = True


_SCHLUESSEL_FOLGT = re.compile(r'\s*,\s*"[^"\\]*"\s*:')
MAX_KLAMMERFEHLER = 3


def klammern_richten(text: str) -> str:
    """Behebt falsch gezaehlte Klammern in einem als TEXT geschickten Foliensatz.

    Am echten Modell gemessen (DEV, 2026-12-23): in 5 von 15 Laeufen kam 'slides'
    als Text mit GENAU EINER falschen Klammer – meist eine zu viel hinter
    'rechts' (``}}, "title": …``) oder das letzte ``]`` fehlte. Der Fehler warf
    den ganzen Foliensatz weg, und zwei Laeufe endeten ohne Praesentation.

    Geaendert werden NUR Klammern, nie Inhalt. Ein mitten im Text oder in einer
    Folie abgerissenes Argument wird NICHT ergaenzt (Rueckgabe ""): das saehe
    vollstaendig aus und waere es nicht."""
    raus, stapel, fehler = [], [], 0
    in_text = flucht = False
    for i, z in enumerate(text):
        if in_text:
            raus.append(z)
            if flucht:
                flucht = False
            elif z == "\\":
                flucht = True
            elif z == '"':
                in_text = False
            continue
        if z == '"':
            in_text = True
        elif z in "{[":
            stapel.append(z)
        elif z in "}]":
            offen = "{" if z == "}" else "["
            if z == "]" and stapel[-2:] == ["[", "{"]:      # Folie nicht geschlossen
                raus.append("}")
                stapel.pop()
                fehler += 1
            zu_frueh = (z == "}" and stapel[-2:] == ["[", "{"]
                        and _SCHLUESSEL_FOLGT.match(text, i + 1))
            if not stapel or stapel[-1] != offen or zu_frueh:
                fehler += 1                                 # ueberzaehlig: weglassen
                continue
            stapel.pop()
        raus.append(z)
    if stapel == ["["] and not in_text:
        raus.append("]")
        stapel.pop()
        fehler += 1
    return "".join(raus) if not stapel and not in_text and fehler <= MAX_KLAMMERFEHLER else ""


# ─────────────────────────────────────────────────────────────────────────
# Absatzstile der Vorlage lesen
# ─────────────────────────────────────────────────────────────────────────
class Stil:
    """Groesse, Abstaende und Einzug je Ebene – so, wie die Vorlage sie vererbt."""

    def __init__(self, layout_ph, titel: bool = False):
        self.gross_schreiben = False
        self.ebenen = []
        quellen = self._quellen(layout_ph, titel)
        for e in range(MAX_EBENE + 1):
            pt = float(self._attribut(quellen, e, "defRPr", "sz") or 1800) / 100.0
            self.ebenen.append((
                pt,
                self._abstand(quellen, e, "spcBef", pt),
                self._abstand(quellen, e, "spcAft", pt),
                float(self._attribut(quellen, e, "", "marL") or 0) / EMU_PT,
                self._zeilen(quellen, e),
            ))
        self.gross_schreiben = self._attribut(quellen, 0, "defRPr", "cap") == "all"
        self.raender = self._raender(layout_ph)

    @staticmethod
    def _quellen(layout_ph, titel):
        """Vererbungsfolge: Layout-Platzhalter, dann Textstil des Masters."""
        raus = []
        try:
            el = layout_ph._element.find(f".//{{{A}}}lstStyle")
            if el is not None:
                raus.append(el)
            master = layout_ph.part.slide_layout.slide_master.element
            stil = master.find(f"{{{P}}}txStyles/{{{P}}}{'titleStyle' if titel else 'bodyStyle'}")
            if stil is not None:
                raus.append(stil)
        except AttributeError:
            pass
        return raus

    @staticmethod
    def _attribut(quellen, ebene, kind, name):
        for q in quellen:
            el = q.find(f"{{{A}}}lvl{ebene + 1}pPr")
            if el is not None and kind:
                el = el.find(f"{{{A}}}{kind}")
            if el is not None and el.get(name) is not None:
                return el.get(name)
        return None

    @staticmethod
    def _abstand(quellen, ebene, kind, pt):
        for q in quellen:
            el = q.find(f"{{{A}}}lvl{ebene + 1}pPr/{{{A}}}{kind}")
            if el is None or not len(el):
                continue
            wert = float(el[0].get("val") or 0)
            return wert / 100.0 if el[0].tag.endswith("spcPts") else pt * wert / 100000.0
        return 0.0

    @staticmethod
    def _zeilen(quellen, ebene):
        for q in quellen:
            el = q.find(f"{{{A}}}lvl{ebene + 1}pPr/{{{A}}}lnSpc/{{{A}}}spcPct")
            if el is not None:
                return float(el.get("val") or 100000) / 100000.0
        return 1.0

    @staticmethod
    def _raender(ph):
        """(links+rechts, oben+unten) in Punkt."""
        el = ph._element.find(f".//{{{A}}}bodyPr")

        def wert(name, vorgabe):
            roh = el.get(name) if el is not None else None
            return float(roh if roh is not None else vorgabe) / EMU_PT
        return (wert("lIns", 91440) + wert("rIns", 91440),
                wert("tIns", 45720) + wert("bIns", 45720))

    def hoehe(self, eintrag, breite_emu) -> float:
        """Hoehe eines Eintrags in Punkt."""
        text, ebene = eintrag
        pt, vor, nach, einzug, abstand = self.ebenen[min(ebene, MAX_EBENE)]
        breite = breite_emu / EMU_PT - self.raender[0] - einzug
        n = zeilenzahl(ohne_marken(text), breite, pt)
        return n * pt * ZEILENHOEHE * abstand + vor + nach

    def nutzhoehe(self, hoehe_emu) -> float:
        # Der Abstand NACH dem letzten Absatz braucht keinen Platz auf der Folie.
        return hoehe_emu / EMU_PT - self.raender[1] + self.ebenen[0][2]


# ─────────────────────────────────────────────────────────────────────────
# Umbrechen auf Folien
# ─────────────────────────────────────────────────────────────────────────
def _gruppen(liste) -> list:
    """Hauptpunkt samt seinen Unterpunkten – bleibt auf einer Folie zusammen."""
    raus = []
    for e in liste:
        if raus and e[1] > raus[-1][0][1]:
            raus[-1].append(e)
        else:
            raus.append([e])
    return raus


def _zerlegen(eintrag, passt) -> list:
    """Teilt EINEN Eintrag, der allein keine Folie fuellt, sondern sprengt.

    Erst an Satzenden, sonst an Woertern. ``passt(text)`` entscheidet."""
    text, ebene = eintrag
    raus, puffer = [], ""
    for satz in re.split(r"(?<=[.!?])\s+", text):
        teile = [satz] if passt(satz) else satz.split()
        for t in teile:
            neu = f"{puffer} {t}".strip()
            if puffer and not passt(neu):
                raus.append((puffer, ebene))
                puffer = t
            else:
                puffer = neu
    if puffer:
        raus.append((puffer, ebene))
    return raus


def _fuellen(gruppen, stil, box, faktor=1.0):
    """Fuellt der Reihe nach. ``box(i)`` = (Breite, Hoehe) der i-ten Seite in EMU."""
    seiten, voll = [[]], 0.0

    def frei(i):
        return stil.nutzhoehe(box(i)[1]) * faktor

    def hoehe(teile, i):
        return sum(stil.hoehe(e, box(i)[0]) for e in teile)

    def neue_seite():
        nonlocal voll
        seiten.append([])
        voll = 0.0

    for g in gruppen:
        if voll + hoehe(g, len(seiten) - 1) > frei(len(seiten) - 1):
            naechste = len(seiten) if seiten[-1] else len(seiten) - 1
            if hoehe(g, naechste) <= frei(naechste):
                neue_seite()
            else:                                   # die Gruppe selbst ist zu hoch
                for e in g:
                    i = len(seiten) if seiten[-1] else len(seiten) - 1
                    for teil in _zerlegen(e, lambda t, i=i, e=e:
                                          hoehe([(t, e[1])], i) <= frei(i)):
                        if seiten[-1] and voll + hoehe([teil], len(seiten) - 1) > frei(len(seiten) - 1):
                            neue_seite()
                        seiten[-1].append(teil)
                        voll += hoehe([teil], len(seiten) - 1)
                continue
        seiten[-1].extend(g)
        voll += hoehe(g, len(seiten) - 1)
    return seiten


def umbrechen(liste, stil, box) -> list:
    """Verteilt Eintraege auf so wenige Seiten wie moeglich, gleichmaessig gefuellt.

    ``box`` ist (Breite, Hoehe) oder eine Funktion Seitennummer -> (Breite, Hoehe).
    """
    fest = not callable(box)
    f = (lambda i: box) if fest else box
    gruppen = _gruppen(liste)
    if not gruppen:
        return []
    seiten = _fuellen(gruppen, stil, f)
    if len(seiten) < 2 or not fest:
        return seiten
    # Ausgleichen: sonst steht auf der letzten Folie ein einzelner Punkt.
    hoechste = max(sum(stil.hoehe(e, box[0]) for e in g) for g in gruppen)
    nutz = stil.nutzhoehe(box[1])
    for prozent in range(40, 100, 5):
        if hoechste > nutz * prozent / 100.0:
            continue
        versuch = _fuellen(gruppen, stil, f, prozent / 100.0)
        if len(versuch) == len(seiten):
            return versuch
    return seiten


def spalten(liste, stil, box) -> list:
    """Verteilt EINE Aufzaehlung auf zwei Spalten; Rueckgabe je Folie (links, rechts)."""
    gruppen = _gruppen(liste)
    mitte = (len(gruppen) + 1) // 2
    links = [e for g in gruppen[:mitte] for e in g]
    rechts = [e for g in gruppen[mitte:] for e in g]
    if len(umbrechen(links, stil, box)) <= 1 and len(umbrechen(rechts, stil, box)) <= 1:
        return [(links, rechts)]
    # Zu viel fuer eine Folie: spaltenweise weiterlesen (links, rechts, naechste Folie).
    s = umbrechen(liste, stil, box)
    return [(s[i], s[i + 1] if i + 1 < len(s) else []) for i in range(0, len(s), 2)]


# ─────────────────────────────────────────────────────────────────────────
# Ueberschriften einpassen
# ─────────────────────────────────────────────────────────────────────────
def einpassen(ph, layout_ph, kleinste: float = 0.6, zeilen: int = 2,
              titel: bool = True) -> bool:
    """Verkleinert eine zu lange Ueberschrift ueber PowerPoints eigenes Anpassen.

    ``normAutofit`` statt einer festen Schriftgroesse: die Groesse kommt weiter
    aus der Vorlage, nach dem Kuerzen des Titels steht sie wieder auf 100 %.
    Die Box waechst dabei auf ``zeilen`` Zeilen – PowerPoint und LibreOffice
    rechnen beim Oeffnen gegen die Box nach und verkleinerten sonst weiter.

    Rueckgabe: False, wenn der Text selbst verkleinert nicht passt."""
    from lxml import etree

    stil = Stil(layout_ph, titel=titel)
    text = ph.text_frame.text
    if stil.gross_schreiben:
        text = text.upper()
    pt = stil.ebenen[0][0]
    breite = ph.width / EMU_PT - stil.raender[0]
    layout_body = layout_ph._element.find(f".//{{{A}}}bodyPr")
    unten = layout_body is not None and layout_body.get("anchor") == "b"
    box = ph.height / EMU_PT - stil.raender[1]
    # Unten verankerte Titel sitzen in einer Flaeche (Kapitelkasten) – die waechst nicht.
    nutz = box if unten else max(box, zeilen * pt * ZEILENHOEHE)

    def passt(s):
        return zeilenzahl(text, breite, pt * s, titel) * pt * s * ZEILENHOEHE <= nutz + 0.5
    if passt(1.0):
        return True
    stufe = next((p / 100.0 for p in range(95, int(kleinste * 100) - 1, -5)
                  if passt(p / 100.0)), None)
    faktor = stufe or kleinste
    if nutz > box:
        oben = layout_body is not None and layout_body.get("anchor") == "t"
        neu = int((nutz + stil.raender[1]) * EMU_PT)
        links, y, b, alt = ph.left, ph.top, ph.width, ph.height
        ph.left, ph.top, ph.width, ph.height = (
            links, y if oben else max(0, y - (neu - alt) // 2), b, neu)
    body = ph.text_frame._txBody.find(f"{{{A}}}bodyPr")
    for alt_el in list(body):
        if etree.QName(alt_el).localname in ("normAutofit", "noAutofit", "spAutoFit"):
            body.remove(alt_el)
    fit = etree.SubElement(body, f"{{{A}}}normAutofit")
    fit.set("fontScale", str(int(faktor * 100000)))
    return stufe is not None


# ─────────────────────────────────────────────────────────────────────────
# Tabelle
# ─────────────────────────────────────────────────────────────────────────
TABELLE_MAX_FOLIEN = 6       # darueber will der Benutzer eine Excel-Datei
ZELLE_RAND_X, ZELLE_RAND_Y = 91440, 45720
_TRENNZEILE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_ZAHLZELLE = re.compile(r"^[-+(]?\s*[€$£]?\s*[-+]?\d[\d.,'\s]*(?:%|€|\$|£|[A-Za-z]{1,4}\.?)?\)?$")


def _zelle(wert) -> str:
    if wert is None:
        return ""
    if isinstance(wert, dict):
        wert = next((wert[k] for k in ("text", "wert", "value", "name", "titel", "title")
                     if wert.get(k) is not None), "")
    if isinstance(wert, (list, tuple)):
        return ", ".join(_zelle(w) for w in wert)
    return str(wert).strip()


def _aus_text(text: str):
    """Tabelle, die als Text kam: JSON/Python-Literal, sonst Markdown."""
    for parser in (json.loads, ast.literal_eval):
        try:
            wert = parser(text.strip())
        except Exception:  # noqa: BLE001
            continue
        if isinstance(wert, (dict, list, tuple)):
            return wert
    zeilen = [z for z in text.splitlines() if "|" in z and not _TRENNZEILE.match(z)]
    return [[c.strip() for c in z.strip().strip("|").split("|")] for z in zeilen]


def tabelle_lesen(spec):
    """Bringt eine Tabelle auf ``(Kopf, Zeilen)`` – beides Text, alle gleich lang.

    Angenommen werden die Schreibweisen, die Modelle tatsaechlich schicken:
    {'spalten': […], 'zeilen': [[…], …]}, eine Liste von Listen (erste = Kopf),
    eine Liste von Objekten, Markdown. Unlesbares ergibt ``([], [])`` – der
    Aufrufer MELDET das, statt eine leere Folie zu liefern."""
    if isinstance(spec, str):
        spec = _aus_text(spec)
    kopf, zeilen = None, None
    if isinstance(spec, dict):
        for k in ("spalten", "headers", "header", "kopf", "kopfzeile", "columns"):
            if isinstance(spec.get(k), (list, tuple)):
                kopf = list(spec[k])
                break
        for k in ("zeilen", "rows", "daten", "data", "werte"):
            if isinstance(spec.get(k), str):
                spec = {**spec, k: _aus_text(spec[k])}
            if isinstance(spec.get(k), (list, tuple)):
                zeilen = list(spec[k])
                break
    elif isinstance(spec, (list, tuple)):
        zeilen = list(spec)
    zeilen = zeilen or []
    felder = [_zelle(k) for k in kopf] if kopf else None
    if any(isinstance(z, dict) for z in zeilen):
        if felder is None:
            felder = []
            for z in zeilen:
                felder += [k for k in (z if isinstance(z, dict) else ()) if k not in felder]
        elif not any(f in z for z in zeilen if isinstance(z, dict) for f in felder):
            # Ueberschriften heissen anders als die Felder: nach der Reihenfolge.
            zeilen = [list(z.values()) if isinstance(z, dict) else z for z in zeilen]
        zeilen = [[z.get(f) for f in felder] if isinstance(z, dict) else z for z in zeilen]
    zeilen = [list(z) if isinstance(z, (list, tuple)) else [z] for z in zeilen]
    if felder is None and zeilen:
        felder, zeilen = [_zelle(c) for c in zeilen[0]], zeilen[1:]
    if not felder or not any(str(f).strip() for f in felder) and not zeilen:
        return [], []
    n = max([len(felder)] + [len(z) for z in zeilen])
    felder = [str(f) for f in felder] + [""] * (n - len(felder))
    return felder, [[_zelle(c) for c in z] + [""] * (n - len(z)) for z in zeilen]


def _spaltenbreiten(kopf, zeilen, pt, breite_pt):
    """Breiten in Punkt; zweiter Wert: passt jedes Wort in seine Spalte?"""
    rand = 2 * ZELLE_RAND_X / EMU_PT
    wunsch, mindest = [], []
    for i, k in enumerate(kopf):
        zellen = [ohne_marken(z[i]) for z in zeilen]
        w = max([textbreite(k, pt, True)] + [textbreite(z, pt) for c in zellen
                                             for z in c.split("\n")])
        m = max([laengstes_wort(k, pt, True)] + [laengstes_wort(c, pt) for c in zellen])
        wunsch.append(w / RESERVE + rand + 1)
        mindest.append(m / RESERVE + rand + 1)
    if sum(wunsch) <= breite_pt:
        f = breite_pt / sum(wunsch)
        return [w * f for w in wunsch], True
    if sum(mindest) > breite_pt:
        f = breite_pt / sum(mindest)
        return [m * f for m in mindest], False
    # Rest nach Bedarf; die Wurzel daempft, sonst nimmt EINE lange Spalte alles.
    bedarf = [math.sqrt(max(w - m, 0)) for w, m in zip(wunsch, mindest)]
    rest = breite_pt - sum(mindest)
    return [m + rest * b / (sum(bedarf) or 1) for m, b in zip(mindest, bedarf)], True


def _zeilenhoehen(zeilen, breiten, pt, fett=False):
    rand_x, rand_y = 2 * ZELLE_RAND_X / EMU_PT, 2 * ZELLE_RAND_Y / EMU_PT
    return [max(zeilenzahl(ohne_marken(c), b - rand_x, pt, fett)
                for c, b in zip(z, breiten)) * pt * ZEILENHOEHE + rand_y for z in zeilen]


def tabelle_planen(kopf, zeilen, breite_emu, hoehe_emu, erste_emu=None) -> dict:
    """Schriftgroesse, Spaltenbreiten und Aufteilung auf Folien.

    Groesste Schrift, mit der alles auf EINE Folie passt; sonst 12 pt und
    mehrere Folien mit wiederholtem Kopf. Kleiner als 12 pt nur bei vielen
    Spalten – was niemand lesen kann, gehoert nicht auf eine Folie."""
    erste = (erste_emu or hoehe_emu) / EMU_PT
    folge = hoehe_emu / EMU_PT
    stufen = [16, 14, 12] + ([11, 10] if len(kopf) > 5 else [])
    plan = None
    for pt in stufen:
        breiten, ganz = _spaltenbreiten(kopf, zeilen, pt, breite_emu / EMU_PT)
        k = _zeilenhoehen([kopf], breiten, pt, True)[0]
        h = _zeilenhoehen(zeilen, breiten, pt)
        plan = {"pt": pt, "breiten": breiten, "kopf_h": k, "hoehen": h, "ganz": ganz}
        if ganz and k + sum(h) <= erste:
            return {**plan, "seiten": [(0, len(zeilen))], "weggelassen": 0}
        if ganz and pt <= 12:
            break
    seiten, start, voll = [], 0, plan["kopf_h"]
    for i, h in enumerate(plan["hoehen"]):
        if i > start and voll + h > (folge if seiten else erste):
            seiten.append((start, i))
            start, voll = i, plan["kopf_h"]
        voll += h
    seiten.append((start, len(zeilen)))
    weg = sum(b - a for a, b in seiten[TABELLE_MAX_FOLIEN:])
    return {**plan, "seiten": seiten[:TABELLE_MAX_FOLIEN], "weggelassen": weg}


def tabelle_einfuegen(slide, kopf, zeilen, plan, seite, x, y):
    """Zeichnet einen Abschnitt als NATIVE, in PowerPoint bearbeitbare Tabelle.

    Farben nur aus dem Theme (Akzent, Hintergrund) – sie folgen dem Branding
    und stimmen auch auf einer fremden Vorlage."""
    from pptx.enum.dml import MSO_THEME_COLOR
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    a, b = plan["seiten"][seite]
    teil = [kopf] + zeilen[a:b]
    hoehen = [plan["kopf_h"]] + plan["hoehen"][a:b]
    breiten = [int(w * EMU_PT) for w in plan["breiten"]]
    rahmen = slide.shapes.add_table(len(teil), len(kopf), int(x), int(y), sum(breiten),
                                    int(sum(hoehen) * EMU_PT))
    rahmen.name = "Tabelle"
    tabelle = rahmen.table
    # Zahlenspalten rechtsbuendig – ueber ALLE Zeilen entschieden, nicht je Folie.
    zahlen = [any(z[i] for z in zeilen) and all(_ZAHLZELLE.match(z[i]) for z in zeilen if z[i])
              for i in range(len(kopf))]
    for i, w in enumerate(breiten):
        tabelle.columns[i].width = w
    for r, zeile in enumerate(teil):
        tabelle.rows[r].height = int(hoehen[r] * EMU_PT)
        for i, inhalt in enumerate(zeile):
            zelle = tabelle.cell(r, i)
            zelle.margin_left = zelle.margin_right = ZELLE_RAND_X
            zelle.margin_top = zelle.margin_bottom = ZELLE_RAND_Y
            zelle.vertical_anchor = MSO_ANCHOR.MIDDLE
            zelle.fill.solid()
            farbe = zelle.fill.fore_color
            farbe.theme_color = MSO_THEME_COLOR.ACCENT_1 if r == 0 else MSO_THEME_COLOR.BACKGROUND_1
            if r and (a + r) % 2 == 0:
                farbe.brightness = -0.05
            for n, stueck in enumerate(str(inhalt).split("\n")):
                p = zelle.text_frame.paragraphs[0] if n == 0 else zelle.text_frame.add_paragraph()
                schreibe(p, stueck)
                if zahlen[i]:
                    p.alignment = PP_ALIGN.RIGHT
                for lauf in p.runs:
                    lauf.font.size = Pt(plan["pt"])
                    # Verweis aufs Theme: ohne ihn nimmt der PDF-Export seine
                    # eigene Vorgabeschrift statt der Hausschrift.
                    lauf.font.name = "+mn-lt"
                    if r == 0:
                        lauf.font.bold = True
                    lauf.font.color.theme_color = (MSO_THEME_COLOR.BACKGROUND_1 if r == 0
                                                   else MSO_THEME_COLOR.TEXT_1)
    return rahmen


# ─────────────────────────────────────────────────────────────────────────
# Bild
# ─────────────────────────────────────────────────────────────────────────
BILD_MAX_BYTES = 40 * 1024 * 1024
BILD_MAX_PIXEL = 60_000_000          # darueber waere schon das Entpacken eine Last
BILD_KANTE = 2560                    # mehr zeigt kein Beamer
BESCHRIFTUNG_PT = 12


def bild_lesen(spec, aufloesen):
    """Liest ein Bild: ``({'daten','b','h','text'}, "")`` oder ``(None, Grund)``.

    ``aufloesen`` ist die Pfad-Freigabe des Skills (``_resolve_existing``): sie
    prueft Eigentuemer und Leserecht des Benutzers. Der Pfad kommt vom MODELL –
    ohne diese Pruefung holte eine Folie jede Datei des Dienstes."""
    from io import BytesIO
    from PIL import Image, ImageOps

    text = ""
    if isinstance(spec, dict):
        text = str(spec.get("beschriftung") or spec.get("caption") or spec.get("text") or "").strip()
        spec = next((spec[k] for k in ("pfad", "path", "datei", "file", "url", "src")
                     if spec.get(k)), "")
    pfad = str(spec or "").strip()
    if not pfad:
        return None, "es wurde kein Pfad genannt"
    if re.match(r"(?i)(?:https?|ftp|file|data):", pfad):
        return None, "Adressen aus dem Netz werden nicht geladen, nur Dateien auf dem Server"
    datei = aufloesen(pfad)
    if datei is None or not datei.is_file():
        return None, "die Datei wurde nicht gefunden"
    try:
        with open(datei, "rb") as f:
            roh = f.read(BILD_MAX_BYTES + 1)
        if len(roh) > BILD_MAX_BYTES:
            return None, "die Datei ist zu groß"
        bild = Image.open(BytesIO(roh))
        if bild.width * bild.height > BILD_MAX_PIXEL:
            return None, "das Bild hat zu viele Bildpunkte"
        gedreht = bild.getexif().get(0x0112, 1) != 1
        # Neu geschrieben wird nur, wo es noetig ist: fremdes Format (WebP),
        # Drehung nur in den Metadaten (PowerPoint beachtet sie nicht), Uebergroesse.
        if (bild.format not in ("PNG", "JPEG", "GIF") or gedreht
                or max(bild.size) > BILD_KANTE):
            jpeg = bild.format == "JPEG"
            bild = ImageOps.exif_transpose(bild)
            bild = bild.convert("RGB" if jpeg else "RGBA")
            bild.thumbnail((BILD_KANTE, BILD_KANTE))
            puffer = BytesIO()
            bild.save(puffer, "JPEG" if jpeg else "PNG", **({"quality": 90} if jpeg else {}))
            roh = puffer.getvalue()
        else:
            bild.load()                              # abgeschnittene Datei faellt hier auf
    except Exception:  # noqa: BLE001
        return None, "die Datei ist kein lesbares Bild (geeignet sind PNG, JPEG, GIF, WebP)"
    return {"daten": BytesIO(roh), "b": bild.width, "h": bild.height, "text": text}, ""


def bild_einfuegen(slide, bild, x, y, b, h, ersatztext="") -> None:
    """Setzt das Bild unverzerrt und mittig in die Flaeche, Beschriftung darunter."""
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    zeile = 0
    if bild["text"]:
        n = zeilenzahl(bild["text"], b / EMU_PT - 14.4, BESCHRIFTUNG_PT)
        zeile = int((n * BESCHRIFTUNG_PT * ZEILENHOEHE + 10) * EMU_PT)
    f = min(b / bild["b"], (h - zeile) / bild["h"])
    bb, bh = int(bild["b"] * f), int(bild["h"] * f)
    oben = int(y + (h - zeile - bh) // 2)
    form = slide.shapes.add_picture(bild["daten"], int(x + (b - bb) // 2), oben, bb, bh)
    form.name = "Bild"
    # Alternativtext: Vorleseprogramme – und der Anonymisierer liest ihn mit.
    form._element.nvPicPr.cNvPr.set("descr", bild["text"] or str(ersatztext or ""))
    if bild["text"]:
        feld = slide.shapes.add_textbox(int(x), oben + bh, int(b), zeile)
        feld.name = "Beschriftung"
        feld.text_frame.word_wrap = True
        p = feld.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        schreibe(p, bild["text"])
        for lauf in p.runs:
            lauf.font.size = Pt(BESCHRIFTUNG_PT)


# ─────────────────────────────────────────────────────────────────────────
# Schrift in Kaesten
# ─────────────────────────────────────────────────────────────────────────
def kastenschrift(schritte, breite_emu, hoehe_emu) -> tuple:
    """Groesste Schrift (Titel, Unterzeile), mit der JEDER Kasten auskommt."""
    b = breite_emu / EMU_PT - 7.2
    h = hoehe_emu / EMU_PT - 4.4
    for gross in (20, 18, 16, 14, 12, 11):
        klein = max(10, gross - 4)
        if all(laengstes_wort(t, gross, True) <= b * RESERVE
               and laengstes_wort(u, klein) <= b * RESERVE
               and zeilenzahl(t, b, gross, True) * gross * ZEILENHOEHE
               + (zeilenzahl(u, b, klein) * klein * ZEILENHOEHE if u else 0) <= h
               for t, u in schritte):
            return gross, klein
    return 11, 9
