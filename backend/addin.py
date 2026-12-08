"""Outlook-Add-in: Manifest-Erzeugung und Auslieferung.

**Was das ist:** ein Office *Web*-Add-in (Office.js), das die Funktionen des
Bereichs ``/email`` in ein Aufgabenfenster in Outlook holt – eigenes Postfach
hinterlegen, Regeln pflegen, Protokoll lesen – und zusaetzlich das, wofuer es
ein Add-in ueberhaupt braucht: **die gerade markierte Nachricht mit einer Regel
verarbeiten** (``POST /api/email/rules/{id}/run_message``).

WARUM EIN WEB-ADD-IN UND KEIN VSTO/COM-PLUGIN
---------------------------------------------
Das neue Outlook fuer Windows unterstuetzt **keine** VSTO- und COM-Add-ins mehr;
migriert werden muss auf Web-Add-ins. Ein Web-Add-in laeuft ausserdem im
klassischen Outlook, in Outlook im Web und auf Mac – ein COM-Add-in nur im
klassischen Windows-Outlook. Es gibt also keine zweite ernsthafte Option.

WAS MICROSOFT-SEITIG NICHT IN UNSERER HAND LIEGT (Stand 2026-08)
----------------------------------------------------------------
Das **neue** Outlook fuer Windows unterstuetzt derzeit keine
**On-Premises-Exchange-Konten** (auch keine Hybrid-/Sovereign-Konten) – es kann
ein Postfach auf einem Exchange 2019 im Haus also gar nicht erst oeffnen, ganz
unabhaengig von Add-ins. Wo das Postfach on-prem liegt, sind die tragfaehigen
Wege deshalb **klassisches Outlook** (Microsoft 365 / Office 2021+) und
**Outlook im Web** des eigenen Exchange. Das ist keine Eigenschaft dieses
Add-ins, sondern des Clients; es ist in ``docs/outlook-addin.md`` benannt,
damit niemand den Fehler bei uns sucht.

MANIFEST-FORM: XML, NICHT DAS UNIFIED JSON MANIFEST
---------------------------------------------------
Das JSON-Manifest ("unified manifest for Microsoft 365") setzt eine
Bereitstellung ueber Microsoft 365 voraus. Ein Exchange im Haus kennt nur das
XML-Manifest ("add-in only manifest"), und genau darueber laeuft das Sideloading
per *Add-Ins verwalten* bzw. per Exchange-Verwaltungskonsole. Deshalb XML –
und deshalb ``Mailbox 1.3`` als Anforderung: hoehere Anforderungssaetze wuerden
das Add-in auf einem Exchange im Haus gar nicht erst installierbar machen.

WARUM DAS MANIFEST ERZEUGT UND NICHT ALS DATEI GEPFLEGT WIRD
-------------------------------------------------------------
Jede URL darin muss auf **diesen** Server zeigen. Eine Datei im Repo muesste auf
jedem Server von Hand angepasst werden – das ist genau das Drift-Muster, das in
diesem Projekt schon mehrfach teuer war (zuletzt die Landing-Page). Der
Administrator laedt ``/addin/manifest.xml`` und hat eine fertige Datei.

Die **Kennung** (``<Id>``) ist deshalb nicht fest verdrahtet, sondern aus der
Basis-URL abgeleitet (UUIDv5): auf demselben Server bleibt sie ueber alle
Aktualisierungen stabil (sonst gaelte das Add-in als ein neues und muesste neu
installiert werden), zwei Jarvis-Instanzen am selben Exchange kollidieren aber
nicht miteinander.
"""

from __future__ import annotations

import os
import re
import uuid
from xml.sax.saxutils import escape as _escape


def x(wert) -> str:
    """XML-Maskierung fuer Text UND Attributwerte – die EINZIGE hier.

    ``xml.sax.saxutils.escape`` maskiert **kein** Anfuehrungszeichen. Ein
    Branding-Name wie ``Nex"us`` hat damit das ``DefaultValue="…"`` zerlegt und
    ein unlesbares Manifest erzeugt (beim Bauen aufgefallen). ``&quot;`` ist in
    Text und Attribut gleichermassen gueltig, deshalb genuegt eine Funktion –
    zwei Konventionen nebeneinander waren genau die Fehlerquelle.
    """
    return _escape(str(wert), {'"': "&quot;", "'": "&apos;"})

# Eigener Zaehler, ausschliesslich fuer das Add-in-Manifest – NICHT die
# Projektversion.
#
# ZU ERHOEHEN IST SIE NUR BEI AENDERUNGEN AM MANIFEST SELBST (Knoepfe,
# Berechtigungen, Anforderungssatz, URLs). Aenderungen an den
# Aufgabenfenster-Dateien brauchen sie NICHT: die liegen auf diesem Server,
# werden mit ``no-store`` ausgeliefert und erreichen jedes installierte Add-in
# beim naechsten Oeffnen. Der Kommentar behauptete bis zum 2026-08-18 das
# Gegenteil und haette zu Manifest-Ausrollungen ohne jeden Anlass gefuehrt.
#
# Outlook uebernimmt ein geaendertes Manifest ausschliesslich bei HOEHERER
# Zahl – und **nur, wenn es neu installiert wird**: fuer Add-ins aus Datei oder
# URL gibt es keine automatische Aktualisierung (``New-App -Url`` holt das
# Manifest einmalig beim Installieren, ein ``Update-App`` existiert nicht).
# Genau deshalb steht die Zahl unten auch in der Taskpane-URL: nur so kann das
# Fenster merken, dass es aus einem veralteten Manifest geladen wurde.
ADDIN_VERSION = "1.3.0.0"

# Fassung MIT Lesezugriff des Add-ins auf das ganze Postfach (Schalter
# ``addin_client_ews``). Eigene, hoehere Nummer: wer den Schalter einschaltet,
# bekommt ein anderes Manifest, und das Fenster weist das installierte als
# veraltet aus (``versionPruefen`` in addin.js vergleicht mit
# ``GET /api/addin/version``). Wird er wieder AUSgeschaltet, ist die
# installierte Nummer groesser als die ausgelieferte – dann zeigt das Fenster
# kein Band, nutzt das Recht aber nicht mehr (der Server sagt ``client: false``).
ADDIN_VERSION_POSTFACH = "1.3.1.0"


def postfach_lesen() -> bool:
    """Ist Weg B (das Add-in liest das Postfach selbst) eingeschaltet?"""
    try:
        from backend import mail_accounts  # noqa: PLC0415
        return mail_accounts.addin_client_ews()
    except Exception:  # noqa: BLE001
        return False


def manifest_version() -> str:
    """Die Version des Manifests, das dieser Server JETZT ausliefert."""
    return ADDIN_VERSION_POSTFACH if postfach_lesen() else ADDIN_VERSION


def berechtigung() -> str:
    """Das Recht im Manifest.

    * ``ReadWriteItem`` (Vorgabe, seit 2026-12-03 statt ``ReadItem``): noetig,
      damit das Verfassen-Fenster einen Entwurf in die Nachricht EINFUEGEN kann
      (``body.setSelectedDataAsync``, ``subject.setAsync``). Es betrifft nur die
      gerade offene Nachricht.
    * ``ReadWriteMailbox``, wenn der Administrator Weg B eingeschaltet hat: nur
      damit ist ``makeEwsRequestAsync`` erlaubt. Das Recht ist gross – EWS
      koennte damit auch senden. Das Fenster ruft deshalb ausschliesslich feste
      LESENDE Vorlagen (``FindFolder``, ``FindItem``, ``GetItem``, siehe
      ``frontend/addin/ews.js``); ein Waechter prueft die Liste.
    """
    return "ReadWriteMailbox" if postfach_lesen() else "ReadWriteItem"

# Anforderungssatz. 1.3 ist die hoechste Stufe, die auf einem Exchange im Haus
# durchweg verfuegbar ist; alles darueber (z.B. 1.14 fuer ein Aufgabenfenster
# ohne markierte Nachricht) wuerde die Installation dort verhindern.
MAILBOX_MIN = "1.3"

# Fester Namensraum fuer die abgeleitete Kennung. Nicht aendern – eine
# Aenderung erzeugt auf jedem Server eine neue Add-in-Kennung, und Outlook haelt
# das Ergebnis fuer ein anderes Add-in (das alte bliebe daneben installiert).
_NS = uuid.UUID("6b3f1f8e-2c74-5a9d-9f21-4d7c8e2a1b60")


def basis_url(request=None) -> str:
    """Basis-URL dieses Servers, ohne abschliessenden Schraegstrich.

    Reihenfolge: ausdrueckliche Einstellung → Anfrage → leer. Die Einstellung
    (``JARVIS_ADDIN_BASE``) gibt es, weil der Host-Kopf hinter einem
    Rueckwaertsproxy nicht der Name sein muss, unter dem die Arbeitsplaetze den
    Server erreichen – und im Manifest steht die URL, die der CLIENT aufruft.

    **Immer https**: Office laedt Add-in-Quellen ausschliesslich ueber HTTPS.
    Ein Manifest mit ``http://`` wird stillschweigend nicht geladen, deshalb
    wird das Schema hier hart gesetzt statt uebernommen.
    """
    fest = _feste_basis()
    if fest:
        roh = fest
    elif request is not None:
        roh = str(getattr(request, "base_url", "") or "")
    else:
        roh = ""
    roh = roh.strip().rstrip("/")
    if not roh:
        return ""
    if roh.startswith("http://"):
        roh = "https://" + roh[len("http://"):]
    elif not roh.startswith("https://"):
        roh = "https://" + roh
    return roh


def _feste_basis() -> str:
    """Ausdruecklich eingestellte Basis (``JARVIS_ADDIN_BASE`` > ``addin_base_url``)."""
    fest = (os.environ.get("JARVIS_ADDIN_BASE") or "").strip()
    if not fest:
        try:
            from backend.config import config  # noqa: PLC0415
            fest = str(config.get_setting("addin_base_url", "") or "").strip()
        except Exception:  # noqa: BLE001
            fest = ""
    return fest


def sso_basis(request, eigene_adresse) -> str:
    """Basis-URL, gegen die das ``aud`` eines Exchange-Tokens geprueft wird.

    Leer heisst: KEIN SSO (fail-closed).

    BEFUND 2026-11-29: ohne feste ``addin_base_url`` kam die erwartete
    Zieladresse aus dem Host-Kopf der Anfrage – und den waehlt der Absender.
    Die Host-Pruefung steht bei selbst signiertem Zertifikat nur auf "melden"
    und hielt die Anfrage nicht auf. Ein Token, das ein FREMDES Add-in
    (``https://fremd.example/addin/taskpane.html``) im Outlook des Opfers
    geholt hat, passte dann mit ``Host: fremd.example`` und wurde angenommen.

    Jetzt: feste Basis → die gilt. Sonst nur, wenn der Host-Kopf eine Adresse
    DIESES Servers ist (``eigene_adresse`` = ``host_pruefung.eigene_adresse``,
    UNABHAENGIG vom Modus der Host-Pruefung) und kein Name, unter dem nur der
    Server selbst erreichbar ist (``localhost`` …).

    NACHTRAG 2026-12-08 (Mythos 5.2 N1): hier hing bis dahin die allgemeine
    Namensliste der Host-Pruefung – samt der Hosts aus ``cors_origins``
    (fremde Ursprungsadressen) und mit beliebigem Port. ``eigene_adresse``
    kennt nur die eigenen Namen und den eigenen Port.
    """
    if _feste_basis():
        return basis_url(None)
    if request is None:
        return ""
    try:
        host = str(request.headers.get("host") or "")
    except Exception:  # noqa: BLE001
        host = ""
    if not host:
        return ""
    try:
        if not eigene_adresse(host):
            return ""
    except Exception:  # noqa: BLE001
        return ""
    basis = basis_url(request)
    if not basis or ist_lokale_basis(basis):
        return ""
    return basis


# Hostnamen, unter denen NUR der Server selbst erreichbar ist. Ein Manifest mit
# einer solchen Adresse ist auf jedem Arbeitsplatz unbrauchbar – und der Fehler
# ist uebel zu deuten: Outlook installiert das Add-in klaglos, das
# Aufgabenfenster bleibt dann leer (der Arbeitsplatz hat unter "localhost"
# keinen Jarvis). Deshalb wird die Auslieferung verweigert statt gewarnt.
_LOKALE_NAMEN = ("localhost", "127.0.0.1", "[::1]", "::1", "0.0.0.0")


def ist_lokale_basis(basis: str) -> bool:
    """True, wenn die Basis-URL nur auf dem Server selbst gilt."""
    wert = (basis or "").strip().lower()
    for schema in ("https://", "http://"):
        if wert.startswith(schema):
            wert = wert[len(schema):]
            break
    host = wert.split("/")[0].split("?")[0]
    # Port abtrennen – aber nicht innerhalb einer IPv6-Klammer.
    if host.startswith("["):
        host = host.split("]")[0] + "]"
    else:
        host = host.split(":")[0]
    return host in _LOKALE_NAMEN


# ── Passt das Serverzertifikat zur Adresse im Manifest? ─────────────────────
# GEMELDET AUS DEM ECHTEN BETRIEB (2026-08-24): "Office 365 vertraut dem Add-in
# nicht". Ursache war NICHT die Selbstsignierung – auf dem Server lag ein
# Zertifikat der internen Firmen-CA fuer `dp.<firma>.<tld>` (die Domaenen-
# Rechner vertrauen dieser CA per AD). Das Manifest zeigte aber auf die
# IP-ADRESSE des Servers, und die stand nicht im Zertifikat. Damit ist es eine
# NAMENSABWEICHUNG: Office bricht das Laden ab, obwohl Zertifikat UND Vertrauen
# in Ordnung sind.
#
# Der Fehler ist von aussen nicht zu deuten – das Add-in installiert sich
# klaglos. Deshalb wird hier GEMESSEN statt geraten: welche Namen deckt das
# ausgelieferte Zertifikat wirklich ab (dieselbe Haltung wie bei der
# SAP-Zertifikatsbindung).
def zert_namen() -> list:
    """Namen und IPs, die das eigene Serverzertifikat abdeckt.

    Leere Liste heisst "nicht ermittelbar" – das ist NICHT dasselbe wie "deckt
    nichts ab". Bei einer TLS-Terminierung im Rueckwaertsproxy ist die lokale
    Datei ohnehin nicht massgeblich; deshalb ist alles hier ein HINWEIS und
    niemals eine Sperre.
    """
    try:
        from backend.security import CERT_FILE  # noqa: PLC0415
        import subprocess as _sp  # noqa: PLC0415
        if not CERT_FILE.exists():
            return []
        res = _sp.run(["openssl", "x509", "-in", str(CERT_FILE), "-noout",
                       "-subject", "-ext", "subjectAltName"],
                      capture_output=True, text=True, timeout=10)
        roh = (res.stdout or "") + (res.stderr or "")
    except Exception:  # noqa: BLE001
        return []
    # SAN zuerst: LIEGT EIN SAN VOR, IGNORIERT JEDER CLIENT DEN CN (RFC 6125,
    # so handhaben es alle heutigen Browser und auch Office). Der CN wurde hier
    # bis 2026-10-13 immer mitgezaehlt – auf dem Produktionsserver wies das
    # dessen INTERNEN Rechnernamen als "gedeckt" aus, obwohl das Zertifikat
    # ein SAN mit zwei anderen Namen traegt und kein Client ihn annimmt.
    # Also genau die Fehlmeldung, gegen die diese Funktion gebaut wurde: wer
    # `addin_base_url` darauf setzt, bekommt "passt" und danach von Office die
    # Meldung, es vertraue dem Add-in nicht.
    namen = [t.strip().lower()
             for t in re.findall(r"(?:DNS|IP Address):\s*([^,\s]+)", roh)]
    if not namen:
        # Kein SAN – nur dann ist der CN der Name, auf den sich ein Client
        # stuetzt (Altbestand). Dieselbe Reihenfolge wie in
        # http_umleitung.zertifikat_namen.
        namen = [t.strip().lower()
                 for t in re.findall(r"CN\s*=\s*([^,/\n]+)", roh)]
    return [n for n in dict.fromkeys(namen) if n]


def _host_aus(basis: str) -> str:
    wert = (basis or "").strip().lower()
    for schema in ("https://", "http://"):
        if wert.startswith(schema):
            wert = wert[len(schema):]
            break
    host = wert.split("/")[0].split("?")[0]
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.split(":")[0]


def zert_deckt_basis(basis: str) -> tuple:
    """``(gedeckt, host, namen)`` – deckt das Serverzertifikat diese Adresse?

    ``gedeckt`` ist ``None``, wenn es sich nicht feststellen laesst (kein
    Zertifikat lesbar, kein Host in der Basis). Wildcards werden beruecksichtigt:
    ``*.firma.de`` deckt ``dp.firma.de``, aber NICHT ``a.b.firma.de`` – genau so
    prueft es auch der Client.
    """
    host = _host_aus(basis)
    namen = zert_namen()
    if not host or not namen:
        return None, host, namen
    for n in namen:
        if n == host:
            return True, host, namen
        if n.startswith("*.") and host.endswith(n[1:]) \
                and host.count(".") == n.count("."):
            return True, host, namen
    return False, host, namen


def addin_id(basis: str) -> str:
    """Stabile Add-in-Kennung fuer diese Basis-URL (siehe Modulkopf)."""
    return str(uuid.uuid5(_NS, (basis or "jarvis").lower() + "/addin"))


def anzeigename() -> str:
    """Name des Add-ins – folgt dem Branding.

    Gleiche Quelle und gleiche Begruendung wie
    ``mail_accounts.kategorie_name()``: der Name steht im Menueband jedes
    Arbeitsplatzes. Ein White-Label-System darf dort nicht "Jarvis" schreiben.
    """
    try:
        from backend.mail_accounts import kategorie_name  # noqa: PLC0415
        name = (kategorie_name() or "").strip()
    except Exception:  # noqa: BLE001
        name = ""
    return (name or "Jarvis")[:40]


# Deckel fuer den Netzwerkpfad der Bereitstellung. Er ist eine ANZEIGE, kein
# Ziel – gedeckelt nur, damit die Oberflaeche in Form bleibt.
ORDNER_PFAD_MAX = 260


def ordner_pfad() -> str:
    """Netzwerkordner, in dem das Manifest fuer die Benutzer liegt – "" wenn keiner.

    **Warum das eine EINSTELLUNG ist und keine Konstante:** der Pfad ist
    hausintern, dieses Repo ist oeffentlich, und auf einem anderen Server gibt
    es diese Freigabe nicht. Gleiche Begruendung wie bei
    ``excel_addin.katalog_pfad()`` und ``jira_assist.paket_pfade()``.

    **Bewusst eine FUNKTION und kein Modulwert:** der Wert ist im Reiter
    aenderbar und muss ohne Dienstneustart greifen (Muster
    ``documents.retention_days()``).

    ⚠ **Der Pfad ist eine Angabe fuer MENSCHEN, kein Ziel fuer den Server.**
    Es wird nichts dorthin geschrieben und nichts von dort gelesen – die Datei
    legt der Administrator selbst ab (siehe ``excel_admin.js``: es gibt keine
    Browser-API, die in einen als Text genannten Ordner schreibt, und ein
    Server, der eine SMB-Freigabe dafuer einbindet, waere ein ganz anderes
    Kaliber). Deshalb wird die FORM nicht geprueft: UNC
    (``\\\\server\\freigabe``), ein verbundenes Laufwerk (``X:\\...``) und eine
    SharePoint-Adresse sind alle gueltig, und was davon im Haus gilt, weiss der
    Administrator besser als eine Regex. Eine Formpruefung waere hier keine
    Sicherheit, sondern eine Fehlerquelle.

    Entfernt werden nur nicht druckbare Zeichen: der Wert geht in eine
    Weboberflaeche und in einen Kopiervorgang – ein eingeschmuggelter
    Zeilenumbruch zerlegte die einzeilige Anzeige. Maskiert bzw. per
    ``textContent`` gesetzt wird zusaetzlich beim Anzeigen.
    """
    try:
        from backend import mail_accounts  # noqa: PLC0415
        cfg = mail_accounts.skill_config()
    except Exception:  # noqa: BLE001
        # Kein Skill, keine Konfiguration – dann gibt es auch keinen Pfad, und
        # die Oberflaeche bietet wie bisher den Download an.
        return ""
    roh = str(cfg.get("addin_ordner_pfad") or "")
    sauber = "".join(c for c in roh if c.isprintable())
    return sauber.strip()[:ORDNER_PFAD_MAX]


def dateiname() -> str:
    """Dateiname des Manifests fuer den Download – folgt dem Branding.

    Der Administrator legt die Datei ab und waehlt sie beim Sideloading wieder
    aus; auf einem White-Label-System hat sie deshalb den Namen des Hauses zu
    tragen und nicht "jarvis" (gemeldet 2026-08-17).

    Entschaerft auf ``[A-Za-z0-9_-]`` und klein: der Wert kommt aus dem
    Branding-Formular, geht in einen ``Content-Disposition``-Kopf und darf dort
    weder ein Anfuehrungszeichen noch einen Zeilenumbruch einschleusen. Bleibt
    nach dem Entschaerfen nichts uebrig (z.B. ein rein kyrillischer Name), gilt
    ``jarvis`` – ein Dateiname ohne Stamm waere schlechter als ein generischer.
    """
    roh = anzeigename().lower()
    sauber = "".join(c if (c.isascii() and (c.isalnum() or c in "-_")) else "-"
                     for c in roh)
    sauber = "-".join(t for t in sauber.split("-") if t)[:40]
    return "%s-outlook-addin.xml" % (sauber or "jarvis")


# Groessen, die das Manifest anfordert. 16/32/80 stehen im Menueband, 64/128
# in der Add-in-Verwaltung.
ICON_GROESSEN = (16, 32, 64, 80, 128)


def manifest(basis: str) -> str:
    """Vollstaendiges XML-Manifest fuer diese Basis-URL.

    **Die Reihenfolge der Elemente ist Schema-Vorgabe, keine Kosmetik** – ein
    vertauschtes Element laesst Exchange das Manifest mit einer generischen
    Meldung ablehnen ("Das Manifest ist ungueltig"), die nicht sagt, welche.

    Alles, was aus der Konfiguration kommt (Anzeigename), wird escaped: der
    Wert stammt aus dem Branding-Formular und ist damit Fremdeingabe.
    """
    basis = (basis or "").rstrip("/")
    marke = anzeigename()
    titel = "%s E-Mail" % marke
    beschreibung = (
        "Regeln fuer eingehende E-Mails anlegen und pflegen, die gerade "
        "geoeffnete Nachricht auswerten oder beantworten, das Postfach "
        "durchsuchen, Gespraeche verfolgen und beim Verfassen Texte entwerfen."
    )
    # DIE MANIFEST-VERSION GEHT ALS ABFRAGEPARAMETER MIT. Office.js hat keine
    # Schnittstelle, mit der ein Fenster die Version seines EIGENEN Manifests
    # lesen koennte – dieser Umweg ist der einzige Weg dorthin. Das Fenster
    # vergleicht den Wert mit ``GET /api/addin/version`` und weist ein
    # veraltetes Manifest aus, statt monatelang stillschweigend mit einem zu
    # laufen (siehe ``versionPruefen()`` in addin.js).
    #
    # Fehlt der Parameter, ist das ebenfalls eine Aussage: das Manifest ist
    # aelter als diese Pruefung.
    #
    # Ein Abfrageteil in ``SourceLocation`` ist zulaessig – Office haengt dort
    # selbst welche an (``_host_Info`` und weitere). **Kaeme je ein ZWEITER
    # Parameter dazu, muss das ``&`` als ``&amp;`` in das XML**, sonst ist die
    # Datei unlesbar und Exchange meldet nur "Das Manifest ist ungueltig".
    version = manifest_version()
    tp = "%s/addin/taskpane.html?mv=%s" % (basis, version)
    # XML VERBIETET "--" INNERHALB EINES KOMMENTARS – und ``x()`` kann das nicht
    # maskieren, weil es dafuer keine Entity gibt. Eine Umlaut-Domaene ist im
    # Punycode genau so geschrieben (``xn--mller-kva``), ebenso jeder Host mit
    # doppeltem Bindestrich: das Manifest waere unlesbar, und Exchange meldete
    # nur das generische "Das Manifest ist ungueltig". Fuer den Kommentar wird
    # die Adresse deshalb entschaerft; in den ATTRIBUTEN steht sie unveraendert.
    basis_komm = x(basis).replace("--", "&#45;&#45;")

    return """<?xml version="1.0" encoding="UTF-8"?>
<!--
  %(titel)s – Outlook-Add-in
  Erzeugt von %(basis_komm)s/addin/manifest.xml
  Diese Datei nicht von Hand bearbeiten: sie wird bei jedem Abruf neu aus der
  Serverkonfiguration erzeugt. Aenderungen gehen beim naechsten Abruf verloren.
-->
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xmlns:ov="http://schemas.microsoft.com/office/mailappversionoverrides"
           xsi:type="MailApp">
  <Id>%(id)s</Id>
  <Version>%(version)s</Version>
  <ProviderName>%(marke)s</ProviderName>
  <DefaultLocale>de-DE</DefaultLocale>
  <DisplayName DefaultValue="%(titel)s"/>
  <Description DefaultValue="%(desc)s"/>
  <IconUrl DefaultValue="%(basis)s/addin/icon-64.png"/>
  <HighResolutionIconUrl DefaultValue="%(basis)s/addin/icon-128.png"/>
  <SupportUrl DefaultValue="%(basis)s/email"/>
  <AppDomains>
    <AppDomain>%(basis)s</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Mailbox"/>
  </Hosts>
  <Requirements>
    <Sets>
      <Set Name="Mailbox" MinVersion="%(mailbox)s"/>
    </Sets>
  </Requirements>
  <FormSettings>
    <Form xsi:type="ItemRead">
      <DesktopSettings>
        <SourceLocation DefaultValue="%(tp)s"/>
        <RequestedHeight>420</RequestedHeight>
      </DesktopSettings>
    </Form>
    <Form xsi:type="ItemEdit">
      <DesktopSettings>
        <SourceLocation DefaultValue="%(tp)s"/>
      </DesktopSettings>
    </Form>
  </FormSettings>
  <!--
    %(perm)s: ReadWriteItem, damit das Verfassen-Fenster einen Entwurf in die
    offene Nachricht einfuegen kann; ReadWriteMailbox nur, wenn der
    Administrator das Lesen des Postfachs durch das Add-in eingeschaltet hat
    (Einstellungen, E-Mail). Gesendet wird nie vom Add-in.
  -->
  <Permissions>%(perm)s</Permissions>
  <Rule xsi:type="RuleCollection" Mode="Or">
    <Rule xsi:type="ItemIs" ItemType="Message" FormType="Read"/>
    <Rule xsi:type="ItemIs" ItemType="Message" FormType="Edit"/>
  </Rule>
  <DisableEntityHighlighting>false</DisableEntityHighlighting>

  <VersionOverrides xmlns="http://schemas.microsoft.com/office/mailappversionoverrides"
                    xsi:type="VersionOverridesV1_0">
    <Requirements>
      <bt:Sets DefaultMinVersion="%(mailbox)s">
        <bt:Set Name="Mailbox"/>
      </bt:Sets>
    </Requirements>
    <Hosts>
      <Host xsi:type="MailHost">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="MessageReadCommandSurface">
            <OfficeTab id="TabDefault">
              <Group id="jarvisMailGroup">
                <Label resid="grpLabel"/>
                <Control xsi:type="Button" id="jarvisMailTaskpane">
                  <Label resid="btnLabel"/>
                  <Supertip>
                    <Title resid="btnLabel"/>
                    <Description resid="btnTip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="ico16"/>
                    <bt:Image size="32" resid="ico32"/>
                    <bt:Image size="80" resid="ico80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <SourceLocation resid="tpUrl"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
          <ExtensionPoint xsi:type="MessageComposeCommandSurface">
            <OfficeTab id="TabDefault">
              <Group id="jarvisComposeGroup">
                <Label resid="grpLabel"/>
                <Control xsi:type="Button" id="jarvisComposeTaskpane">
                  <Label resid="btnCompose"/>
                  <Supertip>
                    <Title resid="btnCompose"/>
                    <Description resid="btnComposeTip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="ico16"/>
                    <bt:Image size="32" resid="ico32"/>
                    <bt:Image size="80" resid="ico80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <SourceLocation resid="tpUrl"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="ico16" DefaultValue="%(basis)s/addin/icon-16.png"/>
        <bt:Image id="ico32" DefaultValue="%(basis)s/addin/icon-32.png"/>
        <bt:Image id="ico80" DefaultValue="%(basis)s/addin/icon-80.png"/>
      </bt:Images>
      <bt:Urls>
        <bt:Url id="tpUrl" DefaultValue="%(tp)s"/>
      </bt:Urls>
      <bt:ShortStrings>
        <bt:String id="grpLabel" DefaultValue="%(marke)s"/>
        <bt:String id="btnLabel" DefaultValue="%(titel)s"/>
        <bt:String id="btnCompose" DefaultValue="%(titel_entwurf)s"/>
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="btnTip" DefaultValue="%(desc)s"/>
        <bt:String id="btnComposeTip" DefaultValue="%(desc_entwurf)s"/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
""" % {
        "id": addin_id(basis),
        "version": version,
        "mailbox": MAILBOX_MIN,
        "perm": berechtigung(),
        "titel_entwurf": x("%s Entwurf" % marke),
        "desc_entwurf": x("Den Text der Nachricht aus Stichworten entwerfen oder markierten "
                          "Text umformulieren, kuerzen, uebersetzen."),
        "basis": x(basis),
        "basis_komm": basis_komm,
        "marke": x(marke),
        "titel": x(titel),
        "desc": x(beschreibung),
        "tp": x(tp),
    }
