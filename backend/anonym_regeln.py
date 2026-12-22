"""Anonymisierer: regelbasierte Erkennung (nur Standardbibliothek).

WAS DAS IST
===========
Der deterministische Teil der Erkennung fuer ``backend/anonymisierer.py``:
Geheimnisse, Kontaktangaben, Finanzdaten und deutsche Kennnummern. Namen
findet dieser Teil NUR ueber eine Anrede ("Herr Mueller", "Patientin: Anna
Schulz") – den Rest liefern Presidio/GLiNER im Hilfsprozess. Fehlen diese,
laeuft dieser Teil allein weiter.

WARUM PRUEFZIFFERN
==================
Eine 11-stellige Zahl ist meist eine Bestellnummer, keine Steuer-ID. Wo es
eine Pruefziffer gibt (IBAN, Kreditkarte, Steuer-ID, KVNR, SV-Nummer), wird
sie gerechnet; wo es keine gibt (Ausweis, BIC, Geburtsdatum), braucht der
Treffer ein Stichwort in der Naehe. Ein falsch maskierter Wert kostet die
Antwortqualitaet, ein durchgelassener den Datenschutz – Stichwort-Pflicht nur
dort, wo das Muster allein zu viel trifft.

TREFFER: ``Treffer(start, ende, art)``; die Kategorie liefert ``KATEGORIE``.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

# ── Stueckweise Suche (Befund R2, 2026-12-21) ───────────────────────────────
# Ein Suchlauf des re-Moduls gibt den GIL nicht ab: ``finditer`` ueber 32 MB ohne
# Treffer ist EIN C-Aufruf, und waehrend dessen steht die Ereignisschleife – auch
# wenn die DLP in einem Thread laeuft (gemessen 43,6 s Stillstand). Lange Texte
# werden deshalb in Fenstern von ``STUECK`` Zeichen durchsucht; zwischen zwei
# Fenstern kann der Interpreter umschalten. Jedes Fenster liest ``UEBERLAPP``
# Zeichen ueber seine Grenze hinaus, damit ein Treffer, der kurz davor beginnt,
# ganz gesehen wird; angenommen werden nur Treffer, die VOR der Grenze beginnen.
# Rueckschau, ``\b`` und ``^`` sehen auch den Text vor dem Fenster (``pos`` ist
# kein Abschneiden). Reicht ein Treffer bis ans Fensterende (offener Quantor: ein
# langer Wert, ein langes JWT), wird er an seinem Anfang ohne Fenster neu gelesen.
# GRENZEN: ein Treffer, der erst mehr als ``UEBERLAPP`` Zeichen nach seinem Anfang
# BESTAETIGT ist (Stichwort, > 16.000 Leerzeichen, dann der Wert), wird in einem
# langen Text nicht gefunden – im ganzen gelesenen Text haette er getroffen; und
# ein Treffer endet spaetestens ``NEU_LESEN_MAX`` Zeichen nach seinem Anfang.
STUECK = 128 * 1024
UEBERLAPP = 16 * 1024
# Neulesen ohne Fenster hoechstens so weit: ein Wert von 32 MB aus "&" waere sonst
# ein Aufruf von 2 s. Ein Treffer, der auch hier noch nicht zu Ende ist, gilt bis
# dorthin – den Rest liest das naechste Fenster als gewoehnlichen Text (ein
# "Wert" ueber 1 MB ohne Leerzeichen ist kein Kennwort mehr).
NEU_LESEN_MAX = 1024 * 1024
# Rueckschau-/Vorausschau-Rand am Fensterende: so nah am Ende wird neu gelesen
_RAND = 64


def alle_treffer(muster: re.Pattern, text: str):
    """Wie ``muster.finditer(text)``, aber stueckweise (siehe oben)."""
    n = len(text)
    if n <= STUECK + UEBERLAPP:
        yield from muster.finditer(text)
        return
    pos = 0
    while pos < n:
        grenze = min(pos + STUECK, n)
        ende = min(grenze + UEBERLAPP, n)
        weiter = grenze
        for m in muster.finditer(text, pos, ende):
            if m.start() >= grenze:
                break
            if ende < n and m.end() + _RAND >= ende:
                # Am Fensterende abgeschnitten (oder Vorausschau ins Leere):
                # ohne Fenster neu lesen, danach hinter dem Treffer weiter
                voll = muster.match(text, m.start(), min(n, m.start() + NEU_LESEN_MAX))
                if voll is not None:
                    yield voll
                weiter = max(voll.end() if voll is not None else 0, m.start() + 1)
                break
            yield m
            weiter = max(weiter, m.end())
        pos = weiter


# Art -> Kategorie. Die Kategorien schaltet der Administrator einzeln.
KATEGORIE = {
    "GEHEIMNIS": "geheimnis",
    "PERSON": "person",
    "EMAIL": "kontakt",
    "TELEFON": "kontakt",
    "ADRESSE": "kontakt",
    "GEBURTSDATUM": "kontakt",
    "IBAN": "finanz",
    "BIC": "finanz",
    "KREDITKARTE": "finanz",
    "STEUER_ID": "finanz",
    "SV_NUMMER": "finanz",
    "KV_NUMMER": "finanz",
    "AUSWEIS": "finanz",
}
KATEGORIEN = ("geheimnis", "person", "kontakt", "finanz")

# Vorrang bei Ueberlappung (gleich lang): kleinere Zahl gewinnt.
_RANG = {"geheimnis": 0, "finanz": 1, "kontakt": 2, "person": 3}


@dataclass(frozen=True)
class Treffer:
    start: int
    ende: int
    art: str

    @property
    def kategorie(self) -> str:
        return KATEGORIE.get(self.art, "person")


# ── Pruefziffern ────────────────────────────────────────────────────────────

def iban_gueltig(roh: str) -> bool:
    s = re.sub(r"\s", "", roh).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    s = s[4:] + s[:4]
    zahl = "".join(str(int(c, 36)) for c in s)
    return int(zahl) % 97 == 1


def luhn_gueltig(roh: str) -> bool:
    ziffern = [int(c) for c in roh if c.isdigit()]
    if not 13 <= len(ziffern) <= 19:
        return False
    summe = 0
    for i, d in enumerate(reversed(ziffern)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        summe += d
    return summe % 10 == 0


def steuer_id_gueltig(roh: str) -> bool:
    """Steuerliche Identifikationsnummer, ISO 7064 MOD 11,10."""
    z = re.sub(r"\s", "", roh)
    if not re.fullmatch(r"[1-9]\d{10}", z):
        return False
    produkt = 10
    for c in z[:10]:
        summe = (int(c) + produkt) % 10
        if summe == 0:
            summe = 10
        produkt = (summe * 2) % 11
    pruef = 11 - produkt
    if pruef == 10:
        pruef = 0
    return pruef == int(z[10])


def _quersumme(n: int) -> int:
    return sum(int(c) for c in str(n))


def kvnr_gueltig(roh: str) -> bool:
    """Krankenversichertennummer: Buchstabe + 8 Ziffern + Pruefziffer."""
    z = roh.strip().upper()
    if not re.fullmatch(r"[A-Z]\d{9}", z):
        return False
    folge = "%02d" % (ord(z[0]) - 64) + z[1:9]
    summe = sum(_quersumme(int(c) * (1 if i % 2 == 0 else 2)) for i, c in enumerate(folge))
    return summe % 10 == int(z[9])


def sv_nummer_gueltig(roh: str) -> bool:
    """Rentenversicherungsnummer: BB TTMMJJ A SS P."""
    z = re.sub(r"\s", "", roh).upper()
    m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})(\d{2})([A-Z])(\d{2})(\d)", z)
    if not m:
        return False
    tag, monat = int(m.group(2)), int(m.group(3))
    if not (1 <= tag <= 31 or 51 <= tag <= 81) or not 1 <= monat <= 12:
        return False
    folge = z[:8] + "%02d" % (ord(m.group(5)) - 64) + m.group(6)
    gewichte = (2, 1, 2, 5, 7, 1, 2, 1, 2, 1, 2, 1)
    summe = sum(_quersumme(int(c) * g) for c, g in zip(folge, gewichte))
    return summe % 10 == int(m.group(7))


# ── Muster ──────────────────────────────────────────────────────────────────

# LAUFZEIT (Befund Mythos 5.2, Q1, 2026-12-14 – nach N2, P1/P4/P13 zum dritten Mal):
# die DLP laeuft synchron ueber jede API-Antwort, jede WebSocket-Nachricht und jedes
# Werkzeugergebnis und haelt dabei den GIL – ein quadratisches Muster legt den ganzen
# Dienst still (448 KB "-----BEGIN PRIVATE KEY-----" ohne END = 60 s). Regeln fuer
# jedes Muster hier, geprueft in tests/test_anonym_regeln_laufzeit.py ueber ALLE
# Muster dieses Moduls:
#   * kein offener Quantor, der an JEDER Stelle eines Laufs neu ansetzt und bis zu
#     dessen Ende liest – Beginn per Rueckschau auf den Laufanfang binden oder deckeln;
#   * nie zwei Leerraum-Quantoren hintereinander mit optionalem Zeichen dazwischen
#     (``\s*[:=]?\s*`` probiert jede Aufteilung eines Leerraums: quadratisch),
#     sondern ``\s*(?:[:=]\s*)?``;
#   * Bloecke mit Anfangs- und Endmarke (Schluessel) per str.find, nicht per ``+?``.

# Geheimnisse mit bekanntem Praefix (Auswahl nach dem Regelsatz von gitleaks,
# MIT-Lizenz). Der GANZE Treffer ist das Geheimnis. Private Schluessel stehen
# NICHT hier, sondern in ``schluesselbloecke`` (Q1).
_GEHEIM_PRAEFIX = re.compile(
    r"\bAKIA[0-9A-Z]{16}\b"
    r"|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{60,}\b"
    r"|\bglpat-[A-Za-z0-9_\-]{20,}\b"
    r"|\bxox[abposr]-[A-Za-z0-9\-]{10,}\b"
    r"|\bsk-(?:ant-|proj-|live-)?[A-Za-z0-9_\-]{20,}\b"
    r"|\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b"
    r"|\bAIza[0-9A-Za-z_\-]{35}\b"
    # JWT: nur am Anfang eines Laufs (Q1: "eyJaaaaaaaa-" x 16.000 setzte an jedem
    # "eyJ" neu an und las bis zum Ende – 3,3 s)
    r"|(?<![\w\-])eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"
)
# Schluessel=Wert: maskiert wird nur der WERT (Gruppe "w"), Trenner in Gruppe "t".
# Befund Mythos 5.2 Q13 (2026-12-14): uebliche Schreibweisen gingen im Klartext
# durch – "**Kennwort:** W" (Markdown), "| Kennwort | W |" (Tabelle),
# "Kennwort (neu): W" (Zusatz in Klammern), "The password is W". Zwischen Stichwort
# und Trenner stehen deshalb Auszeichnungszeichen und EIN kurzer Klammerzusatz,
# hinter dem Trenner nochmals Auszeichnungszeichen. Alle Quantoren gedeckelt
# (LAUFZEIT oben); die zwei ``\s*`` trennt der Pflicht-Trenner.
# Grenze um das Stichwort: kein Buchstabe und keine Ziffer, der Unterstrich zaehlt
# NICHT als Wortzeichen – sonst fielen "__password__ = W", "db_password = W",
# "MYSQL_PWD=W" durch (``\b`` sieht im Unterstrich ein Wortzeichen). Dazu die
# Umgebungsvariablen, deren Name das Stichwort ohne Trenner traegt.
# Unquotierter Wert: Zeichen ausser Leerraum/Trennern, "<" nur ohne folgendes Tag,
# "&" nur ohne folgende Entitaet. POSSESSIV (Befund R2, 2026-12-21): die fruehere
# Form "(?:[^…]|<(?!…)|&(?!…)){3,}" legte je Zeichen einen Rueckweg-Eintrag an –
# ein Wert von 32 MB brauchte 16,8 s in EINEM Aufruf (GIL gehalten). Possessiv
# gibt es keinen Rueckweg (der Wert endet ohnehin am ersten fremden Zeichen), die
# Mindestlaenge 3 prueft die Vorausschau davor: 32 MB in 0,5 s.
_WERT_UNQUOTIERT = (r"(?=(?:[^\s\"',;<&]|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};)){3})"
                    r"(?:[^\s\"',;<&]++|<(?![A-Za-z/!?])|&(?![#A-Za-z0-9]{1,32};))++")
_GEHEIM_SCHLUESSEL = re.compile(
    r"(?i)(?<![^\W_])(?:passwor[dt]|kennwort|passwd|pwd|pw|pass|passphrase|secret|geheimnis|"
    r"client[_-]?secret|api[_-]?key|apikey|access[_-]?key|auth[_-]?token|token|"
    r"private[_-]?key|pin|pgpassword|sshpass|smbpass)(?![^\W_])"
    r"[\"'*_`~]{0,4}(?:[ \t]{1,3}\([^()\n]{1,24}\))?[\"'*_`~]{0,4}"
    r"(?:\s*(?P<t>[:=|]|=>|->|\u2192|[\u2013\u2014]"
    r"|(?:\bist\b|\bis\b|\blautet\b|\bhei(?:\u00df|ss)t\b)(?:[ \t]{0,3}:)?)"
    r"|[ ]{0,3}(?P<tab>\t))[*_`~]{0,4}\s*"
    r"(?P<w>\"[^\"\n]{3,}\"|'[^'\n]{3,}'|" + _WERT_UNQUOTIERT + ")"
)
# Der unquotierte Wert endet an Auszeichnung (2026-12-18, ausgehende HTML-Mail):
# vorher frass er "<br>Geheim99</p>" oder "&nbsp" mit – bei "Kennwort:&nbsp;W"
# blieb der Wert stehen, bei "Kennwort:<br>W</p>" zerbrach das Markup. "<" zaehlt
# nur am Anfang eines Tags/Kommentars als Ende, "&" nur am Anfang einer Entitaet
# ("Ab<3" und "a&b" bleiben Werte). Je Zeichen hoechstens 33 Schritte Vorausschau
# – das Muster laeuft weiter linear (LAUFZEIT oben).
# Hinter "ist"/"is" steht oft eine Aussage statt eines Werts ("Kennwort ist
# abgelaufen", "password is incorrect") – dort gilt nur ein Wert, der mehr als
# Kleinbuchstaben traegt (Satzzeichen am Ende zaehlen nicht).
# Befund R5: "Kennwort – W", "Kennwort<Tab>W", "Kennwort -> W" und "Das
# Kennwort heisst W" gingen durch. Gedankenstrich und "heisst" leiten ebenso oft
# eine Aussage ein ("Kennwort – bitte ändern") und gelten deshalb wie "ist";
# Pfeil und Tabulator (Tabelle aus einer Tabellenkalkulation) nehmen jeden Wert.
_AUSSAGE_TRENNER = frozenset(("ist", "is", "hei\u00dft", "heisst", "\u2013", "\u2014"))
# Kopfzeile einer Markdown-Tabelle: unter ihr steht die Trennzeile "|---|---|";
# "| Token | Anzahl |" ist eine Spaltenueberschrift, kein Wert.
_TABELLEN_TRENNZEILE = re.compile(r"[ \t]{0,8}\|?[ \t]{0,8}:?-{3,}")
# Kennwort am Schalter eines Programms – je an den Programmnamen gebunden, der
# Schalter hoechstens ``weite`` Zeichen dahinter, ohne Zeilenende, "|", ";" oder
# "&" dazwischen ("-pXYZ" heisst anderswo anderes: mkdir -p, ssh -p2222):
#   mysql & Co. -pW · sshpass -p W / -pW · ldapsearch & Co. -w W (klein – "-W"
#   fragt nach) · redis-cli -a W (bei ldapmodify heisst "-a" "hinzufuegen") ·
#   curl/wget -u benutzer:W, --user=benutzer:W · smbclient & Co. -U benutzer%W.
# ZWEISTUFIG (Befund R2, 2026-12-21): bis dahin EIN Muster je Programm
# ("prog[^\n|;&]{0,300}?(?<!\S)-u…") – linear, aber jeder Programmname probierte
# bis zu 300 Stellen: "curl " x 200.000 kostete 2,2 s je MB, "net -U a" 1,2 s, und
# ein Suchlauf gibt den GIL nicht ab. Jetzt werden Programmnamen und Schalter je
# EINMAL gesucht (``schalter_werte``) und per bisect verbunden: der naechste
# Programmname vor dem Schalter, Abstand <= ``weite``, kein Trenner dazwischen.
# Gefunden wird dabei JEDER Schalter einer Zeile (vorher nur der erste je
# Programmname: "curl -u a:x1 -u b:y2" liess y2 stehen). Die Schalter beginnen
# mit dem Literal "-" (schnelle Vorsuche), die Rueckschau "(?<!\S-)" verlangt
# davor Leerraum oder den Textanfang – wie frueher "(?<!\S)-".
_WERT = r"(?P<w>[^\s\"',;]{3,})"


@dataclass(frozen=True)
class _Schalter:
    name: str           # Gruppe in ``_SCHALTER_PROG``
    opt: re.Pattern
    weite: int


# Alle Programmnamen in EINEM Muster (ein Durchlauf statt sechs), je Programm eine
# benannte Gruppe
_SCHALTER_PROG = re.compile(
    r"(?i)\b(?:(?P<mysql>mysql(?:dump|admin|import|check)?|mariadb(?:-dump|-admin)?)"
    r"|(?P<sshpass>sshpass)"
    r"|(?P<ldap>ldap(?:search|modify|add|delete|passwd|whoami|compare|modrdn|exop))"
    r"|(?P<redis>redis-cli)"
    r"|(?P<curl>curl|wget)"
    r"|(?P<smb>smbclient|rpcclient|smbcacls|smbget|smbmap|smbtree|winexe|net))\b")
_SCHALTER_MYSQL_OPT = re.compile(r"(?i)-(?<!\S-)p" + _WERT)
_SCHALTER_SSHPASS_OPT = re.compile(r"(?i)-(?<!\S-)p[ \t]?" + _WERT)
_SCHALTER_LDAP_OPT = re.compile(r"-(?<!\S-)w[ \t]?" + _WERT)
_SCHALTER_REDIS_OPT = re.compile(r"-(?<!\S-)a[ \t]?" + _WERT)
_SCHALTER_CURL_OPT = re.compile(
    r"(?i)-(?<!\S-)(?:u|-user|-http-user)(?:[ \t]{1,3}|=)?[\"']?[^\s:\"']{1,64}:" + _WERT)
_SCHALTER_SMB_OPT = re.compile(
    r"(?i)-(?<!\S-)(?:U|-user(?:name)?)(?:[ \t]{1,3}|=)[\"']?[^\s%\"']{1,64}%" + _WERT)
_SCHALTER = (
    _Schalter("mysql", _SCHALTER_MYSQL_OPT, 200),
    _Schalter("sshpass", _SCHALTER_SSHPASS_OPT, 200),
    _Schalter("ldap", _SCHALTER_LDAP_OPT, 200),
    _Schalter("redis", _SCHALTER_REDIS_OPT, 200),
    _Schalter("curl", _SCHALTER_CURL_OPT, 300),
    _Schalter("smb", _SCHALTER_SMB_OPT, 200),
)
_SCHALTER_TRENNER = re.compile(r"[\n|;&]")


def schalter_werte(text: str) -> list[tuple[int, int]]:
    """Bereiche der Kennwoerter an Programmschaltern (``_SCHALTER``). Linear:
    Programmnamen und je gefundenem Programm die Schalter einmal gesucht,
    verbunden per bisect; die Trennerprobe liest hoechstens ``weite`` Zeichen
    je Schalter."""
    enden: dict[str, list[int]] = {}
    for m in alle_treffer(_SCHALTER_PROG, text):
        enden.setdefault(m.lastgroup, []).append(m.end())
    raus: list[tuple[int, int]] = []
    for s in _SCHALTER:
        e_liste = enden.get(s.name)
        if not e_liste:
            continue
        for m in alle_treffer(s.opt, text):
            a = m.start()
            k = bisect.bisect_right(e_liste, a) - 1
            if k < 0 or a - e_liste[k] > s.weite:
                continue
            if _SCHALTER_TRENNER.search(text, e_liste[k], a):
                continue
            raus.append((m.start("w"), m.end("w")))
    return raus


# Spaltenwerte unter einer Kennwort-Ueberschrift (Markdown-Tabelle):
#   | Benutzer | Kennwort |
#   |----------|----------|
#   | bert     | W        |
# Gefunden ueber die Trennzeile (je Zeilenanfang einmal angesetzt, linear); die
# Kopfzeile darueber nennt die Spalten, jede Datenzeile darunter wird gelesen,
# bis eine Zeile keinen Zellenstrich mehr traegt.
_TRENNZEILE_ANFANG = re.compile(r"(?m)^[ \t]{0,8}\|?[ \t]{0,8}:?-{3,}")
_TRENNZEILE_ZEICHEN = frozenset("|-: \t")
_KOPF_STICHWORT = re.compile(
    r"(?i)(?:passwor[dt]|kennwort|passwd|pwd|pw|pass|passphrase|secret|geheimnis|"
    r"client[_ -]?secret|api[_ -]?key|apikey|access[_ -]?key|auth[_ -]?token|token|"
    r"private[_ -]?key|pin|zugangsdaten[_ -]?kennwort)"
    r"(?:[ \t]{1,3}\([^()\n]{1,24}\))?")
_ZELLE_RAND = " \t*_`~"


def _zellen(text: str, a: int, e: int) -> list[tuple[int, int]]:
    """Zellen der Zeile ``text[a:e]`` als (start, ende), ohne fuehrenden/
    schliessenden Strich."""
    zeile = text[a:e]
    teile, pos = [], 0
    i = zeile.find("|")
    while i >= 0:
        teile.append((a + pos, a + i))
        pos = i + 1
        i = zeile.find("|", pos)
    teile.append((a + pos, e))
    if zeile.lstrip().startswith("|"):
        teile = teile[1:]
    if zeile.rstrip().endswith("|") and teile:
        teile = teile[:-1]
    return teile


def tabellen_werte(text: str) -> list[tuple[int, int]]:
    """Bereiche der Zellen in Spalten mit Kennwort-Ueberschrift."""
    if "|" not in text or "---" not in text:
        return []
    raus: list[tuple[int, int]] = []
    belegt_bis = 0      # jede Zeile wird hoechstens EINMAL als Datenzeile gelesen
    for m in alle_treffer(_TRENNZEILE_ANFANG, text):
        z_a = m.start()
        if z_a < belegt_bis:
            continue
        z_e = text.find("\n", z_a)
        z_e = len(text) if z_e < 0 else z_e
        if "|" not in text[z_a:z_e] or not set(text[z_a:z_e]) <= _TRENNZEILE_ZEICHEN:
            continue
        if z_a == 0:
            continue
        k_e = z_a - 1
        k_a = text.rfind("\n", 0, k_e) + 1
        if "|" not in text[k_a:k_e]:
            continue
        spalten, nur_zeichenkette = [], set()
        for i, (a, e) in enumerate(_zellen(text, k_a, k_e)):
            kopf = text[a:e].strip(_ZELLE_RAND)
            if _KOPF_STICHWORT.fullmatch(kopf):
                spalten.append(i)
                # "| Token | Bedeutung |" erklaert Woerter: unter "Token" zaehlt
                # nur eine Zelle ohne Leerraum, die mehr als Buchstaben traegt
                if kopf.lower().startswith("token"):
                    nur_zeichenkette.add(i)
        if not spalten:
            continue
        # Ohne Zeilendeckel (Befund R5): bis dahin blieb ab Zeile 2.001 alles
        # Klartext. Jede Zeile wird einmal gelesen (``belegt_bis``) – linear.
        pos = z_e + 1
        while pos < len(text):
            d_e = text.find("\n", pos)
            d_e = len(text) if d_e < 0 else d_e
            if "|" not in text[pos:d_e]:
                break
            zellen = _zellen(text, pos, d_e)
            for i in spalten:
                if i < len(zellen):
                    a, e = zellen[i]
                    while a < e and text[a] in _ZELLE_RAND:
                        a += 1
                    while e > a and text[e - 1] in _ZELLE_RAND:
                        e -= 1
                    if e - a < 3:
                        continue
                    if i in nur_zeichenkette:
                        z = text[a:e]
                        if any(c.isspace() for c in z) or z.isalpha():
                            continue
                    raus.append((a, e))
            pos = d_e + 1
        belegt_bis = pos
    return raus


def _schluessel_wert_gilt(text: str, m: re.Match) -> bool:
    """Ist der Treffer von ``_GEHEIM_SCHLUESSEL`` ein Wert (und keine Aussage
    oder Spaltenueberschrift)?"""
    t = (m.group("t") or "\t").lower()
    # Stichwort "token" als Teil eines Bezeichners ("max_token = 4000",
    # "input_token: 512"): eine reine Zahl ist dort eine Mengenangabe, kein
    # Geheimnis. NUR fuer "token" (Befund 9, 2026-12-20): bis dahin galt die
    # Ausnahme fuer JEDES Stichwort, und "db_password=84736251", "MYSQL_PWD=20261218",
    # "user_pass = 99887766" und "sim_pin: 4711" blieben Klartext. Eine PIN ist
    # als Zahl gerade ein Geheimnis; "timeout_pass = 300" wird dafuer geschwaerzt
    # (fail-closed: lieber eine Einstellung zu viel als ein Kennwort zu wenig).
    if (m.start() > 0 and text[m.start() - 1] == "_" and text[m.start():m.start() + len(_ZAHL_ALS_MENGE)].lower() == _ZAHL_ALS_MENGE
            and m.group("w").strip("\"'").isdigit()):
        return False
    if (t == "\t" and m.group(0)[:5].lower() == "token"
            and m.group("w").strip("\"'").isdigit()):
        # "Token<Tab>4000" in einer Verbrauchstabelle ist eine Menge
        return False
    if t in _AUSSAGE_TRENNER:
        w = m.group("w").rstrip(".,!?:;")
        return any(not (c.isalpha() and c.islower()) for c in w)
    if t == "|":
        # Nur in einer Tabellenzelle ("| Kennwort | W |"): vor dem Stichwort steht
        # ein Zellenstrich – "echo $token | grep x" ist eine Pipe, kein Wert.
        i = m.start() - 1
        while i >= 0 and m.start() - i <= 16 and text[i] in " \t*_`~":
            i -= 1
        if i < 0 or text[i] != "|":
            return False
        # Der Wert steht in DERSELBEN Zeile – sonst ist das Stichwort die letzte
        # Spalte einer Kopfzeile (die Spalte darunter liest ``tabellen_werte``).
        if "\n" in text[m.end("t"):m.start("w")]:
            return False
        nl = text.find("\n", m.end(), m.end() + 4096)
        if nl >= 0 and _TABELLEN_TRENNZEILE.match(text, nl + 1):
            return False
    return True
# Privater Schluessel: Anfangszeile, Ende hoechstens SCHLUESSEL_MAX dahinter.
SCHLUESSEL_MAX = 16 * 1024
_SCHLUESSEL_ANFANG = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
_SCHLUESSEL_ENDE = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")
# Ohne Ende (abgeschnittene Ausgabe): der base64-Rumpf hinter der Anfangszeile
_SCHLUESSEL_RUMPF = re.compile(r"[A-Za-z0-9+/=\s]{0,%d}" % SCHLUESSEL_MAX)


def schluesselbloecke(text: str) -> list[tuple[int, int]]:
    """Bereiche privater Schluessel (PEM). Linear: Anfangs- und Endzeilen je
    EINMAL gesucht, je Anfang das naechste Ende per bisect (Q1 – das fruehere
    ``BEGIN…[\\s\\S]+?…END`` las ohne END von jedem BEGIN bis zum Textende).
    Liegt kein Ende innerhalb von ``SCHLUESSEL_MAX``, gilt die Anfangszeile samt
    folgendem base64-Rumpf als Schluessel – ein abgeschnittener Schluessel ist
    trotzdem einer."""
    if "-----BEGIN " not in text:
        return []
    enden = [(m.start(), m.end()) for m in alle_treffer(_SCHLUESSEL_ENDE, text)]
    starts = [a for a, _e in enden]
    raus: list[tuple[int, int]] = []
    belegt_bis = 0
    i = text.find("-----BEGIN ")
    while i >= 0:
        m = _SCHLUESSEL_ANFANG.match(text, i)
        if m and m.start() >= belegt_bis:
            k = bisect.bisect_left(starts, m.end())
            if k < len(enden) and enden[k][0] - m.end() <= SCHLUESSEL_MAX:
                ende = enden[k][1]
            else:
                ende = _SCHLUESSEL_RUMPF.match(text, m.end()).end()
                # Leerraum am Ende gehoert nicht zum Schluessel
                while ende > m.end() and text[ende - 1].isspace():
                    ende -= 1
            raus.append((m.start(), ende))
            belegt_bis = ende
        i = text.find("-----BEGIN ", i + 1)
    return raus


_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+(?P<w>[A-Za-z0-9_\-\.=+/]{12,})")
# Kennwort in einer Adresse: scheme://benutzer:KENNWORT@host
# Linear (Befund Mythos 5.2, P4, 2026-12-07): ein Versuch begann an JEDER Stelle eines
# Buchstabenlaufs und las ihn bis zum Ende – 10.000 x "a" = 0,5 s, 40.000 = 7,6 s auf
# der Ereignisschleife. Das Schema ist jetzt auf 32 Zeichen gedeckelt (laenger ist
# keines), damit liest jeder Versuch hoechstens so weit.
_URL_KENNWORT = re.compile(r"[a-z][a-z0-9+.\-]{0,31}://[^\s:/@]{1,256}:(?P<w>[^\s@/]+)@", re.I)

# Beginnt nur am Anfang eines Laufs (P4). Der Name vor dem @ darf Umlaute tragen –
# mit der Rueckschau haette ``mueller`` sonst gar nicht mehr getroffen (vorher nur
# ab dem Punkt dahinter).
_EMAIL = re.compile(r"(?<![\w.%+\-])[\w.%+\-]+@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,}\b")
# Telefon: + oder 0 am Anfang, 7–15 Ziffern, Trenner erlaubt. Ohne fuehrende
# 0/+ (Bestell-, Rechnungsnummern) kein Treffer.
_TELEFON = re.compile(r"(?<![\w+])(?:\+|00)?(?:\(?0?\d{1,5}\)?[\s/\-]?)\d[\d\s/\-]{4,16}\d(?!\w)")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")
_KARTE = re.compile(r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)")
_STEUER_ID = re.compile(r"(?<!\d)[1-9]\d(?:\s?\d{3}){3}(?!\d)")
_KVNR = re.compile(r"\b[A-Z]\d{9}\b")
_SV = re.compile(r"\b\d{2}\s?\d{6}\s?[A-Z]\s?\d{3}\b")
_BIC = re.compile(r"(?i)\b(?:bic|swift)(?:[\s\-]?code)?\s*(?:[:=]\s*)?(?P<w>[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")
_AUSWEIS = re.compile(
    r"(?i)\b(?:personalausweis|ausweis|reisepass|pass)(?:[\s\-]?(?:nr|nummer|no))?\.?\s*(?:[:=]\s*)?"
    r"(?P<w>[CFGHJKLMNPRTVWXYZ][CFGHJKLMNPRTVWXYZ0-9]{8}\d?)\b")
_DATUM = r"(?:\d{1,2}\.\s?\d{1,2}\.\s?(?:19|20)?\d{2}|(?:19|20)\d{2}-\d{2}-\d{2})"
_GEBURT = re.compile(
    r"(?i)\b(?:geb\.|geboren(?:\s+am)?|geburtsdatum|geburtstag|date of birth|dob|born)"
    r"\s*(?:[:=]\s*)?(?P<w>" + _DATUM + r")")
# Datum DIREKT neben einem Namen gilt als Geburtsdatum (ECHT 2026-12-11: "fuer und
# von <Name>, <Datum>" ging im Klartext an das Modell und per Mail hinaus –
# ``_GEBURT`` verlangt ein Stichwort). Zwischen Name und Datum duerfen nur Trenner
# stehen, nach dem Namen auch "geb."/"geboren am"/"born". Ein Datum, das hoechstens
# ``ALTER_MIN`` Jahre zurueckliegt (oder in der Zukunft liegt), bleibt stehen: in
# Tickets und Protokollen steht neben einem Namen fast immer ein Bearbeitungsdatum
# ("Max Mustermann, 01.11.2026: …"). Junge Geburtsdaten deckt weiter ``_GEBURT``
# (mit Stichwort, ohne Altersgrenze).
ALTER_MIN = 14
ALTER_MAX = 120
NEBEN_MAX = 16          # hoechstens so viele Zeichen zwischen Name und Datum
_NEBEN_DATUM = re.compile(r"(?<![\d.\-])(?:(?P<t>\d{1,2})\.\s?(?P<m>\d{1,2})\.\s?(?P<j>(?:19|20)?\d{2})"
                          r"|(?P<ij>(?:19|20)\d{2})-(?P<im>\d{2})-(?P<it>\d{2}))(?![\d.\-]?\d)")
_TRENNER = r"[\s,;:()\[\]\-–/|*]"
_LUECKE_NACH = re.compile(_TRENNER + r"*(?:(?:geb\.|geboren(?:\s+am)?|born)" + _TRENNER + r"*)?",
                          re.IGNORECASE)
_LUECKE_VOR = re.compile(_TRENNER + r"*")


def _geburtsjahr(m: re.Match, jahr: int) -> int | None:
    """Jahr eines Datumstreffers von ``_NEBEN_DATUM``; ``None`` fuer kein
    gueltiges Datum. Zweistellig: 19xx, wenn es sonst in der Zukunft laege."""
    if m.group("ij"):
        j, mo, t = int(m.group("ij")), int(m.group("im")), int(m.group("it"))
    else:
        t, mo, roh = int(m.group("t")), int(m.group("m")), m.group("j")
        j = int(roh)
        if len(roh) == 2:
            j += 2000 if j <= jahr % 100 else 1900
    if not (1 <= t <= 31 and 1 <= mo <= 12):
        return None
    return j


def geburtsdatum_neben_namen(text: str, treffer, jahr: int) -> list[Treffer]:
    """GEBURTSDATUM-Treffer fuer Daten unmittelbar vor oder nach einem
    PERSON-Treffer aus ``treffer`` (siehe ``ALTER_MIN``). Je Datum werden nur
    die beiden naechsten Namen angesehen (Suche per bisect, linear im Text)."""
    personen = sorted((t for t in treffer if t.art == "PERSON"), key=lambda t: t.start)
    if not text or not personen:
        return []
    starts = [p.start for p in personen]
    enden = sorted(p.ende for p in personen)
    raus: list[Treffer] = []
    for m in alle_treffer(_NEBEN_DATUM, text):
        j = _geburtsjahr(m, jahr)
        if j is None or not (jahr - ALTER_MAX <= j <= jahr - ALTER_MIN):
            continue
        a, e = m.start(), m.end()
        i = bisect.bisect_right(enden, a)          # letzter Name, der vor dem Datum endet
        if i and a - enden[i - 1] <= NEBEN_MAX and _LUECKE_NACH.fullmatch(text[enden[i - 1]:a]):
            raus.append(Treffer(a, e, "GEBURTSDATUM"))
            continue
        k = bisect.bisect_left(starts, e)          # erster Name, der nach dem Datum beginnt
        if k < len(starts) and starts[k] - e <= NEBEN_MAX and _LUECKE_VOR.fullmatch(text[e:starts[k]]):
            raus.append(Treffer(a, e, "GEBURTSDATUM"))
    return raus


# Ein Wort der Strasse. Hoechstens fuenf Woerter, je 40 Zeichen (P4): ungedeckelt las
# jeder Versuch alle folgenden Woerter und ging sie rueckwaerts durch – "Ab-" x 10.000
# kostete 7,5 s. Gedeckelt ist der Aufwand je Versuch fest, auch wenn der Bindestrich
# Wortzeichen UND Trenner sein kann (gemessen, Waechter test_anonymisierer).
_STR_WORT = r"[A-ZÄÖÜ][a-zäöüß\-]{1,40}"
_STRASSE = re.compile(
    r"\b" + _STR_WORT + r"(?:[\s\-]" + _STR_WORT + r"){0,4}"
    r"(?:stra(?:ß|ss)e|str\.|weg|gasse|allee|platz|ring|damm|ufer|chaussee|steig|pfad)"
    r"\s{1,5}\d{1,4}\s?[a-zA-Z]?"
    r"(?:\s{0,5},?\s{0,5}\d{5}\s{1,5}[A-ZÄÖÜ][a-zäöüß\-]{1,40}(?:\s[A-ZÄÖÜ][a-zäöüß\-]{1,40})?)?")
# Namen ueber eine Anrede/Rolle: der Name SELBST ist der Treffer.
_ANREDE_NAME = re.compile(
    r"\b(?:Herrn?|Frau|Dr\.|Prof\.|Patient(?:in)?|Klient(?:in)?|Mandant(?:in)?|"
    r"Bewohner(?:in)?|Versicherte[rn]?|Mr\.|Mrs\.|Ms\.)(?:\s*:)?\s+"
    r"(?:(?:Dr\.|Prof\.)\s+)?"
    r"(?P<w>[A-ZÄÖÜ][a-zäöüß]+(?:[\s\-][A-ZÄÖÜ][a-zäöüß]+){0,2})")


# Gaengiger Vorname + Nachname. Die Namenserkennung (Presidio, mittleres
# Modell) uebersieht Namen je nach Satzbau: in "Gemeldet hat das <Vorname>
# <Nachname>" fand sie live (2026-12-22) nur den Nachnamen oder gar nichts. Die
# Regel ergaenzt sie, sie ersetzt sie nicht.
_VORNAMEN = """
Achim Adam Adrian Agnes Ahmed Alexander Alexandra Ali Alina Amelie Andrea Andreas Angela
Angelika Anita Anja Anke Anna Anne Annette Antje Anton Antonia Armin Astrid Axel Ayse
Barbara Bastian Beate Beatrice Benjamin Bernd Bernhard Bettina Birgit Birgitta Britta
Brigitte Bruno Carina Carla Carmen Carolin Caroline Carsten Cathrin Charlotte Christa
Christian Christiane Christina Christine Christof Christoph Clara Claudia Clemens
Cornelia Dagmar Daniel Daniela David Denise Dennis Detlef Dieter Dietmar Dirk Dominik
Doris Dorothea Edith Elena Elfriede Elias Elisabeth Elke Ella Emil Emilia Emma Emre
Erich Erik Erika Erwin Esther Eva Fabian Fatma Felix Ferdinand Finn Florian Franz
Franziska Friederike Friedrich Fritz Gabriele Gabi Georg Gerald Gerd Gerda Gerhard
Gertrud Gisela Gregor Guido Gudrun Günter Günther Gustav Hannah Hannelore Hans Harald
Hartmut Hedwig Heike Heiko Heiner Heinrich Heinz Helena Helene Helga Helmut Hendrik
Henning Henrik Herbert Hermann Hildegard Holger Horst Hubert Ibrahim Ina Ines Inge
Ingeborg Ingo Ingrid Irene Iris Irmgard Isabel Isabell Isabella Jacqueline Jana Janina
Jennifer Jens Jessica Joachim Jochen Johann Johanna Johannes Jonas Jonathan Jörg
Josef Josefine Judith Julia Julian Juliane Jürgen Jutta Karin Karl Karla Karsten Katharina
Kathrin Katja Katrin Kerstin Kevin Kirsten Klara Klaus Konrad Konstantin Kristina Kurt
Lars Laura Lea Lena Leonie Lina Linda Lisa Lothar Louisa Luca Lucas Ludwig Luisa Lukas
Lutz Magdalena Maik Manfred Manuel Manuela Marcel Marco Marcus Mareike Margarete Margit
Margot Maria Marianne Marie Marina Mario Marion Marius Markus Marlene Marta Martha
Martin Martina Mathias Matthias Maximilian Mehmet Melanie Mia Michael Michaela Mike
Miriam Mohamed Mohammed Monika Moritz Murat Mustafa Nadine Nadja Natalie Nicole Niklas
Nikolaus Nils Nina Norbert Olaf Oliver Olga Otto Pascal Patricia Patrick Paul Paula
Pauline Peter Petra Philip Philipp Pia Piotr Rainer Ralf Ralph Ramona Raphael Rebecca
Regina Reiner Reinhard Reinhold Renate Rita Robert Roland Rolf Roman Rosemarie Rudi
Rudolf Ruth Sabine Sabrina Sandra Sara Sarah Sascha Sebastian Sibylle Siegfried Sigrid
Silke Silvia Simon Simone Sina Sofia Sofie Sonja Sophia Sophie Stefan Stefanie Steffen
Steffi Stephan Stephanie Susanne Svenja Sven Svetlana Sylvia Tamara Tanja Tatjana
Theodor Theresa Thomas Thorsten Tim Tina Tobias Torben Torsten Udo Ulf Ulrich Ulrike
Ursula Ute Uwe Valentin Vanessa Vera Verena Veronika Viktor Viktoria Vincent Volker
Volkmar Walter Waltraud Werner Wilfried Wilhelm Willi Winfried Wolfgang Xaver Yannick
Yusuf Yvonne
""".split()
# Haeuser, Orte und Gegenstaende, die nach einem Vornamen benannt sind
# ("Elisabeth Krankenhaus"), sind keine Person.
_KEIN_NACHNAME = (r"(?:[A-ZÄÖÜ][a-zäöüß]+-)*(?:Krankenhaus|Klinik|Klinikum|Hospital|Spital|Stift|Stiftung|"
                  r"Kirche|Schule|Universität|Platz|Straße|Heim|Haus|Station|Server)\b")
_VOR_NACHNAME = re.compile(
    r"(?<![\w\-«])(?:" + "|".join(sorted(_VORNAMEN, key=len, reverse=True)) + r")"
    r"(?:-[A-ZÄÖÜ][a-zäöüß]{1,20})?(?:[ \t\xa0]{1,3}[A-ZÄÖÜ]\.)?"
    r"(?:[ \t\xa0]{1,3}(?:von|van|de|der|den|zu|zur|vom|di|da|el|al)){0,2}"
    r"[ \t\xa0]{1,3}(?!" + _KEIN_NACHNAME + r")"
    r"[A-ZÄÖÜ][a-zäöüßéèçñšžćčł]{1,30}(?:-[A-ZÄÖÜ][a-zäöüß]{1,30})?(?!\w)")


def _gruppe(m: re.Match) -> tuple[int, int]:
    if "w" in m.re.groupindex and m.group("w") is not None:
        return m.start("w"), m.end("w")
    return m.start(), m.end()


# Stichwort, hinter dem eine reine Zahl in einem Bezeichner eine Menge ist (das
# Muster laesst hinter einem Stichwort keinen Buchstaben/keine Ziffer zu – der
# Anfang genuegt, ein laengeres Stichwort mit diesem Anfang gibt es nicht)
_ZAHL_ALS_MENGE = "token"

# Alle Muster der Kategorie "geheimnis" (EINE Liste fuer ``finden`` und die
# Mindestlaenge darunter).
_GEHEIM_RX = (_GEHEIM_PRAEFIX, _GEHEIM_SCHLUESSEL, _BEARER, _URL_KENNWORT)


def _mindestlaenge() -> int:
    """Kuerzester Text, in dem ``finden(..., ("geheimnis",))`` etwas finden kann:
    aus dem Syntaxbaum jedes Musters (``getwidth``) und den Mindestformen der
    Funktionen (Tabelle: Strich, Trennzeile "---", Wert >= 3; Schluesselblock:
    Anfangsmarke). Nicht bestimmbar = 0 (dann wird nichts uebersprungen)."""
    try:
        try:
            import re._parser as _sp  # Python >= 3.11
        except ImportError:  # pragma: no cover
            import sre_parse as _sp  # type: ignore
        breiten = [_sp.parse(rx.pattern, rx.flags).getwidth()[0] for rx in _GEHEIM_RX]
        # Schalter: Programmname, mindestens ein Leerzeichen, Schalter samt Wert
        _prog = _sp.parse(_SCHALTER_PROG.pattern, _SCHALTER_PROG.flags).getwidth()[0]
        breiten += [_prog + 1 + _sp.parse(sch.opt.pattern, sch.opt.flags).getwidth()[0] for sch in _SCHALTER]
        return max(0, min(breiten + [len("|") + len("---") + 3, len("-----BEGIN ")]))
    except Exception:  # noqa: BLE001
        return 0


GEHEIMNIS_MIN_LAENGE = _mindestlaenge()


def finden(text: str, kategorien=KATEGORIEN) -> list[Treffer]:
    """Alle Regeltreffer in ``text`` – nur fuer die eingeschalteten Kategorien,
    ohne Ueberlappungen (siehe ``bereinigen``)."""
    if not text:
        return []
    kat = set(kategorien)
    roh: list[Treffer] = []

    def dazu(m: re.Match, art: str) -> None:
        a, e = _gruppe(m)
        wert = text[a:e]
        # Anfuehrungszeichen eines Werts gehoeren nicht zum Geheimnis.
        if len(wert) >= 2 and wert[0] == wert[-1] and wert[0] in "\"'":
            a, e = a + 1, e - 1
        if e > a:
            roh.append(Treffer(a, e, art))

    if "geheimnis" in kat:
        for a, e in schluesselbloecke(text):
            roh.append(Treffer(a, e, "GEHEIMNIS"))
        for a, e in tabellen_werte(text):
            roh.append(Treffer(a, e, "GEHEIMNIS"))
        for a, e in schalter_werte(text):
            roh.append(Treffer(a, e, "GEHEIMNIS"))
        for rx in _GEHEIM_RX:
            for m in alle_treffer(rx, text):
                if rx is _GEHEIM_SCHLUESSEL and not _schluessel_wert_gilt(text, m):
                    continue
                dazu(m, "GEHEIMNIS")
    if "finanz" in kat:
        for m in alle_treffer(_IBAN, text):
            if iban_gueltig(m.group(0)):
                dazu(m, "IBAN")
        for m in alle_treffer(_KARTE, text):
            if luhn_gueltig(m.group(0)) and m.group(0).strip()[0] in "3456":
                dazu(m, "KREDITKARTE")
        for m in alle_treffer(_STEUER_ID, text):
            if steuer_id_gueltig(m.group(0)):
                dazu(m, "STEUER_ID")
        for m in alle_treffer(_KVNR, text):
            if kvnr_gueltig(m.group(0)):
                dazu(m, "KV_NUMMER")
        for m in alle_treffer(_SV, text):
            if sv_nummer_gueltig(m.group(0)):
                dazu(m, "SV_NUMMER")
        for m in alle_treffer(_BIC, text):
            dazu(m, "BIC")
        for m in alle_treffer(_AUSWEIS, text):
            dazu(m, "AUSWEIS")
    if "kontakt" in kat:
        for m in alle_treffer(_EMAIL, text):
            dazu(m, "EMAIL")
        for m in alle_treffer(_GEBURT, text):
            dazu(m, "GEBURTSDATUM")
        for m in alle_treffer(_STRASSE, text):
            dazu(m, "ADRESSE")
        for m in alle_treffer(_TELEFON, text):
            wert = m.group(0)
            ziffern = sum(c.isdigit() for c in wert)
            beginn = wert.lstrip("(")
            if 7 <= ziffern <= 15 and beginn[:1] in "+0" and not re.fullmatch(_DATUM, wert.strip()):
                dazu(m, "TELEFON")
    if "person" in kat:
        for m in alle_treffer(_ANREDE_NAME, text):
            dazu(m, "PERSON")
        for m in alle_treffer(_VOR_NACHNAME, text):
            dazu(m, "PERSON")
    return bereinigen(roh)


def bereinigen(treffer) -> list[Treffer]:
    """Ueberlappungen aufloesen. Ein GEHEIMNIS gewinnt immer (es geht nur
    einweg hinaus – in ``app:Kennwort@host`` darf der laengere E-Mail-Treffer
    das Kennwort nicht verdraengen, sonst kaeme es ueber den Rueckweg wieder
    an ein Werkzeug). Sonst gewinnt der laengere Treffer, bei gleicher Laenge
    die wichtigere Kategorie (Finanz vor Kontakt vor Person). Ergebnis nach
    Startposition sortiert.

    Ueberlappende GEHEIMNIS-Treffer werden VEREINIGT, nicht gegeneinander
    abgewogen (Befund R2, 2026-12-21, beim Vergleich alt/neu gesehen): verlor
    ein Schluesselblock gegen einen laengeren Schalterwert, der in seine
    Anfangszeile reichte, blieb der Rest des Blocks im Klartext."""
    geheim = sorted((t for t in set(treffer) if t.kategorie == "geheimnis"), key=lambda t: t.start)
    vereint: list[Treffer] = []
    for t in geheim:
        if vereint and t.start < vereint[-1].ende:
            if t.ende > vereint[-1].ende:
                vereint[-1] = Treffer(vereint[-1].start, t.ende, vereint[-1].art)
            continue
        vereint.append(t)
    treffer = vereint + [t for t in treffer if t.kategorie != "geheimnis"]
    sortiert = sorted(set(treffer), key=lambda t: (t.kategorie != "geheimnis", -(t.ende - t.start),
                                                   _RANG.get(t.kategorie, 9), t.start))
    # Belegte Bereiche sortiert und ueberlappungsfrei: es genuegt, die beiden
    # Nachbarn zu pruefen (P4 – der Vergleich mit ALLEN war bei vielen Treffern
    # quadratisch, 80.000 Zeichen aus 'token="' = 1,1 s).
    anfaenge: list[int] = []
    belegt: list[Treffer] = []
    for t in sortiert:
        i = bisect.bisect_right(anfaenge, t.start)
        if i and belegt[i - 1].ende > t.start:
            continue
        if i < len(belegt) and belegt[i].start < t.ende:
            continue
        anfaenge.insert(i, t.start)
        belegt.insert(i, t)
    return belegt
