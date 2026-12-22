"""Exchange-Anbindung fuer den E-Mail-Skill: EWS als Regelweg, IMAP/SMTP als Rueckfall.

Warum ZWEI Kanaele (Vorgabe 2026-08-12): EWS (Exchange Web Services) ist der
einzige Weg, der alles kann, was die Regeln brauchen – Ordnerbaum lesen,
verschieben, echte Weiterleitung MIT Originalanhaengen, Entwurf im Postfach
ablegen, Kategorie setzen. IMAP/SMTP koennen davon nur einen Teil, sind aber
oft noch offen, wenn EWS gesperrt ist. Deshalb: EWS zuerst, IMAP als
Ausweichkanal.

DER RUECKFALL GREIFT NIE BEI EINEM ANMELDEFEHLER. Zwei Gruende, beide wichtig:
  1. Ein zweiter Anmeldeversuch mit demselben falschen Kennwort zaehlt in der
     AD-Sperrpolitik ein zweites Mal – zwei Kanaele wuerden ein Konto doppelt
     so schnell aussperren.
  2. Der Grund wuerde verschleiert: der Benutzer sieht dann einen IMAP-Fehler,
     obwohl sein Kennwort das Problem ist.
Der Rueckfall gilt ausschliesslich fuer KANAL-Fehler (exchangelib fehlt, EWS-URL
nicht auffindbar, Endpunkt antwortet 404/501, Verbindung abgelehnt).

Alle Aufrufe hier sind BLOCKIEREND (Netzwerk, imaplib, exchangelib). Aufrufer
muessen sie in ``asyncio.to_thread`` legen – ein synchroner Netzaufruf im
Event-Loop friert den ganzen Dienst ein (dieselbe Falle wie bei der
WhatsApp-Bridge und ``/api/knowledge/mounts``).

Fehler kommen als ``MailFehler`` mit einer ``kategorie`` heraus, damit der
Aufrufer entscheiden kann (Rueckfall ja/nein) und die Oberflaeche einen
verstaendlichen Satz zeigen kann, statt eines rohen Protokolltextes.
"""

from __future__ import annotations

import email
import email.header
import email.utils
import functools
import imaplib
import mimetypes
import re
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

# ── Fehlerkategorien ────────────────────────────────────────────────────────
# "auth"      – Anmeldung abgelehnt. KEIN Rueckfall (siehe Modulkopf).
# "kanal"     – dieser Kanal steht nicht zur Verfuegung → Rueckfall erlaubt.
# "netz"      – Server nicht erreichbar/Zeitueberschreitung.
# "nicht_da"  – Nachricht/Ordner gibt es nicht.
# "grenze"    – der Kanal kann das nicht (z.B. IMAP kann keine echte Weiterleitung).
# "eingabe"   – Aufruf war falsch (fehlender Empfaenger o.ae.).
# "fehler"    – alles andere.
# "vorhanden" (2026-08-26) heisst: der Vorgang wuerde etwas Bestehendes
# ueberschreiben und braucht dafuer eine ausdrueckliche Ansage. Eine EIGENE
# Kategorie, weil der Aufrufer daran die Rueckfrage aufhaengt (HTTP 409) - ueber
# "eingabe" waere sie nur am Text der Meldung erkennbar, und ein Waechter, der
# Meldungstexte vergleicht, bricht beim ersten Umformulieren.
# "gedrosselt" (Befund R3, 2026-12-21): Anmeldung mit unbewaehrten Zugangsdaten
# abgewiesen, BEVOR sie den Server erreicht (``anmelde_drossel``). Kein
# Anmeldefehler – zaehlt nicht gegen den Aussetzer; der Aufrufer antwortet 429.
KATEGORIEN = ("auth", "kanal", "netz", "nicht_da", "grenze", "eingabe", "vorhanden",
              "gedrosselt", "fehler")

# Kanaele, bei denen ein Rueckfall auf IMAP/SMTP sinnvoll ist.
_RUECKFALL_KATEGORIEN = {"kanal"}


class MailFehler(Exception):
    """Fehler eines Mail-Vorgangs mit Einordnung fuer Aufrufer und Oberflaeche."""

    def __init__(self, nachricht: str, kategorie: str = "fehler", kanal: str = ""):
        super().__init__(nachricht)
        self.kategorie = kategorie if kategorie in KATEGORIEN else "fehler"
        self.kanal = kanal

    def __str__(self) -> str:  # pragma: no cover - triviale Darstellung
        return super().__str__()


# ── Datenhaltung ────────────────────────────────────────────────────────────

@dataclass
class MailKonto:
    """Alles, was zum Anmelden an EINEM Postfach gebraucht wird.

    ``adresse`` ist die primaere SMTP-Adresse des Postfachs, ``benutzer`` der
    Anmeldename (bei Exchange oft ``DOMAENE\\benutzer`` oder der UPN). Beides
    getrennt, weil es sich in AD-Umgebungen regelmaessig unterscheidet.
    """
    adresse: str = ""
    benutzer: str = ""
    passwort: str = ""
    kanal: str = "auto"              # auto | ews | imap
    # EWS
    # Ohne ews_url gibt es KEINEN EWS-Kanal: Autodiscover ist entfernt
    # (2026-12-22). Es leitete den Server aus der Domain der frei eintippbaren
    # Postfachadresse ab und schickte die Anmeldedaten dorthin.
    ews_url: str = ""                # z.B. https://mail.firma.de/EWS/Exchange.asmx
    auth_typ: str = "auto"           # auto | basic | ntlm
    # IMAP/SMTP (Rueckfall)
    imap_host: str = ""
    imap_port: int = 993
    imap_ssl: bool = True
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_starttls: bool = True
    # Ordnernamen (koennen je Sprache/Server abweichen)
    ordner_eingang: str = "INBOX"
    ordner_entwuerfe: str = ""       # leer = Standardordner des Kanals
    ordner_gesendet: str = ""
    zeitlimit: int = 30              # Sekunden je Netzaufruf
    # Befund R3: ``bei_erfolg`` wird nach dem ERSTEN gelungenen Vorgang einmal
    # gerufen (``mail_accounts.konto_fuer`` vermerkt die Zugangsdaten dann als
    # bewaehrt), ``bei_anmeldefehler`` bei jeder abgelehnten Anmeldung.
    bei_erfolg: object = field(default=None, repr=False, compare=False)
    bei_anmeldefehler: object = field(default=None, repr=False, compare=False)

    def gueltig(self) -> tuple[bool, str]:
        """Reicht das zum Anmelden? Rueckgabe (ok, Grund)."""
        if not (self.adresse or "").strip():
            return False, "Es fehlt die E-Mail-Adresse des Postfachs."
        if not (self.passwort or "").strip():
            return False, "Es fehlt das Kennwort."
        if self.kanal == "imap" and not (self.imap_host or "").strip():
            return False, "Kanal IMAP gewaehlt, aber kein IMAP-Server hinterlegt."
        if self.kanal == "ews" and not (self.ews_url or "").strip():
            return False, "Kanal EWS gewaehlt, aber keine EWS-URL hinterlegt."
        return True, ""

    def anmeldename(self) -> str:
        return (self.benutzer or "").strip() or (self.adresse or "").strip()


@dataclass
class MailNachricht:
    """Eine E-Mail in der Form, die Werkzeuge und Regel-Laeufe sehen.

    ``id`` ist die kanal-eigene Kennung (EWS: ItemId, IMAP: UID im Ordner) und
    nur zusammen mit ``ordner`` eindeutig. ``schluessel`` ist die STABILE
    Kennung fuer die Verarbeitungs-Buchhaltung: die Message-ID des Kopfes, die
    ein Verschieben zwischen Ordnern ueberlebt.
    """
    id: str = ""
    schluessel: str = ""
    ordner: str = "INBOX"
    von: str = ""
    von_name: str = ""
    an: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    betreff: str = ""
    datum: str = ""                  # ISO-8601
    zeitstempel: float = 0.0
    text: str = ""
    ungelesen: bool = True
    kategorien: list[str] = field(default_factory=list)
    anhaenge: list[str] = field(default_factory=list)
    hat_anhaenge: bool = False
    # Gespraechskennung (EWS ConversationId) – nur Suche/Verlauf setzen sie.
    gespraech: str = ""
    # Was beim Einlesen wegfiel (unsichtbarer Text, ``mail_sichtbar.hinweis``) –
    # ein eigenes Feld, damit es nie als Zitat in einer Antwort landet.
    hinweis: str = ""
    # Der entfernte Text – nur fuer Pruefungen im Server, NIE an ein Modell.
    verborgen: str = field(default="", repr=False)
    # Wurde der GANZE Rumpf gelesen (sichtbar + verborgen)? Nur dann laesst sich das
    # Original vor einer Weiterleitung auf Kennwoerter pruefen (Befund Q14). Gesetzt nur
    # von ``_text_setzen``; jede andere Herkunft gilt als nicht geprueft.
    vollstaendig: bool = field(default=False, repr=False)
    # Hat die Sichtbarkeitspruefung den Text ZURUECKGEHALTEN (Pool voll, Frist,
    # Pruefung gescheitert – ``mail_sichtbar.Ergebnis.zurueckgehalten``)? Dann ist
    # ``text`` leer und darf kein Modell erreichen. Eigenes Merkmal (2026-12-20):
    # ``vollstaendig`` ist auch bei einer bloss gekuerzten Mail False, die laufen
    # soll – und der Hinweis-Satz ist Anzeigetext, keine Kennung. Gesetzt nur von
    # ``_text_setzen`` (alle Lesewege: EWS ``_voll``, IMAP ``lesen``, Add-in).
    zurueckgehalten: bool = field(default=False, repr=False)
    # Der ROHE Rumpf, wie er beim Einlesen ankam (HTML samt Kommentaren und
    # Attributen, Textteil) – nur fuer die Pruefung vor einer Weiterleitung, die das
    # GANZE Original serverseitig mitschickt (2026-12-18), NIE an ein Modell.
    roh_html: str = field(default="", repr=False)
    roh_text: str = field(default="", repr=False)
    # ``anhang_laden(endungen) -> [(name, bytes|None), …]``: Inhalt der Anhaenge mit
    # diesen Endungen, erst bei Bedarf geholt (EWS laedt je Anhang nach). ``None`` =
    # der Kanal kann es nicht – dann gilt ein Original mit Anhaengen als ungeprueft.
    anhang_laden: object = field(default=None, repr=False, compare=False)

    def kurz(self, text_max: int = 4000) -> dict:
        """Fuer die Uebergabe an das Modell bzw. die Oberflaeche."""
        t = self.text or ""
        gekuerzt = len(t) > text_max
        return {
            "id": self.id,
            "ordner": self.ordner,
            "von": self.von,
            "von_name": self.von_name,
            "an": self.an,
            "cc": self.cc,
            "betreff": self.betreff,
            "datum": self.datum,
            "ungelesen": self.ungelesen,
            "kategorien": self.kategorien,
            "anhaenge": self.anhaenge,
            "text": (t[:text_max] + "\n… [Text gekuerzt, %d Zeichen insgesamt]" % len(t)) if gekuerzt else t,
            "text_gekuerzt": gekuerzt,
        }


# ── gemeinsame Helfer ───────────────────────────────────────────────────────

_HTML_FORM = re.compile(r"(?i)<(?:html|body|div|p|br|span|table|font|!doctype|style|meta)\b")


def html_zu_text(html: str) -> str:
    """Nur der SICHTBARE Text einer HTML-Nachricht (``backend/mail_sichtbar.py``).

    Bewusst KEIN HTML an das Modell: eine HTML-Mail besteht zu neun Zehnteln aus
    Stil-Attributen und Layout-Tabellen. Und was der Empfaenger nicht sieht, soll
    auch das Modell nicht lesen – dort versteckt man Anweisungen.
    """
    from backend import mail_sichtbar
    return mail_sichtbar.aus_html(html).text


def _text_setzen(n: "MailNachricht", html: str, text: str) -> None:
    """Rumpf und Hinweis einer gelesenen Nachricht setzen – fuer BEIDE Kanaele.

    Gibt es einen HTML-Teil, gilt NUR er: den zeigt das Mailprogramm. Der
    beigelegte Nur-Text-Teil darf etwas voellig anderes enthalten, ohne dass der
    Empfaenger es je sieht. Ebenso Exchanges eigene Textfassung (``text_body``):
    sie entsteht aus dem HTML samt seinen unsichtbaren Stellen.
    """
    from backend import mail_sichtbar
    e = mail_sichtbar.aus_html(html) if (html or "").strip() else mail_sichtbar.aus_text(text)
    n.text = e.text
    n.hinweis = mail_sichtbar.hinweis(e)
    n.verborgen = e.verborgen
    # Zurueckgehalten (kein Text), gekuerzt (nur der Anfang) oder Verborgenes an der
    # Grenze abgeschnitten: ein Teil des Rumpfs blieb ungelesen
    # (eigenes Merkmal der Sammelstelle, nicht die geglaettete Laenge – 2026-12-18)
    n.vollstaendig = not (e.zurueckgehalten or e.gekuerzt or e.verborgen_abgeschnitten)
    n.zurueckgehalten = bool(e.zurueckgehalten)
    n.roh_html, n.roh_text = str(html or ""), str(text or "")
    n.betreff = mail_sichtbar.zeichen_saeubern(n.betreff)[0]
    n.von_name = mail_sichtbar.zeichen_saeubern(n.von_name)[0]


_ANKER_ADAPTER = None


def _anker_adapter_klasse():
    """HTTP-Adapter fuer exchangelib, der JEDE Anfrage geprueft schickt.

    ``verify`` kommt je Anfrage aus ``mail_tls.requests_verify``: das Buendel
    mit genau dem verankerten Zertifikat, sonst ``True``. Nie ``False``.
    """
    global _ANKER_ADAPTER
    if _ANKER_ADAPTER is None:
        import requests.adapters  # noqa: PLC0415

        class _AnkerAdapter(requests.adapters.HTTPAdapter):
            def send(self, request, **kwargs):
                from backend import mail_tls  # noqa: PLC0415
                kwargs["verify"] = mail_tls.requests_verify(request.url)
                return super().send(request, **kwargs)

        _ANKER_ADAPTER = _AnkerAdapter
    return _ANKER_ADAPTER


def _tls_adapter_setzen() -> None:
    """EWS-Verbindungen IMMER mit Zertifikatspruefung (BSI-Abgleich, Skill email).

    exchangelib waehlt den HTTP-Adapter ueber eine **prozessweite
    Klassenvariable** (``BaseProtocol.HTTP_ADAPTER_CLS``). Bis 2026-10-12 stand
    hier ein Schalter, der sie auf ``NoVerifyHTTPAdapter`` setzen konnte – das
    Domaenenkennwort ging dann an jeden, der sich dazwischenstellt. Einen Weg
    zu "keine Pruefung" gibt es nicht mehr; ein selbst ausgestelltes
    Zertifikat wird verankert (``mail_tls``). Gesetzt wird bei JEDEM Aufbau,
    damit ein anderer Code, der die Klassenvariable verstellt, nicht still
    gewinnt.
    """
    try:
        from exchangelib.protocol import BaseProtocol  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return
    ziel = _anker_adapter_klasse()
    if BaseProtocol.HTTP_ADAPTER_CLS is not ziel:
        BaseProtocol.HTTP_ADAPTER_CLS = ziel


def ews_url_normieren(wert: str) -> str:
    """Macht aus einer Servereingabe eine vollstaendige EWS-Adresse.

    Ein Administrator traegt erfahrungsgemaess den HOSTNAMEN ein
    (``exchange.firma.de``) – exchangelib braucht aber die volle Adresse des
    Endpunkts. Ohne diese Normierung scheitert die Verbindung mit einer Meldung
    ueber ein ungueltiges Schema, und niemand verbindet das mit dem Eingabefeld.

    Ergaenzt wird nur, was fehlt: Schema (https) und der Standardpfad
    ``/EWS/Exchange.asmx``. Ein bereits vollstaendiger Pfad bleibt unangetastet –
    manche Haeuser veroeffentlichen EWS hinter einem eigenen Pfad, und den darf
    eine Bequemlichkeitsfunktion nicht ueberschreiben.
    """
    u = (wert or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    ohne_schema = u.split("://", 1)[1]
    if "/" not in ohne_schema.rstrip("/") or not ohne_schema.split("/", 1)[1].strip("/"):
        u = u.rstrip("/") + "/EWS/Exchange.asmx"
    return u


def _adressliste(wert) -> list[str]:
    """Nimmt Liste, Komma-/Semikolontext oder None und liefert saubere Adressen."""
    if not wert:
        return []
    if isinstance(wert, str):
        teile = re.split(r"[,;]", wert)
    else:
        teile = list(wert)
    raus = []
    for t in teile:
        t = str(t or "").strip()
        if not t:
            continue
        # "Name <adresse@x>" → adresse@x
        name, adr = email.utils.parseaddr(t)
        raus.append((adr or t).strip())
    return [a for a in raus if a]


def _pruefe_empfaenger(adressen: list[str]) -> None:
    if not adressen:
        raise MailFehler("Es ist kein Empfaenger angegeben.", "eingabe")
    for a in adressen:
        if "@" not in a or a.startswith("@") or a.endswith("@"):
            raise MailFehler("Keine gueltige E-Mail-Adresse: %s" % a, "eingabe")


def _iso(dt) -> str:
    try:
        if isinstance(dt, (int, float)):
            dt = datetime.fromtimestamp(dt, timezone.utc)
        if dt is None:
            return ""
        if getattr(dt, "tzinfo", None) is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return ""


def _stempel(dt) -> float:
    try:
        if isinstance(dt, (int, float)):
            return float(dt)
        if dt is None:
            return 0.0
        if getattr(dt, "tzinfo", None) is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def _einordnen(e: Exception, kanal: str) -> MailFehler:
    """Ordnet eine fremde Ausnahme in unsere Kategorien ein.

    Bewusst ueber Klassen-NAMEN und Text statt ueber Import der Fehlerklassen:
    exchangelib hat seine Fehlerklassen zwischen Versionen umbenannt und
    verschoben. Ein Modul, das die Klassen importiert, bricht dann beim Import –
    also genau dort, wo es nichts mehr melden kann.
    """
    if isinstance(e, MailFehler):
        return e
    name = type(e).__name__
    txt = str(e) or name
    tief = txt.lower()

    if isinstance(e, ModuleNotFoundError) or "no module named" in tief:
        return MailFehler(txt, "kanal", kanal)
    if name in ("UnauthorizedError", "CredentialsExpiredError", "AccountIsLocked",
                "InvalidPassword") or "unauthorized" in tief or "401" in tief \
            or "authentication failed" in tief or "logon" in tief and "fail" in tief \
            or "invalid credentials" in tief or "authenticationfailed" in tief:
        return MailFehler(txt, "auth", kanal)
    if name in ("AutoDiscoverFailed", "AutoDiscoverCircularRedirect",
                "RedirectError", "EWSWarning") or "autodiscover" in tief:
        return MailFehler(txt, "kanal", kanal)
    if "404" in tief or "501" in tief or "not implemented" in tief \
            or "connection refused" in tief or "name or service not known" in tief \
            or "no address associated" in tief:
        return MailFehler(txt, "kanal", kanal)
    if name in ("ErrorItemNotFound", "ErrorFolderNotFound", "ErrorNonExistentMailbox") \
            or "not found" in tief or "nicht gefunden" in tief:
        return MailFehler(txt, "nicht_da", kanal)
    if isinstance(e, (TimeoutError, ssl.SSLError)) or "timed out" in tief \
            or "timeout" in tief or name in ("TransportError", "RateLimitError",
                                             "ServerBusy", "SSLError"):
        return MailFehler(txt, "netz", kanal)
    if isinstance(e, OSError):
        return MailFehler(txt, "netz", kanal)
    return MailFehler(txt, "fehler", kanal)


def klartext(f: MailFehler) -> str:
    """Ein Satz, aus dem hervorgeht, was zu tun ist.

    Der rohe Protokolltext ("ErrorNonExistentMailbox", "b'LOGIN failed'") sagt
    weder Benutzer noch Modell, was zu aendern ist – und ein Modell, das den
    Grund nicht versteht, wiederholt den Versuch.
    """
    k = f.kategorie
    if k == "auth":
        return ("Anmeldung am Postfach abgelehnt. Benutzername und Kennwort im "
                "E-Mail-Bereich pruefen (bei Exchange ggf. DOMAENE\\Benutzer oder "
                "die UPN-Form benutzer@firma.de). Achtung: weitere Fehlversuche "
                "koennen das Konto in der Domaene sperren. Meldung des Servers: %s" % f)
    if k == "kanal":
        return ("Dieser Zugangsweg steht nicht zur Verfuegung (%s). Ist EWS am "
                "Exchange freigegeben, bzw. sind IMAP/SMTP-Server hinterlegt? "
                "Meldung: %s" % (f.kanal or "?", f))
    if k == "netz":
        return ("Der Mailserver war nicht erreichbar (Zeitueberschreitung oder "
                "Netzfehler). Meldung: %s" % f)
    if k == "nicht_da":
        return "Nachricht oder Ordner gibt es nicht (mehr): %s" % f
    if k == "grenze":
        return str(f)
    if k in ("eingabe", "gedrosselt"):
        return str(f)
    return "Mail-Fehler: %s" % f


# ═══════════════════════════════════════════════════════════════════════════
# EWS-Kanal (exchangelib)
# ═══════════════════════════════════════════════════════════════════════════

class _Ews:
    """EWS-Zugriff. exchangelib wird LAZY importiert.

    Der Import darf nicht auf Modulebene stehen: exchangelib ist eine
    Abhaengigkeit des E-Mail-Skills und beim Backend-Start nicht zwangslaeufig
    vorhanden. Ein Import-Fehler hier ist ein KANAL-Fehler (Rueckfall auf IMAP),
    kein Programmfehler.
    """

    kanal = "ews"

    def __init__(self, konto: MailKonto):
        self.konto = konto
        self._acc = None
        self._mod = None

    # ── Verbindung ──────────────────────────────────────────────────────────
    def _lib(self):
        if self._mod is not None:
            return self._mod
        try:
            import exchangelib  # noqa: PLC0415
        except Exception as e:  # noqa: BLE001
            raise MailFehler(
                "exchangelib ist nicht installiert – der EWS-Kanal steht nicht zur "
                "Verfuegung (Skill 'E-Mail' aktivieren installiert es nach). %s" % e,
                "kanal", "ews") from e
        self._mod = exchangelib
        return exchangelib

    def _konto(self):
        if self._acc is not None:
            return self._acc
        k = self.konto
        # OHNE EINGETRAGENE URL KEIN EWS (2026-12-22). Vorher lief hier
        # Autodiscover: exchangelib leitete den Server aus der Domain von
        # ``k.adresse`` ab – die tippt der Benutzer frei ein. Mit
        # ``x@fremde-domain`` baute der Server Verbindungen zu einer fremden
        # Domain auf und lieferte dort Anmeldename und Kennwort ab. Gemessen
        # 2026-12-22: DEV und ECHT tragen beide eine ews_url, der Weg wurde
        # nicht gebraucht. Kategorie "kanal": bei Kanal "auto" geht es ohne
        # Netzrundreise weiter zu IMAP.
        if not (k.ews_url or "").strip():
            raise MailFehler("Keine EWS-URL hinterlegt – der EWS-Kanal steht nicht "
                             "zur Verfuegung (Autodiscover wird nicht benutzt).",
                             "kanal", "ews")
        xl = self._lib()
        try:
            _tls_adapter_setzen()

            creds = xl.Credentials(username=k.anmeldename(), password=k.passwort)
            zugriff = getattr(xl, "DELEGATE", "delegate")

            # Immer die eingetragene Adresse, nie Autodiscover (siehe oben).
            kwargs = {"service_endpoint": ews_url_normieren(k.ews_url),
                      "credentials": creds}
            auth = self._auth_typ(xl)
            if auth is not None:
                kwargs["auth_type"] = auth
            cfg = xl.Configuration(**kwargs)
            self._acc = xl.Account(primary_smtp_address=k.adresse, config=cfg,
                                   autodiscover=False, access_type=zugriff)
            return self._acc
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def _auth_typ(self, xl):
        t = (self.konto.auth_typ or "auto").lower()
        if t == "ntlm":
            return getattr(xl, "NTLM", None)
        if t == "basic":
            return getattr(xl, "BASIC", None)
        return None  # auto: exchangelib probiert selbst

    # ── Ordner ──────────────────────────────────────────────────────────────
    def _ordner(self, name: str):
        """Ordner nach Name finden – Standardnamen zuerst, dann Suche im Baum."""
        acc = self._konto()
        n = (name or "").strip()
        standard = {
            "": acc.inbox, "inbox": acc.inbox, "eingang": acc.inbox,
            "posteingang": acc.inbox,
            "drafts": acc.drafts, "entwuerfe": acc.drafts, "entwürfe": acc.drafts,
            "sent": acc.sent, "gesendet": acc.sent,
            "trash": acc.trash, "papierkorb": acc.trash, "geloescht": acc.trash,
            "junk": getattr(acc, "junk", None), "spam": getattr(acc, "junk", None),
        }
        treffer = standard.get(n.lower())
        if treffer is not None:
            return treffer
        # Pfad "Eingang/Rechnungen" oder blosser Name irgendwo im Baum
        teile = [p for p in re.split(r"[/\\]", n) if p]
        aktuell = acc.msg_folder_root
        try:
            if len(teile) > 1:
                for t in teile:
                    aktuell = aktuell / t
                return aktuell
            for f in acc.msg_folder_root.walk():
                if (f.name or "").lower() == n.lower():
                    return f
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        raise MailFehler("Ordner '%s' gibt es im Postfach nicht." % name, "nicht_da", "ews")

    def ordner_liste(self) -> list[dict]:
        acc = self._konto()
        raus = []
        try:
            for f in acc.msg_folder_root.walk():
                # Nur Nachrichten-Ordner: Kalender/Kontakte haben hier nichts zu suchen
                if getattr(f, "CONTAINER_CLASS", None) not in (None, "IPF.Note"):
                    continue
                raus.append({
                    "name": f.name or "",
                    "pfad": self._pfad(f, acc),
                    "anzahl": int(getattr(f, "total_count", 0) or 0),
                    "ungelesen": int(getattr(f, "unread_count", 0) or 0),
                })
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        raus.sort(key=lambda x: x["pfad"].lower())
        return raus

    @staticmethod
    def _pfad(f, acc) -> str:
        teile, cur = [], f
        try:
            while cur is not None and cur != acc.msg_folder_root:
                teile.append(cur.name or "")
                cur = cur.parent
        except Exception:  # noqa: BLE001
            pass
        return "/".join(reversed([t for t in teile if t])) or (f.name or "")

    # ── Lesen ───────────────────────────────────────────────────────────────
    def liste(self, ordner: str = "", seit: float = 0.0, limit: int = 25,
              nur_ungelesen: bool = False, suche: str = "") -> list[MailNachricht]:
        f = self._ordner(ordner)
        try:
            q = f.all()
            if seit:
                q = q.filter(datetime_received__gt=self._dt(seit))
            if nur_ungelesen:
                q = q.filter(is_read=False)
            if suche:
                q = q.filter(subject__contains=suche)
            q = q.order_by("-datetime_received")
            felder = ("id", "subject", "sender", "to_recipients", "cc_recipients",
                      "datetime_received", "is_read", "categories", "has_attachments",
                      "message_id")
            try:
                q = q.only(*felder)
            except Exception:  # noqa: BLE001
                pass  # aeltere Version kennt ein Feld nicht: dann alles holen
            pfad = self._pfad(f, self._konto())
            return [self._kopf(m, pfad) for m in q[:max(1, int(limit or 25))]]
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def _dt(self, stempel: float):
        xl = self._lib()
        dt = datetime.fromtimestamp(float(stempel), timezone.utc)
        try:
            return xl.EWSDateTime.from_datetime(dt)
        except Exception:  # noqa: BLE001
            return dt

    def _kopf(self, m, ordner: str) -> MailNachricht:
        absender = getattr(m, "sender", None)
        return MailNachricht(
            id=str(getattr(m, "id", "") or ""),
            schluessel=str(getattr(m, "message_id", "") or "") or str(getattr(m, "id", "") or ""),
            ordner=ordner,
            von=(getattr(absender, "email_address", "") or "") if absender else "",
            von_name=(getattr(absender, "name", "") or "") if absender else "",
            an=[x.email_address for x in (getattr(m, "to_recipients", None) or []) if getattr(x, "email_address", None)],
            cc=[x.email_address for x in (getattr(m, "cc_recipients", None) or []) if getattr(x, "email_address", None)],
            betreff=getattr(m, "subject", "") or "",
            datum=_iso(getattr(m, "datetime_received", None)),
            zeitstempel=_stempel(getattr(m, "datetime_received", None)),
            ungelesen=not bool(getattr(m, "is_read", True)),
            kategorien=list(getattr(m, "categories", None) or []),
            hat_anhaenge=bool(getattr(m, "has_attachments", False)),
        )

    def _suche_item(self, msg_id: str):
        """Nachricht anhand der ItemId holen (ordnerunabhaengig).

        ``account.fetch(ids=[...])`` ist der direkte Weg und braucht keinen
        Ordner – wichtig, weil eine Regel eine Nachricht verschiebt und die
        Folge-Aktion sie danach im alten Ordner nicht mehr faende.
        """
        acc = self._konto()
        gruende: list[str] = []

        # WEG 1: GetItem ueber die Kennung. `fetch()` erwartet
        # **(id, changekey)-TUPEL** oder Item-Objekte – KEINE nackten
        # Zeichenketten (so steht es im Docstring von Account.fetch, exchangelib
        # 5.6). Mit `ids=[msg_id]` schlug der Aufruf fehl, und weil der Fehler
        # hier mit `except Exception: pass` verschluckt wurde, war der Grund
        # unsichtbar. Der Changekey darf None sein.
        try:
            for m in acc.fetch(ids=[(msg_id, None)]):
                # fetch() liefert Ausnahmen IN der Ergebnisfolge, nicht als
                # Wurf – ein `isinstance`-Test allein und dann stilles
                # Weiterlaufen verliert die Begruendung.
                if isinstance(m, Exception):
                    gruende.append("fetch: %s" % m)
                    continue
                return m
        except Exception as e:  # noqa: BLE001
            gruende.append("fetch: %s" % e)

        # WEG 2: `get(id=…)` je Standardordner. exchangelib erlaubt GENAU diese
        # Form (QuerySet.get ist auf {id} bzw. {id, changekey} gesondert
        # behandelt) und macht daraus ebenfalls ein GetItem.
        #
        # NIEMALS `filter(id=…)`: daraus wird eine Restriction, und EWS lehnt sie
        # ab – "EWS does not support filtering on field 'id'". Genau das hat am
        # 2026-08-12 im Betrieb JEDE Aktion einer Regel blockiert (Antworten,
        # Lesen, Verschieben), und die Meldung nannte den Ordner-Rueckfall,
        # nicht den eigentlich gescheiterten ersten Weg.
        # FALLSTRICK: die Standardordner sind PROPERTIES, die beim Zugriff eine
        # Ausnahme werfen koennen, wenn der Server sie nicht kennt
        # ("Could not find distinguished folder 'archiveroot'" – auf DEV genau so
        # passiert). `getattr(..., None)` faengt das NICHT, es faengt nur
        # AttributeError. Deshalb wird jeder Ordner einzeln und geschuetzt geholt.
        for name in ("inbox", "drafts", "sent", "trash", "junk",
                     "archive_msg_folder_root"):
            try:
                f = getattr(acc, name, None)
            except Exception:  # noqa: BLE001
                continue
            if f is None:
                continue
            try:
                return f.get(id=msg_id)
            except Exception as e:  # noqa: BLE001
                if type(e).__name__ != "DoesNotExist":
                    gruende.append("%s: %s" % (getattr(f, "name", name), e))

        if gruende:
            raise MailFehler(
                "Nachricht %s konnte nicht geoeffnet werden. Versuche: %s"
                % (msg_id[:40] + ("…" if len(msg_id) > 40 else ""), " | ".join(gruende[:3])),
                "fehler", "ews")
        raise MailFehler("Nachricht %s nicht gefunden." % msg_id, "nicht_da", "ews")

    def lesen(self, msg_id: str, ordner: str = "") -> MailNachricht:
        return self._voll(self._suche_item(msg_id), ordner or "")

    def _voll(self, m, ordner: str) -> MailNachricht:
        """Kopf UND sichtbarer Text eines vollstaendig geladenen Elements.

        Eigene Funktion seit dem Gespraechsverlauf (2026-12-03): ``verlauf``
        laedt mehrere Elemente auf einmal und muss den Text auf DEMSELBEN Weg
        gewinnen wie ``lesen`` – zwei Fassungen der Sichtbarkeitspruefung waeren
        die Luecke, durch die unsichtbarer Text doch ins Modell kommt."""
        n = self._kopf(m, ordner)
        try:
            roh = getattr(m, "body", None) or ""
            # exchangelib: ``HTMLBody`` traegt body_type "HTML", ``Body`` "Text".
            # Ohne diese Angabe entscheidet der Inhalt.
            art = str(getattr(roh, "body_type", "") or "").lower()
            ist_html = art == "html" or (not art and _HTML_FORM.search(str(roh)) is not None)
            _text_setzen(n, str(roh) if ist_html else "",
                         str(getattr(m, "text_body", None) or roh))
            anh = list(getattr(m, "attachments", None) or [])
            n.anhaenge = [getattr(a, "name", "") or "" for a in anh]
            n.hat_anhaenge = bool(n.anhaenge) or n.hat_anhaenge
            n.anhang_laden = functools.partial(_ews_anhaenge_laden, anh)
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        return n

    # ── Suche und Gespraechsverlauf (Outlook-Add-in, 2026-12-03) ────────────
    #
    # GEMESSEN AM EXCHANGE 2019 IM HAUS (CU15), bevor gebaut wurde:
    # * AQS (``QueryString``) taugt hier NICHT: Feldschluessel wie
    #   ``hasattachments:true`` lieferten 0 Treffer, waehrend der Feldfilter auf
    #   ``has_attachments`` 5 fand; ueber mehrere Ordner bricht AQS mit
    #   ``ErrorInvalidOperation`` ab, im Ordner ``AllItems`` liefert es 0.
    # * Feldfilter (Restriction) funktionieren, auch im versteckten Suchordner
    #   ``AllItems`` unter der Wurzel: Volltext ueber alle Ordner 1,4 s, wenn
    #   zusaetzlich auf die Nachrichtenklasse ``IPM.Note`` eingeschraenkt wird
    #   (ohne diese Einschraenkung 5,4 s).
    # * Gespraech ueber ``AllItems`` 1,3 s, ueber alle 450 Ordner einzeln
    #   2,5–4 s mit demselben Ergebnis – ``AllItems`` zuerst, die Ordnerliste
    #   ist der Rueckfall.

    def _alle_items(self, acc):
        """Der Suchordner ``AllItems`` (Exchange 2013+), sonst ``None``."""
        try:
            return acc.root / "AllItems"
        except Exception:  # noqa: BLE001
            return None

    def _ausgenommen(self, acc) -> set:
        """Ordnerkennungen, deren Inhalt nie in Suche oder Verlauf gehoert.

        Papierkorb und Junk: ein Gespraech, das jemand weggeworfen hat, ist kein
        offener Vorgang; Entwuerfe: ein nicht gesendeter Text ist keine
        Nachricht des Gespraechs. Jeder Ordner wird EINZELN geschuetzt geholt –
        ein unbekannter Standardordner wirft beim Zugriff (siehe ``_suche_item``)."""
        raus = set()
        for name in ("trash", "junk", "drafts"):
            try:
                f = getattr(acc, name, None)
                if f is not None and getattr(f, "id", None):
                    raus.add(f.id)
            except Exception:  # noqa: BLE001
                continue
        return raus

    def _nachrichten_ordner(self, acc) -> list:
        try:
            return [f for f in acc.msg_folder_root.walk()
                    if getattr(f, "CONTAINER_CLASS", None) in (None, "IPF.Note")]
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def _restriktion(self, kriterien: dict):
        """Feldfilter aus den GEPRUEFTEN Kriterien (``mail_postfach.filter_norm``).

        Hier wird nichts mehr geprueft, nur uebersetzt – die Schranke steht an
        EINER Stelle. Der Text geht als Wert in ``Contains``, nie als Abfrage-
        Sprache: ein Doppelpunkt oder ``OR`` im Suchwort ist hier ein Zeichen,
        kein Operator."""
        xl = self._lib()
        q = xl.Q(item_class__startswith="IPM.Note")
        k = kriterien or {}
        if k.get("text"):
            q &= (xl.Q(subject__contains=k["text"]) | xl.Q(body__contains=k["text"]))
        if k.get("von"):
            q &= xl.Q(sender__contains=k["von"])
        if k.get("seit"):
            q &= xl.Q(datetime_received__gte=self._dt(k["seit"]))
        if k.get("bis"):
            q &= xl.Q(datetime_received__lt=self._dt(k["bis"]))
        if k.get("ungelesen"):
            q &= xl.Q(is_read=False)
        if k.get("anhang"):
            q &= xl.Q(has_attachments=True)
        return q

    _KOPF_FELDER = ("id", "subject", "sender", "to_recipients", "cc_recipients",
                    "datetime_received", "is_read", "categories", "has_attachments",
                    "message_id", "conversation_id", "parent_folder_id")

    def _kopf_mit_gespraech(self, m, ordner: str) -> MailNachricht:
        n = self._kopf(m, ordner)
        cid = getattr(m, "conversation_id", None)
        n.gespraech = str(getattr(cid, "id", "") or "") if cid else ""
        return n

    def suchen(self, kriterien: dict, limit: int = 25) -> list[MailNachricht]:
        """Kopfdaten passender Nachrichten, neueste zuerst.

        ``kriterien["ordner"]``: ``""`` = alle Ordner (``AllItems``),
        ``inbox``/``sent`` oder ein Ordnername wie bei ``liste``."""
        acc = self._konto()
        k = kriterien or {}
        ordner = str(k.get("ordner") or "")
        ausgenommen = self._ausgenommen(acc)
        try:
            if ordner:
                quellen = [(self._ordner(ordner), ordner)]
            else:
                ai = self._alle_items(acc)
                quellen = [(ai, "")] if ai is not None else []
            if not quellen:
                from exchangelib.folders import FolderCollection  # noqa: PLC0415
                fc = FolderCollection(account=acc, folders=self._nachrichten_ordner(acc))
                quellen = [(fc, "")]
            f, pfad = quellen[0]
            q = f.filter(self._restriktion(k)).order_by("-datetime_received")
            q = q.only(*self._KOPF_FELDER)
            raus = []
            # Reserve fuer das Aussortieren von Papierkorb/Junk/Entwuerfen
            for m in q[:max(1, int(limit)) * 2]:
                pid = getattr(getattr(m, "parent_folder_id", None), "id", None)
                if pid and pid in ausgenommen:
                    continue
                raus.append(self._kopf_mit_gespraech(m, pfad))
                if len(raus) >= int(limit):
                    break
            return raus
        except MailFehler:
            raise
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def verlauf(self, gespraech: str, limit: int = 50) -> list[MailNachricht]:
        """Alle Nachrichten EINES Gespraechs, aelteste zuerst, MIT Text.

        ``gespraech`` ist die ConversationId, wie Outlook sie als
        ``item.conversationId`` liefert (EWS-Form). Nur das eigene Postfach."""
        acc, xl = self._konto(), self._lib()
        try:
            from exchangelib.properties import ConversationId  # noqa: PLC0415
            cid = ConversationId(id=str(gespraech))
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        ausgenommen = self._ausgenommen(acc)
        try:
            ai = self._alle_items(acc)
            try:
                if ai is None:
                    raise LookupError("AllItems fehlt")
                koepfe = list(ai.filter(conversation_id=cid)
                              .only("id", "changekey", "parent_folder_id",
                                    "datetime_received")[:max(1, int(limit)) * 2])
            except Exception:  # noqa: BLE001
                from exchangelib.folders import FolderCollection  # noqa: PLC0415
                fc = FolderCollection(account=acc, folders=self._nachrichten_ordner(acc))
                koepfe = list(fc.filter(conversation_id=cid)
                              .only("id", "changekey", "parent_folder_id",
                                    "datetime_received")[:max(1, int(limit)) * 2])
            koepfe = [m for m in koepfe
                      if getattr(getattr(m, "parent_folder_id", None), "id", None)
                      not in ausgenommen]
            koepfe.sort(key=lambda m: _stempel(getattr(m, "datetime_received", None)))
            koepfe = koepfe[-max(1, int(limit)):]       # die neuesten, falls zu viele
            raus = []
            for m in acc.fetch(ids=[(m.id, getattr(m, "changekey", None)) for m in koepfe]):
                if isinstance(m, Exception):
                    continue
                n = self._voll(m, "")
                n.gespraech = str(gespraech)
                raus.append(n)
            raus.sort(key=lambda n: n.zeitstempel)
            return raus
        except MailFehler:
            raise
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    # ── Schreiben ───────────────────────────────────────────────────────────
    def senden(self, an, betreff: str, text: str, cc=None, entwurf: bool = False,
               anhaenge=None) -> str:
        acc, xl = self._konto(), self._lib()
        an, cc = _adressliste(an), _adressliste(cc)
        if not entwurf:
            _pruefe_empfaenger(an)
        try:
            m = xl.Message(
                account=acc,
                folder=acc.drafts if entwurf else acc.sent,
                subject=betreff or "",
                body=text or "",
                to_recipients=[xl.Mailbox(email_address=a) for a in an],
                cc_recipients=[xl.Mailbox(email_address=a) for a in cc] or None,
            )
            # An einer noch nicht gespeicherten Nachricht haengt `attach` nur an
            # die Liste; `save`/`send_and_save` legen Nachricht und Anhaenge
            # zusammen an (exchangelib 5.6.0, vor Exchange 2013 in zwei Schritten).
            for name, inhalt in (anhaenge or []):
                m.attach(xl.FileAttachment(name=name, content=inhalt))
            if entwurf:
                m.save()
                return "Entwurf im Ordner Entwuerfe gespeichert."
            m.send_and_save()
            return "E-Mail an %s gesendet." % ", ".join(an)
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def _rumpf(self, text: str, html: str):
        """Rumpf fuer EWS: ``HTMLBody`` bei HTML, sonst reiner Text.

        DAS IST DER GANZE UNTERSCHIED zwischen einem Text- und einem
        HTML-Entwurf: exchangelib entscheidet den ``BodyType`` an der KLASSE des
        Wertes. Ein ``str`` wird zu ``BodyType=Text`` - genau daher kam der
        gemeldete Zustand "Entwuerfe werden im Text Format erstellt", ohne dass
        irgendwo ein Format gesetzt war.

        Einen RTF-Rumpf gibt es hier nicht und kann es nicht geben: EWS kennt in
        ``BodyType`` nur ``Best`` (lesend), ``HTML`` und ``Text``. Siehe
        ``backend/mail_body.py``.
        """
        if not (html or "").strip():
            return text or ""
        xl = self._lib()
        try:
            return xl.HTMLBody(html)
        except Exception as e:  # noqa: BLE001
            # Aeltere exchangelib-Fassung ohne HTMLBody: dann geht der Text
            # hinaus. Ein Abbruch waere der schlechtere Ausgang - die Antwort
            # ist wichtiger als ihr Format -, aber es muss im Journal stehen,
            # sonst sucht jemand den Fehler in der Oberflaeche.
            print("[Mail] HTMLBody nicht verfuegbar (%s) - Antwort geht als Text "
                  "hinaus." % e, flush=True)
            return text or ""

    def antworten(self, msg_id: str, text: str, allen: bool = False,
                  entwurf: bool = False, html: str = "") -> str:
        m = self._suche_item(msg_id)
        acc = self._konto()
        try:
            betreff = m.subject or ""
            if not betreff.lower().startswith("re:"):
                betreff = "Re: " + betreff
            rumpf = self._rumpf(text, html)
            if entwurf:
                # create_reply(...).save(ordner) ist der dokumentierte Weg zum
                # Entwurf – der Entwurf behaelt dabei den Gesprächsfaden.
                erz = m.create_reply_all(betreff, rumpf) if allen \
                    else m.create_reply(betreff, rumpf)
                erz.save(acc.drafts)
                return "Antwort als Entwurf gespeichert."
            if allen:
                m.reply_all(subject=betreff, body=rumpf)
            else:
                m.reply(subject=betreff, body=rumpf)
            return "Antwort gesendet."
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def weiterleiten(self, msg_id: str, an, text: str = "", entwurf: bool = False) -> str:
        m = self._suche_item(msg_id)
        acc, xl = self._konto(), self._lib()
        an = _adressliste(an)
        _pruefe_empfaenger(an)
        try:
            betreff = m.subject or ""
            if not betreff.lower().startswith("wg:") and not betreff.lower().startswith("fw"):
                betreff = "WG: " + betreff
            empf = [xl.Mailbox(email_address=a) for a in an]
            if entwurf:
                m.create_forward(betreff, text or "", empf).save(acc.drafts)
                return "Weiterleitung als Entwurf gespeichert."
            m.forward(subject=betreff, body=text or "", to_recipients=empf)
            return "Weitergeleitet an %s." % ", ".join(an)
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def verschieben(self, msg_id: str, ziel: str) -> str:
        m = self._suche_item(msg_id)
        f = self._ordner(ziel)
        try:
            m.move(f)
            return "Nachricht nach '%s' verschoben." % ziel
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def loeschen(self, msg_id: str, endgueltig: bool = False) -> str:
        m = self._suche_item(msg_id)
        try:
            if endgueltig:
                m.delete()
                return "Nachricht endgueltig geloescht."
            m.move_to_trash()
            return "Nachricht in den Papierkorb verschoben."
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def kategorie(self, msg_id: str, name: str) -> str:
        m = self._suche_item(msg_id)
        try:
            vorhanden = list(getattr(m, "categories", None) or [])
            if name in vorhanden:
                return "Kategorie war bereits gesetzt."
            vorhanden.append(name)
            m.categories = vorhanden
            m.save(update_fields=["categories"])
            return "Kategorie '%s' gesetzt." % name
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    def gelesen(self, msg_id: str, gelesen: bool = True) -> str:
        m = self._suche_item(msg_id)
        try:
            m.is_read = bool(gelesen)
            m.save(update_fields=["is_read"])
            return "Als %s markiert." % ("gelesen" if gelesen else "ungelesen")
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e

    # Name des UserConfiguration-Objekts, in dem Exchange die Signatur des
    # POSTFACHS haelt (das, was OWA unter "E-Mail-Signatur" zeigt und was
    # `Get-MailboxMessageConfiguration` liest). Am echten Exchange 2019
    # gemessen: es liegt im ROOT; ein Zugriff ueber `msg_folder_root` scheitert
    # mit ErrorItemNotFound.
    _OWA_KONFIG = "OWA.UserOptions"

    def signatur_lesen(self) -> dict:
        """Die im Postfach hinterlegte Signatur lesen (rein lesend).

        **Das ist NICHT die Signatur aus Outlook auf dem Arbeitsplatz.** Die
        liegt lokal in ``%APPDATA%\\Microsoft\\Signatures`` und ist von hier aus
        prinzipiell unerreichbar; ausserdem baut Jarvis die Antwort
        serverseitig, sie durchlaeuft Outlooks Verfassen-Weg also nie. Was hier
        gelesen wird, ist die im POSTFACH gespeicherte Fassung – dieselbe, die
        OWA benutzt und die auf den meisten Arbeitsplaetzen inhaltlich mit der
        lokalen uebereinstimmt.

        Rueckgabe ist IMMER ein dict; **"es gibt keine" ist kein Fehler**,
        sondern eine Auskunft (``leer``). Ein Fehler waere hier die schlechtere
        Antwort: die Oberflaeche kann "im Postfach ist nichts hinterlegt" klar
        sagen, aus "Vorgang fehlgeschlagen" kann sie das nicht ableiten.
        """
        acc = self._konto()
        try:
            konfig = acc.root.get_user_configuration(self._OWA_KONFIG)
        except Exception as e:  # noqa: BLE001
            # Klassen-NAME statt Import – dieselbe Begruendung wie in
            # `_einordnen`: exchangelib hat seine Fehlerklassen zwischen
            # Versionen verschoben.
            if type(e).__name__ == "ErrorItemNotFound":
                return {"text": "", "html": "", "auto_anhaengen": False,
                        "quelle": self._OWA_KONFIG, "leer": True}
            raise _einordnen(e, "ews") from e
        try:
            roh = dict(getattr(konfig, "dictionary", None) or {})
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        # Die Schluessel kommen kleingeschrieben herein ("signaturetext"), aber
        # das ist eine Beobachtung an EINEM Server und keine Zusage von
        # Microsoft – deshalb wird ohne Ruecksicht auf Gross/Klein gesucht.
        werte = {str(k).strip().lower(): v for k, v in roh.items()}

        def _txt(schluessel: str) -> str:
            wert = werte.get(schluessel)
            return "" if wert is None else str(wert).strip()

        # `autoaddsignature` kommt als ZEICHENKETTE "True"/"False" herein, nicht
        # als bool – ein `bool(wert)` waere fuer "False" wahr.
        return {"text": _txt("signaturetext"), "html": _txt("signaturehtml"),
                "auto_anhaengen": _txt("autoaddsignature").lower() in ("true", "1"),
                "quelle": self._OWA_KONFIG,
                "leer": not (_txt("signaturetext") or _txt("signaturehtml"))}

    # Exchange-Postfacharten → unsere drei Woerter. Ein Verteiler ist fuer den
    # Aufrufer eine andere Sache als eine Person (eine Mail dorthin erreicht
    # viele), deshalb wird die Art mitgegeben und nicht eingeschmolzen.
    _ARTEN = {"Mailbox": "person", "GroupMailbox": "verteiler",
              "PublicDL": "verteiler", "PrivateDL": "verteiler",
              "Contact": "kontakt"}

    def adressen_suchen(self, frage: str, limit: int = 10) -> list[dict]:
        """Adressbuch-Suche ueber die EWS-Operation ``ResolveNames``.

        Das ist das ECHTE Exchange-Adressbuch: globale Adressliste, Verteiler
        UND die persoenlichen Kontakte des Postfachs – ohne ``search_scope``
        gilt die Vorgabe des Servers (Verzeichnis und Kontakte). Gesucht wird
        mit den Zugangsdaten des Postfach-Inhabers, es sieht also genau das,
        was dieser Mensch in Outlook auch sieht.

        Rueckgabe ``[{"name", "adresse", "art"}, …]``.

        ``ErrorNameResolutionNoResults`` faengt exchangelib selbst ab (die
        Dienstklasse fuehrt es in ``ERRORS_TO_CATCH_IN_RESPONSE``), "nichts
        gefunden" kommt also als leere Liste und nicht als Ausnahme. Wird ein
        Antwortfehler trotzdem als Objekt durchgereicht, wird er uebersprungen
        statt in ``str()`` zu landen – sonst stuende eine Fehlermeldung als
        Name in der Trefferliste.
        """
        acc = self._konto()
        try:
            # ⚠ OHNE DIESE ZEILE STIRBT DER ERSTE AUFRUF EINER FRISCHEN
            # VERBINDUNG mit "'NoneType' object has no attribute 'api_version'".
            # `ResolveNames` liest die Serverfassung DIREKT aus
            # `protocol.config.version` und umgeht die ermittelnde Eigenschaft –
            # exchangelib sagt das in seinem eigenen Kommentar: "we can't use
            # the self.protocol.version property". Ist sie noch nicht bekannt,
            # ist sie None. Ein Zugriff auf die EIGENSCHAFT holt sie
            # (Protocol.version -> Version.guess).
            #
            # Warum das fast durchgerutscht ist: jede andere Operation (Ordner,
            # Liste, test) ermittelt die Fassung als Nebenwirkung. Eine Probe,
            # die erst die Verbindung testet und dann sucht, sieht den Fehler
            # NIE – im Betrieb baut aber jede Anfrage einen frischen Client,
            # und die Suche ist dann die ERSTE Operation. Auf DEV genau so
            # aufgefallen: im Prozess gruen, ueber HTTP Rueckfall aufs
            # Verzeichnis (Register: ein Messaufbau, der eine Reihenfolge
            # herstellt, die der echte Ablauf nicht garantiert, misst den
            # Glueckfall).
            _ = acc.protocol.version
            roh = acc.protocol.resolve_names([frage])
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e
        raus: list[dict] = []
        gesehen: set[str] = set()
        for t in roh or []:
            if isinstance(t, Exception):
                continue
            # Ohne `return_full_contact_data` ist jeder Eintrag ein Mailbox,
            # mit ihm ein Tupel – die erste Form wird benutzt, die zweite
            # vertragen, damit ein spaeterer Aufrufer nicht hier abstuerzt.
            if isinstance(t, tuple):
                t = t[0]
            adr = str(getattr(t, "email_address", "") or "").strip()
            # Eintraege mit `routing_type = "EX"` tragen einen X500-Pfad statt
            # einer Adresse (/o=…/cn=…) – damit kann kein Absender etwas
            # anfangen. Das @-Mindestmerkmal sortiert sie aus.
            if "@" not in adr:
                continue
            schluessel = adr.lower()
            if schluessel in gesehen:
                continue
            gesehen.add(schluessel)
            art = self._ARTEN.get(str(getattr(t, "mailbox_type", "") or ""), "unbekannt")
            raus.append({"name": str(getattr(t, "name", "") or "").strip() or adr,
                         "adresse": adr, "art": art})
            if len(raus) >= limit:
                break
        return raus

    def test(self) -> dict:
        acc = self._konto()
        try:
            posteingang = acc.inbox
            return {
                "ok": True, "kanal": "ews",
                "postfach": getattr(acc, "primary_smtp_address", self.konto.adresse),
                "ews_url": str(getattr(getattr(acc, "protocol", None), "service_endpoint", "") or ""),
                "server_version": str(getattr(getattr(acc, "version", None), "fullname", "") or ""),
                "eingang_gesamt": int(getattr(posteingang, "total_count", 0) or 0),
                "eingang_ungelesen": int(getattr(posteingang, "unread_count", 0) or 0),
            }
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "ews") from e


# ═══════════════════════════════════════════════════════════════════════════
# IMAP/SMTP-Kanal (Rueckfall)
# ═══════════════════════════════════════════════════════════════════════════

class _Imap:
    """Rueckfall ueber Standardprotokolle.

    Was hier NICHT geht und deshalb ausdruecklich als Grenze gemeldet wird:
    - **echte Weiterleitung**: IMAP/SMTP koennen die Originalnachricht samt
      Anhaengen nicht als Anhang weitergeben, ohne sie vollstaendig zu laden und
      neu zu bauen. Umgesetzt ist eine Weiterleitung des TEXTES mit Vermerk;
      Anhaenge bleiben zurueck. Ein stilles Weglassen waere schlimmer als eine
      klare Absage, deshalb steht es im Ergebnis.
    - **Kategorien**: gesetzt wird ein IMAP-Schluesselwort. Ob Outlook das als
      Kategorie anzeigt, entscheidet der Server – die Buchhaltung von Jarvis
      haengt deshalb NICHT daran (siehe mail_rules: Zustandsdatei ist die
      Wahrheit).
    """

    kanal = "imap"

    def __init__(self, konto: MailKonto):
        self.konto = konto
        self._c = None

    # ── Verbindung ──────────────────────────────────────────────────────────
    def _verbinden(self):
        if self._c is not None:
            return self._c
        k = self.konto
        host = (k.imap_host or "").strip()
        if not host:
            raise MailFehler("Kein IMAP-Server hinterlegt.", "kanal", "imap")
        try:
            from backend import mail_tls  # noqa: PLC0415
            if k.imap_ssl:
                port = int(k.imap_port or 993)
                c = imaplib.IMAP4_SSL(host, port,
                                      ssl_context=mail_tls.ssl_kontext("imap", host, port),
                                      timeout=k.zeitlimit)
            else:
                # STARTTLS ist PFLICHT: bis 2026-10-12 wurde ein Fehlschlag hier
                # verschluckt und die Anmeldung lief im KLARTEXT weiter – mit
                # dem Domaenenkennwort. Scheitert STARTTLS, scheitert die
                # Verbindung (Fehlerart "kanal", kein Anmeldefehler).
                port = int(k.imap_port or 143)
                c = imaplib.IMAP4(host, port, timeout=k.zeitlimit)
                try:
                    c.starttls(ssl_context=mail_tls.ssl_kontext("imap", host, port, "imap"))
                except imaplib.IMAP4.error as e:
                    # imaplib meldet "kein STARTTLS" als IMAP4.error – der Zweig
                    # unten machte daraus einen ANMELDEfehler, und der zaehlt in
                    # der Aussetzer-Sperre mit. Es ist ein Kanalfehler.
                    raise MailFehler(
                        "Der IMAP-Server bietet keine Verschlüsselung (STARTTLS) an – "
                        "ohne sie ginge das Kennwort im Klartext über das Netz. "
                        "IMAP über TLS (Port 993) einstellen. (%s)" % e,
                        "kanal", "imap") from e
            c.login(k.anmeldename(), k.passwort)
            self._c = c
            return c
        except imaplib.IMAP4.error as e:  # Anmeldefehler kommen hier heraus
            raise MailFehler(str(e), "auth", "imap") from e
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def schliessen(self) -> None:
        c, self._c = self._c, None
        if c is None:
            return
        for fn in ("close", "logout"):
            try:
                getattr(c, fn)()
            except Exception:  # noqa: BLE001
                pass

    def _waehlen(self, ordner: str, schreibbar: bool = True):
        c = self._verbinden()
        name = (ordner or self.konto.ordner_eingang or "INBOX").strip() or "INBOX"
        try:
            typ, _ = c.select(self._quote(name), readonly=not schreibbar)
            if typ != "OK":
                raise MailFehler("Ordner '%s' gibt es nicht." % name, "nicht_da", "imap")
        except MailFehler:
            raise
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e
        return c, name

    @staticmethod
    def _quote(name: str) -> str:
        return '"%s"' % name.replace('"', '\\"') if " " in name or "/" in name else name

    # ── Ordner ──────────────────────────────────────────────────────────────
    def ordner_liste(self) -> list[dict]:
        c = self._verbinden()
        try:
            typ, daten = c.list()
            if typ != "OK":
                return []
            raus = []
            for z in daten or []:
                if isinstance(z, bytes):
                    z = z.decode("utf-8", "replace")
                m = re.match(r'\([^)]*\)\s+"?([^"\s]+)"?\s+"?(.+?)"?$', str(z))
                if not m:
                    continue
                trenner, pfad = m.group(1), m.group(2)
                if pfad in (".", ""):
                    continue
                raus.append({"name": pfad.split(trenner)[-1], "pfad": pfad,
                             "anzahl": -1, "ungelesen": -1})
            raus.sort(key=lambda x: x["pfad"].lower())
            return raus
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    # ── Lesen ───────────────────────────────────────────────────────────────
    def liste(self, ordner: str = "", seit: float = 0.0, limit: int = 25,
              nur_ungelesen: bool = False, suche: str = "") -> list[MailNachricht]:
        c, name = self._waehlen(ordner, schreibbar=False)
        kriterien = []
        if seit:
            # IMAP SINCE hat Tages-Auflösung; deshalb einen Tag zurueck und
            # danach exakt nach Zeitstempel nachfiltern. Ohne den Nachfilter
            # wuerde jeder Lauf die Mails des ganzen Vortags erneut liefern.
            tag = datetime.fromtimestamp(seit, timezone.utc) - timedelta(days=1)
            kriterien += ["SINCE", tag.strftime("%d-%b-%Y")]
        if nur_ungelesen:
            kriterien.append("UNSEEN")
        if suche:
            kriterien += ["SUBJECT", '"%s"' % suche.replace('"', "")]
        if not kriterien:
            kriterien = ["ALL"]
        try:
            typ, daten = c.uid("SEARCH", None, *kriterien)
            if typ != "OK":
                return []
            uids = (daten[0] or b"").split()
            uids = uids[-max(1, int(limit or 25)) * 2:]  # Reserve fuer den Nachfilter
            raus = []
            for uid in reversed(uids):
                n = self._kopf(c, uid, name)
                if n is None:
                    continue
                if seit and n.zeitstempel and n.zeitstempel <= seit:
                    continue
                raus.append(n)
                if len(raus) >= int(limit or 25):
                    break
            return raus
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def _kopf(self, c, uid: bytes, ordner: str) -> MailNachricht | None:
        try:
            typ, daten = c.uid("FETCH", uid,
                               "(FLAGS BODY.PEEK[HEADER.FIELDS "
                               "(FROM TO CC SUBJECT DATE MESSAGE-ID)])")
            if typ != "OK" or not daten:
                return None
            roh, flags = b"", ""
            for teil in daten:
                if isinstance(teil, tuple):
                    roh += teil[1] or b""
                    flags += (teil[0] or b"").decode("utf-8", "replace")
                elif isinstance(teil, bytes):
                    flags += teil.decode("utf-8", "replace")
            kopf = email.message_from_bytes(roh)
            von_name, von = email.utils.parseaddr(self._dec(kopf.get("From", "")))
            dt = email.utils.parsedate_to_datetime(kopf.get("Date", "")) if kopf.get("Date") else None
            mid = (kopf.get("Message-ID") or "").strip()
            return MailNachricht(
                id=uid.decode() if isinstance(uid, bytes) else str(uid),
                schluessel=mid or ("%s:%s" % (ordner, uid.decode() if isinstance(uid, bytes) else uid)),
                ordner=ordner,
                von=von, von_name=von_name,
                an=_adressliste(self._dec(kopf.get("To", ""))),
                cc=_adressliste(self._dec(kopf.get("Cc", ""))),
                betreff=self._dec(kopf.get("Subject", "")),
                datum=_iso(dt), zeitstempel=_stempel(dt),
                ungelesen="\\Seen" not in flags,
                kategorien=re.findall(r"\$([A-Za-z0-9_-]+)", flags),
            )
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _dec(wert: str) -> str:
        try:
            teile = email.header.decode_header(wert or "")
            raus = []
            for t, kod in teile:
                if isinstance(t, bytes):
                    raus.append(t.decode(kod or "utf-8", "replace"))
                else:
                    raus.append(t)
            return "".join(raus).strip()
        except Exception:  # noqa: BLE001
            return wert or ""

    def suchen(self, kriterien: dict, limit: int = 25) -> list[MailNachricht]:
        """Suche ueber IMAP – nur in EINEM Ordner (IMAP kennt keine Suche ueber
        alle Ordner; ohne Angabe gilt der Posteingang, und das sagt die
        Oberflaeche dazu)."""
        k = kriterien or {}
        ordner = str(k.get("ordner") or "")
        if ordner.lower() == "sent":
            ordner = self.konto.ordner_gesendet or "Sent"
        c, name = self._waehlen(ordner if ordner.lower() not in ("inbox",) else "",
                                schreibbar=False)
        kriterien = []
        if k.get("seit"):
            tag = datetime.fromtimestamp(k["seit"], timezone.utc)
            kriterien += ["SINCE", tag.strftime("%d-%b-%Y")]
        if k.get("bis"):
            tag = datetime.fromtimestamp(k["bis"], timezone.utc)
            kriterien += ["BEFORE", tag.strftime("%d-%b-%Y")]
        if k.get("ungelesen"):
            kriterien.append("UNSEEN")
        for feld, schluessel in (("text", "TEXT"), ("von", "FROM")):
            if k.get(feld):
                kriterien += [schluessel, '"%s"' % str(k[feld]).replace('"', "").replace("\\", "")]
        if not kriterien:
            kriterien = ["ALL"]
        try:
            # Wie ``liste``: ohne Zeichensatz-Angabe. Nicht-ASCII-Suchwoerter
            # kann nicht jeder IMAP-Server; der Kanal ist hier ohnehin der Rueckfall.
            typ, daten = c.uid("SEARCH", None, *kriterien)
            if typ != "OK":
                return []
            uids = (daten[0] or b"").split()[-max(1, int(limit)):]
            raus = []
            for uid in reversed(uids):
                n = self._kopf(c, uid, name)
                if n is not None:
                    raus.append(n)
            return raus
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def verlauf(self, gespraech: str, limit: int = 50) -> list[MailNachricht]:
        raise MailFehler(
            "Den Gesprächsverlauf kann der Server nur über EWS (Exchange) "
            "zusammenstellen – über IMAP gibt es keine Gesprächskennung.",
            "eingabe", "imap")

    def lesen(self, msg_id: str, ordner: str = "") -> MailNachricht:
        c, name = self._waehlen(ordner, schreibbar=False)
        try:
            typ, daten = c.uid("FETCH", str(msg_id), "(BODY.PEEK[])")
            if typ != "OK" or not daten or not isinstance(daten[0], tuple):
                raise MailFehler("Nachricht %s nicht gefunden." % msg_id, "nicht_da", "imap")
            msg = email.message_from_bytes(daten[0][1] or b"")
            n = MailNachricht(
                id=str(msg_id), ordner=name,
                schluessel=(msg.get("Message-ID") or "").strip() or "%s:%s" % (name, msg_id),
                betreff=self._dec(msg.get("Subject", "")),
                an=_adressliste(self._dec(msg.get("To", ""))),
                cc=_adressliste(self._dec(msg.get("Cc", ""))),
            )
            n.von_name, n.von = email.utils.parseaddr(self._dec(msg.get("From", "")))
            if msg.get("Date"):
                dt = email.utils.parsedate_to_datetime(msg.get("Date"))
                n.datum, n.zeitstempel = _iso(dt), _stempel(dt)
            html, text, n.anhaenge = self._koerper(msg)
            _text_setzen(n, html, text)
            n.hat_anhaenge = bool(n.anhaenge)
            n.anhang_laden = functools.partial(_imap_anhaenge_laden, msg)
            return n
        except MailFehler:
            raise
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    @staticmethod
    def _koerper(msg) -> tuple[str, str, list[str]]:
        """``(html, text, anhangsnamen)`` – welcher Teil gilt, entscheidet
        ``_text_setzen``; WELCHER HTML-/Textteil der Rumpf ist,
        ``mail_sichtbar.darstellung`` (Q8): Anhaenge und angehaengte Nachrichten
        nie, die letzte Fassung nur innerhalb von ``multipart/alternative``."""
        from backend import mail_sichtbar
        anhaenge = []
        for teil in msg.walk():
            if teil.get_content_maintype() != "multipart" and teil.get_filename():
                anhaenge.append(_Imap._dec(teil.get_filename()))

        def inhalt(teil) -> str:
            if teil is None:
                return ""
            try:
                roh = teil.get_payload(decode=True) or b""
                return roh.decode(teil.get_content_charset() or "utf-8", "replace")
            except Exception:  # noqa: BLE001
                return ""

        if msg.is_multipart():
            h, t = mail_sichtbar.darstellung(
                msg, lambda x: x.get_content_type(),
                lambda x: x.get_payload() if x.is_multipart() else [],
                lambda x: bool(x.get_filename()) or x.get_content_disposition() == "attachment")
            return inhalt(h), inhalt(t), anhaenge
        if msg.get_content_type() == "text/html":
            return inhalt(msg), "", anhaenge
        return "", inhalt(msg), anhaenge

    # ── Schreiben ───────────────────────────────────────────────────────────
    def _smtp(self):
        k = self.konto
        host = (k.smtp_host or "").strip()
        if not host:
            raise MailFehler("Kein SMTP-Server hinterlegt – Senden ist ueber diesen "
                             "Kanal nicht moeglich.", "kanal", "smtp")
        try:
            from backend import mail_tls  # noqa: PLC0415
            port = int(k.smtp_port or 587)
            if port == 465:
                s = smtplib.SMTP_SSL(host, 465, timeout=k.zeitlimit,
                                     context=mail_tls.ssl_kontext("smtp", host, 465))
            else:
                if not k.smtp_starttls:
                    # Ohne Verschluesselung ginge das Domaenenkennwort im
                    # Klartext ueber die Leitung – das wird nicht angeboten.
                    raise MailFehler(
                        "Der SMTP-Versand ist ohne Verschlüsselung eingestellt – dabei "
                        "ginge das Kennwort im Klartext über das Netz. Im Reiter E-Mail "
                        "STARTTLS einschalten oder Port 465 eintragen.", "kanal", "smtp")
                s = smtplib.SMTP(host, port, timeout=k.zeitlimit)
                s.starttls(context=mail_tls.ssl_kontext("smtp", host, port, "smtp"))
            s.login(k.anmeldename(), k.passwort)
            return s
        except smtplib.SMTPAuthenticationError as e:
            raise MailFehler(str(e), "auth", "smtp") from e
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "smtp") from e

    def _bauen(self, an: list[str], betreff: str, text: str, cc: list[str],
               bezug: str = "", html: str = "", anhaenge=None) -> EmailMessage:
        m = EmailMessage()
        m["From"] = self.konto.adresse
        m["To"] = ", ".join(an)
        if cc:
            m["Cc"] = ", ".join(cc)
        m["Subject"] = betreff or ""
        m["Date"] = email.utils.formatdate(localtime=True)
        m["Message-ID"] = email.utils.make_msgid()
        if bezug:
            m["In-Reply-To"] = bezug
            m["References"] = bezug
        m.set_content(text or "")
        if (html or "").strip():
            # multipart/alternative: der TEXTTEIL BLEIBT. Ein Programm ohne
            # HTML-Anzeige (und jeder Textfilter im Weg) bekommt sonst eine
            # leere Mail - deshalb `add_alternative` und nicht `set_content`
            # mit subtype html.
            m.add_alternative(html, subtype="html")
        for name, inhalt in (anhaenge or []):
            # Der Typ aus der Endung; ohne Treffer als neutrale Bytes – der
            # Empfaenger bekommt die Datei dann trotzdem, nur ohne Vorschau.
            typ = mimetypes.guess_type(name)[0] or "application/octet-stream"
            haupt, _, unter = typ.partition("/")
            m.add_attachment(inhalt, maintype=haupt, subtype=unter or "octet-stream",
                             filename=name)
        return m

    def senden(self, an, betreff: str, text: str, cc=None, entwurf: bool = False,
               anhaenge=None) -> str:
        an, cc = _adressliste(an), _adressliste(cc)
        if entwurf:
            return self._entwurf_ablegen(self._bauen(an, betreff, text, cc,
                                                     anhaenge=anhaenge))
        _pruefe_empfaenger(an)
        m = self._bauen(an, betreff, text, cc, anhaenge=anhaenge)
        s = None
        try:
            s = self._smtp()
            s.send_message(m)
        finally:
            if s is not None:
                try:
                    s.quit()
                except Exception:  # noqa: BLE001
                    pass
        self._kopie_ablegen(m)
        return "E-Mail an %s gesendet." % ", ".join(an)

    def _entwurf_ablegen(self, m: EmailMessage) -> str:
        ordner = (self.konto.ordner_entwuerfe or "").strip() or "Drafts"
        c = self._verbinden()
        try:
            c.append(self._quote(ordner), "(\\Draft)",
                     imaplib.Time2Internaldate(time.time()), m.as_bytes())
            return "Entwurf im Ordner '%s' gespeichert." % ordner
        except Exception as e:  # noqa: BLE001
            raise MailFehler(
                "Entwurf konnte nicht abgelegt werden (Ordner '%s'). Ordnername im "
                "E-Mail-Bereich pruefen. Meldung: %s" % (ordner, e), "fehler", "imap") from e

    def _kopie_ablegen(self, m: EmailMessage) -> None:
        """Gesendete Nachricht in den Ordner legen – best effort.

        Erfolg wird am SENDEN gemessen, nicht am Ablegen: SMTP hat die Mail
        schon zugestellt, wenn das hier scheitert. Ein Fehler waere hier eine
        Falschmeldung ("nicht gesendet"), obwohl sie beim Empfaenger liegt –
        dieselbe Abwaegung wie bei ``_ingest`` in agent.py.
        """
        ordner = (self.konto.ordner_gesendet or "").strip()
        if not ordner:
            return
        try:
            self._verbinden().append(self._quote(ordner), "(\\Seen)",
                                     imaplib.Time2Internaldate(time.time()), m.as_bytes())
        except Exception as e:  # noqa: BLE001
            print("[Mail] Kopie im Ordner '%s' nicht abgelegt: %s" % (ordner, e), flush=True)

    def antworten(self, msg_id: str, text: str, allen: bool = False,
                  entwurf: bool = False, html: str = "") -> str:
        alt = self.lesen(msg_id)
        an = [alt.von] if alt.von else []
        cc = []
        if allen:
            eigen = (self.konto.adresse or "").lower()
            cc = [a for a in (alt.an + alt.cc) if a.lower() != eigen and a.lower() != (alt.von or "").lower()]
        betreff = alt.betreff or ""
        if not betreff.lower().startswith("re:"):
            betreff = "Re: " + betreff
        zitat = "\n\n----- Urspruengliche Nachricht -----\nVon: %s\nDatum: %s\nBetreff: %s\n\n%s" % (
            alt.von, alt.datum, alt.betreff, (alt.text or "")[:5000])
        # Das Zitat geht hinaus: im HTML-Teil schwaerzt es ``text_zu_html``, im Textteil
        # hier – sonst truegen die zwei Alternativteile verschiedenen Inhalt (2026-12-18).
        from backend import dlp
        zitat = dlp.text(zitat, "mail")
        rumpf_html = ""
        if (html or "").strip():
            # Das ZITAT muss mit ins HTML, sonst faellt der Verlauf in der
            # HTML-Fassung weg und der Empfaenger sieht nur die Antwort -
            # waehrend die Textfassung ihn hat. Zwei Alternativteile mit
            # verschiedenem INHALT waeren ein Fehler, nicht nur haesslich.
            from backend import mail_body
            rumpf_html = html + mail_body.text_zu_html(zitat)
        m = self._bauen(an, betreff, (text or "") + zitat, cc,
                        bezug=alt.schluessel, html=rumpf_html)
        if entwurf:
            return self._entwurf_ablegen(m)
        _pruefe_empfaenger(an)
        s = None
        try:
            s = self._smtp()
            s.send_message(m)
        finally:
            if s is not None:
                try:
                    s.quit()
                except Exception:  # noqa: BLE001
                    pass
        self._kopie_ablegen(m)
        return "Antwort an %s gesendet." % ", ".join(an)

    def weiterleiten(self, msg_id: str, an, text: str = "", entwurf: bool = False) -> str:
        alt = self.lesen(msg_id)
        an = _adressliste(an)
        _pruefe_empfaenger(an)
        betreff = alt.betreff or ""
        if not betreff.lower().startswith("wg:"):
            betreff = "WG: " + betreff
        hinweis = ""
        if alt.anhaenge:
            hinweis = ("\n\n[Hinweis: Diese Weiterleitung lief ueber IMAP/SMTP. Die "
                       "Anhaenge der Originalnachricht (%s) sind NICHT enthalten.]"
                       % ", ".join(alt.anhaenge))
        rumpf = "%s\n\n----- Weitergeleitete Nachricht -----\nVon: %s\nDatum: %s\nBetreff: %s\n\n%s%s" % (
            text or "", alt.von, alt.datum, alt.betreff, (alt.text or "")[:8000], hinweis)
        m = self._bauen(an, betreff, rumpf, [])
        if entwurf:
            return self._entwurf_ablegen(m)
        s = None
        try:
            s = self._smtp()
            s.send_message(m)
        finally:
            if s is not None:
                try:
                    s.quit()
                except Exception:  # noqa: BLE001
                    pass
        self._kopie_ablegen(m)
        ergebnis = "Weitergeleitet an %s." % ", ".join(an)
        if alt.anhaenge:
            ergebnis += (" ACHTUNG: ueber IMAP ohne die Anhaenge (%s) – der Empfaenger "
                         "wurde im Text darauf hingewiesen." % ", ".join(alt.anhaenge))
        return ergebnis

    def verschieben(self, msg_id: str, ziel: str) -> str:
        c, _ = self._waehlen("", schreibbar=True)
        try:
            if hasattr(c, "uid") and "MOVE" in (getattr(c, "capabilities", ()) or ()):
                typ, _d = c.uid("MOVE", str(msg_id), self._quote(ziel))
                if typ == "OK":
                    return "Nachricht nach '%s' verschoben." % ziel
            typ, _d = c.uid("COPY", str(msg_id), self._quote(ziel))
            if typ != "OK":
                raise MailFehler("Kopieren nach '%s' fehlgeschlagen." % ziel, "nicht_da", "imap")
            c.uid("STORE", str(msg_id), "+FLAGS", "(\\Deleted)")
            c.expunge()
            return "Nachricht nach '%s' verschoben." % ziel
        except MailFehler:
            raise
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def loeschen(self, msg_id: str, endgueltig: bool = False) -> str:
        if not endgueltig:
            papierkorb = "Trash"
            try:
                return self.verschieben(msg_id, papierkorb)
            except MailFehler:
                pass  # kein Papierkorb: dann Loesch-Merker setzen
        c, _ = self._waehlen("", schreibbar=True)
        try:
            c.uid("STORE", str(msg_id), "+FLAGS", "(\\Deleted)")
            c.expunge()
            return "Nachricht geloescht."
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def kategorie(self, msg_id: str, name: str) -> str:
        c, _ = self._waehlen("", schreibbar=True)
        marke = "$" + re.sub(r"[^A-Za-z0-9_-]", "", name or "Jarvis")
        try:
            typ, _d = c.uid("STORE", str(msg_id), "+FLAGS", "(%s)" % marke)
            if typ != "OK":
                return ("Der Server nimmt keine Schluesselwoerter an – die Verarbeitung "
                        "ist trotzdem vermerkt (Zustandsdatei).")
            return "Schluesselwort %s gesetzt." % marke
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def gelesen(self, msg_id: str, gelesen: bool = True) -> str:
        c, _ = self._waehlen("", schreibbar=True)
        try:
            c.uid("STORE", str(msg_id), "+FLAGS" if gelesen else "-FLAGS", "(\\Seen)")
            return "Als %s markiert." % ("gelesen" if gelesen else "ungelesen")
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e

    def signatur_lesen(self) -> dict:
        """IMAP kennt keine Postfach-Signatur – und sagt das im Klartext.

        Die Signatur liegt in einem Exchange-eigenen Konfigurationsobjekt
        (``OWA.UserOptions``); IMAP transportiert Nachrichten und sonst nichts.
        Hier ``{"leer": True}`` zurueckzugeben waere die schlechtere Antwort:
        das hiesse "im Postfach ist nichts hinterlegt", und das weiss dieser
        Kanal gar nicht.
        """
        raise MailFehler(
            "Ueber IMAP laesst sich keine Signatur aus dem Postfach lesen – das ist "
            "eine Eigenschaft von Exchange (OWA/Outlook im Web). Lege die Signatur "
            "unter 'Neue Signatur' von Hand an.", "kanal", "imap")

    def adressen_suchen(self, frage: str, limit: int = 10) -> list[dict]:
        """IMAP hat kein Adressbuch – und sagt das im Klartext.

        Dieselbe Begruendung wie bei ``signatur_lesen``: eine leere Liste
        zurueckzugeben hiesse "niemand dieses Namens gefunden", und das weiss
        dieser Kanal gar nicht. Kategorie ``kanal``, damit
        ``backend.adressbuch`` auf das Verzeichnis (AD) ausweichen kann –
        genau wie die Kanalwahl des Clients auf IMAP ausweicht.
        """
        raise MailFehler(
            "Ueber IMAP laesst sich kein Adressbuch durchsuchen – das ist eine "
            "Eigenschaft von Exchange (EWS). Die Adresse muss vollstaendig "
            "angegeben werden.", "kanal", "imap")

    def test(self) -> dict:
        c, name = self._waehlen(self.konto.ordner_eingang, schreibbar=False)
        try:
            typ, daten = c.uid("SEARCH", None, "ALL")
            gesamt = len((daten[0] or b"").split()) if typ == "OK" else -1
            typ, daten = c.uid("SEARCH", None, "UNSEEN")
            unge = len((daten[0] or b"").split()) if typ == "OK" else -1
            return {"ok": True, "kanal": "imap", "postfach": self.konto.adresse,
                    "imap_host": self.konto.imap_host, "smtp_host": self.konto.smtp_host,
                    "ordner": name, "eingang_gesamt": gesamt, "eingang_ungelesen": unge}
        except Exception as e:  # noqa: BLE001
            raise _einordnen(e, "imap") from e


# ═══════════════════════════════════════════════════════════════════════════
# Fassade mit Kanalwahl
# ═══════════════════════════════════════════════════════════════════════════

_OPERATIONEN = ("test", "ordner_liste", "liste", "lesen", "senden", "antworten",
                "weiterleiten", "verschieben", "loeschen", "kategorie", "gelesen",
                "signatur_lesen", "adressen_suchen", "suchen", "verlauf")



# Anhaenge, die als Lesetext geschwaerzt werden; alles andere geht unveraendert
# (ein Office-Dokument laesst sich hier nicht sicher umschreiben).
_DLP_TEXTENDUNGEN = (".txt", ".csv", ".md", ".json", ".log", ".ini", ".conf", ".cfg",
                     ".yaml", ".yml", ".xml", ".env", ".properties", ".sh", ".ps1", ".py")


def _dlp_mail(a, b, anhaenge):
    """Data Loss Protection (backend/dlp.py) fuer jeden Sendeweg: Betreff/Text/HTML
    und Text-Anhaenge ohne Kennwoerter."""
    from backend import dlp
    a, n1 = dlp.schwaerzen(a or "") if isinstance(a, str) else (a, 0)
    b, n2 = dlp.schwaerzen(b or "") if isinstance(b, str) else (b, 0)
    n = n1 + n2
    if anhaenge:
        neu = []
        for name, inhalt in anhaenge:
            if isinstance(inhalt, (bytes, bytearray)) and str(name).lower().endswith(_DLP_TEXTENDUNGEN):
                try:
                    t, m = dlp.schwaerzen(bytes(inhalt).decode("utf-8"))
                    if m:
                        inhalt, n = t.encode("utf-8"), n + m
                except UnicodeDecodeError:
                    pass
            neu.append((name, inhalt))
        anhaenge = neu
    if n:
        dlp.melden("mail", n, ["inhalt"])
    return a, b, anhaenge


def _dlp_html(html, text):
    """Guertel fuer den HTML-Teil einer Antwort (Befund 2026-12-18).

    ``_dlp_mail`` schwaerzt den FERTIGEN HTML-String – dort trennt Auszeichnung das
    Stichwort vom Wert ("<p>Kennwort:<br>W</p>", "Kennwort:&nbsp;W"), und kein
    Muster sieht ihn. Geprueft wird deshalb der Text des HTML
    (``dlp.html_enthaelt``). Steht dort noch ein Geheimnis, laesst es sich im
    Markup nicht sauber ersetzen: der HTML-Teil wird aus dem (schon geschwaerzten)
    Textteil neu gebaut – die Formatierung einer HTML-Signatur geht dabei verloren,
    ihr Text steht im Textteil. Bleibt auch dann etwas, wird verweigert."""
    from backend import dlp, mail_body
    if not isinstance(html, str) or not html.strip() or not dlp.html_enthaelt(html):
        return html
    neu = mail_body.text_zu_html(text or "")
    if neu and not dlp.html_enthaelt(neu):
        dlp.melden("mail", 1, ["html_neu"])
        return neu
    dlp.melden("mail", 1, ["verweigert"])
    raise MailFehler("Senden verweigert: der HTML-Teil der Nachricht enthält ein Kennwort oder "
                     "Geheimnis, das sich nicht entfernen lässt (Data Loss Protection).", "eingabe")


def _ews_anhaenge_laden(anhaenge, endungen) -> list:
    """``[(name, bytes|None), …]`` der EWS-Dateianhaenge mit diesen Endungen.
    ``content`` holt exchangelib bei Bedarf nach; ein angehaengtes ELEMENT (eine
    Nachricht) hat keinen Dateiinhalt und keinen Dateinamen mit Endung."""
    aus = []
    for a in anhaenge or []:
        name = str(getattr(a, "name", "") or "")
        if name.lower().endswith(tuple(endungen)):
            inhalt = getattr(a, "content", None)
            aus.append((name, bytes(inhalt) if isinstance(inhalt, (bytes, bytearray)) else None))
    return aus


def _imap_anhaenge_laden(msg, endungen) -> list:
    """Wie ``_ews_anhaenge_laden`` fuer eine IMAP-Nachricht (liegt ganz im Speicher)."""
    aus = []
    for teil in msg.walk():
        if teil.get_content_maintype() == "multipart" or not teil.get_filename():
            continue
        name = _Imap._dec(teil.get_filename())
        if name.lower().endswith(tuple(endungen)):
            roh = teil.get_payload(decode=True)
            aus.append((name, bytes(roh) if isinstance(roh, (bytes, bytearray)) else None))
    return aus


def _weiterleiten_pruefstoff(original) -> list:
    """Was eine EWS-Weiterleitung vom Original ZUSAETZLICH zu Betreff, sichtbarem und
    verborgenem Text (Q14) mitschickt, als Text (2026-12-18).

    Die Weiterleitung geht SERVERSEITIG samt rohem Rumpf und Anhaengen hinaus.
    HTML-Kommentare, ``<textarea>``/``<title>``, Attributwerte
    (``href="https://admin:W@host"``) und Text-Anhaenge stehen weder im sichtbaren
    noch im verborgenen Text. Wirft ``ValueError``, wenn sich etwas nicht pruefen
    laesst (fail-closed)."""
    from backend import dlp
    stoff = [str(getattr(original, "roh_text", "") or "")]
    stoff += list(dlp.html_fassungen(getattr(original, "roh_html", "") or ""))
    if getattr(original, "anhaenge", None):
        laden = getattr(original, "anhang_laden", None)
        if not callable(laden):
            raise ValueError("Anhaenge nicht ladbar")
        for name, inhalt in laden(_DLP_TEXTENDUNGEN):
            if inhalt is None:
                raise ValueError("Anhang %s nicht lesbar" % name)
            stoff.append(name)
            stoff.append(bytes(inhalt).decode("utf-8", "replace"))
    return stoff

class MailClient:
    """Ein Postfach, zwei moegliche Wege dorthin.

    Der gewaehlte Kanal wird nach dem ersten Erfolg FESTGEHALTEN
    (``self.aktiver_kanal``): sonst wuerde jeder Aufruf erneut den EWS-Weg
    versuchen und in dieselbe Zeitueberschreitung laufen – bei einem Regel-Lauf
    mit zehn Nachrichten zehnmal.
    """

    def __init__(self, konto: MailKonto):
        ok, grund = konto.gueltig()
        if not ok:
            raise MailFehler(grund, "eingabe")
        self.konto = konto
        self.aktiver_kanal = ""
        self._ews = _Ews(konto)
        self._imap = _Imap(konto)

    # ── Kanalwahl ───────────────────────────────────────────────────────────
    def _kandidaten(self) -> list:
        gewuenscht = (self.konto.kanal or "auto").lower()
        if self.aktiver_kanal == "ews":
            return [self._ews]
        if self.aktiver_kanal == "imap":
            return [self._imap]
        if gewuenscht == "ews":
            return [self._ews]
        if gewuenscht == "imap":
            return [self._imap]
        return [self._ews, self._imap]

    def _ruf(self, op: str, *a, **kw):
        """Vorgang ueber den ersten nutzbaren Kanal ausfuehren.

        SCHEITERN BEIDE KANAELE, MUSS DIE MELDUNG BEIDE NENNEN. Der erste
        Anlauf ist fast immer der interessante: auf DEV meldete der Fehler nur
        "Kein IMAP-Server hinterlegt", obwohl vorher EWS an einem
        Autodiscover-Problem gescheitert war – ein Administrator sucht dann am
        falschen Ende (und traegt einen IMAP-Server ein, den er nicht braucht).
        """
        if op not in _OPERATIONEN:
            raise MailFehler("Unbekannte Mail-Operation '%s'." % op, "eingabe")
        vorherige: list[str] = []
        kandidaten = self._kandidaten()
        for i, backend in enumerate(kandidaten):
            try:
                ergebnis = getattr(backend, op)(*a, **kw)
                self.aktiver_kanal = backend.kanal
                self._erfolg_melden()
                return ergebnis
            except Exception as e:  # noqa: BLE001
                f = e if isinstance(e, MailFehler) else _einordnen(e, backend.kanal)
                letzter = i + 1 >= len(kandidaten)
                if f.kategorie not in _RUECKFALL_KATEGORIEN or letzter:
                    if f.kategorie == "auth":
                        self._anmeldefehler_melden()
                    if vorherige:
                        # Vorgeschichte anhaengen, Kategorie und Kanal des
                        # letzten Versuchs behalten (der Aufrufer entscheidet
                        # daran ueber den Rueckfall).
                        f = MailFehler("%s | Zuvor versucht: %s"
                                       % (f, "; ".join(vorherige)),
                                       f.kategorie, f.kanal)
                    raise f from e
                vorherige.append("%s → %s" % (backend.kanal, f))
                print("[Mail] Kanal %s nicht nutzbar (%s) – versuche %s"
                      % (backend.kanal, f, kandidaten[i + 1].kanal), flush=True)
        raise MailFehler("Kein Zugangsweg zum Postfach.", "kanal")

    def _erfolg_melden(self) -> None:
        """Erste gelungene Anmeldung an ``konto.bei_erfolg`` melden (einmal)."""
        konto = getattr(self, "konto", None)
        rueckruf = getattr(konto, "bei_erfolg", None)
        if not rueckruf:
            return
        konto.bei_erfolg = None
        try:
            rueckruf()
        except Exception as e:  # noqa: BLE001
            print("[Mail] Erfolg nicht vermerkt: %s" % type(e).__name__, flush=True)

    def _anmeldefehler_melden(self) -> None:
        rueckruf = getattr(getattr(self, "konto", None), "bei_anmeldefehler", None)
        if not rueckruf:
            return
        try:
            rueckruf()
        except Exception as e:  # noqa: BLE001
            print("[Mail] Anmeldefehler nicht vermerkt: %s" % type(e).__name__, flush=True)

    def schliessen(self) -> None:
        try:
            self._imap.schliessen()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.schliessen()
        return False

    # ── Vorgaenge ───────────────────────────────────────────────────────────
    def test(self) -> dict:
        return self._ruf("test")

    def ordner(self) -> list[dict]:
        return self._ruf("ordner_liste")

    def liste(self, ordner: str = "", seit: float = 0.0, limit: int = 25,
              nur_ungelesen: bool = False, suche: str = "") -> list[MailNachricht]:
        return self._ruf("liste", ordner=ordner, seit=seit, limit=limit,
                         nur_ungelesen=nur_ungelesen, suche=suche)

    def lesen(self, msg_id: str, ordner: str = "") -> MailNachricht:
        return self._ruf("lesen", msg_id, ordner=ordner)

    def suchen(self, kriterien: dict, limit: int = 25) -> list[MailNachricht]:
        """Kriterien VORHER mit ``mail_postfach.filter_norm`` pruefen."""
        return self._ruf("suchen", kriterien, limit=limit)

    def verlauf(self, gespraech: str, limit: int = 50) -> list[MailNachricht]:
        return self._ruf("verlauf", gespraech, limit=limit)

    def senden(self, an, betreff: str, text: str, cc=None, entwurf: bool = False,
               anhaenge=None) -> str:
        """``anhaenge``: ``[(dateiname, inhalt), …]`` – aufgeloest und geprueft
        von ``backend.mail_anhang``, hier nur noch Bytes."""
        betreff, text, anhaenge = _dlp_mail(betreff, text, anhaenge)
        return self._ruf("senden", an, betreff, text, cc=cc, entwurf=entwurf,
                         anhaenge=anhaenge)

    def antworten(self, msg_id: str, text: str, allen: bool = False,
                  entwurf: bool = False, html: str = "") -> str:
        text, html, _a = _dlp_mail(text, html, None)
        html = _dlp_html(html, text)
        return self._ruf("antworten", msg_id, text, allen=allen, entwurf=entwurf,
                         html=html)

    def weiterleiten(self, msg_id: str, an, text: str = "", entwurf: bool = False) -> str:
        # Data Loss Protection: die Originalnachricht geht serverseitig mit und
        # laesst sich nicht schwaerzen – traegt sie ein Kennwort, unterbleibt es.
        from backend import dlp
        text, _h, _a = _dlp_mail(text, "", None)
        try:
            original = self.lesen(msg_id)
        except Exception:  # noqa: BLE001 - nicht pruefbar = nicht weiterleiten
            original = None
        # Weitergeleitet wird das GANZE Original (serverseitig, samt verstecktem Text). Bis
        # 2026-12-15 wurde nur der sichtbare Text geprueft – bei einer zurueckgehaltenen Mail
        # also NICHTS (Befund Q14), und ``html`` gibt es an der Nachricht gar nicht.
        if original is None or not getattr(original, "vollstaendig", False):
            if original is not None:
                dlp.melden("mail:weiterleiten", 1, ["ungeprueft"])
            raise MailFehler("Weiterleiten verweigert: die Nachricht lässt sich vorher nicht auf "
                             "Kennwörter prüfen (Data Loss Protection).", "eingabe")
        stoff = [str(getattr(original, f, "") or "") for f in ("betreff", "text", "verborgen")]
        # Seit 2026-12-18 zusaetzlich der ROHE Rumpf (Kommentare, Attribute, Entitaeten)
        # und Text-Anhaenge – EWS schickt sie mit. IMAP schickt nur den sichtbaren Text
        # (``_Imap.weiterleiten``), dort bleibt es bei der Pruefung oben.
        if self.aktiver_kanal != "imap":
            try:
                stoff += _weiterleiten_pruefstoff(original)
            except Exception:  # noqa: BLE001 - nicht pruefbar = nicht weiterleiten
                dlp.melden("mail:weiterleiten", 1, ["ungeprueft"])
                raise MailFehler("Weiterleiten verweigert: die Nachricht oder ihre Anhänge lassen "
                                 "sich vorher nicht auf Kennwörter prüfen (Data Loss Protection).",
                                 "eingabe") from None
        if dlp.enthaelt("\n".join(stoff)):
            dlp.melden("mail:weiterleiten", 1, ["verweigert"])
            raise MailFehler("Weiterleiten verweigert: die Nachricht enthält ein Kennwort oder "
                             "Geheimnis (Data Loss Protection). Bitte eine neue Nachricht ohne "
                             "das Kennwort schreiben.", "eingabe")
        return self._ruf("weiterleiten", msg_id, an, text=text, entwurf=entwurf)

    def signatur_lesen(self) -> dict:
        """Im Postfach hinterlegte Signatur lesen (nur EWS, siehe ``_Ews``)."""
        return self._ruf("signatur_lesen")

    def adressen_suchen(self, frage: str, limit: int = 10) -> list[dict]:
        """Adressbuch des Postfachs durchsuchen (nur EWS, siehe ``_Ews``)."""
        return self._ruf("adressen_suchen", frage, limit=limit)

    def verschieben(self, msg_id: str, ziel: str) -> str:
        return self._ruf("verschieben", msg_id, ziel)

    def loeschen(self, msg_id: str, endgueltig: bool = False) -> str:
        return self._ruf("loeschen", msg_id, endgueltig=endgueltig)

    def kategorie(self, msg_id: str, name: str) -> str:
        return self._ruf("kategorie", msg_id, name)

    def gelesen(self, msg_id: str, gelesen: bool = True) -> str:
        return self._ruf("gelesen", msg_id, gelesen=gelesen)
