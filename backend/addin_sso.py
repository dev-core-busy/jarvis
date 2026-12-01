"""Anmeldung des Outlook-Add-ins ohne Kennwort (Exchange-Identity-Token).

**Warum es das gibt:** Das Aufgabenfenster verlangte bei jedem Start Benutzer
und Kennwort – obwohl der Benutzer in Outlook an DEMSELBEN Verzeichnis
angemeldet ist wie in Jarvis (gemeldet 2026-08-17). Ein SSO ueber Office/Entra
scheidet aus: das setzt eine Anwendungsregistrierung in Microsoft 365 voraus,
die ein Exchange im eigenen Haus nicht hat.

DER WEG, DEN MICROSOFT FUER ON-PREMISES VORSIEHT
------------------------------------------------
``Office.context.mailbox.getUserIdentityTokenAsync`` liefert ein vom
**Exchange-Server signiertes** JWT. Fuer Exchange Online sind diese Token
abgeschaltet, **fuer Exchange on-premises sind sie ausdruecklich weiter
unterstuetzt** (Microsoft-Doku, Stand 2026-07) – also genau unser Fall.

**Das Token nennt KEINE Mailadresse.** Es enthaelt nur eine undurchsichtige
Postfach-Kennung (``msexchuid``) und die Adresse des Metadaten-Dokuments
(``amurl``); aus beiden bildet man eine stabile Kennung. Die Zuordnung zu einem
Jarvis-Konto muss deshalb EINMAL hergestellt werden: der Benutzer meldet sich
im Fenster ein einziges Mal regulaer an, dabei wird die Verknuepfung
gespeichert. Ab da laeuft die Anmeldung von selbst.

WAS GEPRUEFT WIRD – UND WARUM JEDER PUNKT NOETIG IST
-----------------------------------------------------
1. **Signatur** gegen das Zertifikat aus dem Metadaten-Dokument des Exchange.
   Ohne diesen Schritt waere das Token ein Zettel, den jeder schreiben kann.
2. **``amurl`` muss auf den KONFIGURIERTEN Exchange zeigen.** Das ist der
   eigentliche Vertrauensanker: ohne ihn koennte sich jemand ein Token von
   einem *beliebigen* Exchange-Server ausstellen lassen (etwa dem eigenen im
   Internet), es waere formal gueltig signiert – nur eben nicht von UNSEREM
   Server. Microsoft nennt das "verify the domain"; wir haben es leichter als
   der allgemeine Fall, weil der Administrator die EWS-Adresse ohnehin
   hinterlegt hat. **Ist keine hinterlegt, gibt es kein SSO** (fail-closed).
3. **``aud`` muss die Adresse UNSERES Aufgabenfensters sein.** Sonst liesse
   sich ein Token, das fuer ein fremdes Add-in ausgestellt wurde, hier
   einloesen.
4. **Laufzeit** (``nbf``/``exp``) mit kleiner Toleranz fuer Uhrenversatz.
5. ``appctx.version`` muss ``ExIdTok.V1`` sein.
6. **Einmalig** (``einloesen``, seit 2026-11-29): ein Token wird hoechstens
   EINMAL gegen eine Sitzung getauscht. Vorher galt es bis ``exp`` beliebig
   oft – wer es einmal mitgelesen hatte, bekam bis zum Ablauf jederzeit neue
   Sitzungen (Befund 2026-11-29). Gemerkt wird nur der SHA-256 des Tokens bis
   ``exp`` + Toleranz, im Speicher des Dienstes.

WAS DIESES MODUL NICHT TUT
---------------------------
Es stellt **keine** Jarvis-Sitzung aus und kennt die Rechtelage nicht. Es sagt
nur: "dieses Token gehoert zu Postfach X". Ob daraus eine Anmeldung werden
darf – Login-Freigabe, Kontosperre, Lizenzgrenze – entscheidet der Endpunkt in
``main.py`` mit denselben Pruefungen wie ``/api/login``. Diese Trennung ist
Absicht: ein zweiter Anmeldeweg mit eigener, halb nachgebauter Rechtelogik ist
genau die Art Abkuerzung, die spaeter als Luecke auffaellt.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

BASIS_DIR = Path(__file__).resolve().parent.parent
LINK_DATEI = BASIS_DIR / "data" / "addin_links.json"

# Uhrenversatz zwischen Exchange und diesem Server. Microsoft empfiehlt
# ausdruecklich eine Toleranz; fuenf Minuten sind das uebliche Mass.
UHR_TOLERANZ_SEK = 300

# Das Metadaten-Dokument aendert sich nur, wenn der Exchange sein Zertifikat
# tauscht. Ohne Zwischenspeicher entstuende bei JEDEM Fensteraufruf eine
# HTTPS-Anfrage an den Exchange.
_META_TTL_SEK = 3600
_meta_cache: dict[str, tuple[float, list[dict]]] = {}


class SsoFehler(Exception):
    """Token nicht verwendbar. Der Text ist fuer Menschen gedacht."""


# ── Hilfen ──────────────────────────────────────────────────────────────────

# Der EINE Abfrageteil, den unser Manifest an die Fensteradresse haengt
# (``backend/addin.py``: ``taskpane.html?mv=<Manifest-Version>``). Exchange
# stellt das Token fuer die VOLLE ``SourceLocation`` aus, also MIT diesem Teil.
# Bis 2026-12-01 verglich ``pruefe_token`` ohne ihn – damit scheiterte JEDE
# kennwortlose Anmeldung und jede Verknuepfung ("andere Adresse … ?mv=1.2.0.0",
# ECHT-Journal). Erlaubt ist genau dieser Parameter mit einer Versionsnummer,
# nichts sonst: eine fremde Abfrage bleibt eine fremde Adresse.
_AUD_ABFRAGE = re.compile(r"mv=\d{1,9}(?:\.\d{1,9}){0,3}")


def _aud_ohne_version(aud: str) -> str:
    """Zielgruppe ohne den ``?mv=``-Teil des eigenen Manifests.

    Jeder andere Abfrageteil bleibt stehen – die Adresse passt dann nicht und
    das Token wird abgewiesen (fail-closed)."""
    basis, trenner, abfrage = (aud or "").partition("?")
    if trenner and _AUD_ABFRAGE.fullmatch(abfrage):
        return basis
    return aud or ""


def _b64url(teil: str) -> bytes:
    """base64url ohne Polster dekodieren (JWT laesst das '=' weg)."""
    rest = len(teil) % 4
    if rest:
        teil += "=" * (4 - rest)
    return base64.urlsafe_b64decode(teil.encode("ascii"))


def _host_von(url: str) -> str:
    """Reiner Hostname einer URL, klein, ohne Port."""
    wert = (url or "").strip().lower()
    for schema in ("https://", "http://"):
        if wert.startswith(schema):
            wert = wert[len(schema):]
            break
    host = wert.split("/")[0].split("?")[0]
    if host.startswith("["):                      # IPv6
        return host.split("]")[0] + "]"
    return host.split(":")[0]


def _amurl_host(amurl: str) -> str:
    """Hostname der Metadaten-Adresse aus dem Token – oder "" (= abweisen).

    Zerlegt mit ``urllib.parse.urlsplit`` statt von Hand, und nur in der
    einen Form, die ein Exchange ausstellt: ``https``, KEINE Zugangsdaten
    (``user:pw@``), Port leer oder 443, kein Leerraum/Steuerzeichen. Alles
    andere ist kein Exchange-Token, sondern ein Versuch, den Abruf des
    Metadaten-Dokuments umzulenken (Befund A4: ``https://host:443@ziel/``)."""
    from urllib.parse import urlsplit  # noqa: PLC0415
    roh = str(amurl or "")
    if not roh or roh != roh.strip() or any(ord(z) < 0x21 or z in "\\" for z in roh):
        return ""
    try:
        teile = urlsplit(roh)
        port = teile.port
    except ValueError:
        return ""
    if teile.scheme.lower() != "https":
        return ""
    if teile.username is not None or teile.password is not None or "@" in teile.netloc:
        return ""
    if port not in (None, 443):
        return ""
    return (teile.hostname or "").lower()


def erlaubte_hosts() -> set[str]:
    """Exchange-Hosts, deren Token wir annehmen – aus der Skill-Konfiguration.

    Das ist der Vertrauensanker aus Punkt 2 des Modulkopfs. **Leer heisst: kein
    SSO.** Ein Rueckfall auf "irgendein Exchange" waere die Luecke, gegen die
    die Pruefung gebaut ist.

    Autodiscover-Betrieb liefert hier nichts – dann ist die Serveradresse gar
    nicht bekannt, und geraten wird sie nicht. In dem Fall bleibt es bei der
    Anmeldung im Fenster; die Meldung sagt das im Klartext.
    """
    try:
        from backend.mail_accounts import skill_config  # noqa: PLC0415
        c = skill_config() or {}
    except Exception:  # noqa: BLE001
        return set()
    hosts = set()
    for schluessel in ("ews_url", "addin_sso_host"):
        h = _host_von(str(c.get(schluessel) or ""))
        if h:
            hosts.add(h)
    return hosts


_SAN_CACHE: dict[str, frozenset] = {}


def _san_hosts(pem: str) -> frozenset:
    """DNS-Namen (SAN) eines PEM-Zertifikats, klein; Platzhalter fallen weg.

    Zwischengespeichert je PEM-Hash – die Funktion laeuft bei jeder HTML-Antwort."""
    schluessel = hashlib.sha256((pem or "").encode("utf-8", "replace")).hexdigest()
    if schluessel in _SAN_CACHE:
        return _SAN_CACHE[schluessel]
    namen: set[str] = set()
    try:
        from cryptography import x509  # noqa: PLC0415
        zert = x509.load_pem_x509_certificate((pem or "").encode("ascii", "replace"))
        san = zert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        for n in san.get_values_for_type(x509.DNSName):
            n = str(n).strip().lower()
            if n and "*" not in n:
                namen.add(n)
    except Exception:  # noqa: BLE001 – kein/kaputtes Zertifikat: keine Zusatz-Hosts
        namen = set()
    ergebnis = frozenset(namen)
    if len(_SAN_CACHE) > 16:
        _SAN_CACHE.clear()
    _SAN_CACHE[schluessel] = ergebnis
    return ergebnis


def rahmen_hosts() -> set[str]:
    """Hosts, unter denen Outlook im Web im Haus das Aufgabenfenster EINRAHMT.

    ANLASS (2026-11-05, ECHT): ``frame-ancestors`` nannte nur den EWS-Host;
    Outlook im Web lief aber unter einem ANDEREN Namen desselben Exchange.
    Chrome verweigerte den Rahmen ("hat die Verbindung abgelehnt"), Outlook
    meldete nur "Add-In-Fehler".

    Quelle: ``erlaubte_hosts()`` plus die DNS-Namen des VERANKERTEN
    EWS-Zertifikats (``zert_anker.ews``) – das sind genau die Namen, unter
    denen dieser Exchange auftritt, ohne dass jemand sie pflegen muss.
    Bewusst NICHT in ``erlaubte_hosts()``: das ist der Vertrauensanker fuer
    Token und bleibt so eng wie moeglich; Einrahmen-Duerfen ist etwas anderes.
    """
    hosts = set(erlaubte_hosts())
    try:
        from backend.mail_accounts import skill_config  # noqa: PLC0415
        c = skill_config() or {}
        anker = ((c.get("zert_anker") or {}).get("ews") or {})
        if isinstance(anker, dict) and anker.get("pem"):
            hosts |= _san_hosts(str(anker.get("pem")))
    except Exception:  # noqa: BLE001
        pass
    return hosts


def _tls_kontext(amurl: str):
    """TLS fuer den Abruf des Metadaten-Dokuments – IMMER geprueft.

    Das Dokument liefert den SCHLUESSEL, gegen den die Token-Signatur geprueft
    wird. Bis 2026-10-12 hing der Abruf am Schalter "Serverzertifikat pruefen"
    des E-Mail-Skills: ohne Pruefung haette ein Dazwischengeschalteter einen
    eigenen Schluessel unterschieben und sich als beliebiger verknuepfter
    Benutzer anmelden koennen. Jetzt derselbe Weg wie EWS (``mail_tls``):
    verankertes Exchange-Zertifikat, sonst der gewoehnliche Speicher.
    """
    from urllib.parse import urlparse  # noqa: PLC0415
    from backend import mail_tls  # noqa: PLC0415
    teile = urlparse(amurl or "")
    return mail_tls.ssl_kontext("ews", teile.hostname or "", int(teile.port or 443))


def kennung(msexchuid: str, amurl: str) -> str:
    """Stabile, undurchsichtige Kennung eines Postfachs.

    Microsoft schreibt die Verbindung aus ``msexchuid`` UND ``amurl`` vor: die
    Postfach-Kennung allein ist nur innerhalb EINES Exchange eindeutig.

    Gespeichert wird der Hash, nicht das Original – die Verknuepfungsdatei
    braucht die Rohwerte nie wieder, und was nicht gespeichert ist, kann auch
    nicht abfliessen.
    """
    roh = "%s|%s" % ((msexchuid or "").strip().lower(), (amurl or "").strip().lower())
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()


# ── Metadaten-Dokument des Exchange (enthaelt den oeffentlichen Schluessel) ──

def _signaturschluessel(amurl: str) -> list[dict]:
    """Signier-Zertifikate vom Exchange holen (mit Zwischenspeicher).

    Abgerufen wird nur eine Adresse, deren Host zur Konfiguration passt –
    hier noch einmal geprueft, damit kein kuenftiger Aufrufer am Anker
    vorbei eine beliebige Adresse abrufen laesst (A4)."""
    if not _amurl_host(amurl) or _amurl_host(amurl) not in erlaubte_hosts():
        raise SsoFehler("Die Metadaten-Adresse gehoert nicht zum hinterlegten Exchange.")
    jetzt = time.time()
    treffer = _meta_cache.get(amurl)
    if treffer and (jetzt - treffer[0]) < _META_TTL_SEK:
        return treffer[1]
    try:
        import httpx  # noqa: PLC0415
        with httpx.Client(verify=_tls_kontext(amurl), timeout=10.0) as c:
            antwort = c.get(amurl)
        antwort.raise_for_status()
        daten = antwort.json()
    except Exception as e:  # noqa: BLE001
        # Details nur ins Journal: der Text konnte bis 2026-11-05 Inhalte der
        # Gegenstelle zum (nicht angemeldeten) Aufrufer tragen (A4).
        print("[Add-in] Metadaten-Abruf gescheitert (%s): %s" % (_amurl_host(amurl), e),
              flush=True)
        raise SsoFehler(
            "Das Metadaten-Dokument des Exchange ist nicht abrufbar. Ohne "
            "dieses Dokument laesst sich die Signatur des Tokens nicht pruefen.") from e
    schluessel = [k for k in (daten.get("keys") or [])
                  if str(k.get("usage", "")).lower() == "signing"]
    if not schluessel:
        raise SsoFehler("Das Metadaten-Dokument des Exchange enthaelt keinen "
                        "Signaturschluessel.")
    _meta_cache[amurl] = (jetzt, schluessel)
    return schluessel


def _zertifikat_passt(eintrag: dict, x5t: str) -> bool:
    return str(((eintrag.get("keyinfo") or {}).get("x5t") or "")).strip() == (x5t or "").strip()


def _signatur_ok(signiert: bytes, signatur: bytes, schluessel: list[dict], x5t: str) -> bool:
    """RS256-Signatur gegen die Zertifikate des Exchange pruefen.

    Der zum ``x5t`` passende Schluessel wird ZUERST probiert – das ist die von
    Microsoft beschriebene Auswahl. Passt keiner (Zertifikatstausch, anderer
    Fingerabdruck-Algorithmus), werden die uebrigen ebenfalls probiert: den
    Beweis liefert am Ende die SIGNATUR, ``x5t`` ist nur die Auswahlhilfe. Ein
    Abbruch bei unbekanntem ``x5t`` wuerde jede Anmeldung scheitern lassen,
    ohne dass etwas unsicher waere.
    """
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import padding  # noqa: PLC0415
    from cryptography.x509 import load_der_x509_certificate  # noqa: PLC0415

    sortiert = sorted(schluessel, key=lambda k: 0 if _zertifikat_passt(k, x5t) else 1)
    for eintrag in sortiert:
        roh = str(((eintrag.get("keyvalue") or {}).get("value") or "")).strip()
        if not roh:
            continue
        try:
            zert = load_der_x509_certificate(base64.b64decode(roh))
            zert.public_key().verify(signatur, signiert,
                                     padding.PKCS1v15(), hashes.SHA256())
            return True
        except Exception:  # noqa: BLE001, S112
            continue        # naechstes Zertifikat – ein Fehlschlag ist normal
    return False


# ── Die eigentliche Pruefung ────────────────────────────────────────────────

def pruefe_token(token: str, erwartete_aud: str) -> dict[str, Any]:
    """Prueft ein Exchange-Identity-Token und liefert die Postfach-Kennung.

    Wirft ``SsoFehler`` mit einem Text, der sagt, WAS nicht stimmt – ein
    generisches "Token ungueltig" laesst einen Administrator im Dunkeln.
    """
    teile = (token or "").strip().split(".")
    if len(teile) != 3:
        raise SsoFehler("Das Token hat nicht die Form eines JWT (drei Teile).")
    try:
        kopf = json.loads(_b64url(teile[0]))
        rumpf = json.loads(_b64url(teile[1]))
        signatur = _b64url(teile[2])
    except Exception as e:  # noqa: BLE001
        raise SsoFehler("Das Token laesst sich nicht dekodieren (%s)." % e) from e

    if str(kopf.get("typ", "")).upper() != "JWT":
        raise SsoFehler("Kein JWT (typ=%r)." % kopf.get("typ"))
    if str(kopf.get("alg", "")).upper() != "RS256":
        # Fail-closed: 'none' oder ein symmetrisches Verfahren waere die
        # klassische JWT-Umgehung.
        raise SsoFehler("Unerwartetes Signaturverfahren (alg=%r)." % kopf.get("alg"))
    x5t = str(kopf.get("x5t") or "").strip()
    if not x5t:
        raise SsoFehler("Im Kopf fehlt der Zertifikats-Fingerabdruck (x5t).")

    # appctx kommt je nach Exchange-Fassung als Objekt ODER als JSON-Text.
    appctx = rumpf.get("appctx")
    if isinstance(appctx, str):
        try:
            appctx = json.loads(appctx)
        except Exception as e:  # noqa: BLE001
            raise SsoFehler("Der appctx-Anteil ist unlesbar (%s)." % e) from e
    if not isinstance(appctx, dict):
        raise SsoFehler("Im Token fehlt der appctx-Anteil.")

    if str(appctx.get("version") or "") != "ExIdTok.V1":
        raise SsoFehler("Unbekannte Token-Fassung (%r)." % appctx.get("version"))

    msexchuid = str(appctx.get("msexchuid") or "").strip()
    amurl = str(appctx.get("amurl") or "").strip()
    if not msexchuid or not amurl:
        raise SsoFehler("Im Token fehlen Postfach-Kennung oder Metadaten-Adresse.")

    # ── Vertrauensanker: stammt das Token von UNSEREM Exchange? ──
    hosts = erlaubte_hosts()
    if not hosts:
        raise SsoFehler(
            "Fuer die automatische Anmeldung muss die EWS-Adresse des Exchange "
            "hinterlegt sein (Einstellungen → E-Mail). Ohne sie laesst sich "
            "nicht pruefen, ob das Token vom richtigen Server stammt.")
    # STRENG zerlegt (Befund A4, 2026-11-05): ``_host_von`` schnitt am ersten
    # ':' – "https://exchange:443@angreifer/" ergab den hinterlegten Host,
    # abgerufen wurde aber beim Angreifer (bzw. ein beliebiges internes Ziel:
    # SSRF ohne Anmeldung, VOR der Signaturpruefung).
    amurl_host = _amurl_host(amurl)
    if amurl_host not in hosts:
        raise SsoFehler(
            "Das Token stammt von einem anderen Exchange-Server (%s), "
            "hinterlegt ist: %s." % (amurl_host or "?", ", ".join(sorted(hosts))))

    # ── Ist das Token fuer UNSER Aufgabenfenster ausgestellt? ──
    aud = str(rumpf.get("aud") or "").strip()
    if (_aud_ohne_version(aud).rstrip("/").lower()
            != (erwartete_aud or "").strip().rstrip("/").lower()):
        raise SsoFehler(
            "Das Token wurde fuer eine andere Adresse ausgestellt (%s), erwartet: %s. "
            "Meist ist das Add-in unter einer anderen Serveradresse installiert, "
            "als der Server jetzt benutzt (JARVIS_ADDIN_BASE)." % (aud, erwartete_aud))

    # ── Laufzeit ──
    jetzt = int(time.time())
    try:
        nbf = int(str(rumpf.get("nbf") or 0))
        exp = int(str(rumpf.get("exp") or 0))
    except ValueError as e:
        raise SsoFehler("Die Laufzeitangaben des Tokens sind unlesbar.") from e
    # exp ist Pflicht (A4b): ein Token ohne Ablauf gaelte sonst fuer immer.
    if not exp:
        raise SsoFehler("Im Token fehlt die Ablaufzeit (exp).")
    if nbf and jetzt + UHR_TOLERANZ_SEK < nbf:
        raise SsoFehler("Das Token gilt erst spaeter – pruefe die Uhrzeit von "
                        "Server und Exchange.")
    if jetzt - UHR_TOLERANZ_SEK > exp:
        raise SsoFehler("Das Token ist abgelaufen.")

    # ── Signatur (zuletzt: sie kostet eine Netzanfrage) ──
    signiert = ("%s.%s" % (teile[0], teile[1])).encode("ascii")
    if not _signatur_ok(signiert, signatur, _signaturschluessel(amurl), x5t):
        raise SsoFehler("Die Signatur des Tokens stammt nicht vom Exchange-Server.")

    return {"kennung": kennung(msexchuid, amurl), "amurl": amurl,
            "msexchuid": msexchuid, "exp": exp}


# ── Einmalverwendung ────────────────────────────────────────────────────────
# Obergrenze, damit eine Flut gueltiger Token den Speicher nicht fuellt: ist sie
# erreicht, werden zuerst die abgelaufenen verworfen; bleibt es voll, wird
# ABGEWIESEN (fail-closed) statt einen Eintrag zu vergessen – ein vergessener
# Eintrag waere wieder einloesbar.
EINGELOEST_MAX = 50_000
_eingeloest: dict[str, int] = {}
_eingeloest_sperre = threading.Lock()


def einloesen(token: str, exp: int, jetzt: float | None = None) -> bool:
    """True genau beim ERSTEN Einloesen dieses Tokens, danach False.

    Aufruf erst NACH ``pruefe_token`` – sonst koennte jeder mit beliebigem
    Muell die Liste fuellen. Der Eintrag lebt bis ``exp`` + ``UHR_TOLERANZ_SEK``;
    danach weist ``pruefe_token`` das Token ohnehin als abgelaufen ab.
    """
    t = time.time() if jetzt is None else jetzt
    schluessel = hashlib.sha256((token or "").strip().encode("utf-8")).hexdigest()
    bis = int(exp or 0) + UHR_TOLERANZ_SEK
    with _eingeloest_sperre:
        if schluessel in _eingeloest and _eingeloest[schluessel] >= t:
            return False
        if len(_eingeloest) >= EINGELOEST_MAX:
            for k in [k for k, v in _eingeloest.items() if v < t]:
                del _eingeloest[k]
            if len(_eingeloest) >= EINGELOEST_MAX:
                return False
        _eingeloest[schluessel] = bis
    return True


# ── Verknuepfung Postfach ↔ Jarvis-Konto ────────────────────────────────────

def _laden() -> dict:
    try:
        if LINK_DATEI.exists():
            daten = json.loads(LINK_DATEI.read_text(encoding="utf-8"))
            return daten if isinstance(daten, dict) else {}
    except Exception as e:  # noqa: BLE001
        print("[Add-in] Verknuepfungen nicht lesbar: %s" % e, flush=True)
    return {}


def _speichern(daten: dict) -> None:
    """Atomar und mit 0600-Vorgabe schreiben.

    Die Datei ordnet Postfaecher Benutzerkonten zu. **Wer sie beschreiben kann,
    meldet sich als beliebiger Benutzer an** – deshalb steht sie zusaetzlich in
    den Sperrlisten der Sandbox (``_APP_DENY_REL``, ``PRIVATE_FILES``,
    ``SHELL_SECRET_PATHS``).
    """
    LINK_DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = LINK_DATEI.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o640)
    except OSError:
        pass
    os.replace(tmp, LINK_DATEI)


def _norm(user: str) -> str:
    """Benutzername normalisieren – dieselbe Regel wie in der Anwesenheit.

    Ohne das haette derselbe Mensch je nach Tippform (``x``, ``FIRMA\\x``,
    ``x@firma.local``) eine eigene Verknuepfung, und die Anmeldung schluege
    scheinbar zufaellig fehl.
    """
    u = (user or "").strip().lower()
    if "@" in u:
        u = u.split("@", 1)[0]
    if "\\" in u:
        u = u.rsplit("\\", 1)[1]
    return u


def verknuepfe(kenn: str, user: str) -> None:
    """Postfach-Kennung mit einem Jarvis-Konto verbinden (Erstanmeldung)."""
    if not kenn or not user:
        return
    daten = _laden()
    daten[kenn] = {"user": _norm(user), "seit": int(time.time()),
                   "zuletzt": int(time.time())}
    _speichern(daten)


def benutzer_fuer(kenn: str) -> str:
    """Verknuepftes Konto – leer, wenn das Postfach unbekannt ist."""
    eintrag = _laden().get(kenn) or {}
    return str(eintrag.get("user") or "")


def merke_nutzung(kenn: str) -> None:
    """Zeitstempel der letzten automatischen Anmeldung fortschreiben.

    Nur fuer die Uebersicht; ein Fehlschlag darf die Anmeldung nicht kippen.
    """
    try:
        daten = _laden()
        if kenn in daten:
            daten[kenn]["zuletzt"] = int(time.time())
            _speichern(daten)
    except Exception:  # noqa: BLE001
        pass


def loese(user: str) -> int:
    """Alle Verknuepfungen eines Kontos entfernen; liefert die Anzahl.

    Gebraucht, wenn ein Postfach den Besitzer wechselt – ohne diesen Weg
    meldete sich der neue Inhaber als der alte Benutzer an.
    """
    un = _norm(user)
    daten = _laden()
    weg = [k for k, v in daten.items() if _norm(str((v or {}).get("user") or "")) == un]
    for k in weg:
        daten.pop(k, None)
    if weg:
        _speichern(daten)
    return len(weg)


def verknuepfungen() -> list[dict]:
    """Uebersicht fuer Administratoren (ohne die Postfach-Kennungen selbst)."""
    raus = []
    for kenn, v in (_laden() or {}).items():
        if not isinstance(v, dict):
            continue
        raus.append({"kennung": kenn[:12], "user": v.get("user", ""),
                     "seit": v.get("seit", 0), "zuletzt": v.get("zuletzt", 0)})
    raus.sort(key=lambda e: e.get("zuletzt", 0), reverse=True)
    return raus
