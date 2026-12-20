"""Data Loss Protection: Kennwoerter und andere Geheimnisse nie anzeigen, nie hinausgeben.

AUFTRAG DES BETREIBERS (2026-12-09)
===================================
„Es duerfen in Chat oder anderen Werkzeugen niemals Kennworte angezeigt oder
gar nach aussen oder zu Jira / Confluence etc. gelangen“ – ausdruecklich auch
E-Mail. Anders als der Anonymisierer (Schalter, Vorgabe aus, zwischen Jarvis
und dem Sprachmodell) ist das hier KEIN Schalter: es gilt immer, fuer alle
Konten, auch fuer Administratoren und im sensiblen Chat.

WAS ALS GEHEIMNIS GILT
======================
1. **Hinterlegte Werte** (exakt, nur an Wortgrenzen): jedes Kennwort, das ein
   Kontenmodul entschluesselt (``mail_/jira_/confluence_/sap_/vemas_accounts``,
   ``mount_credentials`` melden es per ``bekannt`` an), und jeder Wert mit
   geheimem Feldnamen in ``settings.json`` (``geheimnis_tresor.ist_geheimer_name``:
   LLM-Schluessel, AD-Bind-Kennwort, Agent-API-Keys, Skill-Zugaenge …). Damit
   faellt ein hinterlegtes Kennwort auch OHNE Stichwort davor auf. Die Werte
   liegen nur im Speicher dieses Prozesses – dort lagen sie ohnehin.

   **Je Eigentuemer (Befund Mythos 5.2 Q10, 2026-12-14).** Bis dahin galt jeder
   angemeldete Wert fuer ALLE Benutzer. Zwei Folgen: (a) Kennwort-Orakel – wer
   ueber eine Route, die Eingaben zurueckgibt, 200.000 Kandidaten schickt, sieht
   an der Marke, welcher das Postfach-/Laufwerkskennwort eines ANDEREN ist (ohne
   AD-Sperrzaehler); (b) wer einen eigenen Zugang hinterlegen darf, macht mit einem
   Alltagswort als "Kennwort" die Oberflaeche fuer alle unbrauchbar. Seitdem:
   ``bekannt(wert, eigentuemer)`` – ein Wert MIT Eigentuemer wird nur geschwaerzt,
   wenn der BETRACHTER dieser Eigentuemer ist. Global (ohne Eigentuemer) bleiben
   nur Server-Geheimnisse: settings.json und die Kennwoerter der vom
   Administrator eingerichteten Netzwerk-Freigaben.
   Der Betrachter kommt je Engstelle: WebSocket = Konto der Verbindung, HTTP =
   angemeldetes Konto der Anfrage (ohne Anmeldung: niemand = nur Server-
   Geheimnisse), sonst der Auftraggeber des laufenden Laufs. Ist gar kein
   Betrachter feststellbar (Hintergrundlauf ohne Auftraggeber), gelten ALLE
   Werte – dort sieht kein Benutzer seine Eingabe zurueck, also kein Orakel,
   und fail-closed gegen den Abfluss.
   Beim Aendern oder Loeschen eines Zugangs meldet das Kontenmodul die Werte des
   Eigentuemers ab (``vergessen``); der naechste Entschluesselungslauf meldet den
   gueltigen wieder an.
2. **Muster** aus ``anonym_regeln`` (Kategorie ``geheimnis``): private
   Schluessel, Tokens mit bekanntem Praefix (gitleaks), ``Kennwort: …``,
   ``password=…``, ``Bearer …``, ``scheme://benutzer:KENNWORT@host``.
   Platzhalter in Code (``password = os.environ[...]``, ``${PASS}``, ``<kennwort>``)
   gelten nicht als Wert (``_platzhalter``).
3. **Form** (``_form_treffer``, seit 2026-12-09): ein freies Kennwort OHNE
   Stichwort davor, das nirgends hinterlegt ist – das, was ein Benutzer oder das
   Modell selbst erzeugt ("schreibe ein zufaelliges Kennwort in das Ticket").
   ANLASS ECHT 2026-12-09: genau so ging ein frei erzeugtes Kennwort im Klartext als
   Jira-Kommentar hinaus, und keine Engstelle hat es bemerkt – weder Muster
   noch hinterlegte Werte greifen ohne Stichwort. Ein Wort gilt als
   kennwortartig, wenn es 8–64 Zeichen lang ist, Klein-, Grossbuchstaben,
   Ziffer UND ein typisches Kennwort-Sonderzeichen (``!#$&*?^~§@``) traegt und
   keine Form hat, die anderes bedeutet (Adresse, Pfad, Code, Tabellenbezug,
   ``Ticket#123``, ``Klasse#methode:12``, CSV-Zeile, HTML-Entitaet …).
   Gemessen auf ECHT (126 Mio. Zeichen Chatverlaeufe mit Werkzeugergebnissen
   + Wissensbasis): 45 Treffer, fast alle absichtlich verfremdete Leetspeak-
   Woerter aus Testgespraechen, dazu echte Kennwoerter; im Repo ausserhalb
   von ``tests/`` ein einziger. GRENZE: ein Kennwort ohne Sonderzeichen oder
   ohne Grossbuchstaben ("sommer2026") ist von einem gewoehnlichen Wort nicht zu
   unterscheiden und faellt nur mit Stichwort oder als hinterlegter Wert auf.

WIE ES WIRKT
============
Gefundene Werte werden durch ``MARKE`` ersetzt (geschwaerzt), nicht der ganze
Vorgang abgebrochen: eine Jira-Antwort ohne das Kennwort ist nuetzlich, eine
verweigerte nicht. Jede Schwaerzung steht als Metadatum (Kanal, Anzahl, Art –
NIE der Wert) im Journal (``jarvis-dlp``) und im Sicherheitsprotokoll.

WO ES GREIFT (Engstellen, je mit Waechter in tests/test_dlp.py)
==============================================================
* Anzeige: jede Nachricht des Agenten an den Browser (Antwort, Stream,
  Werkzeugergebnis, Status) und der gespeicherte Chatverlauf.
* Ausgang: Jira (Kommentar, Vorgang), Confluence, E-Mail (alle Sendewege),
  Messenger/Webhooks.

Nur Standardbibliothek plus ``anonym_regeln`` (selbst nur Standardbibliothek).
"""
from __future__ import annotations

import contextlib
import contextvars
import re
import threading
import time

try:
    from backend import anonym_regeln as _regeln
except ImportError:  # Broker-Kopie / Skript neben dem Modul
    import anonym_regeln as _regeln  # type: ignore

MARKE = "[Kennwort entfernt]"
# Kuerzere hinterlegte Werte wuerden gewoehnliche Woerter treffen ("admin")
MIN_LAENGE = 6
MAX_BEKANNT = 2000
SETTINGS_FRIST_S = 30.0

_lock = threading.Lock()
# (Eigentuemer, Klartext) -> zuletzt gesehen. Eigentuemer "" = Server-Geheimnis
_bekannt: dict[tuple[str, str], float] = {}


class _Alle:
    """Betrachter "alle": kein Benutzer feststellbar – jeder Wert gilt."""

    def __repr__(self):
        return "dlp.ALLE"


ALLE = _Alle()
# Ausdruecklich gesetzter Betrachter fuer einen Abschnitt (``betrachter_als``)
_betrachter_cv: contextvars.ContextVar = contextvars.ContextVar("jarvis_dlp_betrachter", default=None)
_settings_cache: tuple[float, frozenset] = (0.0, frozenset())

# Werte hinter "password =", die keine Werte sind, sondern Verweise/Platzhalter
_PLATZHALTER = re.compile(
    r"^(?:\$|\{|<|%|\[|\(|@|"
    r"\*+$|•+$|x{3,}$|\.{3,}$|…$|"
    r"(?:os\.|process\.env|getenv|environ|input\(|self\.|config\.|settings\.|args\.|req\.|request\.)|"
    r"(?:none|null|nil|true|false|undefined|leer|empty|required|optional|string|str)$)",
    re.I)


_URL_TOKEN = re.compile(r"[?&](?:token|dl|key|schluessel)=$", re.I)

# ── Form: kennwortartige Woerter ohne Stichwort (Punkt 3 oben) ────────────────
FORM_MIN, FORM_MAX = 8, 64
_FORM_SONDER = frozenset("!#$&*?^~§@")
_FORM_WORT = re.compile(r"\S+")
# Satz- und Auszeichnungszeichen am Rand gehoeren nicht zum Wort ("`x`", "(x)", "x." "x?")
_FORM_RAND = "`'\"«»“”„‚‘’()[],;.:*_~?"
# Zeichen, die im Wort auf Code, Pfad, Auszeichnung oder Tabelle deuten
_FORM_FREMD = frozenset("/\\{}<>()[]'\"`|;")
_FORM_ANDERES = re.compile(
    r"![$]?[A-Z]{1,3}[$]?\d"            # Tabellenbezug: Daten!A1, Tabelle1!$B$2
    r"|%[0-9A-Fa-f]{2}|\d%"              # URL-Kodierung, Prozentangabe
    r"|&\w+;|&#\d+"                      # HTML-Entitaet
    r"|[A-Za-z_]\w*="                    # schluessel=wert (Abfrage, Mount-Optionen)
    r"|\.[A-Za-z]{2,}"                   # Dateiendung, Domain, Attributzugriff
    r"|\$[A-Z_]{2,}|\$\{|\$\d+$"         # Shell-Variable
    r"|\*\*"                             # Markdown-Fettdruck, Maske ***
    # CSS-Farbangabe "color:#0563C1" (steht in jeder Outlook-Mail im <style>-Block;
    # die HTML-Pruefung einer Weiterleitung liest ihn mit, 2026-12-18)
    r"|^[a-z-]{2,40}:#[0-9A-Fa-f]{3,8}(?:!important)?$")
_FORM_VERWEIS = re.compile(r"^[A-Za-z_][\w$]*#(?:\d+|[a-z]\w*:\d+)$")   # Ticket#123, Klasse#methode:12
_FORM_MAIL = re.compile(r"^[^@\s]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_FORM_PROMPT = re.compile(r"^[\w.-]+@[\w.-]+:")                          # benutzer@host:~$
_FORM_SILBE = re.compile(r"^[A-ZÄÖÜ]?[a-zäöüß]{4,}$")


def _kennwortartig(w: str) -> bool:
    """Traegt das (vom Rand befreite) Wort die Form eines Kennworts?"""
    if not (FORM_MIN <= len(w) <= FORM_MAX) or w.startswith(("^", "!")):
        return False
    if not (any(c.islower() for c in w) and any(c.isupper() for c in w)
            and any(c.isdigit() for c in w) and any(c in _FORM_SONDER for c in w)):
        return False
    if any(c in _FORM_FREMD for c in w) or "://" in w:
        return False
    if _FORM_ANDERES.search(w) or _FORM_VERWEIS.match(w) or _FORM_MAIL.match(w) or _FORM_PROMPT.match(w):
        return False
    # Bindestrich-Zusammensetzung mit einem gewoehnlichen Wort ("PKCS#12-Datei")
    if "-" in w and any(_FORM_SILBE.match(t) for t in w.split("-")):
        return False
    return True


def _form_treffer(text: str):
    """Bereiche (start, ende) kennwortartiger Woerter."""
    for m in _FORM_WORT.finditer(text):
        a, e = m.start(), m.end()
        while a < e and text[a] in _FORM_RAND:
            a += 1
        while e > a and text[e - 1] in _FORM_RAND:
            e -= 1
        if e - a >= FORM_MIN and _kennwortartig(text[a:e]):
            yield a, e


def norm_benutzer(name) -> str:
    """Kontoname wie ``<bereich>_accounts.norm_user``: ohne Domaene/UPN, klein;
    Kanal-Kennungen (``wa:…``) unangetastet."""
    s = str(name or "").strip()
    if not s or ":" in s:
        return s.lower()
    return s.split("@")[0].split("\\")[-1].strip().lower()


def bekannt(wert, eigentuemer=None) -> None:
    """Einen Klartext als Geheimnis anmelden (nur im Speicher).

    ``eigentuemer``: Konto, dem der Wert gehoert – dann wird er nur fuer diesen
    Betrachter geschwaerzt. Ohne (``None``/leer) ist er ein Server-Geheimnis und
    gilt fuer alle. Kontenmodule mit Zugaengen JE BENUTZER geben ihn immer an."""
    if not isinstance(wert, str):
        return
    w = wert.strip()
    if len(w) < MIN_LAENGE or w.startswith("JGS1:"):
        return
    e = norm_benutzer(eigentuemer)
    with _lock:
        _bekannt[(e, w)] = time.time()
        if len(_bekannt) > MAX_BEKANNT:
            for k, _t in sorted(_bekannt.items(), key=lambda kv: kv[1])[: len(_bekannt) - MAX_BEKANNT]:
                _bekannt.pop(k, None)


def vergessen(eigentuemer) -> int:
    """Alle angemeldeten Werte dieses Eigentuemers abmelden (Zugang geaendert oder
    geloescht). Ein leerer Eigentuemer tut nichts – Server-Geheimnisse werden so
    nicht abgemeldet. Rueckgabe: Anzahl."""
    e = norm_benutzer(eigentuemer)
    if not e:
        return 0
    with _lock:
        weg = [k for k in _bekannt if k[0] == e]
        for k in weg:
            _bekannt.pop(k, None)
    return len(weg)


def vergessen_alle_eigentuemer() -> int:
    """Alle Werte MIT Eigentuemer abmelden (Zugaenge aller Benutzer entfernt)."""
    with _lock:
        weg = [k for k in _bekannt if k[0]]
        for k in weg:
            _bekannt.pop(k, None)
    return len(weg)


@contextlib.contextmanager
def betrachter_als(benutzer):
    """``with dlp.betrachter_als(name):`` – Betrachter fuer diesen Abschnitt
    ausdruecklich setzen (``""`` = niemand angemeldet, ``ALLE`` = alle Werte)."""
    marke = _betrachter_cv.set(benutzer if benutzer is ALLE else norm_benutzer(benutzer))
    try:
        yield
    finally:
        _betrachter_cv.reset(marke)


def _betrachter_aus_kontext():
    """Wer sieht das Ergebnis? Ausdruecklich gesetzt > Auftraggeber des Laufs
    (Agent-Actor, Werkzeugbenutzer, Sitzungskonto) > Protokoll-Kontext. Nichts
    davon: ``ALLE`` (fail-closed gegen den Abfluss, kein Benutzer sieht zurueck)."""
    v = _betrachter_cv.get()
    if v is not None:
        return v
    try:
        import sys as _sys
        tv = _sys.modules.get("backend.token_verbrauch")
        wer = tv._benutzer() if tv is not None else ""
        if wer:
            return norm_benutzer(wer)
        lk = _sys.modules.get("backend.log_kontext")
        wer = (lk._kv.get() or {}).get("wer", "") if lk is not None else ""
        if wer:
            return norm_benutzer(wer)
    except Exception:  # noqa: BLE001 - im Zweifel alle Werte (strenger)
        pass
    return ALLE


def _betrachter(b):
    """``None`` = aus dem Kontext; sonst normiert bzw. ``ALLE``."""
    if b is None:
        return _betrachter_aus_kontext()
    if b is ALLE:
        return ALLE
    return norm_benutzer(b)


def _settings_werte() -> frozenset:
    """Geheime Werte aus settings.json (Feldnamen laut geheimnis_tresor), kurz gecacht."""
    global _settings_cache
    jetzt = time.monotonic()
    if jetzt - _settings_cache[0] < SETTINGS_FRIST_S:
        return _settings_cache[1]
    werte: set = set()
    try:
        from backend import config as _cfg, geheimnis_tresor
        # Der Leseweg der Config-Klasse selbst: verpackte Felder (JGS1:) geoeffnet
        daten = _cfg._lies_settings_datei(_cfg.config.SETTINGS_FILE)

        def lauf(o, geheim=False, tiefe=0):
            if tiefe > 12:
                return
            if isinstance(o, dict):
                for k, v in o.items():
                    lauf(v, geheim or geheimnis_tresor.ist_geheimer_name(k)
                         or (k == "key" and geheim), tiefe + 1)
            elif isinstance(o, list):
                for v in o:
                    lauf(v, geheim, tiefe + 1)
            elif geheim and isinstance(o, str):
                w = o.strip()
                if len(w) >= MIN_LAENGE and not w.startswith("JGS1:") \
                        and w not in geheimnis_tresor.KLARTEXT_WERTE:
                    werte.add(w)

        lauf(daten if isinstance(daten, dict) else {})
        for liste in ("agent_api_keys",):
            for e in (daten.get(liste) or []) if isinstance(daten, dict) else []:
                if isinstance(e, dict) and isinstance(e.get("key"), str) and len(e["key"]) >= MIN_LAENGE:
                    werte.add(e["key"])
    except Exception:  # noqa: BLE001 - ohne Einstellungen bleiben Muster und angemeldete Werte
        pass
    _settings_cache = (jetzt, frozenset(werte))
    return _settings_cache[1]


def _alle_bekannten(betrachter=ALLE) -> list[str]:
    """Hinterlegte Werte, die fuer diesen Betrachter gelten: Server-Geheimnisse
    immer, Werte mit Eigentuemer nur fuer ihn selbst (bei ``ALLE``: alle)."""
    with _lock:
        schluessel = list(_bekannt)
    if betrachter is ALLE:
        werte = {w for _e, w in schluessel}
    else:
        werte = {w for e, w in schluessel if not e or (betrachter and e == betrachter)}
    werte |= _settings_werte()
    # Laengere zuerst: ein Wert, der einen anderen enthaelt, wird ganz geschwaerzt
    return sorted(werte, key=len, reverse=True)


def _wortzeichen(c: str) -> bool:
    return c.isalnum()


def _an_wortgrenze(text: str, a: int, e: int) -> bool:
    """Steht der Fund ``text[a:e]`` fuer sich? Beginnt (endet) er mit einem
    Buchstaben/einer Ziffer, darf davor (dahinter) keiner stehen – ein als
    Kennwort hinterlegtes "freundlichen" trifft so nicht "unfreundlichen".
    Satz- und Sonderzeichen sind Grenzen ("pw=Geheim1!", "user:Geheim1@host")."""
    if _wortzeichen(text[a]) and a > 0 and _wortzeichen(text[a - 1]):
        return False
    if _wortzeichen(text[e - 1]) and e < len(text) and _wortzeichen(text[e]):
        return False
    return True


def treffer(text: str, betrachter=None) -> list[tuple[int, int, str]]:
    """Bereiche (start, ende, art) aller Geheimnisse in ``text``, ueberlappungsfrei.
    ``betrachter``: wer das Ergebnis sieht (``None`` = aus dem Kontext)."""
    if not isinstance(text, str) or not text:
        return []
    b = _betrachter(betrachter)
    roh: list[tuple[int, int, str]] = []
    for w in _alle_bekannten(b):
        if w in text:
            i = text.find(w)
            while i >= 0:
                if _an_wortgrenze(text, i, i + len(w)):
                    roh.append((i, i + len(w), "hinterlegt"))
                    i = text.find(w, i + len(w))
                else:
                    i = text.find(w, i + 1)
    for t in _regeln.finden(text, ("geheimnis",)):
        wert = text[t.start:t.ende]
        # "[" ist Platzhalter: auch eine schon geschwaerzte Stelle ("Kennwort: [Kennwort entfernt]")
        if _PLATZHALTER.match(wert.strip()):
            continue
        # Abruf-Token in einer Adresse (/api/…?token=…, noVNC): Zugriffsschein der
        # eigenen Oberflaeche, kein Kennwort – geschwaerzt waere der Link tot
        if _URL_TOKEN.search(text[max(0, t.start - 12):t.start]):
            continue
        roh.append((t.start, t.ende, "muster"))
    for a, e in _form_treffer(text):
        roh.append((a, e, "form"))
    roh.sort(key=lambda b: (b[0], -(b[1] - b[0])))
    aus: list[tuple[int, int, str]] = []
    for a, e, art in roh:
        if aus and a < aus[-1][1]:
            if e > aus[-1][1]:
                aus[-1] = (aus[-1][0], e, aus[-1][2])
            continue
        aus.append((a, e, art))
    return aus


def schwaerzen(text, kanal: str = "", betrachter=None) -> tuple:
    """(geschwaerzter Text, Anzahl). Nicht-Text kommt unveraendert zurueck."""
    if not isinstance(text, str) or not text:
        return text, 0
    bereiche = treffer(text, betrachter)
    if not bereiche:
        return text, 0
    teile, pos = [], 0
    for a, e, _art in bereiche:
        teile.append(text[pos:a])
        teile.append(MARKE)
        pos = e
    teile.append(text[pos:])
    if kanal:
        melden(kanal, len(bereiche), sorted({b[2] for b in bereiche}))
    return "".join(teile), len(bereiche)


def text(t, kanal: str = "", betrachter=None):
    """Kurzform: nur der geschwaerzte Text."""
    return schwaerzen(t, kanal, betrachter)[0]


_DATEN_PRUEFLAENGE = 4096
# Befund Mythos 5.2 Q13 (2026-12-14): bis dahin galt JEDE Zeichenkette mit
# "data:" am Anfang als Binaerdaten (auch ein Werkzeugergebnis "data: Kennwort: …"),
# und bei langen Zeichenketten wurden nur die ersten 4.096 Zeichen angesehen – Text
# dahinter ging ungeprueft hinaus. Jetzt muss die GANZE Zeichenkette passen.
_DATEN_ADRESSE = re.compile(r"data:[A-Za-z0-9.+/-]{1,64}(?:;[A-Za-z0-9.+=-]{1,64}){0,4};base64,"
                            r"[A-Za-z0-9+/=\r\n]*")
_DATEN_BILD = re.compile(r"IMAGE_BASE64:[\w./\\-]{0,255}\|[A-Za-z0-9+/=\r\n]+")
_DATEN_PRAEFIX = re.compile(r"[A-Za-z0-9_./;-]{1,40}[:,]")
_BASE64 = re.compile(r"[A-Za-z0-9+/=_\-\r\n]+")


def ist_daten(s: str) -> bool:
    """Binaerdaten als Text (base64-Bild, Audio, data:-Adresse): kein Lesetext.
    Ein Token-Muster (``AKIA…``) traefe darin zufaellig und zerstoerte das Bild.
    Nur, wenn die GANZE Zeichenkette aus Kopf und base64 besteht (Q13)."""
    if s.startswith("data:"):
        return bool(_DATEN_ADRESSE.fullmatch(s))
    if s.startswith("IMAGE_BASE64:"):
        return bool(_DATEN_BILD.fullmatch(s))
    if len(s) <= _DATEN_PRUEFLAENGE:
        return False
    # Kurzes Praefix ("png,") darf davor stehen, danach NUR base64-Zeichen bis
    # zum Ende – minifiziertes JSON ohne Leerzeichen ist Lesetext.
    m = _DATEN_PRAEFIX.match(s)
    return bool(_BASE64.fullmatch(s, m.end() if m else 0))


# Tiefer verschachtelt wird nicht geprueft, sondern ersetzt (Q13: vorher ging
# alles ab Ebene 31 ungeprueft hinaus).
MAX_TIEFE = 30


def baum(obj, kanal: str = "", _tiefe: int = 0, betrachter=None):
    """(Kopie mit allen Zeichenketten geschwaerzt, Anzahl) – fuer Werkzeugargumente, JSON.
    Auch die SCHLUESSEL von dicts (Q13: ``{"Kennwort: X": 1}``). Was tiefer als
    ``MAX_TIEFE`` liegt, wird als Ganzes durch ``MARKE`` ersetzt."""
    if _tiefe > MAX_TIEFE:
        if isinstance(obj, (str, dict, list, tuple)):
            return MARKE, 1
        return obj, 0
    if _tiefe == 0:
        betrachter = _betrachter(betrachter)   # einmal je Baum, nicht je Zeichenkette
    if isinstance(obj, str):
        if ist_daten(obj):
            return obj, 0
        t, n = schwaerzen(obj, "", betrachter)
        if n and kanal and _tiefe == 0:
            melden(kanal, n, ["text"])
        return t, n
    if isinstance(obj, dict):
        neu, n = {}, 0
        for k, v in obj.items():
            if isinstance(k, str) and not ist_daten(k):
                k, m = schwaerzen(k, "", betrachter)
                n += m
            neu[k], m = baum(v, "", _tiefe + 1, betrachter)
            n += m
    elif isinstance(obj, (list, tuple)):
        neu_l, n = [], 0
        for v in obj:
            x, m = baum(v, "", _tiefe + 1, betrachter)
            neu_l.append(x)
            n += m
        neu = type(obj)(neu_l) if isinstance(obj, tuple) else neu_l
    else:
        return obj, 0
    if n and kanal and _tiefe == 0:
        melden(kanal, n, ["baum"])
    return neu, n


def enthaelt(t, betrachter=None) -> bool:
    return bool(isinstance(t, str) and t and treffer(t, betrachter))


# ── HTML (ausgehende Mail, Weiterleitung) ───────────────────────────────────
# Befund 2026-12-18: die Muster sehen in "<p>Kennwort:<br>Geheim99</p>",
# "<b>Kennwort:</b> X" oder "Kennwort:&nbsp;X" keinen Wert – zwischen Stichwort
# und Wert steht Auszeichnung. Geprueft wird deshalb der TEXT des HTML in zwei
# Fassungen: (1) jedes "<"/">" wird Zeilenumbruch – Kommentare, Attributwerte
# ("href=…://admin:W@host", title="Kennwort: W") und Rohtext-Elemente
# (textarea, title, script) stehen dann als eigene Zeile da; (2) Tags fallen
# ersatzlos weg – ein Wert, den Auszeichnung zerteilt ("Ge<b>heim</b>99"), steht
# wieder zusammen – aber nur Zeichen-Auszeichnung (b, span, font …); jedes
# andere Tag wird Zeilenumbruch, sonst klebten Absaetze aneinander ("ist
# abgelaufen.</p><a>Web" gaebe den Wert "abgelaufen.Web"). Entitaeten werden in
# beiden aufgeloest. Beides laeuft linear: ``str.replace`` und ein Tag-Muster ohne
# "<" im Rumpf (kein Neuansatz bis zum Ende).
_HTML_TAG = re.compile(r"<(/?)\s{0,8}([A-Za-z][\w:-]{0,40})?[^<>]*>")
_HTML_ZEICHEN_TAGS = frozenset((
    "a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "del", "dfn", "em", "font",
    "i", "ins", "kbd", "mark", "q", "s", "samp", "small", "span", "strike", "strong",
    "sub", "sup", "tt", "u", "var", "wbr", "o:p"))


def _html_tag_ersatz(m) -> str:
    return "" if (m.group(2) or "").lower() in _HTML_ZEICHEN_TAGS else "\n"


def html_fassungen(html) -> tuple[str, str]:
    """Die zwei Textfassungen eines HTML-Rumpfs, auf die ``html_enthaelt`` prueft."""
    import html as _html_mod  # noqa: PLC0415
    s = str(html or "")
    getrennt = _html_mod.unescape(s.replace("<", "\n").replace(">", "\n"))
    verbunden = _html_mod.unescape(_HTML_TAG.sub(_html_tag_ersatz, s))
    return getrennt, verbunden


def html_enthaelt(html, betrachter=None) -> bool:
    """Steht in einem HTML-Rumpf (samt Kommentaren, Attributen, Entitaeten) ein
    Geheimnis? Fuer die Ausgangspruefung, nicht zum Schwaerzen: wo der Treffer im
    Markup liegt, laesst er sich nicht sauber ersetzen – der Aufrufer baut den
    Rumpf neu oder verweigert."""
    if not isinstance(html, str) or not html:
        return False
    b = _betrachter(betrachter)
    return any(enthaelt(f, b) for f in html_fassungen(html))


# ── Protokoll (nur Metadaten) ───────────────────────────────────────────────

_letzte_meldung: dict[str, float] = {}
MELDE_ABSTAND_S = 60.0


def melden(kanal: str, anzahl: int, arten) -> None:
    """Journal + Sicherheitsprotokoll, je Kanal hoechstens einmal je Minute.
    Nie der Wert, nie ein Hash davon (ein kurzes Kennwort waere aus dem Hash
    zurueckzurechnen)."""
    jetzt = time.monotonic()
    with _lock:
        if jetzt - _letzte_meldung.get(kanal, 0.0) < MELDE_ABSTAND_S:
            return
        _letzte_meldung[kanal] = jetzt
    zeile = "DLP: %d Geheimnis(se) vor %s geschwaerzt (%s)" % (anzahl, kanal, ",".join(arten))
    try:
        import logging
        logging.getLogger("jarvis.dlp").warning(zeile)
    except Exception:  # noqa: BLE001
        pass
    try:
        from backend import sicherheits_log
        sicherheits_log.ereignis("dlp_geschwaerzt", ergebnis="geschwaerzt", kanal=kanal,
                                 anzahl=anzahl, arten=list(arten))
    except Exception:  # noqa: BLE001 - die Schwaerzung selbst darf daran nicht haengen
        pass


def _zuruecksetzen_fuer_test() -> None:
    global _settings_cache
    with _lock:
        _bekannt.clear()
        _letzte_meldung.clear()
    _settings_cache = (0.0, frozenset())



# ── HTTP-Antworten ──────────────────────────────────────────────────────────
# Alle JSON-Antworten unter /api/ laufen durch ``antwort``, AUSSER diesen Wegen:
# sie liefern Geheimnisse bewusst (Anzeige nach erneuter Anmeldung, neuer
# Schluessel genau einmal, Sitzungs-/OIDC-Token) oder sind Verwaltung, deren
# Formulare geheime Felder ohnehin leer ausliefern – eine Marke dort kaeme beim
# Speichern als neues Kennwort zurueck.
AUSNAHMEN_HTTP = re.compile(
    r"^/api/(?:secret/|login|auth/|verify-token|change-password|agent/keys|settings/agentkey"
    r"|profiles/[^/]+/key|dienstzugang/|admin/|broker/|security/|settings(?:/|$)"
    r"|[^/]+/admin(?:/|$)|[^/]+/account(?:/|$)|wissensgraph/zugang)")
# Bis ANTWORT_MAX wird im Event-Loop geschwaerzt, darueber in einem Thread (der
# Loop bleibt fuer andere Anfragen frei). Ueber ANTWORT_HART wird die Antwort
# zurueckgehalten (Q13: vorher ging alles ueber 8 MB ungeprueft hinaus).
ANTWORT_MAX = 8 * 1024 * 1024
ANTWORT_HART = 64 * 1024 * 1024
ZURUECKGEHALTEN = "Antwort zurückgehalten (Data Loss Protection)."


def http_pfad_pruefen(pfad: str) -> bool:
    """Wird die Antwort auf ``pfad`` geschwaerzt?"""
    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)


def antwort(roh: bytes, pfad: str = "", betrachter=None):
    """JSON-Antwort schwaerzen: neue Bytes oder None (unveraendert).
    ``betrachter``: angemeldetes Konto der Anfrage (``""`` = niemand)."""
    import json
    try:
        daten = json.loads(roh)
    except (ValueError, UnicodeDecodeError):
        return None
    neu, n = baum(daten, betrachter=betrachter)
    if not n:
        return None
    melden("http:" + re.sub(r"/[0-9a-f-]{8,}|/\d+", "/…", pfad)[:80], n, ["antwort"])
    return json.dumps(neu, ensure_ascii=False).encode("utf-8")
