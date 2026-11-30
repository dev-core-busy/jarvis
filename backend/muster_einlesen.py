"""Mustererkennung: Quellen in Dokumente zerlegen (Titel, Text, Datum, Herkunft).

Ein DOKUMENT ist die Einheit, in der Muster gezaehlt werden: ein Ticket, ein
Commit, eine E-Mail, eine Datei. Je Format eine Zerlegung:

* Jira-Export als CSV (Kopfzeile mit Schluessel/Zusammenfassung/Erstellt),
  als JSON (REST-Suche ``{"issues": [...]}`` oder Liste von Objekten) und als
  XML (RSS-Export ``<item>``) – ein Dokument je Ticket, Datum = Erstellt.
* ``git log`` (Standardformat, mit ``--stat``/``--name-status``/``-p``) als
  .txt/.log/.patch – ein Dokument je Commit, Datum = Date-Zeile, die geaenderten
  Pfade stehen im Text (daraus werden Modulnamen zu Begriffen).
* E-Mail (.eml) – Datum aus dem Kopf.
* jede andere CSV mit einer Datumsspalte – ein Dokument je Zeile.
* alles andere Lesbare (Text, Quelltext, PDF, Word, Excel, PowerPoint) – ein
  Dokument je Datei, Datum aus dem Archiveintrag.

⚠ GELESEN WIRD ALS STROM UND GEDECKELT: je Eintrag hoechstens
``MAX_EINTRAG_BYTES`` (Textformate ``MAX_TEXT_EINTRAG_BYTES``), je Archiv
hoechstens ``MAX_EINTRAEGE`` und in der SUMME hoechstens ``MAX_SUMME_BYTES``
entpackt (ein 40-KB-ZIP mit 40 MB JSON belegte sonst ueber 1 GB). Ein Eintrag, der
groesser ist, wird BENANNT abgelehnt (nicht still gekuerzt – sonst fehlten in
einem grossen Export Tickets, und das Muster waere eine Folge des Deckels).
Abgelegt wird nur der erkannte Text; Pfade aus dem Archiv sind reine Anzeige.

⚠ LAEUFT IM EIGENEN PROZESS (``backend/muster_einlesen_prozess.py``): die
Zerlegung haelt den GIL, ``asyncio.to_thread`` hilft dagegen nicht (Befund
Mythos 5.2, N2: 78 KB HTML = 3,1 s Stillstand der Ereignisschleife). Dort gelten
Zeit- und Speichergrenze; die Ausdruecke hier sind zusaetzlich linear gebaut
(``_html_text`` ueber html.parser, ``_feld_art`` gekuerzt, Zeilen gedeckelt).

⚠ Binaerformate (PDF, Word …) gehen ueber die Extraktion der Wissenssuche
(``knowledge._extract_text``), dafuer braucht es eine Datei: sie wird in einen
eigenen Ordner 0700 unter der Analyse geschrieben und sofort wieder entfernt.
"""
from __future__ import annotations

import csv
import email
import email.policy
import email.utils
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from backend import muster_ablage as A

MAX_EINTRAEGE = 50000
MAX_EINTRAG_BYTES = 200 * 1024 * 1024
# Textformate werden komplett dekodiert und zerlegt (JSON/XML als Baum) – der
# Speicher waechst um ein Vielfaches der Eingabe, deshalb ein engerer Deckel.
MAX_TEXT_EINTRAG_BYTES = 20 * 1024 * 1024
MAX_SUMME_BYTES = 400 * 1024 * 1024
# Laenger ist kein Spaltenkopf und keine Pfadzeile – gekuerzt VOR den Ausdruecken.
MAX_KOPF_ZEICHEN = 200
MAX_ZEILE_ZEICHEN = 2000
MAX_GRUPPEN_DATEIEN = 20000

TEXT_ENDUNGEN = {
    ".txt", ".md", ".log", ".patch", ".diff", ".csv", ".tsv", ".json", ".xml", ".html",
    ".htm", ".eml", ".yml", ".yaml", ".ini", ".cfg", ".conf", ".properties", ".toml",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".cs", ".go", ".c", ".h", ".cpp",
    ".hpp", ".rb", ".php", ".sql", ".sh", ".ps1", ".bat", ".vb", ".swift", ".rs", ".scala",
    ".css", ".scss", ".vue", ".abap", ".pas", ".pl", ".r", ".m", ".gradle", ".rst", ".adoc",
}
BINAER_ENDUNGEN = {".pdf", ".docx", ".xlsx", ".pptx"}
ALLE_ENDUNGEN = TEXT_ENDUNGEN | BINAER_ENDUNGEN | {".zip"}


class EinlesenFehler(ValueError):
    pass


# ─── Datum ──────────────────────────────────────────────────────────────────

_MONATE = {
    "jan": 1, "feb": 2, "mar": 3, "mär": 3, "maer": 3, "mrz": 3, "apr": 4, "may": 5, "mai": 5,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "dez": 12,
}
_RE_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_RE_DE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b")
_RE_SLASH_MON = re.compile(r"\b(\d{1,2})[/ .-]([A-Za-zÄäöüÖÜ]{3,4})[/ .-](\d{2,4})\b")
_RE_MON_TAG_JAHR = re.compile(r"\b([A-Za-z]{3})[a-z]*\.? +(\d{1,2}),? +(?:\d{1,2}:\d{2}(?::\d{2})? +)?(\d{4})\b")
_RE_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _baue(j: int, m: int, t: int) -> str | None:
    if j < 100:
        j += 2000 if j < 70 else 1900
    try:
        d = date(j, m, t)
    except ValueError:
        return None
    if not 1970 <= d.year <= 2100:
        return None
    return d.isoformat()


def datum_lesen(roh) -> str | None:
    """Erstes erkennbares Datum in ``roh`` als ``JJJJ-MM-TT`` – sonst None.

    Kennt ISO (auch mit Uhrzeit/Zeitzone), deutsch (05.03.2024), Jira
    (05/Mar/24 10:22 AM), git/RFC 2822 (Tue Mar 5 10:22:01 2024 +0100) und
    US (03/05/2024 – Monat zuerst, nur wenn der Tag > 12 es nicht verbietet).
    """
    if roh is None:
        return None
    if isinstance(roh, (int, float)) and not isinstance(roh, bool):
        try:
            s = roh / 1000 if roh > 1e11 else roh
            return datetime.fromtimestamp(s, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    s = str(roh).strip()[:200]
    if not s:
        return None
    m = _RE_ISO.search(s)
    if m:
        return _baue(int(m[1]), int(m[2]), int(m[3]))
    m = _RE_DE.search(s)
    if m:
        return _baue(int(m[3]), int(m[2]), int(m[1]))
    m = _RE_SLASH_MON.search(s)
    mon = (_MONATE.get(m[2].lower()[:3]) or _MONATE.get(m[2].lower()[:4])) if m else None
    if mon:
        return _baue(int(m[3]), mon, int(m[1]))
    m = _RE_MON_TAG_JAHR.search(s)
    if m and m[1].lower()[:3] in _MONATE:
        return _baue(int(m[3]), _MONATE[m[1].lower()[:3]], int(m[2]))
    m = _RE_US.search(s)
    if m:
        a, b = int(m[1]), int(m[2])
        return _baue(int(m[3]), a, b) if a <= 12 else _baue(int(m[3]), b, a)
    try:
        d = email.utils.parsedate_to_datetime(s)
        return _baue(d.year, d.month, d.day)
    except (TypeError, ValueError, IndexError):
        return None


def _zip_datum(info: zipfile.ZipInfo) -> str | None:
    try:
        j, m, t = info.date_time[:3]
        return _baue(j, m, t) if j > 1980 else None
    except (TypeError, ValueError):
        return None


# ─── Dokument ───────────────────────────────────────────────────────────────

def dokument(titel, text, datum, herkunft: str, art: str, schluessel: str = "",
             datum_quelle: str = "") -> dict | None:
    """Ein abgelegtes Dokument – None, wenn nichts Lesbares darin steht."""
    t = str(text or "").replace("\x00", "")
    ti = " ".join(str(titel or "").split())[:300]
    if not t.strip() and not ti:
        return None
    return {"titel": ti or herkunft[-120:], "text": t[:A.MAX_TEXT_JE_DOKUMENT],
            "datum": datum, "datum_quelle": datum_quelle if datum else "",
            "herkunft": herkunft[:400], "art": art, "schluessel": (schluessel or "")[:400]}


def _dekodieren(roh: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return roh.decode(enc)
        except UnicodeDecodeError:
            continue
    return roh.decode("utf-8", errors="replace")


class _HtmlText(HTMLParser):
    """Sichtbarer Text eines HTML-Dokuments – ohne script/style.

    Bewusst html.parser statt Ausdruecken: ``<(script|style)\b.*?</\1>`` und
    ``<[^>]+>`` liefen bei vielen offenen ``<`` quadratisch (Befund N2)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.teile: list[str] = []
        self._weg = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._weg += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._weg:
            self._weg -= 1

    def handle_data(self, data):
        if not self._weg:
            self.teile.append(data)


def _html_text(s: str) -> str:
    p = _HtmlText()
    try:
        p.feed(s)
        p.close()
    except Exception:  # noqa: BLE001 – kaputtes Markup: was bis dahin lesbar war
        pass
    return re.sub(r"[ \t]+", " ", " ".join(p.teile))


# ─── Spalten erkennen (Jira-CSV, JSON, beliebige Tabellen) ─────────────────

_FELD = {
    "schluessel": ("issue key", "key", "schlüssel", "vorgangsschlüssel", "ticket", "issue id",
                   "id", "nummer", "number", "vorgang"),
    "titel": ("summary", "zusammenfassung", "title", "titel", "subject", "betreff", "name"),
    "datum": ("created", "erstellt", "erstellt am", "created at", "createdat", "date", "datum",
              "timestamp", "zeitstempel", "opened", "eingang", "creation date", "erstelldatum"),
    "text": ("description", "beschreibung", "body", "text", "comment", "kommentar",
             "message", "nachricht", "details", "inhalt", "content"),
    "zusatz": ("component", "components", "komponente", "komponenten", "labels", "label",
               "affects version", "fix version", "betroffene version", "status", "priority",
               "priorität", "issue type", "vorgangstyp", "resolution", "lösung", "category",
               "kategorie", "module", "modul", "product", "produkt", "customer", "kunde"),
}


def _feld_art(kopf: str) -> str | None:
    # Erst kuerzen: der Klammer-Ausdruck lief auf langen Koepfen quadratisch (N2).
    k = " ".join(str(kopf or "")[:MAX_KOPF_ZEICHEN].lower().replace("_", " ").split())
    k = re.sub(r"\s*\(.*\)$", "", k)
    for art in ("schluessel", "titel", "datum", "text", "zusatz"):
        if k in _FELD[art]:
            return art
    for art in ("datum", "zusatz"):
        if any(k.startswith(x) for x in _FELD[art]):
            return art
    return None


def _zeile_zu_dok(werte: dict, herkunft: str, art: str) -> dict | None:
    """Zeile/Objekt mit erkannten Spalten -> Dokument."""
    teile = {"schluessel": "", "titel": "", "datum": None, "text": [], "zusatz": []}
    for kopf, wert in werte.items():
        if wert in (None, "", [], {}):
            continue
        fa = _feld_art(kopf)
        if isinstance(wert, (list, tuple)):
            wert = ", ".join(_flach(x) for x in wert)
        elif isinstance(wert, dict):
            wert = _flach(wert)
        w = str(wert).strip()
        if not w:
            continue
        if fa == "schluessel" and not teile["schluessel"]:
            teile["schluessel"] = w[:100]
        elif fa == "titel" and not teile["titel"]:
            teile["titel"] = w
        elif fa == "datum" and not teile["datum"]:
            teile["datum"] = datum_lesen(w)
        elif fa == "text":
            teile["text"].append(w)
        elif fa == "zusatz":
            teile["zusatz"].append(f"{kopf}: {w}")
    titel = " ".join(x for x in (teile["schluessel"], teile["titel"]) if x)
    text = "\n".join(teile["zusatz"] + teile["text"])
    return dokument(titel, (teile["titel"] + "\n" + text).strip(), teile["datum"],
                    herkunft + (f" · {teile['schluessel']}" if teile["schluessel"] else ""),
                    art, schluessel=teile["schluessel"] and f"{art}:{teile['schluessel']}",
                    datum_quelle="Erstellt")


def _flach(x) -> str:
    if isinstance(x, dict):
        for k in ("name", "value", "displayName", "key", "text"):
            if isinstance(x.get(k), str):
                return x[k]
        return ""
    return str(x)


def csv_zerlegen(text: str, herkunft: str) -> list[dict] | None:
    """CSV mit Datumsspalte -> ein Dokument je Zeile; sonst None (ganze Datei)."""
    probe = text[:20000]
    try:
        dialekt = csv.Sniffer().sniff(probe, delimiters=",;\t|")
    except csv.Error:
        dialekt = csv.excel
    leser = csv.reader(io.StringIO(text), dialekt)
    try:
        kopf = next(leser)
    except (StopIteration, csv.Error):
        return None
    arten = [_feld_art(k) for k in kopf]
    if "datum" not in arten or not ({"titel", "text"} & set(arten)):
        return None
    jira = "schluessel" in arten and "titel" in arten
    art = "ticket" if jira else "zeile"
    aus = []
    try:
        for zeile in leser:
            # Jira wiederholt Spalten (mehrere "Component/s", "Comment") – deshalb
            # Zusammenfuehren statt dict(zip()), das nur den letzten Wert behielte.
            werte: dict = {}
            for k, w in zip(kopf, zeile):
                if w:
                    werte[k] = (werte[k] + ", " + w) if k in werte else w
            d = _zeile_zu_dok(werte, herkunft, art)
            if d:
                aus.append(d)
    except csv.Error as e:
        raise EinlesenFehler(f"CSV nicht lesbar ({e})") from None
    return aus


def json_zerlegen(text: str, herkunft: str) -> list[dict] | None:
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if isinstance(obj, dict) and isinstance(obj.get("issues"), list):
        aus = []
        for it in obj["issues"]:
            if not isinstance(it, dict):
                continue
            f = it.get("fields") if isinstance(it.get("fields"), dict) else {}
            werte = {"key": it.get("key"), **{k: v for k, v in f.items()}}
            d = _zeile_zu_dok(werte, herkunft, "ticket")
            if d:
                aus.append(d)
        return aus
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v[:20]):
                obj = v
                break
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj[:20]):
        arten = {_feld_art(k) for x in obj[:20] for k in x}
        if "datum" in arten and ({"titel", "text"} & arten):
            aus = [_zeile_zu_dok(x, herkunft, "eintrag") for x in obj if isinstance(x, dict)]
            return [d for d in aus if d]
    return None


def xml_zerlegen(text: str, herkunft: str) -> list[dict] | None:
    """Jira-RSS (``<item>`` mit key/title/created/description) -> Tickets."""
    if "<item" not in text[:200000]:
        return None
    # DTD/Entitaeten (Milliarden-Lacher, Befund Mythos 5.2 N6): entscheidet der
    # Parser selbst ueber das GANZE Dokument. Die fruehere Textsuche nach
    # "<!ENTITY" sah nur die ersten 100.000 Zeichen – ein langer Kommentar davor
    # reichte. Jira-RSS traegt keine DTD, also wird jede abgewiesen.
    try:
        from defusedxml import DefusedXmlException
        from defusedxml.ElementTree import fromstring as _sicher_lesen
    except ImportError:
        # Ohne den sicheren Parser wird nicht auf den unsicheren ausgewichen.
        raise EinlesenFehler("XML kann auf diesem Server nicht sicher gelesen werden.") from None
    try:
        wurzel = _sicher_lesen(text, forbid_dtd=True)
    except DefusedXmlException:
        raise EinlesenFehler("XML mit DTD oder Entitäts-Definitionen wird nicht gelesen.") from None
    except ElementTree.ParseError:
        return None
    aus = []
    for it in wurzel.iter("item"):
        werte = {}
        for kind in it:
            name = kind.tag.split("}")[-1]
            wert = "".join(kind.itertext()).strip()
            if name == "description":
                wert = _html_text(wert)
            if name in ("title", "summary") and "titel" in werte:
                continue
            if wert:
                werte[name] = (werte[name] + ", " + wert) if name in werte else wert
        if "summary" in werte:
            werte["title"] = werte.pop("summary")
        d = _zeile_zu_dok(werte, herkunft, "ticket")
        if d:
            aus.append(d)
    return aus or None


_RE_COMMIT = re.compile(r"^commit ([0-9a-f]{7,40})\b", re.M)


def gitlog_zerlegen(text: str, herkunft: str) -> list[dict] | None:
    """``git log`` im Standardformat -> ein Dokument je Commit."""
    treffer = list(_RE_COMMIT.finditer(text))
    if not treffer or not re.search(r"^Date:\s", text[:5000], re.M):
        return None
    aus = []
    for i, m in enumerate(treffer):
        block = text[m.start(): treffer[i + 1].start() if i + 1 < len(treffer) else len(text)]
        dm = re.search(r"^(?:Date|AuthorDate):\s*(.+)$", block, re.M)
        datum = datum_lesen(dm.group(1)) if dm else None
        zeilen = block.splitlines()
        nachricht = [z.strip() for z in zeilen[1:] if z.startswith("    ")]
        titel = nachricht[0] if nachricht else m.group(1)[:10]
        # Geaenderte Pfade: --stat (" pfad | 3 ++-"), --name-status ("M\tpfad"),
        # -p ("diff --git a/x b/x"). Der Diff selbst bleibt (gekuerzt) im Text –
        # geaenderte Bezeichner sind oft genau das, was in Tickets wieder auftaucht.
        pfade = []
        for z in zeilen:
            z = z[:MAX_ZEILE_ZEICHEN]
            s = re.match(r"^ (\S[^|]*?)\s+\|\s+\d+", z) or re.match(r"^[AMDRC]\d*\t(?:\S+\t)?(\S+)$", z) \
                or re.match(r"^diff --git a/(\S+) b/", z)
            if s:
                pfade.append(s.group(1).strip())
        text_d = "\n".join(nachricht)
        if pfade:
            text_d += "\nGeänderte Dateien: " + ", ".join(dict.fromkeys(pfade))
        diff_teil = block.split("\ndiff --git", 1)
        if len(diff_teil) == 2:
            text_d += "\n" + "\n".join(z for z in ("diff --git" + diff_teil[1]).splitlines()
                                       if z.startswith(("+", "-")) and not z.startswith(("+++", "---")))
        d = dokument(titel, text_d, datum, f"{herkunft} · {m.group(1)[:10]}", "commit",
                     schluessel=f"commit:{m.group(1)}", datum_quelle="Commit-Datum")
        if d:
            aus.append(d)
    return aus


def eml_zerlegen(roh: bytes, herkunft: str) -> list[dict]:
    msg = email.message_from_bytes(roh, policy=email.policy.default)
    teile = []
    try:
        k = msg.get_body(preferencelist=("plain", "html"))
        if k is not None:
            inhalt = k.get_content()
            teile.append(_html_text(inhalt) if k.get_content_type() == "text/html" else inhalt)
    except (KeyError, LookupError, ValueError):
        pass
    d = dokument(msg.get("subject", ""), "\n".join(teile), datum_lesen(msg.get("date")),
                 herkunft, "mail", schluessel=f"mail:{msg.get('message-id') or herkunft}",
                 datum_quelle="Gesendet")
    return [d] if d else []


# ─── Eintrag -> Dokumente ───────────────────────────────────────────────────

def _binaer_text(roh: bytes, endung: str, arbeitsordner: Path) -> str | None:
    from backend.tools import knowledge as kn
    arbeitsordner.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, pfad = tempfile.mkstemp(suffix=endung, dir=arbeitsordner)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(roh)
        return kn._extract_text(Path(pfad), MAX_EINTRAG_BYTES)
    finally:
        try:
            os.unlink(pfad)
        except OSError:
            pass


def eintrag_zerlegen(name: str, roh: bytes, datum_datei: str | None,
                     arbeitsordner: Path) -> list[dict]:
    """Einen Archiveintrag (oder eine einzeln abgelegte Datei) zerlegen."""
    endung = Path(name).suffix.lower()
    if endung == ".eml":
        return eml_zerlegen(roh, name)
    if endung in BINAER_ENDUNGEN:
        text = _binaer_text(roh, endung, arbeitsordner)
        d = dokument(Path(name).name, text or "", datum_datei, name, "datei", schluessel=f"datei:{name}",
                     datum_quelle="Dateidatum")
        return [d] if d and (text or "").strip() else []
    text = _dekodieren(roh)
    if endung in (".csv", ".tsv"):
        aus = csv_zerlegen(text, name)
        if aus is not None:
            return aus
    elif endung == ".json":
        aus = json_zerlegen(text, name)
        if aus is not None:
            return aus
    elif endung == ".xml":
        aus = xml_zerlegen(text, name)
        if aus is not None:
            return aus
    elif endung in (".txt", ".log", ".patch", ".diff"):
        aus = gitlog_zerlegen(text, name)
        if aus is not None:
            return aus
    if endung in (".html", ".htm"):
        text = _html_text(text)
    d = dokument(Path(name).name, text, datum_datei, name, "datei", schluessel=f"datei:{name}",
                 datum_quelle="Dateidatum")
    return [d] if d else []


def eintrag_grenze(endung: str) -> int:
    """Hoechstgroesse eines Eintrags: Textformate enger als Binaerformate."""
    return MAX_EINTRAG_BYTES if endung in BINAER_ENDUNGEN else MAX_TEXT_EINTRAG_BYTES


def _mb(n: int) -> str:
    return f"{n // (1024 * 1024)} MB"


def ablage_lesen(dateiname: str, quelle, arbeitsordner: Path) -> tuple[list[dict], list[dict]]:
    """Abgelegte Datei (ZIP oder Einzeldatei, seekbares Datei-Objekt) zerlegen.

    Rueckgabe ``(dokumente, abgelehnt)`` – ``abgelehnt`` als ``{"name", "grund"}``.
    """
    name = Path(str(dateiname or "datei").replace("\\", "/")).name or "datei"
    endung = Path(name).suffix.lower()
    doks, abgelehnt = [], []
    try:
        if endung != ".zip":
            if endung not in ALLE_ENDUNGEN:
                return [], [{"name": name, "grund": f"Format „{endung or '(ohne Endung)'}“ wird nicht gelesen."}]
            grenze = eintrag_grenze(endung)
            roh = quelle.read(grenze + 1)
            if len(roh) > grenze:
                return [], [{"name": name, "grund": f"Datei ist zu groß (höchstens {_mb(grenze)})."}]
            heute = date.today().isoformat()
            return eintrag_zerlegen(name, roh, heute, arbeitsordner), []
        try:
            zf = zipfile.ZipFile(quelle)
        except (zipfile.BadZipFile, OSError) as e:
            return [], [{"name": name, "grund": f"Kein gültiges ZIP-Archiv ({e})"}]
        summe = 0
        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_EINTRAEGE:
                return [], [{"name": name, "grund": f"Zu viele Dateien im Archiv (> {MAX_EINTRAEGE})"}]
            for info in infos:
                roh_name = info.filename.replace("\\", "/")
                stuecke = [x for x in roh_name.split("/") if x]
                if not stuecke or any(x.startswith(".") or x == "__MACOSX" for x in stuecke):
                    continue
                e = Path(stuecke[-1]).suffix.lower()
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    abgelehnt.append({"name": roh_name, "grund": "Verknüpfung übersprungen"})
                    continue
                if e == ".zip":
                    abgelehnt.append({"name": roh_name, "grund": "Verschachteltes Archiv – bitte entpackt ablegen."})
                    continue
                if e not in ALLE_ENDUNGEN:
                    abgelehnt.append({"name": roh_name, "grund": f"Format „{e or '(ohne Endung)'}“ wird nicht gelesen."})
                    continue
                grenze = eintrag_grenze(e)
                if info.file_size > grenze:
                    abgelehnt.append({"name": roh_name, "grund": f"Eintrag ist zu groß (höchstens {_mb(grenze)})."})
                    continue
                # Summendeckel ueber die WIRKLICH entpackten Bytes. Ueber ``file_size``
                # hinaus liest zipfile nie (kuerzer gelogen -> BadZipFile/CRC, gemessen),
                # deshalb genuegt fuer den Einzeldeckel die Pruefung oben.
                rest = MAX_SUMME_BYTES - summe
                if rest <= 0:
                    abgelehnt.append({"name": roh_name, "grund": "Archiv entpackt zu groß "
                                      f"(höchstens {_mb(MAX_SUMME_BYTES)} insgesamt) – übersprungen."})
                    continue
                try:
                    with zf.open(info) as f:
                        roh = f.read(min(grenze, rest) + 1)
                except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as ex:
                    abgelehnt.append({"name": roh_name, "grund": f"Entpacken fehlgeschlagen: {ex}"})
                    continue
                summe += len(roh)
                if len(roh) > rest:
                    abgelehnt.append({"name": roh_name, "grund": "Archiv entpackt zu groß "
                                      f"(höchstens {_mb(MAX_SUMME_BYTES)} insgesamt) – übersprungen."})
                    continue
                try:
                    doks.extend(eintrag_zerlegen("/".join(stuecke), roh, _zip_datum(info), arbeitsordner))
                except EinlesenFehler as ex:
                    abgelehnt.append({"name": roh_name, "grund": str(ex)})
                except Exception as ex:  # noqa: BLE001 – ein kaputter Eintrag stoppt nicht das Archiv
                    abgelehnt.append({"name": roh_name, "grund": f"Nicht lesbar: {type(ex).__name__}"})
    finally:
        shutil.rmtree(arbeitsordner, ignore_errors=True)
    return doks, abgelehnt


# ─── Wissensgruppen ─────────────────────────────────────────────────────────

_RE_KOPF_DATUM = re.compile(
    r"(?im)^\W{0,3}(?:erstellt|created|datum|date|angelegt|gemeldet|eingang)\b[^:\n]{0,20}:\s*(.{6,40})$")


def gruppen_dokumente(gruppen: list[str]) -> tuple[list[dict], str]:
    """Dokumente aller Dateien in den Wissensgruppen – aus den Chunks des Index.

    Datum: eine Datumszeile im Kopf („Erstellt: …“), sonst das Dateidatum im
    Index. Rueckgabe ``(dokumente, hinweis)``.
    """
    from backend import knowledge_groups as kg
    from backend import wissensgraph as wg
    from backend import wissensgraph_extraktion as wx
    if not gruppen:
        return [], ""
    vs = wx._wissen()._get_vector_store()
    if vs is None:
        return [], "Die Wissensdatenbank ist nicht verfügbar."
    indiziert = vs.get_indexed_files()
    manifeste = {wg.manifest_form(p): (p, mt) for p, mt in indiziert.items()}
    erlaubt = kg.filter_paths_by_groups(list(manifeste), list(gruppen))
    hinweis = ""
    if len(erlaubt) > MAX_GRUPPEN_DATEIEN:
        hinweis = f"Nur die ersten {MAX_GRUPPEN_DATEIEN} von {len(erlaubt)} Dateien gelesen."
        erlaubt = sorted(erlaubt)[:MAX_GRUPPEN_DATEIEN]
    aus = []
    for m in erlaubt:
        p, mtime = manifeste[m]
        chunks, _ = vs.chunks_fuer(p)
        if not chunks:
            continue
        text = wx.kopf_entfernen(wx.text_aus_chunks(chunks))
        dm = _RE_KOPF_DATUM.search(wx.text_aus_chunks(chunks[:2]))
        datum, dq = (datum_lesen(dm.group(1)), "Kopfzeile") if dm else (None, "")
        if not datum and mtime:
            datum, dq = datum_lesen(float(mtime)), "Dateidatum"
        d = dokument(Path(m).name, text, datum, m, "wissen", schluessel=f"wissen:{m}", datum_quelle=dq)
        if d:
            aus.append(d)
    return aus, hinweis
