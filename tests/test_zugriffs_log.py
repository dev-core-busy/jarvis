#!/usr/bin/env python3
"""Waechter: Zugriffsprotokoll und Benutzerverlauf (backend/zugriffs_log.py).

Anlass (Betreiber 2026-12-06): "Ich kann nicht sehen, was ein Benutzer gemacht
hat, wenn er eingeloggt war." Gemessen an der WIRKUNG, alles im Sandkasten:

  [1] Middleware mit echter ASGI-Aufrufform: Benutzer/Sitzung, die ein INNERER
      Lauf in einer KOPIE des Kontexts vermerkt (wie hinter BaseHTTPMiddleware),
      landen in der Zeile; ohne Anmeldung keine Zeile; /static/ nie; Status,
      Groesse, Routenmuster, Beschreibung; Ausnahme -> Zeile mit 500 und die
      Ausnahme laeuft weiter; der erste Vermerk gilt.
  [2] Geheimnisse: Adress- und Pfadparameter mit Geheimnis-Namen werden ***,
      der Rohwert steht nirgends in der Datei; Werte gekappt.
  [3] Wiederholungen: lesend + erfolgreich innerhalb des Fensters gezaehlt, die
      naechste Zeile traegt ``wiederholt``; Aenderungen und Fehlschlaege nie.
  [4] syslog-Kopie nur fuer Aenderungen.
  [5] verlauf(): Zusammenfuehrung, Filter, Doppel aus dem Sicherheitsprotokoll,
      Sitzungen (Anzahl samt Wiederholungen, Abmeldung, Adressen).
  [6] Aufbewahrung: alte Zeilen weg, Zeilen ohne Zeitstempel bleiben, 0600.
  [7] Verdrahtung in main.py / log_retention.py am Syntaxbaum.

``backend.config`` nur als Stub. Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import json
import os
import stat
import sys
import tempfile
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(get_setting=lambda k, d=None: d, SECRET_KEY="k" * 64)
sys.modules["backend.config"] = _cfg

TMP = Path(tempfile.mkdtemp(prefix="zugriffs_log_"))
from backend import zugriffs_log as ZL  # noqa: E402
from backend import sicherheits_log as SL  # noqa: E402
from backend import audit_log as AL  # noqa: E402

ZL.DATEI = TMP / "zugriff.jsonl"
SL.DATEI = TMP / "sicherheit.jsonl"
AL.AUDIT_FILE = TMP / "audit.jsonl"
for _p in (ZL.DATEI, SL.DATEI, AL.AUDIT_FILE):
    if TMP not in Path(_p).parents:
        abbruch(f"{_p} liegt nicht im Sandkasten")


class _Syslog:
    zeilen: list = []

    def info(self, text):
        self.zeilen.append(text)


ZL._syslog = _Syslog()


def zeilen() -> list[dict]:
    if not ZL.DATEI.exists():
        return []
    return [json.loads(z) for z in ZL.DATEI.read_text().splitlines() if z.strip()]


def leeren():
    if ZL.DATEI.exists():
        ZL.DATEI.unlink()
    ZL._wiederholt.clear()
    _Syslog.zeilen.clear()


def endpunkt_dok():
    """Dokument abrufen. Zweiter Satz, der nicht in die Zeile gehoert."""


ZL.aufloeser_setzen(lambda scope: ("/api/dok/{token}", endpunkt_dok,
                                    {"token": "PFADGEHEIM123"}) if scope["path"].startswith("/api/dok/")
                    else ("/api/x", None, {}))


def scope(pfad="/api/x", methode="GET", query=b"", ua=b"Probe/1.0"):
    return {"type": "http", "method": methode, "path": pfad, "query_string": query,
            "client": ("203.0.113.7", 5555), "headers": [(b"user-agent", ua)]}


def app_mit(benutzer="max", status=200, body=b"hallo", werfen=False, zweiter=None):
    async def app(sc, receive, send):
        async def innen():
            # Kopie des Kontexts wie hinter BaseHTTPMiddleware: eine neu
            # gesetzte ContextVar kaeme draussen nicht an, der Halter schon.
            if benutzer:
                ZL.vermerken(benutzer, 1_700_000_000, "a1b2c3d4e5f6" + "0" * 20)
            if zweiter:
                ZL.vermerken(zweiter, 1, "ffffffffffff")
        await asyncio.create_task(innen())
        if werfen:
            raise RuntimeError("Probe")
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": body})
    return app


def fahre(app, sc):
    async def rec():
        return {"type": "http.request", "body": b""}

    async def snd(_m):
        return None
    asyncio.run(ZL.ZugriffsMiddleware(app)(sc, rec, snd))


# ── 1. Middleware ───────────────────────────────────────────────────────────
print("[1] Middleware")
leeren()
fahre(app_mit(), scope(pfad="/api/dok/PFADGEHEIM123", query=b"q=wissen&token=QUERYGEHEIM456"))
z = zeilen()
if len(z) != 1:
    abbruch(f"Positivkontrolle: eine Zeile erwartet, {len(z)} geschrieben")
e = z[0]
pruefe(e.get("benutzer") == "max" and e.get("sitzung") == "a1b2c3d4e5f6",
       "Benutzer und Sitzung aus dem inneren Lauf (Kontext-Kopie) in der Zeile")
pruefe(e.get("angemeldet") == 1_700_000_000, "Anmeldezeit der Sitzung in der Zeile")
pruefe(e.get("status") == 200 and e.get("bytes") == 5 and e.get("methode") == "GET",
       "Status, Antwortgroesse, Methode")
pruefe(e.get("route") == "/api/dok/{token}" and e.get("aktion") == "Dokument abrufen",
       "Routenmuster und erster Satz der Endpunkt-Beschreibung")
pruefe(e.get("ip") == "203.0.113.7" and e.get("programm") == "Probe/1.0" and e.get("herkunft"),
       "Adresse, Programm und Herkunft")
pruefe((e.get("query") or {}).get("q") == "wissen", "harmloser Adressparameter mit Wert")

leeren()
fahre(app_mit(benutzer=""), scope())
pruefe(zeilen() == [], "ohne Anmeldung keine Zeile")
fahre(app_mit(), scope(pfad="/static/js/app.js"))
pruefe(zeilen() == [], "/static/ nie protokolliert, auch angemeldet")
fahre(app_mit(), scope(pfad="/api/verify-token", methode="POST"))
pruefe(zeilen() == [], "Token-Pruefung beim Seitenladen nicht protokolliert")

leeren()
try:
    fahre(app_mit(werfen=True), scope(methode="POST"))
    geworfen = False
except RuntimeError:
    geworfen = True
z = zeilen()
pruefe(geworfen and len(z) == 1 and z[0].get("status") == 500,
       "Ausnahme im Endpunkt: Zeile mit 500, Ausnahme laeuft weiter")

leeren()
fahre(app_mit(zweiter="mallory"), scope())
z = zeilen()
pruefe(len(z) == 1 and z[0].get("benutzer") == "max" and z[0].get("sitzung") == "a1b2c3d4e5f6",
       "der erste Vermerk gilt (ein zweites Token in derselben Anfrage ueberschreibt nicht)")

# ── 1b. Sensibler Lauf und Pfadlaenge (Mythos P20) ─────────────────────────
print("[1b] sensibler Lauf, Pfadlaenge")
from backend import sensibel as SENS  # noqa: E402


def app_sensibel(art):
    """Endpunkt, der einen sensiblen Lauf oeffnet und wieder schliesst – bevor
    die Middleware die Zeile schreibt (wie die Track-/Chat-Endpunkte)."""
    async def app(sc, receive, send):
        async def innen():
            ZL.vermerken("max", 1, "a1b2c3d4e5f6")
            if art == "anfrage":
                async with SENS.anfrage(True):
                    pass
            elif art == "scope":
                with SENS.scope(True):
                    pass
        await asyncio.create_task(innen())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"x"})
    return app


for art in ("anfrage", "scope"):
    leeren()
    fahre(app_sensibel(art), scope(pfad="/api/x/INHALTPFAD77", methode="POST",
                                    query=b"q=VERTRAULICH789"))
    roh = ZL.DATEI.read_text() if ZL.DATEI.exists() else ""
    z = zeilen()
    if len(z) != 1:
        abbruch(f"Positivkontrolle sensibel/{art}: eine Zeile erwartet, {len(z)}")
    pruefe(z[0].get("sensibel") is True, f"{art}: Zeile traegt das Merkmal sensibel")
    pruefe("VERTRAULICH789" not in roh and (z[0].get("query") or {}).get("q") == "…",
           f"{art}: Wert des Adressparameters steht nicht in der Datei")
    pruefe("INHALTPFAD77" not in roh and z[0].get("pfad") == "/api/x",
           f"{art}: statt des Pfads steht das Routenmuster")

# Gegenkontrolle: dieselbe Anfrage ohne sensiblen Lauf zeigt den Wert
leeren()
fahre(app_sensibel("keiner"), scope(pfad="/api/x/INHALTPFAD77", methode="POST",
                                     query=b"q=VERTRAULICH789"))
roh = ZL.DATEI.read_text() if ZL.DATEI.exists() else ""
pruefe("VERTRAULICH789" in roh and "INHALTPFAD77" in roh and "sensibel" not in roh,
       "Gegenkontrolle: ohne sensiblen Lauf stehen Wert und Pfad da")

# Pfadlaenge: 60 KB Pfad -> gekappt
leeren()
fahre(app_mit(), scope(pfad="/api/x/" + "A" * 60_000))
z = zeilen()
pruefe(len(z) == 1 and len(z[0].get("pfad", "")) <= ZL.PFAD_MAX + 1
       and z[0].get("pfad", "").startswith("/api/x/AAA"),
       f"Pfad auf {ZL.PFAD_MAX} Zeichen gekappt (60 KB angefragt)")
pruefe(ZL.DATEI.stat().st_size < 4000 if ZL.DATEI.exists() else False,
       "Zeile bleibt klein")

# ── 2. Geheimnisse ──────────────────────────────────────────────────────────
print("[2] Geheimnisse")
leeren()
fahre(app_mit(), scope(pfad="/api/dok/PFADGEHEIM123", query=b"token=QUERYGEHEIM456&api_key=K3Y&lang=de"))
roh = ZL.DATEI.read_text()
e = zeilen()[0]
pruefe("QUERYGEHEIM456" not in roh and (e.get("query") or {}).get("token") == "***",
       "Adressparameter token: Wert geschwaerzt, Name bleibt")
pruefe("K3Y" not in roh and (e.get("query") or {}).get("api_key") == "***", "api_key geschwaerzt")
pruefe("PFADGEHEIM123" not in roh and (e.get("params") or {}).get("token") == "***"
       and "***" in e.get("pfad", ""), "Pfadparameter token: Wert weder in params noch im Pfad")
leeren()
fahre(app_mit(), scope(query=("q=" + "x" * 500).encode()))
pruefe(len((zeilen()[0].get("query") or {}).get("q", "")) <= ZL.WERT_MAX + 1, "Werte gekappt")

# ── 3. Wiederholungen ───────────────────────────────────────────────────────
print("[3] Wiederholungen")
leeren()
t0 = 2_000_000_000.0
halter = {"benutzer": "max", "sitzung": "s1"}
erste = ZL.erfassen(scope(pfad="/api/status"), halter, 200, 1, t0, t0)
n_unterdrueckt = 0
for i in range(1, 6):
    if ZL.erfassen(scope(pfad="/api/status"), halter, 200, 1, t0 + i * 10, t0 + i * 10) is None:
        n_unterdrueckt += 1
pruefe(erste is not None and n_unterdrueckt == 5 and len(zeilen()) == 1,
       "lesender Abruf im Fenster: einmal geschrieben, fuenfmal gezaehlt")
spaeter = ZL.erfassen(scope(pfad="/api/status"), halter, 200, 1, t0 + ZL.WIEDERHOLUNG_S + 1,
                      t0 + ZL.WIEDERHOLUNG_S + 1)
pruefe(spaeter is not None and spaeter.get("wiederholt") == 5,
       "naechste Zeile nach dem Fenster traegt wiederholt=5")
anderer = ZL.erfassen(scope(pfad="/api/status", query=b"x=1"), halter, 200, 1, t0 + 20, t0 + 20)
pruefe(anderer is not None, "andere Parameter = eigener Abruf, nicht zusammengefasst")
fremde = ZL.erfassen(scope(pfad="/api/status"), {"benutzer": "max", "sitzung": "s2"}, 200, 1, t0 + 30, t0 + 30)
pruefe(fremde is not None, "andere Sitzung = eigener Abruf")
post = [ZL.erfassen(scope(pfad="/api/status", methode="POST"), halter, 200, 1, t0 + i, t0 + i)
        for i in range(3)]
pruefe(all(p is not None for p in post), "Aenderungen werden nie zusammengefasst")
fehl = [ZL.erfassen(scope(pfad="/api/geheim"), halter, 403, 1, t0 + i, t0 + i) for i in range(3)]
pruefe(all(f is not None for f in fehl), "Fehlschlaege (403) werden nie zusammengefasst")

# Offene Zaehler am Sitzungsende (live auf DEV gemessen: gingen verloren)
leeren()
ZL.aufloeser_setzen(lambda sc: (sc["path"], None, {}))
h2 = {"benutzer": "max", "sitzung": "s9"}
ZL.erfassen(scope(pfad="/api/me"), h2, 200, 1, t0, t0)
for i in range(1, 4):
    ZL.erfassen(scope(pfad="/api/me"), h2, 200, 1, t0 + i, t0 + i)
ZL.erfassen(scope(pfad="/api/me"), {"benutzer": "max", "sitzung": "s8"}, 200, 1, t0, t0)
ZL.erfassen(scope(pfad="/api/me"), {"benutzer": "max", "sitzung": "s8"}, 200, 1, t0 + 1, t0 + 1)
vo = ZL.verlauf(sitzung="s9", von=t0 - 10, bis=t0 + 100)
go = next((x for x in vo["sitzungen"] if x["sitzung"] == "s9"), {})
eo = next((x for x in vo["eintraege"] if x["pfad"] == "/api/me"), {})
pruefe(go.get("anzahl") == 4 and (eo.get("details") or {}).get("offen") == 3,
       "verlauf zaehlt noch offene Wiederholungen aus dem Speicher dazu")
ZL.erfassen(scope(pfad="/api/logout", methode="POST"), h2, 200, 1, t0 + 5, t0 + 5)
z = zeilen()
nt = [x for x in z if x.get("nachtrag")]
pruefe(len(nt) == 1 and nt[0].get("sitzung") == "s9" and nt[0].get("wiederholt") == 3
       and nt[0].get("pfad") == "/api/me",
       "Abmeldung schreibt den offenen Zaehler DIESER Sitzung als Nachtrag")
pruefe([x.get("pfad") for x in z][-2:] == ["/api/me", "/api/logout"], "Nachtrag steht vor der Abmeldung")
vo = ZL.verlauf(sitzung="s9", von=t0 - 10, bis=t0 + 100)
go = next((x for x in vo["sitzungen"] if x["sitzung"] == "s9"), {})
pruefe(go.get("anzahl") == 5 and not any((x.get("details") or {}).get("offen") for x in vo["eintraege"]),
       "nach dem Nachtrag: Anzahl stimmt (4 Abrufe + Abmeldung), nichts doppelt")
pruefe(ZL.nachtragen() == 1 and zeilen()[-1].get("sitzung") == "s8",
       "Stopp des Dienstes: alle uebrigen offenen Zaehler nachgetragen")
pruefe(ZL.offen() == {}, "danach nichts mehr offen")
ZL.aufloeser_setzen(lambda scope: ("/api/dok/{token}", endpunkt_dok,
                                    {"token": "PFADGEHEIM123"}) if scope["path"].startswith("/api/dok/")
                    else ("/api/x", None, {}))

# ── 4. syslog ───────────────────────────────────────────────────────────────
print("[4] syslog")
leeren()
ZL.erfassen(scope(methode="GET", pfad="/api/a"), halter, 200, 1, t0, t0)
pruefe(_Syslog.zeilen == [], "lesender Zugriff geht nicht nach syslog")
ZL.erfassen(scope(methode="DELETE", pfad="/api/b"), halter, 200, 1, t0, t0)
pruefe(len(_Syslog.zeilen) == 1 and '"DELETE"' in _Syslog.zeilen[0], "Aenderung geht nach syslog")

# ── 5. verlauf ──────────────────────────────────────────────────────────────
print("[5] verlauf")
leeren()
for p in (SL.DATEI, AL.AUDIT_FILE):
    if p.exists():
        p.unlink()
jetzt = time.time()


def zug(ts, benutzer, sitzung, methode, pfad, route, status=200, **mehr):
    ZL.schreiben(dict({"ts": int(ts), "benutzer": benutzer, "sitzung": sitzung, "ip": "203.0.113.9",
                       "methode": methode, "pfad": pfad, "route": route, "status": status,
                       "angemeldet": int(jetzt - 3600)}, **mehr))


# In Zeitfolge geschrieben wie vom Erzeuger (die Datei waechst mit der Zeit;
# das Lesen von hinten bricht an der ersten zu alten Zeile ab).
zug(jetzt - 90000, "max", "cccc55556666", "GET", "/api/alt", "/api/alt")
zug(jetzt - 3000, "max", "aaaa11112222", "GET", "/api/wissen/dok/7", "/api/wissen/dok/{id}",
    aktion="Dokument anzeigen", params={"id": "7"}, wiederholt=3)
zug(jetzt - 2000, "max", "aaaa11112222", "DELETE", "/api/wissen/dok/7", "/api/wissen/dok/{id}",
    aktion="Dokument loeschen", admin=True)
zug(jetzt - 1000, "max", "aaaa11112222", "POST", "/api/logout", "/api/logout")
zug(jetzt - 500, "erika", "bbbb33334444", "GET", "/api/chat/1", "/api/chat/{id}")
# Sicherheitsprotokoll: dieselbe Admin-Aenderung (Doppel) + eine Anmeldung
for art, ts, det in (("anmeldung", jetzt - 3500, {}),
                     ("admin_aenderung", jetzt - 1999, {"methode": "DELETE", "pfad": "/api/wissen/dok/7"})):
    with SL.DATEI.open("a") as f:
        f.write(json.dumps({"ts": int(ts), "art": art, "benutzer": "max", "ip": "203.0.113.9",
                            "ergebnis": "ok", "details": det}) + "\n")
with AL.AUDIT_FILE.open("a") as f:
    f.write(json.dumps({"ts": int(jetzt - 2500), "user": "firma\\max", "tool": "[task]",
                        "args": {"task": "Fasse Dokument 7 zusammen", "client_ip": "203.0.113.9"}}) + "\n")
    f.write(json.dumps({"ts": int(jetzt - 2400), "user": "max", "tool": "knowledge_search",
                        "args": {"query": "dok 7"}, "duration_ms": 5}) + "\n")

v = ZL.verlauf(benutzer="max", von=jetzt - 86400, bis=jetzt)
quellen = sorted({x["quelle"] for x in v["eintraege"]})
if not v["eintraege"]:
    abbruch("Positivkontrolle verlauf: keine Eintraege")
pruefe(quellen == ["chat", "sicherheit", "zugriff"], f"drei Quellen zusammengefuehrt: {quellen}")
pruefe(all("max" in x["benutzer"] for x in v["eintraege"]), "Filter Benutzer (auch mit Domaenen-Praefix)")
pruefe(any(x["quelle"] == "chat" and x["benutzer"] == "firma\\max" for x in v["eintraege"]),
       "Chat-Auftrag mit Domaenen-Praefix gefunden")
vd = ZL.verlauf(benutzer="firma\\max", von=jetzt - 86400, bis=jetzt)
pruefe(any(x["quelle"] == "zugriff" and x["benutzer"] == "max" for x in vd["eintraege"]),
       "Filter aus der Anzeige kopiert (firma\\max) findet die Eintraege von max")
pruefe(not any(x["aktion"] == "admin_aenderung" for x in v["eintraege"])
       and any(x["aktion"] == "anmeldung" for x in v["eintraege"]),
       "Admin-Aenderung, die eine Zugriffszeile schon zeigt, entfaellt; Anmeldung bleibt")
pruefe(not any(x.get("pfad") == "/api/alt" for x in v["eintraege"]), "Zeitraum: aelteres faellt heraus")
tss = [x["ts"] for x in v["eintraege"]]
pruefe(tss == sorted(tss, reverse=True), "juengste zuerst")
s = {g["sitzung"]: g for g in v["sitzungen"]}
g = s.get("aaaa11112222") or {}
pruefe(g.get("anzahl") == 3 + 3 and g.get("aenderungen") == 2, "Sitzung: Aufrufe samt Wiederholungen, Aenderungen")
pruefe(g.get("abgemeldet") == int(jetzt - 1000) and g.get("angemeldet") == int(jetzt - 3600)
       and g.get("ips") == ["203.0.113.9"], "Sitzung: Anmeldung, Abmeldung, Adressen")
v2 = ZL.verlauf(benutzer="max", von=jetzt - 86400, bis=jetzt, nur_aenderungen=True)
pruefe(v2["eintraege"] and not any(x["quelle"] == "zugriff" and x["methode"] == "GET" for x in v2["eintraege"]),
       "nur Aenderungen: lesende Zugriffe fallen weg")
v3 = ZL.verlauf(sitzung="bbbb", von=jetzt - 86400, bis=jetzt)
pruefe(v3["eintraege"] and all(x["benutzer"] == "erika" for x in v3["eintraege"]), "Filter Sitzung (Praefix)")
v4 = ZL.verlauf(von=jetzt - 86400, bis=jetzt, suche="Fasse Dokument")
pruefe(len(v4["eintraege"]) == 1 and v4["eintraege"][0]["quelle"] == "chat", "Suche ueber den Inhalt der Eintraege")
v5 = ZL.verlauf(von=jetzt - 86400, bis=jetzt, limit=2)
pruefe(len(v5["eintraege"]) == 2 and v5["gesamt"] > 2, "Deckel nach dem Filtern, gesamt zaehlt alle")

# ── 6. Aufbewahrung ─────────────────────────────────────────────────────────
print("[6] Aufbewahrung")
leeren()
ZL.schreiben({"ts": 100, "benutzer": "a", "methode": "GET", "pfad": "/x"})
ZL.schreiben({"ts": int(jetzt), "benutzer": "b", "methode": "GET", "pfad": "/y"})
with ZL.DATEI.open("a") as f:
    f.write(json.dumps({"benutzer": "ohne_ts"}) + "\n")
weg = ZL.prune_older_than(jetzt - 10)
rest = zeilen()
pruefe(weg == 1 and [r.get("benutzer") for r in rest] == ["b", "ohne_ts"],
       "alte Zeile weg, neue und solche ohne Zeitstempel bleiben")
pruefe(stat.S_IMODE(os.stat(ZL.DATEI).st_mode) == 0o600, "Datei 0600")

# ── 6b. Vorschlaege fuer die Dienst-Netze (seit 2026-12-10) ─────────────────
# Je IPv4-Netz /24 zusammengefasst (die Weboberflaeche benutzen alle – Einzel-
# adressen waeren als Freigabe nutzlos), meiste Konten zuerst, kein IPv6.
print("[6b] web_anmeldungen")
leeren()
ZL._web_anm_cache.clear()
jetzt = time.time()
# Reihenfolge wie im echten Protokoll: aelteste zuerst (der Leser liest von hinten
# und hoert an der ersten zu alten Zeile auf)
zeilen = [
    {"ts": int(jetzt - 9 * 86400), "benutzer": "gina", "sitzung": "s7", "ip": "192.0.2.77"},  # zu alt
    {"ts": int(jetzt - 200), "benutzer": "anna", "sitzung": "s1", "ip": "198.51.100.7"},
    {"ts": int(jetzt - 190), "benutzer": "anna", "sitzung": "s1", "ip": "198.51.100.7"},
    {"ts": int(jetzt - 180), "benutzer": "DOM\\Bert", "sitzung": "s2", "ip": "198.51.100.7"},
    {"ts": int(jetzt - 170), "benutzer": "carl", "sitzung": "s3", "ip": "198.51.100.9"},
]
zeilen += [{"ts": int(jetzt - 160 + i), "benutzer": f"k{i}", "sitzung": f"k{i}", "ip": f"10.0.0.{i + 1}"}
           for i in range(6)]
zeilen += [
    {"ts": int(jetzt - 60), "benutzer": "otto", "sitzung": "s10", "ip": "192.0.2.10"},
    {"ts": int(jetzt - 50), "benutzer": "dora", "sitzung": "s4", "ip": "::ffff:203.0.113.5"},
    {"ts": int(jetzt - 45), "benutzer": "ida", "sitzung": "s9", "ip": "2001:db8::5"},          # IPv6
    {"ts": int(jetzt - 40), "benutzer": "", "sitzung": "", "ip": "192.0.2.66"},             # ohne Anmeldung
    {"ts": int(jetzt - 30), "benutzer": "dora", "sitzung": "s4", "ip": "127.0.0.1"},        # Loopback
    {"ts": int(jetzt - 20), "benutzer": "erik", "sitzung": "s5", "ip": "::1"},              # Loopback v6
    {"ts": int(jetzt - 10), "benutzer": "fred", "sitzung": "s6", "ip": "kein-ip"},          # unlesbar
]
for z in zeilen:
    ZL.schreiben(dict(z, methode="GET", pfad="/api/x", status=200))
wa = ZL.web_anmeldungen()
netze = [x.get("netz") for x in wa]
pruefe(len(wa) >= 1, "Positivkontrolle: aus dem Protokoll gelesen")
pruefe(netze == ["10.0.0.0/24", "198.51.100.0/24", "203.0.113.0/24", "192.0.2.0/24"],
       f"je /24 zusammengefasst, meiste Konten zuerst, bei Gleichstand neueste; ohne Loopback/Unlesbares/Altes/IPv6: {netze}")
pruefe(not any(":" in str(n) for n in netze), "kein IPv6-Netz unter den Vorschlaegen")
e1 = next((x for x in wa if x.get("netz") == "198.51.100.0/24"), {})
pruefe(e1.get("adressen") == 2 and e1.get("anzahl") == 3 and e1.get("konten_zahl") == 3
       and e1.get("konten") == ["anna", "bert", "carl"],
       f"je Netz Adressen, SITZUNGEN (nicht Anfragen) und Konten normiert: {e1}")
pruefe(e1.get("zuletzt") == int(jetzt - 170), "zuletzt = juengste Anfrage im Netz (Sekunden)")
e0 = next((x for x in wa if x.get("netz") == "10.0.0.0/24"), {})
pruefe(e0.get("konten_zahl") == 6 and len(e0.get("konten") or []) == 5,
       f"Konten hoechstens fuenf genannt, gezaehlt werden alle: {e0}")
pruefe("203.0.113.0/24" in netze, "IPv4-gemappt wird als IPv4-Netz vorgeschlagen")
# Zwischenspeicher: binnen der Frist kein neues Lesen, danach schon
ZL.schreiben({"ts": int(time.time()), "benutzer": "hans", "sitzung": "s8", "ip": "198.18.0.88",
              "methode": "GET", "pfad": "/api/x", "status": 200})
pruefe("198.18.0.0/24" not in [x.get("netz") for x in ZL.web_anmeldungen()], "binnen einer Minute aus dem Zwischenspeicher")
for k in list(ZL._web_anm_cache):
    ZL._web_anm_cache[k] = (ZL._web_anm_cache[k][0] - ZL._WEB_ANM_FRIST_S - 1, ZL._web_anm_cache[k][1])
pruefe("198.18.0.0/24" in [x.get("netz") for x in ZL.web_anmeldungen()], "nach Ablauf der Frist neu gelesen")
w1 = ZL.web_anmeldungen()
w1[0]["netz"] = "verbogen"
pruefe(ZL.web_anmeldungen()[0].get("netz") != "verbogen", "Aufrufer bekommt eine Kopie, der Zwischenspeicher bleibt heil")
pruefe(len(ZL.web_anmeldungen(hoechstens=1)) == 1, "hoechstens wird eingehalten")
ZL._web_anm_cache.clear()

# ── 7. Verdrahtung ──────────────────────────────────────────────────────────
print("[7] Verdrahtung")
SRC = (REPO / "backend" / "main.py").read_text(encoding="utf-8")
BAUM = ast.parse(SRC)
FN = {n.name: n for n in BAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def aufrufe(knoten, attr):
    return [x for x in ast.walk(knoten) if isinstance(x, ast.Call)
            and isinstance(x.func, ast.Attribute) and x.func.attr == attr]


def in_eigenem_try(fn, attr):
    """Steht jeder Aufruf in einem try, dessen Rumpf ihn enthaelt und dessen
    except ihn schluckt – und nicht nur im breiten try der Funktion?"""
    for t in ast.walk(fn):
        if isinstance(t, ast.Try) and any(aufrufe(b, attr) for b in t.body) \
                and len(t.body) <= 3:
            return True
    return False


for name in ("verify_token", "_query_benutzer", "require_auth_or_agent"):
    pruefe(name in FN and aufrufe(FN[name], "vermerken"), f"{name} vermerkt Benutzer/Sitzung")
pruefe("verify_token" in FN and in_eigenem_try(FN["verify_token"], "vermerken"),
       "verify_token: Vermerk in eigenem try (ein Fehler darf kein 'Token ungueltig' werden)")
pruefe("_sicherheits_protokoll_mw" in FN and aufrufe(FN["_sicherheits_protokoll_mw"], "uebernehmen"),
       "Sicherheits-Middleware uebergibt Admin-Kennzeichen und Vorgaenge")

# Reihenfolge: die Zugriffs-Middleware liegt direkt innerhalb der Pfad-Schicht
# und AUSSEN um jede Schicht, die ein Token prueft.
regs = []
for n in ast.walk(BAUM):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "add_middleware" \
            and n.args:
        regs.append((n.lineno, ast.unparse(n.args[0])))
for n in BAUM.body:
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            "app.middleware" in ast.unparse(d) for d in n.decorator_list):
        regs.append((n.lineno, n.name))
regs.sort()
namen = [r[1] for r in regs]
iz = namen.index("_zugriffs_log.ZugriffsMiddleware") if "_zugriffs_log.ZugriffsMiddleware" in namen else -1
ip = namen.index("_AnfragePfadMiddleware") if "_AnfragePfadMiddleware" in namen else -1
pruefe(iz >= 0 and ip == iz + 1, "registriert unmittelbar vor der Pfad-Schicht (also direkt innerhalb)")
innen = set(namen[:iz]) if iz >= 0 else set()
pruefe({"_sitzung_cookie.SitzungCookieMiddleware", "_zugang_regel.ZugangsMiddleware",
        "_sicherheits_protokoll_mw"} <= innen, "Cookie-, Zugangs- und Sicherheitsschicht liegen weiter innen")
pruefe(any(ast.unparse(d) == "app.on_event('shutdown')" for d in FN.get("shutdown_zugriffs_log", ast.Pass()).__dict__.get("decorator_list", []))
       and aufrufe(FN["shutdown_zugriffs_log"], "nachtragen"),
       "Stopp-Hook traegt offene Wiederholungen nach")
ep = FN.get("protokoll_benutzerverlauf")
pruefe(ep is not None and "require_local_auth" in ast.unparse(ep.args)
       and any("'/api/logs/benutzerverlauf'" in ast.unparse(d) for d in ep.decorator_list),
       "Endpunkt /api/logs/benutzerverlauf nur fuer Administratoren")

st_fn = FN.get("broker_ssh_status")
pruefe(st_fn is not None and any(isinstance(x, ast.Call) and ast.unparse(x.func) == "asyncio.to_thread"
                                 and x.args and ast.unparse(x.args[0]) == "zugriffs_log.web_anmeldungen"
                                 for x in ast.walk(st_fn))
       and any(isinstance(x, ast.Assign) and any(ast.unparse(t) == "res['web_anmeldungen']" for t in x.targets)
               for x in ast.walk(st_fn)),
       "SSH-Status liefert web_anmeldungen (im Thread gelesen, nicht im Event-Loop)")

LR = ast.parse((REPO / "backend" / "log_retention.py").read_text(encoding="utf-8"))
run_all = next((n for n in LR.body if isinstance(n, ast.FunctionDef) and n.name == "run_all"), None)
pruefe(run_all is not None and any(isinstance(x, ast.Tuple) and len(x.elts) == 2
                                   and ast.unparse(x.elts[1]) == "_prune_zugriff"
                                   for x in ast.walk(run_all)),
       "Aufbewahrung: run_all bereinigt das Zugriffsprotokoll")

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
