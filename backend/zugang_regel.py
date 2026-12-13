"""Deny-by-default fuer alle Routen (BSI M10, 2026-10-12).

WARUM: Bis hierher war jede Route OFFEN, an die niemand ``Depends(require_…)``
gehaengt hat – Schutz nur je Route, und die vergessene meldet sich nicht. Der
BSI-Abgleich zaehlte 61 von 545 Routen ohne Dependency; die meisten zu Recht
(Seitenrahmen, Anmeldung, Zustandsabfrage), einige mit eigener Pruefung im
Rumpf – aber keine Stelle, die das fuer die NAECHSTE Route erzwingt.

Diese Middleware bestimmt fuer jede Anfrage die Route (dieselbe Reihenfolge wie
der Router) und laesst sie nur durch, wenn

  * die Route eine Anmelde-Dependency traegt (``require_*`` im Abhaengigkeits-
    baum – die Dependency prueft dann wie bisher selbst), ODER
  * sie in ``AUSNAHMEN`` steht – je Eintrag mit Art und Grund, keine
    Sammelfreigabe.

Fuer jede ANDERE Route verlangt sie eine gueltige Anmeldung (dieselbe Pruefung
wie ``require_auth``, inkl. Sperre/Kennwortwechsel/Anmeldeberechtigung). Eine
vergessene Dependency macht eine Route damit "nur fuer Angemeldete" statt
"fuer jeden" – fail-closed, ohne dass die Route kaputtgeht. Jede solche Route
wird einmal im Journal genannt, und ``zustand()`` liefert die Liste (Sicherheit
-> Zugangsregeln, Waechter ``tests/test_bsi_m10.py``).

ARTEN der Ausnahmen:
  seite       – HTML-Rahmen ohne Daten; die Anmeldung laeuft danach im Browser
                ueber die API (die selbst geschuetzt ist).
  anmeldung   – der Weg ZUR Anmeldung (kann keine Anmeldung voraussetzen).
  oeffentlich – bewusst ohne Anmeldung, Inhalt ohne Schutzbedarf.
  selbst      – prueft im Rumpf selbst (anderer Nachweis als die Sitzung:
                Agent-Schluessel, Freigabe-Token, Einmal-Ticket, localhost).
                Der Waechter verlangt dort einen Pruefaufruf im Rumpf.

WebSocket-Routen ohne Eintrag werden geschlossen (1008): ein WebSocket traegt
seinen Nachweis im ersten Rahmen oder als Ticket, die Middleware kann ihn
nicht pruefen – also gibt es dort nur die ausdrueckliche Ausnahme.

RUMPF VOR DER ANMELDUNG (Befund N3, Mythos 5.2, 2026-11-30): FastAPI liest den
Rumpf einer Route mit Body-Parametern (``UploadFile``/``Form``/JSON-Modell)
VOLLSTAENDIG ein, BEVOR es die Dependencies aufloest – ein Upload ohne Konto
landete bis zu seiner vollen Groesse als Zwischendatei im Temp-Ordner, erst
danach kam das 401. Fuer genau diese Routen (``body_field`` gesetzt) ruft die
Middleware deshalb die WURZEL-Pruefungen der Route vorab auf (``vorab``):
die ``require_*`` im Abhaengigkeitsbaum, die selbst keine weitere
``require_*`` mehr unter sich haben (``require_sap_access`` -> ``require_auth``).
Es gilt also derselbe Nachweis wie an der Route selbst (Sitzung,
Agent-Schluessel, Delegations-Schluessel, Abruf-Schluessel) – keine zweite
Liste, die auseinanderlaufen kann. Die Bereichs-Pruefung darueber laeuft
danach wie bisher in der Route. Abgewiesen wird ohne ein Byte zu lesen.
Besteht die Vorabpruefung, liest die Route ihren Rumpf gedeckelt
(``rumpf_grenze``: feste Grenze je Route + Plattenplatz im Temp-Ordner).
"""
from __future__ import annotations

import json
from typing import Callable, Iterable

# (Methode, Pfad) -> (Art, Grund). Methode "WS" fuer WebSockets, "MOUNT" fuer
# eingehaengte Unteranwendungen (Pfad = Praefix).
AUSNAHMEN: dict[tuple[str, str], tuple[str, str]] = {
    # ── Seitenrahmen ──
    ("GET", "/"): ("seite", "Startseite/Anmeldemaske"),
    ("GET", "/manifest.json"): ("seite", "PWA-Manifest"),
    ("GET", "/chat"): ("seite", "Seitenrahmen"),
    ("GET", "/userchat"): ("seite", "Seitenrahmen"),
    ("GET", "/portal"): ("seite", "Seitenrahmen"),
    ("GET", "/wissen"): ("seite", "Seitenrahmen"),
    ("GET", "/supportagent"): ("seite", "Seitenrahmen"),
    ("GET", "/settings"): ("seite", "Seitenrahmen"),
    ("GET", "/api"): ("seite", "API-Dokumentationsseite (Rahmen)"),
    ("GET", "/support-api"): ("seite", "Support-API-Dokumentation (Rahmen)"),
    ("GET", "/sap"): ("seite", "Seitenrahmen"),
    ("GET", "/vemas"): ("seite", "Seitenrahmen"),
    ("GET", "/excel"): ("seite", "Seitenrahmen"),
    ("GET", "/email"): ("seite", "Seitenrahmen"),
    ("GET", "/tracks"): ("seite", "Seitenrahmen"),
    ("GET", "/sql"): ("seite", "Seitenrahmen (Daten ueber /api/sql/*, require_schema_access)"),
    ("GET", "/muster"): ("seite", "Seitenrahmen (Daten ueber /api/muster/*, require_muster_access)"),
    ("GET", "/jira-addon"): ("seite", "Seitenrahmen"),
    ("GET", "/confluence-addon"): ("seite", "Seitenrahmen"),
    ("GET", "/ai-mouse"): ("seite", "Seitenrahmen"),
    ("GET", "/feedback"): ("seite", "Seitenrahmen"),
    ("GET", "/wissensgraph"): ("seite", "Seitenrahmen (Daten nur fuer Admins)"),
    ("GET", "/support"): ("seite", "Seitenrahmen"),
    ("GET", "/addin/manifest.xml"): ("seite", "Outlook-Add-in-Manifest (wird von Office ohne Sitzung geladen)"),
    ("GET", "/addin/taskpane.html"): ("seite", "Outlook-Aufgabenbereich (Rahmen)"),
    ("GET", "/addin/idp-fertig.html"): ("seite", "Fertigseite der IdP-Anmeldung im Office-Dialog (ohne Daten)"),
    ("GET", "/idp-bestaetigen"): ("seite", "Bestaetigungsseite der App-Anmeldung (ohne Daten)"),
    ("GET", "/addin/icon-{groesse}.png"): ("seite", "Add-in-Symbol"),
    ("GET", "/excel-addin/manifest.xml"): ("seite", "Excel-Add-in-Manifest"),
    ("GET", "/excel-addin/taskpane.html"): ("seite", "Excel-Aufgabenbereich (Rahmen)"),
    ("GET", "/excel-addin/icon-{groesse}.png"): ("seite", "Add-in-Symbol"),
    ("MOUNT", "/static"): ("seite", "Oberflaechen-Dateien (JS/CSS/Bilder)"),
    ("MOUNT", "/novnc"): ("seite", "noVNC-Dateien; die Verbindung selbst braucht ein Ticket"),
    # ── Anmeldung ──
    ("POST", "/api/login"): ("anmeldung", "Anmeldung"),
    ("POST", "/api/verify-token"): ("anmeldung", "Sitzung pruefen (liefert ohne Sitzung nur 'ungueltig')"),
    ("POST", "/api/addin/sso"): ("anmeldung", "Anmeldung des Outlook-Add-ins per Office-SSO"),
    ("GET", "/api/login/oidc/status"): ("anmeldung", "Anmeldemaske: gibt es die IdP-Anmeldung?"),
    ("GET", "/api/login/oidc/start"): ("anmeldung", "IdP-Anmeldung beginnen (Weiterleitung zum IdP)"),
    ("GET", "/api/login/oidc/callback"): ("anmeldung", "Rueckkehr vom IdP (state + Browser-Cookie)"),
    ("POST", "/api/login/oidc/einloesen"): ("anmeldung", "Einloese-Schein der IdP-Anmeldung gegen Sitzung"),
    ("POST", "/api/login/oidc/app-einloesen"): ("anmeldung", "Einmal-Code + PKCE eines Clients gegen Bearer-Token"),
    ("GET", "/api/login/oidc/app-bestaetigung"): ("anmeldung", "Bestaetigungsseite: Client und Konto (nur mit Cookie aus dem Callback)"),
    ("POST", "/api/login/oidc/app-bestaetigen"): ("anmeldung", "App-Anmeldung bestaetigen/ablehnen, erst dann Einmal-Code"),
    ("GET", "/api/security/my-block"): ("selbst", "eigene Sperr-Info – auch fuer gesperrte Konten, prueft das Token selbst"),
    # ── oeffentlich ──
    ("GET", "/api/health"): ("oeffentlich", "Zustandsabfrage, liefert nur ok"),
    ("GET", "/api/version"): ("oeffentlich", "Versionsnummer fuer die Anmeldemaske"),
    # /api/config ist seit 2026-11-16 NICHT mehr oeffentlich (require_local_auth,
    # Desktop nur fuer Administratoren) – der Eintrag entfiel deshalb.
    ("GET", "/api/branding"): ("oeffentlich", "Marke/Farben – gebraucht auf der Anmeldemaske"),
    ("GET", "/api/branding/logo"): ("oeffentlich", "Logo – gebraucht auf der Anmeldemaske"),
    ("GET", "/api/branding/portal-video"): ("oeffentlich", "Portal-Video der Marke"),
    ("GET", "/api/cert"): ("oeffentlich", "Server-Zertifikat zum Importieren (oeffentlicher Schluessel)"),
    ("POST", "/api/csp-report"): ("oeffentlich", "CSP-Verstossmeldungen des Browsers (BSI H4), ohne Sitzung gesendet"),
    ("GET", "/api/addin/version"): ("oeffentlich", "Versionsabgleich des Add-ins"),
    ("POST", "/api/addin/diag"): ("oeffentlich", "Start-Diagnose des Outlook-Add-ins (vor der Anmeldung, nur Journal)"),
    ("GET", "/api/excel-addin/version"): ("oeffentlich", "Versionsabgleich des Add-ins"),
    ("GET", "/api/avatar/config"): ("selbst", "Avatar-Darstellung; prueft Sitzung/Schluessel im Rumpf"),
    ("GET", "/erweiterung/jira/updates.xml"): ("oeffentlich", "Update-Auskunft fuer Chrome/Edge: der Browser fragt ohne Cookies; 404, solange aus"),
    ("GET", "/erweiterung/jira/jira.crx"): ("oeffentlich", "Signiertes Paket der Jira-Erweiterung fuer Chrome/Edge (ohne Geheimnisse); 404, solange aus"),
    ("GET", "/api/vision/download/stream-tools"): ("oeffentlich", "Weiterleitung auf den oeffentlichen Download"),
    # ── prueft selbst ──
    ("POST", "/api/feedback"): ("selbst", "Sitzung oder Agent-Schluessel, auch im Rumpf (App-Clients)"),
    ("GET", "/api/avatar/graphics"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/avatar/ask"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/avatar/stop"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/support/query"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/support/summarize"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/agent/task"): ("selbst", "nur Agent-Schluessel"),
    ("GET", "/api/knowledge/pull/manifest"): ("selbst", "Freigabe-Token des Standorts"),
    ("GET", "/api/knowledge/pull/file"): ("selbst", "Freigabe-Token des Standorts"),
    ("GET", "/api/vision/stream"): ("selbst", "Administrator (Kopf oder Abruf-Schluessel) oder gesetzter Stream-Schluessel"),
    ("POST", "/api/tts"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("GET", "/api/tts/voices"): ("selbst", "Sitzung oder Agent-Schluessel"),
    ("POST", "/api/whatsapp/incoming"): ("selbst", "nur von localhost (WhatsApp-Bridge)"),
    ("WS", "/ws"): ("selbst", "Token im ersten Rahmen"),
    ("WS", "/ws/users"): ("selbst", "Token im ersten Rahmen"),
    ("WS", "/ws/vnc"): ("selbst", "Einmal-Ticket (BSI M4)"),
    ("MOUNT", "/webdav"): ("selbst", "WebDAV mit eigener Anmeldung (Basic, eigenes Kennwort)"),
}
ARTEN = ("seite", "anmeldung", "oeffentlich", "selbst")


def _schluessel(route) -> list[tuple[str, str]]:
    """(Methode, Pfad)-Schluessel einer Route fuer den Abgleich mit AUSNAHMEN."""
    pfad = getattr(route, "path_format", None) or getattr(route, "path", "")
    cls = type(route).__name__
    if cls == "Mount":
        return [("MOUNT", getattr(route, "path", pfad))]
    if "WebSocket" in cls:
        return [("WS", pfad)]
    methoden = getattr(route, "methods", None) or set()
    return [(m, pfad) for m in sorted(methoden) if m != "HEAD"] or [("GET", pfad)]


def _aufrufe(dependant) -> Iterable:
    """Alle ``call`` im Abhaengigkeitsbaum einer Route (rekursiv)."""
    stapel = [dependant]
    while stapel:
        d = stapel.pop()
        if d is None:
            continue
        c = getattr(d, "call", None)
        if c is not None:
            yield c
        stapel.extend(getattr(d, "dependencies", None) or [])


def _knoten(dependant) -> Iterable:
    """Alle Knoten im Abhaengigkeitsbaum (rekursiv, inklusive Wurzel)."""
    stapel = [dependant]
    while stapel:
        d = stapel.pop()
        if d is None:
            continue
        yield d
        stapel.extend(getattr(d, "dependencies", None) or [])


def anmelde_wurzeln(route, anmelde_funktionen: set) -> tuple:
    """Die ``require_*`` einer Route, unter denen keine weitere ``require_*``
    haengt – also die Stellen, die den Nachweis selbst lesen. Reihenfolge wie
    im Baum, jede Funktion einmal."""
    dep = getattr(route, "dependant", None)
    if dep is None:
        return ()
    out = []
    for k in _knoten(dep):
        c = getattr(k, "call", None)
        if c not in anmelde_funktionen or c in out:
            continue
        unter = [getattr(u, "call", None) for u in _knoten(k) if u is not k]
        if not any(u in anmelde_funktionen for u in unter):
            out.append(c)
    return tuple(out)


def liest_rumpf_vor_dependencies(route) -> bool:
    """Liest FastAPI fuer diese Route den Rumpf, BEVOR die Dependencies laufen?
    Das ist genau dann der Fall, wenn die Route ein ``body_field`` hat."""
    return getattr(route, "body_field", None) is not None


def einstufen(route, anmelde_funktionen: set) -> tuple[str, str]:
    """('dependency'|'ausnahme'|'ohne_regel', Grund)."""
    dep = getattr(route, "dependant", None)
    if dep is not None and any(c in anmelde_funktionen for c in _aufrufe(dep)):
        return "dependency", ""
    for k in _schluessel(route):
        if k in AUSNAHMEN:
            art, grund = AUSNAHMEN[k]
            return "ausnahme", "%s: %s" % (art, grund)
    return "ohne_regel", ""


class ZugangsMiddleware:
    """Reine ASGI-Middleware (wirkt auch fuer WebSockets).

    ``anmelde_funktionen``: liefert die Menge der Anmelde-Dependencies (spaet
    ausgewertet – sie sind beim Einhaengen der Middleware noch nicht definiert).
    ``pruefen``: ``async (Request) -> None``, wirft HTTPException wie
    ``require_auth``.
    ``vorab``: ``async (Request, wurzeln) -> None``, ruft die Wurzel-Pruefungen
    einer Route mit Rumpf vor dem Einlesen auf und wirft deren HTTPException
    (Befund N3). ``None`` = keine Vorabpruefung.
    ``rumpf_grenze``: ``(route) -> int | None`` – feste Grenze des Rumpfs
    dieser Route (``None`` = nur Plattenplatz). Wirkt nur zusammen mit
    ``vorab``, also nach bestandener Anmeldung.
    """

    def __init__(self, app, anmelde_funktionen: Callable[[], set] = lambda: set(),
                 pruefen=None, vorab=None, rumpf_grenze=None):
        self.app = app
        self._funktionen_quelle = anmelde_funktionen
        self._pruefen = pruefen
        self._vorab = vorab
        self._rumpf_grenze = rumpf_grenze
        self._stufe: dict = {}          # id(route) -> Einstufung (Routen aendern sich kaum)
        self._wurzeln: dict = {}        # id(route) -> Wurzel-Pruefungen, () = keine Vorabpruefung
        self._gemeldet: set = set()

    def _vorab_wurzeln(self, route) -> tuple:
        k = id(route)
        if k not in self._wurzeln:
            self._wurzeln[k] = (anmelde_wurzeln(route, self._funktionen_quelle())
                                if liest_rumpf_vor_dependencies(route) else ())
        return self._wurzeln[k]

    def _einstufung(self, route) -> str:
        k = id(route)
        if k not in self._stufe:
            stufe, _ = einstufen(route, self._funktionen_quelle())
            self._stufe[k] = stufe
            if stufe == "ohne_regel" and k not in self._gemeldet:
                self._gemeldet.add(k)
                print("[Zugang] Route ohne Zugangsregel – verlangt Anmeldung (BSI M10): %s"
                      % ", ".join("%s %s" % s for s in _schluessel(route)), flush=True)
        return self._stufe[k]

    @staticmethod
    def _route(scope):
        from starlette.routing import Match
        app = scope.get("app")
        router = getattr(app, "router", None)
        for r in getattr(router, "routes", None) or []:
            try:
                m, _ = r.matches(scope)
            except Exception:  # noqa: BLE001
                continue
            if m == Match.FULL:
                return r
        return None                      # 404/405 entscheidet der Router

    async def __call__(self, scope, receive, send):
        if scope.get("type") not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        route = self._route(scope)
        if route is None:
            return await self.app(scope, receive, send)
        stufe = self._einstufung(route)
        if stufe == "dependency":
            if scope["type"] == "http" and self._vorab is not None:
                wurzeln = self._vorab_wurzeln(route)
                if wurzeln:
                    from starlette.requests import Request
                    try:
                        await self._vorab(Request(scope, receive), wurzeln)
                    except Exception as e:  # noqa: BLE001
                        # connection: close – der ungelesene Rumpf soll nicht
                        # noch als naechste Anfrage gedeutet werden.
                        await _abweisen(send, e, schliessen=True)
                        return
                    if self._rumpf_grenze is not None:
                        from backend import rumpf_grenze as _rg
                        await _rg.deckeln(self.app, scope, receive, send,
                                          self._rumpf_grenze(route))
                        return
            return await self.app(scope, receive, send)
        if stufe != "ohne_regel":
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        from starlette.requests import Request
        fehler = None
        if self._pruefen is not None:
            try:
                await self._pruefen(Request(scope, receive))
                return await self.app(scope, receive, send)
            except Exception as e:  # noqa: BLE001
                fehler = e
        await _abweisen(send, fehler)


async def _abweisen(send, fehler, schliessen: bool = False) -> None:
    """Antwort wie eine HTTPException der Dependency (Status + ``detail``)."""
    status = int(getattr(fehler, "status_code", 401) or 401)
    detail = str(getattr(fehler, "detail", "") or "Nicht authentifiziert")
    body = json.dumps({"detail": detail}).encode()
    kopf = [(b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode())]
    if schliessen:
        kopf.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": status, "headers": kopf})
    await send({"type": "http.response.body", "body": body})


def zustand(app, anmelde_funktionen: set) -> dict:
    """Ueberblick fuer Sicherheit -> Zugangsregeln und die Live-Probe."""
    out = {"routen": 0, "dependency": 0, "ausnahmen": [], "ohne_regel": [],
           "verwaiste_ausnahmen": []}
    gesehen = set()
    for r in getattr(app.router, "routes", []):
        out["routen"] += 1
        stufe, grund = einstufen(r, anmelde_funktionen)
        schl = _schluessel(r)
        gesehen.update(schl)
        if stufe == "dependency":
            out["dependency"] += 1
        elif stufe == "ausnahme":
            out["ausnahmen"].append({"route": " ".join(schl[0]), "grund": grund})
        else:
            out["ohne_regel"].append(" ".join(schl[0]))
    # Ausnahmen ohne Route (umbenannt/entfernt) – MOUNTs, die je System fehlen
    # duerfen (noVNC, WebDAV), sind dabei kein Befund.
    out["verwaiste_ausnahmen"] = sorted(
        " ".join(k) for k in AUSNAHMEN if k not in gesehen and k[0] != "MOUNT")
    return out
