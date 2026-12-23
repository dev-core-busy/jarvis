"""Office-Skill – erzeugt und liest Office-Dokumente (Word/Excel/PowerPoint)
und exportiert sie nach PDF.

Ansatz: programmatisch via python-docx / openpyxl / python-pptx (deterministisch,
headless). PDF-Export via LibreOffice (soffice --headless --convert-to pdf).

Dateien landen im Server-Dateisystem unter data/documents/ mit Capability-Name
(<32-Hex>__<Name>.<ext>) und werden via /api/documents/{name} zum Download
ausgeliefert (siehe backend/main.py).
"""

import os
import re
import json
import uuid
import asyncio
import subprocess
from pathlib import Path

from backend.tools.base import BaseTool

# data/documents/ relativ zum Projekt-Root (skills/office/ -> ../../)
DOCS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "documents"

_UML = str.maketrans({
    "ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss",
})


def _safe_base(name: str, default: str = "dokument") -> str:
    """Macht aus einem (ggf. unsicheren) Namen einen ASCII-sicheren Basisnamen."""
    base = os.path.splitext(os.path.basename(name or ""))[0].translate(_UML)
    base = re.sub(r"[^A-Za-z0-9_\- ]+", "", base).strip().replace(" ", "_")
    return base or default


def _new_path(friendly: str, ext: str):
    """Erzeugt einen neuen Capability-Pfad. Gibt (disk_path, fname, download_name) zurueck."""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex  # 32 Hex-Zeichen
    base = _safe_base(friendly)
    fname = f"{token}__{base}.{ext}"
    return DOCS_DIR / fname, fname, f"{base}.{ext}"


def _ok(download_name: str, fname: str, disk_path: Path, extra: str = "") -> str:
    # Eigentuemer beim ERZEUGEN vermerken, nicht erst beim Ausliefern.
    # agent.py::_deliver_docs registriert die Datei ebenfalls, laeuft aber bei
    # Sub-Agenten gar nicht – dort waere die eigene Datei sonst sofort wieder
    # unsichtbar (Eigentuemer-Schranke ist fail-closed) und ein folgendes
    # office_to_pdf/office_read wuerde "Datei nicht gefunden" melden.
    try:
        from backend import documents as _documents, sandbox as _sbx
        _u = _sbx.tool_user()
        if _u:
            _documents.register(fname, _u)
    except Exception:
        pass
    # Markdown-Download-Link, den die Frontends als Download-Chip rendern.
    return (
        f"✅ '{download_name}' wurde erstellt.\n\n"
        f"[📥 {download_name} herunterladen](/api/documents/{fname})"
        + (f"\n\n{extra}" if extra else "")
    )


def _sichtbar(p: Path | None) -> Path | None:
    """Eigentuemer-Schranke fuer data/documents (dieselbe wie am HTTP-Endpunkt).

    Fremde Dateien werden behandelt, als gaebe es sie nicht (None) – die
    Aufrufer melden dann "Datei nicht gefunden". Dass eine Datei existiert, ist
    selbst eine Information; deshalb keine eigene Fehlermeldung.
    """
    if p is None:
        return None
    try:
        from backend import sandbox as _sbx
        rp = p.resolve()
        if rp.parent == _sbx.DOCS_ROOT and not _sbx.may_see_document(rp.name):
            return None
        # VOLLE Freigabe auf den AUFGELOESTEN Pfad (2026-08-24). Die Zeile
        # darueber deckt nur data/documents ab – `office_read`/`office_to_pdf`
        # deklarieren aber KEIN `pfad_parameter` und laufen deshalb an der
        # generischen Pfad-Freigabe im Dispatch vorbei. Damit konnte ein
        # Netzwerk-Benutzer die Arbeitskopie oder Ergebnisdatei eines ANDEREN
        # oeffnen (`/tmp/jarvis-anhaenge/<fremd>/…`), sobald er den Namen
        # kannte – genau die Grenze, die der /tmp-Umbau ziehen sollte und die
        # dessen Doku fuer `office_read` ausdruecklich behauptet.
        #
        # Geprueft wird HIER, weil der Pfad erst hier feststeht: das Modell darf
        # einen blossen Dateinamen nennen, und der wird oben aufgeloest.
        #
        # LEER = keine Einschraenkung – dieselbe Regel wie in
        # `may_see_document`/`may_list_entry`: der ContextVar ist fuer
        # privilegierte Laeufe absichtlich leer, und deren Anhaenge liegen
        # ebenfalls unter ANH_ROOT.
        benutzer = _sbx.tool_user()
        if benutzer:
            erlaubt, _grund = _sbx.authorize_fs("read", str(rp), username=benutzer)
            if not erlaubt:
                return None
    except Exception:  # noqa: BLE001
        # FAIL-CLOSED (Pentest F-07, Abgleich 2026-12-03): bis dahin stand hier
        # `pass` und die Datei galt als sichtbar – scheiterte die Pruefung selbst
        # (Import, aufloesen, Freigabe), oeffneten office_read/office_to_pdf jeden
        # Pfad. Eine Schranke, die bei eigenem Fehler oeffnet, ist keine.
        return None
    return p


def _zum_oeffnen(p: Path) -> Path | None:
    """Freigegebene Datei als Pfad, der sich nicht mehr austauschen laesst.

    Erst aufloesen, dann GENAU DAS pruefen und als festen Pfad geben
    (``sandbox.fester_pfad``): openpyxl, pdfplumber und LibreOffice oeffnen
    einen Namen, und im Arbeitsverzeichnis kann die Shell hinter dem Namen
    einen Verweis einsetzen. Ohne Benutzer (privilegiert) bleibt ``p``.
    """
    try:
        rp = p.resolve()
        if _sichtbar(rp) is None:
            return None
        from backend import sandbox as _sbx
        return _sbx.fester_pfad(rp) if _sbx.tool_user() else p
    except OSError:
        return None                  # inzwischen ein Verweis oder weg


def _resolve_existing(path: str) -> Path | None:
    """Loest einen Eingabepfad zu einer existierenden Datei auf.

    Akzeptiert: reinen Dateinamen in data/documents/, '/api/documents/<name>'
    oder einen beliebigen (absoluten/relativen) Dateisystempfad. Dateien in
    data/documents, die einem ANDEREN Benutzer gehoeren, gelten als nicht
    vorhanden (siehe ``_sichtbar``).
    """
    if not path:
        return None
    path = path.strip()
    if path.startswith("/api/documents/"):
        path = path[len("/api/documents/"):]
    cand = DOCS_DIR / path
    if cand.exists():
        return _zum_oeffnen(cand)
    # Privates /tmp pro Agent-Lauf: was die Shell als /tmp/ergebnis.docx
    # geschrieben hat, liegt auf dem Host im Lauf-Verzeichnis. Ohne diese
    # Uebersetzung meldet office_read/office_to_pdf "Datei nicht gefunden" fuer
    # eine Datei, die der Agent gerade selbst erzeugt hat – und der Widerspruch
    # ist von aussen nicht erklaerbar. Nicht-/tmp-Pfade und blosse Namen bleiben
    # unberuehrt (siehe backend/lauf_tmp.aufloesen).
    try:
        from backend import lauf_tmp as _lt
        path = _lt.aufloesen(path)
    except Exception:  # noqa: BLE001
        pass
    p = Path(path)
    if p.exists():
        return _zum_oeffnen(p)
    # ANZEIGENAME: Auf Platte heisst die Datei '<32-Hex>__<Anzeigename>', der
    # Werkzeug-Erfolgstext nennt aber nur den Anzeigenamen. Das LLM gibt genau
    # den weiter ("office_to_pdf: IT-Projektangebot.docx") und lief bis
    # 2026-07-28 in "Datei nicht gefunden" – die Kette Erstellen→PDF war damit
    # ueber den natuerlichen Weg nicht benutzbar. Daher hier nachschlagen;
    # bei mehreren Treffern der jüngste (= der gerade erzeugte).
    name = Path(path).name
    if name and "/" not in path.strip("/"):
        try:
            treffer = [f for f in DOCS_DIR.glob(f"*__{name}")
                       if f.is_file() and _sichtbar(f) is not None]
            if treffer:
                return max(treffer, key=lambda f: f.stat().st_mtime)
        except Exception:
            pass
    return None


# ─────────────────────────────────────────────────────────────────────────
# Word
# ─────────────────────────────────────────────────────────────────────────
class CreateWordTool(BaseTool):
    @property
    def name(self) -> str:
        return "office_create_word"

    @property
    def description(self) -> str:
        return (
            "Erstellt ein Word-Dokument (.docx). 'content' wird zeilenweise interpretiert: "
            "'# ' = Ueberschrift 1, '## ' = Ueberschrift 2, '### ' = Ueberschrift 3, "
            "'- ' oder '* ' = Aufzaehlung, '1. ' = nummerierte Liste, Leerzeile = neuer Absatz, "
            "sonst normaler Absatz. Das Dokument entsteht auf der HAUSVORLAGE (A4, "
            "Schrift, Farben, Logo und Seitenzahl aus dem Branding) – schicke keine "
            "Formatangaben mit. Gibt eine Download-URL zurueck."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "filename": {"type": "STRING", "description": "Dateiname/Titel des Dokuments (ohne Pfad), z.B. 'Quartalsbericht'."},
                "title": {"type": "STRING", "description": "Optionaler Titel, der als grosse Ueberschrift oben eingefuegt wird."},
                "content": {"type": "STRING", "description": "Inhalt des Dokuments (mit einfacher Markdown-Syntax, siehe Beschreibung)."},
                "template": {"type": "STRING", "description": "Optional: Name einer hinterlegten Word-Vorlage (leer = Hausvorlage). Verfuegbare zeigt office_template_info mit art='word'."},
            },
            "required": ["filename", "content"],
        }

    async def execute(self, filename: str = "", title: str = "", content: str = "",
                      template: str = "", **kwargs) -> str:
        if not filename:
            return "Fehler: 'filename' ist Pflicht."
        try:
            from docx import Document
        except Exception as e:
            return f"Fehler: python-docx nicht verfuegbar ({e})."

        # Hausvorlage wie bei PowerPoint. Faellt sie aus (Rechte, defekte
        # hochgeladene Datei), entsteht das Dokument im Standarddesign – ein
        # Dokument ist besser als eine Fehlermeldung, der Grund steht aber in
        # der Rueckgabe.
        vorlage_hinweis = ""
        try:
            from skills.office import vorlage_word as _vw
            doc = Document(str(_vw.loese_vorlage(template)))
            _vw.inhalt_leeren(doc)
        except Exception as e:  # noqa: BLE001
            doc = Document()
            vorlage_hinweis = f" (Hinweis: Word-Hausvorlage nicht nutzbar – {e})"

        def absatz(text: str, stil: str, ersatz: str = ""):
            """Absatz mit Formatvorlage; fehlt sie (Firmenvorlage ohne
            Aufzaehlungsstil), steht der Text mit Ersatzzeichen da, statt dass
            das ganze Dokument an einem KeyError scheitert.
            VORHER pruefen, nicht ``except KeyError``: python-docx legt den
            Absatz samt Text an und wirft ERST beim Zuweisen des Stils – der
            Text stuende dann doppelt im Dokument."""
            if stil in doc.styles:
                return doc.add_paragraph(text, style=stil)
            return doc.add_paragraph(ersatz + text)

        def ueberschrift(text: str, ebene: int):
            if ("Title" if ebene == 0 else f"Heading {ebene}") in doc.styles:
                return doc.add_heading(text, level=ebene)
            p = doc.add_paragraph()
            p.add_run(text).bold = True
            return p

        if title:
            ueberschrift(title, 0)

        for raw in (content or "").split("\n"):
            line = raw.rstrip()
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("### "):
                ueberschrift(stripped[4:].strip(), 3)
            elif stripped.startswith("## "):
                ueberschrift(stripped[3:].strip(), 2)
            elif stripped.startswith("# "):
                ueberschrift(stripped[2:].strip(), 1)
            elif stripped.startswith("- ") or stripped.startswith("* "):
                absatz(stripped[2:].strip(), "List Bullet", "• ")
            elif re.match(r"^\d+\.\s", stripped):
                m = re.match(r"^(\d+\.)\s", stripped)
                absatz(re.sub(r"^\d+\.\s", "", stripped), "List Number", m.group(1) + " ")
            else:
                doc.add_paragraph(stripped)

        disk, fname, dl = _new_path(filename, "docx")
        try:
            doc.save(str(disk))
        except Exception as e:
            return f"Fehler beim Speichern: {e}"
        return _ok(dl, fname, disk, vorlage_hinweis)


# ─────────────────────────────────────────────────────────────────────────
# Excel
# ─────────────────────────────────────────────────────────────────────────
class CreateExcelTool(BaseTool):
    @property
    def name(self) -> str:
        return "office_create_excel"

    @property
    def description(self) -> str:
        return (
            "Erstellt eine Excel-Tabelle (.xlsx). Entweder 'rows' (2D-Liste von Zellen) "
            "mit optionalen 'headers' und 'sheet_name' fuer EIN Blatt, ODER 'sheets' "
            "(Objekt: Blattname -> {headers:[...], rows:[[...]]}) fuer mehrere Blaetter. "
            "Gibt eine Download-URL zurueck."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "filename": {"type": "STRING", "description": "Dateiname (ohne Pfad), z.B. 'Umsatz'."},
                "sheet_name": {"type": "STRING", "description": "Blattname fuer den Einzelblatt-Modus (Standard 'Tabelle1')."},
                "headers": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Optionale Kopfzeile (Einzelblatt-Modus)."},
                "rows": {"type": "ARRAY", "items": {"type": "ARRAY", "items": {"type": "STRING"}}, "description": "Datenzeilen als 2D-Liste (Einzelblatt-Modus)."},
                "sheets": {"type": "OBJECT", "description": "Mehrblatt-Modus: { 'Blattname': { 'headers': [...], 'rows': [[...]] } }."},
            },
            "required": ["filename"],
        }

    def _write_sheet(self, ws, headers, rows):
        if headers:
            ws.append(list(headers))
            # Kopfzeile fett
            from openpyxl.styles import Font
            for cell in ws[1]:
                cell.font = Font(bold=True)
        for row in (rows or []):
            ws.append(list(row) if isinstance(row, (list, tuple)) else [row])

    async def execute(self, filename: str = "", sheet_name: str = "", headers=None,
                       rows=None, sheets=None, **kwargs) -> str:
        if not filename:
            return "Fehler: 'filename' ist Pflicht."

        # ── LAUTER Fehlschlag statt leerer Datei (Vorfall ECHT 2026-08-19) ──
        # Das Modell rief dieses Werkzeug mit dem Parameter " sheets" auf – mit
        # FUEHRENDEM LEERZEICHEN. Der landete in **kwargs, wurde wortlos
        # verworfen, `sheets`/`rows`/`headers` blieben None, es wurde eine LEERE
        # Mappe gespeichert – und die Antwort lautete "✅ erstellt". Der Benutzer
        # bekam eine 0-Zeilen-Datei als Ergebnis angeboten, und das Modell hatte
        # keine Chance, den Fehler zu bemerken.
        unbekannt = [k for k in kwargs if not k.startswith("_")]
        if unbekannt:
            return ("Fehler: unbekannte Parameter " + ", ".join(repr(k) for k in unbekannt)
                    + ". Achte auf die genaue Schreibweise (auch auf fuehrende "
                      "Leerzeichen im Parameternamen). Erlaubt sind: filename, "
                      "sheet_name, headers, rows, sheets.")

        # `sheets` als JSON-STRING statt als Objekt ist der zweite Weg in
        # dieselbe leere Datei: `isinstance(sheets, dict)` war False, der Code
        # fiel in den Einzelblatt-Zweig, und dort war ebenfalls nichts zu
        # schreiben. Tolerant parsen statt still verwerfen.
        if isinstance(sheets, str) and sheets.strip():
            try:
                sheets = json.loads(sheets)
            except Exception:
                return ("Fehler: 'sheets' kam als Text an und ist kein gueltiges "
                        "JSON. Uebergib ein Objekt "
                        "{\"Blattname\": {\"headers\": [...], \"rows\": [[...]]}}.")
        if isinstance(rows, str) and rows.strip():
            try:
                rows = json.loads(rows)
            except Exception:
                return ("Fehler: 'rows' kam als Text an und ist kein gueltiges "
                        "JSON. Uebergib eine 2D-Liste [[...], [...]].")

        if sheets is not None and not isinstance(sheets, dict):
            return (f"Fehler: 'sheets' muss ein Objekt sein "
                    f"(Blattname -> {{headers, rows}}), war aber "
                    f"{type(sheets).__name__}.")
        if rows is not None and not isinstance(rows, (list, tuple)):
            return (f"Fehler: 'rows' muss eine 2D-Liste sein, war aber "
                    f"{type(rows).__name__}.")

        # Nichts zu schreiben = Fehler. Eine leere Tabelle ist niemals das,
        # was jemand bestellt hat.
        hat_inhalt = bool(
            (isinstance(sheets, dict) and any(
                (v or {}).get("headers") or (v or {}).get("rows")
                for v in sheets.values() if isinstance(v, dict)))
            or headers or rows
        )
        if not hat_inhalt:
            return ("Fehler: es wurden keine Daten uebergeben – es wurde KEINE "
                    "Datei erzeugt. Gib entweder 'rows' (mit optionalem "
                    "'headers') fuer ein Blatt an oder 'sheets' fuer mehrere.")

        try:
            from openpyxl import Workbook
        except Exception as e:
            return f"Fehler: openpyxl nicht verfuegbar ({e})."

        wb = Workbook()
        if sheets and isinstance(sheets, dict):
            first = True
            for sname, sdef in sheets.items():
                sdef = sdef or {}
                ws = wb.active if first else wb.create_sheet()
                ws.title = str(sname)[:31] or "Tabelle"
                self._write_sheet(ws, sdef.get("headers"), sdef.get("rows"))
                first = False
        else:
            ws = wb.active
            ws.title = (sheet_name or "Tabelle1")[:31]
            self._write_sheet(ws, headers, rows)

        disk, fname, dl = _new_path(filename, "xlsx")
        try:
            wb.save(str(disk))
        except Exception as e:
            return f"Fehler beim Speichern: {e}"
        return _ok(dl, fname, disk)


# ─────────────────────────────────────────────────────────────────────────
# PowerPoint
# ─────────────────────────────────────────────────────────────────────────
# Layout-Ansprache ueber NAMEN, nicht ueber den Index. Grund: `slide_layouts[1]`
# ist nur im Standardtemplate von python-pptx „Titel und Inhalt"; in einer
# echten Firmenvorlage zeigt derselbe Index irgendwohin (oft auf ein
# Bild-Layout). Die Alias-Listen enthalten deutsche UND englische Namen, damit
# sowohl die selbst erzeugte Vorlage als auch eine mitgebrachte .potx passt.
_LAYOUT_ALIAS = {
    "titel":     ["Titelfolie", "Title Slide", "Titeldia"],
    "inhalt":    ["Titel und Inhalt", "Title and Content", "Titel und Inhaltsverzeichnis"],
    "abschnitt": ["Abschnitt", "Section Header", "Abschnittsüberschrift"],
    "zwei":      ["Zwei Inhalte", "Two Content", "Vergleich", "Comparison"],
    "vergleich": ["Vergleich", "Comparison"],
    "nurtitel":  ["Nur Titel", "Title Only"],
    "leer":      ["Leer", "Blank"],
    "bild":      ["Bild mit Beschriftung", "Picture with Caption"],
}
# Rueckfall-Indizes, falls die Vorlage keinen passenden Namen hat. Bewusst
# konservativ: 0 = erstes (fast immer die Titelfolie), 1 = zweites.
_LAYOUT_FALLBACK = {"titel": 0, "inhalt": 1, "abschnitt": 2, "zwei": 3,
                    "vergleich": 4, "nurtitel": 5, "leer": 6, "bild": 8}
# Andere Schreibweisen der Kurznamen. Was auch hier fehlt, wird GEMELDET –
# bis 2026-12-23 wurde daraus still eine gewoehnliche Inhaltsfolie.
_LAYOUT_KURZ = {
    "title": "titel", "titelfolie": "titel", "content": "inhalt", "standard": "inhalt",
    "titel und inhalt": "inhalt", "section": "abschnitt", "kapitel": "abschnitt",
    "two": "zwei", "zwei inhalte": "zwei", "zweispaltig": "zwei", "two_content": "zwei",
    "comparison": "vergleich", "title_only": "nurtitel", "nur titel": "nurtitel",
    "blank": "leer", "image": "inhalt", "bild": "inhalt", "tabelle": "inhalt",
    "table": "inhalt", "chart": "inhalt", "diagramm": "inhalt", "schaubild": "inhalt",
}


def _layout(prs, art: str):
    """Sucht ein Layout nach Namen (Alias-Liste), sonst per Rueckfall-Index.

    Der Vergleich ist gegen Gross-/Kleinschreibung und Zusaetze tolerant
    ('Titel und Inhalt (intern)' passt auf 'Titel und Inhalt'), weil
    Firmenvorlagen ihre Layouts gern durchnummerieren oder ergaenzen."""
    layouts = list(prs.slide_layouts)
    if not layouts:
        return None
    namen = [(l, (l.name or "").strip().lower()) for l in layouts]
    for wunsch in _LAYOUT_ALIAS.get(art, []):
        w = wunsch.lower()
        for l, n in namen:
            if n == w:
                return l
    for wunsch in _LAYOUT_ALIAS.get(art, []):
        w = wunsch.lower()
        for l, n in namen:
            if w in n:
                return l
    idx = _LAYOUT_FALLBACK.get(art, 1)
    return layouts[idx] if idx < len(layouts) else layouts[-1]


def _titel_setzen(slide, text: str) -> bool:
    """Schreibt den Folientitel in den Titel-Platzhalter (falls vorhanden)."""
    try:
        if slide.shapes.title is not None:
            from skills.office import folien as _f
            slide.shapes.title.text = _f.ohne_marken(text)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _text_platzhalter(slide):
    """Alle Platzhalter, die Inhalt aufnehmen koennen – ohne den Titel.

    Ausgewaehlt wird ueber den Platzhalter-TYP, nicht ueber `placeholders[1]`:
    der Index 1 ist im Standardtemplate der Textkoerper, in einer Firmenvorlage
    aber oft die Fusszeile oder eine Bildbox. Ein Datum-, Fusszeilen- oder
    Foliennummern-Platzhalter darf niemals mit Inhalt befuellt werden."""
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    erlaubt = {PH.BODY, PH.OBJECT, PH.SUBTITLE, PH.VERTICAL_BODY,
               PH.VERTICAL_OBJECT, PH.TABLE, PH.CHART}
    raus = []
    for ph in slide.placeholders:
        try:
            typ = ph.placeholder_format.type
        except Exception:  # noqa: BLE001
            continue
        if typ in (PH.TITLE, PH.CENTER_TITLE, PH.VERTICAL_TITLE):
            continue
        if typ in erlaubt and ph.has_text_frame:
            raus.append(ph)
    return raus


def _fuelle(platzhalter, bullets=None, text: str = "") -> bool:
    """Befuellt einen Platzhalter mit Aufzaehlung oder Freitext.

    Es wird NUR Text gesetzt – keine Schriftgroesse, keine Farbe, kein
    Zeilenabstand. Das ist der ganze Sinn des Vorlagen-Wegs: diese Werte kommen
    aus dem Layout, und wer sie hier ueberschreibt, erzeugt eine Datei, die
    nach dem Wechsel des Designs falsch aussieht.

    Ebenen: ein Eintrag '> b' oder ein Tupel ('b', 1) wird als Unterpunkt
    gesetzt (paragraph.level)."""
    from skills.office import folien as _f
    liste = _f.eintraege(bullets, text)
    if not liste:
        return False
    tf = platzhalter.text_frame
    for i, (inhalt, ebene) in enumerate(liste):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        _f.schreibe(p, inhalt)
        if ebene:
            p.level = ebene
    return True


def _leere_platzhalter_entfernen(slide) -> None:
    """Entfernt Platzhalter, die leer geblieben sind.

    Ohne das zeigt PowerPoint auf der Folie den Hinweis „Klicken Sie, um Text
    hinzuzufuegen" und der PDF-Export einen leeren Rahmen – beides sieht nach
    unfertiger Arbeit aus. Titel-Platzhalter mit Text bleiben natuerlich."""
    for ph in list(slide.placeholders):
        try:
            if ph.has_text_frame and not ph.text_frame.text.strip():
                ph._element.getparent().remove(ph._element)
        except Exception:  # noqa: BLE001
            continue


# Obergrenze fuer die Folienzahl. KEINE willkuerliche Zahl: ein Foliensatz, den
# ein Mensch noch vortraegt, liegt darunter – und wer mehr braucht, will in
# Wahrheit eine Tabelle. Der Deckel ist die zweite Sicherung hinter
# `_slides_normalisieren`; er wird NIE still angewandt, sondern im Ergebnis
# genannt (sonst haelt der Aufrufer die gekuerzte Datei fuer vollstaendig).
MAX_FOLIEN = 60


def _slides_normalisieren(slides):
    """Bringt das 'slides'-Argument in eine Liste von Folien-Objekten.

    WARUM DAS NOETIG IST – der Vorfall vom 2026-08-10: ein Modell schickte den
    Foliensatz als TEXT (`"[{'title': …}, …]"`, Python-Schreibweise mit
    einfachen Anfuehrungszeichen, also nicht einmal gueltiges JSON). Die
    Schleife lief mit `for sl in slides` ueber die **Zeichen** dieses Strings,
    und weil ein String-Element toleranterweise als `{"title": …}` galt, entstand
    aus JEDEM Zeichen eine Folie: **2586 Folien**, 2 MB, unbrauchbar. Die
    Toleranz sass also auf der falschen Ebene – sie fing das Element ab, nicht
    den Container.

    Ueber einen String zu iterieren ist in Python immer erlaubt und nie
    gemeint. Deshalb wird hier zuerst der Container geprueft:
      * String  -> als JSON und als Python-Literal parsen (``ast.literal_eval``
        ist sicher, es fuehrt keinen Code aus). Scheitert beides, gibt es einen
        **Fehler mit Auszug** – niemals eine Folie je Zeichen.
      * dict    -> eine einzelne Folie.
      * Liste   -> Elemente einzeln normalisieren.

    Rueckgabe: ``(folien, fehler)``; ist ``fehler`` gesetzt, darf nichts
    erzeugt werden."""
    import ast
    import json

    def als_liste(wert, tiefe=0):
        if isinstance(wert, str):
            text = wert.strip()
            if not text:
                return None
            if tiefe > 1:
                return None          # kein endloses Aufdroeseln verschachtelter Texte
            for parser in (json.loads, ast.literal_eval):
                try:
                    return als_liste(parser(text), tiefe + 1)
                except Exception:  # noqa: BLE001
                    continue
            from skills.office import folien as _f
            gerichtet = _f.klammern_richten(text)
            if gerichtet:
                try:
                    return als_liste(json.loads(gerichtet), tiefe + 1)
                except Exception:  # noqa: BLE001
                    pass
            return None
        if isinstance(wert, dict):
            return [wert]
        if isinstance(wert, (list, tuple)):
            return list(wert)
        return None

    if slides is None:
        return [], "Fehler: 'slides' fehlt."

    roh = als_liste(slides)
    if roh is None:
        auszug = str(slides)[:120].replace("\n", " ")
        return [], (
            "Fehler: 'slides' konnte nicht gelesen werden. Erwartet wird eine LISTE "
            "von Folien-Objekten, z.B. [{\"title\": \"…\", \"bullets\": [\"…\"]}] – "
            "kein Text, der eine Liste beschreibt. "
            f"Empfangen wurde {type(slides).__name__}: {auszug}…"
        )

    folien = []
    verworfen = 0
    for element in roh:
        if isinstance(element, str):
            text = element.strip()
            # Ein Element kann seinerseits ein Objekt als Text sein.
            innen = als_liste(text)
            if innen and all(isinstance(e, dict) for e in innen):
                folien.extend(innen)
                continue
            if not text:
                continue
            # Kurz und einzeilig ist eine Ueberschrift, alles andere Fliesstext.
            folien.append({"title": text} if len(text) <= 80 and "\n" not in text
                          else {"content": text})
        elif isinstance(element, dict):
            folien.append(element)
        else:
            verworfen += 1

    if not folien:
        return [], "Fehler: 'slides' enthaelt keine verwertbare Folie."
    return folien, None


_SHELL_SUBST = re.compile(r"\$\(\s*date[^)]*\)")


def _text_bereinigen(text: str) -> str:
    """Ersetzt eine unaufgeloeste Shell-Substitution durch das heutige Datum.

    Im selben Vorfall stand auf der Titelfolie woertlich
    ``Stand: $(date +%d.%m.%Y)`` – das Modell hatte damit gerechnet, dass eine
    Shell den Ausdruck aufloest. Hier laeuft keine Shell. Ein sichtbarer
    Platzhalter auf der ersten Folie ist der peinlichste Fehler in einer
    Praesentation, und das Datum ist die einzige Absicht, die dahinterstecken
    kann – deshalb wird genau dieser Fall (und nur er) eingesetzt."""
    if not text or "$(" not in text:
        return text
    from datetime import date
    return _SHELL_SUBST.sub(date.today().strftime("%d.%m.%Y"), text)


# Diagrammtypen, deutsch UND englisch. Bewusst eine kleine Auswahl: es sind
# genau die vier, die auf einer Folie funktionieren. Ein Streudiagramm mit 500
# Punkten gehoert nicht in eine Praesentation.
_CHART_TYPEN = {
    "saeulen": "COLUMN_CLUSTERED", "säulen": "COLUMN_CLUSTERED",
    "spalten": "COLUMN_CLUSTERED", "column": "COLUMN_CLUSTERED",
    "bar": "COLUMN_CLUSTERED",          # gaengige Verwechslung: 'bar' meint meist Saeulen
    "balken": "BAR_CLUSTERED", "barh": "BAR_CLUSTERED",
    "linie": "LINE_MARKERS", "line": "LINE_MARKERS", "verlauf": "LINE_MARKERS",
    "kreis": "PIE", "pie": "PIE", "torte": "PIE", "doughnut": "DOUGHNUT",
    "ring": "DOUGHNUT",
}


def _zahl(wert):
    """Wandelt einen Wert in eine Zahl – auch '1.216' und '76 %'.

    Das Modell liefert Zahlen regelmaessig als formatierten Text. `float()`
    macht aus '1.216' die Zahl 1.216 statt 1216 – ein stiller Faktor 1000
    (dieselbe Falle wie in backend/tools/chart.py::parse_number)."""
    if isinstance(wert, (int, float)):
        return float(wert)
    s = str(wert or "").strip().replace("%", "").replace("€", "").replace(" ", " ")
    s = s.replace(" ", "")
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    # Bei gemischten Trennzeichen ist das RECHTESTE das Dezimaltrennzeichen.
    if "," in s and "." in s:
        s = (s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".")
             else s.replace(",", ""))
    elif "," in s:
        s = s.replace(",", ".")
    elif s.count(".") == 1 and len(s.split(".")[1]) == 3:
        s = s.replace(".", "")          # '1.216' = Tausenderpunkt
    try:
        z = float(s)
    except ValueError:
        return None
    return -z if neg else z


def _diagramm_einfuegen(slide, prs, spec, neben_text: bool = False, flaeche=None) -> bool:
    """Legt ein NATIVES PowerPoint-Diagramm auf die Folie.

    Nativ und nicht als Bild: das Diagramm bleibt in PowerPoint anklickbar und
    bearbeitbar, sein Datenblatt liegt in der Datei, und die Reihenfarben kommen
    aus dem THEME – also automatisch aus dem Hausdesign. Ein eingebettetes PNG
    waere beim Zoomen unscharf und truege seine Farben fest eingebrannt.

    ``spec``: {'typ': 'saeulen|balken|linie|kreis', 'kategorien': [...],
    'werte': [...]} – oder mehrere Reihen ueber 'reihen':
    [{'name': …, 'werte': [...]}, …]. Fehlt etwas Wesentliches, passiert
    NICHTS und die Folie bleibt wie sie ist: eine halbe Grafik ist schlechter
    als keine."""
    try:
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
        from skills.office import vorlage as _v
    except Exception:  # noqa: BLE001
        return False

    spec = _als_dict(spec)
    if not spec:
        return False
    kategorien = spec.get("kategorien") or spec.get("categories") or spec.get("labels")
    if not isinstance(kategorien, (list, tuple)) or not kategorien:
        return False
    kategorien = [str(k) for k in kategorien]

    reihen = []
    roh_reihen = spec.get("reihen") or spec.get("series")
    if isinstance(roh_reihen, (list, tuple)) and roh_reihen:
        for r in roh_reihen:
            if isinstance(r, dict):
                werte = r.get("werte") or r.get("values") or r.get("data")
                reihen.append((str(r.get("name") or r.get("titel") or "Reihe"), werte))
    else:
        werte = spec.get("werte") or spec.get("values") or spec.get("data")
        reihen.append((str(spec.get("name") or spec.get("titel") or spec.get("title") or "Wert"), werte))

    daten = CategoryChartData()
    daten.categories = kategorien
    gueltig = 0
    bruch = False
    for name, werte in reihen:
        if not isinstance(werte, (list, tuple)):
            continue
        # [[120], [135]] und [[120, 135]] meinen dieselbe Reihe wie [120, 135].
        if werte and all(isinstance(w, (list, tuple)) for w in werte) and (
                len(werte) == 1 or all(len(w) == 1 for w in werte)):
            werte = [w for teil in werte for w in teil]
        zahlen = [_zahl(w) for w in werte]
        # Auf die Kategorienzahl bringen: fehlende Werte als Luecke (None),
        # ueberzaehlige abschneiden. Sonst lehnt python-pptx die Reihe ab und
        # es entstuende gar kein Diagramm.
        zahlen = (zahlen + [None] * len(kategorien))[:len(kategorien)]
        if all(z is None for z in zahlen):
            continue
        bruch = bruch or any(z is not None and z != int(z) for z in zahlen)
        daten.add_series(name, zahlen)
        gueltig += 1
    if not gueltig:
        return False

    typ_name = _CHART_TYPEN.get(str(spec.get("typ") or spec.get("type") or "").strip().lower(),
                                "COLUMN_CLUSTERED")
    try:
        typ = getattr(XL_CHART_TYPE, typ_name)
    except Exception:  # noqa: BLE001
        typ = XL_CHART_TYPE.COLUMN_CLUSTERED

    # Platz: der Inhaltsbereich des Satzspiegels. Steht daneben Text, nimmt das
    # Diagramm die rechte Haelfte – sonst die volle Breite.
    links, oben = _v.RAND_LINKS, _v.INHALT_Y
    breite, hoehe = _v.INHALT_B, _v.INHALT_H
    if neben_text:
        spalte = (_v.INHALT_B - _v.SPALTEN_LUFT) // 2
        links = _v.RAND_LINKS + spalte + _v.SPALTEN_LUFT
        breite = spalte
    if flaeche:                          # Inhaltsflaeche der TATSAECHLICHEN Vorlage
        links, oben, breite, hoehe = flaeche
    try:
        rahmen = slide.shapes.add_chart(typ, links, oben, breite, hoehe, daten)
    except Exception:  # noqa: BLE001
        return False

    try:
        diagramm = rahmen.chart
        # Legende nur, wenn es mehr als eine Reihe gibt – bei einer einzigen
        # wiederholt sie nur den Folientitel und kostet Flaeche.
        diagramm.has_legend = gueltig > 1 or typ_name in ("PIE", "DOUGHNUT")
        if diagramm.has_legend:
            diagramm.legend.position = XL_LEGEND_POSITION.BOTTOM
            diagramm.legend.include_in_layout = False
        titel = spec.get("titel") or spec.get("title")
        diagramm.has_title = bool(titel)
        if titel:
            diagramm.chart_title.text_frame.text = str(titel)
        # Werte anschreiben, solange es lesbar bleibt. Bei einem Kreisdiagramm
        # ist der Prozentwert die eigentliche Aussage.
        punkte = len(kategorien) * max(gueltig, 1)
        if typ_name in ("PIE", "DOUGHNUT") and len(kategorien) <= 8:
            plot = diagramm.plots[0]
            plot.has_data_labels = True
            plot.data_labels.show_percentage = True
            plot.data_labels.show_value = False
        elif punkte <= 24:
            plot = diagramm.plots[0]
            plot.has_data_labels = True
            # OOXML-Zahlenformate sind IMMER US-notiert: Komma = Tausender,
            # Punkt = Dezimaltrenner. PowerPoint lokalisiert die Anzeige selbst.
            # Das deutsche Muster '#.##0' bedeutet dort drei Nachkommastellen –
            # aus 923 wurde im PDF-Test '923,000'.
            # Nachkommastellen bleiben stehen: '#,##0' machte aus 1,5 eine 2.
            plot.data_labels.number_format = "#,##0.0#" if bruch else "#,##0"
            plot.data_labels.number_format_is_linked = False
            # Steht der Wert an der Saeule, streichen Gitterlinien ihn nur durch.
            diagramm.value_axis.has_major_gridlines = False
    except Exception:  # noqa: BLE001
        pass       # ein Diagramm ohne Feinschliff ist besser als keines
    return True


# Hoechstzahl der Kaesten in einem Ablauf-Schaubild. Darueber wird gekappt UND
# das im Ergebnis gesagt – ein stiller Schnitt waere Datenverlust.
SCHAUBILD_MAX = 8
# Ab so vielen Schritten wird von selbst auf die senkrechte Anordnung
# umgeschaltet: quer bleiben sonst rund 4 cm je Kasten, und ein Prozessschritt
# heisst selten nur "Pruefung".
SCHAUBILD_QUER_MAX = 5


def _als_dict(spec):
    """Nimmt ein dict – oder den Text, den ein Modell stattdessen schickt.

    Dieselbe Lehre wie bei _slides_normalisieren (Vorfall 2026-08-10): ein
    Argument, das als Zeichenkette ankommt, darf nicht stillschweigend als
    "nichts" gelten. `ast.literal_eval` fuehrt keinen Code aus."""
    import ast
    import json
    if isinstance(spec, dict):
        return spec
    if isinstance(spec, str) and spec.strip():
        for parser in (json.loads, ast.literal_eval):
            try:
                wert = parser(spec.strip())
            except Exception:  # noqa: BLE001
                continue
            if isinstance(wert, dict):
                return wert
    return None


def _schritte_lesen(spec: dict):
    """Bringt die Schritte auf [(Titel, Unterzeile), …].

    Zwei Schreibweisen sind erlaubt, weil beide naheliegen: schlichte Texte
    (["Ausloeser", "Pruefung"]) und Objekte mit Unterzeile
    ([{"titel": "Pruefung", "text": "Regelwerk"}, …])."""
    roh = (spec.get("schritte") or spec.get("steps") or spec.get("kaesten")
           or spec.get("boxes") or spec.get("elemente"))
    if isinstance(roh, str):
        roh = _als_dict(roh) or [t.strip() for t in re.split(r"→|->|\n|;|\|", roh)]
    if not isinstance(roh, (list, tuple)):
        return []
    schritte = []
    for e in roh:
        if isinstance(e, dict):
            titel = e.get("titel") or e.get("title") or e.get("name") or e.get("text") or ""
            unter = e.get("text") or e.get("beschreibung") or e.get("description") or ""
            if unter == titel:
                unter = ""
        else:
            titel, unter = str(e or ""), ""
        titel = _text_bereinigen(str(titel)).strip()
        unter = _text_bereinigen(str(unter)).strip()
        if titel or unter:
            schritte.append((titel or unter, unter if titel else ""))
    return schritte


def _kasten(slide, form, x, y, b, h, akzent=True, hell: float = 0.0):
    """Eine Form im Hausdesign: Theme-Farbe, keine Kontur, kein Schatten.

    THEME-FARBE UND KEIN FESTER RGB-WERT – das ist der Kern: eine feste Farbe
    saehe auf einer anderen Vorlage (oder nach einem Branding-Wechsel) falsch
    aus, waehrend `MSO_THEME_COLOR.ACCENT_1` dem Hausdesign folgt. Genau daran
    war der python-pptx-Weg vom 2026-09-01 gescheitert."""
    from pptx.enum.dml import MSO_THEME_COLOR
    shape = slide.shapes.add_shape(form, int(x), int(y), int(b), int(h))
    try:
        shape.fill.solid()
        shape.fill.fore_color.theme_color = (MSO_THEME_COLOR.ACCENT_1 if akzent
                                             else MSO_THEME_COLOR.ACCENT_5)
        if hell:
            shape.fill.fore_color.brightness = hell
        shape.line.fill.background()
        # Formen erben den Schatten des Themes; auf einer Ablaufkette wirkt das
        # unruhig und in einem PDF-Export oft schmutzig.
        shape.shadow.inherit = False
        # DAS LEERE <a:effectLst/> ALLEIN GENUEGT NICHT – gemessen am PDF:
        # add_shape() legt zusaetzlich einen <p:style>-Block mit effectRef an,
        # und LibreOffice zeichnet den Schatten daraus weiter. PowerPoint haelt
        # sich an das effectLst, der Server-Export nicht – also muss auch der
        # Verweis auf 0 (= kein Effekt).
        for ref in shape._element.findall(
                ".//{http://schemas.openxmlformats.org/presentationml/2006/main}style"
                "/{http://schemas.openxmlformats.org/drawingml/2006/main}effectRef"):
            ref.set("idx", "0")
    except Exception:  # noqa: BLE001
        pass
    return shape


def _kasten_text(shape, titel: str, unter: str, gross: int, klein: int) -> None:
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.enum.dml import MSO_THEME_COLOR
    from pptx.util import Pt
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = 45720      # 0,05 Zoll – der Standard von
    tf.margin_top = tf.margin_bottom = 27432      # 0,1 Zoll frisst schmale Kaesten
    absaetze = [(titel, gross, True)] + ([(unter, klein, False)] if unter else [])
    for i, (text, groesse, fett) in enumerate(absaetze):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        lauf = p.add_run()
        lauf.text = text
        lauf.font.size = Pt(groesse)
        lauf.font.bold = fett
        # BACKGROUND_1 statt eines festen Weiss: auf dem Akzent ist das die
        # Farbe, die die Vorlage selbst als Gegenfarbe fuehrt.
        lauf.font.color.theme_color = MSO_THEME_COLOR.BACKGROUND_1


def _schaubild_einfuegen(slide, prs, spec, neben_text: bool = False, flaeche=None) -> str:
    """Zeichnet eine Ablaufkette aus Kaesten und Verbindungspfeilen.

    WARUM ES DAS GIBT (Vorfall 2026-09-01): fuer "ein Schaubild mit Kaesten und
    Verbindungspfeilen" gab es im Werkzeug nichts – der Prompt schickte das
    Modell deshalb zu python-pptx via shell_execute, und dort entstand ein Deck
    im Standarddesign. Der Ausweichweg ist inzwischen auf die Hausvorlage
    festgelegt; DIESE Funktion macht ihn fuer den haeufigsten Fall ueberfluessig:
    die Kette laeuft im Backend, mit Theme-Farben und im Satzspiegel.

    ``spec``: {'typ': 'ablauf', 'schritte': ['Ausloeser', 'Pruefung', …],
    'richtung': 'quer'|'hoch'}. Fehlt etwas Wesentliches, passiert NICHTS –
    eine halbe Grafik ist schlechter als keine (wie beim Diagramm).

    Rueckgabe: ein Hinweis fuer den Aufrufer ("" = nichts zu melden)."""
    try:
        from pptx.enum.shapes import MSO_SHAPE
        from skills.office import folien as _f, vorlage as _v
    except Exception:  # noqa: BLE001
        return ""

    roh = spec
    spec = _als_dict(roh)
    if spec is None:                     # nur die Schritte, ohne Huelle
        spec = {"schritte": roh}
    schritte = _schritte_lesen(spec)
    if not schritte:
        return ("Das Schaubild wurde NICHT gezeichnet – es enthielt keine "
                "lesbaren Schritte. Erwartet wird {'schritte': ['Auslöser', 'Prüfung', …]}.")
    hinweis = ""
    if len(schritte) > SCHAUBILD_MAX:
        hinweis = (f"Das Schaubild zeigt nur die ersten {SCHAUBILD_MAX} von "
                   f"{len(schritte)} Schritten – mehr wird auf einer Folie unlesbar. "
                   f"Teile den Ablauf auf zwei Folien auf.")
        schritte = schritte[:SCHAUBILD_MAX]

    n = len(schritte)
    richtung = str(spec.get("richtung") or spec.get("direction") or "").strip().lower()
    if richtung not in ("quer", "hoch", "horizontal", "vertikal"):
        richtung = "quer" if n <= SCHAUBILD_QUER_MAX else "hoch"
    quer = richtung in ("quer", "horizontal")
    # Steht daneben Text, bleibt nur eine halbe Spalte – quer waere jeder
    # Kasten dann rund zwei Zentimeter breit.
    if neben_text:
        quer = False

    links, oben = _v.RAND_LINKS, _v.INHALT_Y
    breite, hoehe = _v.INHALT_B, _v.INHALT_H
    if neben_text:
        spalte = (_v.INHALT_B - _v.SPALTEN_LUFT) // 2
        links = _v.RAND_LINKS + spalte + _v.SPALTEN_LUFT
        breite = spalte
    if flaeche:                          # Inhaltsflaeche der TATSAECHLICHEN Vorlage
        links, oben, breite, hoehe = flaeche

    formen = []
    if quer:
        luft = min(457200, int(breite * 0.06))
        kasten_b = (breite - (n - 1) * luft) // n
        kasten_h = min(hoehe, 1500000)
        y = oben + (hoehe - kasten_h) // 2
        gross, klein = _f.kastenschrift(schritte, kasten_b, kasten_h)
        for i, (titel, unter) in enumerate(schritte):
            x = links + i * (kasten_b + luft)
            k = _kasten(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, kasten_b, kasten_h)
            _kasten_text(k, titel, unter, gross, klein)
            formen.append(k)
            if i < n - 1:
                dicke = min(int(kasten_h * 0.34), 400000)
                _kasten(slide, MSO_SHAPE.RIGHT_ARROW, x + kasten_b,
                        y + (kasten_h - dicke) // 2, luft, dicke, hell=0.45)
    else:
        luft = min(228600, int(hoehe * 0.06))
        kasten_h = (hoehe - (n - 1) * luft) // n
        # Die Breite folgt der Hoehe: sechs Kaesten ueber 60 % der Folienbreite
        # ergeben Balken von 14:1 – am gerenderten PDF gesehen. Der Deckel ueber
        # das Seitenverhaeltnis haelt sie kompakt, die Untergrenze verhindert
        # umgekehrt schmale Saeulen bei vielen Schritten.
        kasten_b = (breite if neben_text
                    else min(int(breite * 0.6),
                             max(int(kasten_h * 5), int(breite * 0.3))))
        x = links + (breite - kasten_b) // 2
        gross, klein = _f.kastenschrift(schritte, kasten_b, kasten_h)
        for i, (titel, unter) in enumerate(schritte):
            y = oben + i * (kasten_h + luft)
            k = _kasten(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, kasten_b, kasten_h)
            _kasten_text(k, titel, unter, gross, klein)
            formen.append(k)
            if i < n - 1:
                dicke = min(int(kasten_b * 0.12), 400000)
                _kasten(slide, MSO_SHAPE.DOWN_ARROW, x + (kasten_b - dicke) // 2,
                        y + kasten_h, dicke, luft, hell=0.45)
    return hinweis


def _logo_auf_titelfolie(slide, prs) -> None:
    """Setzt das Branding-Logo oben rechts auf die Titelfolie.

    Position und Hoehe stammen aus der Firmenvorlage (dort sitzt das Logo im
    Master, also auf jeder Folie). Hier steht es nur auf der TITELFOLIE, weil
    ``MasterShapes`` in python-pptx keine Bilder aufnehmen kann – die
    Medien-Beziehung haengt an der Folie, nicht am Master.

    Die rechte Kante liegt auf dem Satzspiegel, damit Logo und Textblock
    dieselbe Fluchtlinie haben; die Breite ergibt sich aus dem
    Seitenverhaeltnis der Datei (ein festes Mass wuerde ein quadratisches Logo
    verzerren)."""
    try:
        from skills.office.vorlage import _logo_pfad, LOGO_Y, LOGO_H, LOGO_RECHTS
        logo = _logo_pfad()
        if not logo:
            return
        bild = slide.shapes.add_picture(str(logo), 0, LOGO_Y, height=LOGO_H)
        bild.left = max(0, LOGO_RECHTS - bild.width)
        bild.name = "Logo"
    except Exception:  # noqa: BLE001
        pass       # ein fehlendes/kaputtes Logo darf die Praesentation nicht kosten


# Felder eines Folien-Objekts, je mit den Schreibweisen, die Modelle raten. Ein
# Feld, das hier fehlt, wird im Ergebnis GENANNT (Fallstricke: ein stiller
# Fehlschlag mit Erfolgsmeldung ist der teuerste Fehler).
_FOLIEN_FELDER = {
    "title": ("title", "titel", "ueberschrift", "überschrift"),
    "bullets": ("bullets", "punkte", "aufzaehlung", "aufzählung"),
    # 'subtitle' je Folie: die Beschreibung nennt es im selben Absatz wie die
    # Folien-Felder, bei 'layout: titel' ist es sogar die naheliegende Schreibweise.
    "content": ("content", "text", "inhalt", "subtitle", "untertitel"),
    "chart": ("chart", "diagramm"),
    "schaubild": ("schaubild", "shapes", "ablauf", "flow", "prozess"),
    "tabelle": ("tabelle", "table"),
    "bild": ("bild", "image", "picture", "foto"),
    "links": ("links", "left"),
    "rechts": ("rechts", "right"),
    "spalten": ("spalten", "columns"),
    "notes": ("notes", "notizen"),
    "layout": ("layout",),
}
_FELD_ZU = {alias: feld for feld, namen in _FOLIEN_FELDER.items() for alias in namen}
_GRAFIKEN = ("chart", "schaubild", "tabelle", "bild")


def _folie_lesen(sl: dict) -> tuple:
    """``(Felder, unbekannte Feldnamen)`` – leere Werte zaehlen nicht."""
    felder, unbekannt = {}, []
    # Tabelle ohne Huelle: 'zeilen' stehen direkt an der Folie.
    if any(sl.get(k) for k in ("zeilen", "rows")) and not (sl.get("tabelle") or sl.get("table")):
        lose = ("spalten", "columns", "headers", "kopf", "zeilen", "rows")
        sl = {**{k: w for k, w in sl.items() if k not in lose},
              "tabelle": {k: sl[k] for k in lose if sl.get(k)}}
    for name, wert in sl.items():
        if wert is None or wert == "" or wert == [] or wert == {}:
            continue
        feld = _FELD_ZU.get(str(name).strip().lower())
        if feld is None:
            unbekannt.append(str(name))
        elif feld == "content" and felder.get("content"):
            # 'subtitle' UND 'content': beides behalten, statt eines zu verlieren.
            felder["content"] = [felder["content"], wert]
        else:
            felder.setdefault(feld, wert)
    if isinstance(felder.get("content"), list):
        felder["content"] = _flach(felder["content"])
    return felder, unbekannt


def _flach(werte) -> list:
    raus = []
    for w in werte:
        raus += _flach(w) if isinstance(w, (list, tuple)) else [w]
    return raus


def _spaltenteil(wert) -> tuple:
    """Eine Seite des Vergleichs: ``(Ueberschrift, Eintraege)``."""
    from skills.office import folien as _f
    if isinstance(wert, dict):
        felder, _ = _folie_lesen(wert)
        return (_f.ohne_marken(felder.get("title") or ""),
                _f.eintraege(felder.get("bullets"), felder.get("content") or ""))
    return "", _f.eintraege(wert)


def _folie_bauen(prs, sl: dict) -> list:
    """Baut aus EINEM Folien-Objekt eine oder mehrere Folien; liefert Hinweise.

    Mehrere entstehen, wenn der Text oder die Tabelle nicht passt: lieber eine
    zweite Folie als Zeilen, die unten aus der ersten laufen."""
    from itertools import zip_longest
    from skills.office import folien as _f, vorlage as _v

    hinweise = []
    f, unbekannt = _folie_lesen(sl)
    titel = _f.ohne_marken(f.get("title") or "").strip()
    if not titel:                       # Titel stand IN der Grafik statt an der Folie
        titel = next((_f.ohne_marken(f[g].get("titel") or f[g].get("title") or "").strip()
                      for g in _GRAFIKEN if isinstance(f.get(g), dict)), "")
    name = f"Folie {len(prs.slides) + 1}" + (f" ('{titel[:40]}')" if titel else "")
    if unbekannt:
        hinweise.append(f"{name}: unbekannte Felder {', '.join(map(repr, unbekannt))} "
                        "wurden NICHT übernommen.")

    # ── Layout ──────────────────────────────────────────────────────────────
    wunsch = str(f.get("layout") or "").strip().lower()
    art = _LAYOUT_KURZ.get(wunsch, wunsch)
    seiten = [f.get("links"), f.get("rechts")] if "links" in f or "rechts" in f else []
    if not seiten and isinstance(f.get("spalten"), (list, tuple)):
        seiten = list(f["spalten"])
        if len(seiten) > 2:
            hinweise.append(f"{name}: nur die ersten 2 von {len(seiten)} Spalten wurden "
                            "übernommen – für mehr eine 'tabelle' nehmen.")
    if wunsch and art not in _LAYOUT_ALIAS:
        hinweise.append(f"{name}: das Layout '{wunsch}' gibt es nicht, verwendet wurde 'inhalt'.")
        art = ""
    if seiten and art not in ("zwei", "vergleich"):
        art = "vergleich"
    art = art or "inhalt"
    liste = _f.eintraege(f.get("bullets"), f.get("content") or "")
    grafik = next((g for g in _GRAFIKEN if g in f), "")
    weitere = [g for g in _GRAFIKEN if g in f and g != grafik]
    if weitere:
        # Zwei Grafiken laegen uebereinander; Vorrang nach _GRAFIKEN.
        hinweise.append(f"{name} hatte '{grafik}' UND {', '.join(map(repr, weitere))} – gezeichnet "
                        f"wurde nur '{grafik}'. Für jede Grafik eine eigene Folie nehmen.")

    if grafik and seiten:
        hinweise.append(f"{name}: 'links'/'rechts' FEHLEN – neben '{grafik}' ist dafür kein "
                        "Platz, eine eigene Folie nehmen.")
    if grafik and art not in ("inhalt", "nurtitel", "leer"):
        art = "inhalt"                         # Grafik braucht die Inhaltsflaeche
    if liste and art in ("nurtitel", "leer"):
        art = "inhalt"                         # dort gibt es kein Textfeld
    layout = _layout(prs, art)
    if not titel and art != "leer":
        # DEV 2026-12-23: das Modell liess bei vier von vier Folien den Titel weg.
        hinweise.append(f"{name}: die Überschrift FEHLT – 'title' angeben.")

    def neue_folie(teil=0, teile=1):
        slide = prs.slides.add_slide(layout)
        text = f"{titel} ({teil + 1}/{teile})" if titel and teile > 1 else titel
        gesetzt = _titel_setzen(slide, text)
        if text and not gesetzt and teil == 0:
            hinweise.append(f"{name}: das Layout '{art}' hat kein Titelfeld, der Titel fehlt.")
        # Der Kapitelkasten waechst nicht mit, dort darf die Schrift weiter hinunter.
        if text and gesetzt and not _f.einpassen(
                slide.shapes.title, _layout_feld(slide.shapes.title),
                kleinste=0.5 if art == "abschnitt" else 0.6):
            hinweise.append(f"{name}: der Titel ist zu lang – kürzen.")
        if teil == 0 and f.get("notes"):
            notiz = f["notes"]
            slide.notes_slide.notes_text_frame.text = (
                "\n".join(str(n) for n in notiz) if isinstance(notiz, (list, tuple)) else str(notiz))
        return slide

    def aufgeteilt(n, was="Der Text"):
        if n > 1:
            hinweise.append(f"{name}: {was} passte nicht auf eine Folie und steht vollständig "
                            f"auf {n} (nichts zu tun).")

    probe = _text_platzhalter(layout)          # Lage und Stil kommen aus dem Layout
    for p in probe:
        if None in (p.left, p.top, p.width, p.height):      # fremde Vorlage ohne Masse
            p.left, p.top, p.width, p.height = (_v.RAND_LINKS, _v.INHALT_Y,
                                                _v.INHALT_B, _v.INHALT_H)

    # ── Titel- und Kapitelfolie: EINE Folie, die Unterzeile wird eingepasst ──
    if art in ("titel", "abschnitt"):
        slide = neue_folie()
        felder = _text_platzhalter(slide)
        if liste and felder:
            _fuelle(felder[0], bullets=liste)
            if not _f.einpassen(felder[0], _layout_feld(felder[0]), zeilen=1, titel=False):
                hinweise.append(f"{name}: die Unterzeile ist zu lang – kürzen.")
        elif liste:
            hinweise.append(f"{name}: das Layout '{art}' hat kein Textfeld, der Text FEHLT.")
        _leere_platzhalter_entfernen(slide)
        return hinweise

    # ── Vergleich / zwei Spalten ────────────────────────────────────────────
    if art in ("zwei", "vergleich") and not grafik:
        lagen = sorted(probe, key=lambda p: (p.top or 0, p.left or 0))
        # Vergleich = zwei Ueberschriften und darunter zwei Textfelder.
        koepfe, felder = (lagen[:2], lagen[2:4]) if len(lagen) >= 4 else ([], lagen[:2])
        if len(felder) == 2 and (seiten or len(_f._gruppen(liste)) > 1):
            stil = _f.Stil(felder[0])
            box = (felder[0].width, felder[0].height)
            if seiten:
                (kl, tl), (kr, tr) = [_spaltenteil(s) for s in (list(seiten) + [None])[:2]]
                if liste and not {e[0] for e in liste} <= {e[0] for e in tl + tr}:
                    hinweise.append(f"{name}: Text neben 'links'/'rechts' wurde links angefügt.")
                    tl = liste + tl
                if not koepfe:               # Layout ohne Spaltenkoepfe: als erste Zeile
                    tl = ([(f"**{kl}**", 0)] if kl else []) + tl
                    tr = ([(f"**{kr}**", 0)] if kr else []) + tr
                paare = list(zip_longest(_f.umbrechen(tl, stil, box), _f.umbrechen(tr, stil, box),
                                         fillvalue=[])) or [([], [])]
            else:
                kl = kr = ""
                paare = _f.spalten(liste, stil, box)
            for i, paar in enumerate(paare):
                slide = neue_folie(i, len(paare))
                je_idx = {p.placeholder_format.idx: p for p in slide.placeholders}
                for kopf, text in zip(koepfe, (kl, kr)):
                    if text:
                        ziel = je_idx[kopf.placeholder_format.idx]
                        _fuelle(ziel, text=text)
                        if not _f.einpassen(ziel, kopf, zeilen=1):
                            hinweise.append(f"{name}: eine Spaltenüberschrift ist zu lang – kürzen.")
                for feld, teil in zip(felder, paar):
                    if teil:
                        _fuelle(je_idx[feld.placeholder_format.idx], bullets=teil)
                _leere_platzhalter_entfernen(slide)
            aufgeteilt(len(paare))
            return hinweise
        # Ein einzelner Punkt oder ein Layout ohne zwei Felder: gewoehnliche Folie.
        art, layout = "inhalt", _layout(prs, "inhalt")
        probe = _text_platzhalter(layout)

    # ── Grafik vorbereiten (scheitert sie, bleibt eine reine Textfolie) ──────
    kopf = zeilen = bild = None
    if grafik == "tabelle":
        kopf, zeilen = _f.tabelle_lesen(f["tabelle"])
        if not kopf:
            hinweise.append(f"{name}: die Tabelle war nicht lesbar und FEHLT. Erwartet wird "
                            "{'spalten': ['A','B'], 'zeilen': [['1','2'], …]}.")
            grafik = ""
    elif grafik == "bild":
        bild, grund = _f.bild_lesen(f["bild"], _resolve_existing)
        if bild is None:
            hinweise.append(f"{name}: das Bild FEHLT – {grund}.")
            grafik = ""

    x, y, breite, hoehe = _v.RAND_LINKS, _v.INHALT_Y, _v.INHALT_B, _v.INHALT_H
    if probe and art == "inhalt":
        x, y, breite, hoehe = probe[0].left, probe[0].top, probe[0].width, probe[0].height
    halb = (breite - _v.SPALTEN_LUFT) // 2

    # ── Tabelle: volle Breite, Text darueber ────────────────────────────────
    if grafik == "tabelle":
        vorweg, text_h = [], 0
        if liste and probe:
            stil = _f.Stil(probe[0])
            text_h = int((sum(stil.hoehe(e, breite) for e in liste) + stil.raender[1]) * _f.EMU_PT)
            if text_h > hoehe * 0.4:           # zu viel Text ueber der Tabelle: eigene Folie(n)
                vorweg, text_h = _f.umbrechen(liste, stil, (breite, hoehe)), 0
        plan = _f.tabelle_planen(kopf, zeilen, breite, hoehe, hoehe - text_h)
        gesamt = len(vorweg) + len(plan["seiten"])
        for i, teil in enumerate(vorweg):
            slide = neue_folie(i, gesamt)
            _fuelle(_text_platzhalter(slide)[0], bullets=teil)
            _leere_platzhalter_entfernen(slide)
        for i in range(len(plan["seiten"])):
            slide = neue_folie(len(vorweg) + i, gesamt)
            oben = y
            if text_h and i == 0:
                feld = _text_platzhalter(slide)[0]
                _fuelle(feld, bullets=liste)
                feld.left, feld.top, feld.width, feld.height = x, y, breite, text_h
                oben = y + text_h
            _leere_platzhalter_entfernen(slide)
            _f.tabelle_einfuegen(slide, kopf, zeilen, plan, i, x, oben)
        aufgeteilt(gesamt, "Die Tabelle" if not vorweg else "Der Inhalt")
        if plan["weggelassen"]:
            hinweise.append(f"{name}: {plan['weggelassen']} von {len(zeilen)} Tabellenzeilen FEHLEN "
                            f"– höchstens {_f.TABELLE_MAX_FOLIEN} Folien je Tabelle. "
                            "Für alle Zeilen eine Excel-Datei erzeugen.")
        if not plan["ganz"]:
            hinweise.append(f"{name}: {len(kopf)} Spalten sind zu viele, Wörter werden getrennt "
                            "– Tabelle aufteilen.")
        elif max([plan["kopf_h"] + h for h in plan["hoehen"]] or [0]) * _f.EMU_PT > hoehe:
            hinweise.append(f"{name}: eine Tabellenzelle enthält zu viel Text für eine Folie – kürzen.")
        return hinweise

    # ── Text, dazu hoechstens EINE Grafik (dann je zur Haelfte) ──────────────
    hat_text = bool(liste) and bool(probe)
    flaeche = (x + breite - halb, y, halb, hoehe) if hat_text else (x, y, breite, hoehe)
    if hat_text:
        erste = (halb if grafik else probe[0].width, probe[0].height)
        folge = (probe[0].width, probe[0].height)
        stil = _f.Stil(probe[0])
        texte = _f.umbrechen(liste, stil, (lambda i: folge if i else erste) if grafik else folge)
    else:
        texte = [[]]
    for i, teil in enumerate(texte):
        slide = neue_folie(i, len(texte))
        felder = _text_platzhalter(slide)
        if teil and felder:
            _fuelle(felder[0], bullets=teil)
            if grafik and i == 0:
                felder[0].left, felder[0].top, felder[0].width, felder[0].height = x, y, halb, hoehe
        _leere_platzhalter_entfernen(slide)
        if i:
            continue
        if grafik == "chart" and not _diagramm_einfuegen(
                slide, prs, f["chart"], neben_text=hat_text, flaeche=flaeche):
            hinweise.append(f"{name}: das Diagramm FEHLT – es braucht 'kategorien' und Zahlen in "
                            "'werte' (oder 'reihen').")
        elif grafik == "schaubild":
            h = _schaubild_einfuegen(slide, prs, f["schaubild"], neben_text=hat_text,
                                     flaeche=flaeche)
            if h:
                hinweise.append(f"{name}: {h}")
        elif grafik == "bild":
            _f.bild_einfuegen(slide, bild, *flaeche, titel)
        elif not grafik and not liste and art == "inhalt":
            hinweise.append(f"{name} hat außer dem Titel keinen Inhalt.")
    aufgeteilt(len(texte))
    return hinweise


def _layout_feld(ph):
    """Der Platzhalter des Layouts, von dem ``ph`` Groesse und Stil erbt."""
    idx = ph.placeholder_format.idx
    for l in ph.part.slide.slide_layout.placeholders:
        if l.placeholder_format.idx == idx:
            return l
    return ph


class CreatePowerPointTool(BaseTool):
    @property
    def name(self) -> str:
        return "office_create_powerpoint"

    @property
    def description(self) -> str:
        return (
            "Erstellt eine PowerPoint-Praesentation (.pptx) im HAUSDESIGN – 16:9, echte "
            "Masterfolien, Layouts und Platzhalter, Farben und Schrift aus der Vorlage. "
            "'slides' ist eine Liste von Folien-Objekten: "
            "{ 'title': 'Folientitel', 'bullets': ['Punkt 1','Punkt 2'] } oder "
            "{ 'title': ..., 'content': 'Freitext' }. Unterpunkte mit '> ' voranstellen "
            "('> Detail'). Optional je Folie 'layout' ('inhalt' Standard, 'abschnitt' fuer "
            "einen Kapiteltrenner, 'zwei' fuer zwei Spalten, 'vergleich', 'nurtitel', 'leer') und "
            "'notes' fuer Sprechernotizen. Eine Titelfolie am Anfang entsteht ueber die "
            "Parameter 'title'/'subtitle' (nicht als Folien-Objekt); wer sie doch als Folie "
            "schickt, nimmt { 'layout': 'titel', 'title': ..., 'subtitle': ... }. "
            "ZAHLEN GEHOEREN IN EIN DIAGRAMM, nicht in eine Aufzaehlung: je Folie "
            "{ 'chart': { 'typ': 'saeulen|balken|linie|kreis', 'kategorien': [...], "
            "'werte': [...] } } – mehrere Datenreihen ueber 'reihen': [{'name':…, "
            "'werte':[...]}, …]. Das Diagramm ist in PowerPoint bearbeitbar und nimmt "
            "seine Farben aus dem Hausdesign. Stehen daneben 'bullets', ruecken beide "
            "nebeneinander. "
            "EIN ABLAUF GEHOERT IN EIN SCHAUBILD, nicht in eine Aufzaehlung und NICHT in ein "
            "selbstgebautes python-pptx-Skript: je Folie { 'schaubild': { 'schritte': "
            "['Ausloeser','Pruefung','Verarbeitung','Benachrichtigung'] } } zeichnet Kaesten "
            "mit Verbindungspfeilen in den Hausfarben. Je Schritt auch "
            "{'titel': …, 'text': 'Unterzeile'} moeglich; 'richtung': 'quer'|'hoch' ist "
            "optional (ab 6 Schritten von selbst untereinander). Hoechstens acht Schritte. "
            "EINE TABELLE: je Folie { 'tabelle': { 'spalten': ['Variante','Kosten'], "
            "'zeilen': [['A','10 €'],['B','20 €']] } } – bearbeitbar, lange Tabellen laufen "
            "mit wiederholtem Kopf auf der naechsten Folie weiter. Angaben mit VERSCHIEDENEN "
            "Einheiten (Kosten und Dauer) gehoeren in eine Tabelle, nie in EIN Diagramm. "
            "EIN BILD: je Folie { 'bild': { 'pfad': '/tmp/foto.png', 'beschriftung': '…' } } "
            "(Datei auf dem Server, keine Internet-Adresse). "
            "EINE GEGENUEBERSTELLUNG: { 'layout': 'vergleich', 'links': { 'title': 'Heute', "
            "'bullets': [...] }, 'rechts': { 'title': 'Kuenftig', 'bullets': [...] } }. "
            "Je Folie nur EINE Grafik (Diagramm, Schaubild, Tabelle oder Bild). Was nicht auf "
            "eine Folie passt, wird von selbst auf weitere verteilt; besser sind hoechstens "
            "sechs kurze Punkte je Folie. Steht im Ergebnis ein Hinweis, bessere nach. "
            "'slides' MUSS eine echte Liste sein – KEIN Text, der eine Liste enthaelt. "
            "KEINE Farb-, Schrift- oder Groessenangaben mitschicken – die kommen aus der "
            "Vorlage; eigene Werte brechen das Design beim Bearbeiten. "
            "Gibt eine Download-URL zurueck."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "filename": {"type": "STRING", "description": "Dateiname (ohne Pfad)."},
                "title": {"type": "STRING", "description": "Optionaler Titel fuer eine Titelfolie am Anfang."},
                "subtitle": {"type": "STRING", "description": "Optionaler Untertitel der Titelfolie."},
                "slides": {"type": "ARRAY", "items": {"type": "OBJECT"},
                           "description": "Liste der Inhaltsfolien als echtes Array von "
                                          "Objekten (siehe Beschreibung) – nicht als Text. "
                                          "Je Folie optional 'chart' fuer ein Diagramm aus "
                                          "Zahlen, 'schaubild' fuer eine Ablaufkette aus "
                                          "Kaesten und Verbindungspfeilen, 'tabelle', 'bild' "
                                          "oder 'links'/'rechts' fuer eine Gegenueberstellung."},
                "template": {"type": "STRING", "description": "Optionaler Vorlagen-Dateiname (leer = Hausvorlage). Verfuegbare zeigt office_template_info."},
            },
            "required": ["filename", "slides"],
        }

    async def execute(self, filename: str = "", title: str = "", subtitle: str = "",
                       slides=None, template: str = "", **kwargs) -> str:
        if not filename:
            return "Fehler: 'filename' ist Pflicht."
        try:
            from pptx import Presentation
        except Exception as e:
            return f"Fehler: python-pptx nicht verfuegbar ({e})."

        # VOR allem anderen: der Foliensatz muss eine Liste sein. Kommt er als
        # Text, wuerde die Schleife unten ueber die Zeichen laufen.
        slides, fehler = _slides_normalisieren(slides)
        if fehler:
            return fehler
        zuviel = 0
        if len(slides) > MAX_FOLIEN:
            zuviel = len(slides) - MAX_FOLIEN
            slides = slides[:MAX_FOLIEN]

        from skills.office import folien as _folien

        # Vorlage: 16:9, Branding-Farben, echte Masterfolien. Faellt das
        # Erzeugen aus (Rechte, fehlendes lxml), wird OHNE Vorlage
        # weitergearbeitet – eine Praesentation im Standarddesign ist besser
        # als eine Fehlermeldung.
        vorlage_hinweis = ""
        try:
            from skills.office import vorlage as _vorlage
            prs = Presentation(str(_vorlage.loese_vorlage(template)))
            if _vorlage.eigene_vorlage(prs):
                _vorlage.spaltengroessen(prs)
        except Exception as e:  # noqa: BLE001
            prs = Presentation()
            vorlage_hinweis = f" (Hinweis: Hausvorlage nicht nutzbar – {e})"

        if title:
            slide = prs.slides.add_slide(_layout(prs, "titel"))
            _titel_setzen(slide, _text_bereinigen(title))
            felder = _text_platzhalter(slide)
            if subtitle and felder:
                _fuelle(felder[0], text=_text_bereinigen(subtitle))
            _folien.einpassen(slide.shapes.title, _layout_feld(slide.shapes.title))
            _leere_platzhalter_entfernen(slide)
            _logo_auf_titelfolie(slide, prs)

        hinweise = []
        fremd = [k for k in kwargs if not k.startswith("_")]
        if fremd:
            hinweise.append(f"Unbekannte Parameter {', '.join(map(repr, fremd))} wurden NICHT "
                            "übernommen.")
        for sl in slides:
            hinweise += _folie_bauen(prs, sl)

        disk, fname, dl = _new_path(filename, "pptx")
        try:
            prs.save(str(disk))
        except Exception as e:
            return f"Fehler beim Speichern: {e}"
        # Ein Deckel, der nicht genannt wird, ist ein stiller Datenverlust: der
        # Aufrufer haelt die gekuerzte Datei sonst fuer vollstaendig.
        if zuviel:
            vorlage_hinweis += (f" (Hinweis: {zuviel} weitere Folien wurden NICHT "
                                f"uebernommen – hoechstens {MAX_FOLIEN} je Datei. "
                                f"Fuer mehr Material eine Tabelle erzeugen.)")
        if hinweise:
            # Fuer das MODELL: es soll nachbessern oder es dem Benutzer sagen.
            vorlage_hinweis += ("\n\nHinweise zu den Folien (was FEHLT oder zu lang ist: nachbessern "
                                "oder dem Benutzer sagen):\n- " + "\n- ".join(hinweise))
        return _ok(dl, fname, disk, extra=vorlage_hinweis.strip())


class TemplateInfoTool(BaseTool):
    """Zeigt, was eine Vorlage anbietet.

    Ohne dieses Werkzeug muesste das Modell die Layout- und Platzhalternamen
    einer mitgebrachten Firmenvorlage raten. Es liest nur – es erzeugt keine
    Datei und veraendert keine Vorlage."""

    @property
    def name(self) -> str:
        return "office_template_info"

    @property
    def description(self) -> str:
        return (
            "Zeigt die verfuegbaren PowerPoint-Vorlagen und die Layouts der gewaehlten "
            "Vorlage (Name, Platzhalter, Foliengroesse) UND ihren Dateipfad. Nuetzlich, "
            "wenn eine eigene Firmenvorlage hinterlegt wurde und unklar ist, welche "
            "Layouts es gibt – und PFLICHT, bevor du eine .pptx von Hand mit python-pptx "
            "baust: von dort kommt der Pfad fuer Presentation(...). Mit art='word' "
            "dasselbe fuer Word: Pfad fuer Document(...) und die Formatvorlagen."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "template": {"type": "STRING", "description": "Vorlagen-Dateiname (leer = Hausvorlage)."},
                "art": {"type": "STRING", "description": "'powerpoint' (Vorgabe) oder 'word'."},
            },
            "required": [],
        }

    async def execute(self, template: str = "", art: str = "", **kwargs) -> str:
        if str(art or "").strip().lower() in ("word", "docx", "dokument"):
            return self._word(template)
        try:
            from pptx import Presentation
            from skills.office import vorlage as _vorlage
        except Exception as e:  # noqa: BLE001
            return f"Fehler: python-pptx/Vorlagenmodul nicht verfuegbar ({e})."
        try:
            pfad = _vorlage.loese_vorlage(template)
            prs = Presentation(str(pfad))
        except Exception as e:  # noqa: BLE001
            return f"Fehler: Vorlage nicht lesbar ({e})."

        breite_cm = round(prs.slide_width / 360000, 1)
        hoehe_cm = round(prs.slide_height / 360000, 1)
        seiten = "16:9" if abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.02 else (
            "4:3" if abs(prs.slide_width / prs.slide_height - 4 / 3) < 0.02 else "andere")
        zeilen = [
            f"Vorlage: {pfad.name} ({breite_cm}×{hoehe_cm} cm, {seiten})",
            # DER PFAD IST DER GRUND, WARUM ES DIESE ZEILE GIBT (Vorfall
            # 2026-09-01): das Modell hatte fuer ein Schaubild mit Kaesten und
            # Pfeilen zu python-pptx gegriffen – regelkonform, der Prompt
            # verlangt das fuer Formen – und dabei `Presentation()` OHNE
            # Argument geoeffnet. Ergebnis: Calibri und Office-Blau statt
            # Hausdesign. Es hatte dieses Werkzeug vorher aufgerufen und
            # WOLLTE branden; es bekam nur den Dateinamen, nie den Ort. Ein
            # Werkzeug, das eine Vorlage nennt, muss auch sagen, wo sie liegt.
            f"Pfad (fuer python-pptx): {pfad}",
            f"Vorhandene Vorlagen: {', '.join(_vorlage.verfuegbare()) or '(keine)'}",
            "",
            "Layouts (Name → befuellbare Platzhalter):",
        ]
        for i, l in enumerate(prs.slide_layouts):
            namen = []
            for ph in l.placeholders:
                try:
                    namen.append(f"{ph.placeholder_format.type}".split(".")[-1].split(" ")[0])
                except Exception:  # noqa: BLE001
                    continue
            zeilen.append(f"  [{i}] {l.name} → {', '.join(namen) or '(keine)'}")
        zeilen += [
            "",
            "Kurznamen fuer 'layout' in office_create_powerpoint: "
            + ", ".join(sorted(_LAYOUT_ALIAS.keys())),
            "",
            "Tabellen, Bilder, Diagramme, Ablaufketten und Gegenueberstellungen kann "
            "office_create_powerpoint selbst (Felder 'tabelle', 'bild', 'chart', "
            "'schaubild', 'links'/'rechts').",
            "",
            "BAUST DU PER python-pptx (Formen, Verbindungspfeile, eigenes "
            f"Layout)? Dann STARTE mit dieser Vorlage: Presentation(\"{pfad}\") "
            "– NIEMALS Presentation() ohne Argument, das ist das "
            "python-pptx-Standarddesign (Calibri, Office-Blau) und liefert ein "
            "Deck ohne Branding. Layout ueber prs.slide_layouts nach NAME "
            "waehlen (Liste oben), Foliengroesse NICHT selbst setzen, keine "
            "eigenen Farben/Schriften vergeben – fuer eigene Formen "
            "MSO_THEME_COLOR.ACCENT_1..6 nehmen, dann folgen sie dem Branding.",
        ]
        return "\n".join(zeilen)

    @staticmethod
    def _word(template: str = "") -> str:
        """Gegenstueck fuer Word: Pfad und Formatvorlagen der Hausvorlage."""
        try:
            from docx import Document
            from docx.enum.style import WD_STYLE_TYPE
            from skills.office import vorlage_word as _vw
        except Exception as e:  # noqa: BLE001
            return f"Fehler: python-docx/Vorlagenmodul nicht verfuegbar ({e})."
        try:
            pfad = _vw.loese_vorlage(template)
            doc = Document(str(pfad))
        except Exception as e:  # noqa: BLE001
            return f"Fehler: Word-Vorlage nicht lesbar ({e})."
        sec = doc.sections[0]
        stile = sorted(st.name for st in doc.styles
                       if st.type == WD_STYLE_TYPE.PARAGRAPH and st.name)
        return "\n".join([
            f"Word-Vorlage: {pfad.name} ({round(sec.page_width.cm, 1)}×"
            f"{round(sec.page_height.cm, 1)} cm)",
            # Aus demselben Grund wie bei PowerPoint: ohne Pfad oeffnet das
            # Modell Document() ohne Argument und verliert das Branding.
            f"Pfad (fuer python-docx): {pfad}",
            f"Vorhandene Word-Vorlagen: {', '.join(_vw.verfuegbare()) or '(keine)'}",
            "",
            "Absatz-Formatvorlagen: " + ", ".join(stile),
            "",
            "BAUST DU PER python-docx (Tabellen, Bilder, eigene Gliederung)? Dann "
            f"STARTE mit dieser Vorlage: Document(\"{pfad}\") und entferne ihren "
            "Mustertext (alle Kinder von doc.element.body ausser dem letzten "
            "w:sectPr) – NIEMALS Document() ohne Argument, das ist US-Letter mit "
            "Calibri und Office-Blau. Formatierung nur ueber die Formatvorlagen "
            "oben (style='Heading 1', 'List Bullet' …), keine eigenen Schriften, "
            "Groessen oder Farben, Seitenformat NICHT aendern.",
        ])


# ─────────────────────────────────────────────────────────────────────────
# Lesen
# ─────────────────────────────────────────────────────────────────────────
# Ab dieser Textmenge ist eine Tabelle ueber office_read nicht mehr sinnvoll
# lesbar: der Agent kappt Werkzeug-Ergebnisse, und was ankaeme, waere ein
# Bruchteil, den das Modell fuer das Ganze haelt. Statt eines Fragments gibt es
# dann den STRUKTUR-Ueberblick und den Verweis auf die Tabellen-Werkzeuge.
_XLSX_TEXT_MAX = 18000


def _xlsx_zu_gross(p: Path, wb, blocks: list) -> str:
    """Antwort fuer eine Tabelle, die als Text nicht sinnvoll uebergeben werden kann.

    DAS IST KEIN FEHLER, SONDERN DIE RICHTIGE ANTWORT. Im Vorfall vom
    2026-08-19 lieferte office_read fuer eine Mappe mit 362.195 Zellen ein
    0,4-%-Fragment; das Modell baute daraus eine "zusammengefuehrte" Tabelle
    mit zwei Zeilen. Ein ehrlicher Verweis auf das passende Werkzeug ist jeder
    Teilantwort ueberlegen.
    """
    zeilen = [f"Diese Tabelle ist zu gross, um sie als Text zu uebergeben "
              f"({sum(len(b) for b in blocks)}+ Zeichen). "
              f"Es wurde NICHTS davon gelesen – hier nur der Aufbau:", ""]
    try:
        for ws in wb.worksheets:
            zeilen.append(f"  Blatt '{ws.title}': {ws.max_row or 0} Zeilen "
                          f"x {ws.max_column or 0} Spalten")
    except Exception:  # noqa: BLE001
        pass
    try:
        wb.close()
    except Exception:  # noqa: BLE001
        pass
    zeilen += [
        "",
        "BENUTZE STATTDESSEN:",
        "  xlsx_inspect     – Aufbau, Kopfzeilen, Datentypen, Beispielzeilen",
        "  xlsx_read_range  – einen begrenzten Ausschnitt wirklich lesen",
        "  xlsx_merge       – zwei Tabellen zusammenfuehren (Daten laufen nicht",
        "                     durch dich; Formeln und Layout bleiben erhalten)",
        "  xlsx_edit        – einzelne Zellen schreiben",
        "",
        "Tippe die Daten NICHT ab und baue die Tabelle NICHT mit "
        "office_create_excel nach – bei dieser Groesse wird das Ergebnis "
        "zwangslaeufig unvollstaendig.",
    ]
    return "\n".join(zeilen)


class ReadDocumentTool(BaseTool):
    # Der Ergebnis-Deckel des Agenten (5.000) wuerde den ohnehin schon
    # gekuerzten Text ein zweites Mal kappen. 20.000 entspricht dem eigenen
    # Deckel unten, damit genau EINE Kuerzung stattfindet – und die wird
    # beziffert.
    ergebnis_max = 21000

    @property
    def name(self) -> str:
        return "office_read"

    @property
    def description(self) -> str:
        return (
            "Liest den Textinhalt eines Office-Dokuments (.docx, .xlsx, .pptx) und gibt ihn "
            "als Text zurueck. 'path' kann ein Dateiname aus data/documents/, eine "
            "/api/documents/-URL oder ein beliebiger Server-Pfad sein. "
            "FUER TABELLENDATEN ist xlsx_inspect der richtige Einstieg – dieses "
            "Werkzeug macht aus einer Mappe Fliesstext und kann sie nicht bearbeiten."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "Pfad/Name des zu lesenden Dokuments."},
            },
            "required": ["path"],
        }

    async def execute(self, path: str = "", **kwargs) -> str:
        p = _resolve_existing(path)
        if not p:
            return f"Fehler: Datei nicht gefunden: {path}"
        ext = p.suffix.lower()
        try:
            if ext == ".docx":
                from docx import Document
                doc = Document(str(p))
                parts = [par.text for par in doc.paragraphs if par.text.strip()]
                for tbl in doc.tables:
                    for row in tbl.rows:
                        parts.append(" | ".join(c.text for c in row.cells))
                text = "\n".join(parts)
            elif ext == ".xlsx":
                from openpyxl import load_workbook
                wb = load_workbook(str(p), read_only=True, data_only=True)
                blocks = []
                zu_gross = None
                for ws in wb.worksheets:
                    blocks.append(f"# Blatt: {ws.title}")
                    for row in ws.iter_rows(values_only=True):
                        blocks.append(" | ".join("" if c is None else str(c) for c in row))
                    # Sobald absehbar ist, dass ohnehin fast alles wegfaellt,
                    # wird gar nicht erst weitergelesen – die Antwort ist dann
                    # der Verweis auf xlsx_inspect, kein Fragment.
                    if sum(len(b) for b in blocks) > _XLSX_TEXT_MAX * 4:
                        zu_gross = True
                        break
                if zu_gross or sum(len(b) for b in blocks) > _XLSX_TEXT_MAX:
                    return _xlsx_zu_gross(p, wb, blocks)
                text = "\n".join(blocks)
            elif ext == ".pptx":
                from pptx import Presentation
                prs = Presentation(str(p))
                blocks = []
                for i, slide in enumerate(prs.slides, 1):
                    blocks.append(f"# Folie {i}")
                    for shape in slide.shapes:
                        if shape.has_text_frame and shape.text_frame.text.strip():
                            blocks.append(shape.text_frame.text)
                text = "\n".join(blocks)
            else:
                return f"Fehler: Nicht unterstuetzte Endung '{ext}' (docx/xlsx/pptx)."
        except Exception as e:
            return f"Fehler beim Lesen: {e}"

        # KUERZUNG WIRD BEZIFFERT – UND STEHT VORNE.
        # Vorher stand hier ein blosses "… [gekuerzt]" am ENDE. Zwei Deckel
        # hintereinander machten daraus im Vorfall vom 2026-08-19 eine
        # doppelte Luege: office_read kuerzte still von 1.265.130 auf 20.000,
        # danach kappte der Agent auf 5.000 und meldete "5.000 von 20.014" –
        # das Modell hielt sich fuer gut informiert und sah 0,4 % der Datei.
        # Der Hinweis muss deshalb (a) die ECHTE Gesamtgroesse nennen und
        # (b) AM ANFANG stehen, damit ihn der Deckel des Agenten nicht
        # ebenfalls abschneidet.
        if len(text) > 20000:
            text = (f"[GEKUERZT: {20000} von {len(text)} Zeichen "
                    f"({20000 * 100 // max(1, len(text))} %). Der Rest FEHLT. "
                    f"Ziehe daraus keine Schluesse ueber die Gesamtheit – frage "
                    f"gezielt nach dem fehlenden Teil.]\n\n" + text[:20000])
        return text or "(leeres Dokument)"


# ─────────────────────────────────────────────────────────────────────────
# PDF-Export via LibreOffice
# ─────────────────────────────────────────────────────────────────────────
# Wo LibreOffice liegen kann. `soffice` steht bei Debian-Paketen in /usr/bin,
# eigenstaendige Installationen (LibreOffice-Download, Flatpak-Export) legen es
# nur unter /opt bzw. /usr/lib ab.
_SOFFICE_KANDIDATEN = (
    "soffice", "libreoffice",
    "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
    "/opt/libreoffice/program/soffice", "/snap/bin/libreoffice",
)


def _find_soffice() -> str | None:
    """Sucht die LibreOffice-Binaerdatei; None = nicht installiert."""
    import shutil as _sh
    for k in _SOFFICE_KANDIDATEN:
        if k.startswith("/"):
            if Path(k).is_file():
                return k
        else:
            gefunden = _sh.which(k)
            if gefunden:
                return gefunden
    return None


class ExportPdfTool(BaseTool):
    @property
    def name(self) -> str:
        return "office_to_pdf"

    @property
    def description(self) -> str:
        return (
            "Exportiert ein Office-Dokument (.docx/.xlsx/.pptx) nach PDF (via LibreOffice). "
            "'path' kann ein Dateiname aus data/documents/, eine /api/documents/-URL oder ein "
            "Server-Pfad sein. Gibt eine Download-URL fuer das PDF zurueck."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "Pfad/Name des zu konvertierenden Dokuments."},
            },
            "required": ["path"],
        }

    async def execute(self, path: str = "", **kwargs) -> str:
        src = _resolve_existing(path)
        if not src:
            return f"Fehler: Datei nicht gefunden: {path}"
        if src.suffix.lower() not in (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"):
            return f"Fehler: Format '{src.suffix}' wird fuer PDF-Export nicht unterstuetzt."

        # Fehlt LibreOffice, gab es bis 2026-07-28 nur das rohe
        # "[Errno 2] No such file or directory: 'soffice'" – daraus konnte weder
        # das LLM noch der Nutzer ableiten, WAS zu tun ist. Jetzt eine Meldung,
        # die den Grund nennt und den Weg zeigt (auf ECHT war LibreOffice nie
        # installiert, auf DEV schon – daher "geht bei mir, dort nicht").
        binary = _find_soffice()
        if not binary:
            return (
                "Fehler: PDF-Export nicht moeglich – auf diesem Server ist LibreOffice "
                "nicht installiert (weder 'soffice' noch 'libreoffice' gefunden). "
                "Ein Administrator behebt das unter Einstellungen → Skills: der Office-Skill "
                "zeigt dann die Plakette 'Abhängigkeit fehlt' und daneben den Knopf ⤓ "
                "'Fehlende Abhängigkeiten nachinstallieren'. Alternativ von Hand: "
                "'apt install libreoffice-writer libreoffice-calc libreoffice-impress'. "
                "Laeuft der Root-Broker, muss die apt-Installation ggf. einmal unter "
                "Einstellungen → Sicherheit → Root-Freigaben freigegeben werden. "
                "Das Office-Dokument selbst wurde erzeugt und kann heruntergeladen werden."
            )

        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex
        # Eigenes UserInstallation-Profil, um Konflikte mit dem Desktop-LibreOffice zu vermeiden
        profile = f"/tmp/lo_jarvis_{token}"
        cmd = [
            binary, "--headless", "--norestore", "--convert-to", "pdf",
            "--outdir", str(DOCS_DIR),
            f"-env:UserInstallation=file://{profile}",
            str(src),
        ]
        try:
            proc = await asyncio.to_thread(
                subprocess.run, cmd,
                capture_output=True, text=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            return "Fehler: PDF-Export hat das Zeitlimit (120s) ueberschritten."
        except Exception as e:
            return f"Fehler beim PDF-Export: {e}"

        # soffice legt <stem>.pdf in outdir ab
        produced = DOCS_DIR / (src.stem + ".pdf")
        if not produced.exists():
            return f"Fehler: PDF wurde nicht erzeugt. soffice: {proc.stderr or proc.stdout}".strip()

        # In Capability-Schema umbenennen (Download-Name aus Original-Basis ableiten)
        base = src.stem.split("__", 1)[-1] if "__" in src.stem else src.stem
        disk, fname, dl = _new_path(base, "pdf")
        try:
            produced.rename(disk)
        except Exception:
            # Fallback: Inhalt kopieren
            disk.write_bytes(produced.read_bytes())
            produced.unlink(missing_ok=True)
        return _ok(dl, fname, disk)


def get_tools():
    tools = [
        CreateWordTool(),
        CreateExcelTool(),
        CreatePowerPointTool(),
        TemplateInfoTool(),
        ReadDocumentTool(),
        ExportPdfTool(),
    ]
    # Tabellen-Werkzeuge (ansehen/bearbeiten statt neu aufbauen). Bewusst in
    # einem eigenen Modul und hier ANGEHAENGT statt eingebaut: faellt der Import
    # aus (alte openpyxl-Version, Teil-Deploy), bleibt der Office-Skill mit
    # seinen bisherigen Werkzeugen benutzbar, statt komplett auszufallen.
    try:
        from skills.office.tabellen import get_tabellen_tools
        tools.extend(get_tabellen_tools())
    except Exception as e:  # noqa: BLE001
        print(f"[Office] Tabellen-Werkzeuge nicht geladen: {e}", flush=True)
    # Formular-PDFs (eine Seite = ein Datensatz). Aus demselben Grund
    # angehaengt und einzeln abgesichert wie die Tabellen-Werkzeuge: faellt
    # der Import aus (pdfplumber/pytesseract fehlt), bleibt der Office-Skill
    # mit allen uebrigen Werkzeugen benutzbar.
    try:
        from skills.office.pdf_formular import get_pdf_formular_tools
        tools.extend(get_pdf_formular_tools())
    except Exception as e:  # noqa: BLE001
        print(f"[Office] PDF-Formular-Werkzeug nicht geladen: {e}", flush=True)
    return tools
