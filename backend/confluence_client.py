"""Geteilter Confluence-REST-Client.

Wird sowohl vom Skill (``skills/confluence/main.py``) als auch von den
``/api/confluence/*``-Endpoints (``backend/main.py``, fuer den Confluence-Reiter)
genutzt – damit es nur EINE Implementierung der Auth-/Request-Logik gibt.

Auth:
- Personal Access Token (Server/Data-Center) wird immer als Bearer gesendet.
  Das Benutzerfeld wird nicht benoetigt (PAT ist nicht an einen Benutzer gebunden).

NUR-LESEN (Betreiber 2026-11-05, "wie bei SAP: immer aktiv, nicht abschaltbar"):
``_request`` laesst nur GET durch. Der Personal Access Token soll nur Leserechte
haben; auf Server/Data-Center hat ein PAT aber KEINE Bereichsbeschraenkung, er
traegt alle Rechte seines Benutzers – die Grenze muss deshalb hier liegen, nicht
im Token. Die Methoden zum Aendern, Loeschen, Kommentieren und Hochladen gibt es
nicht mehr.

EINZIGE, BENANNTE AUSNAHME: ``create_page`` (+ ``upload_attachment_bytes`` fuer
dessen Bilder) fuer "Als neue Confluence-Seite" beim Destillat in /wissen (Entscheidung des Betreibers 2026-11-05). Es legt nur an,
nie ueberschreibt es, und es ist ein Klick des Menschen, kein KI-Werkzeug. Dafuer
braucht der benutzte Token Schreibrecht im Zielbereich.

Alle Methoden sind synchron (``requests``). Aufrufer im async-Kontext muessen
sie via ``asyncio.to_thread`` ausfuehren, um den Event-Loop nicht zu blockieren.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote

import requests

# Nur-Lesen: Text der Ablehnung und die einzige erlaubte Ausnahme (siehe Kopf).
NUR_LESEN_TEXT = ("Confluence ist nur lesend angebunden – Seiten anlegen, aendern, "
                  "loeschen, kommentieren und Anhaenge hochladen sind gesperrt.")
SCHREIB_AUSNAHMEN = ("destillat",)


def get_confluence_config() -> dict:
    """Liest die in der Skill-Config hinterlegten Confluence-Werte."""
    try:
        from backend.config import config
        return config.get_skill_states().get("confluence", {}).get("config", {}) or {}
    except Exception:
        return {}


def html_to_text(s: str, limit: int = 4000) -> str:
    """Reduziert Confluence-Storage-HTML auf lesbaren (Markdown-aehnlichen) Text.
    Block-Elemente werden mit Zeilenumbruechen abgetrennt, Ueberschriften als
    ``##`` markiert und Listenpunkte mit ``- `` versehen, damit das Frontend die
    Struktur rendern kann (frueher klebten Ueberschriften am Folgetext)."""
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<h[1-6][^>]*>", "\n\n## ", s, flags=re.I)   # Ueberschriften markieren
    s = re.sub(r"</h[1-6]\s*>", "\n\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)          # Listenpunkte
    s = re.sub(r"</p\s*>", "\n\n", s, flags=re.I)
    s = re.sub(r"</li\s*>", "\n", s, flags=re.I)
    s = re.sub(r"</tr\s*>", "\n", s, flags=re.I)             # Tabellenzeilen
    s = re.sub(r"</(div|table|thead|tbody|section|article|blockquote|ul|ol)\s*>",
               "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    if len(s) > limit:
        s = s[:limit] + " …[gekuerzt]"
    return s


class ConfluenceError(Exception):
    """Fehler bei einer Confluence-Anfrage (mit HTTP-Status)."""

    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class ConfluenceClient:
    """Minimaler, geteilter Confluence-REST-Client."""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg if cfg is not None else get_confluence_config()
        self.base = (cfg.get("base_url") or "").strip().rstrip("/")
        self.user = (cfg.get("user") or "").strip()
        self.token = (cfg.get("api_token") or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.base and self.token)

    # ── intern ────────────────────────────────────────────────────
    def _headers(self, extra: dict | None = None) -> dict:
        # Server/DC: Personal Access Token IMMER als Bearer senden – auch wenn
        # versehentlich ein Benutzer eingetragen ist (PAT ist nicht user-gebunden).
        h = {"Accept": "application/json", "Authorization": "Bearer " + self.token}
        if extra:
            h.update(extra)
        return h

    def _request(self, method: str, path: str, *, params=None, json=None,
                 headers=None, files=None, data=None, ausnahme: str = ""):
        # Nur-Lesen VOR allem anderen: ein gesperrter Aufruf verlaesst den
        # Prozess nicht, auch nicht als fehlschlagender Versuch.
        if (method or "").upper() != "GET" and ausnahme not in SCHREIB_AUSNAHMEN:
            raise ConfluenceError(0, NUR_LESEN_TEXT)
        if not self.configured:
            raise ConfluenceError(0, "Confluence ist nicht konfiguriert (URL/Token fehlen).")
        url = self.base + path
        if (method or "").upper() != "GET" and json is not None:
            # Data Loss Protection (backend/dlp.py): kein Kennwort erreicht Confluence.
            # Anhaenge (files) sind Bilder des Destillats, kein Lesetext.
            from backend import dlp
            json, _n = dlp.baum(json, "confluence")
        r = requests.request(
            method, url, params=params or {}, json=json,
            headers=self._headers(headers),
            files=files, data=data, timeout=20)
        if r.status_code >= 400:
            msg = ""
            try:
                j = r.json()
                msg = j.get("message") or j.get("statusText") or ""
            except ValueError:
                msg = (r.text or "")[:200]
            raise ConfluenceError(r.status_code, msg or ("HTTP %s" % r.status_code))
        try:
            return r.json()
        except ValueError:
            return {}

    # ── High-Level ────────────────────────────────────────────────
    def current_user(self) -> dict:
        """Wer ist dieser Token in Confluence? (``/rest/api/user/current``)

        Gegenstueck zu ``JiraClient.myself()`` und aus demselben Grund da: ein
        Token ist ohne diese Auskunft eine Zeichenkette ohne Aussage, und ein
        versehentlich fremder faellt nie auf. Rueckgabe hat die Felder
        ``displayName`` und ``username``/``userKey`` (Server/Data-Center).

        Bewusst KEIN Rueckfall auf ``spaces()`` hier drin: diese Methode
        beantwortet genau eine Frage, und ein Aufrufer, der auch mit einer
        anonymen Lebendpruefung zufrieden ist, entscheidet das selbst
        (``confluence_accounts.testen``)."""
        return self._request("GET", "/rest/api/user/current") or {}

    def spaces(self, limit: int = 50) -> list[dict]:
        d = self._request("GET", "/rest/api/space", params={"limit": limit})
        return d.get("results", [])

    def space(self, key: str) -> dict:
        """Genau EIN Bereich – Schluessel, Name, Typ, Link, Startseite.

        Antwortet Confluence mit 404, wirft ``ConfluenceError(404)``: der
        Bereich existiert nicht ODER der Zugang darf ihn nicht lesen –
        Confluence unterscheidet das bewusst nicht. Gebraucht fuer die Frage
        "sehe ich Bereich X?": eine Liste beantwortet sie nur, wenn sie
        vollstaendig ist, und eine erste Seite von 50 aus 489 war es nicht
        (ECHT 2026-11-13, NXPT stand alphabetisch dahinter)."""
        k = str(key or "").strip()
        if not k:
            raise ConfluenceError(0, "Bereichsschluessel fehlt.")
        d = self._request("GET", "/rest/api/space/%s" % quote(k, safe=""),
                          params={"expand": "homepage"})
        return {
            "key": d.get("key"),
            "name": d.get("name"),
            "type": d.get("type"),
            "link": self.link_for(d, d),
            "homepage": str(((d.get("homepage") or {}).get("id")) or ""),
        }

    def spaces_detailed(self, limit: int = 500) -> list[dict]:
        """Alle Spaces (Bereiche) mit Schluessel, Name, Typ und Web-Link.

        Blaettert ueber die Seiten der Confluence-API, bis ``limit`` erreicht
        ist oder keine weiteren Spaces mehr kommen.
        """
        out: list[dict] = []
        start, page = 0, 50
        while len(out) < limit:
            d = self._request("GET", "/rest/api/space",
                              params={"start": start, "limit": page})
            results = d.get("results", [])
            for s in results:
                out.append({
                    "key": s.get("key"),
                    "name": s.get("name"),
                    "type": s.get("type"),
                    "link": self.link_for(d, s),
                })
            if not self._weiter(d, results, page):
                break  # letzte Seite erreicht
            neu = self._naechster_start(d, start, results)
            if neu <= start:
                break           # Server zaehlt nicht weiter – nicht endlos fragen
            start = neu
        return out

    def pages_in_space(self, space: str, limit: int = 500,
                       with_parent: bool = False,
                       with_version: bool = False,
                       with_labels: bool = False) -> list[dict]:
        """Alle Seiten eines Bereichs (Space) mit ID, Titel und Web-Link.

        with_parent=True haengt je Seite `parent` an (ID der direkten
        Elternseite, "" fuer eine Wurzelseite) - Grundlage fuer die
        Baumansicht. Opt-in, weil `expand=ancestors` die Antwort vergroessert
        und die uebrigen Aufrufer nur die IDs brauchen.

        with_version=True haengt `version` an (Versionsnummer der Seite) -
        daran erkennt der Confluence-Abgleich eine Aenderung, OHNE jede Seite
        mit ihrem Inhalt abzurufen.

        with_labels=True haengt `labels` an (Namen der Tags, klein
        geschrieben) - Grundlage des Tag-Filters im Confluence-Abgleich.
        ⚠ FEHLT `metadata.labels` in der Antwort, steht `labels` auf None,
        NICHT auf []: "keine Tags" und "Tags unbekannt" sind verschiedene
        Aussagen, und nur die erste darf eine Seite aus dem Wissen nehmen.
        """
        out: list[dict] = []
        start, page = 0, 50
        expand = [e for e, an in (("ancestors", with_parent), ("version", with_version),
                                  ("metadata.labels", with_labels)) if an]
        while len(out) < limit:
            params = {"spaceKey": space, "type": "page", "start": start, "limit": page}
            if expand:
                params["expand"] = ",".join(expand)
            d = self._request("GET", "/rest/api/content", params=params)
            results = d.get("results", [])
            for s in results:
                item = {
                    "id": s.get("id"),
                    "title": s.get("title"),
                    "link": self.link_for(d, s),
                }
                if with_parent:
                    # ancestors ist von der Wurzel zur direkten Elternseite sortiert
                    anc = s.get("ancestors") or []
                    item["parent"] = str((anc[-1] or {}).get("id") or "") if anc else ""
                if with_version:
                    item["version"] = int(((s.get("version") or {}).get("number")) or 0)
                if with_labels:
                    lab = (s.get("metadata") or {}).get("labels")
                    item["labels"] = (
                        [str(x.get("name") or "").strip().lower()
                         for x in (lab.get("results") or []) if isinstance(x, dict)]
                        if isinstance(lab, dict) else None)
                out.append(item)
            if not self._weiter(d, results, page):
                break
            neu = self._naechster_start(d, start, results)
            if neu <= start:
                break           # Server zaehlt nicht weiter – nicht endlos fragen
            start = neu
        return out

    @staticmethod
    def _weiter(d: dict, results: list, page: int) -> bool:
        """Gibt es eine weitere Seite der Liste?

        Code-Review 2026-10-07: entschieden wurde an ``len(results) < page`` –
        kappt Confluence das ``limit`` (bei ``expand`` ueblich, die Antwort
        nennt dann ``limit: 25``) oder filtert nach dem Limit Rechte heraus,
        brach die Schleife nach der ersten Seite ab. Im Abgleich mit ``ganz``
        galten alle Seiten dahinter als nicht gewollt und wurden geloescht –
        beim naechsten Takt wieder importiert, im Wechsel.
        Massgeblich ist ``_links.next``; ohne ``_links`` (aeltere Server,
        Attrappen) das ``limit``, das die ANTWORT nennt."""
        links = d.get("_links")
        if isinstance(links, dict):
            # auch bei LEERER Seite: ein ganz weggefiltertes Fenster mitten in
            # der Liste ist nicht ihr Ende
            return bool(links.get("next"))
        if not results:
            return False
        try:
            wirksam = int(d.get("limit") or page)
        except (TypeError, ValueError):
            wirksam = page
        return len(results) >= wirksam

    @staticmethod
    def _naechster_start(d: dict, start: int, results: list) -> int:
        """Beginn der naechsten Seite: ``start + limit`` AUS DER ANTWORT.

        Weder ``+= page`` (ein gekapptes limit uebersprang Eintraege) noch
        ``+= len(results)`` (filtert Confluence nach dem Limit Rechte heraus,
        kommen 47 von 50 – der naechste Abruf laese drei doppelt)."""
        try:
            return int(d["start"]) + int(d["limit"])
        except (KeyError, TypeError, ValueError):
            return start + len(results)

    def link_for(self, data: dict, item: dict) -> str:
        link_base = (data.get("_links", {}) or {}).get("base", self.base)
        webui = (item.get("_links", {}) or {}).get("webui", "")
        return (link_base + webui) if webui else ""

    def search(self, query: str = "", space: str | None = None,
               label: str | None = None, limit: int = 25) -> dict:
        """Volltext-/CQL-Suche. Baut aus Filtern eine CQL-Query."""
        clauses = ["type=page"]
        if query:
            clauses.append('text ~ "%s"' % query.replace('"', "'"))
        if space:
            clauses.append('space = "%s"' % space.replace('"', "'"))
        if label:
            clauses.append('label = "%s"' % label.replace('"', "'"))
        cql = " and ".join(clauses) + " order by lastmodified desc"
        return self._request("GET", "/rest/api/content/search",
                             params={"cql": cql, "limit": limit})

    def search_spaces(self, query: str = "", spaces: list | None = None,
                      exclude: bool = False, limit: int = 25) -> dict:
        """Volltextsuche mit Space-Whitelist (``exclude=False``) bzw.
        -Blacklist (``exclude=True``). Ohne ``spaces`` wie ``search()``."""
        clauses = ["type=page"]
        if query:
            clauses.append('text ~ "%s"' % query.replace('"', "'"))
        keys = [s.strip() for s in (spaces or []) if s and s.strip()]
        if keys:
            keylist = ", ".join('"%s"' % k.replace('"', "'") for k in keys)
            clauses.append('space %s (%s)' % ("not in" if exclude else "in", keylist))
        cql = " and ".join(clauses) + " order by lastmodified desc"
        return self._request("GET", "/rest/api/content/search",
                             params={"cql": cql, "limit": limit})

    def search_advanced(self, terms: list | None = None, spaces: list | None = None,
                        exclude: bool = False, limit: int = 25) -> dict:
        """Volltextsuche mit mehreren OR-verknuepften Begriffen + optionalem
        Space-Filter (Whitelist/Blacklist). Sucht NICHT die ganze Phrase."""
        clauses = ["type=page"]
        tt = [t for t in (terms or []) if t and t.strip()]
        if tt:
            ors = " OR ".join('text ~ "%s"' % t.replace('"', "'") for t in tt)
            clauses.append("(%s)" % ors)
        keys = [s.strip() for s in (spaces or []) if s and s.strip()]
        if keys:
            keylist = ", ".join('"%s"' % k.replace('"', "'") for k in keys)
            clauses.append('space %s (%s)' % ("not in" if exclude else "in", keylist))
        cql = " and ".join(clauses) + " order by lastmodified desc"
        return self._request("GET", "/rest/api/content/search",
                             params={"cql": cql, "limit": limit})

    def get_page(self, page_id: str | None = None, title: str | None = None,
                 space: str | None = None) -> dict:
        if page_id:
            return self._request(
                "GET", "/rest/api/content/%s" % page_id,
                params={"expand": "body.storage,version,space"})
        if title:
            params = {"title": title, "expand": "body.storage,version,space", "limit": 1}
            if space:
                params["spaceKey"] = space
            d = self._request("GET", "/rest/api/content", params=params)
            res = d.get("results", [])
            if not res:
                raise ConfluenceError(404, "Keine Seite mit Titel '%s' gefunden." % title)
            return res[0]
        raise ConfluenceError(0, "page_id oder title erforderlich.")

    def space_homepage(self, space: str) -> str:
        """Kennung der Startseite eines Bereichs ("" wenn keine hinterlegt ist)."""
        d = self._request("GET", "/rest/api/space/%s" % quote(space, safe=""),
                          params={"expand": "homepage"})
        return str(((d.get("homepage") or {}).get("id")) or "")

    def get_child_pages(self, page_id: str, limit: int = 100) -> list:
        """Direkte Unterseiten einer Seite (id + title, ohne Inhalt)."""
        d = self._request("GET", "/rest/api/content/%s/child/page" % page_id,
                          params={"limit": limit})
        return [{"id": str(r.get("id")), "title": r.get("title", "")}
                for r in (d.get("results") or [])]

    def get_descendants(self, page_id: str, max_pages: int = 40) -> list:
        """Alle Unterseiten rekursiv (Breitensuche), gedeckelt auf ``max_pages``.

        Der Deckel ist Absicht: ein Confluence-Baum kann hunderte Seiten haben,
        und jede kostet einen HTTP-Aufruf. Wer mehr braucht, gibt mehrere
        Start-Seiten an. Fehler an einem Ast brechen den Lauf NICHT ab – eine
        unlesbare Unterseite darf nicht die ganze Quelle unbrauchbar machen.
        """
        out: list = []
        queue = [str(page_id)]
        seen = {str(page_id)}
        while queue and len(out) < max_pages:
            cur = queue.pop(0)
            try:
                kinder = self.get_child_pages(cur)
            except ConfluenceError:
                continue
            for k in kinder:
                if k["id"] in seen:
                    continue
                seen.add(k["id"])
                out.append(k)
                queue.append(k["id"])
                if len(out) >= max_pages:
                    break
        return out

    def space_permissions(self, space: str) -> list[str] | None:
        """Eigene Rechte dieses Tokens im Bereich, z.B. ``['view', 'modify']``.

        ``modify`` heisst: darf Seiten anlegen. Die REST-API von Server/DC
        verraet die eigenen Bereichsrechte nicht (``expand=permissions`` nur
        fuer Bereichs-Admins); ``getPermissions`` ueber JSON-RPC ist ein reiner
        Lesezugriff und liefert sie (auf ECHT gemessen 2026-09-29).
        ``None`` = nicht ermittelbar (RPC abgeschaltet, Netzfehler) – das ist
        "unbekannt", NICHT "keine Rechte"; der Aufrufer entscheidet.

        Ein LESEZUGRIFF, obwohl er als POST geht (JSON-RPC kennt nichts anderes);
        deshalb nicht ueber ``_request``. Gebraucht nur vom Destillat.
        """
        try:
            r = requests.post(
                self.base + "/rpc/json-rpc/confluenceservice-v2/getPermissions",
                json=[str(space)], headers=self._headers({"Content-Type": "application/json"}),
                timeout=20)
            d = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return None
        if not isinstance(d, list) or not all(isinstance(x, str) for x in d):
            return None
        return d

    def create_page(self, space: str, title: str, body: str,
                    parent_id: str | None = None) -> dict:
        """Neue Seite anlegen – NUR fuer das Destillat in /wissen (die einzige
        Ausnahme vom Nur-Lesen, siehe Modulkopf). Kein KI-Werkzeug ruft das."""
        payload = {
            "type": "page",
            "title": title,
            "space": {"key": space},
            "body": {"storage": {"value": body or "", "representation": "storage"}},
        }
        if parent_id:
            payload["ancestors"] = [{"id": str(parent_id)}]
        return self._request("POST", "/rest/api/content", json=payload,
                             ausnahme="destillat")

    def upload_attachment_bytes(self, page_id: str, filename: str,
                                daten: bytes, mime: str = "") -> dict:
        """Anhang aus dem SPEICHER hochladen (ohne Umweg ueber eine Datei).

        NUR fuer das Wissens-Destillat (Teil der einzigen Ausnahme vom
        Nur-Lesen, siehe Modulkopf): dessen Bilder gehoeren an die gerade
        angelegte Seite. Sie liegen als ``data:``-URI in der Anfrage und werden
        bewusst nirgends auf Platte gelegt (Modul-Kopf von ``wissen_destillat``)
        – eine Temp-Datei nur fuer den Upload waere genau der Rueckstand, den
        man sich dort gespart hat.
        """
        files = {"file": (filename, daten, mime or "application/octet-stream")}
        return self._request(
            "POST", "/rest/api/content/%s/child/attachment" % page_id,
            headers={"X-Atlassian-Token": "no-check"}, files=files,
            ausnahme="destillat")

    def list_attachments(self, page_id: str) -> list[dict]:
        d = self._request("GET", "/rest/api/content/%s/child/attachment" % page_id,
                         params={"limit": 50})
        return d.get("results", [])

    def attachment_size(self, att: dict) -> int | None:
        """Gemeldete Groesse eines Anhangs aus den Metadaten (oder None)."""
        for src in (att.get("extensions") or {}, att.get("metadata") or {}):
            v = src.get("fileSize")
            if v is not None:
                try:
                    return int(v)
                except (TypeError, ValueError):
                    pass
        return None

    def download_attachment(self, page_id: str, filename: str,
                            dest_dir: str = "/tmp") -> tuple[str, int]:
        """Laedt EINEN Anhang authentifiziert herunter. Gibt (Zielpfad, Bytes) zurueck.

        **Warum ueberhaupt eine eigene Methode:** Der Link aus ``list_attachments``
        (``/download/attachments/…``) ist eine **Web-UI-Route**, keine REST-Route. Ein
        ``curl`` darauf laeuft ohne Anmeldung in ``302 -> /login.action`` und schreibt
        wegen fehlendem ``-f`` eine **0 Byte grosse** Datei, ohne zu meckern – genau so
        entstanden am 2026-07-30 sechs leere CSV-Dateien.

        **Und warum sie trotzdem scheitern kann:** Auf diesem Confluence (Server/DC)
        greift vor der Web-Route ein **Zwei-Faktor-Filter**. Der PAT wird akzeptiert,
        die Antwort ist aber ``302`` auf
        ``/plugins/servlet/twofactor/validate_otp`` – folgt man dem, kommt eine
        HTML-Seite mit **HTTP 200** zurueck. Wer die einfach speichert, hat eine
        53 KB grosse HTML-Datei mit der Endung ``.csv`` und merkt es nicht. Eine
        REST-Route fuer die Bytes gibt es auf Server/DC nicht (geprueft:
        ``/rest/api/content/<id>/download``, ``/rest/api/attachment/<id>/download``,
        ``/rest/api/content/<id>/data`` -> alle 404; Basic-Auth mit PAT -> 401).
        Deshalb wird hier NICHT umgeleitet und jede HTML-Antwort als Fehlschlag
        gewertet, mit Klartext-Hinweis, was der Administrator freischalten muss.
        """
        import os
        import re as _re

        atts = self.list_attachments(page_id)
        want = (filename or "").strip()
        match = None
        for a in atts:
            if (a.get("title") or "") == want:
                match = a
                break
        if match is None:                     # Gross-/Kleinschreibung tolerieren
            for a in atts:
                if (a.get("title") or "").lower() == want.lower():
                    match = a
                    break
        if match is None:
            # status=0, damit die eigene Meldung erhalten bleibt: _fmt_err ersetzt
            # 404 durch einen generischen Text und die Namensliste waere weg.
            raise ConfluenceError(0, "Anhang '%s' nicht an Seite %s gefunden. Vorhanden: %s"
                                  % (want, page_id,
                                     ", ".join((a.get("title") or "?") for a in atts) or "keine"))
        dl = (match.get("_links", {}) or {}).get("download", "")
        if not dl:
            raise ConfluenceError(0, "Anhang '%s' hat keinen Download-Link." % want)

        # KEIN allow_redirects: die Umleitung fuehrt auf die Anmelde-/2FA-Seite, und
        # deren HTML kaeme mit HTTP 200 zurueck (siehe Docstring).
        r = requests.get(self.base + dl, headers=self._headers({"Accept": "*/*"}),
                         timeout=60, stream=True, allow_redirects=False)
        if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("Location", "")
            if "twofactor" in loc or "validate_otp" in loc:
                raise ConfluenceError(0,
                    "Download von '%s' durch die Zwei-Faktor-Pruefung blockiert: der "
                    "Anhang-Link ist eine Web-UI-Route, und der Zugriffstoken darf sie "
                    "nicht passieren (Umleitung auf validate_otp). Abhilfe nur "
                    "serverseitig: den Pfad /download/attachments/* im 2FA-Plugin "
                    "ausnehmen ODER ein Dienstkonto ohne 2FA verwenden. Ein curl/wget "
                    "auf den Link scheitert genauso (leere oder HTML-Datei)." % want)
            raise ConfluenceError(0, "Download von '%s' wurde umgeleitet (HTTP %s -> %s) – "
                                     "nicht angemeldet." % (want, r.status_code, loc[:120]))
        if r.status_code >= 400:
            raise ConfluenceError(r.status_code, "Download fehlgeschlagen (HTTP %s)" % r.status_code)

        ctype = (r.headers.get("Content-Type") or "").lower()
        head = b""
        chunks = []
        total = 0
        for chunk in r.iter_content(chunk_size=65536):
            if not chunk:
                continue
            if not head:
                head = chunk[:200]
            chunks.append(chunk)
            total += len(chunk)

        # Erst pruefen, DANN schreiben – eine falsche Datei soll nie entstehen.
        low = head.lstrip()[:80].lower()
        if "text/html" in ctype or low.startswith(b"<!doctype") or low.startswith(b"<html"):
            raise ConfluenceError(0,
                "Download von '%s' lieferte eine HTML-Seite statt der Datei "
                "(Content-Type %s, %d Byte) – das ist die Anmelde-/2FA-Seite, nicht der "
                "Anhang. Es wurde NICHTS gespeichert." % (want, ctype or "unbekannt", total))
        if total == 0:
            raise ConfluenceError(0, "Anhang '%s' kam leer an (0 Byte, Content-Type %s)."
                                  % (want, ctype or "unbekannt"))
        # Gegen die gemeldete Groesse pruefen: faellt auf, wenn eine Fehlerseite
        # gespeichert wuerde, die nicht als HTML erkennbar ist.
        # Toleranz ist PROZENTUAL (5 %, mindestens 4 Byte) und bewusst nicht absolut:
        # eine feste Untergrenze von 64 Byte liess bei einer 12-Byte-Datei jede
        # Abweichung durch – gerade kleine Dateien braeuchten die Pruefung am meisten.
        # Kein Byte-genauer Vergleich, damit eine geringfuegig abweichende
        # Server-Angabe nicht jeden Download blockiert.
        expect = self.attachment_size(match)
        if expect and abs(total - expect) > max(4, expect * 0.05):
            raise ConfluenceError(0,
                "Anhang '%s' kam in falscher Groesse an (%d Byte, erwartet %d) – "
                "es wurde NICHTS gespeichert." % (want, total, expect))

        # Dateiname aus dem Titel bilden, NICHT aus der URL: der Download-Pfad traegt
        # Query-Parameter (version/modificationDate), die sonst im Namen landen.
        safe = _re.sub(r'[^A-Za-z0-9._-]', "_", os.path.basename(want)).lstrip(".") or "anhang"
        # Zielverzeichnis: bei aktiver Lauf-Isolation das Verzeichnis DIESES
        # Laufs. Der Anhang wird hier vom BACKEND geschrieben, gelesen aber oft
        # per Shell im Lauf – landete er im echten /tmp, waere er dort nicht
        # vorhanden (im Lauf ist /tmp das Lauf-Verzeichnis). Gemeldet wird
        # weiterhin der Modell-Pfad /tmp/<name>, der in beiden Welten stimmt.
        if not dest_dir:
            try:
                from backend import lauf_tmp as _lt
                dest_dir = str(_lt.temp_verzeichnis())
            except Exception:  # noqa: BLE001
                dest_dir = "/tmp"
        os.makedirs(dest_dir, exist_ok=True)
        # Ohne einem Verweis zu folgen: den Namen bestimmt der Anhang, den Ordner
        # beschreibt auch die Shell des Benutzers. Ein dort vorbereiteter Verweis
        # gleichen Namens liesse den Dienst sonst eine beliebige eigene Datei mit
        # dem Inhalt des Anhangs ueberschreiben.
        from backend import pfad_sicher
        target = os.path.join(dest_dir, safe)
        pfad_sicher.schreiben(os.path.join(os.path.realpath(dest_dir), safe), b"".join(chunks))
        return target, total
