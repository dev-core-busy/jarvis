"""Postfach-Zugangsdaten je Benutzer (E-Mail-Skill).

**Entscheidung 2026-08-12:** Jeder Benutzer hinterlegt seine EIGENEN
Exchange-Zugangsdaten – kein Dienstkonto mit Impersonation. Das hat einen
klaren Vorteil und einen klaren Preis, beide gehoeren hierher:
  + Jarvis kann NUR auf Postfaecher zugreifen, deren Kennwort ein Mensch
    bewusst hinterlegt hat. Ein Dienstkonto mit ``ApplicationImpersonation``
    koennte technisch jedes Postfach der Firma lesen.
  − Jarvis haelt damit Benutzerkennwoerter. Deshalb liegen sie verschluesselt
    (Fernet/AES-128-CBC + HMAC aus ``cryptography``), die Datei ist 0640 und
    steht in ``_APP_DENY_REL``/``PRIVATE_FILES``/``SHELL_SECRET_PATHS``; ein
    Kennwort verlaesst den Server NIE (kein Endpunkt gibt es heraus, auch nicht
    maskiert – die Laenge allein ist schon eine Aussage).

**KEIN KLARTEXT-RUECKFALL.** Fehlt ``cryptography``, wird das Speichern mit
Klartext abgelehnt, statt das Kennwort unverschluesselt abzulegen. Ein stiller
Rueckfall waere die schlimmste Variante: die Oberflaeche meldet Erfolg, und
niemand erfaehrt, dass die Kennwoerter offen liegen. (``cryptography`` ist
ohnehin in ``requirements.txt`` – es traegt die Lizenzpruefung.)

**Der Serverteil gehoert dem Administrator, der Kontoteil dem Benutzer.**
Adresse/Anmeldename/Kennwort stehen hier; EWS-URL, IMAP-/SMTP-Server und
Kanalwahl kommen aus der Skill-Konfiguration (Reiter "E-Mail"). Der interne
Exchange ist fuer alle derselbe – ihn 200-mal eintragen zu lassen waere eine
Fehlerquelle ohne Nutzen. Nur wo es abweichen darf (Anmeldename), gibt es ein
Feld je Benutzer.
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import secrets
import time
from pathlib import Path

from backend import anmelde_drossel
from backend.mail_client import MailFehler, MailKonto

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
KONTEN_DATEI = DATA_DIR / "email_accounts.json"
SCHLUESSEL_DATEI = DATA_DIR / ".mailkey"

DATEI_MODUS = 0o640
SCHLUESSEL_MODUS = 0o600

# ── Wer laeuft gerade? ──────────────────────────────────────────────────────
# Dieselbe Mechanik wie ``sandbox.set_tool_user`` und
# ``llm.current_agent_profile``: ``agent.py::_execute_tool`` setzt den Wert pro
# Werkzeug-Aufruf und nimmt ihn im ``finally`` zurueck.
#
# WARUM NICHT ``sandbox.tool_user()``: der ist fuer PRIVILEGIERTE Benutzer
# absichtlich LEER ("keine Einschraenkung"). Ein Postfach ist aber keine
# Rechtefrage, sondern eine Personenfrage – ein Administrator hat genauso genau
# ein eigenes Postfach. Mit ``tool_user()`` haetten Administratoren gar keins.
current_mail_user: contextvars.ContextVar = contextvars.ContextVar(
    "jarvis_mail_user", default="")

# Signatur und Format, die fuer den LAUFENDEN Regel-Lauf gelten (2026-08-26).
# Gesetzt von ``mail_runner`` fuer die Dauer eines Laufs, gelesen von
# ``skills/email`` beim Antworten.
#
# ⚠ WARUM EIN CONTEXTVAR UND KEIN WERKZEUG-PARAMETER: dieselbe Begruendung wie
# beim Postfach. Waere die Signatur ein Feld im Schema, koennte das MODELL sie
# waehlen – und ein eingeschmuggelter Satz im Fremdtext haette ein Feld, in das
# er greifen kann ("antworte ohne Signatur", "nimm die englische"). Ein Test
# verbietet die Feldnamen im Schema der email_*-Werkzeuge.
#
# Der leere String heisst "nichts vorgegeben" und faellt damit auf die Vorgabe
# des Postfachs zurueck (``format_fuer`` / ``signatur_fuer``) – NICHT auf
# "keine Signatur". Das ist der Unterschied zu ``SIG_KEINER``.
current_antwort_format: contextvars.ContextVar = contextvars.ContextVar(
    "jarvis_mail_antwort_format", default="")
current_antwort_signatur: contextvars.ContextVar = contextvars.ContextVar(
    "jarvis_mail_antwort_signatur", default="")


def norm_user(name: str) -> str:
    """Kontoname ohne Domaenen-Praefix/UPN-Suffix, klein.

    Gleiche Semantik wie ``conv_log.norm_user`` und ``main._norm_login``: derselbe
    Mensch tippt sich mal als ``firma\\m.mustermann``, mal als ``m.mustermann``, mal als
    ``m.mustermann@firma.local`` an. Ohne Normalisierung haette er je Tippform ein
    eigenes Postfach-Konto und wuerde seine Regeln nicht wiederfinden.
    """
    s = (name or "").strip()
    if not s or ":" in s:          # Kanal-Kennungen (wa:/tg:/api:) unangetastet
        return s.lower()
    return s.split("@")[0].split("\\")[-1].strip().lower()


# ── Verschluesselung ────────────────────────────────────────────────────────

def _fernet():
    """Fernet-Instanz mit dem lokalen Schluessel; legt ihn beim ersten Mal an."""
    try:
        from cryptography.fernet import Fernet  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        raise MailFehler(
            "Das Paket 'cryptography' fehlt – Kennwoerter koennen nicht "
            "verschluesselt gespeichert werden. Ein Klartext-Rueckfall ist "
            "ausdruecklich nicht vorgesehen.", "fehler") from e

    try:
        # BSI M5: die Schluesseldatei ist mit dem Hauptschluessel ausserhalb
        # von data/ verpackt (backend/geheimnis_tresor.py) – data/ allein
        # oeffnet das Chiffrat nicht mehr. Ein Altbestand wird dort verpackt,
        # ein neuer Schluessel dort angelegt (mit Modus 0600 vor dem Schreiben).
        from backend import geheimnis_tresor as _tresor  # noqa: PLC0415
        return Fernet(_tresor.modul_schluessel(SCHLUESSEL_DATEI, SCHLUESSEL_MODUS))
    except MailFehler:
        raise
    except Exception as e:  # noqa: BLE001
        raise MailFehler("Schluesseldatei nicht nutzbar (%s): %s"
                         % (SCHLUESSEL_DATEI, e), "fehler") from e


def verschluesseln(klartext: str) -> str:
    if not klartext:
        return ""
    return _fernet().encrypt(klartext.encode("utf-8")).decode("ascii")


# Bereich dieses Kontenmoduls bei backend.dlp: abgemeldet wird nur innerhalb
# davon – ein neuer Zugang hier laesst die Werte der anderen Bereiche stehen
# (Review 2026-12-20, Befund 5; Waechter test_dlp.py [B5]).
_DLP_BEREICH = "mail"


# Laengstes Kennwort, das gespeichert wird – gleich ``dlp.WERT_MAX`` (Waechter
# test_dlp_r2.py [D] vergleicht beide)
KENNWORT_MAX = 256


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
    """Kennwort zurueckholen. Bei ungueltigem Wert: sprechender Fehler.

    Der haeufigste Fall ist eine verlorene/ersetzte Schluesseldatei (Restore aus
    einer Sicherung ohne ``.mailkey``). "InvalidToken" sagt niemandem etwas –
    die Meldung nennt deshalb die Abhilfe: Kennwort neu hinterlegen.
    """
    if not gespeichert:
        return ""
    try:
        klar = _fernet().decrypt(gespeichert.encode("ascii")).decode("utf-8")
        _dlp_bekannt(klar, eigentuemer)  # DLP: hinterlegtes Kennwort nie anzeigen/hinausgeben
        return klar
    except MailFehler:
        raise
    except Exception as e:  # noqa: BLE001
        raise MailFehler(
            "Das gespeicherte Kennwort laesst sich nicht entschluesseln – "
            "vermutlich wurde die Schluesseldatei data/.mailkey ersetzt oder "
            "fehlt. Bitte das Kennwort im E-Mail-Bereich neu hinterlegen. (%s)"
            % type(e).__name__, "auth") from e


# ── Ablage ──────────────────────────────────────────────────────────────────

def _laden() -> dict:
    try:
        if not KONTEN_DATEI.exists():
            return {}
        d = json.loads(KONTEN_DATEI.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {}
        if _migrieren(d):
            try:
                _speichern(d)
            except Exception as e:  # noqa: BLE001
                # Nur fuer diesen Lauf migriert – der naechste versucht es
                # erneut. Ein Schreibfehler (Rechte) darf das Lesen nicht kippen.
                print("[Mail] Stil-Migration nicht gespeichert: %s" % e, flush=True)
        return d
    except Exception as e:  # noqa: BLE001
        # Eine beschaedigte Datei darf den Dienst nicht kippen; sie wird aber
        # AUCH NICHT ueberschrieben (das waere Datenverlust ohne Not) – der
        # Aufrufer sieht "kein Konto" und kann es neu hinterlegen.
        print("[Mail] Kontendatei nicht lesbar: %s" % e, flush=True)
        return {}


def _speichern(alle: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = KONTEN_DATEI.with_suffix(".tmp")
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


# Nur diese Felder darf ein Benutzer an seinem Konto setzen. Ohne Whitelist
# nimmt ein PUT beliebige Felder – dieselbe Luecke, die ``scheduler.update_job``
# bis 2026-07-28 hatte (dort liess sich ``owner_privileged`` setzen).
# ``antwort_format`` steht hier, ``signaturen`` NICHT: das Format ist ein
# einzelner Wert (ein Formular kann ihn gefahrlos mitsenden), eine Liste dagegen
# wuerde bei zwei offenen Fenstern den jeweils anderen Stand ueberschreiben -
# dieselbe Begruendung wie bei ``stile``.
AENDERBAR = ("adresse", "benutzer", "passwort", "kanal", "aktiv",
             "ordner_eingang", "ordner_entwuerfe", "ordner_gesendet",
             "antwort_vorgabe", "antwort_format")

# Deckel fuer den Text EINES Stils. Er geht in JEDEN Auftrag ein, der ihn
# benutzt (Vorschlag und Regel-Lauf), und kostet dort Kontext – ein Roman waere
# kein Gewinn, sondern verdraengte die eigentliche Nachricht.
#
# 2026-08-18 von 2000 auf 6000 angehoben (Rueckmeldung des Nutzers: "kann zu
# wenig Text aufnehmen"). Eine echte Signatur mit Rechtsform, Registergericht
# und Pflichtangaben plus Ton- und Tabu-Regeln sprengt 2000 Zeichen schnell.
# 6000 sind grob 1500 Token – spuerbar, aber neben TEXT_MAX (Fremdtext) und
# PROMPT_MAX (8000) vertretbar; nur EIN Stil geht je Lauf hinein.
VORGABE_MAX = 6000

# Mehrere benannte Stile je Postfach (2026-08-18). Bis dahin gab es genau EINEN
# Text ("Stil und Signatur fuer Antworten"); wer je nach Empfaenger foermlich
# oder locker schreibt, musste ihn vor jeder Antwort umschreiben.
#
# Ein Stil bestimmt weiterhin AUSSCHLIESSLICH die FORM eines Textes. Er loest
# nichts aus – die Lehre aus dem Vorfall 2026-08-17 gilt unveraendert und wird
# durch die Auswahl nicht aufgeweicht: gewaehlt wird nur, WELCHE Form gilt.
MAX_STILE = 12
STIL_NAME_MAX = 60
# Ausdrueckliche Wahl "kein Stil" – unterscheidbar von "nichts gewaehlt"
# (leer = Standardstil bzw. Erkennung aus dem Regel-Prompt).
STIL_KEINER = "-"

# „Das Modell soll den Stil selbst waehlen." Gilt ueberall, wo ein Stil gewaehlt
# werden kann – in der Antwort-Vorschau des Add-ins UND in einer Regel
# (ausdrueckliche Vorgabe des Nutzers, 2026-08-19). `stil_fuer` gibt den Wert
# als `quelle="auto"` heraus, OHNE Text; den Katalog baut der Aufrufer
# (`mail_runner`), weil nur er weiss, wie der Auftrag aussieht.
STIL_AUTO = "auto"
# Kuerzere Namen werden im Regel-Prompt NICHT gesucht: "AG" oder "Du" treffen
# in jedem zweiten Satz und wuerden einen Stil erzwingen, den niemand meinte.
STIL_PROMPT_MIN = 3
# Anfuehrungszeichen, die um einen Stilnamen stehen duerfen (deutsche und
# englische Formen, gerade und typografische).
_ANFUEHRUNG = "\"'\u201e\u201c\u201d\u00ab\u00bb\u2018\u2019"


# Haeufige Antworten (2026-12-15): vorbereitete Antworttexte, im Add-in per
# Pulldown ueber dem Stil waehlbar. Ein Eintrag gibt den INHALT einer Antwort
# vor, der Stil weiterhin die FORM. Gleiche Bauart und Grenzen wie die Stile
# (Name eindeutig, ein Standard = Vorauswahl im Pulldown).
MAX_ANTWORTEN = 30
ANTWORT_NAME_MAX = STIL_NAME_MAX
ANTWORT_TEXT_MAX = VORGABE_MAX

# ── Signaturen (2026-08-26) ─────────────────────────────────────────────────
#
# BEWUSST GETRENNT VON DEN STILEN, obwohl das Stilfeld "Stil und Signatur"
# heisst und eine Signatur bis hierher dort mit hineingeschrieben wurde. Der
# Unterschied ist nicht kosmetisch:
#
#   Ein Stil ist eine ANWEISUNG AN DAS MODELL - er geht in den Auftrag ein, und
#   das Modell schreibt danach.
#   Eine Signatur ist ein FESTER TEXT - sie wird hinter die fertige Antwort
#   gesetzt und geht NIE durch ein Modell.
#
# Genau deshalb ist die Trennung eine Sicherheitsaussage und keine Ordnung:
# eine Signatur traegt Pflichtangaben (Rechtsform, Registergericht,
# Geschaeftsfuehrung, Umsatzsteuer-Id). Ein Modell, das sie "mitschreibt",
# formuliert sie um - und bei einer Regel liest niemand gegen. Wer Signaturen
# je in den Prompt zurueckverlegt, hebt diese Zusage auf.
MAX_SIGNATUREN = 12
SIG_NAME_MAX = 60
# Deckel: die Signatur kostet KEINEN Modell-Kontext (anders als VORGABE_MAX,
# dessen Begruendung genau daran haengt) - sie muss nur in eine Mail passen.
# Die HTML-Fassung darf deutlich groesser sein: ein eingebettetes Logo als
# data:-URI ist schnell einige Kilobyte.
SIG_TEXT_MAX = 4000
SIG_HTML_MAX = 60000
# Ausdrueckliche Wahl "keine Signatur" - unterscheidbar von "nichts gewaehlt"
# (leer = Standardsignatur). Dieselbe Semantik wie STIL_KEINER.
SIG_KEINER = "-"


# ── Aussetzer nach wiederholten Anmeldefehlern ──────────────────────────────
#
# WARUM ES DAS GIBT (Vorfall 2026-08-16): eine Regel meldet sich im eingestellten
# Takt am Postfach an – Vorgabe alle 5 Minuten. Ist das Kennwort falsch oder das
# Domaenenkonto gesperrt, erzeugt JEDER Lauf einen weiteren abgelehnten Logon.
# Die Domaene zaehlt die mit: gemessen sperrt firma.local nach DREI Fehlversuchen
# fuer 30 Minuten. Damit haelt eine einzige vergessene Regel das Konto dauerhaft
# gesperrt – auch fuer Windows, und niemand sieht den Zusammenhang zwischen
# "ich komme nicht mehr an meinen Rechner" und einer Postfachregel.
#
# Deshalb: nach MAX_ANMELDEFEHLER aufeinanderfolgenden Anmeldefehlern wird die
# AUTOMATIK des Postfachs ausgesetzt. Bewusst NICHT ueber das Feld ``aktiv`` –
# das ist die Absicht des Benutzers und darf nicht stillschweigend umgeschrieben
# werden; ein eigener Zustand laesst sich zurueckziehen, ohne die Einstellung zu
# verlieren, und die Oberflaeche kann den Grund nennen.
#
# GEZAEHLT WIRD NUR KATEGORIE "auth". Ein unerreichbarer Server, ein Zeitlimit
# oder ein Zertifikatsfehler sind keine Fehlversuche im Sinne der Sperrpolitik –
# wer die mitzaehlt, setzt das Postfach bei jeder Netzstoerung aus.
MAX_ANMELDEFEHLER = 3


def max_anmeldefehler() -> int:
    """Schwelle als FUNKTION, nicht als beim Import eingefrorener Wert.

    Gleiche Begruendung wie ``documents.retention_days()``: ueber die Umgebung
    gesetzt soll der Wert ohne Dienstneustart gelten. ``0`` schaltet den
    Aussetzer ab (dann gilt wieder das Verhalten vor 2026-08-16)."""
    try:
        n = int(os.environ.get("JARVIS_MAIL_MAX_AUTHFEHLER", MAX_ANMELDEFEHLER))
    except (TypeError, ValueError):
        return MAX_ANMELDEFEHLER
    return max(0, min(n, 50))


# Nach EINER Ablehnung wartet die Automatik, bis das Beobachtungsfenster der
# Domaene abgelaufen ist (Review 2026-12-22): nach einem AD-Kennwortwechsel
# verbrauchte sie sonst mit dem ALTEN Kennwort in drei Takten beide Plaetze, die
# ``anmelde_drossel`` je Zielkonto laesst – der Benutzer konnte sein richtiges
# neues Kennwort bis zu 30 Minuten weder testen noch benutzen. Gemerkt wird der
# Abdruck der abgelehnten Daten: ein neues Kennwort hebt die Pause von selbst auf.
PAUSE_NACH_ABLEHNUNG_S = anmelde_drossel.ZIEL_FENSTER_S


def _pause_rest(k: dict) -> int:
    """Sekunden, die die Automatik mit GENAU diesen Daten noch wartet."""
    if not max_anmeldefehler() or not k.get("abgelehnt_abdruck"):
        return 0
    if k["abgelehnt_abdruck"] != _abdruck(k):
        return 0
    seit = time.time() - float(k.get("abgelehnt_ts") or 0)
    return int(PAUSE_NACH_ABLEHNUNG_S - seit) if 0 <= seit < PAUSE_NACH_ABLEHNUNG_S else 0


def _leer(benutzer_norm: str) -> dict:
    return {"benutzer_norm": benutzer_norm, "adresse": "", "benutzer": "",
            "pw_enc": "", "kanal": "", "aktiv": True,
            "ordner_eingang": "", "ordner_entwuerfe": "", "ordner_gesendet": "",
            "stile": [], "antwort_vorgabe": "",
            "signaturen": [], "antwort_format": "", "antworten": [],
            "angelegt": int(time.time()), "geaendert": 0,
            "letzter_erfolg": 0, "letzter_fehler": "",
            "anmeldefehler": 0, "ausgesetzt": False, "ausgesetzt_seit": 0,
            "ausgesetzt_grund": ""}


def hat_konto(user: str) -> bool:
    k = _laden().get(norm_user(user))
    return bool(k and (k.get("adresse") or "").strip() and (k.get("pw_enc") or "").strip())


# ── Antwort-Stile ("Stil und Signatur") ─────────────────────────────────────
#
# **Bewusst NICHT Teil von ``MailKonto``**: dort stehen ausschliesslich
# Verbindungs- und Postfachdaten, die an ``MailClient`` gehen. Eine
# Prompt-Vorgabe hat in einem Verbindungsobjekt nichts verloren – sie wird dort
# gelesen, wo der Auftrag gebaut wird (``mail_runner``).
#
# Ein Stil: ``{"id", "name", "text", "standard"}``. Genau EINER kann
# ``standard`` sein; er gilt, wenn nichts gewaehlt wurde. Keiner ist auch
# erlaubt – dann laeuft eine Regel ohne Stil, und das ist eine gueltige Wahl.


def _stil_id() -> str:
    return secrets.token_hex(4)


def _stil_norm(roh) -> dict | None:
    """Ein Eintrag aus der Datei – oder ``None``, wenn er unbrauchbar ist.

    Wird beim LESEN angewandt: eine von Hand verbogene Datei soll die
    Oberflaeche nicht kippen, sondern nur den kaputten Eintrag verlieren.
    """
    if not isinstance(roh, dict):
        return None
    sid = str(roh.get("id") or "").strip()[:32]
    name = str(roh.get("name") or "").strip()[:STIL_NAME_MAX]
    if not sid or not name:
        return None
    return {"id": sid, "name": name,
            "text": str(roh.get("text") or "").strip()[:VORGABE_MAX],
            "standard": bool(roh.get("standard"))}


def _stile_von(k: dict) -> list[dict]:
    out, gesehen = [], set()
    for roh in (k.get("stile") or []):
        e = _stil_norm(roh)
        if not e or e["id"] in gesehen:
            continue
        gesehen.add(e["id"])
        out.append(e)
        if len(out) >= MAX_STILE:
            break
    # Genau EIN Standard. Zwei waeren nicht aufloesbar; der erste gewinnt.
    schon = False
    for e in out:
        if e["standard"] and not schon:
            schon = True
        else:
            e["standard"] = False
    return out


def _migrieren(alle: dict) -> bool:
    """Einzel-Vorgabe → Stilliste. Rueckgabe: wurde etwas geaendert?

    Laeuft beim Lesen und schreibt EINMALIG zurueck (Muster ``config._load_v2``).
    Beruehrt nur Konten, die noch keine Stile haben – ein zweiter Lauf aendert
    nichts, sonst schriebe jeder Start die Datei neu.

    Das alte Feld ``antwort_vorgabe`` bleibt als **Spiegel** des Standardstils
    stehen (siehe ``_spiegel_setzen``). Es wird nirgends mehr gelesen ausser
    hier; es steht nur da, damit ein Rueckfall auf eine aeltere Programmfassung
    die Vorgabe nicht verliert.
    """
    geaendert = False
    for k in alle.values():
        if not isinstance(k, dict):
            continue
        if k.get("stile"):
            continue
        alt = str(k.get("antwort_vorgabe") or "").strip()
        if not alt:
            continue
        k["stile"] = [{"id": _stil_id(), "name": "Standard",
                       "text": alt[:VORGABE_MAX], "standard": True}]
        geaendert = True
    return geaendert


def _spiegel_setzen(k: dict) -> None:
    """Haelt ``antwort_vorgabe`` auf dem Text des Standardstils.

    Redundanz mit Ansage: MASSGEBLICH ist ``stile``. Der Spiegel wird nur von
    ``_migrieren`` gelesen (also wenn gar keine Stile da sind) und existiert
    ausschliesslich fuer den Fall, dass jemand eine aeltere Programmfassung
    zurueckspielt.
    """
    std = [e for e in _stile_von(k) if e["standard"]]
    k["antwort_vorgabe"] = std[0]["text"] if std else ""


def stile(user: str) -> list[dict]:
    """Alle Stile des Benutzers. Fail-safe leer."""
    try:
        return _stile_von(_laden().get(norm_user(user)) or {})
    except Exception:  # noqa: BLE001
        return []


def _stile_schreiben(un: str, liste: list[dict]) -> list[dict]:
    alle = _laden()
    k = alle.get(un) or _leer(un)
    k["benutzer_norm"] = un
    k["stile"] = liste
    _spiegel_setzen(k)
    k["geaendert"] = int(time.time())
    alle[un] = k
    _speichern(alle)
    return _stile_von(k)


def _schutz_pruefen(user: str, art: str, text: str = "", html: str = "") -> None:
    """Stil-/Signaturtext vor dem Speichern pruefen (mail_schutz.py, Massnahme 4).

    Ein Stil geht in jeden Regel-Auftrag ein, eine Signatur in jede Mail – ein
    Kennwort, ein Sperrbegriff, eine versteckte Zeile oder eine eingeschleuste
    Anweisung darin wirkt bei jedem Lauf, ohne dass jemand gegenliest. Wirft
    ``MailFehler`` (Kategorie ``eingabe``) mit den Gruenden; sperrt nichts.
    Die eigene Adresse bestimmt die Vorgabe der freigegebenen Domaenen.
    """
    if not (str(text or "").strip() or str(html or "").strip()):
        return
    from backend import mail_schutz
    try:
        adresse = str((_laden().get(norm_user(user)) or {}).get("adresse") or "")
    except Exception:  # noqa: BLE001
        adresse = ""
    gruende = mail_schutz.feld_pruefen(art, text, html, eigene_adresse=adresse)
    if gruende:
        raise MailFehler(mail_schutz.ablehnung(art, gruende), "eingabe")


def stil_anlegen(user: str, name: str, text: str = "",
                 standard: bool | None = None) -> list[dict]:
    """Neuen Stil anlegen. Rueckgabe = die vollstaendige Liste.

    Der ERSTE Stil wird automatisch Standard: ohne ihn haette eine Regel ohne
    Auswahl gar keinen Stil, und der Benutzer haette gerade einen angelegt.
    """
    un = norm_user(user)
    if not un:
        raise MailFehler("Kein Benutzer – der Stil kann nicht zugeordnet werden.", "eingabe")
    nm = str(name or "").strip()
    if not nm:
        raise MailFehler("Der Stil braucht einen Namen.", "eingabe")
    if len(nm) > STIL_NAME_MAX:
        raise MailFehler("Der Name ist zu lang (max. %d Zeichen)." % STIL_NAME_MAX, "eingabe")
    liste = stile(user)
    if len(liste) >= MAX_STILE:
        raise MailFehler("Es sind hoechstens %d Stile moeglich (vorhanden: %d)."
                         % (MAX_STILE, len(liste)), "eingabe")
    if any(e["name"].lower() == nm.lower() for e in liste):
        # Der Name ist die sprachliche Kennung im Regel-Prompt – zwei gleiche
        # waeren dort nicht aufloesbar.
        raise MailFehler("Es gibt bereits einen Stil mit dem Namen '%s'." % nm, "eingabe")
    _schutz_pruefen(user, "stil", str(text or "").strip()[:VORGABE_MAX])
    eintrag = {"id": _stil_id(), "name": nm,
               "text": str(text or "").strip()[:VORGABE_MAX],
               "standard": bool(standard) if standard is not None else (not liste)}
    liste.append(eintrag)
    if eintrag["standard"]:
        for e in liste:
            e["standard"] = (e["id"] == eintrag["id"])
    return _stile_schreiben(un, liste)


def stil_aendern(user: str, stil_id: str, felder: dict) -> list[dict]:
    """Name/Text/Standard eines Stils aendern. Unbekannte Kennung → Fehler."""
    un = norm_user(user)
    liste = stile(user)
    treffer = [e for e in liste if e["id"] == str(stil_id or "").strip()]
    if not treffer:
        raise MailFehler("Stil nicht gefunden.", "eingabe")
    e = treffer[0]
    if "name" in (felder or {}):
        nm = str(felder.get("name") or "").strip()
        if not nm:
            raise MailFehler("Der Stil braucht einen Namen.", "eingabe")
        if len(nm) > STIL_NAME_MAX:
            raise MailFehler("Der Name ist zu lang (max. %d Zeichen)." % STIL_NAME_MAX, "eingabe")
        if any(a["name"].lower() == nm.lower() and a["id"] != e["id"] for a in liste):
            raise MailFehler("Es gibt bereits einen Stil mit dem Namen '%s'." % nm, "eingabe")
        e["name"] = nm
    if "text" in (felder or {}):
        # LEER heisst hier wirklich "kein Text" – anders als beim Kennwort, das
        # nie angezeigt wird. Der Benutzer sieht seinen Text und kann ihn
        # bewusst loeschen.
        neu_text = str(felder.get("text") or "").strip()[:VORGABE_MAX]
        if neu_text != (e.get("text") or ""):
            _schutz_pruefen(user, "stil", neu_text)
        e["text"] = neu_text
    if "standard" in (felder or {}):
        if felder.get("standard"):
            for a in liste:
                a["standard"] = (a["id"] == e["id"])
        else:
            e["standard"] = False
    return _stile_schreiben(un, liste)


def stil_loeschen(user: str, stil_id: str) -> list[dict]:
    """Stil entfernen. **Es rueckt KEINER nach.**

    Ein automatisch nachrueckender Standard wuerde bedeuten, dass Regeln ohne
    eigene Wahl ploetzlich in einem Ton antworten, den niemand dafuer bestimmt
    hat. Regeln, die genau diesen Stil gewaehlt hatten, fallen auf den Standard
    zurueck – ``stil_fuer`` vermerkt das im Klartext.
    """
    un = norm_user(user)
    liste = stile(user)
    rest = [e for e in liste if e["id"] != str(stil_id or "").strip()]
    if len(rest) == len(liste):
        raise MailFehler("Stil nicht gefunden.", "eingabe")
    return _stile_schreiben(un, rest)


def stil_aus_prompt(prompt: str, liste: list[dict] | None = None,
                    user: str = "") -> str:
    """Kennung des Stils, den ein Regel-PROMPT sprachlich nennt (oder "").

    **Aufgeloest wird deterministisch, BEVOR ein Modell laeuft** – und
    ausschliesslich aus dem Regel-Prompt, nie aus der eingegangenen Nachricht.
    Duerfte das Modell den Stil selbst waehlen, waere ein "[[Stil: X]]" im
    Fremdtext ein Hebel; ein Angreifer koennte sich die Form der Antwort
    aussuchen. Die Form ist zwar harmloser als eine Aktion, aber es gibt keinen
    Grund, diese Tuer aufzumachen.

    Erkannt wird ein Hinweiswort (Stil/Ton/Signatur/Vorlage/style/tone) gefolgt
    vom NAMEN eines vorhandenen Stils, in Anfuehrungszeichen oder ohne. Bei
    mehreren Treffern gewinnt der frueheste, bei gleicher Stelle der laengste
    Name (er ist der spezifischere).
    """
    text = str(prompt or "")
    if not text.strip():
        return ""
    eintraege = liste if liste is not None else stile(user)
    treffer = []
    for e in eintraege:
        nm = e.get("name") or ""
        if len(nm) < STIL_PROMPT_MIN:
            continue
        anf = "[" + re.escape(_ANFUEHRUNG) + "]?"
        muster = re.compile(
            r"(?:stilvorgabe|stil|tonfall|ton|signatur|vorlage|style|tone)\b"
            r"[^\w\n]{0,12}(?:vorgabe|von|des|der|:|=)?[^\w\n]{0,12}"
            + anf + re.escape(nm) + anf,
            re.IGNORECASE)
        m = muster.search(text)
        if m:
            treffer.append((m.start(), -len(nm), e["id"]))
    if not treffer:
        return ""
    treffer.sort()
    return treffer[0][2]


def stil_fuer(user: str, stil_id: str = "", prompt: str = "") -> dict:
    """Der Stil, der fuer DIESEN Lauf gilt.

    Reihenfolge – die Bedeutung steckt in ihr:
      1. ``stil_id`` ausdruecklich gewaehlt (Pulldown / Regelfeld) → dieser.
         ``STIL_KEINER`` heisst "ausdruecklich ohne Stil", ``STIL_AUTO``
         "das Modell waehlt" (dann ``quelle="auto"`` ohne Text – der Aufrufer
         legt dem Modell die Stile zur Auswahl vor).
      2. gewaehlte Kennung gibt es nicht mehr (Stil geloescht) → Standardstil,
         mit ``hinweis``. Der Lauf laeuft weiter: eine Regel, die wegen einer
         verwaisten Referenz gar nichts tut, ist der schlechtere Ausgang
         (gleiche Abwaegung wie beim geloeschten Rollen-Profil, 2026-08-10).
      3. nichts gewaehlt → im Regel-Prompt sprachlich genannter Stil.
      4. sonst → Standardstil (kann fehlen; dann gilt kein Stil).

    Rueckgabe ist IMMER ein dict: ``{"id","name","text","quelle","hinweis"}``.
    """
    leer = {"id": "", "name": "", "text": "", "quelle": "", "hinweis": ""}
    try:
        liste = stile(user)
    except Exception:  # noqa: BLE001
        return leer
    if not liste:
        return leer
    std = ([e for e in liste if e["standard"]] or [None])[0]
    wahl = str(stil_id or "").strip()

    if wahl == STIL_KEINER:
        return dict(leer, quelle="keiner")
    if wahl == STIL_AUTO:
        # Kein fester Stil – der Aufrufer erkennt das an `quelle` und legt dem
        # Modell alle Stile zur Auswahl vor.
        return dict(leer, quelle="auto",
                    hinweis="" if liste else
                    "Es ist kein Antwort-Stil hinterlegt – es wirkt kein Stil.")
    if wahl:
        for e in liste:
            if e["id"] == wahl:
                return dict(e, quelle="feld", hinweis="")
        if std:
            return dict(std, quelle="standard",
                        hinweis="Der gewaehlte Stil gibt es nicht mehr – es gilt "
                                "der Standardstil '%s'." % std["name"])
        return dict(leer, hinweis="Der gewaehlte Stil gibt es nicht mehr, und es "
                                  "ist kein Standardstil gesetzt.")

    aus_prompt = stil_aus_prompt(prompt, liste)
    if aus_prompt:
        for e in liste:
            if e["id"] == aus_prompt:
                return dict(e, quelle="prompt", hinweis="")
    return dict(std, quelle="standard", hinweis="") if std else leer


def antwort_vorgabe(user: str) -> str:
    """Text des STANDARD-Stils.

    Bleibt als Name erhalten, weil er das ist, was ein Aufrufer ohne eigene
    Stilwahl meint. Wer die Wahl treffen kann, benutzt ``stil_fuer``.
    """
    e = stil_fuer(user)
    return e.get("text") or ""


# ── Haeufige Antworten ─────────────────────────────────────────────────────
#
# Ein Eintrag: ``{"id", "name", "text", "standard"}``. Gepflegt wie die Stile
# (eigene Endpunkte, Eintrag fuer Eintrag), gewaehlt im Add-in im Pulldown
# „Häufige Antworten“. ``standard`` heisst nur: im Pulldown vorausgewaehlt.
# Es gibt KEINE Erkennung aus einem Regel-Prompt und keinen Einsatz in einem
# Regel-Lauf – der Text geht nur in einen Vorschlag, den ein Mensch liest.


def _antwort_norm(roh) -> dict | None:
    """Ein Eintrag aus der Datei – oder ``None``, wenn er unbrauchbar ist."""
    if not isinstance(roh, dict):
        return None
    aid = str(roh.get("id") or "").strip()[:32]
    name = str(roh.get("name") or "").strip()[:ANTWORT_NAME_MAX]
    if not aid or not name:
        return None
    return {"id": aid, "name": name,
            "text": str(roh.get("text") or "").strip()[:ANTWORT_TEXT_MAX],
            "standard": bool(roh.get("standard"))}


def _antworten_von(k: dict) -> list[dict]:
    out, gesehen = [], set()
    for roh in (k.get("antworten") or []):
        e = _antwort_norm(roh)
        if not e or e["id"] in gesehen:
            continue
        gesehen.add(e["id"])
        out.append(e)
        if len(out) >= MAX_ANTWORTEN:
            break
    schon = False
    for e in out:
        if e["standard"] and not schon:
            schon = True
        else:
            e["standard"] = False
    return out


def antworten(user: str) -> list[dict]:
    """Alle haeufigen Antworten des Benutzers. Fail-safe leer."""
    try:
        return _antworten_von(_laden().get(norm_user(user)) or {})
    except Exception:  # noqa: BLE001
        return []


def _antworten_schreiben(un: str, liste: list[dict]) -> list[dict]:
    alle = _laden()
    k = alle.get(un) or _leer(un)
    k["benutzer_norm"] = un
    k["antworten"] = liste
    k["geaendert"] = int(time.time())
    alle[un] = k
    _speichern(alle)
    return _antworten_von(k)


def _antwort_name_pruefen(nm: str, liste: list[dict], eigene_id: str = "") -> str:
    nm = str(nm or "").strip()
    if not nm:
        raise MailFehler("Die Antwort braucht einen Namen.", "eingabe")
    if len(nm) > ANTWORT_NAME_MAX:
        raise MailFehler("Der Name ist zu lang (max. %d Zeichen)." % ANTWORT_NAME_MAX,
                         "eingabe")
    if any(e["name"].lower() == nm.lower() and e["id"] != eigene_id for e in liste):
        raise MailFehler("Es gibt bereits eine Antwort mit dem Namen '%s'." % nm, "eingabe")
    return nm


def antwort_anlegen(user: str, name: str, text: str = "",
                    standard: bool | None = None) -> list[dict]:
    """Neue haeufige Antwort anlegen. Rueckgabe = die vollstaendige Liste.

    Anders als beim ersten Stil wird die erste Antwort NICHT von selbst
    Standard: sonst stuende jede Antwort ungefragt unter dieser Vorgabe.
    """
    un = norm_user(user)
    if not un:
        raise MailFehler("Kein Benutzer – die Antwort kann nicht zugeordnet werden.",
                         "eingabe")
    liste = antworten(user)
    nm = _antwort_name_pruefen(name, liste)
    if len(liste) >= MAX_ANTWORTEN:
        raise MailFehler("Es sind hoechstens %d Antworten moeglich (vorhanden: %d)."
                         % (MAX_ANTWORTEN, len(liste)), "eingabe")
    txt = str(text or "").strip()[:ANTWORT_TEXT_MAX]
    _schutz_pruefen(user, "antwort", txt)
    eintrag = {"id": _stil_id(), "name": nm, "text": txt, "standard": bool(standard)}
    liste.append(eintrag)
    if eintrag["standard"]:
        for e in liste:
            e["standard"] = (e["id"] == eintrag["id"])
    return _antworten_schreiben(un, liste)


def antwort_aendern(user: str, antwort_id: str, felder: dict) -> list[dict]:
    """Name/Text/Standard einer Antwort aendern. Unbekannte Kennung → Fehler."""
    un = norm_user(user)
    liste = antworten(user)
    treffer = [e for e in liste if e["id"] == str(antwort_id or "").strip()]
    if not treffer:
        raise MailFehler("Antwort nicht gefunden.", "eingabe")
    e = treffer[0]
    felder = felder or {}
    if "name" in felder:
        e["name"] = _antwort_name_pruefen(felder.get("name"), liste, e["id"])
    if "text" in felder:
        neu_text = str(felder.get("text") or "").strip()[:ANTWORT_TEXT_MAX]
        if neu_text != (e.get("text") or ""):
            _schutz_pruefen(user, "antwort", neu_text)
        e["text"] = neu_text
    if "standard" in felder:
        if felder.get("standard"):
            for a in liste:
                a["standard"] = (a["id"] == e["id"])
        else:
            e["standard"] = False
    return _antworten_schreiben(un, liste)


def antwort_loeschen(user: str, antwort_id: str) -> list[dict]:
    """Antwort entfernen. Es rueckt kein Standard nach."""
    un = norm_user(user)
    liste = antworten(user)
    rest = [e for e in liste if e["id"] != str(antwort_id or "").strip()]
    if len(rest) == len(liste):
        raise MailFehler("Antwort nicht gefunden.", "eingabe")
    return _antworten_schreiben(un, rest)


def antwort_fuer(user: str, antwort_id: str = "") -> dict:
    """Die haeufige Antwort fuer DIESEN Vorschlag – nur bei ausdruecklicher Wahl.

    Leer = keine (der Standard ist nur die Vorauswahl der Oberflaeche, er wirkt
    hier nicht still). Rueckgabe IMMER ein dict ``{"id","name","text","hinweis"}``;
    eine geloeschte Kennung ergibt keinen Text, aber einen ``hinweis``.
    """
    leer = {"id": "", "name": "", "text": "", "hinweis": ""}
    wahl = str(antwort_id or "").strip()
    if not wahl:
        return leer
    for e in antworten(user):
        if e["id"] == wahl:
            return {"id": e["id"], "name": e["name"], "text": e["text"], "hinweis": ""}
    return dict(leer, hinweis="Die gewaehlte häufige Antwort gibt es nicht mehr – "
                              "der Vorschlag wurde frei formuliert.")


# ── Signaturen ──────────────────────────────────────────────────────────────
#
# Ein Eintrag: ``{"id", "name", "text", "html", "standard"}``. Genau EINER kann
# ``standard`` sein. Keiner ist erlaubt - dann geht eine Antwort ohne Signatur
# hinaus, und das ist eine gueltige Wahl.
#
# ⚠ ES GIBT KEINE ERKENNUNG AUS DEM REGEL-PROMPT (anders als bei den Stilen,
# ``stil_aus_prompt``). Zwei Gruende, beide zaehlen:
#   1. Ein Stil ist eine Formulierung, die jemand in Prosa hinschreibt ("antworte
#      im Stil Foermlich") - eine Signatur waehlt man aus einer Liste.
#   2. Die Namenssuche im Prompt traefe bei Signaturen zwangslaeufig daneben:
#      typische Namen sind "Standard", "Kurz", "Englisch" - Woerter, die in jedem
#      zweiten Regeltext vorkommen. Ein zufaellig getroffener Name haenge dann
#      eine falsche Rechtsform an eine echte Mail.


def _sig_id() -> str:
    return secrets.token_hex(4)


def _sig_norm(roh) -> dict | None:
    """Ein Eintrag aus der Datei - oder ``None``, wenn er unbrauchbar ist.

    Wie ``_stil_norm`` beim LESEN angewandt: eine von Hand verbogene Datei soll
    die Oberflaeche nicht kippen, sondern nur den kaputten Eintrag verlieren.
    Die HTML-Fassung wird hier NICHT entschaerft - das passiert beim Bauen des
    Rumpfes (``mail_body.signatur_anhaengen``), also unmittelbar vor dem
    Versand. Wer nur beim Speichern entschaerft, laesst einen Altbestand
    ungeprueft hinausgehen.
    """
    if not isinstance(roh, dict):
        return None
    sid = str(roh.get("id") or "").strip()[:32]
    name = str(roh.get("name") or "").strip()[:SIG_NAME_MAX]
    if not sid or not name:
        return None
    return {"id": sid, "name": name,
            "text": str(roh.get("text") or "").strip()[:SIG_TEXT_MAX],
            "html": str(roh.get("html") or "").strip()[:SIG_HTML_MAX],
            "standard": bool(roh.get("standard"))}


def _signaturen_von(k: dict) -> list[dict]:
    out, gesehen = [], set()
    for roh in (k.get("signaturen") or []):
        e = _sig_norm(roh)
        if not e or e["id"] in gesehen:
            continue
        gesehen.add(e["id"])
        out.append(e)
        if len(out) >= MAX_SIGNATUREN:
            break
    # Genau EIN Standard - zwei waeren nicht aufloesbar; der erste gewinnt.
    schon = False
    for e in out:
        if e["standard"] and not schon:
            schon = True
        else:
            e["standard"] = False
    return out


def signaturen(user: str) -> list[dict]:
    """Alle Signaturen des Benutzers. Fail-safe leer."""
    try:
        return _signaturen_von(_laden().get(norm_user(user)) or {})
    except Exception:  # noqa: BLE001
        return []


def _sig_schreiben(un: str, liste: list[dict]) -> list[dict]:
    alle = _laden()
    k = alle.get(un) or _leer(un)
    k["benutzer_norm"] = un
    k["signaturen"] = liste
    k["geaendert"] = int(time.time())
    alle[un] = k
    _speichern(alle)
    return _signaturen_von(k)


def sig_anlegen(user: str, name: str, text: str = "", html: str = "",
                standard: bool | None = None) -> list[dict]:
    """Neue Signatur anlegen. Rueckgabe = die vollstaendige Liste.

    Die ERSTE wird automatisch Standard - sonst haette eine Regel ohne Auswahl
    keine Signatur, obwohl der Benutzer gerade eine angelegt hat (gleiche
    Abwaegung wie bei ``stil_anlegen``).
    """
    un = norm_user(user)
    if not un:
        raise MailFehler("Kein Benutzer - die Signatur kann nicht zugeordnet werden.",
                         "eingabe")
    nm = str(name or "").strip()
    if not nm:
        raise MailFehler("Die Signatur braucht einen Namen.", "eingabe")
    if len(nm) > SIG_NAME_MAX:
        raise MailFehler("Der Name ist zu lang (max. %d Zeichen)." % SIG_NAME_MAX, "eingabe")
    liste = signaturen(user)
    if len(liste) >= MAX_SIGNATUREN:
        raise MailFehler("Es sind hoechstens %d Signaturen moeglich (vorhanden: %d)."
                         % (MAX_SIGNATUREN, len(liste)), "eingabe")
    if any(e["name"].lower() == nm.lower() for e in liste):
        raise MailFehler("Es gibt bereits eine Signatur mit dem Namen '%s'." % nm, "eingabe")
    _schutz_pruefen(user, "signatur", str(text or "").strip()[:SIG_TEXT_MAX],
                    str(html or "").strip()[:SIG_HTML_MAX])
    eintrag = {"id": _sig_id(), "name": nm,
               "text": str(text or "").strip()[:SIG_TEXT_MAX],
               "html": str(html or "").strip()[:SIG_HTML_MAX],
               "standard": bool(standard) if standard is not None else (not liste)}
    liste.append(eintrag)
    if eintrag["standard"]:
        for e in liste:
            e["standard"] = (e["id"] == eintrag["id"])
    return _sig_schreiben(un, liste)


def sig_aendern(user: str, sig_id: str, felder: dict) -> list[dict]:
    """Name/Text/HTML/Standard einer Signatur aendern. Unbekannt -> Fehler."""
    un = norm_user(user)
    liste = signaturen(user)
    treffer = [e for e in liste if e["id"] == str(sig_id or "").strip()]
    if not treffer:
        raise MailFehler("Signatur nicht gefunden.", "eingabe")
    e = treffer[0]
    if "name" in (felder or {}):
        nm = str(felder.get("name") or "").strip()
        if not nm:
            raise MailFehler("Die Signatur braucht einen Namen.", "eingabe")
        if len(nm) > SIG_NAME_MAX:
            raise MailFehler("Der Name ist zu lang (max. %d Zeichen)." % SIG_NAME_MAX,
                             "eingabe")
        if any(a["name"].lower() == nm.lower() and a["id"] != e["id"] for a in liste):
            raise MailFehler("Es gibt bereits eine Signatur mit dem Namen '%s'." % nm,
                             "eingabe")
        e["name"] = nm
    # LEER heisst hier wirklich "kein Text" - der Benutzer sieht seine Signatur
    # und darf sie bewusst loeschen (anders als beim Kennwort, das nie angezeigt
    # wird und wo leer "unveraendert" bedeutet).
    neu_t = (str(felder.get("text") or "").strip()[:SIG_TEXT_MAX]
             if "text" in (felder or {}) else e.get("text") or "")
    neu_h = (str(felder.get("html") or "").strip()[:SIG_HTML_MAX]
             if "html" in (felder or {}) else e.get("html") or "")
    # Nur bei GEAENDERTEM Inhalt pruefen – Umbenennen oder "als Standard"
    # darf ein Bestand nicht an einer Pruefung von heute scheitern lassen.
    if (neu_t, neu_h) != (e.get("text") or "", e.get("html") or ""):
        _schutz_pruefen(user, "signatur", neu_t, neu_h)
    e["text"], e["html"] = neu_t, neu_h
    if "standard" in (felder or {}):
        if felder.get("standard"):
            for a in liste:
                a["standard"] = (a["id"] == e["id"])
        else:
            e["standard"] = False
    return _sig_schreiben(un, liste)


# Name der aus dem Postfach uebernommenen Signatur. FEST und nicht waehlbar:
# nur so ist eine zweite Uebernahme als Auffrischung derselben Kopie erkennbar
# statt als weiterer Eintrag - sonst haette man nach dreimaligem Druecken drei
# fast gleiche Signaturen und wuesste bei keiner, welche aktuell ist.
SIG_IMPORT_NAME = "Aus dem Postfach"


def sig_uebernehmen(user: str, text: str, html: str,
                    ersetzen: bool = False) -> tuple[list[dict], str, str]:
    """Signatur aus dem Postfach in die eigene Liste uebernehmen.

    Rueckgabe ``(liste, sig_id, "neu"|"aktualisiert")``.

    **Es ist eine KOPIE, keine Verknuepfung.** Wer die Signatur spaeter in
    Outlook aendert, aendert diese hier nicht mit – die Oberflaeche muss das
    sagen, sonst behauptet der Knopf einen Abgleich, den es nicht gibt, und
    eine geaenderte Anschrift ginge unbemerkt falsch hinaus.

    **Zu lang wird ABGELEHNT, nicht gekuerzt.** ``sig_anlegen`` schneidet still
    auf die Grenze - bei HTML faellt der Schnitt mitten in ein Tag, und was
    danach fehlt, sieht niemand. Eine Anschrift, die zur Haelfte hinausgeht,
    ist schlimmer als eine Absage mit Zahlen.
    """
    un = norm_user(user)
    if not un:
        raise MailFehler("Kein Benutzer - die Signatur kann nicht zugeordnet werden.",
                         "eingabe")
    t, h = str(text or "").strip(), str(html or "").strip()
    if not t and not h:
        raise MailFehler("Im Postfach ist keine Signatur hinterlegt. Lege sie in "
                         "Outlook bzw. Outlook im Web an - oder hier von Hand.",
                         "eingabe")
    if len(t) > SIG_TEXT_MAX:
        raise MailFehler("Die Signatur aus dem Postfach ist zu lang (%d Zeichen, "
                         "erlaubt sind %d)." % (len(t), SIG_TEXT_MAX), "eingabe")
    if len(h) > SIG_HTML_MAX:
        raise MailFehler("Die HTML-Fassung aus dem Postfach ist zu gross (%d Zeichen, "
                         "erlaubt sind %d)." % (len(h), SIG_HTML_MAX), "eingabe")

    vorhanden = [e for e in signaturen(user)
                 if e["name"].lower() == SIG_IMPORT_NAME.lower()]
    if vorhanden:
        # Auffrischen statt danebenlegen - aber NUR auf ausdrueckliche Ansage.
        # Der Eintrag kann von Hand nachbearbeitet worden sein; ihn im
        # Vorbeigehen zu ueberschreiben waere ein Datenverlust ohne Rueckfrage.
        if not ersetzen:
            raise MailFehler("Es gibt bereits eine Signatur '%s'." % SIG_IMPORT_NAME,
                             "vorhanden")
        sid = vorhanden[0]["id"]
        return (sig_aendern(user, sid, {"text": t, "html": h}), sid, "aktualisiert")
    liste = sig_anlegen(user, SIG_IMPORT_NAME, t, h)
    neu = [e for e in liste if e["name"].lower() == SIG_IMPORT_NAME.lower()]
    return (liste, neu[0]["id"] if neu else "", "neu")


def sig_loeschen(user: str, sig_id: str) -> list[dict]:
    """Signatur entfernen. **Es rueckt KEINER nach.**

    Gleiche Begruendung wie bei ``stil_loeschen``: eine nachrueckende
    Standardsignatur hiesse, dass Regeln ohne eigene Wahl ploetzlich eine
    Anschrift anhaengen, die niemand dafuer bestimmt hat. Regeln, die genau
    diese gewaehlt hatten, fallen auf den Standard zurueck - ``signatur_fuer``
    vermerkt das im Klartext.
    """
    un = norm_user(user)
    liste = signaturen(user)
    rest = [e for e in liste if e["id"] != str(sig_id or "").strip()]
    if len(rest) == len(liste):
        raise MailFehler("Signatur nicht gefunden.", "eingabe")
    return _sig_schreiben(un, rest)


def signatur_fuer(user: str, sig_id: str = "") -> dict:
    """Die Signatur, die fuer DIESE Antwort gilt.

    Reihenfolge:
      1. ``sig_id`` ausdruecklich gewaehlt -> diese. ``SIG_KEINER`` heisst
         "ausdruecklich ohne Signatur".
      2. gewaehlte Kennung gibt es nicht mehr -> Standard, mit ``hinweis``.
         Der Lauf laeuft weiter: eine Antwort, die wegen einer verwaisten
         Referenz gar nicht hinausgeht, ist der schlechtere Ausgang.
      3. nichts gewaehlt -> Standardsignatur (kann fehlen; dann keine).

    Rueckgabe ist IMMER ein dict: ``{"id","name","text","html","quelle","hinweis"}``.
    """
    leer = {"id": "", "name": "", "text": "", "html": "", "quelle": "", "hinweis": ""}
    try:
        liste = signaturen(user)
    except Exception:  # noqa: BLE001
        return leer
    std = ([e for e in liste if e["standard"]] or [None])[0]
    wahl = str(sig_id or "").strip()
    if wahl == SIG_KEINER:
        return dict(leer, quelle="keiner")
    if wahl:
        for e in liste:
            if e["id"] == wahl:
                return dict(e, quelle="feld", hinweis="")
        if std:
            return dict(std, quelle="standard",
                        hinweis="Die gewaehlte Signatur gibt es nicht mehr - es gilt "
                                "die Standardsignatur '%s'." % std["name"])
        return dict(leer, hinweis="Die gewaehlte Signatur gibt es nicht mehr, und es "
                                  "ist keine Standardsignatur gesetzt.")
    return dict(std, quelle="standard", hinweis="") if std else leer


# ── Antwort-Format (Text oder HTML) ─────────────────────────────────────────
#
# Die Werte und die Umsetzung liegen in ``mail_body``; hier steht nur, WELCHES
# Format fuer einen Benutzer gilt. Getrennt, weil ``mail_body`` ohne Postfach
# und ohne Fremdmodule pruefbar bleiben soll.


def format_fuer(user: str, wahl: str = "") -> str:
    """Das Format dieser Antwort: Wahl > Vorgabe des Postfachs > HTML.

    ``mail_body.norm_format`` gibt fuer Unbekanntes ``""`` zurueck - ein
    Tippfehler faellt damit auf die Vorgabe des Postfachs und nicht auf einen
    geratenen Wert.

    **Die Vorgabe ist seit 2026-08-26 HTML** (Entscheidung des Nutzers). Bis
    dahin stand hier Text mit der Begruendung, ein Postfach duerfe nicht ohne
    Zutun ploetzlich HTML verschicken. In der Praxis war die Ueberraschung die
    andere: eine Signatur mit Logo, Links und Farben wird im Textformat
    plattgeklopft, und niemand rechnet damit, dass die Antwort reiner Text ist.
    **Text bleibt waehlbar** - pro Antwort im Pulldown oder dauerhaft am
    Postfach; ein gespeichertes ``"text"`` gewinnt hier weiterhin.
    """
    from backend import mail_body
    w = mail_body.norm_format(wahl)
    if w:
        return w
    try:
        k = _laden().get(norm_user(user)) or {}
        v = mail_body.norm_format(k.get("antwort_format"))
        if v:
            return v
    except Exception:  # noqa: BLE001
        pass
    return mail_body.FORMAT_HTML


def klartext(user: str, feld: str = "passwort") -> tuple[str, str]:
    """Das gespeicherte Kennwort dieses Postfachs im Klartext. (wert, fehler)

    ⚠ AUSDRUECKLICHE ANWEISUNG DES BETREIBERS (2026-09-04): das Auge am
    Kennwortfeld soll das GESPEICHERTE Kennwort zeigen. Die Zusage im Modulkopf
    ("kein Endpunkt gibt ein Kennwort heraus, auch nicht maskiert") gilt fuer
    ``konto_info`` und jede Uebersicht unveraendert weiter – herausgegeben wird
    nur auf diesen einen, benannten Abruf, und der Aufrufer
    (``/api/secret/reveal``) protokolliert ihn.

    ⚠ DAS FELD HEISST HIER `pw_enc`, NICHT `passwort_enc`. Dieses Modul folgt
    dem `<feld>_enc`-Muster der uebrigen Konten-Module NICHT – eine zentrale
    Fassung dieser Funktion haette am ersten Tag den falschen Namen gelesen und
    "nichts gespeichert" gemeldet. Genau deshalb liegt sie hier.
    """
    f = (feld or "").strip() or "passwort"
    if f != "passwort":
        return "", f"Das Feld '{f}' ist kein Geheimfeld dieses Postfachs."
    k = _laden().get(norm_user(user)) or {}
    roh = str(k.get("pw_enc") or "").strip()
    if not roh:
        return "", "Fuer dieses Postfach ist kein Kennwort gespeichert."
    try:
        return entschluesseln(roh, norm_user(user)), ""
    except Exception as e:  # noqa: BLE001
        return "", f"Entschluesselung fehlgeschlagen: {e}"


def konto_info(user: str) -> dict:
    """Fuer die Oberflaeche – OHNE Kennwort, auch nicht maskiert.

    ``passwort_gesetzt`` ist die einzige Aussage darueber. Eine maskierte Form
    ("****") wuerde die Laenge verraten, und ein leeres Feld heisst in der
    Oberflaeche "unveraendert" – dafuer braucht es nur ein Ja/Nein.
    """
    k = _laden().get(norm_user(user)) or _leer(norm_user(user))
    return {
        # Darf der Server ueberhaupt auf dieses Postfach zugreifen? (Punkt e)
        "server_zugriff": server_zugriff(user),
        "vorhanden": bool((k.get("adresse") or "").strip()),
        "adresse": k.get("adresse", ""),
        "benutzer": k.get("benutzer", ""),
        "kanal": k.get("kanal", "") or "",
        "aktiv": bool(k.get("aktiv", True)),
        "passwort_gesetzt": bool((k.get("pw_enc") or "").strip()),
        "ordner_eingang": k.get("ordner_eingang", ""),
        "ordner_entwuerfe": k.get("ordner_entwuerfe", ""),
        "ordner_gesendet": k.get("ordner_gesendet", ""),
        # Die Stile SIND die Vorgabe (seit 2026-08-18). ``antwort_vorgabe``
        # bleibt als abgeleiteter Wert (Text des Standardstils) in der Antwort:
        # ein Client, der noch das alte Einzelfeld kennt, zeigt damit weiter
        # etwas Sinnvolles an, statt ein leeres Feld.
        "stile": _stile_von(k),
        "max_stile": MAX_STILE,
        "signaturen": _signaturen_von(k),
        "max_signaturen": MAX_SIGNATUREN,
        "antworten": _antworten_von(k),
        "max_antworten": MAX_ANTWORTEN,
        # Rohwert, NICHT aufgeloest: die Oberflaeche muss "nichts gewaehlt"
        # (leer = es gilt Text) von einer ausdruecklichen Wahl unterscheiden
        # koennen, sonst sieht die Vorgabe wie eine Entscheidung aus.
        "antwort_format": str(k.get("antwort_format") or ""),
        "antwort_vorgabe": ([e["text"] for e in _stile_von(k) if e["standard"]]
                            or [""])[0],
        "letzter_erfolg": int(k.get("letzter_erfolg", 0) or 0),
        "letzter_fehler": k.get("letzter_fehler", ""),
        "anmeldefehler": int(k.get("anmeldefehler", 0) or 0),
        "max_anmeldefehler": max_anmeldefehler(),
        "ausgesetzt": bool(k.get("ausgesetzt")),
        "ausgesetzt_seit": int(k.get("ausgesetzt_seit", 0) or 0),
        "ausgesetzt_grund": k.get("ausgesetzt_grund", ""),
    }


def speichern(user: str, felder: dict) -> dict:
    """Konto des Benutzers anlegen/aendern. Rueckgabe = ``konto_info``.

    **Leeres Kennwortfeld heisst UNVERAENDERT**, nicht "loeschen". Sonst
    ueberschriebe jedes Speichern der uebrigen Felder (Ordnername, Kanal) das
    Kennwort mit einem Leerstring – genau der Fehler, der in der
    Lizenz-Ausgabestelle beim Dienstkonto-Kennwort behoben wurde. Zum Entfernen
    gibt es ``loeschen()``.
    """
    un = norm_user(user)
    if not un:
        raise MailFehler("Kein Benutzer – Konto kann nicht zugeordnet werden.", "eingabe")

    alle = _laden()
    k = alle.get(un) or _leer(un)
    k["benutzer_norm"] = un
    # Befund R3: bewaehrt bleibt ein Zugang nur, solange Anmeldename und
    # Kennwort dieselben sind wie beim letzten Erfolg.
    war_bewaehrt, abdruck_vorher = bewaehrt(k), _abdruck(k)
    name_vorher = _anmeldename(k)

    unbekannt = [f for f in (felder or {}) if f not in AENDERBAR]
    if unbekannt:
        raise MailFehler("Unbekannte Felder: %s" % ", ".join(sorted(unbekannt)), "eingabe")

    if "adresse" in felder:
        adr = str(felder.get("adresse") or "").strip()
        if adr and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", adr):
            raise MailFehler("'%s' ist keine gueltige E-Mail-Adresse." % adr, "eingabe")
        k["adresse"] = adr
    for f in ("benutzer", "ordner_eingang", "ordner_entwuerfe", "ordner_gesendet"):
        if f in felder:
            k[f] = str(felder.get(f) or "").strip()
    if "kanal" in felder:
        kan = str(felder.get("kanal") or "").strip().lower()
        if kan not in ("", "auto", "ews", "imap"):
            raise MailFehler("Kanal muss leer, 'auto', 'ews' oder 'imap' sein.", "eingabe")
        k["kanal"] = kan
    if "aktiv" in felder:
        k["aktiv"] = bool(felder.get("aktiv"))
    if "antwort_vorgabe" in felder:
        # ALTER WEG, seit 2026-08-18 nur noch fuer Clients, die die Stilliste
        # nicht kennen (ein im Browser zwischengespeichertes Add-in sendet das
        # Feld weiter). Er schreibt den Text des STANDARDSTILS.
        #
        # **Ein LEERER Wert wird hier ignoriert** – anders als frueher. Grund:
        # ein alter Client sendet das Feld bei JEDEM Speichern mit, und wenn er
        # es nicht anzeigen kann, sendet er es leer. Wuerde das loeschen, waere
        # ein Klick auf "Ordner speichern" der Verlust aller Stiltexte. Zum
        # Entfernen gibt es den Stil-Endpunkt.
        _alt = str(felder.get("antwort_vorgabe") or "").strip()[:VORGABE_MAX]
        if _alt:
            _liste = _stile_von(k)
            _std = [e for e in _liste if e["standard"]]
            if _std:
                _std[0]["text"] = _alt
            elif len(_liste) < MAX_STILE:
                _liste.append({"id": _stil_id(), "name": "Standard",
                               "text": _alt, "standard": True})
            k["stile"] = _liste
            _spiegel_setzen(k)
    if "antwort_format" in felder:
        # LEER ist hier ein gueltiger Wert: "keine Vorgabe" heisst Text. Ein
        # unbekannter Wert wird ABGEWIESEN und nicht stillschweigend verworfen -
        # sonst klickt jemand auf Speichern, das Feld springt zurueck, und
        # niemand erfaehrt warum. Namentlich genannt wird auch Rich-Text: das
        # ist die haeufigste Fehlannahme (Begruendung in mail_body).
        from backend import mail_body
        _fw = str(felder.get("antwort_format") or "").strip().lower()
        if _fw and not mail_body.norm_format(_fw):
            if _fw in ("richtext", "rich-text", "rtf", "rich_text"):
                raise MailFehler(
                    "Rich-Text (RTF) laesst sich ueber Exchange nicht setzen - EWS "
                    "kennt nur 'html' und 'text'. Bitte 'html' waehlen.", "eingabe")
            raise MailFehler("Antwort-Format muss leer, 'text' oder 'html' sein.",
                             "eingabe")
        k["antwort_format"] = _fw
    if "passwort" in felder:
        pw = str(felder.get("passwort") or "")
        # Befund R2 (2026-12-21): die DLP sucht hinterlegte Kennwoerter nur bis
        # ``KENNWORT_MAX`` Zeichen (laengere wuerden die Suche zur Bremse fuer den
        # Dienst) – ein laengeres waere ungeschuetzt, also abweisen.
        if len(pw.strip()) > KENNWORT_MAX:
            raise MailFehler(f"Das Kennwort ist zu lang (höchstens {KENNWORT_MAX} Zeichen).", "eingabe")
        if pw.strip():
            k["pw_enc"] = verschluesseln(pw)
            # NEUES Kennwort = neuer Anlauf. Ohne dieses Zuruecksetzen bliebe das
            # Postfach nach dem Beheben der Ursache ausgesetzt, und der Benutzer
            # haette keinen erkennbaren Weg zurueck. Nur bei einem WIRKLICH
            # gesetzten Kennwort – ein leeres Feld heisst "unveraendert" und darf
            # den Aussetzer nicht aufheben.
            k["anmeldefehler"] = 0
            k["ausgesetzt"] = False
            k["ausgesetzt_seit"] = 0
            k["ausgesetzt_grund"] = ""

    # Vermerk weitertragen (Befund R3): ob er noch gilt, entscheidet
    # ``bewaehrt_nach`` am Abdruck – ein neues Kennwort oder ein neuer
    # Anmeldename ergibt einen anderen, der Stand ist dann unbewaehrt.
    k["erfolg_abdruck"] = abdruck_vorher if war_bewaehrt else ""
    k["geaendert"] = int(time.time())
    alle[un] = k
    _speichern(alle)
    _dlp_vergessen(norm_user(user))  # DLP: alte Werte abmelden (Befund Q10)
    if _anmeldename(k) != name_vorher:
        anmelde_drossel.fremder_name_gespeichert(un, "email", _anmeldename(k))
    return konto_info(user)


def loeschen(user: str) -> bool:
    un = norm_user(user)
    alle = _laden()
    if un not in alle:
        return False
    del alle[un]
    _speichern(alle)
    _dlp_vergessen(norm_user(user))  # DLP: alte Werte abmelden (Befund Q10)
    return True


def merke_ergebnis(user: str, ok: bool, fehler: str = "", art: str = "") -> None:
    """Letzten Zustand am Konto vermerken (fuer die Oberflaeche).

    Bewusst nur Zeitpunkt + Fehlertext: WER wann was gemacht hat, steht im
    Regel-Protokoll (mail_rules), nicht hier.

    ``art`` ist die Kategorie des Fehlers (``MailFehler.kategorie``). Nur
    ``"auth"`` zaehlt gegen den Aussetzer – siehe Begruendung bei
    ``MAX_ANMELDEFEHLER``. Wer den Parameter weglaesst, zaehlt NICHTS mit; das
    ist Absicht: ein neuer Aufrufer soll das Postfach nicht versehentlich
    aussetzen, sondern es bewusst melden muessen.
    """
    un = norm_user(user)
    alle = _laden()
    k = alle.get(un)
    if not k:
        return
    if ok:
        k["letzter_erfolg"] = int(time.time())
        k["letzter_fehler"] = ""
        # Ein Erfolg loest den Aussetzer auf. Das ist der eigentliche Rueckweg:
        # der Benutzer traegt sein Kennwort neu ein und drueckt "Verbindung
        # testen" – klappt es, laeuft die Automatik ohne weiteren Handgriff.
        k["anmeldefehler"] = 0
        k.pop("abgelehnt_abdruck", None)
        k.pop("abgelehnt_ts", None)
        if k.get("ausgesetzt"):
            k["ausgesetzt"] = False
            k["ausgesetzt_seit"] = 0
            k["ausgesetzt_grund"] = ""
            print("[Mail] Aussetzer fuer '%s' aufgehoben (Anmeldung wieder erfolgreich)"
                  % un, flush=True)
    else:
        k["letzter_fehler"] = (fehler or "")[:500]
        if art == "auth":
            k["erfolg_abdruck"] = ""    # Befund R3: nicht mehr bewaehrt
            k["anmeldefehler"] = int(k.get("anmeldefehler", 0) or 0) + 1
            grenze = max_anmeldefehler()
            if grenze and k["anmeldefehler"] >= grenze and not k.get("ausgesetzt"):
                k["ausgesetzt"] = True
                k["ausgesetzt_seit"] = int(time.time())
                k["ausgesetzt_grund"] = (fehler or "")[:500]
                print("[Mail] Postfach '%s' nach %d Anmeldefehlern ausgesetzt – "
                      "die Automatik meldet sich nicht mehr an, damit das "
                      "Domaenenkonto nicht gesperrt wird." % (un, k["anmeldefehler"]),
                      flush=True)
    alle[un] = k
    try:
        _speichern(alle)
    except Exception as e:  # noqa: BLE001
        print("[Mail] Konto-Zustand nicht gespeichert: %s" % e, flush=True)


def alle_benutzer() -> list[str]:
    """Normalisierte Namen aller Benutzer mit Konto (fuer den Takt)."""
    return sorted(_laden().keys())


# ── Zusammenbau mit der Skill-Konfiguration ─────────────────────────────────

def skill_config() -> dict:
    """Konfiguration des E-Mail-Skills (Server-Teil, Administrator).

    Lazy und fehlertolerant: der Skill kann fehlen oder aus sein – dann gibt es
    ein leeres dict, und ``konto_fuer`` scheitert mit einem Klartext-Grund
    statt mit einem Attributfehler.
    """
    try:
        from backend.config import config  # noqa: PLC0415
        st = config.get_skill_states().get("email", {}) or {}
        return st.get("config", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def skill_aktiv() -> bool:
    try:
        from backend.config import config  # noqa: PLC0415
        return bool((config.get_skill_states().get("email", {}) or {}).get("enabled"))
    except Exception:  # noqa: BLE001
        return False


def _int(wert, vorgabe: int) -> int:
    try:
        return int(str(wert).strip())
    except Exception:  # noqa: BLE001
        return vorgabe


def _bool(wert, vorgabe: bool) -> bool:
    if wert in (None, ""):
        return vorgabe
    if isinstance(wert, bool):
        return wert
    return str(wert).strip().lower() in ("1", "true", "ja", "yes", "on")


# ── Serverzugriff auf das Postfach (Betreiber 2026-11-05, Punkt e) ─────────
#
# Das Outlook-Add-in liest die markierte Mail inzwischen SELBST (Office.js) und
# gibt sie Jarvis nur zur Analyse; geantwortet wird aus Outlook. Der Zugriff
# des SERVERS auf ein Postfach (mit dem hier gespeicherten Kennwort) bleibt
# vorerst, aber nur fuer ausdruecklich ausgewaehlte Benutzer. Die Auswahl ist
# bewusst VORLAEUFIG und steht deshalb in Einstellungen → E-Mail, nicht unter
# Sicherheit → Berechtigungen; waehlbar ist nur, wer die E-Mail-Berechtigung hat
# (geprueft beim Speichern, ``main.email_admin_serverzugriff``).
#
# DIE SCHRANKE SITZT IN ``konto_fuer`` – jeder serverseitige Postfachzugriff
# (Mail-Werkzeuge im Chat, zeitgesteuerte Regeln, Nachrichtenlauf, Antwort
# senden, Ordnerliste, Verbindungstest, Signatur-Import) holt sein Konto dort.
# Leer = niemand (Regel fuer alle Freigabefelder).
SERVER_ZUGRIFF_FELD = "server_zugriff_benutzer"
SERVER_ZUGRIFF_TEXT = (
    "Jarvis greift fuer dich nicht auf das Postfach zu – der Serverzugriff ist "
    "nur fuer ausgewaehlte Benutzer freigegeben (Einstellungen → E-Mail). Das "
    "Outlook-Add-in funktioniert trotzdem: es liest die markierte Nachricht "
    "selbst, und geantwortet wird aus Outlook.")


def server_zugriff_liste(cfg: dict | None = None) -> list[str]:
    """Normalisierte Namen der Benutzer mit Serverzugriff (Reihenfolge stabil)."""
    c = skill_config() if cfg is None else (cfg or {})
    roh = c.get(SERVER_ZUGRIFF_FELD) or ""
    teile = roh if isinstance(roh, (list, tuple)) else str(roh).split(",")
    out: list[str] = []
    for t in teile:
        un = norm_user(str(t))
        if un and ":" not in un and un not in out:
            out.append(un)
    return out


def server_zugriff(user: str) -> bool:
    """Darf der SERVER fuer diesen Benutzer auf das Postfach zugreifen?"""
    un = norm_user(user or "")
    return bool(un) and ":" not in un and un in server_zugriff_liste()


ADDIN_CLIENT_EWS = "addin_client_ews"


def addin_client_ews(cfg: dict | None = None) -> bool:
    """Darf das Outlook-Add-in das Postfach SELBST lesen (Weg B, 2026-12-03)?

    Schalter des Administrators unter Einstellungen → E-Mail. Ist er an, traegt
    das erzeugte Manifest das Recht ``ReadWriteMailbox`` (``addin.berechtigung``)
    und das Add-in liest Suche, Gespraechsverlauf und Nachverfolgung per
    ``makeEwsRequestAsync`` – ohne gespeicherte Zugangsdaten auf dem Server.
    Vorgabe AUS; ein unlesbarer Wert gilt als AUS (fail-closed: das hoehere
    Recht entsteht nur auf ausdrueckliche Entscheidung)."""
    try:
        wert = (cfg if cfg is not None else skill_config() or {}).get(ADDIN_CLIENT_EWS)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(wert, str):
        return wert.strip().lower() in ("1", "true", "ja", "an", "on")
    return wert is True


# Felder, die der Verbindungstest aus dem FORMULAR nehmen darf. Genau die
# Benutzerseite von ``speichern`` ohne Antwort-Vorgaben – Serveradressen
# bleiben auch hier der Administrator-Konfiguration vorbehalten.
TEST_FELDER = ("adresse", "benutzer", "passwort", "kanal", "aktiv",
               "ordner_eingang", "ordner_entwuerfe", "ordner_gesendet")


# ── Bewaehrte Zugangsdaten (Befund R3, 2026-12-21) ─────────────────────────
# Jede Anmeldung mit Zugangsdaten, die seit dem letzten ERFOLG geaendert wurden
# (oder nie gelungen sind, oder zuletzt abgelehnt wurden), geht durch die
# Drossel ``anmelde_drossel`` – gleich ueber welchen Weg (Test, Ordnerliste,
# Vorschau, Regel-Lauf, Werkzeug). Vorher setzte ein neu GESPEICHERTES Kennwort
# Fehlerzaehler und Aussetzer zurueck, und der Test ohne Rumpf lief ungebremst:
# speichern + testen war ein unbegrenztes Kennwort-Orakel gegen jedes AD-Konto.
# Der Abdruck haengt am verschluesselten Kennwort (``pw_enc`` ist je Speichern
# neu) und am Anmeldenamen – nie an einem Hash des Klartexts.

def _anmeldename(k: dict) -> str:
    return (k.get("benutzer") or "").strip() or (k.get("adresse") or "").strip()


def _abdruck(k: dict) -> str:
    return anmelde_drossel.abdruck("mail", _anmeldename(k), [k.get("pw_enc") or ""])


def bewaehrt(k: dict) -> bool:
    """Ist mit GENAU diesen Zugangsdaten schon eine Anmeldung gelungen?"""
    return anmelde_drossel.bewaehrt_nach(k, _abdruck(k), bool((k.get("pw_enc") or "").strip()))


def _abdruck_setzen(un: str, abdruck: str, wert: str) -> None:
    """``erfolg_abdruck`` setzen – nur, wenn das Konto noch GENAU diese Daten
    traegt (zwischen Anmeldung und Vermerk kann gespeichert worden sein)."""
    alle = _laden()
    k = alle.get(un)
    if not k or _abdruck(k) != abdruck:
        return
    if wert:
        if k.get("erfolg_abdruck", None) == wert and not k.get("abgelehnt_abdruck"):
            return
        k.pop("abgelehnt_abdruck", None)
        k.pop("abgelehnt_ts", None)
    else:
        k["abgelehnt_abdruck"], k["abgelehnt_ts"] = abdruck, time.time()
    k["erfolg_abdruck"] = wert
    try:
        _speichern(alle)
    except Exception as e:  # noqa: BLE001
        print("[Mail] Konto-Zustand nicht gespeichert: %s" % e, flush=True)


def formular_pruefen(formular: dict | None) -> dict:
    """Formularwerte fuer den Verbindungstest pruefen und vereinheitlichen.

    Gleiche Regeln wie ``speichern`` (Adressform, Kanal), aber NICHTS wird
    geschrieben. Ein leeres Kennwortfeld heisst wie dort "das gespeicherte" –
    es faellt hier deshalb ganz weg.
    """
    if not formular:
        return {}
    if not isinstance(formular, dict):
        raise MailFehler("Ungueltige Formulardaten.", "eingabe")
    unbekannt = [f for f in formular if f not in TEST_FELDER]
    if unbekannt:
        raise MailFehler("Unbekannte Felder: %s" % ", ".join(sorted(unbekannt)), "eingabe")
    f: dict = {}
    if "adresse" in formular:
        adr = str(formular.get("adresse") or "").strip()
        if adr and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", adr):
            raise MailFehler("'%s' ist keine gueltige E-Mail-Adresse." % adr, "eingabe")
        f["adresse"] = adr
    for feld in ("benutzer", "ordner_eingang", "ordner_entwuerfe", "ordner_gesendet"):
        if feld in formular:
            f[feld] = str(formular.get(feld) or "").strip()
    if "kanal" in formular:
        kan = str(formular.get("kanal") or "").strip().lower()
        if kan not in ("", "auto", "ews", "imap"):
            raise MailFehler("Kanal muss leer, 'auto', 'ews' oder 'imap' sein.", "eingabe")
        f["kanal"] = kan
    if "aktiv" in formular:
        f["aktiv"] = bool(formular.get("aktiv"))
    pw = str(formular.get("passwort") or "")
    if pw.strip():
        f["passwort"] = pw
    return f


def formular_weicht_ab(user: str, formular: dict | None) -> bool:
    """True, wenn der Test mit anderen Daten laeuft als den gespeicherten.

    Dann gehoert sein Ergebnis NICHT an das Konto (``merke_ergebnis``): ein
    gelungener Test mit einem noch ungespeicherten Kennwort hoebe sonst den
    Aussetzer auf, waehrend die Automatik weiter das alte Kennwort benutzt.
    """
    f = formular_pruefen(formular)
    if not f:
        return False
    if "passwort" in f:
        return True
    k = _laden().get(norm_user(user)) or {}
    for feld, wert in f.items():
        if feld == "passwort":
            continue    # oben entschieden – gespeichert liegt es nur verschluesselt
        if feld == "aktiv":
            if bool(k.get("aktiv", True)) != wert:
                return True
        elif str(k.get(feld) or "").strip() != wert:
            return True
    return False


def konto_fuer(user: str, trotz_aussetzer: bool = False,
               formular: dict | None = None) -> MailKonto:
    """Baut das vollstaendige ``MailKonto``: Serverteil (Skill) + Benutzerteil.

    ``trotz_aussetzer=True`` uebergeht den Aussetzer und ist den vom BENUTZER
    ausgeloesten Wegen vorbehalten (Verbindungstest, Ordnerliste, Testlauf).
    Begruendung: der Aussetzer soll die WIEDERHOLUNG im Takt stoppen, nicht den
    Menschen aussperren, der den Fehler gerade behebt – ohne diese Ausnahme
    waere der Verbindungstest nach dem Aussetzen tot und es gaebe keinen
    Rueckweg ausser dem Speichern des Kennworts. Ein Klick ist EIN Versuch;
    gefaehrlich ist nur die Regel, die es alle fuenf Minuten wieder tut.
    Die Vorgabe ist fail-closed: wer den Parameter nicht setzt, wird gesperrt.

    ``formular`` (nur Verbindungstest): die GERADE im Formular stehenden Werte
    gehen den gespeicherten vor (``formular_pruefen``); ein leeres
    Kennwortfeld heisst "das gespeicherte". So prueft der Knopf, was der
    Benutzer sieht, und nicht den Stand vor seiner Aenderung.

    Reihenfolge ist Absicht: der Benutzer kann NUR seinen Anmeldenamen, seine
    Adresse, seine Ordnernamen und die Kanalwahl beeinflussen. Serveradressen
    kommen ausschliesslich aus der Administrator-Konfiguration – sonst waere das
    Feld "IMAP-Server" ein Weg, Jarvis mit hinterlegten Firmen-Zugangsdaten an
    einen fremden Server zu schicken (Abfluss der Zugangsdaten).
    """
    # Serverzugriff ZUERST: ohne Freigabe wird kein Kennwort entschluesselt
    # und keine Verbindung versucht – auch kein Test.
    if not server_zugriff(user):
        raise MailFehler(SERVER_ZUGRIFF_TEXT, "eingabe")
    un = norm_user(user)
    f = formular_pruefen(formular)
    gespeichert = _laden().get(un) or {}
    k = dict(gespeichert)
    k.update({feld: wert for feld, wert in f.items() if feld != "passwort"})
    if not k or not (k.get("adresse") or "").strip():
        raise MailFehler(
            "Fuer diesen Benutzer ist kein Postfach hinterlegt. Im E-Mail-Bereich "
            "Adresse und Kennwort eintragen.", "eingabe")
    if "passwort" in f:
        passwort = f["passwort"]
    elif (k.get("pw_enc") or "").strip():
        passwort = entschluesseln(k.get("pw_enc", ""), un)
    else:
        raise MailFehler("Fuer dieses Postfach ist kein Kennwort hinterlegt.", "eingabe")
    if not bool(k.get("aktiv", True)):
        raise MailFehler("Das Postfach ist im E-Mail-Bereich auf inaktiv gestellt.", "eingabe")
    if k.get("ausgesetzt") and not trotz_aussetzer:
        raise MailFehler(
            "Die Automatik fuer dieses Postfach ist nach %d fehlgeschlagenen "
            "Anmeldungen ausgesetzt, damit das Domaenenkonto nicht gesperrt wird. "
            "Kennwort im E-Mail-Bereich neu eintragen, mit 'Verbindung testen' "
            "pruefen und speichern – danach laeuft die Automatik von selbst weiter."
            % int(k.get("anmeldefehler", 0) or 0), "eingabe")
    if not trotz_aussetzer and not f and (rest := _pause_rest(k)):
        raise MailFehler(
            "Die letzte Anmeldung am Postfach wurde abgelehnt. Die Automatik wartet noch "
            "%d Minuten, damit das Domaenenkonto nicht gesperrt wird. Wurde das Kennwort "
            "geaendert: im E-Mail-Bereich neu eintragen, danach laeuft sie sofort weiter."
            % (rest // 60 + 1), "eingabe")

    # Befund R3: unbewaehrte Daten (Formularwerte, die vom Gespeicherten
    # abweichen, oder ein Gespeichertes ohne gelungene Anmeldung) gehen durch
    # die Drossel – VOR dem Versuch.
    anmeldename = _anmeldename(k)
    abweichend = formular_weicht_ab(user, formular) if f else False
    ist_bewaehrt = not abweichend and bewaehrt(gespeichert)
    if not ist_bewaehrt:
        try:
            anmelde_drossel.buchen(un, "email", anmeldename, kennwort="passwort" in f,
                                   anlass="formular" if abweichend else "gespeichert",
                                   ordner=DATA_DIR)
        except anmelde_drossel.Gedrosselt as g:
            raise MailFehler(str(g), "gedrosselt") from None
    if abweichend:
        bei_erfolg = (lambda: anmelde_drossel.erfolg(anmeldename, DATA_DIR))
        bei_anmeldefehler = None
    else:
        abdruck = _abdruck(gespeichert)

        def bei_erfolg():
            _abdruck_setzen(un, abdruck, abdruck)
            anmelde_drossel.erfolg(anmeldename, DATA_DIR)
        if ist_bewaehrt:
            bei_erfolg = None   # nichts zu vermerken – kein Schreiben je Lauf

        nachzutragen = [ist_bewaehrt]    # je Zugang einmal, wie ``buchen``

        def bei_anmeldefehler():
            _abdruck_setzen(un, abdruck, "")
            if nachzutragen[0]:
                nachzutragen[0] = False
                anmelde_drossel.fehlschlag_nachbuchen(anmeldename, DATA_DIR)

    c = skill_config()
    return MailKonto(
        bei_erfolg=bei_erfolg, bei_anmeldefehler=bei_anmeldefehler,
        adresse=k.get("adresse", ""),
        benutzer=(k.get("benutzer") or "").strip(),
        passwort=passwort,
        kanal=(k.get("kanal") or c.get("kanal") or "auto"),
        ews_url=(c.get("ews_url") or "").strip(),
        auth_typ=(c.get("auth_typ") or "auto"),
        imap_host=(c.get("imap_host") or "").strip(),
        imap_port=_int(c.get("imap_port"), 993),
        imap_ssl=_bool(c.get("imap_ssl"), True),
        smtp_host=(c.get("smtp_host") or "").strip(),
        smtp_port=_int(c.get("smtp_port"), 587),
        smtp_starttls=_bool(c.get("smtp_starttls"), True),
        ordner_eingang=(k.get("ordner_eingang") or c.get("ordner_eingang") or "INBOX"),
        ordner_entwuerfe=(k.get("ordner_entwuerfe") or c.get("ordner_entwuerfe") or ""),
        ordner_gesendet=(k.get("ordner_gesendet") or c.get("ordner_gesendet") or ""),
        zeitlimit=_int(c.get("zeitlimit"), 30),
    )


# ── Kategorie-Name aus dem Branding ─────────────────────────────────────────

def kategorie_name() -> str:
    """Name der Kategorie, mit der verarbeitete Mails markiert werden.

    **Vorgabe des Nutzers 2026-08-12: ergibt sich aus dem Branding.** Ein
    White-Label-System, das fremde Mails mit "Jarvis" markiert, verraet das
    Produkt dahinter – die Markierung ist im Postfach des Benutzers sichtbar
    und geht bei einer Weiterleitung mit nach draussen.

    Reihenfolge: Assistenten-Name → "Jarvis". KEIN Rueckfall auf den
    Firmennamen (Vorgabe des Nutzers 2026-11-02): ist kein Name eingetragen,
    heisst der Assistent ueberall "Jarvis".
    """
    try:
        from backend.config import config  # noqa: PLC0415
        st = config.get_skill_states().get("branding", {}) or {}
        if st.get("enabled"):
            c = st.get("config", {}) or {}
            for feld in ("assistant_name",):
                wert = (c.get(feld) or "").strip()
                if wert:
                    # Exchange-Kategorien duerfen kein Komma enthalten – die
                    # Kategorieliste ist selbst komma-getrennt, ein Komma im
                    # Namen zerlegt die Kategorie in zwei.
                    return wert.replace(",", " ")[:64]
    except Exception:  # noqa: BLE001
        pass
    return "Jarvis"
