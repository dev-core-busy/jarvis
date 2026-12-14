"""Zugriffsprotokoll: WAS ein angemeldeter Benutzer in seiner Sitzung getan hat.

WARUM ES DAS GIBT (Betreiber 2026-12-06): "Ich kann nicht sehen, was ein
Benutzer gemacht hat, wenn er eingeloggt war – das ist fuer ein
sicherheitssensibles Umfeld nicht akzeptabel." Gemessen am Stand davor:

* das Sicherheitsprotokoll (BSI M2) haelt Anmeldungen und ADMIN-Aenderungen fest,
* das Aktivitaetsprotokoll nur Aenderungen an Endpunkten, die ``_aktivitaet``
  rufen,
* das Tool-Audit Chat-Auftraege und Werkzeugaufrufe,
* die Anwesenheit (``user_sessions``) nur die LETZTE Handlung je Konto, im
  Speicher ueberschrieben.

Nicht festgehalten war: jeder LESENDE Zugriff (welches Dokument, welcher Chat,
welche Datei, welche Suche, welches Protokoll angesehen), jede Aenderung eines
Nicht-Admins an einem Endpunkt ohne ``_aktivitaet`` – und nichts verband die
Eintraege zu EINER Sitzung von der Anmeldung bis zur Abmeldung.

WAS HIER LANDET: je Anfrage eines ANGEMELDETEN Benutzers eine Zeile –
Benutzer, Sitzungskennung (aus dem Token, nie das Token), Anmeldezeit der
Sitzung, Adresse, Programm (User-Agent), Methode, Routenmuster, Beschreibung
des Endpunkts, Pfad- und Adressparameter, Status, Dauer, Antwortgroesse, und
– falls der Endpunkt sie meldet – die Vorgaenge aus dem Aktivitaetsprotokoll.

WAS NIE HINEINGEHOERT: Anfragekoerper (dort stehen Kennwoerter und Tokens) und
Antwortinhalte. Parameter mit Geheimnis-Namen (``url_geheimnis``) werden zu
``***``, jeder Wert ist gekappt. Im sensiblen Lauf (``backend/sensibel.py``)
bleiben von den Parametern nur die NAMEN.

WIE ERFASST: ``ZugriffsMiddleware`` (reines ASGI, direkt innerhalb der
aeussersten Pfad-Schicht registriert) legt je Anfrage einen VERAENDERLICHEN
Halter in eine ContextVar. ``verify_token`` und der Abruf-Schluessel tragen
Benutzer und Sitzung dort ein (``vermerken``) – innere Middlewares und
Endpunkte laufen in KOPIEN des Kontexts, eine neu gesetzte ContextVar kaeme
draussen nie an, ein Eintrag in ein geteiltes dict schon (dasselbe Muster wie
``log_kontext``). Nach der Antwort schreibt die Middleware die Zeile – nur,
wenn ein Benutzer feststeht: eine Anfrage ohne Anmeldung ist keine Handlung
eines Benutzers (Anmeldeversuche stehen im Sicherheitsprotokoll).

WIEDERHOLUNGEN: Oberflaechen fragen Zustaende alle paar Sekunden ab. Ein
erfolgreicher LESENDER Abruf, der sich in derselben Sitzung mit denselben
Parametern innerhalb von ``WIEDERHOLUNG_S`` wiederholt, wird nicht erneut
geschrieben, sondern gezaehlt; die naechste geschriebene Zeile dieses Abrufs
traegt ``wiederholt: n``. Aenderungen und Fehlschlaege werden NIE
zusammengefasst. Bewusst keine Liste von "Hintergrund-Endpunkten": eine solche
Liste veraltet mit jedem neuen Endpunkt still.
Offene Zaehler am Ende einer Sitzung gingen sonst verloren (live auf DEV
gemessen: 3 statt 6 Aufrufe) – sie werden bei der Abmeldung der Sitzung und
beim Stopp des Dienstes als ``nachtrag``-Zeile geschrieben, und ``verlauf()``
zaehlt die noch offenen aus dem Speicher dazu (``offen``).

ZWEITE ABLAGE: Aendernde Anfragen gehen zusaetzlich nach syslog (Kennung
``jarvis-zugriff``, authpriv) – ins Journal, das der Dienstbenutzer nicht
aendern kann, und an den Punkt, an dem ein SIEM abholt. Lesende Zugriffe
nicht: sie wuerden das Journal fluten und dessen Groessengrenze Eintraege
anderer Dienste verdraengen lassen.

GRENZE: die Datei selbst traegt keine Hash-Kette – wer den Dienstbenutzer
uebernimmt, kann Zeilen entfernen. Fuer Aenderungen gibt es die syslog-Kopie,
fuer Admin-Eingriffe zusaetzlich die Kette des Sicherheitsprotokolls.

Aufbewahrung: Frist "protokoll" (``log_retention``), wie Tool-Audit und
Aktivitaeten. Schreiben darf nie eine Anfrage kippen.
"""
from __future__ import annotations

import contextvars
import inspect
import json
import logging
import logging.handlers
import os
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl

WURZEL = Path(__file__).resolve().parent.parent
DATEI = WURZEL / "data" / "logs" / "zugriff.jsonl"

WIEDERHOLUNG_S = 900          # Fenster fuer zusammengefasste lesende Abrufe
WERT_MAX = 120                # Zeichen je Parameterwert
PFAD_MAX = 300                # Zeichen des Pfads (Mythos P20: 50 x 60 KB = 3 MB je Zeile)
PARAM_MAX = 20                # Parameter je Zeile
UA_MAX = 160                  # Zeichen des User-Agent
SYSLOG_KENNUNG = "jarvis-zugriff"

# Pfade, die nie eine Zeile bekommen: Dateien der Oberflaeche und die
# Token-Pruefung beim Laden jeder Seite (sie sagt nichts, was die folgende
# Anfrage nicht auch sagt). Seitenwechsel meldet ``/api/activity`` – der bleibt.
AUSGENOMMEN = ("/static/", "/favicon", "/api/verify-token", "/api/telemetry")

# Parameternamen, deren Wert nie ins Protokoll gehoert – zusaetzlich zu
# ``url_geheimnis.GEHEIME_PARAMETER``.
_GEHEIM_ZUSATZ = ("t", "verifier", "challenge", "zustand", "state", "csrf",
                  "otp", "totp", "pin", "kennwort", "geheimnis", "freigabe_code")

LESEND = ("GET", "HEAD", "OPTIONS")

_HALTER: contextvars.ContextVar = contextvars.ContextVar("jarvis_zugriff", default=None)

_lock = threading.Lock()
# Schluessel -> {"beginn", "n" (unterdrueckt), "letzte" (Zeit), "basis" (Zeile)}
_wiederholt: dict = {}
_WIEDERHOLT_MAX = 5000
_fehler = {"datei": 0, "syslog": 0}
_syslog = None
_aufloeser = None
_aufloeser_cache: dict = {}
_CACHE_MAX = 4096


# ─── Halter: Benutzer und Sitzung der laufenden Anfrage ────────────────────

def vermerken(benutzer: str, angemeldet=None, sitzung: str = "") -> None:
    """Benutzer und Sitzung der laufenden Anfrage nachtragen (aus
    ``verify_token`` bzw. dem Abruf-Schluessel). Der ERSTE Eintrag gilt – eine
    spaetere Pruefung eines anderen Tokens in derselben Anfrage (z. B. ein
    Token im Koerper) ueberschreibt den Anfragenden nicht. Ohne Halter
    (WebSocket, Hintergrundlauf) wirkungslos."""
    h = _HALTER.get()
    if not isinstance(h, dict) or h.get("benutzer"):
        return
    if not benutzer:
        return
    h["benutzer"] = str(benutzer)[:200]
    if sitzung:
        h["sitzung"] = str(sitzung)[:12]
    try:
        if angemeldet:
            h["angemeldet"] = int(angemeldet)
    except (TypeError, ValueError):
        pass


def angemeldet_als() -> str:
    """Konto der laufenden Anfrage, ``""`` ohne Anmeldung. Fuer die DLP der
    HTTP-Antworten (Befund Q10): sie schwaerzt hinterlegte Kennwoerter nur fuer
    ihren Eigentuemer. Ohne Halter (ausgenommene Pfade) der Protokoll-Kontext,
    den ``verify_token`` ebenfalls nachtraegt."""
    h = _HALTER.get()
    if isinstance(h, dict) and h.get("benutzer"):
        return str(h["benutzer"])
    try:
        from backend import log_kontext as _lk
        return str((_lk._kv.get() or {}).get("wer", "") or "")
    except Exception:  # noqa: BLE001 - niemand angemeldet = nur Server-Geheimnisse
        return ""


def uebernehmen(**angaben) -> None:
    """Weitere Angaben der laufenden Anfrage (``admin``, ``vorgaenge``) – aus
    der Middleware des Sicherheitsprotokolls, die sie kennt."""
    h = _HALTER.get()
    if not isinstance(h, dict):
        return
    for k, v in angaben.items():
        if v is None or v == "" or v == []:
            continue
        h[k] = v


def aufloeser_setzen(fn) -> None:
    """``fn(scope) -> (routenmuster, endpunkt, pfadparameter)`` – main.py kennt
    die Routen, dieses Modul nicht (pruefbar ohne FastAPI)."""
    global _aufloeser
    _aufloeser = fn
    _aufloeser_cache.clear()


def _beschreibung(fn) -> str:
    """Erster Satz des Docstrings eines Endpunkts (wie ``_sprot_aktion``)."""
    if fn is None:
        return ""
    doc = inspect.cleandoc(getattr(fn, "__doc__", None) or "")
    absatz = " ".join(doc.split("\n\n", 1)[0].split()).replace("``", "")
    satz = absatz
    for i, ch in enumerate(absatz):
        if ch in ".!?" and (i + 1 == len(absatz) or absatz[i + 1] == " "):
            kopf = absatz[:i]
            wort = kopf.rsplit(" ", 1)[-1] if kopf else ""
            # "bzw." "z." "ggf." – kurze Abkuerzungen sind kein Satzende
            if len(wort) <= 4 and wort.isalpha() and wort.lower() in (
                    "bzw", "ggf", "inkl", "evtl", "ca", "usw", "vgl", "nr", "etc", "max", "min") \
                    or len(wort) == 1:
                continue
            satz = absatz[:i]
            break
    satz = satz.split(" – ", 1)[0].strip().rstrip(".:;")
    return satz[:200]


def _route(scope) -> tuple[str, str, dict]:
    """(Routenmuster, Beschreibung, Pfadparameter) – zwischengespeichert je
    Methode und Pfad, damit nicht jede Anfrage alle Routen durchprobiert."""
    if _aufloeser is None:
        return "", "", {}
    schluessel = (scope.get("method", ""), scope.get("path", ""))
    hit = _aufloeser_cache.get(schluessel)
    if hit is not None:
        return hit
    try:
        muster, endpunkt, params = _aufloeser(scope)
        erg = (str(muster or ""), _beschreibung(endpunkt), dict(params or {}))
    except Exception:  # noqa: BLE001
        erg = ("", "", {})
    if len(_aufloeser_cache) >= _CACHE_MAX:
        _aufloeser_cache.clear()
    _aufloeser_cache[schluessel] = erg
    return erg


# ─── Werte bereinigen ──────────────────────────────────────────────────────

def _geheime_namen() -> set:
    try:
        from backend import url_geheimnis
        basis = {n.lower() for n in url_geheimnis.GEHEIME_PARAMETER}
    except Exception:  # noqa: BLE001
        basis = {"token", "key", "password", "secret", "code", "ticket", "sig"}
    return basis | set(_GEHEIM_ZUSATZ)


def _geheim(name: str, namen: set) -> bool:
    n = str(name or "").lower()
    return n in namen or any(n.endswith("_" + g) or n.startswith(g + "_")
                             for g in ("token", "key", "secret", "password", "passwort"))


def _kappen(v) -> str:
    s = str(v if v is not None else "")
    return s if len(s) <= WERT_MAX else s[:WERT_MAX] + "…"


def _sensibel() -> bool:
    try:
        from backend import sensibel
        return sensibel.aktiv()
    except Exception:  # noqa: BLE001
        return False


def parameter(paare, nur_namen: bool = False) -> dict:
    """Name -> Wert, Geheimnisse geschwaerzt, gekappt, hoechstens PARAM_MAX.
    ``nur_namen``: Werte durch ``…`` ersetzen (sensibler Lauf)."""
    namen = _geheime_namen()
    aus: dict = {}
    for k, v in paare:
        if len(aus) >= PARAM_MAX:
            aus["…"] = "weitere"
            break
        k = str(k)[:60]
        if _geheim(k, namen):
            aus[k] = "***"
        elif nur_namen:
            aus[k] = "…"
        else:
            aus[k] = _kappen(v)
    return aus


def _pfad_geschwaerzt(pfad: str, params: dict, roh: dict) -> str:
    """Pfad mit geschwaerzten Werten geheimer Pfadparameter."""
    for k, v in roh.items():
        if params.get(k) == "***" and v:
            pfad = pfad.replace(str(v), "***")
    return pfad


def _pfad_kurz(pfad: str) -> str:
    """Pfad auf PFAD_MAX Zeichen kappen (mit Marke, damit es sichtbar bleibt)."""
    return pfad if len(pfad) <= PFAD_MAX else pfad[:PFAD_MAX] + "…"


# ─── Middleware ────────────────────────────────────────────────────────────

class ZugriffsMiddleware:
    """Je Anfrage eines angemeldeten Benutzers eine Zeile (Modul-Docstring)."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        pfad = str(scope.get("path") or "")
        if pfad.startswith(AUSGENOMMEN):
            await self.app(scope, receive, send)
            return
        halter: dict = {}
        marke = _HALTER.set(halter)
        beginn = time.time()
        antwort = {"status": 0, "bytes": 0}

        async def _senden(nachricht):
            try:
                if nachricht.get("type") == "http.response.start":
                    antwort["status"] = int(nachricht.get("status") or 0)
                elif nachricht.get("type") == "http.response.body":
                    antwort["bytes"] += len(nachricht.get("body") or b"")
            except Exception:  # noqa: BLE001
                pass
            await send(nachricht)

        try:
            await self.app(scope, receive, _senden)
        except Exception:
            antwort["status"] = antwort["status"] or 500
            raise
        finally:
            _HALTER.reset(marke)
            if halter.get("benutzer"):
                try:
                    erfassen(scope, halter, antwort["status"], antwort["bytes"],
                             beginn, time.time())
                except Exception as e:  # noqa: BLE001
                    _fehler["datei"] += 1
                    print(f"[Zugriff] Anfrage nicht protokollierbar: {e}", flush=True)


def _kopf(scope, name: bytes) -> str:
    for k, v in scope.get("headers") or []:
        if k.lower() == name:
            return v.decode("latin-1", "replace")
    return ""


def erfassen(scope, halter: dict, status: int, groesse: int, beginn: float,
             ende: float) -> dict | None:
    """Zeile bauen, Wiederholung pruefen, schreiben. Rueckgabe: der Eintrag
    oder None (zusammengefasste Wiederholung)."""
    methode = str(scope.get("method") or "").upper()
    pfad = str(scope.get("path") or "")
    muster, beschreibung, roh_params = _route(scope)
    # Das Merkmal selbst ist nach der Antwort zurueckgesetzt – die Klammer
    # (``sensibel.scope``/``anfrage``) vermerkt es am Halter (Mythos P20).
    nur_namen = _sensibel() or bool(halter.get("sensibel"))
    pp = parameter(roh_params.items(), nur_namen)
    try:
        qs = parse_qsl((scope.get("query_string") or b"").decode("latin-1"),
                       keep_blank_values=True)
    except Exception:  # noqa: BLE001
        qs = []
    qp = parameter(qs, nur_namen)
    c = scope.get("client")
    ip = str(c[0]) if c else ""
    e = {"ts": int(beginn),
         "zeit": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(beginn)),
         "benutzer": halter.get("benutzer", ""),
         "sitzung": halter.get("sitzung", ""),
         "ip": ip,
         "methode": methode,
         "pfad": _pfad_kurz(muster if (nur_namen and muster) else
                            _pfad_geschwaerzt(pfad, pp, roh_params)),
         "status": int(status or 0),
         "dauer_ms": int((ende - beginn) * 1000),
         "bytes": int(groesse or 0)}
    if halter.get("angemeldet"):
        e["angemeldet"] = halter["angemeldet"]
    if muster:
        e["route"] = muster
    if beschreibung:
        e["aktion"] = beschreibung
    if pp:
        e["params"] = pp
    if qp:
        e["query"] = qp
    ua = _kopf(scope, b"user-agent")
    if ua:
        e["programm"] = ua[:UA_MAX]
    if halter.get("admin"):
        e["admin"] = True
    if halter.get("vorgaenge"):
        e["vorgaenge"] = [_kappen(v) for v in list(halter["vorgaenge"])[:20]]
    if nur_namen:
        e["sensibel"] = True
    # Abmeldung: offene Wiederholungen DIESER Sitzung vorher nachtragen
    if muster == "/api/logout" and 200 <= e["status"] < 300 and e["sitzung"]:
        nachtragen(e["sitzung"])
    # Wiederholung eines erfolgreichen lesenden Abrufs zusammenfassen
    if methode in LESEND and 200 <= e["status"] < 400:
        schl = _schluessel(e)
        nachtrag = None
        with _lock:
            alt = _wiederholt.get(schl)
            if alt is not None and beginn - alt["beginn"] < WIEDERHOLUNG_S:
                alt["n"] += 1
                alt["letzte"] = beginn
                return None
            if alt is not None and alt["n"]:
                e["wiederholt"] = alt["n"]
            if len(_wiederholt) >= _WIEDERHOLT_MAX:
                grenze = beginn - WIEDERHOLUNG_S
                for k in [k for k, v in _wiederholt.items() if v["beginn"] < grenze]:
                    v = _wiederholt.pop(k)
                    # abgelaufene Fenster mit offenem Zaehler: nicht verwerfen
                    if v["n"]:
                        nachtrag = nachtrag or []
                        nachtrag.append(v)
                if len(_wiederholt) >= _WIEDERHOLT_MAX:
                    nachtrag = (nachtrag or []) + [v for v in _wiederholt.values() if v["n"]]
                    _wiederholt.clear()
            _wiederholt[schl] = {"beginn": beginn, "n": 0, "letzte": beginn,
                                 "basis": {k: v for k, v in e.items() if k != "wiederholt"}}
        for v in nachtrag or []:
            _nachtrag_schreiben(v)
    schreiben(e)
    return e


def _schluessel(e: dict) -> tuple:
    """Gleicher Abruf = gleiche Sitzung, Methode, Pfad, Adressparameter, Status."""
    return (e.get("sitzung") or e.get("benutzer", ""), e.get("methode", ""), e.get("pfad", ""),
            json.dumps(e.get("query") or {}, sort_keys=True, ensure_ascii=False),
            int(e.get("status") or 0))


def _nachtrag_schreiben(v: dict) -> None:
    z = dict(v["basis"])
    z.update({"ts": int(v["letzte"]),
              "zeit": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(v["letzte"])),
              "wiederholt": v["n"], "nachtrag": True})
    z.pop("herkunft", None)
    schreiben(z)


def nachtragen(sitzung: str | None = None) -> int:
    """Offene Wiederholungen als ``nachtrag``-Zeile schreiben – einer Sitzung
    (Abmeldung) oder aller (Stopp des Dienstes). Anzahl geschriebener Zeilen."""
    with _lock:
        treffer = [(k, v) for k, v in _wiederholt.items()
                   if v["n"] and (sitzung is None or k[0] == sitzung)]
        for k, _v in treffer:
            _wiederholt.pop(k, None)
    for _k, v in treffer:
        _nachtrag_schreiben(v)
    return len(treffer)


def offen() -> dict:
    """Noch nicht geschriebene Wiederholungen: Schluessel -> Anzahl."""
    with _lock:
        return {k: v["n"] for k, v in _wiederholt.items() if v["n"]}


def schreiben(e: dict) -> None:
    """Die EINE Schreibstelle: Herkunft ergaenzen, anhaengen, bei Aenderungen
    die syslog-Kopie."""
    try:
        from backend import herkunft
        herkunft.ergaenzen(e)
    except Exception as ex:  # noqa: BLE001
        e.setdefault("herkunft", {"weg": "unbekannt", "fehler": ex.__class__.__name__})
    zeile = json.dumps(e, ensure_ascii=False)
    with _lock:
        try:
            DATEI.parent.mkdir(parents=True, exist_ok=True)
            neu = not DATEI.exists()
            with DATEI.open("a", encoding="utf-8") as f:
                f.write(zeile + "\n")
            if neu:
                try:
                    os.chmod(DATEI, 0o600)
                except OSError:
                    pass
        except Exception as ex:  # noqa: BLE001
            _fehler["datei"] += 1
            print(f"[Zugriff] Protokoll nicht schreibbar: {ex}", flush=True)
    if e.get("methode") not in LESEND:
        try:
            lg = _syslog_logger()
            if lg is not None:
                lg.info(zeile)
        except Exception:  # noqa: BLE001
            _fehler["syslog"] += 1


def _syslog_logger(adresse="/dev/log"):
    global _syslog
    if _syslog is not None:
        return _syslog
    if isinstance(adresse, str) and not os.path.exists(adresse):
        return None
    lg = logging.getLogger("jarvis.zugriff.syslog")
    lg.propagate = False
    lg.setLevel(logging.INFO)
    h = logging.handlers.SysLogHandler(
        address=adresse, facility=logging.handlers.SysLogHandler.LOG_AUTHPRIV)
    h.setFormatter(logging.Formatter(SYSLOG_KENNUNG + ": %(message)s"))
    lg.addHandler(h)
    _syslog = lg
    return lg


def zustand() -> dict:
    return {"datei": str(DATEI), "fehler": dict(_fehler)}


# ─── Lesen ─────────────────────────────────────────────────────────────────

_BLOCK = 256 * 1024


def _rueckwaerts(pfad: Path):
    """Zeilen von der letzten zur ersten, blockweise (die Datei kann gross sein)."""
    try:
        if not pfad.exists():
            return
        with pfad.open("rb") as f:
            f.seek(0, 2)
            pos = f.tell()
            rest = b""
            while pos > 0:
                schritt = min(_BLOCK, pos)
                pos -= schritt
                f.seek(pos)
                buf = f.read(schritt) + rest
                teile = buf.split(b"\n")
                rest = teile[0]
                for roh in reversed(teile[1:]):
                    if roh.strip():
                        yield roh.decode("utf-8", "replace")
            if rest.strip():
                yield rest.decode("utf-8", "replace")
    except OSError:
        return


def norm(name: str) -> str:
    """Kontoname ohne Domaene/UPN, klein (wie ``audit_log.norm_user``)."""
    s = (name or "").strip()
    if not s or ":" in s:
        return s.lower()
    return s.split("@")[0].split("\\")[-1].strip().lower()


def _benutzer_passt(filter_wert: str, gespeichert: str) -> bool:
    f = (filter_wert or "").strip().lower()
    if not f:
        return True
    g = (gespeichert or "").lower()
    return f in g or (bool(norm(gespeichert)) and norm(filter_wert) in norm(gespeichert))


# Zeitraum-Rand: Zeilen stehen in der Reihenfolge ihres ENDES (lange Anfragen
# kommen spaeter), das Lesen von hinten bricht deshalb erst eine Stunde vor
# dem Beginn des Zeitraums ab.
_RAND_S = 3600

# Ereignisse des Sicherheitsprotokolls, die dieselbe Anfrage beschreiben wie
# eine Zeile hier – sie entfallen, wenn diese Zeile da ist.
_SPROT_DOPPELT = ("admin_aenderung", "admin_verweigert", "konto_aenderung")


def _zugriff_lesen(von: float, bis: float):
    for z in _rueckwaerts(DATEI):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        ts = e.get("ts")
        if not isinstance(ts, (int, float)):
            continue
        if ts < von - _RAND_S:
            return
        if von <= ts <= bis:
            yield e


# ─── Vorschlaege fuer die Dienst-Netze (Fernzugang, seit 2026-12-10) ──────────
# Gegenstueck zu den SSH-Anmeldungen im Netze-Helfer: aus welchen NETZEN sich
# Benutzer an der Weboberflaeche angemeldet haben. Die Weboberflaeche benutzen
# alle Mitarbeiter (ECHT: rund 60 Adressen je Woche) – Einzeladressen waeren als
# Freigabe nutzlos, deshalb je IPv4-Netz /24 zusammengefasst. Nur IPv4.
# Die Datei waechst je Anfrage (ECHT: rund 4.500 Zeilen am Tag) – das Ergebnis
# gilt deshalb eine Minute.
_WEB_ANM_FRIST_S = 60
_WEB_ANM_PRAEFIX = 24
_web_anm_cache: dict = {}
_web_anm_sperre = threading.Lock()


def _ip_fuer_vorschlag(ip: str) -> str:
    """IPv4-Adresse als Vorschlag: IPv4-gemappt -> IPv4; IPv6, Loopback und
    Unlesbares -> '' (Loopback ist im Paketfilter immer frei)."""
    import ipaddress
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return ""
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    if a.version != 4 or a.is_loopback or a.is_unspecified:
        return ""
    return str(a)


def web_anmeldungen(tage: int = 7, hoechstens: int = 50) -> list[dict]:
    """Netze (IPv4 /24) mit ANGEMELDETEN Anfragen der letzten ``tage`` Tage: je
    Netz Zahl der Adressen, Sitzungen und Konten, die Konten selbst (hoechstens
    fuenf) und die letzte Anfrage (Sekunden). Meiste Konten zuerst. Anfragen
    ohne Benutzer zaehlen nicht."""
    import ipaddress
    schluessel = (int(tage), int(hoechstens))
    jetzt = time.time()
    with _web_anm_sperre:
        c = _web_anm_cache.get(schluessel)
        if c and jetzt - c[0] < _WEB_ANM_FRIST_S:
            return [dict(x) for x in c[1]]
    je_netz: dict = {}
    for e in _zugriff_lesen(jetzt - tage * 86400, jetzt):
        benutzer = str(e.get("benutzer") or "")
        ip = _ip_fuer_vorschlag(e.get("ip") or "")
        if not benutzer or not ip:
            continue
        netz = str(ipaddress.ip_network(f"{ip}/{_WEB_ANM_PRAEFIX}", strict=False))
        g = je_netz.setdefault(netz, {"adressen": set(), "sitzungen": set(), "konten": set(), "zuletzt": 0})
        g["adressen"].add(ip)
        g["sitzungen"].add(str(e.get("sitzung") or benutzer))
        g["konten"].add(norm(benutzer))
        g["zuletzt"] = max(g["zuletzt"], int(e.get("ts") or 0))
    liste = [{"netz": n, "adressen": len(g["adressen"]), "anzahl": len(g["sitzungen"]),
              "konten_zahl": len(g["konten"]), "konten": sorted(g["konten"])[:5],
              "zuletzt": g["zuletzt"]} for n, g in je_netz.items()]
    liste.sort(key=lambda x: (x["konten_zahl"], x["zuletzt"]), reverse=True)
    liste = liste[:max(0, int(hoechstens))]
    with _web_anm_sperre:
        _web_anm_cache[schluessel] = (jetzt, liste)
    return [dict(x) for x in liste]


def _aus_zugriff(e: dict) -> dict:
    aend = e.get("methode") not in LESEND and not e.get("nachtrag")
    objekt = ", ".join(f"{k}={v}" for k, v in (e.get("params") or {}).items())
    return {"ts": e.get("ts"), "quelle": "zugriff", "benutzer": e.get("benutzer", ""),
            "sitzung": e.get("sitzung", ""), "ip": e.get("ip", ""),
            "aktion": e.get("aktion") or e.get("route") or e.get("pfad", ""),
            "objekt": objekt, "status": e.get("status"), "aenderung": aend,
            "methode": e.get("methode", ""), "pfad": e.get("pfad", ""),
            "details": {k: e[k] for k in ("route", "query", "vorgaenge", "wiederholt",
                                          "dauer_ms", "bytes", "programm", "admin",
                                          "angemeldet", "sensibel", "nachtrag") if k in e}}


def _sicherheit_lesen(von: float, bis: float):
    try:
        from backend import sicherheits_log
        pfad = sicherheits_log.DATEI
    except Exception:  # noqa: BLE001
        return
    for z in _rueckwaerts(Path(pfad)):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        ts = e.get("ts") if isinstance(e, dict) else None
        if not isinstance(ts, (int, float)):
            continue
        if ts < von:
            return          # Kette wird in Zeitfolge geschrieben
        if ts <= bis:
            yield e


def _aus_sicherheit(e: dict) -> dict:
    d = dict(e.get("details") or {})
    return {"ts": e.get("ts"), "quelle": "sicherheit", "benutzer": e.get("benutzer", ""),
            "sitzung": "", "ip": e.get("ip", ""), "aktion": e.get("art", ""),
            "objekt": str(d.get("objekt") or d.get("aktion") or "")[:300],
            "status": e.get("ergebnis", ""), "aenderung": True,
            "methode": str(d.get("methode") or ""), "pfad": str(d.get("pfad") or ""),
            "details": {k: v for k, v in d.items() if k not in ("methode", "pfad")}}


def _audit_lesen(von: float, bis: float):
    try:
        from backend import audit_log
        pfad = audit_log.AUDIT_FILE
    except Exception:  # noqa: BLE001
        return
    for z in _rueckwaerts(Path(pfad)):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        ts = e.get("ts") if isinstance(e, dict) else None
        if not isinstance(ts, (int, float)):
            continue
        if ts < von - _RAND_S:
            return
        if von <= ts <= bis:
            yield e


def _aus_audit(e: dict) -> dict:
    args = dict(e.get("args") or {})
    if e.get("tool") == "[task]":
        aktion, objekt = "chat_auftrag", str(args.get("task") or "")
        ip = str(args.get("client_ip") or e.get("ip") or "")
        det = {k: args[k] for k in ("client_type",) if k in args}
    else:
        aktion = "werkzeug"
        teile = [f"{k}={_kappen(v)}" for k, v in args.items()][:8]
        objekt = f"{e.get('tool', '')}" + (f" ({', '.join(teile)})" if teile else "")
        ip = str(e.get("ip") or "")
        det = {k: e[k] for k in ("duration_ms", "result_len") if e.get(k) is not None}
    return {"ts": e.get("ts"), "quelle": "chat", "benutzer": e.get("user", ""),
            "sitzung": "", "ip": ip, "aktion": aktion, "objekt": objekt[:400],
            "status": "", "aenderung": True, "methode": "", "pfad": "", "details": det}


QUELLEN = ("zugriff", "sicherheit", "chat")


def verlauf(benutzer: str = "", sitzung: str = "", ip: str = "", von: float | None = None,
            bis: float | None = None, nur_aenderungen: bool = False, suche: str = "",
            limit: int = 500, quellen=QUELLEN) -> dict:
    """Zeitleiste eines Benutzers (oder aller) aus Zugriffsprotokoll,
    Sicherheitsprotokoll und Tool-Audit, juengste zuerst, gefiltert VOR dem
    Deckel. Dazu die Sitzungen im Zeitraum (Anmeldung, erste/letzte Aktion,
    Adressen, Anzahl, abgemeldet)."""
    jetzt = time.time()
    bis = float(bis) if bis else jetzt
    von = float(von) if von else bis - 86400
    sitzung = (sitzung or "").strip().lower()
    ip = (ip or "").strip().lower()
    suche = (suche or "").strip().lower()
    quellen = set(quellen or QUELLEN)

    def passt(x: dict) -> bool:
        if not _benutzer_passt(benutzer, x.get("benutzer", "")):
            return False
        if sitzung and not str(x.get("sitzung", "")).lower().startswith(sitzung):
            return False
        if ip and ip not in str(x.get("ip", "")).lower():
            return False
        if nur_aenderungen and not x.get("aenderung"):
            return False
        if suche and suche not in json.dumps(x, ensure_ascii=False).lower():
            return False
        return True

    alle: list[dict] = []
    sitzungen: dict = {}
    noch_offen = offen()         # gezaehlt, aber noch in keiner Zeile
    anfragen: dict = {}          # (benutzer, pfad) -> [ts] fuer die Doppel-Pruefung
    if "zugriff" in quellen:
        for roh in _zugriff_lesen(von, bis):
            x = _aus_zugriff(roh)
            # Juengste Zeile eines Abrufs: hier haengen die offenen Wiederholungen
            n_offen = noch_offen.pop(_schluessel(roh), 0) if roh.get("methode") in LESEND else 0
            if n_offen:
                x["details"]["offen"] = n_offen
            anfragen.setdefault((norm(x["benutzer"]), x["pfad"]), []).append(x["ts"])
            if not passt(x):
                continue
            alle.append(x)
            s = x["sitzung"] or "?"
            g = sitzungen.setdefault(s, {"sitzung": x["sitzung"], "benutzer": x["benutzer"],
                                         "angemeldet": roh.get("angemeldet"), "erste": x["ts"],
                                         "letzte": x["ts"], "ips": [], "programme": [],
                                         "anzahl": 0, "aenderungen": 0, "abgemeldet": None})
            g["anzahl"] += (0 if roh.get("nachtrag") else 1) + int(roh.get("wiederholt") or 0) + n_offen
            g["aenderungen"] += 1 if x["aenderung"] else 0
            g["erste"] = min(g["erste"], x["ts"])
            g["letzte"] = max(g["letzte"], x["ts"])
            if x["ip"] and x["ip"] not in g["ips"]:
                g["ips"].append(x["ip"])
            prog = roh.get("programm")
            if prog and prog not in g["programme"] and len(g["programme"]) < 5:
                g["programme"].append(prog)
            if roh.get("route") == "/api/logout" and 200 <= int(roh.get("status") or 0) < 300:
                g["abgemeldet"] = x["ts"]
    if "sicherheit" in quellen:
        for roh in _sicherheit_lesen(von, bis):
            x = _aus_sicherheit(roh)
            if roh.get("art") in _SPROT_DOPPELT and x["pfad"]:
                ts_liste = anfragen.get((norm(x["benutzer"]), x["pfad"]), [])
                if any(abs(t - x["ts"]) <= 120 for t in ts_liste):
                    continue
            if passt(x):
                alle.append(x)
    if "chat" in quellen:
        for roh in _audit_lesen(von, bis):
            x = _aus_audit(roh)
            if passt(x):
                alle.append(x)
    alle.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    gesamt = len(alle)
    limit = max(1, min(int(limit or 500), 5000))
    liste = sorted(sitzungen.values(), key=lambda g: g["letzte"], reverse=True)
    return {"eintraege": alle[:limit], "gesamt": gesamt, "sitzungen": liste,
            "von": int(von), "bis": int(bis)}


# ─── Aufbewahrung ──────────────────────────────────────────────────────────

def prune_older_than(cutoff_ts: float) -> int:
    """Zeilen vor ``cutoff_ts`` entfernen. Zeilenweise kopiert (die Datei kann
    gross sein), atomar ersetzt. Ohne Zeitstempel bleibt eine Zeile stehen."""
    if cutoff_ts is None or not DATEI.exists():
        return 0
    weg = 0
    with _lock:
        tmp = DATEI.with_suffix(".jsonl.tmp")
        with DATEI.open("r", encoding="utf-8", errors="replace") as ein, \
                tmp.open("w", encoding="utf-8") as aus:
            for z in ein:
                if not z.strip():
                    continue
                try:
                    ts = json.loads(z).get("ts")
                except (ValueError, AttributeError):
                    ts = None
                if isinstance(ts, (int, float)) and ts < cutoff_ts:
                    weg += 1
                    continue
                aus.write(z if z.endswith("\n") else z + "\n")
        if weg:
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, DATEI)
        else:
            tmp.unlink(missing_ok=True)
    return weg
