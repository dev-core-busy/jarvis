"""Persoenlicher Confluence-Zugang je Benutzer (Vorrang vor dem Sammelzugang).

**Entscheidung 2026-09-29:** Der in der Confluence-Skill-Config hinterlegte
Token ist ab jetzt der **Sammelzugang** und nur noch der RUECKFALL. Wer unter
*Mein Confluence-Zugang* (Bereich ``/confluence-addon``) einen eigenen PAT
hinterlegt, arbeitet damit.

WO DER EIGENE TOKEN WIRKT – UND WO AUSDRUECKLICH NICHT
-----------------------------------------------------
Er wirkt bei den ``confluence_*``-Werkzeugen, also **im Chat**: suchen, Seiten
lesen, Seiten anlegen/aendern, kommentieren, Anhaenge holen und ablegen. Das ist
die eine Stelle, an der ein gewoehnlicher Benutzer ueber Jarvis auf Confluence
zugreift – und damit die Stelle, an der bisher JEDER die Rechte EINES
Servertokens erbte ("fremde Zugangsdaten als Vollmacht", eines der vier Muster
aus der Endpunkt-Durchsicht vom 2026-08-04). Ein Confluence-PAT traegt die
Rechte seines Besitzers; mit eigenem Token sieht jeder genau die Bereiche, fuer
die er in Confluence berechtigt ist – und **schreibt unter seinem eigenen
Namen**, was in der Confluence-Historie sichtbar bleibt.

**⚠ VORGABE DES BETREIBERS 2026-09-29: IN JEDEM JARVIS-BEREICH.** Wo ein
angemeldeter Benutzer hinter dem Aufruf steht, hat sein Zugang Vorrang – auch im
Destiller, im ``/wissen``-Import, in der Confluence-Einbindung, im
Support-Assistenten und in den ``/api/confluence/*``-Endpunkten
(``main._confluence_client(user)``). Anlass: der Sammel-Token durfte auf ECHT in
25 von 26 Bereichen nur lesen, das Anlegen aus dem Destiller scheiterte daran.

**Sammelzugang bleibt nur dort, wo KEINE Person dahinter steht:**

* ``backend/confluence_abgleich.py`` – der Wissensabgleich laeuft im Cron. Folge:
  ein Bereich, den NUR der eigene Token sieht, laesst sich in der Einbindung
  auswaehlen, der Abgleich kann ihn aber nicht lesen (er gilt dann als
  gescheitert, sein Bestand bleibt unberuehrt).
* ``backend/avatar.py`` – holt Profilbilder fuer ALLE Benutzer.
* ``GET /api/confluence/test`` – prueft GENAU den hinterlegten Sammelzugang.

DER BENUTZER SETZT NUR DEN TOKEN, NIE DIE ADRESSE
-------------------------------------------------
Gleiche Entscheidung und gleiche Begruendung wie in ``jira_accounts``: es gibt
**ein** Haus-Confluence, ein freies Adressfeld waere eine SSRF-Flaeche ohne
Gegenwert und zoege die ganze Host-Freigabeliste samt Admin-Pflege nach sich.
Die Adresse kommt IMMER aus der Skill-Config. Fehlt sie dort, gibt es auch mit
eigenem Token keine Verbindung, und die Meldung sagt genau das.

**KEIN AUSSETZER nach Anmeldefehlern** – wie bei Jira und aus demselben Grund:
ein abgelaufener PAT sperrt kein Konto, er wird schlicht abgelehnt. Vermerkt
werden trotzdem letzter Erfolg und letzter Fehler; ein toter Token muss sichtbar
sein, sonst sucht der Benutzer den Fehler in der Auswertung.

**KEIN KLARTEXT-RUECKFALL.** Fehlt ``cryptography``, wird das Speichern
abgelehnt statt den Token unverschluesselt abzulegen.
``data/confluence_accounts.json`` ist 0640, ``data/.confluencekey`` ist 0600,
beide stehen in ``_APP_DENY_REL``, ``PRIVATE_FILES`` bzw.
``PRIVATE_FILES_STRENG`` und ``SHELL_SECRET_PATHS``. Kein Endpunkt gibt einen
Token heraus, auch nicht maskiert – die Laenge allein ist schon eine Aussage.
Der EINE ausdrueckliche Abrufweg ist ``klartext()`` ueber
``POST /api/secret/reveal`` (protokolliert, Anweisung des Betreibers
2026-09-04).
"""

from __future__ import annotations

import contextvars
import json
import os
import threading
import time
from pathlib import Path

from backend.confluence_client import (ConfluenceClient, ConfluenceError,
                                       get_confluence_config)
from backend.sitzungs_token import SitzungsSpeicher

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
KONTEN_DATEI = DATA_DIR / "confluence_accounts.json"
SCHLUESSEL_DATEI = DATA_DIR / ".confluencekey"

DATEI_MODUS = 0o640
SCHLUESSEL_MODUS = 0o600


class ConfluenceKontoFehler(Exception):
    """Fehler bei der Pflege eines persoenlichen Zugangs.

    ``kategorie``: ``eingabe`` (=> HTTP 400) oder ``fehler`` (=> 500). Getrennt,
    damit die Oberflaeche einen Tippfehler nicht wie einen Serverausfall
    darstellt."""

    def __init__(self, message: str, kategorie: str = "eingabe"):
        self.kategorie = kategorie
        super().__init__(message)


# ── Wer laeuft gerade? ──────────────────────────────────────────────────────
# Gleiche Mechanik wie ``jira_accounts.current_jira_user``: ``agent.py::
# _execute_tool`` setzt den Wert pro Werkzeug-Aufruf und nimmt ihn im
# ``finally`` zurueck.
#
# BEWUSST NICHT ueber ``sandbox.tool_user()``: der ist fuer privilegierte
# Benutzer absichtlich LEER ("keine Einschraenkung"). Ein Confluence-Zugang ist
# aber keine Rechtefrage, sondern eine Personenfrage – ein Administrator hat
# genauso einen eigenen Confluence-Benutzer.
#
# UND NIEMALS ALS WERKZEUG-PARAMETER: sonst koennte das Modell (oder ein per
# Prompt-Injection eingeschmuggelter Satz) waehlen, mit WESSEN Token es
# arbeitet – und in Confluence unter fremdem Namen schreiben.
current_confluence_user: contextvars.ContextVar = contextvars.ContextVar(
    "jarvis_confluence_user", default="")


def norm_user(name: str) -> str:
    """Kontoname ohne Domaenen-Praefix/UPN-Suffix, klein.

    Gleiche Semantik wie ``jira_accounts.norm_user`` und ``main._norm_login``:
    derselbe Mensch meldet sich mal als ``firma\\m.mustermann``, mal als
    ``m.mustermann@firma.local`` an – ohne Normalisierung haette er je Tippform einen
    eigenen Zugang und wuerde seinen eigenen nicht wiederfinden."""
    s = (name or "").strip()
    if not s or ":" in s:          # Kanal-Kennungen (wa:/tg:/api:) unangetastet
        return s.lower()
    return s.split("@")[0].split("\\")[-1].strip().lower()


# ── Verschluesselung ────────────────────────────────────────────────────────

def _fernet():
    """Fernet-Instanz mit dem lokalen Schluessel; legt ihn beim ersten Mal an.

    EIGENE Schluesseldatei, nicht die des Jira-Moduls: ein gemeinsamer
    Schluessel verbaende zwei Bereiche, die nichts miteinander zu tun haben –
    beim Zuruecksichern eines einzelnen Bereichs waere danach der jeweils
    andere unlesbar."""
    try:
        from cryptography.fernet import Fernet  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        raise ConfluenceKontoFehler(
            "Das Paket 'cryptography' fehlt – Token koennen nicht "
            "verschluesselt gespeichert werden. Ein Klartext-Rueckfall ist "
            "ausdruecklich nicht vorgesehen.", "fehler") from e
    try:
        # BSI M5: die Schluesseldatei ist mit dem Hauptschluessel ausserhalb
        # von data/ verpackt (backend/geheimnis_tresor.py) – data/ allein
        # oeffnet das Chiffrat nicht mehr. Ein Altbestand wird dort verpackt,
        # ein neuer Schluessel dort angelegt (mit Modus 0600 vor dem Schreiben).
        from backend import geheimnis_tresor as _tresor  # noqa: PLC0415
        return Fernet(_tresor.modul_schluessel(SCHLUESSEL_DATEI, SCHLUESSEL_MODUS))
    except ConfluenceKontoFehler:
        raise
    except Exception as e:  # noqa: BLE001
        raise ConfluenceKontoFehler("Schluesseldatei nicht nutzbar (%s): %s"
                                    % (SCHLUESSEL_DATEI, e), "fehler") from e


def verschluesseln(klartext: str) -> str:
    if not klartext:
        return ""
    return _fernet().encrypt(klartext.encode("utf-8")).decode("ascii")


# Bereich dieses Kontenmoduls bei backend.dlp: abgemeldet wird nur innerhalb
# davon – ein neuer Zugang hier laesst die Werte der anderen Bereiche stehen
# (Review 2026-12-20, Befund 5; Waechter test_dlp.py [B5]).
_DLP_BEREICH = "confluence"


def _dlp_bekannt(klar: str, eigentuemer: str | None = None) -> None:
    """Klartext bei backend.dlp anmelden (nur im Speicher); ein Fehler dort
    darf das Entschluesseln nicht verhindern. ``eigentuemer``: das Konto, dem
    der Zugang gehoert – geschwaerzt wird dann nur fuer IHN (Befund Q10: sonst
    Kennwort-Orakel fuer alle anderen Benutzer). Jeder Aufruf von
    ``entschluesseln`` in diesem Modul nennt ihn (Waechter test_dlp.py [Q10])."""
    try:
        from backend import dlp
        dlp.bekannt(klar, eigentuemer, bereich=_DLP_BEREICH)
    except Exception:  # noqa: BLE001
        pass


def _dlp_vergessen(eigentuemer: str | None = None) -> None:
    """Zugang geaendert oder geloescht: die angemeldeten Werte dieses Kontos
    abmelden (``None`` = die aller Konten) – nur die dieses Bereichs. Ein Fehler
    dort darf das Speichern nicht verhindern."""
    try:
        from backend import dlp
        if eigentuemer is None:
            dlp.vergessen_alle_eigentuemer(bereich=_DLP_BEREICH)
        else:
            dlp.vergessen(eigentuemer, bereich=_DLP_BEREICH)
    except Exception:  # noqa: BLE001
        pass


def entschluesseln(gespeichert: str, eigentuemer: str | None = None) -> str:
    """Token zurueckholen. Bei ungueltigem Wert: sprechender Fehler.

    Haeufigster Fall ist eine verlorene/ersetzte Schluesseldatei (Restore ohne
    ``.confluencekey``). "InvalidToken" sagt niemandem etwas – die Meldung nennt
    deshalb die Abhilfe."""
    if not gespeichert:
        return ""
    try:
        klar = _fernet().decrypt(gespeichert.encode("ascii")).decode("utf-8")
        _dlp_bekannt(klar, eigentuemer)  # DLP: hinterlegtes Kennwort nie anzeigen/hinausgeben
        return klar
    except ConfluenceKontoFehler:
        raise
    except Exception as e:  # noqa: BLE001
        raise ConfluenceKontoFehler(
            "Der gespeicherte Confluence-Token laesst sich nicht "
            "entschluesseln – vermutlich wurde die Schluesseldatei "
            "data/.confluencekey ersetzt oder sie fehlt. Bitte den Token unter "
            "'Mein Confluence-Zugang' neu hinterlegen. (%s)"
            % type(e).__name__, "fehler") from e


# ── Ablage ──────────────────────────────────────────────────────────────────

class KontenUnlesbar(Exception):
    """Die Kontendatei existiert, ist aber nicht lesbar."""


# Code-Review 2026-10-07: Lesen-Aendern-Schreiben lief ohne Sperre und mit
# fester .tmp-Datei. `testen` laeuft im Thread (merke_ergebnis), `speichern`
# im Event-Loop – speicherte ein anderer Benutzer gleichzeitig, ging einer der
# beiden Stande verloren, oder os.replace fand die .tmp nicht mehr (500).
_SPERRE = threading.RLock()


def _laden_streng() -> dict:
    """Wie ``_laden``, aber eine vorhandene, unlesbare Datei WIRFT. Fuer jeden
    Weg, der danach schreibt: sonst ersetzte das Speichern EINES Zugangs die
    beschaedigte Datei durch eine mit nur diesem einen – alle anderen Tokens
    waeren weg (der Kommentar in ``_laden`` versprach das Gegenteil)."""
    if not KONTEN_DATEI.exists():
        return {}
    try:
        d = json.loads(KONTEN_DATEI.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise KontenUnlesbar(str(e)[:200]) from e
    if not isinstance(d, dict):
        raise KontenUnlesbar("kein Objekt")
    return d


def _laden() -> dict:
    try:
        if not KONTEN_DATEI.exists():
            return {}
        d = json.loads(KONTEN_DATEI.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception as e:  # noqa: BLE001
        # Eine beschaedigte Datei darf den Dienst nicht kippen; sie wird aber
        # AUCH NICHT ueberschrieben (Datenverlust ohne Not) – der Aufrufer sieht
        # "kein Zugang" und faellt auf den Sammelzugang zurueck.
        print("[Confluence] Kontendatei nicht lesbar: %s" % e, flush=True)
        return {}


def _speichern(alle: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Eigener Name je Schreiber – eine feste .tmp teilen sich sonst zwei
    # gleichzeitige Laeufe (der zweite findet sie beim replace nicht mehr).
    tmp = KONTEN_DATEI.with_name("%s.%d.%d.tmp" % (KONTEN_DATEI.name, os.getpid(),
                                                    threading.get_ident()))
    tmp.write_text(json.dumps(alle, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, DATEI_MODUS)
    except Exception:  # noqa: BLE001
        pass
    os.replace(tmp, KONTEN_DATEI)   # atomar: kein halber Zustand bei Absturz
    try:
        os.chmod(KONTEN_DATEI, DATEI_MODUS)
    except Exception:  # noqa: BLE001
        pass


# ── Felder ──────────────────────────────────────────────────────────────────
# Nur diese Felder darf ein Benutzer an seinem Zugang setzen. Ohne Whitelist
# nimmt ein POST beliebige Felder – dieselbe Luecke, die ``scheduler.update_job``
# bis 2026-07-28 hatte (dort liess sich ``owner_privileged`` setzen).
#
# NICHT enthalten und das ist Absicht:
#   base_url  – die Adresse kommt IMMER aus der Skill-Config (Modul-Docstring)
#   user      – der PAT geht als Bearer und ist nicht benutzergebunden
#               (confluence_client._headers); ein Benutzerfeld waere ein Feld,
#               das nichts tut, und damit eine Fussangel bei der naechsten
#               Durchsicht
GEHEIMFELDER = ("api_token",)
AENDERBAR = ("aktiv",) + GEHEIMFELDER

# ── Persoenliche Zugaenge erlauben? (Betreiber 2026-11-15) ──────────────────
# Schalter in Einstellungen → Confluence, Container "Verbindung" – dieselbe
# Bauart wie bei Jira (``jira_accounts.PERSOENLICH_SCHALTER``). AUS heisst: kein
# persoenlicher Token liegt mehr auf dem Server (beim Abschalten loescht
# ``main.update_skill_config`` sie alle ueber ``alle_entfernen``), neue werden
# abgelehnt, und jeder Lauf benutzt den gemeinsamen Zugang.
# Vorgabe (Feld fehlt) = erlaubt: so aendert das Einspielen nichts am Betrieb.
PERSOENLICH_SCHALTER = "persoenliche_zugaenge"
ABGESCHALTET_TEXT = ("Persoenliche Confluence-Zugaenge sind abgeschaltet – es gilt "
                     "der gemeinsame Zugang.")


def persoenlich_erlaubt(cfg: dict | None = None) -> bool:
    if cfg is None:
        try:
            cfg = get_confluence_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    return cfg.get(PERSOENLICH_SCHALTER) is not False


def alle_entfernen() -> int:
    """Loescht ALLE persoenlichen Zugaenge (samt Token). Rueckgabe: Anzahl.

    Auch eine UNLESBARE Kontendatei wird geleert: sie enthaelt verschluesselte
    Token, und der Auftrag lautet "keine persoenlichen Zugaenge mehr auf dem
    Server". Anders als beim Speichern eines einzelnen Zugangs geht dabei
    nichts verloren, was erhalten bleiben sollte."""
    with _SPERRE:
        try:
            alle = _laden_streng()
        except KontenUnlesbar as e:
            print("[Confluence] Kontendatei unlesbar (%s) – wird geleert" % e, flush=True)
            _speichern({})
            _dlp_vergessen()  # DLP: alte Werte abmelden (Befund Q10)
            return 0
        n = len(alle)
        if n:
            _speichern({})
            _dlp_vergessen()  # DLP: alte Werte abmelden (Befund Q10)
    return n


# ── Anmeldung fuer die Sitzung (Betreiber 2026-11-15) ───────────────────────
# Bauart und Begruendung wie ``jira_accounts`` (dortiger Abschnitt): ist
# "Persoenliche Zugaenge erlauben" AUS, liegt kein Token auf der Platte; der
# Benutzer meldet sich fuer die Sitzung an (bei der Anmeldung an Jarvis oder im
# Bereich Confluence), der Token liegt nur im Arbeitsspeicher. Ohne Anmeldung
# gilt der gemeinsame Zugang.
_SITZUNG = SitzungsSpeicher()
NICHT_ANGEMELDET_TEXT = ("Du bist bei Confluence nicht persoenlich angemeldet – "
                         "es gilt der gemeinsame Zugang.")


def sitzungs_modus(cfg: dict | None = None) -> bool:
    """Wird fuer die Sitzung angemeldet (statt einen Token zu speichern)?"""
    return not persoenlich_erlaubt(cfg)


def sitzung_beenden(user: str) -> bool:
    """Abmelden: den nur im Arbeitsspeicher gehaltenen Token verwerfen."""
    un = norm_user(user)
    weg = _SITZUNG.beenden(un)
    if weg:
        print("[Confluence] Sitzung beendet: '%s' – es gilt wieder der gemeinsame "
              "Zugang" % un, flush=True)
    return weg


def _token_pruefen(basis: str, tok: str) -> tuple[str, str]:
    """(anzeigename, konto) – oder ConfluenceKontoFehler.

    Dieselbe zweistufige Pruefung wie ``testen``: ``/user/current`` kennt nicht
    jede Fassung; NUR bei 404 dort gilt eine Lebendpruefung (``spaces``)."""
    c = ConfluenceClient({"base_url": basis, "api_token": tok})
    try:
        ich = c.current_user() or {}
        return (str(ich.get("displayName") or "").strip(),
                str(ich.get("username") or ich.get("userKey") or "").strip())
    except ConfluenceError as e:
        if getattr(e, "status", 0) != 404:
            raise ConfluenceKontoFehler("Confluence lehnt den Token ab: %s" % e) from None
    except Exception as e:  # noqa: BLE001
        raise ConfluenceKontoFehler("Confluence ist nicht erreichbar: %s" % e) from None
    try:
        c.spaces(1)
    except ConfluenceError as e2:
        raise ConfluenceKontoFehler("Confluence lehnt den Token ab: %s" % e2) from None
    except Exception as e2:  # noqa: BLE001
        raise ConfluenceKontoFehler("Confluence ist nicht erreichbar: %s" % e2) from None
    return "", ""


def sitzung_anmelden(user: str, token: str) -> dict:
    """Fuer die Sitzung anmelden; der Token wird VOR dem Merken geprueft.
    Rueckgabe = ``zugang_info``.

    JEDER Ausgang schreibt eine Journal-Zeile (ohne Token): Erfolg mit dem
    Confluence-Konto, Fehlschlag mit Grund. Anlass ECHT 2026-11-16 – ein
    Benutzer gab beim Login einen PAT ein, und spaeter liess sich nicht mehr
    feststellen, ob die Anmeldung gelungen war: der Token liegt nur im
    Arbeitsspeicher, und weder Erfolg noch Fehlschlag standen irgendwo."""
    un = norm_user(user)
    try:
        info = _sitzung_anmelden(user, token)
    except Exception as e:  # noqa: BLE001 – protokollieren und unveraendert weiterreichen
        print("[Confluence] Sitzungsanmeldung FEHLGESCHLAGEN fuer '%s': %s" % (
            un or "?", str(e)[:300] or type(e).__name__), flush=True)
        raise
    s = _SITZUNG.info(un)
    print("[Confluence] Sitzungsanmeldung erfolgreich: '%s' als Confluence-Konto %s" % (
        un, s.get("sitzung_konto") or s.get("sitzung_anzeigename") or "(unbekannt)"),
        flush=True)
    return info


def _sitzung_anmelden(user: str, token: str) -> dict:
    """Die eigentliche Anmeldung – nur ueber ``sitzung_anmelden`` rufen."""
    un = norm_user(user)
    if not un or ":" in un:
        raise ConfluenceKontoFehler(
            "Fuer diese Kennung ist keine Confluence-Anmeldung moeglich.")
    if persoenlich_erlaubt():
        raise ConfluenceKontoFehler(
            "Persoenliche Zugaenge sind erlaubt – hinterlege deinen Token unter "
            "„Mein Confluence-Zugang\".")
    tok = str(token or "").strip()
    if not tok:
        raise ConfluenceKontoFehler("Bitte den persoenlichen Token (PAT) eingeben.")
    basis = basis_url()
    if not basis:
        raise ConfluenceKontoFehler(
            "Es ist keine Confluence-Adresse hinterlegt – ein Administrator "
            "muss sie in der Confluence-Skill-Konfiguration eintragen.")
    name, konto = _token_pruefen(basis, tok)
    _SITZUNG.setzen(un, tok, anzeigename=name, konto=konto)
    return zugang_info(user)


def _leer(un: str) -> dict:
    return {"benutzer_norm": un, "aktiv": True,
            "angelegt": int(time.time()), "geaendert": 0,
            "letzter_erfolg": 0, "letzter_fehler": "",
            "anzeigename": "", "konto": ""}


def _vollstaendig(k: dict) -> bool:
    """Reicht der gespeicherte Zugang, um ueberhaupt zu verbinden?

    Nur der Token – die Adresse steuert der Administrator bei. Bewusst OHNE
    Entschluesselung: die Frage "gibt es einen Zugang" wird auf jeder Seite
    gestellt und darf keinen Schluesselzugriff kosten."""
    return bool((k.get("api_token_enc") or "").strip())


def hat_zugang(user: str) -> bool:
    """Hat dieser Benutzer einen (vollstaendigen) eigenen Zugang hinterlegt?"""
    k = _laden().get(norm_user(user))
    return bool(k and _vollstaendig(k))


def basis_url() -> str:
    """Adresse des Confluence-Servers – IMMER aus der Skill-Config."""
    try:
        return (get_confluence_config().get("base_url") or "").strip().rstrip("/")
    except Exception:  # noqa: BLE001
        return ""


# ── Lesen fuer die Oberflaeche ──────────────────────────────────────────────

def klartext(user: str, feld: str) -> tuple[str, str]:
    """Den gespeicherten Token dieses Benutzers im Klartext. (wert, fehler)

    Anweisung und Begruendung: siehe ``secret_reveal``. ``zugang_info`` gibt
    weiterhin nichts heraus.
    """
    f = (feld or "").strip() or GEHEIMFELDER[0]
    if f not in GEHEIMFELDER:
        return "", f"Das Feld '{f}' ist kein Geheimfeld dieses Zugangs."
    k = _laden().get(norm_user(user)) or {}
    roh = str(k.get(f + "_enc") or "").strip()
    if not roh:
        return "", "In diesem Feld ist nichts gespeichert."
    try:
        return entschluesseln(roh, norm_user(user)), ""
    except Exception as e:  # noqa: BLE001
        return "", f"Entschluesselung fehlgeschlagen: {e}"


def zugang_info(user: str) -> dict:
    """Fuer die Oberflaeche – OHNE Token, auch nicht maskiert.

    ``token_gesetzt`` ist die einzige Aussage darueber. Eine maskierte Form
    ("****") wuerde die Laenge verraten, und ein leeres Feld heisst in der
    Oberflaeche "unveraendert" – dafuer braucht es nur ein Ja/Nein."""
    un = norm_user(user)
    k = _laden().get(un) or _leer(un)
    basis = basis_url()
    return {
        "vorhanden": bool(_vollstaendig(k)),
        "aktiv": bool(k.get("aktiv", True)),
        "token_gesetzt": bool((k.get("api_token_enc") or "").strip()),
        "letzter_erfolg": int(k.get("letzter_erfolg", 0) or 0),
        "letzter_fehler": k.get("letzter_fehler", ""),
        # Wer der Token in Confluence IST – aus /user/current beim
        # Verbindungstest. Ohne das ist ein Token eine Zeichenkette ohne
        # Aussage, und ein versehentlich fremder faellt nie auf.
        "anzeigename": k.get("anzeigename", ""),
        "konto": k.get("konto", ""),
        # Die Adresse gehoert dem Administrator und wird nur ANGEZEIGT: der
        # Benutzer muss wissen, gegen welchen Server sein Token gilt.
        "basis_url": basis,
        "server_konfiguriert": bool(basis),
        # Hat der Administrator ueberhaupt einen Sammelzugang? Wenn nicht, ist
        # ein eigener Token der EINZIGE Weg – dann darf die Oberflaeche ihn
        # nicht als "optional" beschreiben.
        "sammel_vorhanden": bool(sammel_client().configured),
        # Abgeschaltet blendet die Oberflaeche "Mein Confluence-Zugang" aus.
        "persoenlich_erlaubt": persoenlich_erlaubt(),
        # Anmeldung fuer die Sitzung (nur wenn persoenliche Zugaenge AUS sind).
        "sitzungs_modus": sitzungs_modus(),
        **_SITZUNG.info(un),
    }


def sammel_client(cfg: dict | None = None) -> ConfluenceClient:
    """Der Zugang des Administrators (Skill-Config) – der Rueckfall.

    ``cfg``: ungespeicherte Formularwerte der Administrator-Maske fuer
    "Verbindung testen" (``main._skill_formular_konfig``); ``None`` = die
    gespeicherte Skill-Config."""
    return ConfluenceClient(cfg)


QUELLE_DIENST = "dienst"


def dienst_client(feld: str) -> ConfluenceClient:
    """Client eines Serverdienstes mit EIGENEM Token (``backend/dienst_zugang``).

    ``feld`` ist das Geheimfeld der Skill-Config, in dem der Dienst-Token
    liegt (z. B. ``einbindung_api_token``). Ist es leer, gilt der gemeinsame
    Zugang. Die Adresse kommt wie immer aus der Skill-Config. ``zugang``
    nennt, welcher Token gilt."""
    cfg = get_confluence_config() or {}
    roh = cfg.get(feld)
    eigen = roh.strip() if isinstance(roh, str) else ""
    if eigen:
        c = ConfluenceClient({"base_url": basis_url(), "api_token": eigen})
        quelle = QUELLE_DIENST
    else:
        c = sammel_client()
        quelle = QUELLE_SAMMEL
    try:
        c.zugang = {"quelle": quelle, "hinweis": "", "benutzer": ""}
    except Exception:  # noqa: BLE001 – eine Attrappe ohne Attribute darf nicht scheitern
        pass
    return c


# ── Schreiben ───────────────────────────────────────────────────────────────

def speichern(user: str, felder: dict) -> dict:
    """Zugang des Benutzers anlegen/aendern. Rueckgabe = ``zugang_info``.

    **Leeres Token-Feld heisst UNVERAENDERT**, nicht "loeschen". Sonst
    ueberschriebe jedes Speichern der uebrigen Felder (der Haken "verwenden")
    den Token mit einem Leerstring – derselbe Fehler, der beim Dienstkonto der
    Lizenz-Ausgabestelle und beim Postfach behoben wurde. Zum Entfernen gibt es
    ``loeschen()``.

    Die Feldliste ``AENDERBAR`` ist die EINZIGE Instanz: der Endpunkt filtert
    ausdruecklich NICHT vor. Zwei Schichten mit unterschiedlicher Meinung sind
    das Muster, das in diesem Projekt schon mehrfach Stunden gekostet hat – ein
    stillschweigend verworfenes Feld meldet "gespeichert", obwohl es das nicht
    ist."""
    un = norm_user(user)
    if not un:
        raise ConfluenceKontoFehler(
            "Kein Benutzer – Zugang kann nicht zugeordnet werden.")
    if ":" in un:
        # wa:/tg:/api: – Kanal-Kennungen sind keine Personen mit
        # Confluence-Benutzer.
        raise ConfluenceKontoFehler(
            "Fuer diese Kennung kann kein Confluence-Zugang hinterlegt werden.")
    if not persoenlich_erlaubt():
        raise ConfluenceKontoFehler(ABGESCHALTET_TEXT)

    unbekannt = [f for f in (felder or {}) if f not in AENDERBAR]
    if unbekannt:
        raise ConfluenceKontoFehler(
            "Unbekannte oder nicht selbst setzbare Felder: %s. Die Serveradresse "
            "pflegt der Administrator in der Confluence-Skill-Konfiguration – "
            "dein Token gilt immer fuer genau diesen Server."
            % ", ".join(sorted(unbekannt)))
    with _SPERRE:
        _speichern_unter_sperre(un, felder)
    return zugang_info(user)


def _speichern_unter_sperre(un: str, felder: dict) -> None:
    try:
        alle = _laden_streng()
    except KontenUnlesbar as e:
        raise ConfluenceKontoFehler(
            "Die gespeicherten Confluence-Zugaenge sind nicht lesbar (%s) – "
            "es wird nichts ueberschrieben. Bitte den Administrator informieren." % e,
            "fehler") from e
    k = alle.get(un) or _leer(un)
    k["benutzer_norm"] = un

    if "aktiv" in felder:
        k["aktiv"] = bool(felder.get("aktiv"))

    for f in GEHEIMFELDER:
        if f in felder:
            wert = str(felder.get(f) or "")
            if wert.strip():
                k[f + "_enc"] = verschluesseln(wert)
                # NEUER Token = neuer Anlauf: der alte Fehler gehoert nicht
                # mehr dazu und stuende sonst weiter in der Oberflaeche.
                k["letzter_fehler"] = ""
                k["anzeigename"] = ""
                k["konto"] = ""

    k["geaendert"] = int(time.time())
    alle[un] = k
    _speichern(alle)
    _dlp_vergessen(un)  # DLP: alte Werte abmelden (Befund Q10)


def loeschen(user: str) -> bool:
    un = norm_user(user)
    with _SPERRE:
        try:
            alle = _laden_streng()
        except KontenUnlesbar as e:
            raise ConfluenceKontoFehler(
                "Die gespeicherten Confluence-Zugaenge sind nicht lesbar (%s) – "
                "es wird nichts geloescht." % e, "fehler") from e
        if un not in alle:
            return False
        del alle[un]
        _speichern(alle)
        _dlp_vergessen(norm_user(user))  # DLP: alte Werte abmelden (Befund Q10)
    return True


def merke_ergebnis(user: str, ok: bool, fehler: str = "",
                   anzeigename: str = "", konto: str = "") -> None:
    """Letzten Zustand am Zugang vermerken (fuer die Oberflaeche)."""
    un = norm_user(user)
    with _SPERRE:
        _merke_unter_sperre(un, ok, fehler, anzeigename, konto)


def _merke_unter_sperre(un, ok, fehler, anzeigename, konto) -> None:
    try:
        alle = _laden_streng()
    except KontenUnlesbar as e:
        print("[Confluence] Zugangs-Zustand nicht gespeichert (Datei unlesbar): %s" % e,
              flush=True)
        return
    k = alle.get(un)
    if not k:
        return
    if ok:
        k["letzter_erfolg"] = int(time.time())
        k["letzter_fehler"] = ""
        if anzeigename:
            k["anzeigename"] = anzeigename[:120]
        if konto:
            k["konto"] = konto[:120]
    else:
        k["letzter_fehler"] = (fehler or "")[:500]
    alle[un] = k
    try:
        _speichern(alle)
    except Exception as e:  # noqa: BLE001
        print("[Confluence] Zugangs-Zustand nicht gespeichert: %s" % e, flush=True)


def melde_fehler(user: str, fehler: Exception) -> None:
    """Bequemer Weg fuer Aufrufer: vermerkt einen Fehlschlag am eigenen Zugang.

    Nur wirksam, wenn der Lauf ueberhaupt den persoenlichen Zugang benutzt hat –
    sonst wuerde ein Fehler des Sammelzugangs dem Benutzer angerechnet."""
    try:
        if not hat_zugang(user):
            return
        merke_ergebnis(user, False, str(fehler or ""))
    except Exception:  # noqa: BLE001
        pass


def alle_benutzer() -> list[str]:
    """Normalisierte Namen aller Benutzer mit eigenem Zugang (Admin-Sicht)."""
    return sorted(_laden().keys())


# ── Aufloesung: welcher Zugang gilt fuer diesen Lauf? ───────────────────────

# Warum ein eigenes Ergebnis-dict und nicht nur ein Client: der Aufrufer MUSS
# sagen koennen, WELCHER Zugang benutzt wurde. Ein stiller Wechsel auf den
# Sammelzugang liesse den Benutzer Seiten sehen, die mit FREMDEN (in der Regel
# weiteren) Berechtigungen geholt wurden – ohne dass er es merkt. Genau die
# Fehlerklasse "eine Anzeige behauptet einen Zustand, den sie nicht kennt".
QUELLE_PERSOENLICH = "persoenlich"
QUELLE_SAMMEL = "sammel"


def aufloesen(user: str | None = None) -> dict:
    """Welcher Confluence-Zugang gilt? Rueckgabe:
    ``{client, quelle, hinweis, benutzer}``.

    ``user=None`` nimmt den ContextVar (also den Actor des laufenden Auftrags).
    Faellt IMMER auf den Sammelzugang zurueck, wenn der persoenliche nicht
    nutzbar ist – mit einem Hinweis, der den Grund nennt (gleiche Vorgabe wie
    bei SAP und Jira: Rueckfall mit Hinweis statt Absage)."""
    if user is None:
        try:
            user = current_confluence_user.get() or ""
        except Exception:  # noqa: BLE001
            user = ""
    un = norm_user(user or "")
    basis = basis_url()
    hinweis = ""
    if not persoenlich_erlaubt():
        # Ein Rest in der Datei (sollte es nach dem Abschalten nicht geben)
        # darf trotzdem nicht greifen – der Schalter entscheidet, nicht die Datei.
        # Es gilt nur eine Anmeldung fuer die Sitzung (Token im Arbeitsspeicher).
        person = bool(un) and ":" not in un
        tok = _SITZUNG.token(un) if person else ""
        if tok and basis:
            c = ConfluenceClient({"base_url": basis, "api_token": tok})
            if c.configured:
                return {"client": c, "quelle": QUELLE_PERSOENLICH,
                        "hinweis": "", "benutzer": un}
        return {"client": sammel_client(), "quelle": QUELLE_SAMMEL,
                "hinweis": NICHT_ANGEMELDET_TEXT if person else "", "benutzer": un}
    if un and ":" not in un:
        try:
            k = _laden().get(un)
        except Exception:  # noqa: BLE001
            k = None
        if k and _vollstaendig(k):
            if not bool(k.get("aktiv", True)):
                hinweis = ("Dein persoenlicher Confluence-Zugang steht auf "
                           "inaktiv – es gilt der gemeinsame Zugang.")
            elif not basis:
                # Ohne Adresse nuetzt der beste Token nichts. Der Hinweis nennt
                # den Ort, an dem sie fehlt – sonst sucht der Benutzer den
                # Fehler bei seinem Token.
                hinweis = ("Es ist keine Confluence-Adresse hinterlegt – ein "
                           "Administrator muss sie in der Confluence-Skill-"
                           "Konfiguration eintragen. Dein eigener Token kann "
                           "ohne sie nicht verwendet werden.")
            else:
                try:
                    token = entschluesseln(k.get("api_token_enc", ""), un)
                except ConfluenceKontoFehler as e:
                    hinweis = "%s Es gilt vorerst der gemeinsame Zugang." % e
                else:
                    c = ConfluenceClient({"base_url": basis, "api_token": token})
                    if c.configured:
                        return {"client": c, "quelle": QUELLE_PERSOENLICH,
                                "hinweis": "", "benutzer": un}
                    hinweis = ("Dein persoenlicher Confluence-Zugang ist "
                               "unvollstaendig – es gilt der gemeinsame Zugang.")
    return {"client": sammel_client(), "quelle": QUELLE_SAMMEL,
            "hinweis": hinweis, "benutzer": un}


def client_fuer_lauf(user: str | None = None) -> ConfluenceClient:
    """Der Client des geltenden Zugangs. Er traegt zusaetzlich ``zugang``
    (``quelle``, ``hinweis``, ``benutzer``), damit die Werkzeuge sagen koennen,
    MIT WELCHEM Zugang ein Ergebnis entstand – vorher wurde der Hinweis hier
    verworfen, und "kein Zugriff" war nicht von "gemeinsamer Zugang darf es
    nicht" zu unterscheiden (ECHT 2026-11-16). Der Client ist je Aufruf ein
    FRISCHES Objekt (``aufloesen`` baut ihn neu), das Attribut wird also nie
    zwischen zwei Benutzern geteilt."""
    z = aufloesen(user)
    c = z["client"]
    try:
        c.zugang = {"quelle": z.get("quelle") or "", "hinweis": z.get("hinweis") or "",
                    "benutzer": z.get("benutzer") or ""}
    except Exception:  # noqa: BLE001 – eine Attrappe ohne Attribute darf nicht scheitern
        pass
    return c


def quelle_text(quelle: str, lang: str = "de") -> str:
    """Kurzbezeichnung fuer die Oberflaeche/den Ergebniskopf."""
    if lang.startswith("en"):
        return ("your personal Confluence access" if quelle == QUELLE_PERSOENLICH
                else "the shared access")
    return ("dein persoenlicher Confluence-Zugang" if quelle == QUELLE_PERSOENLICH
            else "der gemeinsame Zugang")


def testen(user: str, api_token: str = "") -> dict:
    """Verbindungstest MIT dem eigenen Token – ``/rest/api/user/current``.

    ``api_token``: der GERADE im Formular stehende Token (Auftrag 2026-12-16),
    geht dem gespeicherten vor, wird nicht gespeichert und nicht am Zugang
    vermerkt. Leer = der gespeicherte.

    Er prueft ausdruecklich den PERSOENLICHEN Zugang, nicht den, der gerade
    gelten wuerde: sonst meldete der Knopf bei einem kaputten eigenen Token
    "ok" (weil der Sammelzugang antwortet) und der Benutzer haette keinen Weg,
    seinen Fehler zu finden – dieselbe Falle wie beim SAP- und beim
    Jira-Verbindungstest.

    ZWEISTUFIG, und das ist Absicht: ``/user/current`` gibt es nicht auf jeder
    Confluence-Fassung (Cloud antwortet dort anders, aeltere Server-Staende
    kennen den Pfad nicht). Ein 404 dort wuerde einen funktionierenden Token als
    kaputt melden – deshalb gilt in diesem EINEN Fall eine Lebendpruefung
    (``spaces``) als Erfolg, dann eben ohne Namen. Jeder ANDERE Fehler (401,
    403, Netz) ist ein echter Fehlschlag und wird als solcher gemeldet: ein
    Rueckfall auf jeden Fehler hin wuerde einen abgelehnten Token
    gruenfaerben."""
    if not persoenlich_erlaubt():
        raise ConfluenceKontoFehler(ABGESCHALTET_TEXT)
    un = norm_user(user)
    getippt = str(api_token or "").strip()
    k = _laden().get(un)
    if not getippt and not (k and _vollstaendig(k)):
        raise ConfluenceKontoFehler("Es ist kein eigener Token hinterlegt.")
    basis = basis_url()
    if not basis:
        raise ConfluenceKontoFehler(
            "Es ist keine Confluence-Adresse hinterlegt – ein Administrator "
            "muss sie in der Confluence-Skill-Konfiguration eintragen.")
    # Ein ungespeicherter Token sagt ueber den hinterlegten Zugang nichts.
    _merke = (lambda *_a, **_k: None) if getippt else merke_ergebnis
    c = ConfluenceClient({"base_url": basis,
                          "api_token": getippt or entschluesseln(k.get("api_token_enc", ""), un)})
    name = konto = ""
    try:
        ich = c.current_user() or {}
        name = str(ich.get("displayName") or "").strip()
        konto = str(ich.get("username") or ich.get("userKey") or "").strip()
    except ConfluenceError as e:
        if getattr(e, "status", 0) != 404:
            _merke(user, False, str(e))
            raise ConfluenceKontoFehler(
                "Confluence lehnt den Token ab: %s" % e) from None
        # 404 = diesen Pfad kennt der Server nicht. Der Token kann trotzdem
        # gelten – also ausdruecklich nachmessen, statt zu raten.
        try:
            c.spaces(1)
        except ConfluenceError as e2:
            _merke(user, False, str(e2))
            raise ConfluenceKontoFehler(
                "Confluence lehnt den Token ab: %s" % e2) from None
        except Exception as e2:  # noqa: BLE001
            _merke(user, False, str(e2))
            raise ConfluenceKontoFehler(
                "Confluence ist nicht erreichbar: %s" % e2) from None
    except Exception as e:  # noqa: BLE001
        _merke(user, False, str(e))
        raise ConfluenceKontoFehler(
            "Confluence ist nicht erreichbar: %s" % e) from None
    _merke(user, True, anzeigename=name, konto=konto)
    return {"anzeigename": name, "konto": konto, "info": zugang_info(user)}


__all__ = [
    "ConfluenceKontoFehler", "ConfluenceError", "current_confluence_user",
    "norm_user", "zugang_info", "speichern", "loeschen", "hat_zugang",
    "alle_benutzer", "merke_ergebnis", "melde_fehler", "testen", "basis_url",
    "sammel_client", "aufloesen", "client_fuer_lauf", "quelle_text", "klartext",
    "QUELLE_PERSOENLICH", "QUELLE_SAMMEL", "AENDERBAR", "GEHEIMFELDER",
    "persoenlich_erlaubt", "alle_entfernen", "PERSOENLICH_SCHALTER",
    "sitzungs_modus", "sitzung_anmelden", "sitzung_beenden",
]
