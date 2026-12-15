"""Loesungsarchiv: Personen-, Kontakt- und Zugangsdaten vor dem Veroeffentlichen entfernen.

WARUM (ECHT 2026-12-02): der Auftrag an das Modell verlangt anonyme Texte
(``loesungsarchiv.auftrag_analyse``), und nichts prueft das Ergebnis. In 15 von
9.944 veroeffentlichten Loesungen standen trotzdem Arztnamen, Praxisnamen,
Servernamen und einmal der Aufbau eines Standardkennworts – lesbar fuer jeden
angemeldeten Benutzer. Ein Verbot im Prompt ist eine Bitte (Register); dies ist
der Riegel dahinter.

ERSETZEN STATT ZURUECKHALTEN. Ein Treffer wird durch einen neutralen Begriff
ersetzt, der Rest der Loesung bleibt brauchbar. Zurueckgehaltene Eintraege
braeuchten jemanden, der sie freigibt – und bis dahin fehlte die Loesung.

ZWEI ANSCHLUESSE (beide in ``loesungsarchiv``):
* nach der Analyse, MIT den Namen aus dem Ticket (Melder, Bearbeiter,
  Kommentarschreiber) – nur dort sind sie bekannt, gespeichert werden sie nicht;
* in der Schranke, vor jedem Veroeffentlichen. Damit geht auch der Altbestand
  hindurch, und eine Verbesserung hier wirkt mit dem naechsten Lauf auf alles.

⚠ IDEMPOTENT: ``saeubern(saeubern(x)) == saeubern(x)``. Die Schranke laeuft je
Lauf zweimal ueber den Bestand; ein Muster, das seinen eigenen Ersatz wieder
trifft, schriebe jede Nacht alle Dateien neu.

⚠ WAS ER NICHT KANN: Namen ohne Anrede, Titel oder Bezug zum Ticket erkennt er
nicht, ebenso Kundennamen ohne Einrichtungswort davor. Er senkt das Risiko, er
ersetzt keine Freigabe.

Nur Standardbibliothek (plus ``anonym_regeln``, selbst nur Standardbibliothek),
keine Ein-/Ausgabe, kein Protokoll: die Funde sind gerade das, was nirgends
stehen soll. Gemeldet werden nur Arten und Anzahlen. Hinterlegte Kennwoerter
(``dlp.treffer``) kommen als Parameter ``geheim`` herein – der Aufrufer liest sie.

SEIT 2026-12-09 zusaetzlich: Platzhalter des Anonymisierers («PERSON_1» ->
"N. N."), Geheimnisse nach den Mustern von Anonymisierer/DLP, Kennnummern mit
Pruefziffer (IBAN, Steuer-ID …), Anschriften und Geburtsdaten.
"""
from __future__ import annotations

import re

# ── Personen ────────────────────────────────────────────────────────────────
# "N. N." ist die uebliche Schreibweise fuer einen offenen Namen; der Satz bleibt
# lesbar ("Ruecksprache mit Frau N. N.") und das Muster unten trifft ihn nicht.
PERSON = "N. N."

# ⚠ EIN TITEL IST KEIN NAME: ohne den Ausschluss wurde aus "Prof. Dr.'" ein
# "Prof. N. N..'" (ECHT gemessen, sechs Eintraege ueber die Schreibweise von Titeln).
_NAME = r"(?!(?:Dr|Prof|Dipl|Priv|Med)\b)[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)*"
_ZUSATZ = r"(?:(?:von|van|de|der|den|zu|zur|vom) +){0,3}"
# Ein zweites Wort gehoert nur dann zum Namen, wenn das erste ein Vorname ist –
# sonst verschluckte "Dr. Beispiel Befund" das Hauptwort dahinter.
_VORNAMEN = frozenset("""
Alexander Andrea Angela Anja Anna Annette Barbara Bernd Birgit Brigitte Carsten
Christian Christine Christoph Claudia Daniel Daniela David Dieter Dirk Elisabeth
Eva Florian Frank Gabriele Georg Gerhard Hans Heike Heinz Helga Helmut Holger
Ingrid Jan Jens Joachim Johannes Julia Karin Karl Katharina Katja Klaus Laura
Lisa Lukas Manfred Maria Marion Markus Martin Martina Matthias Melanie Michael
Monika Nicole Nina Oliver Patrick Paul Peter Petra Philipp Rainer Ralf Renate
Robert Sabine Sandra Sarah Sebastian Silke Simon Sonja Stefan Stefanie Stephan
Susanne Sven Tanja Thomas Thorsten Tobias Torsten Ulrich Ulrike Ursula Uwe
Volker Walter Werner Wolfgang""".split())
# Nach Anrede oder Titel, aber kein Name.
_KEIN_NAME = frozenset("""
Name Namen Nachname Vorname Muster Mustermann Musterfrau Doktor Kollege Kollegin
Professor Mediziner Medizinerin Arzt Ärztin Patient Patientin Kunde Kundin Herr
Frau Titel Anrede Watson Web""".split())
_PLATZHALTER = frozenset("Name Namen Nachname Muster Mustermann Musterfrau".split())

_TITEL = r"(?:Prof\.|Dr\.|PD|Priv\.-Doz\.|Dipl\.-[A-Z][a-zä]+\.|med\.|dent\.|rer\.|nat\.|h\.\s?c\.)"
# ⚠ DIE TITELKETTE IST GEDECKELT (Befund Q14, 2026-12-15): mit ``*`` frass sie ab JEDEM
# „Dr." alle folgenden Titel und setzte nach dem Fehlschlag an der naechsten Stelle neu an –
# quadratisch (``Dr. `` x 10.000 = 28 s, die Eingabe sind Modellausgaben). Mehr als
# ``_TITEL_MAX`` Titel hintereinander traegt kein Name („Prof. Dr. med. Dr. h. c.").
_TITEL_MAX = 6
_PERSON_RE = re.compile(
    r"\b(?P<vor>(?:(?:Herrn?|Frau|Hr\.)(?: +" + _TITEL + r"){0,%d}|(?:Prof\.|Dr\.|PD)(?: *" % _TITEL_MAX
    + _TITEL + r"){0,%d}))" % _TITEL_MAX +
    r" +" + _ZUSATZ + r"(?P<eins>" + _NAME + r"|[A-Z]\.(?= +[A-ZÄÖÜ][a-zäöüß]))"
    r"(?: +(?P<zwei>" + _ZUSATZ + _NAME + r"))?(?:/" + _NAME + r")*")


def _personen(text: str) -> tuple[str, int]:
    n = 0

    def ersetzen(m: re.Match) -> str:
        nonlocal n
        eins, zwei = m.group("eins"), m.group("zwei")
        # "Dr. Nachname", "Dr. Max Mustermann". Beim zweiten Wort NUR echte
        # Platzhalter: "Patient" oder "Herr" dahinter machte sonst aus einem
        # wirklichen Namen eine Ausnahme ("Dr. X Patient anrufen").
        if eins in _KEIN_NAME or (zwei or "").split(" ")[-1] in _PLATZHALTER:
            return m.group(0)
        n += 1
        rest = ""
        if zwei and not (eins in _VORNAMEN or eins.endswith(".")):
            # Das zweite Wort gehoert nicht zum Namen: stehen lassen, samt allem
            # dahinter ("Frau Beispiel Termin/Uhrzeit").
            rest = text[m.end("eins"):m.end()]
        return f"{m.group('vor')} {PERSON}{rest}"
    return _PERSON_RE.sub(ersetzen, text), n


# Ein Nachname allein ist oft auch ein gewoehnliches Wort ("Koch", "Bank"). Er
# zaehlt deshalb nur hinter einem Wort, das eine Person erwarten laesst.
_VOR_PERSON = (r"(?:mit|durch|von|bei|an|über|Kolleg(?:e|en|in)|Mitarbeiter(?:in)?|"
               r"Ansprechpartner(?:in)?|Bearbeiter(?:in)?|Melder(?:in)?|Techniker(?:in)?)")


def namen_aus(anzeigenamen) -> list[tuple[str, str]]:
    """(Vorname, Nachname) aus Jira-Anzeigenamen – "Vorname Nachname" oder
    "Nachname, Vorname", Zusaetze in Klammern fallen weg. Was nicht wie ein
    Personenname aussieht (Sammelkonten, Einzelwoerter), zaehlt nicht."""
    out: list[tuple[str, str]] = []
    for roh in anzeigenamen or []:
        s = re.sub(r"[(\[].*?[)\]]", " ", str(roh or ""))
        s = re.sub(r"\b(?:Prof|Dr|med|Dipl|Ing)\.(?:-\w+\.)?", " ", s)
        if "," in s:
            nach, _, vor = s.partition(",")
        else:
            teile = s.split()
            vor, nach = " ".join(teile[:1]), " ".join(teile[1:])
        vor, nach = vor.strip().split(" ")[0], " ".join(nach.split())
        if not (re.fullmatch(_NAME, vor) and re.fullmatch(_ZUSATZ + _NAME, nach)):
            continue
        if len(nach) >= 3 and (vor, nach) not in out:
            out.append((vor, nach))
    return out


def _bekannte(text: str, namen: list[tuple[str, str]]) -> tuple[str, int]:
    n = 0
    for vor, nach in namen:
        v, f = re.escape(vor), re.escape(nach)
        text, a = re.subn(rf"\b(?:{v}\s+{f}|{f},?\s+{v})\b(?!-)", PERSON, text)
        text, b = re.subn(rf"\b({_VOR_PERSON}\s+){f}\b(?!-)", rf"\g<1>{PERSON}", text)
        n += a + b
    return text, n


# ── Einrichtungen ───────────────────────────────────────────────────────────
_EINRICHTUNG_RE = re.compile(
    r"\b(?P<art>(?:[A-Z]{2,5}-)?(?:Arztpraxis|Praxis|Klinikum|Krankenhaus|Uniklinik|"
    r"Universitätsklinikum)) +(?P<name>(?:St\. ?)?" + _NAME + r")\b(?!-)(?:/" + _NAME + r")*")
# Woerter, die hinter "Praxis" stehen, ohne ein Name zu sein. Am Bestand von ECHT
# gemessen; ein fehlendes Wort kostet ein Hauptwort im Satz, kein Datenleck.
_KEIN_HAUS = frozenset("""
Abholpfad Befunde Befund Client Daten Datei Dateien Drucker Einsender Server
Software System Systeme Update Updates Computer Rechner Netzwerk Support Test
Adresse Nummer Name Kunde Kunden Patient Patienten Anbindung Konfiguration
Einrichtung Standort Standorte Stammdaten Import Export Fehler Meldung Abholung
Abrechnung Abrechnungsdaten Kostenträger Prio Priorität Auto Programm Version Modul
Schnittstelle Lizenz Installation Fälle Fall Zytologien Zytologie Pathologie Labor Arzt Ärzte Mitarbeiter Personal""".split())


def _einrichtungen(text: str) -> tuple[str, int]:
    n = 0

    def ersetzen(m: re.Match) -> str:
        nonlocal n
        if m.group("name") in _KEIN_HAUS or m.group("name") in _KEIN_NAME:
            return m.group(0)
        n += 1
        return f"{m.group('art')} {PERSON}"
    return _EINRICHTUNG_RE.sub(ersetzen, text), n


# ── Kontaktdaten ────────────────────────────────────────────────────────────
MAIL = "(E-Mail-Adresse entfernt)"
TELEFON = "(Telefonnummer entfernt)"
KUNDENNUMMER = "(Kundennummer entfernt)"

# Beginnt nur am Anfang eines Laufs (P4, wie ``anonym_regeln._EMAIL``): mit ``\\b``
# begann ein Versuch an jedem Wortanfang von "a.a.a…" und las bis ans Ende.
_MAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@(?P<dom>[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,})\b")
_BEISPIEL_DOMAENE = re.compile(r"(?i)(?:^|[.-])(?:example|beispiel|domain[a-z0-9]?|domäne|muster|firma|test|localhost)(?:[.-]|$)")
# Platzhalter ("Nummer@fax.x") und systemd-Einheiten ("tomcat@dc.service").
_KEINE_MAIL = re.compile(r"(?i)^(?:benutzer(?:name)?|user(?:name)?|name|nummer|vorname\.nachname)@|\.(?:service|socket|timer|target|mount)$")
# ⚠ FUNKTIONSADRESSEN BLEIBEN: "den Auftrag an auftrag@… senden" IST die Loesung.
# Auf ECHT gehoeren sie Dienstleistern und Herstellern, keiner Person.
_FUNKTION = re.compile(
    r"(?i)^(?:auftrag|auftraege|info|support|service|helpdesk|hotline|kontakt|contact|office|"
    r"zentrale|noreply|no-reply|postmaster|admin|it|edv)@")


def _mails(text: str) -> tuple[str, int]:
    n = 0

    def ersetzen(m: re.Match) -> str:
        nonlocal n
        adr = m.group(0)
        if _BEISPIEL_DOMAENE.search(m.group("dom")) or _KEINE_MAIL.search(adr) or _FUNKTION.match(adr):
            return adr
        n += 1
        return MAIL
    return _MAIL_RE.sub(ersetzen, text), n


# ⚠ KEIN blosses "0… und viele Ziffern": Abrechnungsziffern ("01763/01767"),
# Feldkennungen und GUID-Teile sehen genauso aus – auf ECHT waren ALLE 15
# Treffer eines solchen Musters Fehlalarme. Verlangt wird eine Landesvorwahl,
# eine Mobilvorwahl oder ein Wort davor, das eine Nummer ankuendigt.
_TEL_RE = re.compile(
    r"(?<![\w{-])(?:(?:\+|00)(?:49|43|41)[ /()-]*\d(?:[ /()-]*\d){6,12}"
    r"|01[567]\d[ /-]?\d{7,8})(?![\w-])")
_TEL_WORT_RE = re.compile(
    r"(?P<wort>\b(?:Tel(?:efon)?(?:nummer)?|Fax(?:nummer)?|Handy(?:nummer)?|Mobil(?:nummer)?|"
    r"Rufnummer|Durchwahl|Hotline)\b\.?\s*[:=]?\s*)(?P<nr>\(?0\d(?:[ /()-]*\d){5,12})(?![\w/-])")


def _telefon(text: str) -> tuple[str, int]:
    text, a = _TEL_RE.subn(TELEFON, text)
    text, b = _TEL_WORT_RE.subn(lambda m: m.group("wort") + TELEFON, text)
    return text, a + b


_KUNDENNR_RE = re.compile(r"(?i)\bcrm-\d{3,}\b|(?<=kundennummer )\d{3,}\b|(?<=kundennummer: )\d{3,}\b")


# ── Netz ────────────────────────────────────────────────────────────────────
SERVER = "SERVERNAME"
IP = "(IP-Adresse entfernt)"

_IP_RE = re.compile(r"(?<![\w.-])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w-]|\.\w)")
# Oeffentlich bekannte bzw. allgemeine Werte sind Teil der Loesung.
_IP_ALLGEMEIN = re.compile(r"^(?:0\.|127\.|22[4-9]\.|2[345]\d\.|8\.8\.|1\.1\.1\.1$|1\.0\.0\.1$|9\.9\.9\.9$)")
_IP_PRIVAT = re.compile(r"^(?:192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|169\.254\.)")
# "10.7.0.1" kann eine Adresse oder eine Versionsnummer sein: ohne Netzwort davor
# bleibt sie stehen. Alle sieben Treffer auf ECHT waren Versionen oder Masken.
_IP_WORT = re.compile(r"(?i)\b(?:IPs?|IP-Adressen?|Adressen?|Host|Server|Gateway|Ping|Router|Firewall|Konnektor|DNS)\b[^.\n]{0,25}$")
_VERSION_WORT = re.compile(r"(?i)(?:version|release|update|patch|build|stand|\bv\.?)[^.\n]{0,25}$")


def _ips(text: str) -> tuple[str, int]:
    n = 0

    def ersetzen(m: re.Match) -> str:
        nonlocal n
        ip, davor = m.group(0), text[max(0, m.start() - 45):m.start()]
        if _IP_ALLGEMEIN.match(ip) or (ip.endswith(".0") and re.match(r"/\d", text[m.end():m.end() + 2])):
            return ip                         # auch "192.168.0.0/16": ein Bereich, kein Rechner
        if not _IP_PRIVAT.match(ip) and (not _IP_WORT.search(davor) or _VERSION_WORT.search(davor)):
            return ip
        n += 1
        return IP
    return _IP_RE.sub(ersetzen, text), n


# Rollenwoerter: ein Name NUR daraus ("dc-server", "printserver") bezeichnet eine
# Rolle, keinen bestimmten Rechner. Ziffern machen ihn bestimmt ("srv04").
_ROLLE = frozenset("""
server servername serverpfad srv dc db sql app web file files fileserver print
printserver druckserver drucker client host hostname localhost name pfad path
ordner freigabe share netzwerk laufwerk domain domaene domäne rechner rechnername
computer computername pc backup nas ts terminalserver zyto patho labor alt neu old
new test ip adresse ipadresse appserver dbserver serverdb ziel quelle zentral ihr ihrserver zielserver quellserver dateiserver remote unc""".split())


def _ist_rolle(host: str) -> bool:
    teile = [t for t in re.split(r"[-_.]", host.lower()) if t]
    return bool(teile) and all(t in _ROLLE for t in teile)


_UNC_RE = re.compile(r"(?<![\w\\:%}$.])\\\\(?P<host>[A-Za-z0-9][\w.-]{1,62})(?=\\)")
# Das Modell verliert beim JSON-Escaping oft einen Backslash ("\srv01\Daten").
# Mit EINEM sieht ein Server wie ein Ordner aus – nur mit Bindestrich UND Ziffer
# oder als vollstaendiger interner Name ist er als Rechner erkennbar.
_UNC_HALB_RE = re.compile(
    r"(?<![\w\\:%}$.\])])\\(?P<host>(?=[\w.-]*\d)[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+"
    r"|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:local|lan|intern|int|corp))(?=\\)")
_FQDN_RE = re.compile(r"(?<![\w@./\\-])(?:[A-Za-z0-9-]+\.)+(?:local|lan|intern|int|corp)\b(?![\w.(-])")
_FQDN_FREI = re.compile(r"(?i)(?:^|\.)(?:example|beispiel|domain|domäne|firma|muster|test|who)\.|^name\.")


def _server(text: str) -> tuple[str, int]:
    n = 0

    def unc(m: re.Match) -> str:
        nonlocal n
        if _ist_rolle(m.group("host")):
            return m.group(0)
        n += 1
        return "\\\\" + SERVER

    def fqdn(m: re.Match) -> str:
        nonlocal n
        if _FQDN_FREI.search(m.group(0)) or _ist_rolle(m.group(0).rsplit(".", 1)[0]):
            return m.group(0)
        n += 1
        return SERVER
    text = _UNC_RE.sub(unc, text)
    text = _UNC_HALB_RE.sub(unc, text)
    return _FQDN_RE.sub(fqdn, text), n


# ── Kennwoerter ─────────────────────────────────────────────────────────────
KENNWORT = "(Kennwort entfernt)"

# ⚠ "PIN" nur gross und als ganzes Wort: ohne das traf es "MapPINg" und "NOPASSWD"
# (ECHT gemessen, alle Treffer des Beispiel-Musters waren so entstanden).
# Der Vorsatz ("Admin-Passwort") beginnt nur am Anfang eines Laufs (P4): mit ``\\b``
# las jeder Wortanfang in "a-a-a…" bis ans Ende (6.000 Zeichen = 0,5 s).
_KW_WORT = (r"(?:(?<![\w-])[A-Za-zäöüÄÖÜ-]*(?i:passwort|kennwort)(?:s|es)?\b|\b(?i:password|passphrase)\b|\bPIN\b)")
# Zugewiesener Wert: "Passwort: xyz", "Kennwort lautet 'xyz'", "password=xyz".
_KW_WERT_RE = re.compile(
    r"(?P<vor>" + _KW_WORT + r"[\"'“”]?\s*(?:ist|lautet|=|:|auf)\s*)"
    r"(?P<wert>[\"'„“”‚‘`][^\"'“”‘`\n]{3,40}[\"'“”‘`]|[^\s,;)]{4,40})")
# Beispiel oder Aufbau im selben Satz: "Passwort nach dem Muster (z. B. Abc[Jahr]#1)".
# Nennt der Satz dazwischen etwas anderes, gehoert das Beispiel dazu.
_KW_BEISPIEL_RE = re.compile(
    r"(?P<vor>" + _KW_WORT + r"(?:(?!(?i:benutzer|datei|konfiguration|server|feld|pfad|meldung))[^.;\n]){0,60}?\(?z\. ?B\.:? *)"
    r"(?P<wert>[\"'„“‚‘]?[^\s,;)\"'“”‘]{4,40}[\"'“”‘]?)")


def _sieht_geheim_aus(wert: str) -> bool:
    """Ein Kennwort mischt Buchstaben mit Ziffern oder Sonderzeichen – ein Wort
    ("falsch", "abgelaufen") oder ein Platzhalter ("<Kennwort>") tut das nicht."""
    w = wert.strip("\"'„“”‚‘’`.")
    # Auch ein offener Anfang ist ein Platzhalter: "[Kennwort entfernt]" der DLP
    # (Jira liefert Tickets schon geschwaerzt) zerfiel sonst in "[Kennwort" + Rest.
    if len(w) < 4 or re.match(r"[<\[{(«]", w) or re.fullmatch(r"[*xX•.]+", w):
        return False
    if re.search(r"[\\/]|\.(?:cnf|conf|ini|txt|xml|exe|cfg|sql|sh)$|^-{1,2}\w", w):
        return False                      # Pfad, Datei, Schalter
    buchst, ziffer = re.search(r"[A-Za-zÄÖÜäöü]", w), re.search(r"\d", w)
    return bool((buchst and ziffer) or (buchst and re.search(r"[#$!%&*+?{}\[\]@~^]", w))
                or re.fullmatch(r"\d{4,12}", w))


def _kennwoerter(text: str) -> tuple[str, int]:
    n = 0

    def ersetzen(m: re.Match) -> str:
        nonlocal n
        if not _sieht_geheim_aus(m.group("wert")):
            return m.group(0)
        n += 1
        ende = "." if m.group("wert").endswith(".") else ""
        return m.group("vor") + KENNWORT + ende
    text = _KW_WERT_RE.sub(ersetzen, text)
    return _KW_BEISPIEL_RE.sub(ersetzen, text), n


# ── Anonymisierer: Platzhalter, Geheimnisse, Kennnummern (seit 2026-12-09) ──
# Betreiber 2026-12-09: "beim Lösungsarchiv ist aktuell keine Anonymisierung
# vorgeschaltet, d.h. es koennten Geheimnisse in die Auswertung und damit in das
# Wissensarchiv gelangen". Seitdem maskiert ``loesungsarchiv`` den Ticketinhalt
# VOR dem Modell mit dem Anonymisierer (EINWEG, kein Rueckweg) – das Modell
# antwortet dann mit Platzhaltern wie «PERSON_1». Hier werden sie zu neutralen
# Begriffen, und dieselben Regeln wie im Anonymisierer und in der DLP laufen
# zusaetzlich ueber jeden Text (auch ueber den Altbestand in der Schranke).

ADRESSE = "(Anschrift entfernt)"
GEBURTSDATUM = "(Geburtsdatum entfernt)"
KENNNUMMER = "(Kennnummer entfernt)"

# Platzhalter-Art -> neutraler Begriff. Die Arten stammen aus ``anonym_regeln.KATEGORIE``.
NEUTRAL = {"PERSON": PERSON, "EMAIL": MAIL, "TELEFON": TELEFON, "ADRESSE": ADRESSE,
           "GEBURTSDATUM": GEBURTSDATUM, "GEHEIMNIS": KENNWORT}
_FINANZ_ARTEN = ("IBAN", "BIC", "KREDITKARTE", "STEUER_ID", "SV_NUMMER", "KV_NUMMER", "AUSWEIS")
for _a in _FINANZ_ARTEN:
    NEUTRAL[_a] = KENNNUMMER
# Art -> Zaehlname in den Funden (wie die uebrigen Arten dieses Filters).
_FUND = {"PERSON": "person", "EMAIL": "mail", "TELEFON": "telefon", "ADRESSE": "anschrift",
         "GEBURTSDATUM": "geburtsdatum", "GEHEIMNIS": "kennwort",
         **{a: "kennnummer" for a in _FINANZ_ARTEN}}
_ARTEN_RE = "|".join(sorted(NEUTRAL, key=len, reverse=True))
# ⚠ STRENG nur mit «»: ein nacktes "EMAIL_2" kann im Altbestand ein Feldname
# einer Konfiguration sein. Direkt nach dem Modell (``locker``) zaehlt auch die
# Form ohne Klammern – das Modell laesst sie gelegentlich weg.
_PLATZHALTER_STRENG = re.compile(r"«\s*(" + _ARTEN_RE + r")_\d{1,4}\s*»")
_PLATZHALTER_LOCKER = re.compile(r"(?:«\s*)?\b(" + _ARTEN_RE + r")_\d{1,4}\b(?:\s*»)?")


def platzhalter_ersetzen(text: str, locker: bool = False) -> tuple[str, dict]:
    """Platzhalter des Anonymisierers -> neutrale Begriffe. NIE zurueck zum
    Original: das Archiv ist fuer alle Leser der Wissensgruppe sichtbar."""
    funde: dict[str, int] = {}

    def ersetzen(m: re.Match) -> str:
        art = m.group(1)
        funde[_FUND[art]] = funde.get(_FUND[art], 0) + 1
        if NEUTRAL[art].endswith(".") and m.string[m.end():m.end() + 1] == ".":
            return NEUTRAL[art][:-1]       # "«PERSON_1»." -> "N. N.", nicht "N. N.."
        return NEUTRAL[art]
    rx = _PLATZHALTER_LOCKER if locker else _PLATZHALTER_STRENG
    return rx.sub(ersetzen, str(text or "")), funde


# Unsere eigenen Ersatzbegriffe: ein Treffer darin ist keiner (Stillstand).
MARKEN = (PERSON, MAIL, TELEFON, KUNDENNUMMER, SERVER, IP, KENNWORT, ADRESSE,
          GEBURTSDATUM, KENNNUMMER, "[Kennwort entfernt]")
_WERT_PLATZHALTER = re.compile(r"^[(\[<«{$%]|^(?:\*+|•+|x{3,}|\.{3,}|…)$")


def _in_marke(text: str, a: int, e: int) -> bool:
    """Ueberlappt [a, e) eine eigene Marke? Gesucht ab dem ersten Anfang, der
    noch in den Bereich reichen kann."""
    for marke in MARKEN:
        i = text.find(marke, max(0, a - len(marke) + 1))
        if 0 <= i < e:
            return True
    return False


# Eine Anschrift nur mit eindeutigem Strassenwort oder Postleitzahl: "Abholpfad 2"
# oder "Speicherweg 1" sind in Tickets Begriffe der Software, keine Anschrift.
_ANSCHRIFT_SICHER = re.compile(r"(?i)stra(?:ß|ss)e|str\.|gasse|allee|chaussee|\b\d{5}\b")


def bereiche_ersetzen(text: str, bereiche) -> tuple[str, dict]:
    """``bereiche``: (start, ende, art) mit einer Art aus ``NEUTRAL`` (sonst gilt
    sie als Geheimnis). Ueberlappungen: der fruehere/laengere Bereich gewinnt.
    Bereiche, die in einer eigenen Marke liegen, zaehlen nicht."""
    funde: dict[str, int] = {}
    teile, pos = [], 0
    for a, e, art in sorted(bereiche, key=lambda b: (b[0], -(b[1] - b[0]))):
        if a < pos or e <= a or _in_marke(text, a, e):
            continue
        art = art if art in NEUTRAL else "GEHEIMNIS"
        teile += [text[pos:a], NEUTRAL[art]]
        funde[_FUND[art]] = funde.get(_FUND[art], 0) + 1
        pos = e
    if not funde:
        return text, {}
    teile.append(text[pos:])
    return "".join(teile), funde


def _geheimer_wert(wert: str) -> bool:
    w = wert.strip()
    if _WERT_PLATZHALTER.match(w):
        return False
    if w.startswith("-----BEGIN") or (len(w) >= 20 and not re.search(r"[\s\\/]", w)):
        return True                        # Schluessel, Token: lang und ohne Pfadzeichen
    return _sieht_geheim_aus(w)


def _regeltreffer(text: str, geheim=None) -> list:
    """Geheimnisse (``geheim``: ``dlp.treffer`` – Muster UND hinterlegte Werte;
    ohne: nur die Muster aus ``anonym_regeln``), Kennnummern mit Pruefziffer,
    Anschriften und Geburtsdaten. E-Mail und Telefon bleiben bei den
    abgestimmten Mustern oben (Funktionsadressen, Abrechnungsziffern)."""
    from backend import anonym_regeln as regeln
    raus = []
    # Ein hinterlegter Wert zaehlt immer; ein Muster-Treffer nur, wenn der Wert
    # wie ein Kennwort aussieht – "Passwort ist falsch" ist eine Fehlermeldung.
    if geheim is not None:
        bereiche = list(geheim(text))
    else:
        bereiche = [(t.start, t.ende, "muster") for t in regeln.finden(text, ("geheimnis",))]
    for a, e, art in bereiche:
        if art == "hinterlegt" or _geheimer_wert(text[a:e]):
            raus.append((a, e, "GEHEIMNIS"))
    for t in regeln.finden(text, ("finanz", "kontakt")):
        if t.art == "ADRESSE" and not _ANSCHRIFT_SICHER.search(text[t.start:t.ende]):
            continue
        if t.art in _FINANZ_ARTEN or t.art in ("ADRESSE", "GEBURTSDATUM"):
            raus.append((t.start, t.ende, t.art))
    return raus


# ── Zusammen ────────────────────────────────────────────────────────────────

def saeubern(text: str, namen: list[tuple[str, str]] | None = None,
             geheim=None, locker: bool = False) -> tuple[str, dict]:
    """(bereinigter Text, {Art: Anzahl}). ``namen`` aus ``namen_aus``,
    ``geheim`` = ``dlp.treffer`` (hinterlegte Kennwoerter), ``locker`` = auch
    Platzhalter ohne «» (nur direkt nach dem Modell).

    Reihenfolge: Platzhalter und Kennwoerter zuerst – ein Kennwort mit ``@``
    saehe sonst wie eine E-Mail-Adresse aus und bliebe halb stehen.

    Wiederholt bis zum Stillstand: ein Treffer kann den naechsten verdecken
    ("Prof. A zu Prof. B"), und der zweite Aufruf aenderte dann erneut etwas."""
    s = str(text or "")
    funde: dict[str, int] = {}
    for _ in range(DURCHGAENGE):
        neu = _ein_durchgang(s, namen, funde, geheim, locker)
        if neu == s:
            break
        s = neu
    return s, funde


DURCHGAENGE = 6


def _ein_durchgang(s: str, namen: list[tuple[str, str]] | None, funde: dict,
                   geheim=None, locker: bool = False) -> str:

    def zaehlen(art: str, erg: tuple[str, int]) -> str:
        if erg[1]:
            funde[art] = funde.get(art, 0) + erg[1]
        return erg[0]

    def mehrere(erg: tuple[str, dict]) -> str:
        for art, n in erg[1].items():
            funde[art] = funde.get(art, 0) + n
        return erg[0]
    s = mehrere(platzhalter_ersetzen(s, locker))
    s = mehrere(bereiche_ersetzen(s, _regeltreffer(s, geheim)))
    s = zaehlen("kennwort", _kennwoerter(s))
    s = zaehlen("mail", _mails(s))
    s = zaehlen("telefon", _telefon(s))
    s = zaehlen("kundennummer", _KUNDENNR_RE.subn(KUNDENNUMMER, s))
    s = zaehlen("server", _server(s))
    s = zaehlen("ip", _ips(s))
    s = zaehlen("person", _personen(s))
    if namen:
        s = zaehlen("person", _bekannte(s, namen))
    return zaehlen("einrichtung", _einrichtungen(s))


def eintrag_saeubern(e: dict, namen: list[tuple[str, str]] | None = None,
                     geheim=None, locker: bool = False) -> dict:
    """Titel, Problem, Loesung und Schlagworte in place bereinigen.

    Rueckgabe: {Art: Anzahl}, leer = nichts gefunden und nichts geaendert. Ein
    Schlagwort mit Fund faellt ganz weg – "N. N." ist kein Schlagwort."""
    funde: dict[str, int] = {}

    def dazu(f: dict) -> None:
        for k, v in f.items():
            funde[k] = funde.get(k, 0) + v
    for feld in ("titel", "problem", "loesung"):
        neu, f = saeubern(e.get(feld), namen, geheim, locker)
        if f:
            e[feld] = neu
            dazu(f)
    worte = e.get("schlagworte")
    if isinstance(worte, list):
        bleibt = []
        for w in worte:
            _, f = saeubern(w, namen, geheim, locker)
            if f:
                dazu(f)
            else:
                bleibt.append(w)
        if len(bleibt) != len(worte):
            e["schlagworte"] = bleibt
    return funde
