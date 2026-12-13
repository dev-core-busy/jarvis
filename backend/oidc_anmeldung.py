"""Anmeldung ueber den IdP per OpenID Connect – nur die Pruefung, keine Sitzung.

**Warum es das gibt (2026-11-17):** Der Administrator hat die Nutzung des
Identity Providers (IdP) freigegeben. Bisher lief die Anmeldung per
LDAP-Simple-Bind, das Kennwort ging also durch den Jarvis-Dienst. Mit OIDC
sieht Jarvis das Kennwort nie; Kennwort und Mehrfaktor prueft der IdP.
Plan und Entscheidungen: ``docs/plan-oidc-anmeldung.md``.

VERFAHREN: Authorization Code mit PKCE (S256), vertraulicher Client
-------------------------------------------------------------------
1. ``/api/login/oidc/start`` legt ``state``, ``nonce`` und PKCE-Verifier ab
   (``VORGAENGE``) und bindet den Vorgang per Cookie an den Browser.
2. Der IdP schickt den Browser mit ``code`` und ``state`` zurueck.
3. Der Code wird gegen das ``id_token`` getauscht (``code_tauschen_voll``), das
   Token geprueft (``pruefe_id_token``) und der Kontoname abgeleitet
   (``konto_aus_claims``).
4. Zugangsdaten fuer Jira/Confluence/SAP/VEMAS, falls der IdP sie als Claims
   mitliefert (``zugaenge_aus_claims``, sonst ``userinfo``).
5. Abmelden (2026-11-27): Jarvis leitet NICHT zur Abmeldeseite des IdP
   weiter, der Browser landet auf der Jarvis-Anmeldemaske. Die Sitzung am IdP
   bleibt damit bestehen; ``prompt=login`` beim naechsten Start sorgt dafuer,
   dass der IdP neu anmeldet statt sie still weiterzubenutzen. Seit
   2026-11-29 NUR nach ausdruecklichem Abmelden (Marke im Browser); beim
   ersten Besuch und nach dem Schliessen des Browsers darf eine offene
   IdP-Sitzung gelten (z. B. aus der VPN-Anmeldung). Welcher Browser ueber
   den IdP angemeldet ist, steht in ``IDP_SITZUNGEN``.

WAS GEPRUEFT WIRD – UND WARUM JEDER PUNKT NOETIG IST
-----------------------------------------------------
* **Signaturverfahren aus fester Liste.** ``none`` und ``HS*`` sind die
  klassische JWT-Umgehung (bei ``HS256`` mit dem OEFFENTLICHEN Schluessel als
  "Geheimnis" signiert ein Angreifer selbst).
* **Signatur** gegen den Schluessel aus dem JWKS des IdP; ``kty`` und ``alg``
  muessen zusammenpassen.
* **``iss``** exakt gleich dem konfigurierten Issuer – sonst waere ein Token
  eines anderen IdP gueltig.
* **``aud``** enthaelt die Client-ID; bei mehreren Empfaengern muss ``azp``
  die Client-ID sein. Sonst liesse sich ein Token einloesen, das fuer eine
  ANDERE Anwendung am selben IdP ausgestellt wurde.
* **``exp``/``nbf``/``iat``** mit kleiner Toleranz fuer Uhrenversatz.
* **``nonce``** gleich der beim Start abgelegten – gegen das Wiedereinspielen
  eines abgefangenen Tokens.
* **Discovery**: der ``issuer`` im Dokument muss der konfigurierte sein,
  alle Endpunkte nur ``https``. TLS wird IMMER geprueft (System-CAs, optional
  zusaetzlich ein hinterlegtes CA-Zertifikat ueber ``mcp_tls``).

WAS DIESES MODUL NICHT TUT
---------------------------
Es stellt **keine** Jarvis-Sitzung aus und kennt keine Freigaben. Es sagt nur:
"dieses Token gehoert zu Konto X". Lokales Konto, Kontosperre, AD-Freigabe,
Lizenz, 2FA und Sitzung entscheidet ``main.py`` – dieselbe Trennung wie bei
``addin_sso.py``. Bewusst ohne Import von
``backend.config``: die Einstellungen kommen als Argument, damit ein Test das
Modul ohne Live-``settings.json`` pruefen kann.

BEFUND MYTHOS 5.2 (2026-11-29), PUNKTE 4 UND 6
------------------------------------------------
* **Kontozuordnung nicht mehr nur ueber den Namen.** Der Name aus dem Token
  (``konto_aus_claims``) bestimmt das Konto, aber das unveraenderliche
  Merkmal ``iss``+``sub`` wird beim ersten ERFOLGREICHEN Einloesen an das
  Konto gebunden (``bindung_pruefen``/``bindung_festschreiben``, Datei
  ``data/oidc_bindungen.json``, nur Hashes). Danach gilt: ein anderes ``sub``
  mit demselben Namen (jemand hat beim IdP den Namen umvergeben) und
  dasselbe ``sub`` mit einem anderen Namen werden abgewiesen. Geloest wird
  eine Bindung nur vom Administrator (IdP-Konto neu angelegt).
* **``email`` nur mit ``email_verified: true``** – eine unbestaetigte Adresse
  kann sich jeder selbst eintragen.
* **Anmeldevorgaenge nicht verdraengbar.** ``Ablage`` fuehrt je Gruppe (die
  Client-Adresse beim Start) ein Kontingent; ist die Ablage voll, faellt der
  aelteste Eintrag der GROESSTEN Gruppe heraus – wer mit vielen ``/start``-
  Aufrufen flutet, verdraengt nur die eigenen Vorgaenge.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import ssl
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse, urlsplit, quote

# Erlaubte Signaturverfahren. NIE "none", NIE HS* (symmetrisch).
ALGORITHMEN = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512")
UHR_TOLERANZ_S = 60
HTTP_FRIST_S = 10.0
MAX_ANTWORT_BYTES = 512 * 1024
DISCOVERY_TTL_S = 3600
JWKS_TTL_S = 3600
JWKS_NEULADEN_ABSTAND_S = 60
VORGANG_TTL_S = 600
SCHEIN_TTL_S = 120
SCHEIN_MAX_VERSUCHE = 3
# Einmal-Code der App-Anmeldung: der Client tauscht ihn sofort nach der
# Rueckkehr ein – zwei Minuten sind reichlich und halten das Fenster klein.
APP_CODE_TTL_S = 120
# Offene Bestaetigung einer App-Anmeldung (Befund Mythos 5.2, N5): der Benutzer
# liest die Seite und klickt – fuenf Minuten, danach von vorn.
APP_FREIGABE_TTL_S = 300
# Wie lange der Eintrag einer IdP-Anmeldung je Browser vorgehalten wird.
IDP_SITZUNG_TTL_S = 24 * 3600
MAX_EINTRAEGE = 2000
# Hoechstzahl offener Eintraege je Gruppe (Client-Adresse beim Start). Grosszuegig,
# weil hinter einem NAT viele Benutzer dieselbe Adresse teilen; entscheidend ist,
# dass bei voller Ablage zuerst die groesste Gruppe Eintraege verliert.
MAX_JE_GRUPPE = 100
# Bindung iss+sub <-> Konto (siehe Modulkopf). Ohne config-Import: Pfad relativ
# zum Repo, ein Test setzt ihn um.
BINDUNG_DATEI = Path(__file__).resolve().parent.parent / "data" / "oidc_bindungen.json"
# Claims, aus denen der Kontoname kommen darf (feste Liste fuer die Maske).
NAMENSCLAIMS = ("preferred_username", "sub", "upn", "email", "samaccountname", "username")
# Erlaubte Zeichen eines Kontonamens NACH der Normierung (sAMAccountName ohne
# die im AD verbotenen Zeichen; kein Leerzeichen, kein Pfadtrenner). Kein ``$``:
# es kennzeichnet im AD Maschinen- und Dienstkonten (Befund Mythos 5.2, Punkt 7).
# NUR ASCII (Befund Mythos 5.2, N10): ``\w`` mit re.UNICODE nahm ``alicé``,
# Vollbreite ``ａlice`` und das kyrillische ``а`` an – Namen, die fuer einen
# Menschen wie ein anderes Konto aussehen und die das AD beim Suchen je nach
# Vergleichsregel einem ANDEREN Konto zuordnen kann. ``\Z`` statt ``$``: ``$``
# trifft auch vor einem abschliessenden Zeilenumbruch.
_KONTO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z", re.ASCII)


class OidcFehler(Exception):
    """Die Anmeldung ueber den IdP ist gescheitert.

    ``code`` ist eine kurze Kennung fuer die Oberflaeche (uebersetzbar),
    die Meldung nennt fuer das Journal, WAS nicht stimmt."""

    def __init__(self, meldung: str, code: str = "token"):
        super().__init__(meldung)
        self.code = code


# ── Hilfen ──────────────────────────────────────────────────────────────────

def _b64url_dekodieren(teil: str) -> bytes:
    teil = (teil or "").strip()
    return base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4))


def _b64url(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


def _ist_https(url: str) -> bool:
    try:
        teile = urlparse(str(url or ""))
    except Exception:  # noqa: BLE001
        return False
    return teile.scheme == "https" and bool(teile.hostname)


def issuer_gleich(a: str, b: str) -> bool:
    """Gleicher Aussteller? Exakt – bis auf die Schreibweise des RECHNERNAMENS.

    OIDC verlangt fuer ``iss`` den exakten Zeichenvergleich. Ein IdP auf DEV
    (2026-11-18) meldet sich im Discovery-Dokument aber klein
    (``https://idp.firma.local/...``) und schreibt ins id_token GROSS
    (``https://IDP.firma.local/...``) – jede Anmeldung scheiterte mit
    "Fremder Aussteller". Der Rechnername ist nach RFC 3986 (3.2.2)
    unabhaengig von Gross-/Kleinschreibung, er bezeichnet denselben Server.
    Deshalb wird NUR er ohne Schreibweise verglichen; Schema, Port, Pfad,
    Abfrage und Fragment bleiben Zeichen fuer Zeichen gleich (ein anderer
    Pfad ist am selben Server ein anderer Aussteller), Anmeldedaten in der
    Adresse und alles ausser https werden abgewiesen.
    """
    a, b = str(a or ""), str(b or "")
    if not a or not b:
        return False
    if a == b:
        return True
    try:
        x, y = urlsplit(a), urlsplit(b)
        x_port, y_port = x.port, y.port
    except ValueError:
        return False
    if x.scheme != "https" or y.scheme != "https":
        return False
    if "@" in x.netloc or "@" in y.netloc or not x.hostname:
        return False
    # urlsplit liefert hostname bereits in Kleinbuchstaben.
    return (x.hostname == y.hostname and x_port == y_port and x.path == y.path
            and x.query == y.query and x.fragment == y.fragment)


def ssl_kontext(ca_cert: str | None) -> ssl.SSLContext:
    """TLS-Kontext fuer alle Abrufe beim IdP – die Pruefung ist IMMER an.

    Ohne hinterlegtes Zertifikat gilt der Systemspeicher (``/etc/ssl/certs``,
    dort liegt auch die Firmen-CA, wenn sie ausgerollt ist). Mit Zertifikat
    derselbe Weg wie bei den MCP-Servern (``mcp_tls``): zusaetzlich vertraut,
    nie ``verify=False``."""
    if str(ca_cert or "").strip():
        from backend import mcp_tls  # noqa: PLC0415
        try:
            ctx = mcp_tls.ssl_kontext(ca_cert)
        except Exception as e:  # noqa: BLE001
            raise OidcFehler("Das hinterlegte CA-Zertifikat des IdP ist nicht "
                             "verwendbar (%s)." % e, "konfiguration") from e
        if ctx is not None:
            return ctx
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _antwort_json(resp) -> dict:
    """JSON einer httpx-Antwort mit Groessendeckel; wirft OidcFehler."""
    roh = resp.content or b""
    if len(roh) > MAX_ANTWORT_BYTES:
        raise OidcFehler("Antwort des IdP ist zu gross (%d Bytes)." % len(roh), "idp")
    try:
        d = json.loads(roh.decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("Antwort des IdP ist kein JSON (HTTP %s)." % resp.status_code,
                         "idp") from e
    if not isinstance(d, dict):
        raise OidcFehler("Antwort des IdP ist kein JSON-Objekt.", "idp")
    return d


def _http_get_json(url: str, ctx: ssl.SSLContext) -> dict:
    if not _ist_https(url):
        raise OidcFehler("Adresse ist nicht https: %s" % url, "konfiguration")
    import httpx  # noqa: PLC0415
    try:
        with httpx.Client(verify=ctx, timeout=HTTP_FRIST_S, follow_redirects=False) as c:
            resp = c.get(url, headers={"Accept": "application/json"})
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("IdP nicht erreichbar (%s: %s)." % (type(e).__name__, e),
                         "nicht_erreichbar") from e
    if resp.status_code != 200:
        raise OidcFehler("IdP antwortet mit HTTP %s auf %s." % (resp.status_code, url), "idp")
    return _antwort_json(resp)


# ── Discovery und Schluessel ────────────────────────────────────────────────

_cache_lock = threading.Lock()
_discovery_cache: dict[str, tuple[float, dict]] = {}
_jwks_cache: dict[str, tuple[float, list]] = {}
_jwks_zuletzt_geladen: dict[str, float] = {}


def discovery_url(issuer: str) -> str:
    return str(issuer or "").rstrip("/") + "/.well-known/openid-configuration"


def pruefe_discovery(doc: dict, issuer: str) -> dict:
    """Prueft ein Discovery-Dokument gegen den konfigurierten Issuer."""
    if not issuer_gleich(doc.get("issuer"), issuer):
        raise OidcFehler("Der Issuer im Discovery-Dokument (%r) weicht vom konfigurierten "
                         "(%r) ab." % (doc.get("issuer"), issuer), "konfiguration")
    for feld in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not _ist_https(doc.get(feld)):
            raise OidcFehler("Discovery-Dokument: %s fehlt oder ist nicht https." % feld,
                             "konfiguration")
    methoden = doc.get("code_challenge_methods_supported")
    if isinstance(methoden, list) and methoden and "S256" not in methoden:
        raise OidcFehler("Der IdP bietet kein PKCE mit S256 an.", "konfiguration")
    return doc


def discovery(issuer: str, ctx: ssl.SSLContext, *, neu: bool = False) -> dict:
    """Discovery-Dokument (zwischengespeichert)."""
    jetzt = time.time()
    with _cache_lock:
        ein = _discovery_cache.get(issuer)
        if ein and not neu and jetzt - ein[0] < DISCOVERY_TTL_S:
            return ein[1]
    doc = pruefe_discovery(_http_get_json(discovery_url(issuer), ctx), issuer)
    with _cache_lock:
        _discovery_cache[issuer] = (jetzt, doc)
    return doc


def jwks(uri: str, ctx: ssl.SSLContext, *, neu: bool = False) -> list:
    """Schluessel des IdP (zwischengespeichert). ``neu`` laedt hoechstens alle
    ``JWKS_NEULADEN_ABSTAND_S`` Sekunden – sonst loeste jedes Token mit
    erfundenem ``kid`` einen Abruf beim IdP aus."""
    jetzt = time.time()
    with _cache_lock:
        ein = _jwks_cache.get(uri)
        frisch = ein and jetzt - ein[0] < JWKS_TTL_S
        darf_neu = jetzt - _jwks_zuletzt_geladen.get(uri, 0.0) >= JWKS_NEULADEN_ABSTAND_S
        if ein and frisch and not (neu and darf_neu):
            return ein[1]
        if ein and neu and not darf_neu:
            return ein[1]
        _jwks_zuletzt_geladen[uri] = jetzt
    d = _http_get_json(uri, ctx)
    schluessel = d.get("keys")
    if not isinstance(schluessel, list):
        raise OidcFehler("JWKS des IdP enthaelt keine Schluesselliste.", "idp")
    with _cache_lock:
        _jwks_cache[uri] = (jetzt, schluessel)
    return schluessel


def caches_leeren() -> None:
    """Nach einer Konfigurationsaenderung: nichts Altes weiterverwenden."""
    with _cache_lock:
        _discovery_cache.clear()
        _jwks_cache.clear()
        _jwks_zuletzt_geladen.clear()


# ── PKCE und Weiterleitung ──────────────────────────────────────────────────

def pkce_paar() -> tuple[str, str]:
    """(verifier, challenge) nach RFC 7636, Verfahren S256."""
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def autorisierungs_url(doc: dict, client_id: str, redirect_uri: str, state: str,
                       nonce: str, challenge: str, scope: str = "openid profile",
                       prompt: str = "") -> str:
    """``prompt="login"`` verlangt vom IdP eine NEUE Anmeldung, auch wenn er
    noch eine Sitzung hat (OIDC Core 3.1.2.1) – siehe ``oidc_start``."""
    ziel = str(doc["authorization_endpoint"])
    werte = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if prompt:
        werte["prompt"] = prompt
    param = urlencode(werte, quote_via=quote)
    return ziel + ("&" if "?" in ziel else "?") + param


def code_tauschen(doc: dict, client_id: str, client_secret: str, code: str,
                  redirect_uri: str, verifier: str, ctx: ssl.SSLContext) -> str:
    """Nur das ``id_token`` – siehe ``code_tauschen_voll``."""
    return code_tauschen_voll(doc, client_id, client_secret, code, redirect_uri,
                              verifier, ctx)["id_token"]


def code_tauschen_voll(doc: dict, client_id: str, client_secret: str, code: str,
                       redirect_uri: str, verifier: str, ctx: ssl.SSLContext) -> dict:
    """Tauscht den Code gegen ``id_token`` und ``access_token`` (vertraulicher
    Client). Rueckgabe ``{"id_token": str, "access_token": str}`` – das
    Access-Token ist leer, wenn der IdP keines liefert; gebraucht wird es nur
    fuer ``userinfo`` (Zugangsdaten aus dem IdP).

    Client-Authentisierung: ``client_secret_basic``, ausser der IdP nennt nur
    ``client_secret_post``. Keine Weiterleitungen – eine Umleitung des
    Token-Endpunkts truege den Code samt Geheimnis an ein anderes Ziel."""
    import httpx  # noqa: PLC0415
    url = str(doc.get("token_endpoint") or "")
    if not _ist_https(url):
        raise OidcFehler("Token-Endpunkt ist nicht https.", "konfiguration")
    daten = {"grant_type": "authorization_code", "code": code,
             "redirect_uri": redirect_uri, "code_verifier": verifier}
    methoden = doc.get("token_endpoint_auth_methods_supported")
    nur_post = (isinstance(methoden, list) and "client_secret_basic" not in methoden
                and "client_secret_post" in methoden)
    kopf = {"Accept": "application/json"}
    if nur_post:
        daten.update({"client_id": client_id, "client_secret": client_secret})
    else:
        # RFC 6749 2.3.1: beide Teile vor dem Base64 URL-kodieren.
        roh = "%s:%s" % (quote(client_id, safe=""), quote(client_secret, safe=""))
        kopf["Authorization"] = "Basic " + base64.b64encode(roh.encode("utf-8")).decode("ascii")
    try:
        with httpx.Client(verify=ctx, timeout=HTTP_FRIST_S, follow_redirects=False) as c:
            resp = c.post(url, data=daten, headers=kopf)
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("Token-Endpunkt nicht erreichbar (%s)." % type(e).__name__,
                         "nicht_erreichbar") from e
    d = _antwort_json(resp)
    if resp.status_code != 200:
        # Nur Fehlerkennung und -text des IdP, nie die Anfrage (enthaelt Geheimnis).
        raise OidcFehler("Token-Endpunkt lehnt ab (HTTP %s: %s %s)." % (
            resp.status_code, str(d.get("error") or "")[:60],
            str(d.get("error_description") or "")[:200]), "idp")
    tok = d.get("id_token")
    if not isinstance(tok, str) or tok.count(".") != 2:
        raise OidcFehler("Der IdP hat kein id_token geliefert.", "idp")
    zugang = d.get("access_token")
    return {"id_token": tok, "access_token": zugang if isinstance(zugang, str) else ""}


def userinfo(doc: dict, access_token: str, ctx: ssl.SSLContext, sub: str) -> dict:
    """Claims vom userinfo-Endpunkt (OIDC Core 5.3).

    **``sub`` muss dem des gepruefte id_token gleichen** (OIDC Core 5.3.2) –
    sonst koennte eine untergeschobene Antwort die Claims eines anderen
    Benutzers liefern. Ohne ``sub`` im id_token gibt es keine Antwort ({}).
    Wie beim Token-Endpunkt: nur https, keine Weiterleitungen (das
    Access-Token ginge sonst an ein anderes Ziel). Eine signierte Antwort
    (``application/jwt``) wird nicht ausgewertet – sie waere ohne eigene
    Pruefung nicht vertrauenswuerdiger als keine."""
    url = str(doc.get("userinfo_endpoint") or "")
    if not url or not access_token or not sub:
        return {}
    if not _ist_https(url):
        raise OidcFehler("userinfo-Endpunkt ist nicht https.", "konfiguration")
    import httpx  # noqa: PLC0415
    try:
        with httpx.Client(verify=ctx, timeout=HTTP_FRIST_S, follow_redirects=False) as c:
            resp = c.get(url, headers={"Accept": "application/json",
                                       "Authorization": "Bearer " + access_token})
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("userinfo nicht erreichbar (%s)." % type(e).__name__,
                         "nicht_erreichbar") from e
    if resp.status_code != 200:
        raise OidcFehler("userinfo antwortet mit HTTP %s." % resp.status_code, "idp")
    d = _antwort_json(resp)
    if str(d.get("sub") or "") != sub:
        raise OidcFehler("userinfo gehoert zu einem anderen Benutzer (sub).", "token")
    return d


# ── Zugangsdaten aus dem IdP (Betreiber 2026-11-18) ─────────────────────────
#
# Persoenliche Zugaenge liegen NICHT auf dem Jarvis-Server (Schalter
# "Persoenliche Zugaenge erlauben" aus bzw. Kachel-Anmeldung bei SAP/VEMAS).
# Statt sie bei jeder Anmeldung einzutippen, pflegt der Betreiber sie im IdP;
# der liefert sie als Claims mit. Jarvis meldet damit fuer die SITZUNG an
# (Arbeitsspeicher, endet mit dem Abmelden) – geschrieben wird nichts.
# Die Namen sind fest vereinbart; Werte erscheinen nie in einem Protokoll.
ZUGANGSCLAIMS = {"jira": "jira_pat", "confluence": "confluence_pat",
                 "sap": "sap_pwd", "vemas": "vemas_pwd"}
MAX_ZUGANG_LAENGE = 4096


def zugaenge_aus_claims(claims: Any) -> dict[str, str]:
    """``{system: wert}`` fuer jeden vorhandenen, brauchbaren Zugangs-Claim.

    Brauchbar = nicht leere Zeichenkette ohne Zeilenumbruch, hoechstens
    ``MAX_ZUGANG_LAENGE`` Zeichen. Der Wert bleibt UNVERAENDERT (ein Kennwort
    darf mit einem Leerzeichen enden); alles andere wird still uebergangen –
    der Benutzer meldet sich dann wie bisher im zweiten Schritt an."""
    aus: dict[str, str] = {}
    if not isinstance(claims, dict):
        return aus
    for system, claim in ZUGANGSCLAIMS.items():
        wert = claims.get(claim)
        if (isinstance(wert, str) and wert.strip() and len(wert) <= MAX_ZUGANG_LAENGE
                and "\n" not in wert and "\r" not in wert):
            aus[system] = wert
    return aus


# ── Token-Pruefung ──────────────────────────────────────────────────────────

def _int_aus_b64(wert: str) -> int:
    return int.from_bytes(_b64url_dekodieren(wert), "big")


def _oeffentlicher_schluessel(jwk: dict, alg: str):
    """JWK -> cryptography-Schluessel; wirft OidcFehler bei unpassendem Typ."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa  # noqa: PLC0415
    kty = str(jwk.get("kty") or "")
    if alg[:2] in ("RS", "PS"):
        if kty != "RSA":
            raise OidcFehler("Schluesseltyp %r passt nicht zu %s." % (kty, alg))
        return rsa.RSAPublicNumbers(_int_aus_b64(jwk["e"]), _int_aus_b64(jwk["n"])).public_key()
    if alg[:2] == "ES":
        kurven = {"ES256": ("P-256", ec.SECP256R1()), "ES384": ("P-384", ec.SECP384R1()),
                  "ES512": ("P-521", ec.SECP521R1())}
        name, kurve = kurven[alg]
        if kty != "EC" or str(jwk.get("crv") or "") != name:
            raise OidcFehler("Schluessel %r/%r passt nicht zu %s." % (kty, jwk.get("crv"), alg))
        return ec.EllipticCurvePublicNumbers(_int_aus_b64(jwk["x"]), _int_aus_b64(jwk["y"]),
                                             kurve).public_key()
    raise OidcFehler("Signaturverfahren %s nicht unterstuetzt." % alg)


def _signatur_pruefen(alg: str, schluessel, signiert: bytes, signatur: bytes) -> bool:
    from cryptography.hazmat.primitives import hashes  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ec, padding, utils  # noqa: PLC0415
    hashfn = {"256": hashes.SHA256, "384": hashes.SHA384, "512": hashes.SHA512}[alg[2:]]()
    try:
        if alg.startswith("RS"):
            schluessel.verify(signatur, signiert, padding.PKCS1v15(), hashfn)
        elif alg.startswith("PS"):
            schluessel.verify(signatur, signiert,
                              padding.PSS(mgf=padding.MGF1(hashfn),
                                          salt_length=hashfn.digest_size), hashfn)
        else:
            # JWS-ES: r||s mit fester Laenge, cryptography erwartet DER.
            n = len(signatur) // 2
            if n == 0 or len(signatur) % 2:
                return False
            der = utils.encode_dss_signature(int.from_bytes(signatur[:n], "big"),
                                             int.from_bytes(signatur[n:], "big"))
            schluessel.verify(der, signiert, ec.ECDSA(hashfn))
        return True
    except Exception:  # noqa: BLE001
        return False


def _passende_schluessel(alle: list, kid: str, alg: str) -> list:
    """Kandidaten: mit ``kid`` genau die passenden; ohne ``kid`` alle zur
    Signatur geeigneten. ``use`` (falls gesetzt) muss ``sig`` sein, ``alg``
    (falls gesetzt) muss gleich sein."""
    treffer = []
    for k in alle if isinstance(alle, list) else []:
        if not isinstance(k, dict):
            continue
        if k.get("use") not in (None, "sig"):
            continue
        if k.get("alg") not in (None, alg):
            continue
        if kid and str(k.get("kid") or "") != kid:
            continue
        treffer.append(k)
    return treffer


def zerlegen(token: str) -> tuple[dict, dict, bytes, bytes]:
    """(kopf, rumpf, signierter Teil, Signatur); wirft OidcFehler."""
    teile = str(token or "").strip().split(".")
    if len(teile) != 3:
        raise OidcFehler("Das id_token hat nicht die Form eines JWT (drei Teile).")
    try:
        kopf = json.loads(_b64url_dekodieren(teile[0]))
        rumpf = json.loads(_b64url_dekodieren(teile[1]))
        signatur = _b64url_dekodieren(teile[2])
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("Das id_token laesst sich nicht dekodieren.") from e
    if not isinstance(kopf, dict) or not isinstance(rumpf, dict):
        raise OidcFehler("Das id_token ist kein JSON-Objekt.")
    return kopf, rumpf, (teile[0] + "." + teile[1]).encode("ascii"), signatur


def pruefe_id_token(token: str, schluessel: list, *, issuer: str, client_id: str,
                    nonce: str, jetzt: float | None = None) -> dict:
    """Prueft das ``id_token`` vollstaendig und liefert die Claims.

    ``schluessel`` ist die JWKS-Liste. Wirft ``OidcFehler`` mit einem Text, der
    sagt, WAS nicht stimmt."""
    kopf, rumpf, signiert, signatur = zerlegen(token)
    alg = str(kopf.get("alg") or "")
    if alg not in ALGORITHMEN:
        raise OidcFehler("Unerlaubtes Signaturverfahren (alg=%r)." % alg)
    if kopf.get("crit"):
        raise OidcFehler("Das id_token verlangt unbekannte Erweiterungen (crit).")
    kid = str(kopf.get("kid") or "")
    kandidaten = _passende_schluessel(schluessel, kid, alg)
    if not kandidaten:
        raise OidcFehler("Kein passender Schluessel des IdP (kid=%r)." % kid, "schluessel")
    gueltig = False
    for k in kandidaten:
        try:
            pub = _oeffentlicher_schluessel(k, alg)
        except OidcFehler:
            continue
        except Exception:  # noqa: BLE001
            continue
        if _signatur_pruefen(alg, pub, signiert, signatur):
            gueltig = True
            break
    if not gueltig:
        raise OidcFehler("Die Signatur des id_token ist ungueltig.")

    if not issuer_gleich(rumpf.get("iss"), issuer):
        raise OidcFehler("Fremder Aussteller (iss=%r)." % rumpf.get("iss"))
    aud = rumpf.get("aud")
    empfaenger = aud if isinstance(aud, list) else [aud]
    if not client_id or client_id not in empfaenger:
        raise OidcFehler("Das id_token ist fuer eine andere Anwendung ausgestellt (aud).")
    if len(empfaenger) > 1 and rumpf.get("azp") != client_id:
        raise OidcFehler("Mehrere Empfaenger, aber azp ist nicht diese Anwendung.")
    if "azp" in rumpf and rumpf.get("azp") != client_id:
        raise OidcFehler("azp ist nicht diese Anwendung.")

    t = time.time() if jetzt is None else float(jetzt)
    exp = rumpf.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool):
        raise OidcFehler("Das id_token hat keine Ablaufzeit (exp).")
    if t > exp + UHR_TOLERANZ_S:
        raise OidcFehler("Das id_token ist abgelaufen.")
    nbf = rumpf.get("nbf")
    if isinstance(nbf, (int, float)) and not isinstance(nbf, bool) and t + UHR_TOLERANZ_S < nbf:
        raise OidcFehler("Das id_token ist noch nicht gueltig (nbf).")
    iat = rumpf.get("iat")
    if isinstance(iat, (int, float)) and not isinstance(iat, bool) and t + UHR_TOLERANZ_S < iat:
        raise OidcFehler("Das id_token stammt aus der Zukunft (iat).")
    if not nonce or not secrets.compare_digest(str(rumpf.get("nonce") or ""), nonce):
        raise OidcFehler("Die nonce des id_token passt nicht zum Anmeldevorgang.")
    return rumpf


def domaenen_aus(ad_domain: str, zusatz: str = "") -> set[str]:
    """Erlaubte Domaenenangaben im Namen: die AD-Domaene, ihr erstes Glied
    (NetBIOS-Kurzform, ``firma`` zu ``firma.local``) und zusaetzlich
    eingetragene UPN-Suffixe (Komma/Zeile getrennt)."""
    erg: set[str] = set()
    d = str(ad_domain or "").strip().lower()
    if d:
        erg.add(d)
        erg.add(d.split(".")[0])
    for teil in re.split(r"[,\s]+", str(zusatz or "")):
        teil = teil.strip().lower().lstrip("@")
        if teil:
            erg.add(teil)
    return erg


def konto_aus_claims(claims: dict, claim: str, erlaubte_domaenen: set[str]) -> str:
    """Blosser, kleingeschriebener Kontoname aus dem gewaehlten Claim.

    ``name``, ``name@domaene`` und ``DOMAENE\\name`` werden angenommen – die
    Domaene muss aber zu ``erlaubte_domaenen`` gehoeren (sonst koennte ein
    Konto einer fremden Domaene mit gleichem Kurznamen die Identitaet eines
    eigenen Benutzers uebernehmen). Normiert wird wie bei der Kennwort-
    anmeldung (``benutzername.norm_login``)."""
    if claim not in NAMENSCLAIMS:
        raise OidcFehler("Namensclaim %r ist nicht zugelassen." % claim, "konfiguration")
    roh = claims.get(claim)
    if not isinstance(roh, str) or not roh.strip():
        raise OidcFehler("Das id_token enthaelt keinen Namen im Claim %r." % claim, "name")
    # Eine E-Mail-Adresse traegt beim IdP oft der Benutzer selbst ein; ohne
    # Bestaetigung (``email_verified`` streng true, kein "true"-Text) ist sie
    # kein Beleg fuer das Konto (Befund Mythos 5.2, Punkt 4).
    if claim == "email" and claims.get("email_verified") is not True:
        raise OidcFehler("Der Claim 'email' ist nicht bestaetigt (email_verified fehlt oder "
                         "ist nicht true) – fuer die Zuordnung upn/preferred_username "
                         "verwenden.", "name")
    roh = roh.strip()
    if "\\" in roh:
        dom, _, name = roh.partition("\\")
        if "\\" in name or dom.strip().lower() not in erlaubte_domaenen:
            raise OidcFehler("Fremde Domaene im Namen (%r)." % roh, "name")
    elif "@" in roh:
        name, _, dom = roh.rpartition("@")
        if "@" in name or dom.strip().lower() not in erlaubte_domaenen:
            raise OidcFehler("Fremde Domaene im Namen (%r)." % roh, "name")
    else:
        name = roh
    try:
        from backend.benutzername import norm_login  # noqa: PLC0415
    except ImportError:  # Pruefstand ohne Paket
        def norm_login(n):  # type: ignore[no-redef]
            return (n or "").split("@")[0].split("\\")[-1].strip().lower()
    konto = norm_login(name)
    # Maschinen- und Dienstkonten (``PC01$``, gMSA ``svc$``) sind keine Menschen
    # und bekommen nie eine Sitzung (Befund Mythos 5.2, Punkt 7). Eigene Pruefung
    # VOR dem Zeichensatz, damit das Journal den Grund nennt.
    if konto.endswith("$"):
        raise OidcFehler("Maschinenkonto im id_token (%r) – nur Personenkonten "
                         "werden zugeordnet." % roh, "name")
    if not _KONTO_RE.match(konto):
        raise OidcFehler("Unzulaessiger Kontoname im id_token (%r) – erlaubt sind nur "
                         "ASCII-Buchstaben, Ziffern, '.', '_' und '-'." % roh, "name")
    return konto


# ── Kurzlebige Ablagen (Vorgaenge und Einloese-Scheine) ─────────────────────

class Ablage:
    """Einmal-Eintraege mit Laufzeit, nur im Speicher.

    Ein Neustart verwirft laufende Anmeldungen – der Benutzer klickt dann
    erneut. Obergrenze, damit ein Angreifer mit vielen ``/start``-Aufrufen den
    Speicher nicht fuellt (die aeltesten fallen zuerst heraus)."""

    def __init__(self, ttl_s: int, max_eintraege: int = MAX_EINTRAEGE,
                 max_je_gruppe: int = MAX_JE_GRUPPE):
        self.ttl_s = ttl_s
        self.max = max_eintraege
        self.max_gruppe = max_je_gruppe
        self._d: dict[str, tuple[float, dict]] = {}
        # Schluessel -> Gruppe (nur fuer Eintraege, die mit Gruppe angelegt wurden)
        self._gruppe: dict[str, str] = {}
        self._lock = threading.Lock()

    def _weg(self, k: str) -> None:
        self._d.pop(k, None)
        self._gruppe.pop(k, None)

    def _aeltester(self, gruppe: str | None) -> str:
        kand = [k for k in self._d if gruppe is None or self._gruppe.get(k, "") == gruppe]
        return min(kand, key=lambda k: self._d[k][0])

    def _aufraeumen(self, jetzt: float, gruppe: str) -> None:
        for k in [k for k, (t, _) in self._d.items() if jetzt - t > self.ttl_s]:
            self._weg(k)
        # Kontingent der eigenen Gruppe: wer viele Vorgaenge anlegt, verliert
        # zuerst seine eigenen aeltesten.
        if gruppe:
            while sum(1 for g in self._gruppe.values() if g == gruppe) >= self.max_gruppe:
                self._weg(self._aeltester(gruppe))
        # Volle Ablage: der aelteste Eintrag der GROESSTEN Gruppe faellt heraus
        # (Befund Mythos 5.2, Punkt 6 – vorher der global aelteste, also ein
        # fremder, laufender Anmeldevorgang). Eintraege ohne Gruppe zaehlen
        # gemeinsam als Gruppe "".
        while len(self._d) >= self.max:
            zahl: dict[str, int] = {}
            for k in self._d:
                g = self._gruppe.get(k, "")
                zahl[g] = zahl.get(g, 0) + 1
            groesste = max(zahl, key=lambda g: zahl[g])
            self._weg(self._aeltester(groesste))

    def neu(self, daten: dict, gruppe: str = "") -> str:
        """Eintrag anlegen. ``gruppe``: wer ihn veranlasst hat (Client-Adresse)."""
        schluessel = secrets.token_urlsafe(32)
        jetzt = time.time()
        gruppe = str(gruppe or "")
        with self._lock:
            self._aufraeumen(jetzt, gruppe)
            self._d[schluessel] = (jetzt, dict(daten))
            if gruppe:
                self._gruppe[schluessel] = gruppe
        return schluessel

    def lesen(self, schluessel: str) -> dict | None:
        with self._lock:
            ein = self._d.get(str(schluessel or ""))
            if not ein:
                return None
            if time.time() - ein[0] > self.ttl_s:
                self._weg(schluessel)
                return None
            return dict(ein[1])

    def nehmen(self, schluessel: str) -> dict | None:
        """Lesen UND entfernen – ein zweiter Aufruf liefert None."""
        with self._lock:
            ein = self._d.pop(str(schluessel or ""), None)
            self._gruppe.pop(str(schluessel or ""), None)
        if not ein or time.time() - ein[0] > self.ttl_s:
            return None
        return dict(ein[1])

    def fehlversuch(self, schluessel: str, maximal: int) -> int:
        """Zaehlt einen Fehlversuch; ab ``maximal`` ist der Eintrag verbraucht.
        Liefert die verbleibenden Versuche."""
        with self._lock:
            ein = self._d.get(str(schluessel or ""))
            if not ein:
                return 0
            t, daten = ein
            n = int(daten.get("versuche", 0)) + 1
            if n >= maximal:
                self._weg(schluessel)
                return 0
            daten = dict(daten, versuche=n)
            self._d[schluessel] = (t, daten)
            return maximal - n


VORGAENGE = Ablage(VORGANG_TTL_S)
SCHEINE = Ablage(SCHEIN_TTL_S)
# Einmal-Codes der App-Anmeldung (siehe "Anmeldung aus den Clients" unten).
APP_CODES = Ablage(APP_CODE_TTL_S)
# Bestaetigte App-Anmeldungen warten hier auf den Klick (N5); Schluessel steht
# nur im Cookie des Browsers, in dem die Anmeldung lief.
APP_FREIGABEN = Ablage(APP_FREIGABE_TTL_S)
# Je Browser, der sich ueber den IdP angemeldet hat: das Konto. Schluessel steht im Sitzungs-Cookie ``__Host-jarvis_idp`` (main.py).
IDP_SITZUNGEN = Ablage(IDP_SITZUNG_TTL_S)


# ── Bindung iss+sub <-> Konto (Befund Mythos 5.2, Punkt 4) ───────────────────
#
# Gespeichert werden nur Hashes: ``konto -> {sha256(issuer): {"sub":
# sha256(issuer|sub), "seit", "zuletzt"}}``. Je Issuer eine eigene Bindung –
# ein Wechsel des IdP bindet beim ersten Einloesen neu, statt alle Konten zu
# sperren. **Wer die Datei beschreiben kann, loest die Bindung eines fremden
# Kontos** – deshalb steht sie in den Sperrlisten der Sandbox wie
# ``addin_links.json``.

_BINDUNG_LOCK = threading.Lock()


def _iss_norm(issuer: str) -> str:
    return str(issuer or "").strip().rstrip("/").lower()


def anker(issuer: str, sub: Any) -> str:
    """Hash des unveraenderlichen Merkmals – ``""``, wenn ``sub`` fehlt."""
    s = sub if isinstance(sub, str) else ""
    if not s.strip():
        return ""
    return hashlib.sha256(("%s|%s" % (_iss_norm(issuer), s)).encode("utf-8")).hexdigest()


def _iss_schluessel(issuer: str) -> str:
    return hashlib.sha256(_iss_norm(issuer).encode("utf-8")).hexdigest()[:32]


def _bindungen_laden() -> dict:
    """Fail-closed: eine unlesbare Datei wirft (``OidcFehler``), statt als
    "keine Bindungen" zu gelten – sonst loeste eine beschaedigte Datei alle."""
    try:
        if not BINDUNG_DATEI.exists():
            return {}
        daten = json.loads(BINDUNG_DATEI.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise OidcFehler("Bindungen nicht lesbar (%s)." % type(e).__name__, "pruefung") from e
    if not isinstance(daten, dict):
        raise OidcFehler("Bindungen nicht lesbar (kein Objekt).", "pruefung")
    return daten


def _bindungen_speichern(daten: dict) -> None:
    BINDUNG_DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = BINDUNG_DATEI.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(daten, f, indent=1, sort_keys=True)
    os.replace(tmp, BINDUNG_DATEI)


def _bindung_urteil(daten: dict, konto: str, iss_k: str, ank: str) -> str:
    eigen = ((daten.get(konto) or {}).get(iss_k) or {}).get("sub")
    if eigen:
        return "ok" if secrets.compare_digest(str(eigen), ank) else "anderes_sub"
    for k, v in daten.items():
        if k != konto and isinstance(v, dict) \
                and secrets.compare_digest(str((v.get(iss_k) or {}).get("sub") or ""), ank):
            return "anderes_konto"
    return "neu"


def bindung_pruefen(konto: str, issuer: str, ank: str) -> str:
    """``ok`` (gebunden, passt), ``neu`` (noch keine Bindung), ``anderes_sub``
    (Konto gehoert einem anderen IdP-Konto), ``anderes_konto`` (dieses
    IdP-Konto ist schon an ein anderes Jarvis-Konto gebunden). Ohne Anker
    (kein ``sub``) wirft es – ein Token ohne ``sub`` ist nach OIDC Core ungueltig."""
    if not ank:
        raise OidcFehler("Das id_token enthaelt kein 'sub'.", "token")
    with _BINDUNG_LOCK:
        return _bindung_urteil(_bindungen_laden(), konto, _iss_schluessel(issuer), ank)


def bindung_festschreiben(konto: str, issuer: str, ank: str, *, neu_erlaubt: bool = True) -> str:
    """Wie ``bindung_pruefen``, legt bei ``neu`` die Bindung an und schreibt bei
    ``ok`` den Zeitpunkt fort – beides unter EINER Sperre (zwei gleichzeitige
    Erstanmeldungen koennen nicht beide binden).

    ``neu_erlaubt=False``: eine ERSTE Bindung wird nicht angelegt, sondern als
    ``neu_ungeprueft`` abgewiesen. So greift der AD-Abgleich (``ad_merkmal_*``)
    auch dann, wenn der Callback noch eine Bindung sah, die ein Administrator
    bis zum Einloesen geloest hat (Befund Mythos 5.2, N10)."""
    if not ank:
        raise OidcFehler("Das id_token enthaelt kein 'sub'.", "token")
    iss_k = _iss_schluessel(issuer)
    with _BINDUNG_LOCK:
        daten = _bindungen_laden()
        urteil = _bindung_urteil(daten, konto, iss_k, ank)
        if urteil == "neu" and not neu_erlaubt:
            return "neu_ungeprueft"
        if urteil not in ("ok", "neu"):
            return urteil
        jetzt = int(time.time())
        eintrag = dict((daten.get(konto) or {}).get(iss_k) or {"sub": ank, "seit": jetzt})
        eintrag["zuletzt"] = jetzt
        daten.setdefault(konto, {})[iss_k] = eintrag
        try:
            _bindungen_speichern(daten)
        except OSError as e:
            if urteil == "neu":
                raise OidcFehler("Bindung nicht speicherbar (%s)." % e, "pruefung") from e
        return urteil


def bindung_loesen(konto: str) -> int:
    """Alle Bindungen eines Kontos entfernen (Administrator, IdP-Konto neu
    angelegt). Liefert die Zahl der entfernten Issuer-Eintraege."""
    with _BINDUNG_LOCK:
        daten = _bindungen_laden()
        weg = daten.pop(konto, None)
        if weg is None:
            return 0
        _bindungen_speichern(daten)
        return len(weg) if isinstance(weg, dict) else 1


def bindungen_uebersicht() -> list[dict]:
    """Gebundene Konten fuer die Verwaltung – ohne Hashes."""
    with _BINDUNG_LOCK:
        daten = _bindungen_laden()
    raus = []
    for konto, v in daten.items():
        if not isinstance(v, dict):
            continue
        zeiten = [e for e in v.values() if isinstance(e, dict)]
        raus.append({"konto": konto,
                     "seit": min((int(e.get("seit") or 0) for e in zeiten), default=0),
                     "zuletzt": max((int(e.get("zuletzt") or 0) for e in zeiten), default=0)})
    raus.sort(key=lambda e: e["konto"])
    return raus


# ── Erstbindung gegen das AD (Befund Mythos 5.2, N10) ──────────────────
# Ohne Abgleich entsteht die erste Bindung iss+sub allein ueber den NAMEN: wer
# beim IdP ein Konto mit dem Namen eines Jarvis-Benutzers bekommt, der sich
# noch nie per IdP angemeldet hat, bindet es an sich. Schickt der IdP das
# unveraenderliche AD-Merkmal des Kontos mit (objectGUID oder objectSid, per
# Mapper als Claim – Einstellung ``oidc_ad_claim``), vergleicht der Callback
# es bei der ERSTbindung mit dem Merkmal, das das AD zum Kontonamen liefert.
# Ohne Einstellung bleibt es beim Namen (der IdP liefert das Merkmal bisher
# nicht, gemessen DEV und ECHT 2026-11-30).
#
# Formen im Claim: GUID als Text (``xxxxxxxx-xxxx-…``, auch mit {}), SID als
# Text (``S-1-5-21-…``) oder das Rohformat des AD Base64-kodiert (16 Byte =
# GUID, sonst SID). Die GUID-Textform ist die von Windows (``bytes_le``).

AD_CLAIM_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}\Z", re.ASCII)
_GUID_RE = re.compile(r"^\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?\Z", re.ASCII)
_SID_RE = re.compile(r"^S-1-\d{1,15}(-\d{1,10}){1,15}\Z", re.ASCII)


def _sid_aus_bytes(b: bytes) -> str:
    """Binaerform einer SID als ``S-1-…`` – ``""``, wenn sie nicht stimmt."""
    if len(b) < 8 or b[0] != 1:
        return ""
    anzahl = b[1]
    if anzahl < 1 or len(b) != 8 + 4 * anzahl:
        return ""
    autoritaet = int.from_bytes(b[2:8], "big")
    unter = [str(int.from_bytes(b[8 + 4 * i:12 + 4 * i], "little")) for i in range(anzahl)]
    return "S-1-%d%s" % (autoritaet, "".join("-" + u for u in unter))


def ad_merkmal_normieren(wert: Any) -> tuple[str, str]:
    """``("guid", "<klein, mit Bindestrichen>")`` oder ``("sid", "S-1-…")``.
    ``("", "")``, wenn der Wert keine der Formen hat – der Aufrufer weist ab."""
    if isinstance(wert, (bytes, bytearray)):
        b = bytes(wert)
        if len(b) == 16:
            return "guid", str(uuid.UUID(bytes_le=b))
        sid = _sid_aus_bytes(b)
        return ("sid", sid) if sid else ("", "")
    if not isinstance(wert, str):
        return "", ""
    w = wert.strip()
    if _GUID_RE.match(w):
        return "guid", str(uuid.UUID(w.strip("{}")))
    if _SID_RE.match(w.upper()):
        return "sid", w.upper()
    if not w or len(w) > 200:
        return "", ""
    # Base64, auch in der URL-sicheren Form (- und _); GUID-Text ist oben schon raus.
    w = w.replace("-", "+").replace("_", "/")
    try:
        roh = base64.b64decode(w + "=" * (-len(w) % 4), validate=True)
    except (ValueError, TypeError):
        return "", ""
    return ad_merkmal_normieren(roh) if roh else ("", "")


def ad_merkmal_passt(claim_wert: Any, ad_guid: Any, ad_sid: Any) -> bool:
    """Passt das Merkmal aus dem Claim zu objectGUID/objectSid des AD-Kontos?
    Unlesbar oder leer auf einer Seite = passt NICHT (fail-closed)."""
    art, wert = ad_merkmal_normieren(claim_wert)
    if not art:
        return False
    # GUID- und SID-Text koennen nie gleich sein; ein leerer Gegenwert passt nie.
    return secrets.compare_digest(ad_merkmal_normieren(ad_guid if art == "guid" else ad_sid)[1], wert)


def browser_bindung() -> tuple[str, str]:
    """(Wert fuer das Cookie, Hash fuer die Ablage)."""
    wert = secrets.token_urlsafe(32)
    return wert, hashlib.sha256(wert.encode("ascii")).hexdigest()


def bindung_passt(cookie_wert: str, erwarteter_hash: str) -> bool:
    if not cookie_wert or not erwarteter_hash:
        return False
    ist = hashlib.sha256(str(cookie_wert).encode("utf-8", "replace")).hexdigest()
    return secrets.compare_digest(ist, str(erwarteter_hash))


def verbindung_testen(issuer: str, ca_cert: str | None) -> dict[str, Any]:
    """Fuer den Knopf "Verbindung testen": Discovery und JWKS abrufen.

    Liefert nur Angaben ohne Schutzbedarf (Endpunkte, Algorithmen, Anzahl
    Schluessel)."""
    ctx = ssl_kontext(ca_cert)
    doc = discovery(issuer, ctx, neu=True)
    keys = jwks(str(doc["jwks_uri"]), ctx, neu=True)
    algs = doc.get("id_token_signing_alg_values_supported") or []
    return {
        "issuer": doc.get("issuer"),
        "authorization_endpoint": doc.get("authorization_endpoint"),
        "token_endpoint": doc.get("token_endpoint"),
        "algorithmen": [a for a in algs if isinstance(a, str)][:10],
        "algorithmen_erlaubt": any(a in ALGORITHMEN for a in algs) if algs else None,
        "pkce": doc.get("code_challenge_methods_supported"),
        "schluessel": len(keys),
    }


# ── Anmeldung aus den Clients (Outlook, Excel, Browser-Erweiterung, AI-Maus) ──
#
# WARUM (2026-11-27): Die Clients halten ein Bearer-Token, kein Cookie der
# Weboberflaeche. Der IdP kennt nur EINEN Client – Jarvis selbst mit seiner
# Rueckkehradresse –, also bleibt die Registrierung beim IdP unveraendert:
# Jarvis fuehrt die Anmeldung wie im Portal durch und gibt am Ende statt eines
# Cookies einen EINMAL-CODE an den Client zurueck (RFC 8252, "native Apps").
#
# WOHIN der Code geht, entscheidet NICHT der Aufrufer frei, sondern die Art:
#   outlook/excel  -> <ursprung>/addin/idp-fertig.html (Office-Dialog, messageParent)
#   browser        -> identity.getRedirectURL() der Erweiterung (chromiumapp.org /
#                     extensions.allizom.org) – landet nur in DER Erweiterung
#   ai-maus        -> http://127.0.0.1:<port>/… bzw. [::1] (Loopback des Rechners)
# Eine freie https-Adresse ist bewusst NICHT erlaubt: wer einen Link mit seiner
# eigenen Adresse verschickt, bekaeme sonst den Code des Opfers.
#
# DER CODE ALLEIN NUETZT NICHTS: er ist per PKCE an den Client gebunden, der
# die Anmeldung begonnen hat (``challenge`` beim Start, ``verifier`` beim
# Einloesen). Ein mitgelesener Code (Protokoll, Browserverlauf) ist damit
# wertlos – und nach zwei Minuten ohnehin verfallen.

APP_ARTEN = ("outlook", "excel", "browser", "ai-maus")
# Arten, deren Rueckkehr NICHT der Server bestimmt (Befund Mythos 5.2, N5):
# ein Loopback-Port gehoert irgendeinem Benutzer des Rechners (Terminalserver),
# eine Erweiterung irgendeinem Profil. Hier stellt der Server den Code erst
# nach einem Klick auf einer Bestaetigungsseite aus ("<Client> meldet sich als
# <Konto> an") – ein zugeschickter Start-Link allein reicht nicht mehr. Outlook
# und Excel brauchen das nicht: ihre Fertigseite liegt auf dem Server selbst.
APP_ARTEN_MIT_BESTAETIGUNG = ("browser", "ai-maus")
# Fertigseite der Office-Add-ins (relativ zum Ursprung der Rueckkehr).
OFFICE_FERTIG_PFAD = "/addin/idp-fertig.html"
# PKCE S256: base64url(SHA-256) ohne Auffuellung ist immer 43 Zeichen lang.
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
# RFC 7636: 43–128 Zeichen aus dem "unreserved"-Satz.
_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
# Vom Client gewaehlter Wert, den er bei der Rueckkehr wiedererkennt.
_ZUSTAND_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_PFAD_RE = r"/[A-Za-z0-9._~/-]{0,200}"
# Chrome/Edge: Erweiterungskennung = 32 Buchstaben a–p; Firefox: 40 Hex-Zeichen.
_RUECK_BROWSER = (
    re.compile(r"^https://([a-p]{32})\.chromiumapp\.org" + _PFAD_RE + r"$"),
    re.compile(r"^https://([0-9a-f]{40})\.extensions\.allizom\.org" + _PFAD_RE + r"$"),
)
# Befund Mythos 5.2, N5 (2026-11-30): jede Kennung galt – eine FREMDE
# Erweiterung mit identity bekam ueber einen zugeschickten Start-Link den
# Code. Jetzt nur noch die eigene:
#   Chrome/Edge: Kennung aus dem oeffentlichen Schluessel key in
#     browser-addon/manifest.json (sha256 des DER, erste 32 Hex-Zeichen auf
#     a–p abgebildet) – ohne key hinge sie am Installationsordner.
#   Firefox: identity.getRedirectURL() ist sha1(Add-on-ID) als Hex, die ID
#     steht fest in browser-addon/manifest.firefox.json (gecko.id).
# Waechter test_oidc_anmeldung.py rechnet beide aus den Manifesten nach.
BROWSER_KENNUNGEN = frozenset({
    "ebaakmblfkohgobiloljcpommakipbcd",                         # Chrome/Edge
    "73c2705eebd2a0cdcc633521567c0a6414f7a283",                 # Firefox
})
_RUECK_LOOPBACK = re.compile(r"^http://(?:127\.0\.0\.1|\[::1\]):(\d{4,5})" + _PFAD_RE + r"$")


def app_art(wert: Any) -> str:
    """Bekannte Art oder ``""``."""
    w = str(wert or "").strip().lower()
    return w if w in APP_ARTEN else ""


def app_rueck(art: str, rueck: str, ursprung: str) -> str:
    """Rueckkehradresse fuer den Einmal-Code – oder ``""``, wenn sie nicht
    zur Art passt. ``ursprung`` (``schema://host[:port]``) gilt fuer die
    Office-Add-ins: deren Adresse setzt der Server selbst, ein mitgeschicktes
    ``rueck`` wird dort abgewiesen statt still ersetzt (ein Client, der eine
    Adresse schickt, erwartet sie auch)."""
    rueck = str(rueck or "")
    if art in ("outlook", "excel"):
        if rueck or not ursprung:
            return ""
        return ursprung.rstrip("/") + OFFICE_FERTIG_PFAD
    if art == "browser":
        for m in _RUECK_BROWSER:
            t = m.match(rueck)
            if t and t.group(1) in BROWSER_KENNUNGEN:
                return rueck
            # Zentral verteilte Fassung: eigener Schluessel je Server, also eigene
            # Kennung – aus dem root-eigenen Stand (addon_verteilung.kennungen).
            if t:
                from backend import addon_verteilung  # noqa: PLC0415
                if t.group(1) in addon_verteilung.kennungen():
                    return rueck
        return ""
    if art == "ai-maus":
        m = _RUECK_LOOPBACK.match(rueck)
        if not m or not 1024 <= int(m.group(1)) <= 65535:
            return ""
        return rueck
    return ""


def challenge_gueltig(challenge: Any) -> bool:
    return bool(_CHALLENGE_RE.match(str(challenge or "")))


def zustand_gueltig(zustand: Any) -> bool:
    return bool(_ZUSTAND_RE.match(str(zustand or "")))


def pkce_passt(verifier: Any, challenge: str) -> bool:
    """``verifier`` gehoert zu ``challenge`` (S256), Vergleich in konstanter Zeit."""
    v = str(verifier or "")
    if not _VERIFIER_RE.match(v) or not challenge_gueltig(challenge):
        return False
    ist = _b64url(hashlib.sha256(v.encode("ascii")).digest())
    return secrets.compare_digest(ist, str(challenge))


def rueck_mit(rueck: str, werte: dict) -> str:
    """Rueckkehradresse mit angehaengten Abfragewerten (``rueck`` hat keinen
    Abfrageteil – die Muster oben lassen keinen zu)."""
    return rueck + "?" + urlencode({k: v for k, v in werte.items() if v}, quote_via=quote)
