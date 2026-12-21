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
Trifft ein SERVER-Geheimnis in einer Ausgabe an einen Benutzer, steht das
zusaetzlich als eigenes Ereignis dort (Kennwort-Orakel, Befund 13 – unten bei
``_orakel_pruefen``).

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
# Laengere Werte MIT Eigentuemer werden nicht hinterlegt (Befund R2, 2026-12-21):
# die Suche setzt nach jedem Fund eine Stelle weiter an (auch ueberlappende
# Fundstellen), der Aufwand waechst mit Wertlaenge x Textlaenge – ein eigenes
# Kennwort "!" x 64.000 gegen 1 MB "!" kostete 48 s, und Wert wie Text waehlt der
# Benutzer selbst. Gedeckelt sind es hoechstens WERT_MAX Schritte je Zeichen.
# Laengere Geheimnisse (Schluessel, lange Tokens) erkennen die Muster.
# Server-Geheimnisse (settings.json, Werte ohne Eigentuemer) setzt nur der
# Administrator; sie gelten bis SERVER_WERT_MAX.
WERT_MAX = 256
SERVER_WERT_MAX = 64 * 1024
SETTINGS_FRIST_S = 30.0

_lock = threading.Lock()
# (Eigentuemer, Bereich, Klartext) -> zuletzt gesehen. Eigentuemer "" =
# Server-Geheimnis. Der Bereich (mail, jira, confluence, vemas, sap; "" ohne
# Angabe) trennt die Anmeldungen der Kontenmodule: ein neuer Jira-Token meldet
# nur die Jira-Werte ab, nicht das Mail-Kennwort desselben Kontos (Review
# 2026-12-20, Befund 5). Derselbe Wert in zwei Bereichen sind zwei Eintraege –
# er bleibt geschwaerzt, solange einer davon steht.
_bekannt: dict[tuple[str, str, str], float] = {}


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
    for m in _regeln.alle_treffer(_FORM_WORT, text):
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


def norm_bereich(bereich) -> str:
    """Bereich einer Anmeldung: klein, ohne Leerraum; ``None`` = ""."""
    return str(bereich or "").strip().lower()


def bekannt(wert, eigentuemer=None, bereich=None) -> None:
    """Einen Klartext als Geheimnis anmelden (nur im Speicher).

    ``eigentuemer``: Konto, dem der Wert gehoert – dann wird er nur fuer diesen
    Betrachter geschwaerzt. Ohne (``None``/leer) ist er ein Server-Geheimnis und
    gilt fuer alle. Kontenmodule mit Zugaengen JE BENUTZER geben ihn immer an.
    ``bereich``: Kontenmodul, aus dem der Wert stammt – abgemeldet wird spaeter
    nur innerhalb dieses Bereichs (``vergessen``)."""
    if not isinstance(wert, str):
        return
    w = wert.strip()
    e = norm_benutzer(eigentuemer)
    if len(w) < MIN_LAENGE or len(w) > (WERT_MAX if e else SERVER_WERT_MAX) or w.startswith("JGS1:"):
        return
    global _stand
    k = (e, norm_bereich(bereich), w)
    with _lock:
        if k not in _bekannt:
            _stand += 1
        _bekannt[k] = time.time()
        if len(_bekannt) > MAX_BEKANNT:
            for k, _t in sorted(_bekannt.items(), key=lambda kv: kv[1])[: len(_bekannt) - MAX_BEKANNT]:
                _bekannt.pop(k, None)


def vergessen(eigentuemer, bereich=None) -> int:
    """Die angemeldeten Werte dieses Eigentuemers abmelden (Zugang geaendert oder
    geloescht) – mit ``bereich`` nur die aus diesem Kontenmodul, ohne alle.
    Ein leerer Eigentuemer tut nichts – Server-Geheimnisse werden so nicht
    abgemeldet. Rueckgabe: Anzahl."""
    global _stand
    e = norm_benutzer(eigentuemer)
    if not e:
        return 0
    b = None if bereich is None else norm_bereich(bereich)
    with _lock:
        weg = [k for k in _bekannt if k[0] == e and (b is None or k[1] == b)]
        for k in weg:
            _bekannt.pop(k, None)
        _stand += 1
    return len(weg)


def vergessen_alle_eigentuemer(bereich=None) -> int:
    """Alle Werte MIT Eigentuemer abmelden (Zugaenge aller Benutzer entfernt) –
    mit ``bereich`` nur die aus diesem Kontenmodul."""
    global _stand
    b = None if bereich is None else norm_bereich(bereich)
    with _lock:
        weg = [k for k in _bekannt if k[0] and (b is None or k[1] == b)]
        for k in weg:
            _bekannt.pop(k, None)
        _stand += 1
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
                if MIN_LAENGE <= len(w) <= SERVER_WERT_MAX and not w.startswith("JGS1:") \
                        and w not in geheimnis_tresor.KLARTEXT_WERTE:
                    werte.add(w)

        lauf(daten if isinstance(daten, dict) else {})
        for liste in ("agent_api_keys",):
            for e in (daten.get(liste) or []) if isinstance(daten, dict) else []:
                if isinstance(e, dict) and isinstance(e.get("key"), str) \
                        and MIN_LAENGE <= len(e["key"]) <= SERVER_WERT_MAX:
                    werte.add(e["key"])
    except Exception:  # noqa: BLE001 - ohne Einstellungen bleiben Muster und angemeldete Werte
        pass
    neu = frozenset(werte)
    # Gleiche Menge = dasselbe Objekt: der Erkenner-Cache haengt an ihr
    _settings_cache = (jetzt, _settings_cache[1] if neu == _settings_cache[1] else neu)
    return _settings_cache[1]


# ── Hinterlegte Werte: EIN Erkenner je Betrachter und Stand (Befund 8) ─────────
# Befund 8 (Review 2026-12-20): ``_alle_bekannten`` lief fuer JEDE Zeichenkette
# eines JSON-Baums neu (Liste kopieren, filtern, sortieren) und danach je Wert ein
# ``str.find`` – 1,3 MB JSON mit 2000 Werten kosteten 40 s im Event-Loop. Jetzt:
# die Werte werden je Aufruf von ``baum``/``schwaerzen``/``enthaelt`` EINMAL
# bestimmt und als ein vorkompiliertes Muster (Praefixbaum der Werte) durch den
# ganzen Baum gereicht; das Muster selbst ist ueber den Stand der Anmeldungen
# gecacht. Getrennt nach Server-Geheimnissen und Werten mit Eigentuemer – nur so
# laesst sich ein Treffer eines Server-Geheimnisses erkennen (Befund 13, unten).
_stand = 0                       # zaehlt jede Aenderung der Menge in _bekannt
_erk_cache: dict = {}            # (Betrachter, Stand, settings-Menge) -> _Erkenner
_muster_cache: dict = {}         # frozenset(Werte) -> kompiliertes Muster | None
_CACHE_MAX = 128
# Werte, ab denen ein Muster nicht mehr gebaut wird (Schutz gegen Riesenmuster);
# darueber und bei jedem Baufehler gilt der alte Weg je Wert (``_suche_einzeln``).
MUSTER_MAX_ZEICHEN = 2_000_000


class _Erkenner:
    """Werte fuer EINEN Betrachter: ``server`` (gilt fuer jeden) und ``eigen``
    (Werte mit Eigentuemer, die fuer ihn gelten) – je Menge, Muster."""
    __slots__ = ("server", "eigen", "m_server", "m_eigen", "l_server", "l_eigen")

    def __init__(self, server: frozenset, eigen: frozenset):
        self.server, self.eigen = server, eigen
        self.m_server = _muster_fuer(server)
        self.m_eigen = _muster_fuer(eigen)
        # laengster Wert je Menge: so weit liest ein Suchfenster ueber seine Grenze
        self.l_server = max(map(len, server), default=0)
        self.l_eigen = max(map(len, eigen), default=0)


def _baum_bauen(werte) -> dict:
    wurzel: dict = {}
    for w in werte:
        k = wurzel
        for c in w:
            k = k.setdefault(c, {})
        k[""] = True
    return wurzel


def _baum_regex(knoten: dict, letztes: str) -> str:
    """Regex fuer einen Knoten des Praefixbaums. Laengere Fortsetzungen stehen VOR
    dem Ende hier – so gewinnt bei gleichem Anfang der laengste Wert, der an einer
    Wortgrenze endet (wie frueher "laengere zuerst")."""
    teile = []
    for c in sorted(k for k in knoten if k):
        s, k = c, knoten[c]
        while len(k) == 1 and "" not in k:      # Kette ohne Abzweig zusammenfassen
            (c2, k), = k.items()
            s += c2
        teile.append(re.escape(s) + _baum_regex(k, s[-1]))
    if "" in knoten:
        # Endet der Wert mit Buchstabe/Ziffer, darf dahinter keiner stehen
        teile.append(r"(?![^\W_])" if letztes.isalnum() else "")
    if len(teile) == 1:
        return teile[0]
    return "(?:" + "|".join(teile) + ")"


def _muster_fuer(werte: frozenset):
    """EIN Muster fuer alle Werte (Wortgrenzen wie ``_an_wortgrenze``:
    ``[^\\W_]`` ist in Python genau ``str.isalnum``). ``None`` = keine Werte,
    ``False`` = nicht baubar (dann ``_suche_einzeln``)."""
    if not werte:
        return None
    if werte in _muster_cache:
        return _muster_cache[werte]
    muster = False                               # False = nicht baubar
    if sum(len(w) for w in werte) <= MUSTER_MAX_ZEICHEN:
        try:
            vorn = [w for w in werte if w[0].isalnum()]
            sonst = [w for w in werte if not w[0].isalnum()]
            alt = []
            if vorn:
                alt.append(r"(?<![^\W_])" + _baum_regex(_baum_bauen(vorn), ""))
            if sonst:
                alt.append(_baum_regex(_baum_bauen(sonst), ""))
            muster = re.compile("|".join(alt))
        except (RecursionError, re.error, OverflowError, MemoryError):
            muster = False
    if len(_muster_cache) >= _CACHE_MAX:
        _muster_cache.clear()
    _muster_cache[werte] = muster
    return muster


def _erkenner(betrachter) -> _Erkenner:
    """Erkenner fuer diesen Betrachter: Server-Geheimnisse immer, Werte mit
    Eigentuemer nur fuer ihn selbst (bei ``ALLE``: alle). Gecacht ueber den Stand
    der Anmeldungen und die (gecachte) settings-Menge."""
    settings = _settings_werte()
    with _lock:
        stand = _stand
    schluessel = ("\0ALLE" if betrachter is ALLE else betrachter, stand, settings)
    erk = _erk_cache.get(schluessel)
    if erk is not None:
        return erk
    with _lock:
        paare = list(_bekannt)
    server = frozenset({w for e, _b, w in paare if not e} | settings)
    if betrachter is ALLE:
        eigen = frozenset({w for e, _b, w in paare if e}) - server
    else:
        eigen = frozenset({w for e, _b, w in paare if e and betrachter and e == betrachter}) - server
    erk = _Erkenner(server, eigen)
    if len(_erk_cache) >= _CACHE_MAX:
        _erk_cache.clear()
    _erk_cache[schluessel] = erk
    return erk


def _alle_bekannten(betrachter=ALLE) -> list[str]:
    """Hinterlegte Werte, die fuer diesen Betrachter gelten (laengere zuerst).
    Nur noch Auskunft – die Suche selbst laeuft ueber ``_erkenner``."""
    erk = _erkenner(betrachter)
    return sorted(erk.server | erk.eigen, key=len, reverse=True)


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


def _suche_einzeln(text: str, werte, roh: list) -> int:
    """Alter Weg (je Wert ``str.find``) – nur, wenn kein Muster baubar war."""
    n = 0
    for w in sorted(werte, key=len, reverse=True):
        if w in text:
            i = text.find(w)
            while i >= 0:
                # Auch ueberlappende Fundstellen ("2#a2#a2" fuer "2#a2") – wie das Muster
                if _an_wortgrenze(text, i, i + len(w)):
                    roh.append((i, i + len(w), "hinterlegt"))
                    n += 1
                i = text.find(w, i + 1)
    return n


def _suche(text: str, muster, werte, roh: list, laengste: int = SERVER_WERT_MAX) -> int:
    """Alle Fundstellen hinterlegter Werte (auch ueberlappende: nach jedem Fund
    geht es eine Stelle weiter, ``treffer`` fasst Ueberlappungen zusammen).
    Rueckgabe: Anzahl."""
    if not werte:
        return 0
    if not muster:
        return _suche_einzeln(text, werte, roh)
    # Fensterweise (Befund R2): ein Suchlauf ohne Fund ueber den ganzen Text ist
    # EIN C-Aufruf und haelt den GIL; je Fenster hoechstens STUECK Zeichen plus
    # ``laengste`` (ein Fund, der vor der Grenze beginnt, endet vor
    # ``ende`` – die Wortgrenzen-Vorausschau sieht dahinter noch ein Zeichen).
    n_text = len(text)
    stueck = _regeln.STUECK
    n, pos = 0, 0
    while pos < n_text:
        grenze = min(pos + stueck, n_text)
        ende = min(grenze + laengste + 1, n_text)
        m = muster.search(text, pos, ende)
        if m is None or m.start() >= grenze:
            pos = grenze
            continue
        # Die Wortgrenzen traegt das Muster selbst (``_baum_regex``)
        a, e = m.span()
        roh.append((a, e, "hinterlegt"))
        n += 1
        pos = a + 1
    return n


# Kennwort-Sonderzeichen als Vorfilter der Form-Regel: ein Text ohne eines davon
# hat kein kennwortartiges Wort (``_kennwortartig`` verlangt es) – exakt, nicht
# geschaetzt. Bewusst ZUSAETZLICH zur Pflicht im Wort: der Filter sieht den ganzen
# Text, die Pflicht in ``_kennwortartig`` jedes einzelne Wort.
_FORM_SONDER_RE = re.compile("[" + re.escape("".join(sorted(_FORM_SONDER))) + "]")
# Kuerzer als das kuerzeste moegliche Geheimnis (hinterlegt, Form, Muster laut
# Syntaxbaum): nichts zu suchen. Ohne Angabe der Regeln 0 = nichts ueberspringen.
_MIN_TEXT = min(MIN_LAENGE, FORM_MIN, getattr(_regeln, "GEHEIMNIS_MIN_LAENGE", 0))


def _treffer(text: str, b, erk: _Erkenner) -> tuple:
    """(Bereiche, Anzahl Treffer von Server-Geheimnissen) – ohne Seiteneffekt."""
    if len(text) < _MIN_TEXT:
        return [], 0
    roh: list[tuple[int, int, str]] = []
    n_server = _hinterlegte(text, erk, roh)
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
    if _FORM_SONDER_RE.search(text):
        for a, e in _form_treffer(text):
            roh.append((a, e, "form"))
    return _zusammenfassen(roh), n_server


def _zusammenfassen(roh: list) -> list:
    """Bereiche sortieren und Ueberlappungen vereinen."""
    if not roh:
        return []
    roh.sort(key=lambda b: (b[0], -(b[1] - b[0])))
    aus: list[tuple[int, int, str]] = []
    for a, e, art in roh:
        if aus and a < aus[-1][1]:
            if e > aus[-1][1]:
                aus[-1] = (aus[-1][0], e, aus[-1][2])
            continue
        aus.append((a, e, art))
    return aus


def _treffer_daten(text: str, b, erk: _Erkenner) -> tuple:
    """Wie ``_treffer`` fuer Binaerdaten (``ist_daten``): nur HINTERLEGTE Werte.
    Muster (Token-Formen) traefen im base64 zufaellig und zerstoerten das Bild,
    ein hinterlegter Wert an einer Wortgrenze (eigene Zeile, hinter "+" oder
    "/") tut das praktisch nie – und bis R5 ging er in einer solchen
    Zeichenkette ungeprueft hinaus."""
    if len(text) < _MIN_TEXT:
        return [], 0
    roh: list[tuple[int, int, str]] = []
    n_server = _hinterlegte(text, erk, roh)
    return _zusammenfassen(roh), n_server


def _hinterlegte(text: str, erk: _Erkenner, roh: list) -> int:
    """Hinterlegte Werte (Server und eigene) – EINE Stelle fuer beide Wege
    (``_treffer`` und ``_treffer_daten``). Rueckgabe: Anzahl Server-Treffer."""
    n_server = _suche(text, erk.m_server, erk.server, roh, erk.l_server)
    _suche(text, erk.m_eigen, erk.eigen, roh, erk.l_eigen)
    return n_server


def treffer(text: str, betrachter=None) -> list[tuple[int, int, str]]:
    """Bereiche (start, ende, art) aller Geheimnisse in ``text``, ueberlappungsfrei.
    ``betrachter``: wer das Ergebnis sieht (``None`` = aus dem Kontext)."""
    if not isinstance(text, str) or not text:
        return []
    b = _betrachter(betrachter)
    aus, n_server = _treffer(text, b, _erkenner(b))
    _orakel_pruefen(b, "pruefung", n_server)
    return aus


def _ersetzen(text: str, bereiche) -> str:
    teile, pos = [], 0
    for a, e, _art in bereiche:
        teile.append(text[pos:a])
        teile.append(MARKE)
        pos = e
    teile.append(text[pos:])
    return "".join(teile)


def schwaerzen(text, kanal: str = "", betrachter=None, daten: bool = False) -> tuple:
    """(geschwaerzter Text, Anzahl). Nicht-Text kommt unveraendert zurueck.
    ``daten=True``: ist der Text Binaerdaten (``ist_daten``), gelten nur die
    hinterlegten Werte (``_treffer_daten``) – fuer Werkzeugergebnisse."""
    if not isinstance(text, str) or not text:
        return text, 0
    b = _betrachter(betrachter)
    if daten and ist_daten(text):
        bereiche, n_server = _treffer_daten(text, b, _erkenner(b))
    else:
        bereiche, n_server = _treffer(text, b, _erkenner(b))
    _orakel_pruefen(b, kanal or "text", n_server)
    if not bereiche:
        return text, 0
    if kanal:
        melden(kanal, len(bereiche), sorted({x[2] for x in bereiche}))
    return _ersetzen(text, bereiche), len(bereiche)


def text(t, kanal: str = "", betrachter=None):
    """Kurzform: nur der geschwaerzte Text."""
    return schwaerzen(t, kanal, betrachter)[0]


_DATEN_PRUEFLAENGE = 4096
# Befund Mythos 5.2 Q13 (2026-12-14): bis dahin galt JEDE Zeichenkette mit
# "data:" am Anfang als Binaerdaten (auch ein Werkzeugergebnis "data: Kennwort: …"),
# und bei langen Zeichenketten wurden nur die ersten 4.096 Zeichen angesehen – Text
# dahinter ging ungeprueft hinaus. Jetzt muss die GANZE Zeichenkette passen.
# Kopf einer data:-Adresse bzw. eines Werkzeugbilds. Der Kopf endet am ERSTEN ","
# bzw. "|" (beide stehen im Kopf nicht und im base64-Rumpf nicht) – Kopf und Rumpf
# lassen sich deshalb getrennt pruefen.
_DATEN_ADRESSE_KOPF = re.compile(r"data:[A-Za-z0-9.+/-]{1,64}(?:;[A-Za-z0-9.+=-]{1,64}){0,4};base64,")
_DATEN_BILD_KOPF = re.compile(r"IMAGE_BASE64:[\w./\\-]{0,255}\|")
_DATEN_RUMPF = re.compile(r"[A-Za-z0-9+/=\r\n]+")
_DATEN_PRAEFIX = re.compile(r"[A-Za-z0-9_./;-]{1,40}[:,]")
_BASE64 = re.compile(r"[A-Za-z0-9+/=_\-\r\n]+")
# Stueckweise geprueft (Befund R2): ein fullmatch ueber 64 MB ist EIN Aufruf,
# der den GIL haelt
_DATEN_STUECK = 1024 * 1024


def _nur(muster: re.Pattern, s: str, ab: int) -> bool:
    """Besteht ``s[ab:]`` ganz aus Zeichen von ``muster`` (leer = ja)?"""
    n = len(s)
    for i in range(ab, n, _DATEN_STUECK):
        if not muster.fullmatch(s, i, min(n, i + _DATEN_STUECK)):
            return False
    return True


def ist_daten(s: str) -> bool:
    """Binaerdaten als Text (base64-Bild, Audio, data:-Adresse): kein Lesetext.
    Ein Token-Muster (``AKIA…``) traefe darin zufaellig und zerstoerte das Bild.
    Nur, wenn die GANZE Zeichenkette aus Kopf und base64 besteht (Q13)."""
    if s.startswith("data:"):
        m = _DATEN_ADRESSE_KOPF.match(s)
        return bool(m) and _nur(_DATEN_RUMPF, s, m.end())
    if s.startswith("IMAGE_BASE64:"):
        m = _DATEN_BILD_KOPF.match(s)
        return bool(m) and m.end() < len(s) and _nur(_DATEN_RUMPF, s, m.end())
    if len(s) <= _DATEN_PRUEFLAENGE:
        return False
    # Kurzes Praefix ("png,") darf davor stehen, danach NUR base64-Zeichen bis
    # zum Ende – minifiziertes JSON ohne Leerzeichen ist Lesetext.
    m = _DATEN_PRAEFIX.match(s)
    ab = m.end() if m else 0
    return ab < len(s) and _nur(_BASE64, s, ab) and _zeilen_wie_daten(s, ab)


# Befund R5 (Rest von Q13): eine Zeichenkette ueber 4.096 Zeichen nur aus
# Buchstaben, Ziffern, "+/=_-" und Zeilenumbruechen galt als Binaerdaten – auch
# eine Liste kurzer Zeilen (Wortliste, Kennwortliste). Umgebrochenes base64
# (MIME 76, PEM 64) hat volle Zeilen; nur die LETZTE darf kuerzer sein.
DATEN_ZEILE_MIN = 60


def _zeilen_wie_daten(s: str, ab: int) -> bool:
    """Jede Zeile ausser der letzten mindestens ``DATEN_ZEILE_MIN`` Zeichen
    (ohne "\r"); eine einzige Zeile ist immer recht. Leere Zeilen am Ende
    zaehlen nicht."""
    ende = len(s)
    while ende > ab and s[ende - 1] in "\r\n":
        ende -= 1
    pos = ab
    while True:
        nl = s.find("\n", pos, ende)
        if nl < 0:
            return True
        laenge = nl - pos - (1 if nl > pos and s[nl - 1] == "\r" else 0)
        if laenge < DATEN_ZEILE_MIN:
            return False
        pos = nl + 1


# Tiefer verschachtelt wird nicht geprueft, sondern ersetzt (Q13: vorher ging
# alles ab Ebene 31 ungeprueft hinaus).
MAX_TIEFE = 30


def baum(obj, kanal: str = "", _tiefe: int = 0, betrachter=None):
    """(Kopie mit allen Zeichenketten geschwaerzt, Anzahl) – fuer Werkzeugargumente, JSON.
    Auch die SCHLUESSEL von dicts (Q13: ``{"Kennwort: X": 1}``). Was tiefer als
    ``MAX_TIEFE`` liegt, wird als Ganzes durch ``MARKE`` ersetzt.
    Betrachter und Erkenner werden EINMAL je Baum bestimmt (Befund 8), gleiche
    Zeichenketten (Schluessel jeder Zeile einer Liste) nur einmal geprueft."""
    b = _betrachter(betrachter)
    zustand = {"erk": _erkenner(b), "b": b, "memo": {}, "server": 0}
    neu, n = _baum(obj, _tiefe, zustand)
    _orakel_pruefen(b, kanal or "baum", zustand["server"])
    if n and kanal:
        melden(kanal, n, ["text" if isinstance(obj, str) else "baum"])
    return neu, n


def _baum_text(s: str, z: dict) -> tuple:
    memo = z["memo"]
    if s in memo:
        return memo[s]
    if ist_daten(s):
        bereiche, n_server = _treffer_daten(s, z["b"], z["erk"])
    else:
        bereiche, n_server = _treffer(s, z["b"], z["erk"])
    z["server"] += n_server
    erg = (_ersetzen(s, bereiche), len(bereiche)) if bereiche else (s, 0)
    memo[s] = erg
    return erg


def _baum(obj, tiefe: int, z: dict):
    if tiefe > MAX_TIEFE:
        if isinstance(obj, (str, dict, list, tuple)):
            return MARKE, 1
        return obj, 0
    if isinstance(obj, str):
        return _baum_text(obj, z)
    if isinstance(obj, dict):
        neu, n = {}, 0
        for k, v in obj.items():
            if isinstance(k, str):
                k, m = _baum_text(k, z)
                n += m
            neu[k], m = _baum(v, tiefe + 1, z)
            n += m
        return neu, n
    if isinstance(obj, (list, tuple)):
        neu_l, n = [], 0
        for v in obj:
            x, m = _baum(v, tiefe + 1, z)
            neu_l.append(x)
            n += m
        return (type(obj)(neu_l) if isinstance(obj, tuple) else neu_l), n
    return obj, 0


def enthaelt(t, betrachter=None) -> bool:
    if not isinstance(t, str) or not t:
        return False
    b = _betrachter(betrachter)
    bereiche, n_server = _treffer(t, b, _erkenner(b))
    _orakel_pruefen(b, "pruefung", n_server)
    return bool(bereiche)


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


# ── Server-Geheimnis im Echo an einen Benutzer (Befund 13) ──────────────────
# Befund 13 (Review 2026-12-20): Server-Geheimnisse (settings.json, Kennwoerter
# der Netzwerk-Freigaben) werden fuer JEDEN Betrachter geschwaerzt – richtig, sie
# koennen in Modell- und Werkzeugausgaben stehen. Damit bleibt aber das Orakel aus
# Q10a fuer sie offen: wer eine Kandidatenliste ueber eine Route schickt, die
# Eingaben zurueckgibt, erkennt an der Marke das AD-Bind- oder Freigabe-Kennwort.
# Die Schwaerzung abzuschalten waere schlimmer (Abfluss). Deshalb ERKENNEN und
# MELDEN: trifft ein Server-Geheimnis in einer Ausgabe an einen feststellbaren
# Betrachter (nicht ``ALLE`` – dort sieht kein Benutzer zurueck), steht das als
# Sicherheitsereignis im Protokoll – je Betrachter hoechstens einmal je
# ``ORAKEL_FENSTER_S`` mit Zaehler der unterdrueckten. Ab ``ORAKEL_HAEUFUNG``
# Ausgaben im Fenster zusaetzlich als WEICHER Verstoss (``escalate=False``: in der
# Oberflaeche sichtbar, sperrt NIE und zaehlt nicht zur Auto-Sperre) – ein
# Administrator kann sich ein Server-Geheimnis rechtmaessig ansehen, und eine
# Kontosperre aus einer Schwaerzung waere ein Weg, fremde Konten zu sperren.
# Nur Metadaten: Betrachter, Kanal, Anzahl, Art – NIE der Wert, nie ein Hash.
# Admin-Merkmal: ueber ``wissen_rechte.ist_admin`` (von main.py eingerichtet,
# fail-closed), nur aus ``sys.modules`` – dlp importiert main.py nie; ohne
# Einrichtung steht ``admin: None``. Gemeldet wird fuer Admins trotzdem (sichtbar
# gekennzeichnet), eskaliert nur fuer Nicht-Admins.
ORAKEL_FENSTER_S = 600.0
ORAKEL_HAEUFUNG = 3
_orakel: dict = {}      # Betrachter -> {"start", "ausgaben", "treffer", "gemeldet", "unterdrueckt", "eskaliert"}


def _ist_admin(betrachter: str):
    """True/False laut wissen_rechte, None = nicht feststellbar."""
    try:
        import sys as _sys
        wr = _sys.modules.get("backend.wissen_rechte")
        if wr is None or not wr.eingerichtet():
            return None
        return bool(wr.ist_admin(betrachter))
    except Exception:  # noqa: BLE001
        return None


def _orakel_pruefen(b, kanal: str, n_server: int) -> None:
    """Treffer von Server-Geheimnissen in EINER Ausgabe an Betrachter ``b``
    vermerken (gedrosselt). ``ALLE`` = kein Benutzer sieht zurueck: nichts."""
    if not n_server or b is ALLE:
        return
    wer = str(b or "")
    jetzt = time.monotonic()
    melden_jetzt = eskalieren = False
    with _lock:
        z = _orakel.get(wer)
        if z is None:
            z = {"start": jetzt, "ausgaben": 0, "treffer": 0, "gemeldet": None,
                 "unterdrueckt": 0, "eskaliert": False}
            _orakel[wer] = z
            if len(_orakel) > 1000:      # Speicher begrenzen: aelteste Fenster weg
                for k in sorted(_orakel, key=lambda k: _orakel[k]["start"])[:500]:
                    if k != wer:
                        _orakel.pop(k, None)
        elif jetzt - z["start"] > ORAKEL_FENSTER_S:
            # Neues Fenster fuer die Haeufung; der Zaehler der unterdrueckten
            # Ausgaben bleibt bis zur naechsten Meldung stehen
            z.update(start=jetzt, ausgaben=0, treffer=0, eskaliert=False)
        z["ausgaben"] += 1
        z["treffer"] += n_server
        if z["gemeldet"] is None or jetzt - z["gemeldet"] >= ORAKEL_FENSTER_S:
            melden_jetzt = True
            unterdrueckt, z["unterdrueckt"], z["gemeldet"] = z["unterdrueckt"], 0, jetzt
        else:
            z["unterdrueckt"] += 1
        if z["ausgaben"] >= ORAKEL_HAEUFUNG and not z["eskaliert"]:
            eskalieren, z["eskaliert"] = True, True
        ausgaben, gesamt = z["ausgaben"], z["treffer"]
    if not (melden_jetzt or eskalieren):
        return
    admin = _ist_admin(wer) if wer else False
    try:
        from backend import sicherheits_log
        sicherheits_log.ereignis(
            "dlp_server_geheimnis_echo", benutzer=wer or "(nicht angemeldet)",
            ergebnis="haeufung" if eskalieren else "vermerkt", kanal=str(kanal)[:80],
            anzahl=n_server, geheimnis_art="server", ausgaben_im_fenster=ausgaben,
            treffer_im_fenster=gesamt, unterdrueckt=unterdrueckt if melden_jetzt else None,
            admin=admin)
    except Exception:  # noqa: BLE001 - die Schwaerzung haengt nicht am Protokoll
        pass
    if eskalieren and admin is not True:
        try:
            import sys as _sys
            sg = _sys.modules.get("backend.security_guard")
            if sg is not None:
                sg.record_violation(wer or "(nicht angemeldet)", str(kanal)[:80], "dlp-orakel",
                                    detail="%d Ausgaben mit Server-Geheimnis in %d min"
                                    % (ausgaben, int(ORAKEL_FENSTER_S // 60)),
                                    escalate=False, marke="dlp:server-geheimnis")
        except Exception:  # noqa: BLE001
            pass


def _zuruecksetzen_fuer_test() -> None:
    global _settings_cache, _stand
    with _lock:
        _bekannt.clear()
        _letzte_meldung.clear()
        _orakel.clear()
        _stand += 1
    _erk_cache.clear()
    _muster_cache.clear()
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
# Befund 8 (2026-12-20): bis dahin 8 MB – eine Antwort von 1,3 MB hielt den Loop
# ueber eine Sekunde (mit 2000 hinterlegten Werten 40 s) fuer ALLE Benutzer an.
# Die Schwaerzung kostet grob linear in der Groesse; unter 64 KB bleibt sie im
# Loop bei wenigen Millisekunden, darueber zahlt sich der Thread-Wechsel aus.
ANTWORT_MAX = 64 * 1024
ANTWORT_HART = 64 * 1024 * 1024


def umfang(obj, grenze: int = ANTWORT_MAX) -> int:
    """Groesse eines JSON-Baums fuer die Wahl Schleife/Thread: Zeichen aller
    Zeichenketten (auch Schluessel) plus ein Zeichen je Element. Die Zaehlung
    endet, sobald ``grenze`` ueberschritten ist (ohne Rekursion)."""
    n, stapel = 0, [obj]
    while stapel:
        o = stapel.pop()
        if isinstance(o, str):
            n += len(o)
        elif isinstance(o, dict):
            n += len(o)
            stapel.extend(o.keys())
            stapel.extend(o.values())
        elif isinstance(o, (list, tuple)):
            n += len(o)
            stapel.extend(o)
        if n > grenze:
            break
    return n
ZURUECKGEHALTEN = "Antwort zurückgehalten (Data Loss Protection)."


def _pfad_kurz(pfad: str) -> str:
    """Pfad fuers Protokoll: Kennungen und Zahlen durch "…" ersetzt."""
    return re.sub(r"/[0-9a-f-]{8,}|/\d+", "/…", str(pfad or ""))[:80]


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
    b = _betrachter(betrachter)
    z = {"erk": _erkenner(b), "b": b, "memo": {}, "server": 0}
    neu, n = _baum(daten, 0, z)
    _orakel_pruefen(b, "http:" + _pfad_kurz(pfad), z["server"])
    if not n:
        return None
    melden("http:" + _pfad_kurz(pfad), n, ["antwort"])
    return json.dumps(neu, ensure_ascii=False).encode("utf-8")
