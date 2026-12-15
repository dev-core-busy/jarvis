#!/usr/bin/env python3
"""Waechter fuer die Anmeldung ueber den IdP per OpenID Connect (2026-11-17).

Drei Teile:
  1. ``backend/oidc_anmeldung.py`` mit ECHTER Kryptografie: selbst erzeugte
     RSA- und EC-Schluessel signieren Tokens; gemessen wird, dass jedes
     manipulierte Merkmal (alg, Signatur, iss, aud/azp, exp/nbf/iat, nonce,
     kid) abgewiesen wird – mit Positivkontrolle VORHER (ein gueltiges Token
     muss durchgehen, sonst ist jede Abweisung trivial wahr -> Exit 2).
     Dazu Kontoname, Ablagen, PKCE, Discovery, Code-Tausch.
  2. ``oidc_callback`` und ``_oidc_einloesen_ablauf`` werden per AST aus
     ``main.py`` GESCHNITTEN und mit Attrappen WIRKLICH ausgefuehrt:
     state/Cookie-Bindung, lokales Konto, Sperre, Freigabe, Einloese-Schein
     einmalig, 2FA nach Einstellung, Admin ohne 2FA ohne Admin-Rechte.
     Zugangsdaten aus dem IdP (2026-11-18): Claims/userinfo -> Schein ->
     Sitzungs-Anmeldung nur fuer faellige Systeme, nie ein Geheimnis im
     Protokoll oder in der Antwort.
  3. Bestandsschutz: die Kennwortanmeldung ist unveraendert erreichbar, die
     neuen Routen stehen in der Freiliste, das Client-Secret ist ein
     Tresor-Feld und wird von keinem Endpunkt herausgegeben.

Laeuft ohne fastapi und ohne ``backend.config`` (Exit 2, wenn es doch geladen
wird).
"""

import ast
import asyncio
import base64
import hashlib
import hmac
import json
import re
import sys
import time
import types
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def pruefe(bed, text):
    global _ok, _fail
    if bed:
        _ok += 1
        print("  OK   " + text)
    else:
        _fail += 1
        print("  FAIL " + text)


def abschnitt(t):
    print("\n== " + t)


try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: cryptography fehlt (%s)" % e, file=sys.stderr)
    sys.exit(2)

from backend import oidc_anmeldung as O  # noqa: E402
import tempfile  # noqa: E402
# Bindungen (Befund Mythos 5.2, Punkt 4) nie in data/ des Arbeitsbaums schreiben.
_SAND = Path(tempfile.mkdtemp(prefix="oidc_bindung_"))
O.BINDUNG_DATEI = _SAND / "oidc_bindungen.json"

if getattr(sys.modules.get("backend.config"), "__file__", None):
    print("ABBRUCH: backend.config wurde geladen (schriebe die Live-settings.json).",
          file=sys.stderr)
    sys.exit(2)


# ── Testmaterial: Schluessel und Signieren ──────────────────────────────────
def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def int_b64(n: int) -> str:
    return b64u(n.to_bytes((n.bit_length() + 7) // 8, "big"))


RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
RSA2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC = ec.generate_private_key(ec.SECP256R1())
_rn = RSA.public_key().public_numbers()
_en = EC.public_key().public_numbers()
JWK_RSA = {"kty": "RSA", "kid": "r1", "use": "sig", "n": int_b64(_rn.n), "e": int_b64(_rn.e)}
JWK_EC = {"kty": "EC", "kid": "e1", "crv": "P-256",
          "x": b64u(_en.x.to_bytes(32, "big")), "y": b64u(_en.y.to_bytes(32, "big"))}
JWKS = [JWK_RSA, JWK_EC]

ISS = "https://idp.beispiel.de/oidc"
CID = "jarvis-test"
NONCE = "nonce-123"


def signieren(claims, alg="RS256", kid="r1", key=None, kopf_extra=None):
    kopf = {"alg": alg, "typ": "JWT"}
    if kid is not None:
        kopf["kid"] = kid
    kopf.update(kopf_extra or {})
    roh = (b64u(json.dumps(kopf).encode()) + "." + b64u(json.dumps(claims).encode())).encode()
    if alg == "RS256":
        sig = (key or RSA).sign(roh, padding.PKCS1v15(), hashes.SHA256())
    elif alg == "PS256":
        sig = (key or RSA).sign(roh, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                  salt_length=32), hashes.SHA256())
    elif alg == "ES256":
        r, s = utils.decode_dss_signature((key or EC).sign(roh, ec.ECDSA(hashes.SHA256())))
        sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    elif alg == "HS256":
        # Klassische Umgehung: der OEFFENTLICHE Schluessel als HMAC-Geheimnis.
        pem = RSA.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
        sig = hmac.new(pem, roh, hashlib.sha256).digest()
    elif alg == "none":
        sig = b""
    else:
        raise ValueError(alg)
    return roh.decode() + "." + b64u(sig)


def claims(**ueber):
    jetzt = int(time.time())
    c = {"iss": ISS, "aud": CID, "sub": "x1", "preferred_username": "m.muster",
         "exp": jetzt + 300, "iat": jetzt, "nonce": NONCE}
    c.update(ueber)
    return {k: v for k, v in c.items() if v is not None}


def pruefen(tok, **kw):
    args = dict(issuer=ISS, client_id=CID, nonce=NONCE)
    args.update(kw)
    return O.pruefe_id_token(tok, JWKS, **args)


def abgewiesen(tok, text, teil="", **kw):
    try:
        pruefen(tok, **kw)
        pruefe(False, text + " (durchgegangen!)")
    except O.OidcFehler as e:
        pruefe(teil.lower() in str(e).lower(), "%s: %s" % (text, e))


# ═══ 1. Modul ════════════════════════════════════════════════════════════════
abschnitt("1a. Positivkontrolle: gueltige Tokens gehen durch")
_pk = []
for alg, kid in (("RS256", "r1"), ("PS256", "r1"), ("ES256", "e1"), ("RS256", None)):
    try:
        c = pruefen(signieren(claims(), alg=alg, kid=kid))
        _pk.append(c.get("preferred_username") == "m.muster")
    except Exception as e:  # noqa: BLE001
        print("  (Positivkontrolle %s/%s: %s)" % (alg, kid, e))
        _pk.append(False)
if not all(_pk):
    print("ABBRUCH: gueltige Tokens werden abgewiesen – jede Abweisung waere trivial wahr.",
          file=sys.stderr)
    sys.exit(2)
pruefe(True, "RS256, PS256, ES256 und RS256 ohne kid werden angenommen")
pruefe(pruefen(signieren(claims(aud=[CID, "anderer"], azp=CID)))["aud"][0] == CID,
       "mehrere aud mit azp = Client-ID werden angenommen")

abschnitt("1b. Manipulationen werden abgewiesen")
abgewiesen(signieren(claims(), alg="none", kid=None), "alg=none", "signaturverfahren")
abgewiesen(signieren(claims(), alg="HS256"), "HS256 mit oeffentlichem Schluessel",
           "signaturverfahren")
_t = signieren(claims())
_k, _r, _s = _t.split(".")
_r2 = b64u(json.dumps(claims(preferred_username="admin")).encode())
abgewiesen(_k + "." + _r2 + "." + _s, "Nutzlast nach dem Signieren geaendert", "signatur")
abgewiesen(signieren(claims(), key=RSA2), "fremder Schluessel mit bekanntem kid", "signatur")
abgewiesen(signieren(claims(), kid="unbekannt"), "unbekanntes kid", "kein passender")
abgewiesen(signieren(claims(), alg="RS256", kid="e1"), "RS256 mit EC-Schluessel-kid",
           "")
abgewiesen(signieren(claims(iss="https://fremd.beispiel.de")), "fremder iss", "aussteller")
# Rechnername in anderer Schreibweise ist derselbe Aussteller (RFC 3986 3.2.2,
# IdP auf DEV 2026-11-18: Discovery klein, id_token gross) – alles andere exakt.
ISS_GROSS = ISS.replace("idp.beispiel.de", "IDP.Beispiel.DE")
try:
    _gross = pruefen(signieren(claims(iss=ISS_GROSS))).get("sub")
    _grund = ""
except O.OidcFehler as e:  # abgewiesen = FAIL, kein Absturz (sonst fehlt die Bilanz)
    _gross, _grund = None, str(e)
pruefe(ISS_GROSS != ISS and _gross == "x1",
       "iss mit grossgeschriebenem Rechnernamen wird angenommen" + (" – " + _grund if _grund else ""))
abgewiesen(signieren(claims(iss=ISS.replace("/oidc", "/OIDC"))), "iss mit anderer Schreibweise im PFAD", "aussteller")
abgewiesen(signieren(claims(iss=ISS + "/")), "iss mit Schraegstrich am Ende", "aussteller")
abgewiesen(signieren(claims(iss=ISS.replace("https://", "http://"))), "iss ueber http", "aussteller")
abgewiesen(signieren(claims(iss=ISS.replace("idp.beispiel.de", "idp.beispiel.de:8443"))),
           "iss mit anderem Port", "aussteller")
abgewiesen(signieren(claims(iss=ISS.replace("https://", "https://x@"))),
           "iss mit Anmeldedaten in der Adresse", "aussteller")
abgewiesen(signieren(claims(iss=ISS.replace("idp.beispiel.de", "idp.beispiel.de.fremd.de"))),
           "iss mit verlaengertem Rechnernamen", "aussteller")
abgewiesen(signieren(claims(iss=ISS + "?x=1")), "iss mit Abfrage", "aussteller")
abgewiesen(signieren(claims(aud="andere-app")), "fremde aud", "andere anwendung")
abgewiesen(signieren(claims(aud=[CID, "anderer"])), "mehrere aud ohne azp", "azp")
abgewiesen(signieren(claims(azp="andere-app")), "azp einer anderen App", "azp")
abgewiesen(signieren(claims(exp=int(time.time()) - 3600)), "abgelaufen", "abgelaufen")
abgewiesen(signieren(claims(exp=None)), "ohne exp", "exp")
abgewiesen(signieren(claims(nbf=int(time.time()) + 3600)), "nbf in der Zukunft", "nbf")
abgewiesen(signieren(claims(iat=int(time.time()) + 3600)), "iat in der Zukunft", "iat")
abgewiesen(signieren(claims(nonce="fremd")), "falsche nonce", "nonce")
abgewiesen(signieren(claims(nonce=None)), "ohne nonce", "nonce")
abgewiesen(signieren(claims()), "leere erwartete nonce", "nonce", nonce="")
abgewiesen(signieren(claims(), kopf_extra={"crit": ["x"]}), "crit-Erweiterung", "crit")
abgewiesen("a.b", "kein JWT", "drei teile")
_alt = O.UHR_TOLERANZ_S
pruefe(_alt <= 300, "Uhrentoleranz hoechstens 5 Minuten (%s s)" % _alt)
_kurz = signieren(claims(exp=int(time.time()) - 30))
try:
    pruefen(_kurz)
    pruefe(True, "30 s abgelaufen liegt in der Toleranz")
except O.OidcFehler as e:
    pruefe(False, "30 s abgelaufen liegt in der Toleranz (%s)" % e)

abschnitt("1c. Kontoname aus dem Token")
DOM = O.domaenen_aus("firma.local", "firma.de, @beispiel.de")
pruefe(DOM == {"firma.local", "firma", "firma.de", "beispiel.de"},
       "erlaubte Domaenen: AD-Domaene, Kurzform, Zusatz (%s)" % sorted(DOM))
for roh, erw in (("M.Muster", "m.muster"), ("m.muster@firma.local", "m.muster"),
                 ("FIRMA\\m.muster", "m.muster"), ("m.muster@FIRMA.DE", "m.muster")):
    try:
        k = O.konto_aus_claims({"preferred_username": roh}, "preferred_username", DOM)
        pruefe(k == erw, "%r -> %r" % (roh, k))
    except O.OidcFehler as e:
        pruefe(False, "%r angenommen (%s)" % (roh, e))
for roh, warum in (("m.muster@fremd.de", "fremde Domaene"), ("FREMD\\m.muster", "fremde Domaene"),
                   ("", "keinen Namen"), ("a b", "unzulaessig"), ("a/b", "unzulaessig"),
                   ("x@y@firma.local", "fremde Domaene"),
                   # Befund Mythos 5.2, Punkt 7: Maschinen-/Dienstkonten (``$``)
                   ("PC01$", "Maschinenkonto"), ("pc01$@firma.local", "Maschinenkonto"),
                   ("FIRMA\\svc-gmsa$", "Maschinenkonto")):
    try:
        O.konto_aus_claims({"preferred_username": roh}, "preferred_username", DOM)
        pruefe(False, "%r abgewiesen (%s)" % (roh, warum))
    except O.OidcFehler as e:
        pruefe(warum.lower() in str(e).lower(), "%r abgewiesen: %s" % (roh, e))
# Zweite Linie: auch der Zeichensatz allein nimmt ``$`` nicht an (falls die
# ausdrueckliche Pruefung je umgestellt wird). Positivkontrolle: Personenname passt.
pruefe(bool(O._KONTO_RE.match("m.muster")) and not O._KONTO_RE.match("pc01$"),
       "Zeichensatz der Kontonamen ohne '$'")
# Befund Mythos 5.2, N10: nur ASCII. Vollbreite, Akzent, kyrillisches 'а' (U+0430),
# griechisches Omikron, und ein angehaengter Zeilenumbruch nach der Normierung.
for roh in ("alic\u00e9", "\uff41lice", "\u0430lice", "m.mus\u03bfter", "m.muster\u200b"):
    try:
        O.konto_aus_claims({"preferred_username": roh}, "preferred_username", DOM)
        pruefe(False, "%r abgewiesen (nicht ASCII)" % roh)
    except O.OidcFehler as e:
        pruefe(e.code == "name", "%r abgewiesen (nicht ASCII): %s" % (roh, e))
# Zweite Linie: auch der Zeichensatz allein nimmt Nicht-ASCII und '\n' nicht an.
pruefe(not any(O._KONTO_RE.match(k) for k in ("alic\u00e9", "\uff41lice", "\u0430lice", "alice\n")),
       "Zeichensatz der Kontonamen: nur ASCII, kein abschliessender Zeilenumbruch")
try:
    O.konto_aus_claims({"name": "x"}, "name", DOM)
    pruefe(False, "nicht zugelassener Claim abgewiesen")
except O.OidcFehler as e:
    pruefe(e.code == "konfiguration", "nicht zugelassener Claim abgewiesen")
try:
    O.konto_aus_claims({"preferred_username": ["a"]}, "preferred_username", DOM)
    pruefe(False, "Liste statt Text abgewiesen")
except O.OidcFehler:
    pruefe(True, "Liste statt Text abgewiesen")

abschnitt("1d. Kein MFA-Nachweis mehr (2026-11-20)")
# Die MFA des IdP ersetzt nirgends mehr einen Code (Zahnrad: immer der eigene
# Code; IdP-Anmeldung: nie ein Code). Schalter, Nachweis und Auswertung sind
# entfernt – ein Rest waere eine Zusage ohne Wirkung.
pruefe(not hasattr(O, "mfa_belegt") and not hasattr(O, "nachweis_gueltig"),
       "oidc_anmeldung kennt keine MFA-Auswertung mehr")

abschnitt("1e. Ablagen, PKCE, Browser-Bindung")
A = O.Ablage(ttl_s=60, max_eintraege=3)
k1 = A.neu({"x": 1})
pruefe(A.lesen(k1) == {"x": 1} and A.lesen(k1) == {"x": 1}, "lesen laesst den Eintrag stehen")
pruefe(A.nehmen(k1) == {"x": 1} and A.nehmen(k1) is None, "nehmen ist einmalig")
pruefe(A.nehmen("gibt-es-nicht") is None and A.nehmen("") is None, "unbekannt -> None")
k2 = A.neu({})
pruefe(A.fehlversuch(k2, 3) == 2 and A.fehlversuch(k2, 3) == 1 and A.fehlversuch(k2, 3) == 0
       and A.lesen(k2) is None, "drei Fehlversuche verbrauchen den Eintrag")
A2 = O.Ablage(ttl_s=0)
k3 = A2.neu({})
time.sleep(0.01)
pruefe(A2.nehmen(k3) is None, "abgelaufener Eintrag -> None")
A3 = O.Ablage(ttl_s=60, max_eintraege=3)
ks = [A3.neu({"i": i}) for i in range(5)]
pruefe(A3.lesen(ks[0]) is None and A3.lesen(ks[-1]) == {"i": 4}, "Obergrenze: Aelteste fallen heraus")
v, ch = O.pkce_paar()
pruefe(ch == b64u(hashlib.sha256(v.encode()).digest()) and len(v) >= 43, "PKCE S256 nach RFC 7636")
w, h = O.browser_bindung()
pruefe(O.bindung_passt(w, h) and not O.bindung_passt(w + "x", h)
       and not O.bindung_passt("", h), "Browser-Bindung: nur der eigene Cookie-Wert passt")

abschnitt("1f. Discovery und Weiterleitung")
DOC = {"issuer": ISS, "authorization_endpoint": ISS + "/auth", "token_endpoint": ISS + "/token",
       "jwks_uri": ISS + "/jwks"}
pruefe(O.pruefe_discovery(dict(DOC), ISS) is not None, "passendes Discovery-Dokument")
try:
    _doc_ok = O.pruefe_discovery(dict(DOC, issuer=ISS.replace("idp.beispiel.de", "IDP.beispiel.de")),
                                 ISS) is not None
except O.OidcFehler:
    _doc_ok = False
pruefe(_doc_ok, "Discovery mit grossgeschriebenem Rechnernamen wird angenommen")
for aend, text in (({"issuer": ISS + "/"}, "anderer issuer"),
                   ({"issuer": ISS.replace("/oidc", "/OIDC")}, "issuer mit anderer Schreibweise im Pfad"),
                   ({"token_endpoint": "http://idp.beispiel.de/token"}, "token_endpoint ohne https"),
                   ({"jwks_uri": ""}, "jwks_uri fehlt"),
                   ({"code_challenge_methods_supported": ["plain"]}, "kein PKCE S256")):
    try:
        O.pruefe_discovery(dict(DOC, **aend), ISS)
        pruefe(False, "Discovery abgewiesen: " + text)
    except O.OidcFehler:
        pruefe(True, "Discovery abgewiesen: " + text)
url = O.autorisierungs_url(DOC, CID, "https://jarvis.beispiel.de/api/login/oidc/callback",
                           "ST", "NO", "CH")
qs = parse_qs(urlparse(url).query)
pruefe(qs.get("response_type") == ["code"] and qs.get("code_challenge_method") == ["S256"]
       and qs.get("state") == ["ST"] and qs.get("nonce") == ["NO"]
       and qs.get("scope") == ["openid profile"], "Autorisierungsadresse: Code-Flow mit PKCE, state, nonce")
pruefe("prompt" not in qs, "ohne Angabe kein prompt")
qs = parse_qs(urlparse(O.autorisierungs_url(DOC, CID, "https://r/cb", "ST", "NO", "CH",
                                            prompt="login")).query)
pruefe(qs.get("prompt") == ["login"] and qs.get("state") == ["ST"],
       "prompt=login wird mitgeschickt (neue Anmeldung am IdP)")

abschnitt("1f2. Keine Weiterleitung zur Abmeldeseite des IdP (2026-11-27)")
pruefe(not hasattr(O, "abmelde_url"),
       "keine Abmeldeadresse des IdP mehr (Abmelden fuehrt auf die Jarvis-Anmeldemaske)")
pruefe(isinstance(O.IDP_SITZUNGEN, O.Ablage) and O.IDP_SITZUNGEN.ttl_s >= 8 * 3600,
       "IDP_SITZUNGEN haelt das Merkmal mindestens einen Arbeitstag")

abschnitt("1g. Code-Tausch (httpx-Attrappe mit echter Signatur)")
_gesehen = {}


class _Antwort:
    def __init__(self, status, daten):
        self.status_code = status
        self.content = json.dumps(daten).encode()


class _Client:
    def __init__(self, **kw):
        _gesehen["kw"] = kw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, data=None, headers=None):
        _gesehen.update(url=url, data=data, headers=headers)
        return _gesehen.get("antwort", _Antwort(200, {"id_token": "a.b.c"}))


import httpx  # noqa: E402
_alt_client = httpx.Client
httpx.Client = _Client
try:
    ctx = O.ssl_kontext(None)
    tok = O.code_tauschen(DOC, CID, "geh:eim", "CODE", "https://r/cb", "VER", ctx)
    pruefe(tok == "a.b.c", "id_token wird geliefert")
    pruefe(_gesehen["kw"].get("follow_redirects") is False, "Token-Endpunkt: keine Weiterleitungen")
    pruefe(_gesehen["kw"].get("verify") is ctx, "TLS-Kontext wird benutzt (kein verify=False)")
    erw = "Basic " + base64.b64encode(b"jarvis-test:geh%3Aeim").decode()
    pruefe(_gesehen["headers"].get("Authorization") == erw,
           "client_secret_basic mit URL-kodierten Teilen")
    pruefe(_gesehen["data"].get("code_verifier") == "VER" and "client_secret" not in _gesehen["data"],
           "Verifier im Rumpf, Geheimnis NICHT im Rumpf")
    O.code_tauschen(dict(DOC, token_endpoint_auth_methods_supported=["client_secret_post"]),
                    CID, "g", "C", "https://r/cb", "V", ctx)
    pruefe(_gesehen["data"].get("client_secret") == "g" and "Authorization" not in _gesehen["headers"],
           "nur client_secret_post angeboten -> Geheimnis im Rumpf")
    _gesehen["antwort"] = _Antwort(400, {"error": "invalid_grant"})
    try:
        O.code_tauschen(DOC, CID, "geheim-wert", "C", "https://r/cb", "V", ctx)
        pruefe(False, "Ablehnung des IdP wirft")
    except O.OidcFehler as e:
        pruefe("invalid_grant" in str(e) and "geheim-wert" not in str(e),
               "Ablehnung nennt den Fehler des IdP, nie das Geheimnis")
finally:
    httpx.Client = _alt_client
pruefe(ctx.verify_mode == __import__("ssl").CERT_REQUIRED and ctx.check_hostname,
       "TLS-Pruefung immer an")


abschnitt("1h. Zugangsdaten aus dem IdP (Claims, userinfo)")
ZC = getattr(O, "ZUGANGSCLAIMS", None)
pruefe(ZC == {"jira": "jira_pat", "confluence": "confluence_pat", "sap": "sap_pwd",
              "vemas": "vemas_pwd"}, "vereinbarte Claim-Namen (jira_pat, confluence_pat, sap_pwd, vemas_pwd)")
_za = getattr(O, "zugaenge_aus_claims", lambda c: {})
# Positivkontrolle: ohne sie waere jede "wird uebergangen"-Pruefung trivial wahr.
_pos = _za({"jira_pat": "PAT-J", "confluence_pat": "PAT-C", "sap_pwd": "Kw 1 ", "vemas_pwd": "V"})
if _pos != {"jira": "PAT-J", "confluence": "PAT-C", "sap": "Kw 1 ", "vemas": "V"}:
    print("ABBRUCH: zugaenge_aus_claims liefert fuer gueltige Claims %r" % (_pos,), file=sys.stderr)
    sys.exit(1)
pruefe(True, "Positivkontrolle: alle vier Claims, Wert UNVERAENDERT (Leerzeichen am Ende bleibt)")
pruefe(_za({"jira_pat": "", "sap_pwd": "   ", "vemas_pwd": None, "confluence_pat": 123}) == {},
       "leere, nur Leerzeichen, null und Nicht-Text werden uebergangen")
pruefe(_za({"jira_pat": "a\nb", "sap_pwd": "a\rb"}) == {}, "Zeilenumbruch im Wert wird uebergangen")
_max = getattr(O, "MAX_ZUGANG_LAENGE", 4096)
pruefe(_za({"jira_pat": "x" * _max}) == {"jira": "x" * _max}
       and _za({"jira_pat": "x" * (_max + 1)}) == {}, "Laengengrenze: genau die Grenze geht, eins mehr nicht")
pruefe(_za({"fremd_pat": "x", "JIRA_PAT": "x"}) == {} and _za(None) == {} and _za(["jira_pat"]) == {},
       "nur die vereinbarten Namen (exakt), kein Objekt -> nichts")

_ug = {}


class _UiClient:
    def __init__(self, **kw):
        _ug["kw"] = kw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, headers=None):
        _ug.update(url=url, headers=headers)
        return _ug.get("antwort", _Antwort(200, {"sub": "x1", "jira_pat": "P"}))

    def post(self, url, data=None, headers=None):
        _ug.update(url=url, data=data)
        return _ug.get("antwort_post", _Antwort(200, {"id_token": "a.b.c", "access_token": "AT"}))


_alt_client = httpx.Client
httpx.Client = _UiClient
try:
    ctx = O.ssl_kontext(None)
    UIDOC = dict(DOC, userinfo_endpoint=ISS + "/userinfo")
    voll = O.code_tauschen_voll(DOC, CID, "g", "C", "https://r/cb", "V", ctx)
    pruefe(voll == {"id_token": "a.b.c", "access_token": "AT"}, "Code-Tausch liefert auch das Access-Token")
    _ug["antwort_post"] = _Antwort(200, {"id_token": "a.b.c"})
    pruefe(O.code_tauschen_voll(DOC, CID, "g", "C", "https://r/cb", "V", ctx)["access_token"] == "",
           "ohne Access-Token: leer statt Fehler")
    pruefe(O.code_tauschen(DOC, CID, "g", "C", "https://r/cb", "V", ctx) == "a.b.c",
           "code_tauschen liefert weiter nur das id_token")
    d_ui = O.userinfo(UIDOC, "AT", ctx, "x1")
    pruefe(d_ui.get("jira_pat") == "P", "userinfo liefert die Claims")
    pruefe(_ug["headers"].get("Authorization") == "Bearer AT", "userinfo mit dem Access-Token als Bearer")
    pruefe(_ug["kw"].get("follow_redirects") is False and _ug["kw"].get("verify") is ctx,
           "userinfo: keine Weiterleitungen, TLS-Kontext")
    _ug["antwort"] = _Antwort(200, {"sub": "anderer", "jira_pat": "P"})
    try:
        O.userinfo(UIDOC, "AT", ctx, "x1")
        pruefe(False, "userinfo mit fremdem sub wird abgewiesen")
    except O.OidcFehler:
        pruefe(True, "userinfo mit fremdem sub wird abgewiesen (OIDC Core 5.3.2)")
    _ug["antwort"] = _Antwort(200, {"jira_pat": "P"})
    try:
        O.userinfo(UIDOC, "AT", ctx, "x1")
        pruefe(False, "userinfo ohne sub wird abgewiesen")
    except O.OidcFehler:
        pruefe(True, "userinfo ohne sub wird abgewiesen")
    _ug.pop("url", None)
    pruefe(O.userinfo(UIDOC, "AT", ctx, "") == {} and "url" not in _ug,
           "id_token ohne sub: keine Anfrage, nichts")
    pruefe(O.userinfo(DOC, "AT", ctx, "x1") == {} and O.userinfo(UIDOC, "", ctx, "x1") == {},
           "ohne Endpunkt oder ohne Access-Token: nichts")
    try:
        O.userinfo(dict(DOC, userinfo_endpoint="http://idp.beispiel.de/ui"), "AT", ctx, "x1")
        pruefe(False, "userinfo ueber http wird abgewiesen")
    except O.OidcFehler:
        pruefe(True, "userinfo ueber http wird abgewiesen")
    _ug["antwort"] = _Antwort(401, {"error": "invalid_token"})
    try:
        O.userinfo(UIDOC, "AT", ctx, "x1")
        pruefe(False, "userinfo HTTP 401 wirft")
    except O.OidcFehler as e:
        pruefe("AT" not in str(e), "userinfo HTTP 401 wirft, ohne das Access-Token zu nennen")
finally:
    httpx.Client = _alt_client


abschnitt("1i. SAP/VEMAS: wohin gehoert ein Kennwort aus dem IdP (echte Module)")
from backend import sap_accounts as _SAP, vemas_accounts as _VEM  # noqa: E402


def _ziel_mit(mod, zugang, *, kachel=False, **patch):
    """idp_kennwort_ziel mit EINEM Zugang 'm.muster' – Platte, Schalter und
    Entschluesselung ersetzt (kein Schluesselzugriff, keine Kontendatei)."""
    alt = {n: getattr(mod, n) for n in ("_laden", "kachel_pflicht", "entschluesseln")}
    mod._laden = lambda: {"m.muster": dict(zugang)} if zugang is not None else {}
    mod.kachel_pflicht = lambda cfg=None: kachel
    # Echte Signatur (seit Befund Q10 mit Eigentuemer) – eine Attrappe mit EINEM
    # Argument warf, und "unveraendert" blieb still False.
    mod.entschluesseln = lambda t, eigentuemer=None: t[4:] if str(t).startswith("ENC:") else "?"
    alt_p = {n: getattr(mod, n) for n in patch}
    for n, f in patch.items():
        setattr(mod, n, f)
    try:
        return mod.idp_kennwort_ziel("FIRMA\\M.Muster", "KW")
    finally:
        for n, f in list(alt.items()) + list(alt_p.items()):
            setattr(mod, n, f)


SAP_OK = {"connection_type": "odata", "odata_base_url": "https://sap.beispiel.de/o",
          "username": "SAPUSER", "aktiv": True}
SAP_PATCH = {"host_ok": lambda h, erlaubt=None: h != "boese.beispiel.de",
             "skill_config": lambda: {}, "hana_erlaubt": lambda c=None: True}
_z = _ziel_mit(_SAP, SAP_OK, **SAP_PATCH)
if _z.get("feld") != "password":
    print("ABBRUCH: SAP-Positivkontrolle liefert %r" % (_z,), file=sys.stderr)
    sys.exit(1)
pruefe(_z == {"feld": "password", "benutzer": "SAPUSER", "unveraendert": False},
       "SAP OData mit Benutzer: Kennwortfeld, gespeicherter Benutzer (Positivkontrolle, normierter Name)")
pruefe(_ziel_mit(_SAP, dict(SAP_OK, connection_type="hana", hana_host="h", hana_user="HU"),
                 **SAP_PATCH).get("feld") == "hana_password", "SAP HANA: hana_password")
pruefe(_ziel_mit(_SAP, dict(SAP_OK, connection_type="rfc", rfc_ashost="r", rfc_user="RU"),
                 **SAP_PATCH).get("feld") == "rfc_password", "SAP RFC: rfc_password")
pruefe(not _ziel_mit(_SAP, None, **SAP_PATCH).get("feld"), "SAP ohne Zugang: kein Ziel")
pruefe(not _ziel_mit(_SAP, dict(SAP_OK, username=" "), **SAP_PATCH).get("feld"),
       "SAP ohne Benutzername: kein Ziel")
pruefe(not _ziel_mit(_SAP, dict(SAP_OK, auth_kind="bearer"), **SAP_PATCH).get("feld"),
       "SAP Bearer-Anmeldung: ein Kennwort fuellt kein Token")
pruefe(not _ziel_mit(_SAP, dict(SAP_OK, ausgesetzt=True), **SAP_PATCH).get("feld"),
       "SAP ausgesetzt: kein Ziel (Aussetzer bleibt)")
pruefe(not _ziel_mit(_SAP, dict(SAP_OK, aktiv=False), **SAP_PATCH).get("feld"), "SAP inaktiv: kein Ziel")
pruefe(not _ziel_mit(_SAP, dict(SAP_OK, odata_base_url="https://boese.beispiel.de/o"),
                     **SAP_PATCH).get("feld"), "SAP Server nicht freigegeben: kein Ziel")
pruefe(_ziel_mit(_SAP, dict(SAP_OK, password_enc="ENC:KW"), **SAP_PATCH).get("unveraendert") is True,
       "SAP gespeichertes Kennwort gleich dem Claim: unveraendert (nichts schreiben)")
pruefe(_ziel_mit(_SAP, dict(SAP_OK, password_enc="ENC:alt"), **SAP_PATCH).get("unveraendert") is False,
       "SAP anderes gespeichertes Kennwort: wird ersetzt")
pruefe(_ziel_mit(_SAP, dict(SAP_OK, password_enc="ENC:KW"), kachel=True,
                 **SAP_PATCH).get("unveraendert") is False,
       "SAP Kachel-Anmeldung: immer in die Sitzung (nie 'unveraendert')")

VEM_OK = {"auth_kind": "basic", "username": "VUSER", "aktiv": True}
VEM_PATCH = {"server_konfiguriert": lambda: True}
_z = _ziel_mit(_VEM, VEM_OK, **VEM_PATCH)
pruefe(_z == {"feld": "password", "benutzer": "VUSER", "unveraendert": False},
       "VEMAS basic mit Benutzer: Kennwortfeld, gespeicherter Benutzer")
pruefe(_ziel_mit(_VEM, dict(VEM_OK, auth_kind="login"), **VEM_PATCH).get("feld") == "password",
       "VEMAS login: Kennwortfeld")
pruefe(not _ziel_mit(_VEM, dict(VEM_OK, auth_kind="bearer"), **VEM_PATCH).get("feld"),
       "VEMAS Token-Anmeldung: ein Kennwort fuellt kein Token")
pruefe(not _ziel_mit(_VEM, dict(VEM_OK, username=""), **VEM_PATCH).get("feld"),
       "VEMAS ohne Benutzername: kein Ziel")
pruefe(not _ziel_mit(_VEM, dict(VEM_OK, ausgesetzt=True), **VEM_PATCH).get("feld"),
       "VEMAS ausgesetzt: kein Ziel")
pruefe(not _ziel_mit(_VEM, VEM_OK, server_konfiguriert=lambda: False).get("feld"),
       "VEMAS ohne Serveradresse: kein Ziel")
pruefe(_ziel_mit(_VEM, dict(VEM_OK, password_enc="ENC:KW"), **VEM_PATCH).get("unveraendert") is True,
       "VEMAS gespeichertes Kennwort gleich dem Claim: unveraendert")
pruefe(not any("KW" in str(v) for v in _ziel_mit(_SAP, dict(SAP_OK, ausgesetzt=True), **SAP_PATCH).values()),
       "Grund nennt nie das Kennwort")


# ═══ 2. main.py: geschnitten und ausgefuehrt ═════════════════════════════════
abschnitt("2. Endpunkte (geschnitten, ausgefuehrt)")
MAIN = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
BAUM = ast.parse(MAIN)
FUNK = {n.name: n for n in BAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
NOETIG = ("_oidc_schalter", "_oidc_konfig", "_oidc_redirect_uri",
          "_oidc_cookie", "_oidc_cookie_weg", "_oidc_zurueck", "oidc_callback",
          "oidc_einloesen", "_oidc_einloesen_ablauf", "oidc_start", "oidc_status",
          "_oidc_ad_modus", "oidc_einstellungen_lesen", "oidc_einstellungen_setzen",
          "_oidc_ursprung", "_oidc_ursprung_adresse", "_oidc_start_umleitung",
          "logout", "_oidc_braucht_2fa", "_oidc_bindung_festschreiben", "_totp_code_pruefen",
          "oidc_bindungen_lesen", "oidc_bindung_loesen", "_oidc_ad_claim")
for n in NOETIG:
    pruefe(n in FUNK, "%s existiert in main.py" % n)
if not all(n in FUNK for n in NOETIG):
    print("ABBRUCH: Funktionen fehlen – Rest nicht messbar.", file=sys.stderr)
    sys.exit(1)


def _dek(fn):
    return [ast.unparse(d) for d in fn.decorator_list]


def _konstante(name):
    """Modulkonstante aus main.py per AST – nicht abgetippt (Drift)."""
    for n in BAUM.body:
        if isinstance(n, ast.Assign) and any(getattr(z, "id", "") == name for z in n.targets):
            return ast.literal_eval(n.value)
    return None


AD_MODI = _konstante("_OIDC_AD_MODI")
pruefe(isinstance(AD_MODI, tuple) and AD_MODI[:1] == ("fallback",) and "zusaetzlich" in AD_MODI,
       "_OIDC_AD_MODI: Vorgabe 'fallback' = minimiert (Festlegung 2026-11-20), daneben 'zusaetzlich'")


pruefe("app.get('/api/login/oidc/start')" in _dek(FUNK["oidc_start"])
       and "app.get('/api/login/oidc/callback')" in _dek(FUNK["oidc_callback"])
       and "app.post('/api/login/oidc/einloesen')" in _dek(FUNK["oidc_einloesen"]),
       "Routen start/callback (GET) und einloesen (POST)")
pruefe(not any(isinstance(a, ast.Call) and getattr(a.func, "id", "") == "Depends"
               for n in ("oidc_start", "oidc_callback", "oidc_einloesen", "_oidc_einloesen_ablauf")
               for a in ast.walk(FUNK[n])),
       "Anmeldewege ohne Dependency")
_aufr = {ast.unparse(n.func) for n in ast.walk(FUNK["oidc_einloesen"]) if isinstance(n, ast.Call)}
pruefe("_anmeldung_protokollieren" in _aufr, "einloesen protokolliert jeden Ausgang (BSI M2)")


# Attrappen
class JSONResponse:
    def __init__(self, content, status_code=200, headers=None, **kw):
        self.status_code = status_code
        self.body = json.dumps(content).encode()
        self.headers = dict(headers or {})
        self.cookies = {}

    def set_cookie(self, name, wert, **kw):
        self.cookies[name] = (wert, kw)

    def delete_cookie(self, name, **kw):
        self.cookies[name] = (None, kw)


class RedirectResponse(JSONResponse):
    def __init__(self, url, status_code=307, **kw):
        super().__init__({}, status_code=status_code)
        self.headers["location"] = url


_fr = types.ModuleType("fastapi.responses")
_fr.RedirectResponse = RedirectResponse
_fr.JSONResponse = JSONResponse
sys.modules.setdefault("fastapi", types.ModuleType("fastapi"))
sys.modules["fastapi.responses"] = _fr


class _Req:
    def __init__(self, query=None, cookies=None, body=None, headers=None):
        self.query_params = dict(query or {})
        self.cookies = dict(cookies or {})
        self.headers = dict(headers or {})
        # Host-Kopf passend zu base_url (wie bei uvicorn); N1-Proben setzen ihn selbst.
        self.headers.setdefault("host", "jarvis.beispiel.de")
        self.scope = {}
        self.client = types.SimpleNamespace(host="192.0.2.7")
        self.base_url = "https://jarvis.beispiel.de/"
        self.url = types.SimpleNamespace(scheme="https")
        self._body = body or {}


class AuthStateUnlesbar(RuntimeError):
    pass


def _ns(einst, *, freigabe="ja", gesperrt=None, lizenz=True, auth_state=None,
        admin=False, totp_ok=True, block=None, log=None,
        anmeldungen=None, konten=None, darf=True, ad_merkmale=None):
    log = log if log is not None else {}
    log.setdefault("token", [])
    log.setdefault("versuche", [])
    log.setdefault("sicherheit", [])
    log.setdefault("kontext", [])
    log.setdefault("gespeichert", {})
    log.setdefault("ausgaben", [])
    log.setdefault("zugang", [])
    cfg = types.SimpleNamespace(SECRET_KEY="pruefstand-geheimnis",
                                get_setting=lambda k, d=None: einst.get(k, d),
                                save_setting=lambda k, v: log["gespeichert"].__setitem__(k, v))
    lic = types.ModuleType("backend.license_enforce")
    lic.darf_benutzer_anmelden = lambda u: (lizenz, "" if lizenz else "Grenze")
    sys.modules["backend.license_enforce"] = lic
    import backend
    backend.license_enforce = lic

    async def _json_objekt(req):
        return req._body

    def _ad_merk(u):
        # Attrappe fuer _ad_merkmale_dienstkonto: (objectGUID, objectSid) oder
        # None (Konto fehlt); eine Ausnahme als Wert = AD nicht erreichbar.
        log.setdefault("ad_merkmal", []).append(u)
        if isinstance(ad_merkmale, BaseException):
            raise ad_merkmale
        return ad_merkmale

    async def _brk(u, c):
        return (totp_ok, "" if totp_ok else "falsch")

    ns = {
        "config": cfg, "JSONResponse": JSONResponse, "asyncio": asyncio, "Request": _Req,
        "hmac": __import__("hmac"), "hashlib": __import__("hashlib"),
        "print": lambda *a, **k: log["ausgaben"].append(" ".join(str(x) for x in a)),
        "ALLOWED_USERS": {"jarvis"},
        "_user_may_use_sap": lambda u: darf, "_user_may_use_vemas": lambda u: darf,
        "_skill_active": lambda n: True,
        "_zugang_anmeldungen": lambda u: (log["zugang"].append(("liste", u)),
                                          list(anmeldungen or []))[1],
        "_norm_login": lambda n: (n or "").split("@")[0].split("\\")[-1].strip().lower(),
        "_check_rate_limit": lambda ip: True,
        "_konto_sperre_antwort": lambda u: gesperrt,
        "_ad_merkmale_dienstkonto": _ad_merk,
        "_ad_freigabe_dienstkonto": lambda u: (log.setdefault("freigabe", []).append(u), freigabe)[1],
        "_sicherheits_log": types.SimpleNamespace(
            ereignis=lambda art, **kw: log["sicherheit"].append((art, kw))),
        "_record_login_attempt": lambda ip, u="": log["versuche"].append(u),
        "_json_objekt": _json_objekt,
        "_get_user_auth_state": lambda u: dict(auth_state or {}),
        "_totp_im_broker": lambda s: s == "broker",
        "_totp_broker_pruefen": _brk,
        "_totp_broker_fehlertext": lambda g: "Code falsch",
        "_totp_secret_lesbar": lambda s: True,
        "_totp_schutz": types.SimpleNamespace(OK="ok", pruefen=lambda u, s, c: "ok" if (totp_ok and c == "123456") else "falsch"),
        "_totp_fehlertext": lambda e: "Code falsch",
        "generate_token": lambda u, **kw: (log["token"].append((u, kw)), "TOK")[1],
        "_anmelde_schutz": types.SimpleNamespace(erfolg=lambda u: None),
        "_display_name": lambda u: u,
        "_sitzung_kontext": types.SimpleNamespace(set=log["kontext"].append),
        "_is_admin_user": lambda u: admin,
        "_konto_ist_admin": lambda u: admin,
        "security_guard": types.SimpleNamespace(get_block=lambda u: block),
        "_sitzung_antwort": lambda req, daten, **kw: (log.setdefault("sitzung_kw", []).append(kw),
                                                      JSONResponse(daten))[1],
        "_OIDC_COOKIE_SITZUNG": "__Host-jarvis_idp",
        "_OIDC_COOKIE_ABGEMELDET": "__Host-jarvis_idp_ab",
        "_OIDC_ABGEMELDET_S": _konstante("_OIDC_ABGEMELDET_S"),
        "require_auth": None,
        "_sitzung": types.SimpleNamespace(widerrufe=lambda sig, ts: log.setdefault("widerrufen", []).append(sig)),
        "_sitzung_cookie": types.SimpleNamespace(loeschen=lambda resp: None),
        "_user_sessions": types.SimpleNamespace(record_login=lambda *a, **k: None,
                                                record_logout=lambda *a, **k: None),
        "AuthStateUnlesbar": AuthStateUnlesbar,
        # Die ECHTE Host-Pruefung (Befund N1 samt Nachtrag 2026-12-08): eigene
        # Namen, ein Host aus cors_origins und der eigene Port – Einstellungen unten.
        "_host_pruefung": _HP_ECHT,
        "_OIDC_COOKIE_VORGANG": "__Host-jarvis_oidc",
        "_OIDC_COOKIE_SCHEIN": "__Host-jarvis_oidc_schein",
        "_OIDC_COOKIE_APP_FREIGABE": "__Host-jarvis_app_ok",
        "_OIDC_AD_MODI": AD_MODI,
        "_OIDC_TEXTFELDER": _konstante("_OIDC_TEXTFELDER"),
        "Depends": lambda f=None: None, "require_local_auth": None,
        "_note_activity": lambda u, r: None,
        "_sprot_angaben": lambda **kw: None,
    }
    for n in ("_oidc_schalter", "_oidc_konfig", "_oidc_redirect_uri",
              "_oidc_cookie", "_oidc_cookie_weg", "_oidc_zurueck", "oidc_callback",
              "_oidc_einloesen_ablauf", "_oidc_ad_modus", "oidc_status",
              "oidc_einstellungen_lesen", "oidc_einstellungen_setzen",
              "_oidc_zugaenge_holen", "_idp_zugaenge_uebernehmen",
              "_oidc_ursprung", "_oidc_ursprung_adresse", "_oidc_start_umleitung",
              "_oidc_ursprung_sig", "_oidc_app_ursprung", "_oidc_app_parameter",
              "_oidc_office_ursprung", "_oidc_office_ursprung_zulaessig",
              "_oidc_app_freigabe", "oidc_app_bestaetigung", "oidc_app_bestaetigen",
              "_oidc_nur_eigene_seite", "_oidc_fremde_seite_antwort",
              "_oidc_app_einloesen_ablauf", "_addin_postfach_verknuepfen", "logout", "oidc_start",
              "_oidc_braucht_2fa", "_oidc_bindung_festschreiben", "_totp_code_pruefen",
              "oidc_bindungen_lesen", "oidc_bindung_loesen", "_oidc_ad_claim"):
        fn = FUNK[n]
        fn2 = ast.FunctionDef(name=fn.name, args=fn.args, body=fn.body, decorator_list=[],
                              returns=None, type_params=[]) if isinstance(fn, ast.FunctionDef) else \
            ast.AsyncFunctionDef(name=fn.name, args=fn.args, body=fn.body, decorator_list=[],
                                 returns=None, type_params=[])
        mod = ast.fix_missing_locations(ast.Module(body=[fn2], type_ignores=[]))
        exec(compile(mod, "main.py", "exec"), ns)  # noqa: S102
    # Konten-Module als Attrappen mit der ECHTEN Signatur der benutzten Wege
    import backend
    for system in ("jira", "confluence", "sap", "vemas"):
        mod = types.ModuleType("backend.%s_accounts" % system)
        k = (konten or {}).get(system, {})

        def _anm(user, token, _s=system, _k=k):
            log["zugang"].append(("sitzung", _s, user, token))
            if _k.get("fehler"):
                raise RuntimeError("Server lehnt den Token ab: HTTP 401")
            return {"angemeldet": True}

        def _spe(user, felder, _s=system):
            log["zugang"].append(("speichern", _s, user, dict(felder)))
            return {}

        mod.sitzung_anmelden = _anm
        mod.speichern = _spe
        mod.zugang_info = lambda user, _k=k: {"ausgesetzt": bool(_k.get("ausgesetzt"))}

        def _ziel(user, wert, _s=system, _k=k):
            log["zugang"].append(("ziel", _s, user))
            return dict(_k.get("ziel", {"feld": "password", "benutzer": "U", "unveraendert": False}))

        mod.idp_kennwort_ziel = _ziel
        sys.modules[mod.__name__] = mod
        setattr(backend, mod.__name__.rsplit(".", 1)[1], mod)
    return ns, log


# Namen, die der Server von sich kennt (Attrappe der Host-Pruefung), und das
# ECHTE addin-Modul mit steuerbarer fester Basis (statt backend.config).
SERVER_NAMEN = {"jarvis.beispiel.de", "192.0.2.30", "localhost", "127.0.0.1"}
CORS_HOST = "cors.beispiel.de"     # steht in cors_origins: FREMDE Ursprungsadresse
from backend import host_pruefung as _HP_ECHT  # noqa: E402
_HP_EINST = {"erlaubte_hostnamen": ",".join(sorted(SERVER_NAMEN)),
             "cors_origins": "https://%s, https://%s:9443" % (CORS_HOST, CORS_HOST)}
_HP_ECHT.einstellungen_quelle(lambda k, d=None: _HP_EINST.get(k, d), None, port=443)
from backend import addin as _addin_echt  # noqa: E402
_ADDIN_FEST = {"basis": ""}
_addin_echt._feste_basis = lambda: _ADDIN_FEST["basis"]

EINST = {"oidc_aktiv": True, "oidc_issuer": ISS, "oidc_client_id": CID,
         "oidc_client_secret": "geheim", "ad_server": "dc.beispiel", "ad_domain": "firma.local"}

# Netz des Moduls durch Attrappen ersetzen; die Token-Pruefung bleibt ECHT.
O.discovery = lambda issuer, ctx, neu=False: DOC
O.jwks = lambda uri, ctx, neu=False: JWKS
_tausch = {"tok": None, "access": "AT"}
O.code_tauschen_voll = lambda doc, cid, sec, code, ru, ver, ctx: {
    "id_token": _tausch["tok"], "access_token": _tausch["access"]}
_ui = {"antwort": {}, "aufrufe": []}


def _userinfo_attrappe(doc, access_token, ctx, sub):
    _ui["aufrufe"].append((access_token, sub))
    if isinstance(_ui["antwort"], Exception):
        raise _ui["antwort"]
    return dict(_ui["antwort"])


O.userinfo = _userinfo_attrappe


def _vorgang(nonce=NONCE):
    w, h = O.browser_bindung()
    st = O.VORGAENGE.neu({"nonce": nonce, "verifier": "v", "bindung": h,
                          "redirect_uri": "https://r/cb", "issuer": ISS, "client_id": CID})
    return st, w


def _callback(tok=None, query_extra=None, cookie=True, state=None, einst=None, **kw):
    ns, log = _ns(einst or EINST, **kw)
    st, w = _vorgang()
    _tausch["tok"] = tok if tok is not None else signieren(claims())
    q = {"state": state if state is not None else st, "code": "C"}
    q.update(query_extra or {})
    resp = asyncio.run(ns["oidc_callback"](_Req(q, {"__Host-jarvis_oidc": w} if cookie else {})))
    return resp, log


def _ziel(resp):
    return resp.headers.get("location", "")


r, log = _callback()
pruefe(r.status_code == 303 and _ziel(r) == "/?anmeldung=idp", "Erfolg: 303 auf /?anmeldung=idp")
schein = (r.cookies.get("__Host-jarvis_oidc_schein") or (None, {}))
pruefe(bool(schein[0]) and schein[1].get("httponly") and schein[1].get("secure")
       and schein[1].get("samesite") == "lax", "Einloese-Schein im HttpOnly-/Secure-Cookie (Lax)")
pruefe(schein[0] not in _ziel(r), "Schein steht NICHT in der Adresse")
pruefe(r.cookies.get("__Host-jarvis_oidc", ("x",))[0] is None, "Vorgangs-Cookie wird geloescht")
pruefe(log.get("freigabe") == ["m.muster"], "Freigabe ueber das Dienstkonto mit dem normierten Namen")

r, log = _callback(state="erfunden")
pruefe(_ziel(r) == "/?idp_fehler=abgelaufen" and not log.get("freigabe"),
       "unbekannter state -> abgelaufen, keine Freigabepruefung")
r, log = _callback(cookie=False)
pruefe(_ziel(r) == "/?idp_fehler=abgelaufen", "Vorgang ohne Browser-Cookie -> abgewiesen (Login-CSRF)")
ns, _ = _ns(EINST)
st, w = _vorgang()
_tausch["tok"] = signieren(claims())
asyncio.run(ns["oidc_callback"](_Req({"state": st, "code": "C"}, {"__Host-jarvis_oidc": w})))
r2 = asyncio.run(ns["oidc_callback"](_Req({"state": st, "code": "C"}, {"__Host-jarvis_oidc": w})))
pruefe(_ziel(r2) == "/?idp_fehler=abgelaufen", "derselbe state ein zweites Mal -> abgewiesen")
r, log = _callback(query_extra={"error": "access_denied"})
pruefe(_ziel(r) == "/?idp_fehler=abgebrochen", "Fehler des IdP -> abgebrochen")
r, log = _callback(tok=signieren(claims(nonce="fremd")))
pruefe(_ziel(r) == "/?idp_fehler=token" and not log["versuche"],
       "ungueltiges Token -> Fehler, KEIN Fehlversuch des Kontos")
r, log = _callback(tok=signieren(claims(preferred_username="JARVIS")))
pruefe(_ziel(r) == "/?idp_fehler=lokal" and not log.get("freigabe"),
       "Name 'JARVIS' (lokales Konto) -> abgewiesen")
r, log = _callback(tok=signieren(claims(preferred_username="firma\\jarvis")))
pruefe(_ziel(r) == "/?idp_fehler=lokal", "Name 'firma\\jarvis' -> abgewiesen")
r, log = _callback(gesperrt=JSONResponse({}, 423))
pruefe(_ziel(r) == "/?idp_fehler=gesperrt", "gesperrtes Konto -> abgewiesen")
r, log = _callback(freigabe="fehler")
pruefe(_ziel(r) == "/?idp_fehler=pruefung" and "__Host-jarvis_oidc_schein" not in r.cookies,
       "Freigabe nicht pruefbar -> kein Schein (fail-closed)")

# Start unter einem anderen Namen als die Rueckkehradresse (DEV 2026-11-19):
# das __Host-Cookie gilt nur fuer den Start-Host, die Rueckkehr kaeme ohne
# Cookie an. Gemessen wird die ENTSCHEIDUNG, ausgefuehrt, nicht ihr Text.
ns, _ = _ns(EINST)
_um = ns["_oidc_start_umleitung"]
_rq = _Req()   # base_url https://jarvis.beispiel.de/
pruefe(_um(_rq, "https://jarvis.beispiel.de/api/login/oidc/callback") is None,
       "Positivkontrolle: gleicher Ursprung -> keine Umleitung")
pruefe(_um(_rq, "https://JARVIS.beispiel.de:443/api/login/oidc/callback") is None,
       "gleicher Ursprung mit Standardport und Grossschreibung -> keine Umleitung")
pruefe(_um(_rq, "https://192.0.2.30/api/login/oidc/callback")
       == "https://192.0.2.30/api/login/oidc/start?umgeleitet=1",
       "anderer Host -> Start zuerst unter der Rueckkehradresse")
pruefe(_um(_rq, "https://jarvis.beispiel.de:8443/cb")
       == "https://jarvis.beispiel.de:8443/api/login/oidc/start?umgeleitet=1",
       "anderer Port -> Umleitung samt Port")
pruefe(_um(_rq, "https://[2001:db8::1]/cb") == "https://[2001:db8::1]/api/login/oidc/start?umgeleitet=1",
       "IPv6-Rueckkehradresse in Klammern")
pruefe(_um(_Req(query={"umgeleitet": "1"}), "https://192.0.2.30/cb") is None,
       "nach einer Umleitung keine zweite (Schleifenschutz)")
pruefe(_um(_rq, "") is None and _um(_rq, "kaputt") is None,
       "leere/unbrauchbare Rueckkehradresse -> keine Umleitung")
pruefe(any(isinstance(c, ast.Call) and ast.unparse(c.func) == "_oidc_start_umleitung"
           for c in ast.walk(FUNK["oidc_start"])),
       "oidc_start fragt die Umleitung ab")
_st_baum = ast.unparse(FUNK["oidc_start"])
pruefe(0 <= _st_baum.find("_oidc_start_umleitung(") < _st_baum.find("VORGAENGE.neu("),
       "Umleitung VOR dem Anlegen des Vorgangs (kein verwaister state)")
r, log = _callback(cookie=False)
pruefe(any("kein Cookie" in str(kw.get("grund", "")) for _a, kw in log["sicherheit"]),
       "fehlendes Cookie wird im Grund benannt")
r, log = _callback(cookie=True)
pruefe(not any("kein Cookie" in str(kw.get("grund", "")) for _a, kw in log["sicherheit"]),
       "Gegenkontrolle: mit passendem Cookie kein solcher Grund")
r, log = _callback(freigabe="nein")
pruefe(_ziel(r) == "/?idp_fehler=keine_freigabe", "keine Freigabe -> abgewiesen")
r, log = _callback(lizenz=False)
pruefe(_ziel(r) == "/?idp_fehler=lizenz", "Lizenzgrenze -> abgewiesen")
r, log = _callback(einst=dict(EINST, oidc_aktiv=False))
pruefe(_ziel(r) == "/?idp_fehler=nicht_eingerichtet", "IdP-Anmeldung aus -> nicht eingerichtet")
r, log = _callback(einst=dict(EINST, ad_server=""))
pruefe(_ziel(r) == "/?idp_fehler=nicht_eingerichtet", "ohne AD -> nicht eingerichtet")
r, log = _callback(einst=dict(EINST, oidc_client_secret="JGS1:verpackt"))
pruefe(_ziel(r) == "/?idp_fehler=nicht_eingerichtet", "verpacktes, unlesbares Secret -> nicht eingerichtet")
pruefe(any(a == "anmeldung_fehlgeschlagen" and kw.get("weg") == "oidc" for a, kw in log["sicherheit"]),
       "Fehlschlag steht im Sicherheitsprotokoll (weg=oidc)")


def _mit_anker(daten):
    """Schein/Code wie aus dem Callback: traegt Issuer und Anker. ``sub`` des
    Pruefstands: "x1" fuer m.muster (wie claims()), sonst je Konto eigen."""
    daten = dict(daten)
    if "anker" not in daten:
        k = daten.get("konto", "")
        daten.update(issuer=ISS, anker=O.anker(ISS, "x1" if k == "m.muster" else "sub-" + k))
    return daten


def _einloesen(schein_daten=None, body=None, einst=None, schein_id=None, cookies=None, **kw):
    ns, log = _ns(einst or EINST, **kw)
    sid = schein_id or O.SCHEINE.neu(_mit_anker(schein_daten or {"konto": "m.muster"}))
    resp = asyncio.run(ns["_oidc_einloesen_ablauf"](
        _Req(cookies=dict(cookies or {}, **{"__Host-jarvis_oidc_schein": sid}), body=body)))
    return resp, json.loads(resp.body), log, sid


def _schein(konto="m.muster", sub="x1", **extra):
    """Schein wie aus dem Callback: mit Issuer und Anker (Befund Mythos 5.2, Punkt 4)."""
    d = {"konto": konto, "issuer": ISS, "anker": O.anker(ISS, sub)}
    d.update(extra)
    return d


r, d, log, sid = _einloesen(_schein())
pruefe(r.status_code == 200 and d.get("success")
       and log["token"] == [("m.muster", {"mit_2fa": False, "per_idp": True})],
       "Sitzung ohne 'mit 2FA' und ohne 'erhoeht', nur mit 'per IdP' (Zahnrad ohne Code, "
       "Betreiberentscheid 2026-12-13)")
r, d, log, _ = _einloesen(schein_id=sid)
pruefe(r.status_code == 401 and d.get("abgelaufen") and not log["token"], "Schein ist einmalig")
r, d, log, _ = _einloesen(schein_id="erfunden")
pruefe(r.status_code == 401 and not log["token"], "unbekannter Schein -> 401")

# Betreiberentscheid 2026-11-29 (Befund Mythos 5.2, Punkt 5 – loest den vom
# 2026-11-20 ab): Nicht-Admins mit eigener 2FA geben nach der IdP-Rueckkehr
# ihren Code ein, wie bei der Kennwortanmeldung. Administratoren werden nicht
# gefragt (Rechte erst am Zahnrad). Die MFA des IdP zaehlt nie als Faktor –
# auch nicht mit altem "oidc_mfa_anerkennen" oder altem Schein "mfa_belegt".
TOTP = {"totp_enabled": True, "totp_secret": "S"}
r, d, log, sid = _einloesen(_schein(), auth_state=TOTP)
pruefe(not d.get("success") and d.get("requires_totp") and not log["token"],
       "Konto mit eigener 2FA ohne Code: requires_totp, KEINE Sitzung")
pruefe(O.SCHEINE.lesen(sid) is not None, "... der Schein bleibt fuer die Code-Eingabe gueltig")
r, d, log, _ = _einloesen(schein_id=sid, auth_state=TOTP, body={"totp_code": "000000"})
pruefe(not d.get("success") and r.status_code == 401 and d.get("requires_totp")
       and log["versuche"] == ["m.muster"] and not log["token"],
       "falscher Code: 401, Fehlversuch des Kontos, keine Sitzung")
r, d, log, _ = _einloesen(schein_id=sid, auth_state=TOTP, body={"totp_code": "123456"})
pruefe(d.get("success") and log["token"] == [("m.muster", {"mit_2fa": True, "per_idp": True})],
       "richtiger Code: Sitzung mit Merkmal 'mit 2FA'")
r, d, log, _ = _einloesen(schein_id=sid, auth_state=TOTP, body={"totp_code": "123456"})
pruefe(r.status_code == 401 and not log["token"], "... und der Schein ist danach verbraucht")
_sid3 = O.SCHEINE.neu(_schein())
for _i in range(O.SCHEIN_MAX_VERSUCHE):
    r, d, log, _ = _einloesen(schein_id=_sid3, auth_state=TOTP, body={"totp_code": "000000"})
pruefe(d.get("abgelaufen") and not d.get("requires_totp") and O.SCHEINE.lesen(_sid3) is None,
       "nach SCHEIN_MAX_VERSUCHE falschen Codes ist der Schein verbraucht (neu ueber den IdP)")
r, d, log, _ = _einloesen(schein_id=_sid3, auth_state=TOTP, body={"totp_code": "123456"})
pruefe(not log["token"], "... auch der richtige Code hilft dann nicht mehr")
ns_u, _lg = _ns(EINST, auth_state=TOTP)


def _unlesbar(u):
    raise AuthStateUnlesbar("kaputt")


ns_u["_get_user_auth_state"] = _unlesbar
_sid4 = O.SCHEINE.neu(_schein())
try:
    asyncio.run(ns_u["_oidc_einloesen_ablauf"](_Req(cookies={"__Host-jarvis_oidc_schein": _sid4})))
    pruefe(False, "unlesbarer Anmeldestand -> fail-closed (durchgegangen!)")
except AuthStateUnlesbar:
    pruefe(not _lg["token"], "unlesbarer Anmeldestand -> fail-closed (keine Sitzung, 503 aussen)")
ALT = dict(EINST, oidc_mfa_anerkennen=True, oidc_mfa_nachweis="")
r, d, log, _ = _einloesen(_schein(mfa_belegt=True), einst=ALT, auth_state=TOTP, admin=True)
pruefe(d.get("success") and log["token"] == [("m.muster", {"mit_2fa": False, "per_idp": True})]
       and d.get("is_admin") is False and d.get("admin_konto") is True
       and log["kontext"] == [("m.muster", False, False)],
       "Admin + alter Schalter + alter Schein 'mfa_belegt': kein Code, KEIN 'mit 2FA', keine Admin-Rechte")
r, d, log, _ = _einloesen(_schein(), admin=True)
pruefe(d.get("success") and d.get("is_admin") is False and d.get("admin_konto") is True
       and not d.get("requires_totp") and not d.get("requires_totp_setup")
       and log["kontext"] == [("m.muster", False, False)],
       "Admin: keine Code-Abfrage, keine Einrichtung, Sitzung ohne Admin-Rechte")
r, d, log, _ = _einloesen()
pruefe(d.get("admin_konto") is False, "Nicht-Admin: kein Zahnrad (admin_konto false)")
r, d, log, _ = _einloesen(gesperrt=JSONResponse({"error": "gesperrt"}, 423))
pruefe(r.status_code == 423 and not log["token"], "gesperrtes Konto beim Einloesen -> keine Sitzung")
r, d, log, _ = _einloesen(einst=dict(EINST, oidc_aktiv=False))
pruefe(r.status_code == 401 and not log["token"], "IdP-Anmeldung inzwischen aus -> keine Sitzung")
r, d, log, _ = _einloesen(block={"reason": "x", "incidents": []}, admin=True)
pruefe(d.get("account_blocked") and d.get("is_admin") is False, "gesperrter Account (Sicherheit): nur Sperrhinweis")


abschnitt("2a. Abmelden ohne IdP-Abmeldeseite, prompt=login nur nach Abmelden (2026-11-27/-29)")
r, log = _callback()
sch = O.SCHEINE.lesen((r.cookies.get("__Host-jarvis_oidc_schein") or ("",))[0]) or {}
pruefe(sch.get("konto") and "id_token" not in sch,
       "Callback legt kein id_token in den Einloese-Schein (wird nicht mehr gebraucht)")
r, d, log, _ = _einloesen({"konto": "m.muster"})
_mk = r.cookies.get("__Host-jarvis_idp") or (None, {})
pruefe(d.get("success") and bool(_mk[0]), "Positivkontrolle: Einloesen setzt das IdP-Merkmal")
pruefe(_mk[1].get("max_age", "fehlt") is None and _mk[1].get("httponly") and _mk[1].get("secure"),
       "IdP-Merkmal ist ein Sitzungs-Cookie (ohne Max-Age, HttpOnly, Secure)")
pruefe(log.get("sitzung_kw") == [{"bis_browserende": True}],
       "Jarvis-Sitzung der IdP-Anmeldung endet mit dem Browser (bis_browserende)")
pruefe((O.IDP_SITZUNGEN.lesen(_mk[0]) or {}) == {"konto": "m.muster"},
       "Merkmal verweist nur auf das Konto (kein id_token)")
r, d, log, _ = _einloesen(schein_id="erfunden")
pruefe("__Host-jarvis_idp" not in r.cookies, "abgewiesenes Einloesen setzt kein Merkmal")
pruefe("__Host-jarvis_idp_ab" not in r.cookies,
       "abgewiesenes Einloesen laesst die Abmelde-Marke unberuehrt")
r, d, log, _ = _einloesen(schein_id="erfunden", cookies={"__Host-jarvis_idp_ab": "1"})
pruefe("__Host-jarvis_idp_ab" not in r.cookies,
       "abgewiesenes Einloesen mit Abmelde-Marke: Marke bleibt (naechster Versuch wieder prompt=login)")
r, d, log, _ = _einloesen({"konto": "m.muster"}, cookies={"__Host-jarvis_idp_ab": "1"})
pruefe(d.get("success") and (r.cookies.get("__Host-jarvis_idp_ab") or ("x",))[0] is None,
       "erfolgreiches Einloesen entfernt die Abmelde-Marke (2026-11-29)")

_disc_aufrufe = []


def _disc_zaehlen(issuer, ctx, neu=False):
    _disc_aufrufe.append(issuer)
    return DOC


def _abmelden(cookies=None):
    ns, log = _ns(EINST)
    req = _Req(cookies=cookies, headers={"Authorization": "Bearer m.muster:123:SIG"})
    r = asyncio.run(ns["logout"](req, "m.muster"))
    return r, json.loads(r.body), log


O.discovery = _disc_zaehlen
k7 = O.IDP_SITZUNGEN.neu({"konto": "m.muster"})
r, d, log = _abmelden({"__Host-jarvis_idp": k7})
pruefe(d.get("ok") and log.get("widerrufen") == ["SIG"], "Positivkontrolle: /api/logout widerruft das Token")
pruefe(set(d) == {"ok"}, "/api/logout nennt KEIN Weiterleitungsziel (Browser bleibt bei Jarvis): %s"
       % sorted(d))
pruefe(not _disc_aufrufe, "/api/logout fragt den IdP nicht (keine Abmeldung dort)")
pruefe((r.cookies.get("__Host-jarvis_idp") or ("x",))[0] is None,
       "/api/logout loescht das IdP-Merkmal (naechste IdP-Anmeldung mit prompt=login)")
pruefe(O.IDP_SITZUNGEN.lesen(k7) is None, "/api/logout raeumt den Eintrag des Merkmals ab")
_ab = r.cookies.get("__Host-jarvis_idp_ab") or (None, {})
pruefe(_ab[0] and _ab[1].get("httponly") and _ab[1].get("secure"),
       "/api/logout setzt die Abmelde-Marke (naechste IdP-Anmeldung mit prompt=login)")
pruefe(isinstance(_ab[1].get("max_age"), int) and _ab[1]["max_age"] >= 86400,
       "Abmelde-Marke ueberlebt das Schliessen des Browsers (Max-Age >= 1 Tag): %r"
       % (_ab[1].get("max_age"),))
r, d, log = _abmelden()
pruefe(d.get("ok") and set(d) == {"ok"} and "__Host-jarvis_idp" not in r.cookies,
       "Kennwortanmeldung: Abmeldung wie bisher, ohne IdP-Merkmal")
pruefe(bool((r.cookies.get("__Host-jarvis_idp_ab") or (None,))[0]),
       "Kennwortanmeldung: Abmelden setzt die Abmelde-Marke ebenso (fruehere IdP-Sitzung im Browser)")
O.discovery = lambda issuer, ctx, neu=False: DOC


def _start(cookies=None):
    ns, _ = _ns(EINST)
    r = asyncio.run(ns["oidc_start"](_Req(cookies=cookies)))
    return parse_qs(urlparse(r.headers.get("location", "")).query)


# Mittelweg (Betreiberentscheid 2026-11-29): prompt=login NUR nach Abmelden.
qs = _start({"__Host-jarvis_idp_ab": "1"})
pruefe(qs.get("state") and qs.get("prompt") == ["login"],
       "Positivkontrolle: Start nach Abmelden (Marke da): IdP muss neu anmelden (prompt=login)")
qs = _start()
pruefe(qs.get("state") and "prompt" not in qs,
       "Start ohne Marke (erster Besuch / Browser geschlossen): offene IdP-Sitzung darf gelten")
qs = _start({"__Host-jarvis_idp": "irgendwas"})
pruefe(qs.get("state") and "prompt" not in qs,
       "Start mit IdP-Merkmal, ohne Marke: IdP-Sitzung darf weiter gelten")
qs = _start({"__Host-jarvis_idp": "irgendwas", "__Host-jarvis_idp_ab": "1"})
pruefe(qs.get("prompt") == ["login"],
       "Start mit IdP-Merkmal UND Marke: die Abmeldung entscheidet (prompt=login)")


abschnitt("2b. Zugangsdaten aus dem IdP: Callback und Einloesen")
GEHEIM = {"jira_pat": "GEH-JIRA-1", "confluence_pat": "GEH-CONF-2", "sap_pwd": "GEH-SAP-3",
          "vemas_pwd": "GEH-VEMAS-4"}


def _schein_aus(r):
    sid = (r.cookies.get("__Host-jarvis_oidc_schein") or (None,))[0]
    return O.SCHEINE.lesen(sid) if sid else None


_ui.update(antwort={}, aufrufe=[])
r, log = _callback(tok=signieren(claims(**GEHEIM)))
sch = _schein_aus(r) or {}
if _ziel(r) != "/?anmeldung=idp" or not sch:
    print("ABBRUCH: Callback mit Zugangs-Claims ohne Schein (%s)" % _ziel(r), file=sys.stderr)
    sys.exit(1)
pruefe(sch.get("zugaenge") == {"jira": "GEH-JIRA-1", "confluence": "GEH-CONF-2",
                               "sap": "GEH-SAP-3", "vemas": "GEH-VEMAS-4"},
       "Claims im id_token -> alle vier im Einloese-Schein")
pruefe(not _ui["aufrufe"], "Claims im id_token -> KEINE Anfrage an userinfo")
pruefe(not any(w in a for a in log["ausgaben"] for w in GEHEIM.values()),
       "kein Geheimnis in einer Protokollzeile des Callbacks")
pruefe(not any(w in _ziel(r) for w in GEHEIM.values()), "kein Geheimnis in der Weiterleitung")

_ui.update(antwort={"sub": "x1", "jira_pat": "UI-PAT"}, aufrufe=[])
r, log = _callback()
sch = _schein_aus(r) or {}
pruefe(sch.get("zugaenge") == {"jira": "UI-PAT"} and _ui["aufrufe"] == [("AT", "x1")],
       "id_token ohne Claims -> userinfo mit Access-Token und sub des id_token")
_ui.update(antwort=O.OidcFehler("weg", "nicht_erreichbar"), aufrufe=[])
r, log = _callback()
pruefe(_ziel(r) == "/?anmeldung=idp" and (_schein_aus(r) or {}).get("zugaenge") == {},
       "userinfo scheitert -> Anmeldung geht trotzdem, ohne Zugangsdaten")
_ui.update(antwort={"sub": "x1", "jira_pat": "UI-PAT"}, aufrufe=[])
r, log = _callback(freigabe="nein")
pruefe(_ziel(r) == "/?idp_fehler=keine_freigabe" and not _ui["aufrufe"]
       and "__Host-jarvis_oidc_schein" not in r.cookies,
       "abgewiesenes Konto -> keine userinfo-Anfrage, kein Schein")
_ui.update(antwort={}, aufrufe=[])

ALLE = [{"system": "sap", "art": "kennwort", "feld": "password"},
        {"system": "vemas", "art": "kennwort", "feld": "password"},
        {"system": "jira", "art": "token", "feld": "api_token"},
        {"system": "confluence", "art": "token", "feld": "api_token"}]
ZUG = {"jira": "GEH-JIRA-1", "confluence": "GEH-CONF-2", "sap": "GEH-SAP-3", "vemas": "GEH-VEMAS-4"}


def _mit_zug(zugaenge=None, **kw):
    return _einloesen({"konto": "m.muster",
                       "zugaenge": ZUG if zugaenge is None else zugaenge}, **kw)


r, d, log, _ = _mit_zug(anmeldungen=ALLE)
pruefe(d.get("success") and sorted(d.get("idp_zugaenge") or []) == ["confluence", "jira", "sap", "vemas"],
       "alle vier faellig -> alle vier angemeldet, Antwort nennt die Systeme")
pruefe(("sitzung", "jira", "m.muster", "GEH-JIRA-1") in log["zugang"]
       and ("sitzung", "confluence", "m.muster", "GEH-CONF-2") in log["zugang"],
       "Jira/Confluence ueber sitzung_anmelden (Pruefung gegen den Server)")
pruefe(("speichern", "sap", "m.muster", {"password": "GEH-SAP-3"}) in log["zugang"]
       and ("speichern", "vemas", "m.muster", {"password": "GEH-VEMAS-4"}) in log["zugang"],
       "SAP/VEMAS: Kennwort aus dem Claim ueber speichern in das Feld des Moduls")
pruefe(("liste", "m.muster") in log["zugang"], "Jira/Confluence: Grundlage ist die Liste des zweiten Schritts")
pruefe(not any(w in r.body.decode() for w in ZUG.values()), "kein Geheimnis in der Antwort an den Browser")
pruefe(not any(w in a for a in log["ausgaben"] for w in ZUG.values()), "kein Geheimnis im Protokoll")

r, d, log, _ = _mit_zug({"jira": "GEH-JIRA-1", "confluence": "GEH-CONF-2"}, anmeldungen=[ALLE[2]])
pruefe(d.get("idp_zugaenge") == ["jira"]
       and not any(z[0] == "sitzung" and z[1] == "confluence" for z in log["zugang"]),
       "Jira/Confluence nur, wenn faellig (erlaubte persoenliche Zugaenge -> PAT-Claim ungenutzt)")
r, d, log, _ = _mit_zug(anmeldungen=[])
pruefe(sorted(d.get("idp_zugaenge") or []) == ["sap", "vemas"],
       "SAP/VEMAS haengen NICHT an der Liste des zweiten Schritts (auch bei erlaubten persoenlichen Zugaengen)")
r, d, log, _ = _mit_zug(anmeldungen=[], konten={"sap": {"ziel": {"grund": "Zugang ausgesetzt"}}})
pruefe(d.get("idp_zugaenge") == ["vemas"]
       and not any(z[:2] == ("speichern", "sap") for z in log["zugang"])
       and any("Zugang ausgesetzt" in a for a in log["ausgaben"]),
       "Modul meldet kein Ziel -> nichts gespeichert, Grund im Protokoll")
r, d, log, _ = _mit_zug(anmeldungen=[], konten={"vemas": {"ziel": {"feld": "password", "benutzer": "U",
                                                                     "unveraendert": True}}})
pruefe("vemas" in (d.get("idp_zugaenge") or [])
       and not any(z[:2] == ("speichern", "vemas") for z in log["zugang"]),
       "gespeichertes Kennwort schon gleich: angemeldet, aber NICHTS geschrieben")
r, d, log, _ = _mit_zug(anmeldungen=[], konten={"sap": {"ziel": {"feld": "hana_password", "benutzer": "H",
                                                                   "unveraendert": False}}})
pruefe(("speichern", "sap", "m.muster", {"hana_password": "GEH-SAP-3"}) in log["zugang"],
       "Feld kommt vom Modul (HANA -> hana_password)")
r, d, log, _ = _mit_zug(anmeldungen=[], darf=False)
pruefe(not any(z[0] in ("ziel", "speichern") for z in log["zugang"])
       and not set(d.get("idp_zugaenge") or []) & {"sap", "vemas"},
       "ohne Freigabe fuer SAP/VEMAS: Claim ungenutzt, Zugang nicht einmal gelesen")
r, d, log, _ = _mit_zug(anmeldungen=ALLE, konten={"jira": {"fehler": True}})
pruefe(d.get("success") and "jira" not in (d.get("idp_zugaenge") or [])
       and "confluence" in (d.get("idp_zugaenge") or []),
       "abgelehnter PAT: Anmeldung an Jarvis gelingt, nur dieses System fehlt")
r, d, log, _ = _mit_zug({}, anmeldungen=ALLE)
pruefe(d.get("success") and d.get("idp_zugaenge") == [] and not log["zugang"],
       "ohne Zugangsdaten im Schein: nichts angemeldet, Liste nicht einmal abgefragt")
r, d, log, _ = _mit_zug({"sap": "GEH-SAP-3"}, anmeldungen=ALLE)
pruefe(d.get("idp_zugaenge") == ["sap"] and ("liste", "m.muster") not in log["zugang"],
       "nur ein Kennwort-Claim: Liste des zweiten Schritts nicht abgefragt")
r, d, log, _ = _mit_zug(anmeldungen=ALLE, block={"reason": "x", "incidents": []})
pruefe(d.get("account_blocked") and not log["zugang"], "gesperrter Account: keine Zugangsdaten uebernommen")
r, d, log, sid = _einloesen({"konto": "m.muster", "zugaenge": ZUG},
                            auth_state=TOTP, anmeldungen=ALLE, body={"totp_code": "123456"})
pruefe(d.get("success") and len(d.get("idp_zugaenge") or []) == 4,
       "Konto mit eigener 2FA: nach dem Code Zugangsdaten aus dem Schein angemeldet")
r, d, log, sid = _einloesen({"konto": "m.muster", "zugaenge": ZUG},
                            auth_state=TOTP, anmeldungen=ALLE)
pruefe(d.get("requires_totp") and not log["zugang"],
       "Konto mit eigener 2FA ohne Code: noch KEINE Zugangsdaten uebernommen")


# ═══ 2c. App-Anmeldung aus den Clients (2026-11-27) ══════════════════════════
# Outlook, Excel, Browser-Erweiterung und AI-Maus melden sich ueber den IdP an
# und bekommen am Ende einen EINMAL-CODE (PKCE-gebunden) statt eines Cookies.
# Gemessen wird AUSGEFUEHRT: das echte Modul fuer die Rueckkehradressen, die
# geschnittenen Endpunkte fuer Start, Callback und Einloesen.
abschnitt("2c. App-Anmeldung aus den Clients")
import base64 as _b64  # noqa: E402
import hashlib as _hl  # noqa: E402


def pruefe_d(bed, text, detail=""):
    """Wie pruefe, nennt bei FAIL zusaetzlich den gemessenen Wert."""
    pruefe(bed, text if bed else "%s – gemessen: %s" % (text, detail))


def _pkce(verifier):
    return _b64.urlsafe_b64encode(_hl.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


VER = "v" * 20 + "Abc123_-.~" + "w" * 20          # 50 Zeichen, RFC 7636
CHA = _pkce(VER)
ZUS = "zustand_1234"
CHROME = "https://" + "ebaakmblfkohgobiloljcpommakipbcd" + ".chromiumapp.org/"
FIREFOX = "https://" + "73c2705eebd2a0cdcc633521567c0a6414f7a283" + ".extensions.allizom.org/"
LOOP = "http://127.0.0.1:53111/jarvis-anmeldung/x1/"

# Positivkontrolle: die Rechnung des Pruefstands entspricht der des Moduls –
# sonst waeren alle folgenden PKCE-Aussagen trivial (beide falsch = gleich).
pruefe(len(CHA) == 43 and O.pkce_passt(VER, CHA), "Positivkontrolle: PKCE-Rechnung stimmt mit dem Modul")
pruefe(not O.pkce_passt(VER + "x", CHA) and not O.pkce_passt("", CHA)
       and not O.pkce_passt(VER, "") and not O.pkce_passt("kurz", _pkce("kurz")),
       "PKCE: falscher, leerer oder zu kurzer verifier passt nicht")
pruefe(O.app_art("Outlook") == "outlook" and O.app_art("ai-maus") == "ai-maus"
       and O.app_art("portal") == "" and O.app_art(None) == "", "App-Arten: feste Liste")

U = "https://jarvis.beispiel.de"
pruefe(O.app_rueck("outlook", "", U) == U + "/addin/idp-fertig.html"
       and O.app_rueck("excel", "", U) == U + "/addin/idp-fertig.html",
       "Office: Rueckkehr setzt der Server selbst (Fertigseite unter /addin/)")
pruefe(O.app_rueck("outlook", "https://boese.example/x", U) == ""
       and O.app_rueck("excel", "", "") == "",
       "Office: mitgeschickte Adresse oder fehlender Ursprung -> abgewiesen")
pruefe(O.app_rueck("browser", CHROME, U) == CHROME and O.app_rueck("browser", FIREFOX, U) == FIREFOX
       and O.app_rueck("browser", CHROME + "anmeldung", U) == CHROME + "anmeldung",
       "Browser: chromiumapp.org und extensions.allizom.org der Erweiterung")
_schlecht_browser = [
    "https://boese.example/", "http://" + CHROME[8:], CHROME.replace("ebaak", "EBAAK"),
    # N5: wohlgeformt, aber FREMDE Erweiterung
    "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/",
    "https://0123456789abcdef0123456789abcdef01234567.extensions.allizom.org/",
    "https://abcdefghijklmnopabcdefghijklmno.chromiumapp.org/",      # 31 Zeichen
    "https://" + "q" * 32 + ".chromiumapp.org/",                    # q liegt nicht in a-p
    CHROME[:-1] + ".boese.example/", CHROME + "?x=1", CHROME + "#x",
    "https://" + "0123456789abcdef0123456789abcdef0123456g" + ".extensions.allizom.org/",
    LOOP]
pruefe_d(all(O.app_rueck("browser", r, U) == "" for r in _schlecht_browser),
       "Browser: fremde Hosts, http, falsche Kennung, Anhaengsel, Abfrageteil -> abgewiesen",
       str([r for r in _schlecht_browser if O.app_rueck("browser", r, U)]))
# N5: die erlaubten Kennungen sind die der EIGENEN Erweiterung – aus den
# Manifesten nachgerechnet (Chrome/Edge: sha256 des oeffentlichen Schluessels,
# Firefox: sha1 der gecko-ID, so bildet Firefox identity.getRedirectURL()).
_mf_c = json.loads((ROOT / "browser-addon" / "manifest.json").read_text(encoding="utf-8"))
_mf_f = json.loads((ROOT / "browser-addon" / "manifest.firefox.json").read_text(encoding="utf-8"))
_kid = "".join(chr(ord("a") + int(c, 16)) for c in
               hashlib.sha256(base64.b64decode(_mf_c.get("key", ""))).hexdigest()[:32]) \
    if _mf_c.get("key") else ""
_fid = hashlib.sha1(str(((_mf_f.get("browser_specific_settings") or {}).get("gecko") or {})
                        .get("id", "")).encode()).hexdigest()
pruefe_d(bool(_kid) and O.BROWSER_KENNUNGEN == frozenset({_kid, _fid}),
         "N5: erlaubte Kennungen == Kennung aus manifest.json-key + sha1(gecko-ID)",
         "%s / %s gegen %s" % (_kid, _fid, sorted(O.BROWSER_KENNUNGEN)))
pruefe(CHROME[8:40] == _kid and FIREFOX[8:48] == _fid,
       "N5: Proben-Adressen sind die der eigenen Erweiterung (sonst Positivkontrolle wertlos)")
pruefe(O.app_rueck("ai-maus", LOOP, U) == LOOP
       and O.app_rueck("ai-maus", "http://[::1]:5000/a", U) == "http://[::1]:5000/a",
       "AI-Maus: Loopback 127.0.0.1 und [::1]")
_schlecht_maus = ["http://localhost:53111/", "https://127.0.0.1:53111/", "http://127.0.0.1:80/",
                  "http://127.0.0.1:999/", "http://127.0.0.1:70000/", "http://127.0.0.2:5000/",
                  "http://127.0.0.1:5000@boese.example/", "http://127.0.0.1:5000/a?x=1",
                  "http://127.0.0.1:5000", CHROME]
pruefe_d(all(O.app_rueck("ai-maus", r, U) == "" for r in _schlecht_maus),
       "AI-Maus: kein localhost-Name, kein https, Port < 1024, fremde Adresse, Abfrageteil -> abgewiesen",
       str([r for r in _schlecht_maus if O.app_rueck("ai-maus", r, U)]))
pruefe(O.rueck_mit(LOOP, {"code": "c d", "fehler": "", "zustand": ZUS})
       == LOOP + "?code=c%20d&zustand=" + ZUS, "Rueckkehradresse: leere Werte fallen weg, Werte kodiert")


def _app_q(art, **extra):
    q = {"app": art, "challenge": CHA, "zustand": ZUS}
    q.update(extra)
    return q


def _start_app(q, einst=None):
    ns, log = _ns(EINST if einst is None else einst)
    r = asyncio.run(ns["oidc_start"](_Req(query=q)))
    return r, log


# Start: Angaben im Vorgang, Weiterleitung zum IdP wie im Portal
_vorher = set(O.VORGAENGE._d)
r, log = _start_app(_app_q("ai-maus", rueck=LOOP))
qs = parse_qs(urlparse(_ziel(r)).query)
_neu = [O.VORGAENGE._d[k][1] for k in set(O.VORGAENGE._d) - _vorher]
pruefe(r.status_code == 302 and qs.get("state") and qs.get("code_challenge")
       and qs.get("code_challenge") != [CHA],
       "Start (App): 302 zum IdP, mit EIGENEM PKCE gegenueber dem IdP (nicht dem des Clients)")
pruefe(len(_neu) == 1 and (_neu[0].get("app") or {}).get("rueck") == LOOP
       and _neu[0]["app"].get("challenge") == CHA and _neu[0]["app"].get("art") == "ai-maus",
       "Start (App): Art, Rueckkehr und challenge des Clients liegen im Vorgang")
_vorher = set(O.VORGAENGE._d)
r, log = _start_app(_app_q("ai-maus", rueck="https://boese.example/"))
pruefe(_ziel(r) == "/?idp_fehler=konfiguration" and set(O.VORGAENGE._d) == _vorher,
       "Start mit unerlaubter Rueckkehr: kein Vorgang, nichts an die fremde Adresse")
for _fall, _q in (("ohne challenge", {"app": "browser", "zustand": ZUS, "rueck": CHROME}),
                  ("ohne zustand", {"app": "browser", "challenge": CHA, "rueck": CHROME}),
                  ("unbekannte Art", _app_q("portal"))):
    r, log = _start_app(_q)
    pruefe(_ziel(r) == "/?idp_fehler=konfiguration", "Start %s -> abgewiesen" % _fall)
r, log = _start_app(_app_q("browser", rueck=CHROME), einst={})
pruefe(_ziel(r) == CHROME + "?fehler=nicht_eingerichtet&zustand=" + ZUS,
       "IdP aus: der CLIENT erfaehrt es (Fehler an seine Rueckkehr, mit zustand)")
r, log = _start_app({})
pruefe(_ziel(r).startswith("https://idp.") or parse_qs(urlparse(_ziel(r)).query).get("state"),
       "Start ohne app: Portal-Weg unveraendert")

# Umleitung auf den Namen der Rueckkehradresse: die App-Angaben reisen mit, der
# Ursprung des Office-Dialogs signiert.
ns, _ = _ns(EINST)
_u = ns["_oidc_start_umleitung"](_Req(query=_app_q("outlook")), "https://192.0.2.30/cb")
_uq = parse_qs(urlparse(_u or "").query)
pruefe(_uq.get("app") == ["outlook"] and _uq.get("challenge") == [CHA] and _uq.get("zustand") == [ZUS]
       and _uq.get("umgeleitet") == ["1"] and _uq.get("ursprung") == ["https://jarvis.beispiel.de"]
       and _uq.get("usig"), "Umleitung nimmt app/challenge/zustand und den signierten Ursprung mit")
_rq2 = _Req(query={k: v[0] for k, v in _uq.items()})
_rq2.base_url = "https://192.0.2.30/"
pruefe(ns["_oidc_app_ursprung"](_rq2) == "https://jarvis.beispiel.de",
       "nach der Umleitung gilt der signierte Ursprung (dort lief der Dialog an)")
_rq3 = _Req(query=dict(_rq2.query_params, ursprung="https://boese.example"))
_rq3.base_url = "https://192.0.2.30/"
pruefe(ns["_oidc_app_ursprung"](_rq3) == "https://192.0.2.30",
       "gefaelschter Ursprung (Signatur passt nicht) -> der eigene, nie der fremde")

# ── N1 (Befund Mythos 5.2, 2026-11-30): der Ursprung kommt nie aus dem Host-Kopf ──
# Positivkontrolle: der Aufbau unterscheidet bekannte und fremde Namen, sonst
# waeren die Abweisungen unten trivial wahr.
pruefe(ns["_oidc_office_ursprung"](_Req()) == "https://jarvis.beispiel.de",
       "N1 Positivkontrolle: bekannter Host-Kopf -> sein Ursprung")


def _boese_req(query, host="boese.example"):
    r = _Req(query=query, headers={"host": host})
    r.base_url = "https://%s/" % host
    return r


_u_b = ns["_oidc_start_umleitung"](_boese_req(_app_q("outlook")), "https://192.0.2.30/cb")
_uq_b = parse_qs(urlparse(_u_b or "").query)
pruefe_d(_u_b is not None and _uq_b.get("app") == ["outlook"]
         and "ursprung" not in _uq_b and "usig" not in _uq_b,
         "N1: Umleitung mit fremdem Host-Kopf signiert KEINEN Ursprung", str(_uq_b))
_rq_b = _boese_req({k: v[0] for k, v in _uq_b.items()}, host="192.0.2.30")
_rq_b.base_url = "https://192.0.2.30/"
pruefe(ns["_oidc_app_ursprung"](_rq_b) == "https://192.0.2.30",
       "N1: nach so einer Umleitung gilt der Name der Rueckkehradresse, nie der fremde")
pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"))) == "",
       "N1: ohne Umleitung und mit fremdem Host-Kopf -> kein Ursprung")
_p_b, _g_b = ns["_oidc_app_parameter"](_boese_req(_app_q("outlook")))
pruefe(_p_b is None and "nicht erlaubt" in _g_b,
       "N1: Office-Anmeldung unter fremdem Namen -> abgewiesen (keine Rueckkehr)")
_p_m, _g_m = ns["_oidc_app_parameter"](_boese_req(_app_q("ai-maus", rueck=LOOP)))
pruefe(_p_m is not None and _p_m.get("rueck") == LOOP,
       "N1: AI-Maus/Browser haengen nicht am Host-Kopf (Loopback bleibt erlaubt)")
pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"), host="localhost")) == "",
       "N1: nur lokal gueltiger Name (localhost) -> kein Ursprung")
# Eine Signatur ueber einen fremden Ursprung (alter Link, vor der Korrektur
# ausgestellt, oder kuenftig ein anderer Fehler) traegt allein nicht.
_sig_b = ns["_oidc_ursprung_sig"]("https://boese.example")
_rq_s = _Req(query=dict(_app_q("outlook"), ursprung="https://boese.example", usig=_sig_b),
             headers={"host": "192.0.2.30"})
_rq_s.base_url = "https://192.0.2.30/"
pruefe(ns["_oidc_app_ursprung"](_rq_s) == "https://192.0.2.30",
       "N1: gueltig signierter, aber fremder Ursprung -> abgewiesen")
_alt_sig = hmac.new(b"pruefstand-geheimnis", b"oidc-ursprung:https://jarvis.beispiel.de",
                    hashlib.sha256).hexdigest()[:32]
_rq_alt = _Req(query=dict(_app_q("outlook"), ursprung="https://jarvis.beispiel.de", usig=_alt_sig),
               headers={"host": "192.0.2.30"})
_rq_alt.base_url = "https://192.0.2.30/"
pruefe(ns["_oidc_app_ursprung"](_rq_alt) == "https://192.0.2.30",
       "N1: Signatur im alten Format (vor der Korrektur) gilt nicht mehr")
# ── N1-Nachtrag (2026-12-08): "ohne addin_base_url gilt weiter jeder Name der
# Host-Liste samt cors_origins und jeder Port" ──
# Messaufbau: der cors-Host kommt als ANFRAGE durch (sonst waere die Probe
# trivial wahr – er waere schon an der allgemeinen Liste gescheitert).
if not _HP_ECHT.erlaubt(CORS_HOST) or not _HP_ECHT.erlaubt("jarvis.beispiel.de:8443"):
    print("ABBRUCH: Messaufbau – cors-Host/fremder Port stehen nicht in der Host-Liste",
          file=sys.stderr)
    sys.exit(2)
for _h in (CORS_HOST, CORS_HOST + ":9443"):
    pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"), host=_h)) == "",
           "N1-Nachtrag: Host aus cors_origins (%s) -> kein Ursprung" % _h)
for _h in ("jarvis.beispiel.de:8443", "jarvis.beispiel.de:6080", "192.0.2.30:3389"):
    pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"), host=_h)) == "",
           "N1-Nachtrag: eigener Name mit fremdem Port (%s) -> kein Ursprung" % _h)
pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"), host="jarvis.beispiel.de:443"))
       == "https://jarvis.beispiel.de",
       "N1-Nachtrag: eigener Name mit Port 443 bleibt (Ursprung ohne Port)")
_u_c = ns["_oidc_start_umleitung"](_boese_req(_app_q("outlook"), host=CORS_HOST),
                                   "https://192.0.2.30/cb")
_uq_c = parse_qs(urlparse(_u_c or "").query)
pruefe_d(_u_c is not None and "ursprung" not in _uq_c and "usig" not in _uq_c,
         "N1-Nachtrag: Umleitung unter cors-Host signiert KEINEN Ursprung", str(_uq_c))
for _urs in ("https://" + CORS_HOST, "https://jarvis.beispiel.de:8443"):
    _rq_n = _Req(query=dict(_app_q("outlook"), ursprung=_urs, usig=ns["_oidc_ursprung_sig"](_urs)),
                 headers={"host": "192.0.2.30"})
    _rq_n.base_url = "https://192.0.2.30/"
    pruefe(ns["_oidc_app_ursprung"](_rq_n) == "https://192.0.2.30",
           "N1-Nachtrag: gueltig signierter Ursprung %s -> abgewiesen" % _urs)
_p_c, _g_c = ns["_oidc_app_parameter"](_boese_req(_app_q("excel"), host=CORS_HOST))
pruefe(_p_c is None and "nicht erlaubt" in _g_c,
       "N1-Nachtrag: Office-Anmeldung unter cors-Host -> abgewiesen")

# Feste Add-in-Basis: sie gilt, der Host-Kopf spielt keine Rolle.
_ADDIN_FEST["basis"] = "https://addin.beispiel.de"
try:
    pruefe(ns["_oidc_app_ursprung"](_boese_req(_app_q("outlook"))) == "https://addin.beispiel.de",
           "N1: feste Add-in-Basis gilt auch bei fremdem Host-Kopf")
    _sig_f = ns["_oidc_ursprung_sig"]("https://jarvis.beispiel.de")
    _rq_f = _Req(query=dict(_app_q("outlook"), ursprung="https://jarvis.beispiel.de", usig=_sig_f))
    pruefe(ns["_oidc_app_ursprung"](_rq_f) == "https://addin.beispiel.de",
           "N1: mit fester Basis gilt ein anderer mitgereichter Ursprung nicht")
finally:
    _ADDIN_FEST["basis"] = ""


def _callback_app(app, **kw):
    _tok = kw.pop("tok", None)
    ns, log = _ns(kw.pop("einst", None) or EINST, **kw)
    w, h = O.browser_bindung()
    st = O.VORGAENGE.neu({"nonce": NONCE, "verifier": "v", "bindung": h,
                          "redirect_uri": "https://r/cb", "issuer": ISS, "client_id": CID,
                          "app": app})
    _tausch["tok"] = _tok or signieren(claims())
    resp = asyncio.run(ns["oidc_callback"](_Req({"state": st, "code": "C"},
                                                {"__Host-jarvis_oidc": w})))
    return resp, log


APP = {"art": "ai-maus", "rueck": LOOP, "challenge": CHA, "zustand": ZUS}
# ── N5 (Befund Mythos 5.2, 2026-11-30): AI-Maus und Browser erst nach Bestaetigung ──
pruefe(O.APP_ARTEN_MIT_BESTAETIGUNG == ("browser", "ai-maus"),
       "N5: Bestaetigung fuer die Arten, deren Rueckkehr nicht der Server bestimmt")
_codes_vorher = set(O.APP_CODES._d)
r, log = _callback_app(APP)
_ok_cookie = (r.cookies.get("__Host-jarvis_app_ok") or (None,))[0]
pruefe_d(r.status_code == 303 and _ziel(r) == "/idp-bestaetigen" and bool(_ok_cookie),
         "N5: Callback (AI-Maus) -> Bestaetigungsseite, Schluessel nur im Cookie",
         "%s %s" % (r.status_code, _ziel(r)))
pruefe(set(O.APP_CODES._d) == _codes_vorher and "code" not in _ziel(r),
       "N5: vor dem Klick gibt es KEINEN Einmal-Code")
pruefe("__Host-jarvis_oidc_schein" not in r.cookies, "Callback (App): kein Einloese-Schein im Cookie")


EIGEN = {"sec-fetch-site": "same-origin"}     # wie fetch() der eigenen Bestaetigungsseite


def _bestaetigung(cookie, einst=None, kopf=None):
    ns, _ = _ns(EINST if einst is None else einst)
    r = asyncio.run(ns["oidc_app_bestaetigung"](_Req(cookies={"__Host-jarvis_app_ok": cookie},
                                                     headers=EIGEN if kopf is None else kopf)))
    return r, json.loads(bytes(r.body).decode() or "{}")


def _bestaetigen(cookie, body, einst=None, kopf=None):
    ns, log = _ns(EINST if einst is None else einst)
    r = asyncio.run(ns["oidc_app_bestaetigen"](
        _Req(cookies={"__Host-jarvis_app_ok": cookie} if cookie else {}, body=body,
             headers=EIGEN if kopf is None else kopf)))
    return r, json.loads(bytes(r.body).decode() or "{}"), log


r, d = _bestaetigung(_ok_cookie)
pruefe(r.status_code == 200 and d.get("art") == "ai-maus" and d.get("konto") == "m.muster"
       and set(d) == {"success", "art", "konto"},
       "N5: Seite erfaehrt Client und Konto – und sonst nichts (kein challenge, keine Zugaenge)")
r, d = _bestaetigung("geraten")
pruefe(r.status_code == 401, "N5: ohne passendes Cookie nichts zu bestaetigen")
r, d, log = _bestaetigen("", {"bestaetigt": True})
pruefe(r.status_code == 401 and set(O.APP_CODES._d) == _codes_vorher,
       "N5: Bestaetigen ohne Cookie (fremde Seite, zugeschickter Link) -> kein Code")
r, d, log = _bestaetigen(_ok_cookie, {"bestaetigt": True}, einst={})
pruefe(r.status_code == 401 and set(O.APP_CODES._d) == _codes_vorher,
       "N5: IdP inzwischen aus -> kein Code")
r, log = _callback_app(APP)
_ok_cookie = (r.cookies.get("__Host-jarvis_app_ok") or (None,))[0]
r, d, log = _bestaetigen(_ok_cookie, {"bestaetigt": True})
_cq = parse_qs(urlparse(d.get("ziel", "")).query)
_code = (_cq.get("code") or [""])[0]
pruefe(r.status_code == 200 and d.get("ziel", "").startswith(LOOP + "?") and _cq.get("zustand") == [ZUS]
       and _code and "fehler" not in _cq,
       "Bestaetigt: Ziel ist die Rueckkehr des Clients mit Einmal-Code und zustand")
pruefe((r.cookies.get("__Host-jarvis_app_ok") or ("x",))[0] is None,
       "N5: Cookie der Bestaetigung wird danach geloescht")
_eintrag = O.APP_CODES.lesen(_code)
pruefe(bool(_eintrag) and _eintrag.get("konto") == "m.muster" and _eintrag.get("challenge") == CHA
       and _eintrag.get("art") == "ai-maus", "Einmal-Code traegt Konto, Art und challenge")
pruefe("rueck" not in (_eintrag or {}) and "zustand" not in (_eintrag or {}),
       "N5: Einmal-Code traegt nur, was das Einloesen braucht")
r, d, log = _bestaetigen(_ok_cookie, {"bestaetigt": True})
pruefe(r.status_code == 401, "N5: eine Bestaetigung gilt EINMAL")
for _rumpf, _fall in (({"bestaetigt": False}, "Abbrechen"), ({"bestaetigt": "true"}, "Text 'true'"),
                      ({}, "leerer Rumpf"), (["x"], "kein Objekt")):
    r, log = _callback_app(APP)
    _k = (r.cookies.get("__Host-jarvis_app_ok") or (None,))[0]
    _vor = set(O.APP_CODES._d)
    r, d, log = _bestaetigen(_k, _rumpf)
    _cq = parse_qs(urlparse(d.get("ziel", "")).query)
    pruefe_d(r.status_code == 200 and _cq.get("fehler") == ["abgebrochen"] and "code" not in _cq
             and set(O.APP_CODES._d) == _vor,
             "N5: %s -> fehler=abgebrochen an den Client, KEIN Code" % _fall, str(d))
pruefe(any(a == "anmeldung_fehlgeschlagen" and kw.get("ergebnis") == "abgebrochen"
           for a, kw in log["sicherheit"]), "N5: Ablehnung steht im Sicherheitsprotokoll")
# ── P18 (Befund Mythos 5.2, 2026-12-07): nur die EIGENE Seite, nicht nur dieselbe Site ──
# SameSite=Lax schickt das Cookie auch von einer Nachbaradresse derselben Domaene; steht sie
# in cors_origins, liest sie die Antwort samt Code. Gemessen mit GUELTIGEM Cookie – sonst
# waere die Abweisung die des Cookies (401), nicht die des Ursprungs.
r, log = _callback_app(APP)
_k18 = (r.cookies.get("__Host-jarvis_app_ok") or (None,))[0]
r, d = _bestaetigung(_k18)
pruefe(r.status_code == 200, "P18: Positivkontrolle – das Cookie ist gueltig, die eigene Seite liest")
_FREMD = {"same-site": {"sec-fetch-site": "same-site", "origin": "https://andere.beispiel.de"},
          "cross-site": {"sec-fetch-site": "cross-site", "origin": "https://boese.example"},
          "none": {"sec-fetch-site": "none"},
          "ohne Kopf, fremder Origin": {"origin": "https://andere.beispiel.de"},
          "ohne Kopf, anderes Schema": {"origin": "http://jarvis.beispiel.de"},
          "ohne Kopf und Origin": {}}
for _fall, _kopf in _FREMD.items():
    r, d = _bestaetigung(_k18, kopf=_kopf)
    pruefe_d(r.status_code == 403 and "konto" not in d, "P18: Abfrage von %s abgewiesen" % _fall, str(d))
    _vor = set(O.APP_CODES._d)
    r, d, log = _bestaetigen(_k18, {"bestaetigt": True}, kopf=_kopf)
    pruefe_d(r.status_code == 403 and "ziel" not in d and set(O.APP_CODES._d) == _vor,
             "P18: Bestaetigen von %s -> kein Code" % _fall, str(d))
r, d = _bestaetigung(_k18)
pruefe(r.status_code == 200, "P18: die abgewiesenen Versuche verbrauchen die Freigabe nicht")
r, d, log = _bestaetigen(_k18, {"bestaetigt": True}, kopf={"origin": "https://jarvis.beispiel.de"})
pruefe_d(r.status_code == 200 and "code=" in d.get("ziel", ""),
         "P18: Browser ohne Sec-Fetch-Site mit eigenem Origin wird bedient", str(d))
pruefe("Die Anmeldung lässt sich nur auf der Bestätigungsseite bestätigen." in
       (ROOT / "backend" / "server_texte.json").read_text(encoding="utf-8"), "P18: Satz in server_texte.json")

_BR = dict(APP, art="browser", rueck=CHROME)
r, log = _callback_app(_BR)
pruefe(_ziel(r) == "/idp-bestaetigen", "N5: Browser-Erweiterung ebenfalls ueber die Bestaetigung")
_vor = set(O.APP_CODES._d)
r, log = _callback_app({"art": "outlook", "rueck": "https://jarvis.beispiel.de/addin/idp-fertig.html",
                        "challenge": CHA, "zustand": ZUS})
pruefe(_ziel(r).startswith("https://jarvis.beispiel.de/addin/idp-fertig.html?")
       and "code=" in _ziel(r) and "__Host-jarvis_app_ok" not in r.cookies,
       "N5: Office (Rueckkehr setzt der Server) ohne Zwischenschritt")
pruefe(log.get("freigabe") == ["m.muster"], "Callback (App): dieselbe Freigabepruefung wie im Portal")
r, log = _callback_app(APP, freigabe="nein")
_cq = parse_qs(urlparse(_ziel(r)).query)
pruefe(_ziel(r).startswith(LOOP + "?") and _cq.get("fehler") == ["keine_freigabe"]
       and "code" not in _cq, "Callback (App) ohne Freigabe: Fehler an den Client, KEIN Code")
r, log = _callback_app(APP, gesperrt=JSONResponse({}, 423))
pruefe(parse_qs(urlparse(_ziel(r)).query).get("fehler") == ["gesperrt"],
       "Callback (App), gesperrtes Konto: Fehler an den Client")


def _app_einloesen(body, einst=None, **kw):
    ns, log = _ns(EINST if einst is None else einst, **kw)
    r = asyncio.run(ns["_oidc_app_einloesen_ablauf"](_Req(body=body)))
    return r, json.loads(bytes(r.body).decode() or "{}"), log


def _code_neu(art="ai-maus"):
    return O.APP_CODES.neu(_mit_anker({"konto": "m.muster", "zugaenge": {}, "art": art,
                                       "challenge": CHA}))


c = _code_neu()
r, d, log = _app_einloesen({"code": c, "verifier": VER + "x"})
pruefe(r.status_code == 401 and not d.get("token") and not log["token"],
       "Einloesen mit falschem verifier: abgewiesen, kein Token")
r, d, log = _app_einloesen({"code": c, "verifier": VER})
pruefe(r.status_code == 401 and not log["token"],
       "ein falscher verifier VERBRAUCHT den Code (kein zweiter Versuch)")
c = _code_neu()
r, d, log = _app_einloesen({"code": c, "verifier": VER})
pruefe(r.status_code == 200 and d.get("success") and d.get("token") == "TOK"
       and d.get("is_admin") is False and d.get("username") == "m.muster",
       "Einloesen (AI-Maus): Bearer-Token im Koerper")
pruefe_d(log["token"] == [("m.muster", {"ohne_admin": True, "nur_ai_maus": True})],
       "AI-Maus: Sitzung OHNE Admin-Rechte und nur fuer die AI-Maus", str(log["token"]))
pruefe(not log.get("sitzung_kw"), "kein Cookie-Verfahren (_sitzung_antwort) fuer Clients")
r, d, log = _app_einloesen({"code": c, "verifier": VER})
pruefe(r.status_code == 401 and not log["token"], "derselbe Code ein zweites Mal -> abgewiesen")
for _art in ("outlook", "excel", "browser"):
    r, d, log = _app_einloesen({"code": _code_neu(_art), "verifier": VER})
    pruefe_d(log["token"] == [("m.muster", {"ohne_admin": True, "nur_ai_maus": False})],
           "%s: Sitzung ohne Admin-Rechte" % _art, str(log["token"]))
r, d, log = _app_einloesen({"code": _code_neu(), "verifier": VER}, gesperrt=JSONResponse({}, 423))
pruefe(r.status_code == 423 and not log["token"], "gesperrtes Konto: kein Token")
r, d, log = _app_einloesen({"code": _code_neu(), "verifier": VER}, einst={})
pruefe(r.status_code == 401 and not log["token"], "IdP inzwischen aus: kein Token")
r, d, log = _app_einloesen({"code": ["x"], "verifier": {"a": 1}})
pruefe(r.status_code == 401 and not log["token"], "falsche Typen im Rumpf: sauber abgewiesen")

# Begleitstellen: Route, Protokoll, Zugangsregel, Fertigseite
_dek_app = _dek(FUNK["oidc_app_einloesen"]) if "oidc_app_einloesen" in FUNK else ""
pruefe("app.post('/api/login/oidc/app-einloesen')" in _dek_app, "Route POST /api/login/oidc/app-einloesen")
pruefe(any(isinstance(c, ast.Call) and ast.unparse(c.func) == "_anmeldung_protokollieren"
           for c in ast.walk(FUNK.get("oidc_app_einloesen", ast.Module(body=[], type_ignores=[])))),
       "app-einloesen protokolliert jeden Ausgang (BSI M2)")
_zr = (ROOT / "backend" / "zugang_regel.py").read_text(encoding="utf-8")
pruefe('("POST", "/api/login/oidc/app-einloesen")' in _zr and '("GET", "/addin/idp-fertig.html")' in _zr
       and "/api/login/windows" not in _zr, "Zugangsregel: neue Wege eingetragen, Windows-Anmeldung entfernt")
_fs = (ROOT / "frontend" / "addin" / "idp-fertig.html").read_text(encoding="utf-8")
_fj = (ROOT / "frontend" / "addin" / "idp_fertig.js").read_text(encoding="utf-8")
pruefe('name="referrer" content="no-referrer"' in _fs, "Fertigseite: Adresse mit Code geht als Referer nirgends hin")
pruefe(not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", _fs), "Fertigseite: kein Inline-Skript (Inhaltsrichtlinie)")
pruefe("messageParent(" in _fj and "replaceState(" in _fj and "fetch(" not in _fj,
       "Fertigseite: reicht weiter, leert die Adresse, ruft den Server NICHT selbst")
pruefe(all(e in _zr for e in ('("GET", "/api/login/oidc/app-bestaetigung")',
                              '("POST", "/api/login/oidc/app-bestaetigen")',
                              '("GET", "/idp-bestaetigen")')),
       "N5: Zugangsregel kennt Bestaetigungsseite und ihre zwei Endpunkte")
_bs = (ROOT / "frontend" / "idp-bestaetigen.html").read_text(encoding="utf-8")
_bj = (ROOT / "frontend" / "js" / "idp_bestaetigen.js").read_text(encoding="utf-8")
pruefe(not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", _bs) and 'content="no-referrer"' in _bs,
       "N5: Bestaetigungsseite ohne Inline-Skript, ohne Referer")
pruefe("textContent = String(d.konto" in _bj and "innerHTML" not in _bj,
       "N5: Kontoname kommt als Text auf die Seite, nie als Markup")
pruefe("bestaetigt: ja === true" in _bj and "/api/login/oidc/app-bestaetigen" in _bj,
       "N5: Seite schickt die Entscheidung als echten Wahrheitswert")


# ═══ 2d. Befund Mythos 5.2 (2026-11-29): Punkte 4, 5, 6 ═══════════════════════
abschnitt("2d. Befund Mythos 5.2: Bindung iss+sub, email_verified, 2FA in Apps, Kontingent")

# ── Punkt 4a: email nur bestaetigt ────────────────────────────────────────────
_dom = {"firma.local", "firma"}
try:
    _k = O.konto_aus_claims({"email": "m.muster@firma.local", "email_verified": True}, "email", _dom)
    pruefe(_k == "m.muster", "Positivkontrolle: bestaetigte E-Mail ergibt das Konto")
except O.OidcFehler as e:
    print("ABBRUCH: bestaetigte E-Mail abgewiesen (%s) – Rest nicht deutbar" % e, file=sys.stderr)
    sys.exit(2)
for _ev, _txt in ((None, "fehlt"), (False, "false"), ("true", "Text 'true'"), (1, "Zahl 1")):
    _c = {"email": "m.muster@firma.local"}
    if _ev is not None:
        _c["email_verified"] = _ev
    try:
        O.konto_aus_claims(_c, "email", _dom)
        pruefe(False, "email_verified %s -> abgewiesen (durchgegangen!)" % _txt)
    except O.OidcFehler as e:
        pruefe(e.code == "name", "email_verified %s -> abgewiesen (%s)" % (_txt, e.code))
pruefe(O.konto_aus_claims({"preferred_username": "m.muster"}, "preferred_username", _dom) == "m.muster",
       "andere Namensclaims brauchen kein email_verified")

# ── Punkt 4b: Bindung im Modul ────────────────────────────────────────────────
_alt_datei = O.BINDUNG_DATEI
O.BINDUNG_DATEI = _SAND / "bindung_modul.json"
_a1, _a2 = O.anker(ISS, "s-1"), O.anker(ISS, "s-2")
pruefe(_a1 and _a1 != _a2 and O.anker(ISS + "/", "s-1") == _a1 and O.anker(ISS, "") == ""
       and O.anker(ISS, None) == "", "anker: Hash aus iss+sub, leer ohne sub")
pruefe(O.bindung_pruefen("k1", ISS, _a1) == "neu" and not O.BINDUNG_DATEI.exists(),
       "Positivkontrolle: unbekannt -> neu, und PRUEFEN schreibt nichts")
pruefe(O.bindung_festschreiben("k1", ISS, _a1) == "neu" and O.BINDUNG_DATEI.exists(),
       "festschreiben legt die Bindung an")
pruefe(oct(O.BINDUNG_DATEI.stat().st_mode & 0o777) in ("0o640", "0o600"),
       "Bindungsdatei nicht fuer alle lesbar (%s)" % oct(O.BINDUNG_DATEI.stat().st_mode & 0o777))
_roh = O.BINDUNG_DATEI.read_text()
pruefe("s-1" not in _roh and ISS not in _roh, "Datei traegt nur Hashes (weder sub noch Issuer im Klartext)")
pruefe(O.bindung_pruefen("k1", ISS, _a1) == "ok", "gleiches sub -> ok")
pruefe(O.bindung_pruefen("k1", ISS, _a2) == "anderes_sub",
       "gleicher Name, anderes sub (Name beim IdP umvergeben) -> anderes_sub")
pruefe(O.bindung_festschreiben("k1", ISS, _a2) == "anderes_sub"
       and O.bindung_pruefen("k1", ISS, _a1) == "ok", "festschreiben ueberschreibt eine Bindung NIE")
pruefe(O.bindung_pruefen("k2", ISS, _a1) == "anderes_konto",
       "gebundenes sub mit anderem Namen -> anderes_konto")
pruefe(O.bindung_festschreiben("k2", ISS, _a1) == "anderes_konto"
       and O.bindung_pruefen("k2", ISS, O.anker(ISS, "s-3")) == "neu",
       "festschreiben bindet ein schon gebundenes sub NICHT an ein zweites Konto")
pruefe(O.bindung_pruefen("k1", "https://anderer-idp.beispiel/", O.anker("https://anderer-idp.beispiel/", "z"))
       == "neu", "anderer Issuer: eigene Bindung (IdP-Wechsel sperrt nicht alle)")
try:
    O.bindung_pruefen("k1", ISS, "")
    pruefe(False, "Token ohne sub -> abgewiesen (durchgegangen!)")
except O.OidcFehler:
    pruefe(True, "Token ohne sub -> abgewiesen")
pruefe([e["konto"] for e in O.bindungen_uebersicht()] == ["k1"]
       and "sub" not in json.dumps(O.bindungen_uebersicht()), "Uebersicht nennt Konten, keine Hashes")
pruefe(O.bindung_loesen("k1") == 1 and O.bindung_pruefen("k1", ISS, _a2) == "neu",
       "loesen: danach bindet die naechste Anmeldung neu")
O.BINDUNG_DATEI.write_text("{kaputt")
try:
    O.bindung_pruefen("k9", ISS, _a1)
    pruefe(False, "beschaedigte Datei -> fail-closed (galt als 'keine Bindungen'!)")
except O.OidcFehler as e:
    pruefe(e.code == "pruefung", "beschaedigte Datei -> fail-closed (pruefung)")
O.BINDUNG_DATEI = _alt_datei

# ── Punkt 4c: Bindung im Ablauf (Callback prueft, Einloesen schreibt fest) ────
r, log = _callback(tok=signieren(claims(preferred_username="n.neu", sub="sub-n.neu-1")))
pruefe(_ziel(r) == "/?anmeldung=idp", "Positivkontrolle: neues Konto kommt durch den Callback")
pruefe(O.bindung_pruefen("n.neu", ISS, O.anker(ISS, "sub-n.neu-1")) == "neu",
       "Callback schreibt die Bindung NICHT (erst nach bestandener 2FA beim Einloesen)")
_sch = O.SCHEINE.lesen((r.cookies.get("__Host-jarvis_oidc_schein") or ("",))[0]) or {}
pruefe(_sch.get("anker") == O.anker(ISS, "sub-n.neu-1") and _sch.get("issuer") == ISS,
       "Schein traegt Issuer und Anker")
r, d, log, _ = _einloesen(_sch)
pruefe(d.get("success") and O.bindung_pruefen("n.neu", ISS, O.anker(ISS, "sub-n.neu-1")) == "ok",
       "erfolgreiches Einloesen bindet iss+sub an das Konto")
pruefe(any(a == "oidc_bindung" and kw.get("ergebnis") == "angelegt" for a, kw in log["sicherheit"]),
       "erste Bindung steht im Sicherheitsprotokoll")
r, log = _callback(tok=signieren(claims(preferred_username="n.neu", sub="fremd-2")))
pruefe(_ziel(r) == "/?idp_fehler=bindung" and "__Host-jarvis_oidc_schein" not in r.cookies,
       "fremdes IdP-Konto mit dem Namen eines gebundenen Kontos -> bindung, KEIN Schein")
pruefe(any(a == "oidc_bindung" and kw.get("grund") == "anderes_sub" for a, kw in log["sicherheit"]),
       "Abweisung steht im Sicherheitsprotokoll (anderes_sub)")
r, log = _callback(tok=signieren(claims(preferred_username="o.anders", sub="sub-n.neu-1")))
pruefe(_ziel(r) == "/?idp_fehler=bindung", "gebundenes IdP-Konto mit neuem Namen -> bindung")
r, d, log, _ = _einloesen({"konto": "n.neu", "issuer": ISS, "anker": O.anker(ISS, "fremd-3")})
pruefe(r.status_code == 403 and not log["token"],
       "Einloesen mit fremdem Anker (Bindung entstand zwischen Callback und Einloesen) -> 403")
r, d, log, _ = _einloesen({"konto": "m.muster", "anker": ""})
pruefe(r.status_code == 401 and not log["token"], "Schein ohne Anker (alter Stand) -> abgelaufen")
_c = O.APP_CODES.neu({"konto": "n.neu", "zugaenge": {}, "art": "outlook", "challenge": CHA,
                      "issuer": ISS, "anker": O.anker(ISS, "fremd-4")})
r, d, log = _app_einloesen({"code": _c, "verifier": VER})
pruefe(r.status_code == 403 and not log["token"], "App-Einloesen mit fremdem Anker -> 403")
_c = O.APP_CODES.neu({"konto": "n.neu", "zugaenge": {}, "art": "outlook", "challenge": CHA,
                      "issuer": ISS, "anker": O.anker(ISS, "sub-n.neu-1")})
r, d, log = _app_einloesen({"code": _c, "verifier": VER})
pruefe(d.get("success") and log["token"], "Gegenkontrolle: App-Einloesen mit passendem Anker -> Sitzung")

# ── N10 (Befund Mythos 5.2, 2026-11-30): Erstbindung gegen das AD ─────────────
# Mit eingestelltem Claim (oidc_ad_claim) muss das AD-Merkmal im Token zu
# objectGUID/objectSid des Kontos passen, bevor eine ERSTE Bindung entsteht.
import uuid as _uuid  # noqa: E402
# Rohbytes mit 0xfb 0xff: Base64 enthaelt '+'/'/', Base64url also '-'/'_' –
# sonst prueft der Fall "Base64url" nichts (Gegenprobe blieb so stumm).
_G = _uuid.UUID(bytes_le=bytes([0xFB, 0xFF, 0xBF]) + bytes(range(1, 14)))
_G_AD = _G.bytes_le                          # so liefert das AD objectGUID (ohne Schema)
_SID_T = "S-1-5-21-1111111111-2222222222-3333333333-1105"


def _sid_bytes(text):
    t = text.split("-")
    unter = [int(x) for x in t[3:]]
    return bytes([1, len(unter)]) + int(t[2]).to_bytes(6, "big") + b"".join(
        u.to_bytes(4, "little") for u in unter)


_S_AD = _sid_bytes(_SID_T)
# Positivkontrolle OHNE Byte-Folge (GUID als Text auf beiden Seiten, wie ldap3
# mit Schema liefert) – die Byte-Folge pruefen die Faelle danach; haengte die
# Kontrolle daran, endete die Probe "falsche Byte-Folge" mit Exit 2 statt FAIL.
_pk = O.ad_merkmal_passt(str(_G), "{%s}" % _G, None) and O.ad_merkmal_passt(_SID_T, None, _SID_T)
pruefe(_pk, "Positivkontrolle: GUID- und SID-Text passen zur Textform des AD")
_b64u = base64.urlsafe_b64encode(_G_AD).decode()
pruefe("-" in _b64u or "_" in _b64u, "Testmaterial: Base64url der GUID enthaelt '-' oder '_'")
if not _pk:
    print("ABBRUCH: AD-Abgleich erkennt das eigene Merkmal nicht – Rest nicht deutbar",
          file=sys.stderr)
    sys.exit(2)
for _w, _txt in (("{%s}" % str(_G).upper(), "GUID gross mit {}"),
                 (base64.b64encode(_G_AD).decode(), "GUID roh Base64"),
                 (base64.urlsafe_b64encode(_G_AD).decode().rstrip("="), "GUID roh Base64url ohne ="),
                 (str(_G), "GUID Text")):
    pruefe(O.ad_merkmal_passt(_w, _G_AD, _S_AD), "passt: %s" % _txt)
for _w, _txt in ((_SID_T.lower(), "SID klein"), (base64.b64encode(_S_AD).decode(), "SID roh Base64")):
    pruefe(O.ad_merkmal_passt(_w, _G_AD, _S_AD), "passt: %s" % _txt)
_G2 = _uuid.UUID("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4e")
for _w, _ag, _as, _txt in (
        (str(_G2), _G_AD, _S_AD, "andere GUID"),
        (str(_G), _G.bytes, None, "GUID in falscher Byte-Folge (bytes statt bytes_le)"),
        (_SID_T[:-1] + "6", _G_AD, _S_AD, "andere SID (RID)"),
        (str(_G), None, _S_AD, "GUID im Claim, AD hat nur SID"),
        (_SID_T, _G_AD, None, "SID im Claim, AD hat nur GUID"),
        (str(_G), None, None, "AD ohne Merkmal"),
        ("", _G_AD, _S_AD, "leerer Claim"), (None, _G_AD, _S_AD, "Claim fehlt"),
        (12345, _G_AD, _S_AD, "Zahl"), (["x"], _G_AD, _S_AD, "Liste"),
        ("S-1-5", _G_AD, _S_AD, "SID ohne Unterautoritaet"),
        ("m.muster", _G_AD, _S_AD, "Name statt Merkmal"),
        (base64.b64encode(b"\x00" * 15).decode(), _G_AD, _S_AD, "15 Byte Unsinn")):
    pruefe(not O.ad_merkmal_passt(_w, _ag, _as), "passt NICHT: %s" % _txt)
pruefe(bool(O.AD_CLAIM_RE.match("objectGUID")) and not O.AD_CLAIM_RE.match("object GUID")
       and not O.AD_CLAIM_RE.match("objectGUID\n") and not O.AD_CLAIM_RE.match("ｏbjectGUID"),
       "Claim-Name: nur ASCII ohne Leerraum")

# Modul: ohne Freigabe legt festschreiben keine ERSTE Bindung an, eine
# bestehende bestaetigt es weiter.
_alt_datei = O.BINDUNG_DATEI
O.BINDUNG_DATEI = _SAND / "bindung_n10.json"
_a = O.anker(ISS, "s-n10")
pruefe(O.bindung_festschreiben("k10", ISS, _a, neu_erlaubt=False) == "neu_ungeprueft"
       and O.bindung_pruefen("k10", ISS, _a) == "neu",
       "festschreiben(neu_erlaubt=False): keine Erstbindung (neu_ungeprueft)")
pruefe(O.bindung_festschreiben("k10", ISS, _a) == "neu"
       and O.bindung_festschreiben("k10", ISS, _a, neu_erlaubt=False) == "ok",
       "festschreiben(neu_erlaubt=False): bestehende Bindung bleibt ok")
O.BINDUNG_DATEI = _alt_datei

# Ablauf
EINST_AD = dict(EINST, oidc_ad_claim="objectGUID")
_tok_ad = lambda name, sub, wert: signieren(claims(preferred_username=name, sub=sub, objectGUID=wert))  # noqa: E731
r, log = _callback(tok=_tok_ad("p.ad", "sub-p.ad", str(_G)), einst=EINST_AD, ad_merkmale=(_G_AD, _S_AD))
_sch = O.SCHEINE.lesen((r.cookies.get("__Host-jarvis_oidc_schein") or ("",))[0]) or {}
pruefe(_ziel(r) == "/?anmeldung=idp" and _sch.get("ad_geprueft") is True
       and log.get("ad_merkmal") == ["p.ad"],
       "Positivkontrolle: passendes AD-Merkmal -> Schein mit ad_geprueft, AD fuer das Konto gefragt")
r, d, log, _ = _einloesen(_sch, einst=EINST_AD)
pruefe(d.get("success") and O.bindung_pruefen("p.ad", ISS, O.anker(ISS, "sub-p.ad")) == "ok",
       "geprueftes Einloesen bindet")
for _wert, _merk, _grund, _txt in (
        (str(_G2), (_G_AD, _S_AD), "ad_merkmal", "anderes Merkmal"),
        (None, (_G_AD, _S_AD), "ad_merkmal_fehlt", "Claim fehlt im Token"),
        (str(_G), None, "ad_merkmal", "Konto im AD nicht gefunden")):
    r, log = _callback(tok=_tok_ad("q.ad", "sub-q.ad", _wert), einst=EINST_AD, ad_merkmale=_merk)
    pruefe(_ziel(r) == "/?idp_fehler=bindung" and "__Host-jarvis_oidc_schein" not in r.cookies
           and any(a == "oidc_bindung" and kw.get("grund") == _grund for a, kw in log["sicherheit"]),
           "Erstbindung, %s -> bindung, KEIN Schein, protokolliert (%s)" % (_txt, _grund))
r, log = _callback(tok=_tok_ad("q.ad", "sub-q.ad", str(_G)), einst=EINST_AD,
                   ad_merkmale=OSError("AD weg"))
pruefe(_ziel(r) == "/?idp_fehler=pruefung" and "__Host-jarvis_oidc_schein" not in r.cookies,
       "AD nicht erreichbar -> pruefung (fail-closed)")
r, log = _callback(tok=_tok_ad("p.ad", "sub-p.ad", str(_G2)), einst=EINST_AD, ad_merkmale=(_G_AD, _S_AD))
pruefe(_ziel(r) == "/?anmeldung=idp" and not log.get("ad_merkmal"),
       "bestehende Bindung: kein AD-Abgleich (das sub ist schon festgehalten)")
r, log = _callback(tok=_tok_ad("r.ohne", "sub-r.ohne", None), ad_merkmale=OSError("darf nicht"))
_sch = O.SCHEINE.lesen((r.cookies.get("__Host-jarvis_oidc_schein") or ("",))[0]) or {}
pruefe(_ziel(r) == "/?anmeldung=idp" and not log.get("ad_merkmal") and _sch.get("ad_geprueft") is False,
       "ohne Einstellung: Erstbindung wie bisher ueber den Namen, kein AD-Abgleich")
# Einloesen: ohne Vermerk keine Erstbindung, wenn der Abgleich eingestellt ist
r, d, log, _ = _einloesen({"konto": "s.ad", "issuer": ISS, "anker": O.anker(ISS, "sub-s.ad")},
                          einst=EINST_AD)
pruefe(r.status_code == 401 and not log["token"]
       and O.bindung_pruefen("s.ad", ISS, O.anker(ISS, "sub-s.ad")) == "neu",
       "Einloesen ohne ad_geprueft (Bindung bis dahin geloest) -> abgelaufen, nichts gebunden")
r, d, log, _ = _einloesen({"konto": "p.ad", "issuer": ISS, "anker": O.anker(ISS, "sub-p.ad")},
                          einst=EINST_AD)
pruefe(d.get("success"), "Einloesen ohne Vermerk, aber mit bestehender Bindung -> Sitzung")
_c = O.APP_CODES.neu({"konto": "t.ad", "zugaenge": {}, "art": "outlook", "challenge": CHA,
                      "issuer": ISS, "anker": O.anker(ISS, "sub-t.ad")})
r, d, log = _app_einloesen({"code": _c, "verifier": VER}, einst=EINST_AD)
pruefe(r.status_code == 401 and not log["token"], "App-Einloesen ohne ad_geprueft -> keine Erstbindung")
_c = O.APP_CODES.neu({"konto": "t.ad", "zugaenge": {}, "art": "outlook", "challenge": CHA,
                      "issuer": ISS, "anker": O.anker(ISS, "sub-t.ad"), "ad_geprueft": True})
r, d, log = _app_einloesen({"code": _c, "verifier": VER}, einst=EINST_AD)
pruefe(d.get("success") and log["token"], "Gegenkontrolle: App-Einloesen mit ad_geprueft -> Sitzung")
r, log = _callback_app({"art": "outlook", "rueck": "https://jarvis.beispiel.de/addin/idp-fertig.html",
                        "challenge": CHA, "zustand": ZUS}, einst=EINST_AD, ad_merkmale=(_G_AD, _S_AD),
                       tok=_tok_ad("u.ad", "sub-u.ad", str(_G)))
_cq = parse_qs(urlparse(_ziel(r)).query)
pruefe((O.APP_CODES.lesen((_cq.get("code") or [""])[0]) or {}).get("ad_geprueft") is True,
       "App-Callback: Code traegt ad_geprueft")

# Verwaltung: Uebersicht und Loesen nur ueber require_local_auth
for _n in ("oidc_bindungen_lesen", "oidc_bindung_loesen"):
    _deps = [ast.unparse(d) for d in ast.walk(FUNK[_n]) if isinstance(d, ast.Call)
             and getattr(d.func, "id", "") == "Depends"]
    pruefe(_deps == ["Depends(require_local_auth)"], "%s nur fuer Administratoren (%s)" % (_n, _deps))
ns_v, log_v = _ns(EINST)
_rq = _Req()
r = asyncio.run(ns_v["oidc_bindung_loesen"]("N.Neu", _rq, "admin1"))
pruefe(json.loads(r.body).get("entfernt") == 1
       and O.bindung_pruefen("n.neu", ISS, O.anker(ISS, "fremd-2")) == "neu"
       and any(a == "oidc_bindung" and kw.get("ergebnis") == "geloest" for a, kw in log_v["sicherheit"]),
       "Loesen (Name normiert) entfernt die Bindung und protokolliert es")

# ── Punkt 5: Apps und eigene 2FA ──────────────────────────────────────────────
APP_O = {"art": "outlook", "rueck": "https://jarvis.beispiel.de/addin/idp-fertig.html",
         "challenge": CHA, "zustand": ZUS}
r, log = _callback_app(APP_O)
pruefe("code" in parse_qs(urlparse(_ziel(r)).query), "Positivkontrolle: App ohne 2FA bekommt einen Code")
r, log = _callback_app(APP_O, auth_state=TOTP)
_cq = parse_qs(urlparse(_ziel(r)).query)
pruefe(_cq.get("fehler") == ["zwei_faktor"] and "code" not in _cq,
       "App, Nicht-Admin mit eigener 2FA -> zwei_faktor, KEIN Code")
r, log = _callback_app(APP_O, auth_state=TOTP, admin=True)
pruefe("code" in parse_qs(urlparse(_ziel(r)).query),
       "App, Admin mit 2FA -> Code (Sitzung ohnehin ohne Admin-Rechte, wie Kennwortanmeldung)")
r, log = _callback(auth_state=TOTP)
pruefe(_ziel(r) == "/?anmeldung=idp", "Portal: 2FA-Konto kommt durch den Callback (Code beim Einloesen)")

# ── Punkt 6: Anmeldevorgaenge nicht verdraengbar ──────────────────────────────
_ab = O.Ablage(600, max_eintraege=10, max_je_gruppe=4)
_legit = [_ab.neu({"n": i}, gruppe="198.51.100.%d" % i) for i in range(3)]
pruefe(all(_ab.lesen(k) for k in _legit), "Positivkontrolle: drei Vorgaenge verschiedener Adressen")
for _i in range(500):
    _ab.neu({"flut": _i}, gruppe="203.0.113.9")
pruefe(all(_ab.lesen(k) for k in _legit), "500 Starts EINER Adresse verdraengen keinen fremden Vorgang")
pruefe(sum(1 for k in _ab._gruppe.values() if k == "203.0.113.9") <= 4,
       "Kontingent je Adresse greift (hoechstens max_je_gruppe)")
# Zwei weitere Angreifer-Adressen: zusammen mehr als die Ablage fasst. Grenze
# der Massnahme: wer mehr Adressen hat als die Ablage Plaetze (im Betrieb 2000
# in zehn Minuten), ist von einem Benutzer nicht zu unterscheiden.
for _g in range(2):
    for _i in range(50):
        _ab.neu({"flut": _i}, gruppe="203.0.113.%d" % (100 + _g))
pruefe(len(_ab._d) <= 10 and all(_ab.lesen(k) for k in _legit),
       "volle Ablage: es faellt zuerst die GROESSTE Gruppe, nicht der aelteste fremde Vorgang")
_ab2 = O.Ablage(600, max_eintraege=3)
_x = [_ab2.neu({"n": i}) for i in range(5)]
pruefe(len(_ab2._d) <= 3 and _ab2.lesen(_x[-1]), "ohne Gruppe weiter begrenzt (Altverhalten)")
_kw = [k.arg for c in ast.walk(FUNK["oidc_start"]) if isinstance(c, ast.Call)
       and ast.unparse(c.func).endswith("VORGAENGE.neu") for k in c.keywords]
pruefe(_kw == ["gruppe"], "oidc_start legt den Vorgang mit Gruppe (Client-Adresse) an")
_alt_v = O.VORGAENGE
O.VORGAENGE = O.Ablage(O.VORGANG_TTL_S, max_eintraege=20, max_je_gruppe=5)
ns_s, _ = _ns(EINST)
_rq = _Req()
_rq.client = types.SimpleNamespace(host="198.51.100.20")
_st_legit = parse_qs(urlparse(asyncio.run(ns_s["oidc_start"](_rq)).headers.get("location", "")).query)["state"][0]
for _i in range(200):
    _rq = _Req()
    _rq.client = types.SimpleNamespace(host="203.0.113.66")
    asyncio.run(ns_s["oidc_start"](_rq))
pruefe(O.VORGAENGE.lesen(_st_legit) is not None,
       "ausgefuehrt: 200 /start einer Adresse lassen den laufenden Vorgang einer anderen stehen")
O.VORGAENGE = _alt_v

# Sandbox: wer die Bindungsdatei beschreibt, loest fremde Bindungen
_SBX = (ROOT / "backend" / "sandbox.py").read_text(encoding="utf-8")
pruefe(_SBX.count('"data/oidc_bindungen.json"') >= 2 and "oidc_bindungen\\.json" in _SBX,
       "oidc_bindungen.json in den Sperrlisten der Sandbox (_APP_DENY_REL, PRIVATE_FILES, Shell)")


# ═══ 3. Bestandsschutz und Begleitstellen ════════════════════════════════════
abschnitt("3. Bestandsschutz")
pruefe("login" in FUNK and "app.post('/api/login')" in _dek(FUNK["login"])
       and "_login_ablauf" in FUNK, "Kennwortanmeldung /api/login unveraendert vorhanden")
# Seit 2026-11-27 ist die Windows-Anmeldung (Kerberos) entfallen – die AI-Maus
# meldet sich ueber den IdP an (app=ai-maus). Kehrt sie zurueck, gehoert das
# bewusst entschieden, nicht nebenbei mitgezogen.
pruefe("login_windows" not in FUNK and "_login_windows_ablauf" not in FUNK
       and "/api/login/windows" not in MAIN, "Windows-Anmeldung (Kerberos) entfernt")
_login_aufr = {ast.unparse(n.func) for n in ast.walk(FUNK["_login_ablauf"]) if isinstance(n, ast.Call)}
pruefe(not any("oidc" in a for a in _login_aufr), "die Kennwortanmeldung ruft nichts aus dem IdP-Weg")
# Vollstaendige Konfiguration OHNE den Schalter: sonst waere "aus" schon wegen
# des fehlenden Issuers wahr (Gegenprobe "Vorgabe an" blieb damit stumm).
_ohne_schalter = {k: v for k, v in EINST.items() if k != "oidc_aktiv"}
ns, _ = _ns(_ohne_schalter)
pruefe(ns["_oidc_konfig"]() is None, "Vorgabe: IdP-Anmeldung AUS (vollstaendige Konfiguration ohne Schalter)")
ns, _ = _ns(dict(_ohne_schalter, oidc_aktiv=True))
pruefe(ns["_oidc_konfig"]() is not None, "Positivkontrolle: mit Schalter ist dieselbe Konfiguration wirksam")
pruefe("_oidc_mfa_anerkennen" not in FUNK and "anmeldeschutz_idp_mfa" not in FUNK
       and "oidc_mfa" not in MAIN and "mfa_belegt" not in MAIN,
       "REGEL: Schalter, Endpunkt und Auswertung der IdP-MFA sind aus main.py entfernt")

abschnitt("3b. Kennwortanmeldung neben dem IdP (oidc_ad_modus)")
for wert, soll in ((None, "fallback"), ("zusaetzlich", "zusaetzlich"), (" Zusaetzlich ", "zusaetzlich"),
                   ("fallback", "fallback"), (" Fallback ", "fallback"),
                   ("immer", "fallback"), ("", "fallback")):
    ns, _ = _ns(dict(EINST, **({} if wert is None else {"oidc_ad_modus": wert})))
    pruefe(ns["_oidc_ad_modus"]() == soll, "ad_modus %r -> %r" % (wert, soll))
ns, _ = _ns(EINST)
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d == {"aktiv": True, "ad_modus": "fallback"}, "Status: aktiv + Vorgabe fallback (minimiert)", )
ns, _ = _ns(dict(EINST, oidc_ad_modus="fallback"))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d == {"aktiv": True, "ad_modus": "fallback"}, "Status: gespeichertes fallback bleibt fallback")
ns, _ = _ns(dict(EINST, oidc_ad_modus="zusaetzlich"))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d == {"aktiv": True, "ad_modus": "zusaetzlich"}, "Status: gespeichertes zusaetzlich bleibt zusaetzlich")
ns, _ = _ns(dict(EINST, oidc_aktiv=False, oidc_ad_modus="zusaetzlich"))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d == {"aktiv": False}, "Status bei ausgeschaltetem IdP unveraendert {aktiv: false}")

# Ursprung der festen Rueckkehradresse (2026-11-19): die Maske wechselt vorab
# dorthin, damit Haken, Anmeldung und Sitzung unter EINEM Namen liegen. Die
# Form muss location.origin entsprechen, sonst wechselt die Maske nie oder immer.
_RU = "https://192.0.2.30/api/login/oidc/callback"
ns, _ = _ns(dict(EINST, oidc_redirect_uri=_RU))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d.get("ursprung") == "https://192.0.2.30",
       "Positivkontrolle: feste Rueckkehradresse -> Status nennt ihren Ursprung (%s)" % d)
pruefe(d.get("aktiv") is True and d.get("ad_modus") == "fallback", "... neben aktiv und ad_modus")
ns, _ = _ns(EINST)
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe("ursprung" not in d, "ohne feste Rueckkehradresse kein Ursprung (abgeleitet waere hinter Proxy intern)")
ns, _ = _ns(dict(EINST, oidc_aktiv=False, oidc_redirect_uri=_RU))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe(d == {"aktiv": False}, "IdP aus: kein Ursprung, auch bei eingetragener Adresse")
ns, _ = _ns(dict(EINST, oidc_redirect_uri="kaputt"))
d = json.loads(asyncio.run(ns["oidc_status"]()).body)
pruefe("ursprung" not in d, "unbrauchbare Rueckkehradresse -> kein Ursprung")
_ua = ns["_oidc_ursprung_adresse"]
for roh, soll in (("https://JARVIS.Beispiel.de:443/cb", "https://jarvis.beispiel.de"),
                  ("https://jarvis.beispiel.de:8443/cb", "https://jarvis.beispiel.de:8443"),
                  ("http://jarvis.beispiel.de:80/cb", "http://jarvis.beispiel.de"),
                  ("https://[2001:db8::1]/cb", "https://[2001:db8::1]"),
                  ("ftp://jarvis.beispiel.de/cb", ""), ("", "")):
    pruefe(_ua(roh) == soll, "Ursprung %r -> %r (Form wie location.origin), ist %r" % (roh, soll, _ua(roh)))


def _setzen(body, einst=None):
    ns, log = _ns(einst or EINST)
    r = asyncio.run(ns["oidc_einstellungen_setzen"](_Req(body=body), "admin"))
    return r, json.loads(r.body), log["gespeichert"]


# N10: Claim fuer den AD-Abgleich – gespeichert, gelesen, Unsinn abgewiesen
r, d, gesp = _setzen({"oidc_ad_claim": " objectGUID "})
pruefe(r.status_code == 200 and gesp.get("oidc_ad_claim") == "objectGUID",
       "oidc_ad_claim wird gespeichert (getrimmt)")
for _w in ("object GUID", "object\nGUID", "x" * 65, "ｏbjectGUID"):
    r, d, gesp = _setzen({"oidc_ad_claim": _w})
    pruefe(r.status_code == 400 and "oidc_ad_claim" not in gesp,
           "oidc_ad_claim %r -> 400, nichts gespeichert" % _w[:12])
r, d, gesp = _setzen({"oidc_ad_claim": ""})
pruefe(r.status_code == 200 and gesp.get("oidc_ad_claim") == "", "oidc_ad_claim leer = Abgleich aus")
_ns_l, _ = _ns(dict(EINST, oidc_ad_claim="objectSid"))
_l = json.loads(asyncio.run(_ns_l["oidc_einstellungen_lesen"](_Req(), "admin")).body)
pruefe(_l.get("oidc_ad_claim") == "objectSid", "Lese-Endpunkt liefert oidc_ad_claim")

r, d, gesp = _setzen({"oidc_ad_modus": "zusaetzlich"})
pruefe(r.status_code == 200 and gesp.get("oidc_ad_modus") == "zusaetzlich", "Speichern: zusaetzlich")
r, d, gesp = _setzen({"oidc_ad_modus": "fallback"})
pruefe(r.status_code == 200 and gesp.get("oidc_ad_modus") == "fallback", "Speichern: fallback")
for falsch in ("immer", True, "", None, ["zusaetzlich"]):
    r, d, gesp = _setzen({"oidc_ad_modus": falsch, "oidc_client_id": "x"})
    pruefe(r.status_code == 400 and not gesp, "Speichern abgewiesen (nichts geschrieben): %r" % (falsch,))
r, d, gesp = _setzen({"oidc_client_id": "x"})
pruefe(r.status_code == 200 and "oidc_ad_modus" not in gesp, "ohne Feld bleibt der Modus unberuehrt")
ns, _ = _ns(dict(EINST, oidc_ad_modus="zusaetzlich"))
d = json.loads(asyncio.run(ns["oidc_einstellungen_lesen"](_Req(), "admin")).body)
pruefe(d.get("oidc_ad_modus") == "zusaetzlich", "Lesen liefert den Modus")

from backend import zugang_regel as Z  # noqa: E402
for m, p in (("GET", "/api/login/oidc/status"), ("GET", "/api/login/oidc/start"),
             ("GET", "/api/login/oidc/callback"), ("POST", "/api/login/oidc/einloesen")):
    pruefe(Z.AUSNAHMEN.get((m, p), ("",))[0] == "anmeldung", "%s %s ist ein Anmeldeweg" % (m, p))
pruefe(not any(p.startswith("/api/admin/oidc") for _, p in Z.AUSNAHMEN),
       "Verwaltungsrouten stehen NICHT in der Freiliste")
for n in ("oidc_einstellungen_lesen", "oidc_einstellungen_setzen", "oidc_verbindung_testen"):
    fn = FUNK.get(n)
    pruefe(fn is not None and any(isinstance(a, ast.Call) and ast.unparse(a) == "Depends(require_local_auth)"
                                  for a in ast.walk(fn)), "%s nur fuer Administratoren" % n)

from backend import geheimnis_tresor as G  # noqa: E402
pruefe(G.ist_geheimer_name("oidc_client_secret"), "oidc_client_secret ist ein Tresor-Feld (JGS1)")
_lesen = FUNK["oidc_einstellungen_lesen"]
_rueck = [n for n in ast.walk(_lesen) if isinstance(n, ast.Return)]
_rueck_text = " ".join(ast.unparse(n) for n in _rueck)
_textfelder = [n.value for n in BAUM.body if isinstance(n, ast.Assign)
               and any(getattr(t, "id", "") == "_OIDC_TEXTFELDER" for t in n.targets)]
pruefe(len(_textfelder) == 1 and "oidc_issuer" in ast.unparse(_textfelder[0])
       and "oidc_client_secret" not in ast.unparse(_textfelder[0]),
       "das Secret ist kein Textfeld der Rueckgabe")
pruefe("geheim" in _rueck_text and "client_secret_gesetzt" in _rueck_text
       and "'client_secret':" not in _rueck_text,
       "Lese-Endpunkt meldet nur, OB ein Secret hinterlegt ist")

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(0 if _fail == 0 else 1)
