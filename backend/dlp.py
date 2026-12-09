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
1. **Hinterlegte Werte** (exakt): jedes Kennwort, das ein Kontenmodul
   entschluesselt (``mail_/jira_/confluence_/sap_/vemas_accounts``,
   ``mount_credentials`` melden es per ``bekannt`` an), und jeder Wert mit
   geheimem Feldnamen in ``settings.json`` (``geheimnis_tresor.ist_geheimer_name``:
   LLM-Schluessel, AD-Bind-Kennwort, Agent-API-Keys, Skill-Zugaenge …). Damit
   faellt ein hinterlegtes Kennwort auch OHNE Stichwort davor auf. Die Werte
   liegen nur im Speicher dieses Prozesses – dort lagen sie ohnehin.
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
_bekannt: dict[str, float] = {}          # Klartext -> zuletzt gesehen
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
    r"|\*\*")                            # Markdown-Fettdruck, Maske ***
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


def bekannt(wert) -> None:
    """Einen Klartext als Geheimnis anmelden (nur im Speicher)."""
    if not isinstance(wert, str):
        return
    w = wert.strip()
    if len(w) < MIN_LAENGE or w.startswith("JGS1:"):
        return
    with _lock:
        _bekannt[w] = time.time()
        if len(_bekannt) > MAX_BEKANNT:
            for k, _t in sorted(_bekannt.items(), key=lambda kv: kv[1])[: len(_bekannt) - MAX_BEKANNT]:
                _bekannt.pop(k, None)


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


def _alle_bekannten() -> list[str]:
    with _lock:
        werte = set(_bekannt)
    werte |= _settings_werte()
    # Laengere zuerst: ein Wert, der einen anderen enthaelt, wird ganz geschwaerzt
    return sorted(werte, key=len, reverse=True)


def treffer(text: str) -> list[tuple[int, int, str]]:
    """Bereiche (start, ende, art) aller Geheimnisse in ``text``, ueberlappungsfrei."""
    if not isinstance(text, str) or not text:
        return []
    roh: list[tuple[int, int, str]] = []
    for w in _alle_bekannten():
        if w in text:
            i = text.find(w)
            while i >= 0:
                roh.append((i, i + len(w), "hinterlegt"))
                i = text.find(w, i + len(w))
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


def schwaerzen(text, kanal: str = "") -> tuple:
    """(geschwaerzter Text, Anzahl). Nicht-Text kommt unveraendert zurueck."""
    if not isinstance(text, str) or not text:
        return text, 0
    bereiche = treffer(text)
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


def text(t, kanal: str = ""):
    """Kurzform: nur der geschwaerzte Text."""
    return schwaerzen(t, kanal)[0]


_DATEN_PRUEFLAENGE = 4096
_DATEN_PRAEFIX = re.compile(r"^[A-Za-z0-9_./;-]{1,40}[:,]")
_BASE64 = re.compile(r"[A-Za-z0-9+/=_\-\r\n]+")


def ist_daten(s: str) -> bool:
    """Binaerdaten als Text (base64-Bild, Audio, data:-Adresse): kein Lesetext.
    Ein Token-Muster (``AKIA…``) traefe darin zufaellig und zerstoerte das Bild."""
    if s.startswith("data:"):
        return True
    if len(s) <= _DATEN_PRUEFLAENGE:
        return False
    kopf = s[:_DATEN_PRUEFLAENGE]
    # Kurzes Praefix ("IMAGE_BASE64:", "png,") darf davor stehen, danach NUR
    # base64-Zeichen – minifiziertes JSON ohne Leerzeichen ist Lesetext.
    m = _DATEN_PRAEFIX.match(kopf)
    return bool(_BASE64.fullmatch(kopf[m.end():] if m else kopf))


def baum(obj, kanal: str = "", _tiefe: int = 0):
    """(Kopie mit allen Zeichenketten geschwaerzt, Anzahl) – fuer Werkzeugargumente, JSON."""
    if _tiefe > 30:
        return obj, 0
    if isinstance(obj, str):
        if ist_daten(obj):
            return obj, 0
        t, n = schwaerzen(obj, "")
        if n and kanal and _tiefe == 0:
            melden(kanal, n, ["text"])
        return t, n
    if isinstance(obj, dict):
        neu, n = {}, 0
        for k, v in obj.items():
            neu[k], m = baum(v, "", _tiefe + 1)
            n += m
    elif isinstance(obj, (list, tuple)):
        neu_l, n = [], 0
        for v in obj:
            x, m = baum(v, "", _tiefe + 1)
            neu_l.append(x)
            n += m
        neu = type(obj)(neu_l) if isinstance(obj, tuple) else neu_l
    else:
        return obj, 0
    if n and kanal and _tiefe == 0:
        melden(kanal, n, ["baum"])
    return neu, n


def enthaelt(t) -> bool:
    return bool(isinstance(t, str) and t and treffer(t))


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
ANTWORT_MAX = 8 * 1024 * 1024


def http_pfad_pruefen(pfad: str) -> bool:
    """Wird die Antwort auf ``pfad`` geschwaerzt?"""
    return pfad.startswith("/api/") and not AUSNAHMEN_HTTP.match(pfad)


def antwort(roh: bytes, pfad: str = ""):
    """JSON-Antwort schwaerzen: neue Bytes oder None (unveraendert)."""
    import json
    try:
        daten = json.loads(roh)
    except (ValueError, UnicodeDecodeError):
        return None
    neu, n = baum(daten)
    if not n:
        return None
    melden("http:" + re.sub(r"/[0-9a-f-]{8,}|/\d+", "/…", pfad)[:80], n, ["antwort"])
    return json.dumps(neu, ensure_ascii=False).encode("utf-8")
