#!/usr/bin/env python3
"""Waechter Befund N3 (Mythos 5.2, 2026-11-30): kein Rumpf vor der Anmeldung.

FastAPI liest den Rumpf einer Route mit Body-Parametern (UploadFile, Form,
JSON-Modell) VOR den Dependencies ein – ein Upload ohne Konto lief bis zu
seiner vollen Groesse in den Temp-Ordner, erst dann kam das 401. Die
ZugangsMiddleware ruft fuer solche Routen die Wurzel-Pruefungen vorab auf.

  [A] WIRKUNG an einer echten FastAPI-App, direkt ueber ASGI: ohne Nachweis
      401/403 OHNE ein gelesenes Byte (bei angekuendigten 300 MB), mit Nachweis
      kommt der Rumpf vollstaendig an; die Wurzel ist die innerste require_*
      (Bereichs-Pruefung laeuft danach in der Route); anderer Nachweis
      (Schluessel) gilt; Routen OHNE Rumpf-Parameter werden nicht vorab
      geprueft; JSON-Modell zaehlt als Rumpf.
  [B] ``_zugang_vorab`` und ``_note_activity`` aus main.py AUSGEFUEHRT: jede
      Wurzel laeuft, ihr Fehler kommt durch, ContextVars bleiben in der Kopie,
      die Anwesenheit zaehlt in der Vorabpruefung nicht.
  [C] REGEL ueber main.py: Middleware bekommt ``vorab=_zugang_vorab``; jede
      Wurzel-``require_*`` (ohne Depends-Parameter) nimmt genau ``request`` –
      sonst scheiterte ihr Vorab-Aufruf an JEDER Anfrage.
  [D] WIRKUNG der Rumpf-Grenzen (Teil 2, ``backend/rumpf_grenze.py``) nach
      bestandener Anmeldung: angekuendigt zu gross -> 413 ohne Lesen; ohne
      Ankuendigung Abbruch knapp hinter der Grenze, die Antwort der Anwendung
      wird verworfen; zu wenig Platz (auch durch fremde laufende Uploads)
      -> 507; Platz faellt waehrend des Empfangs -> 507; Buch danach leer;
      ohne Anmeldung bleibt es 401.
  [E] Tabelle ``_RUMPF_GRENZEN`` in main.py: jede Route mit File(...) steht
      darin (keine Leichen); jede feste Grenze ist ausgefuehrt mindestens die
      Zahl, die der Endpunkt selbst prueft (Werte aus den Modulen gelesen);
      ``_rumpf_grenze`` faellt bei einem Fehler auf "nur Platz" zurueck.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

try:
    import fastapi  # noqa: F401
    import multipart  # noqa: F401  (python-multipart, sonst kein UploadFile)
except ImportError:
    venv_py = ROOT / "venv" / "bin" / "python"
    if venv_py.exists() and Path(sys.executable).resolve() != venv_py.resolve():
        os.execv(str(venv_py), [str(venv_py), __file__] + sys.argv[1:])
    print("ABBRUCH: fastapi/python-multipart fehlt (venv/bin/python tests/test_zugang_rumpf_vorab.py)")
    sys.exit(2)

OK = FAIL = 0


def check(name, bed, info=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (("  [" + str(info)[:400] + "]") if info else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


from backend import zugang_regel as zr  # noqa: E402
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile  # noqa: E402
from pydantic import BaseModel  # noqa: E402

# ═════════════════════════════════════════════════════════════════════════════
print("\n[A] Wirkung an einer echten FastAPI-App")

VORAB_AUFRUFE: list = []


async def require_probe(request: Request) -> str:
    t = request.headers.get("Authorization", "").replace("Bearer ", "")
    if t not in ("gut", "gesperrt", "ohne_bereich"):
        raise HTTPException(401, "Nicht authentifiziert")
    if t == "gesperrt":
        raise HTTPException(403, "ACCOUNT_BLOCKED")
    return t


async def require_probe_bereich(request: Request, u: str = Depends(require_probe)) -> str:
    if u == "ohne_bereich":
        raise HTTPException(403, "kein Bereich")
    return u


async def require_probe_schluessel(request: Request) -> str:
    if request.headers.get("X-Key") != "k":
        raise HTTPException(401, "Schluessel fehlt")
    return "api"


async def vorab(request, wurzeln):
    VORAB_AUFRUFE.append(tuple(w.__name__ for w in wurzeln))
    for w in wurzeln:
        await w(request)


app = FastAPI()
app.add_middleware(zr.ZugangsMiddleware,
                   anmelde_funktionen=lambda: {require_probe, require_probe_bereich,
                                               require_probe_schluessel},
                   pruefen=require_probe, vorab=vorab)


@app.post("/hoch")
async def _hoch(datei: UploadFile = File(...), u: str = Depends(require_probe)):
    return {"n": len(await datei.read())}


@app.post("/hoch_bereich")
async def _hoch_bereich(datei: UploadFile = File(...), u: str = Depends(require_probe_bereich)):
    return {"n": len(await datei.read())}


@app.post("/hoch_schluessel")
async def _hoch_schl(datei: UploadFile = File(...), u: str = Depends(require_probe_schluessel)):
    return {"n": len(await datei.read())}


class Modell(BaseModel):
    x: str


@app.post("/json")
async def _json(m: Modell, u: str = Depends(require_probe)):
    return {"x": m.x}


@app.post("/roh")
async def _roh(request: Request, u: str = Depends(require_probe)):
    return {"n": len(await request.body())}


GRENZE = "----n3grenze"


def multipart_teile(nutz: int, stueck: int = 1024 * 1024):
    """Ein gueltiger Multipart-Rumpf mit ``nutz`` Byte Dateiinhalt, in Stuecken."""
    kopf = ("--%s\r\nContent-Disposition: form-data; name=\"datei\"; filename=\"a.bin\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n" % GRENZE).encode()
    fuss = ("\r\n--%s--\r\n" % GRENZE).encode()
    teile = [kopf]
    rest = nutz
    while rest > 0:
        n = min(stueck, rest)
        teile.append(b"x" * n)
        rest -= n
    teile.append(fuss)
    return teile, sum(len(t) for t in teile)


async def asgi_post(pfad, teile, laenge, kopf_extra=(), ctype=None, ziel=None, ohne_laenge=False):
    """POST direkt ueber ASGI; zaehlt, wie viele Byte die Anwendung abholt."""
    gelesen = {"n": 0, "aufrufe": 0}
    it = iter(teile)
    antwort = {"status": None, "body": b"", "kopf": []}

    async def receive():
        gelesen["aufrufe"] += 1
        try:
            t = next(it)
        except StopIteration:
            return {"type": "http.disconnect"}
        gelesen["n"] += len(t)
        # more_body bis zum letzten Teil – Peek ueber die Restlaenge
        return {"type": "http.request", "body": t,
                "more_body": gelesen["n"] < laenge}

    async def send(m):
        if m["type"] == "http.response.start":
            antwort["status"] = m["status"]
            antwort["kopf"] = m.get("headers") or []
        elif m["type"] == "http.response.body":
            antwort["body"] += m.get("body", b"")

    ziel = ziel or app
    kopf = [(b"host", b"probe"),
            (b"content-type", (ctype or "multipart/form-data; boundary=%s" % GRENZE).encode())]
    if not ohne_laenge:
        kopf.append((b"content-length", str(laenge).encode()))
    kopf += [(k.lower().encode(), v.encode()) for k, v in kopf_extra]
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": "POST", "scheme": "http", "path": pfad, "raw_path": pfad.encode(),
             "root_path": "", "query_string": b"", "headers": kopf,
             "client": ("127.0.0.1", 1), "server": ("probe", 80), "app": ziel}
    await ziel(scope, receive, send)
    return antwort, gelesen


def lauf(*a, **kw):
    return asyncio.run(asgi_post(*a, **kw))


GROSS = 300 * 1024 * 1024
teile_gross, laenge_gross = multipart_teile(GROSS)

# Positivkontrolle: OHNE Vorabpruefung liest die Anwendung den Rumpf wirklich
# vor dem 401 – sonst waeren die Null-Byte-Pruefungen trivial wahr.
_vorab_alt = None
for m in app.user_middleware:
    if m.cls is zr.ZugangsMiddleware:
        _vorab_alt = m.kwargs.get("vorab")
        m.kwargs["vorab"] = None
app.middleware_stack = None
klein_teile, klein_laenge = multipart_teile(8 * 1024 * 1024)
a0, g0 = lauf("/hoch", klein_teile, klein_laenge)
if _vorab_alt is None:
    abbruch("ZugangsMiddleware in der Probe-App nicht gefunden")
if not (a0["status"] == 401 and g0["n"] == klein_laenge):
    abbruch("Positivkontrolle: ohne Vorabpruefung liest FastAPI den Rumpf NICHT vor dem 401 "
            "(Status %s, %d von %d Byte) – Messaufbau traegt nicht" % (a0["status"], g0["n"], klein_laenge))
check("Positivkontrolle: ohne Vorabpruefung liest FastAPI %d Byte VOR dem 401" % g0["n"], True)
for m in app.user_middleware:
    if m.cls is zr.ZugangsMiddleware:
        m.kwargs["vorab"] = _vorab_alt
app.middleware_stack = None

a, g = lauf("/hoch", teile_gross, laenge_gross)
check("ohne Nachweis, 300 MB angekuendigt: 401", a["status"] == 401, a["status"])
check("... und KEIN Byte gelesen", g["n"] == 0, g)
check("... Antwort traegt connection: close", (b"connection", b"close") in a["kopf"], a["kopf"])
check("... detail der Dependency kommt durch", b"Nicht authentifiziert" in a["body"], a["body"])

a, g = lauf("/hoch", teile_gross, laenge_gross, kopf_extra=[("Authorization", "Bearer gesperrt")])
check("gesperrtes Konto: 403 ohne gelesenes Byte", a["status"] == 403 and g["n"] == 0, (a, g))

t, n = multipart_teile(3 * 1024 * 1024)
a, g = lauf("/hoch", t, n, kopf_extra=[("Authorization", "Bearer gut")])
check("mit Nachweis: 200 und die Datei kommt vollstaendig an",
      a["status"] == 200 and b'"n":3145728' in a["body"], (a["status"], a["body"][:200]))

VORAB_AUFRUFE.clear()
a, g = lauf("/hoch_bereich", teile_gross, laenge_gross)
check("Bereichs-Route ohne Nachweis: 401 ohne gelesenes Byte", a["status"] == 401 and g["n"] == 0, (a, g))
check("... vorab geprueft wird die WURZEL (require_probe), nicht die Bereichs-Pruefung",
      VORAB_AUFRUFE == [("require_probe",)], VORAB_AUFRUFE)
t, n = multipart_teile(1024)
a, g = lauf("/hoch_bereich", t, n, kopf_extra=[("Authorization", "Bearer ohne_bereich")])
check("Bereichs-Route, Konto ohne Bereich: 403 der Route (Bereich prueft weiter die Route)",
      a["status"] == 403 and b"kein Bereich" in a["body"], (a["status"], a["body"]))

a, g = lauf("/hoch_schluessel", teile_gross, laenge_gross)
check("Schluessel-Route ohne Schluessel: 401 ohne gelesenes Byte", a["status"] == 401 and g["n"] == 0, (a, g))
t, n = multipart_teile(1024)
a, g = lauf("/hoch_schluessel", t, n, kopf_extra=[("X-Key", "k")])
check("Schluessel-Route mit Schluessel (keine Sitzung): 200", a["status"] == 200, (a["status"], a["body"]))

body = b'{"x": "' + b"y" * (5 * 1024 * 1024) + b'"}'
a, g = lauf("/json", [body], len(body), ctype="application/json")
check("JSON-Modell ohne Nachweis: 401 ohne gelesenes Byte", a["status"] == 401 and g["n"] == 0, (a["status"], g))
body = b'{"x": "z"}'
a, g = lauf("/json", [body], len(body), kopf_extra=[("Authorization", "Bearer gut")],
            ctype="application/json")
check("JSON-Modell mit Nachweis: 200", a["status"] == 200 and b'"z"' in a["body"], (a["status"], a["body"]))

VORAB_AUFRUFE.clear()
body = b"abc"
a, g = lauf("/roh", [body], len(body), ctype="application/octet-stream")
check("Route OHNE Rumpf-Parameter: keine Vorabpruefung (Dependency laeuft ohnehin zuerst)",
      VORAB_AUFRUFE == [] and a["status"] == 401, (VORAB_AUFRUFE, a["status"]))

# Wurzel-Bestimmung einzeln
routen = {r.path: r for r in app.router.routes}
F = {require_probe, require_probe_bereich, require_probe_schluessel}
check("anmelde_wurzeln: Bereich -> nur require_probe",
      zr.anmelde_wurzeln(routen["/hoch_bereich"], F) == (require_probe,),
      zr.anmelde_wurzeln(routen["/hoch_bereich"], F))
check("liest_rumpf_vor_dependencies: /hoch ja, /roh nein",
      zr.liest_rumpf_vor_dependencies(routen["/hoch"])
      and not zr.liest_rumpf_vor_dependencies(routen["/roh"]))

# ═════════════════════════════════════════════════════════════════════════════
print("\n[B] _zugang_vorab und _note_activity aus main.py ausgefuehrt")
MAIN = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
BAUM = ast.parse(MAIN)
FUNK = {n.name: n for n in BAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
for name in ("_zugang_vorab", "_note_activity"):
    if name not in FUNK:
        abbruch("%s fehlt in main.py" % name)

import contextvars  # noqa: E402

ns = {"asyncio": asyncio, "_contextvars": contextvars,
      "_vorab_lauf": contextvars.ContextVar("vorab_lauf", default=False)}
exec(compile(ast.Module(body=[FUNK["_zugang_vorab"]], type_ignores=[]), "main.py", "exec"), ns)
KONTEXT = contextvars.ContextVar("kontext", default=None)
GESEHEN = []


async def w_gut(request):
    GESEHEN.append(("gut", ns["_vorab_lauf"].get()))
    KONTEXT.set("aus der Vorabpruefung")
    return "u"


async def w_schlecht(request):
    GESEHEN.append(("schlecht", ns["_vorab_lauf"].get()))
    raise HTTPException(403, "nein")


async def _b():
    await ns["_zugang_vorab"](object(), (w_gut,))
    nach = (KONTEXT.get(), ns["_vorab_lauf"].get())
    fehler = None
    try:
        await ns["_zugang_vorab"](object(), (w_gut, w_schlecht))
    except HTTPException as e:
        fehler = e
    return nach, fehler


nach, fehler = asyncio.run(_b())
check("Positivkontrolle: die Wurzel lief", ("gut", True) in GESEHEN, GESEHEN)
check("in der Wurzel ist _vorab_lauf gesetzt", all(v for _, v in GESEHEN), GESEHEN)
check("danach: ContextVar der Wurzel NICHT in der Anfrage, _vorab_lauf wieder aus",
      nach == (None, False), nach)
check("jede Wurzel laeuft, der Fehler der zweiten kommt als HTTPException durch",
      fehler is not None and fehler.status_code == 403 and ("schlecht", True) in GESEHEN, fehler)

ZAEHLER = []


class _US:
    def note_action(self, *a, **kw):
        ZAEHLER.append("action")

    def touch(self, *a, **kw):
        ZAEHLER.append("touch")


class _Rq:
    method = "POST"
    client = None


ns2 = {"Request": object, "_vorab_lauf": contextvars.ContextVar("vorab_lauf2", default=False),
       "_routing_pfad": lambda r: "/api/x", "_ACTION_IGNORE": ("/api/ignoriert",),
       "_user_sessions": _US(), "_action_label": lambda p, m: "x", "_display_name": lambda u: u}
exec(compile(ast.Module(body=[FUNK["_note_activity"]], type_ignores=[]), "main.py", "exec"), ns2)
ns2["_note_activity"]("u", _Rq())
check("Positivkontrolle: _note_activity zaehlt eine Handlung", ZAEHLER == ["action"], ZAEHLER)
ZAEHLER.clear()
ns2["_vorab_lauf"].set(True)
ns2["_note_activity"]("u", _Rq())
check("in der Vorabpruefung zaehlt _note_activity NICHT (keine doppelte Handlung)", ZAEHLER == [], ZAEHLER)

# ═════════════════════════════════════════════════════════════════════════════
print("\n[C] Regel ueber main.py")
verdrahtet = False
for n in ast.walk(BAUM):
    if (isinstance(n, ast.Call) and ast.unparse(n.func) == "app.add_middleware" and n.args
            and ast.unparse(n.args[0]) == "_zugang_regel.ZugangsMiddleware"):
        kw = {k.arg: ast.unparse(k.value) for k in n.keywords}
        verdrahtet = kw.get("vorab") == "_zugang_vorab"
check("ZugangsMiddleware bekommt vorab=_zugang_vorab", verdrahtet)


def _hat_depends(f):
    for d in list(f.args.defaults) + [x for x in f.args.kw_defaults if x is not None]:
        if isinstance(d, ast.Call) and ast.unparse(d.func) == "Depends":
            return True
    return False


wurzeln = [f for n, f in FUNK.items() if n.startswith("require_") and not _hat_depends(f)]
if len(wurzeln) < 5:
    abbruch("nur %d Wurzel-require_* gefunden" % len(wurzeln))
check("Positivkontrolle: require_auth ist eine Wurzel", "require_auth" in {f.name for f in wurzeln})
for f in wurzeln:
    params = [a.arg for a in f.args.posonlyargs + f.args.args + f.args.kwonlyargs]
    check("%s nimmt genau (request)" % f.name, params == ["request"], params)

# ═════════════════════════════════════════════════════════════════════════════
print("\n[D] Wirkung der Rumpf-Grenzen nach der Anmeldung")
from backend import rumpf_grenze as rg  # noqa: E402

MB = 1024 * 1024
FREI = {"n": 100 * 1024 * MB}
rg.BUCH = rg.PlatzBuch(ort=lambda: "/probe", frei=lambda pfad: FREI["n"], reserve=2 * 1024 * MB)

app2 = FastAPI()
GRENZEN_PROBE = {"/klein": 4 * MB, "/platz": None}
app2.add_middleware(zr.ZugangsMiddleware,
                    anmelde_funktionen=lambda: {require_probe},
                    pruefen=require_probe, vorab=vorab,
                    rumpf_grenze=lambda route: GRENZEN_PROBE.get(route.path))


@app2.post("/klein")
async def _klein(datei: UploadFile = File(...), u: str = Depends(require_probe)):
    return {"n": len(await datei.read())}


@app2.post("/platz")
async def _platz(datei: UploadFile = File(...), u: str = Depends(require_probe)):
    return {"n": len(await datei.read())}


GUT = [("Authorization", "Bearer gut")]
t, n = multipart_teile(1 * MB)
a, g = lauf("/klein", t, n, kopf_extra=GUT, ziel=app2)
check("Positivkontrolle: unter der Grenze 200, Datei vollstaendig",
      a["status"] == 200 and b'"n":1048576' in a["body"], (a["status"], a["body"][:120]))
if a["status"] != 200:
    abbruch("Grenzen-Probe-App antwortet nicht – Messaufbau traegt nicht")

t, n = multipart_teile(50 * MB)
a, g = lauf("/klein", t, n, kopf_extra=GUT, ziel=app2)
check("angekuendigt ueber der Grenze: 413", a["status"] == 413, a["status"])
check("... ohne ein gelesenes Byte", g["n"] == 0, g)
check("... Text nennt die Grenze in MB", "höchstens 4 MB".encode() in a["body"], a["body"])

a, g = lauf("/klein", t, n, kopf_extra=GUT, ziel=app2, ohne_laenge=True)
check("OHNE Ankuendigung ueber der Grenze: 413", a["status"] == 413, (a["status"], a["body"][:120]))
check("... Abbruch knapp hinter der Grenze (%.1f MB gelesen)" % (g["n"] / MB),
      4 * MB < g["n"] <= 4 * MB + 2 * MB, g)
check("... die Antwort der Anwendung wurde verworfen (nur EIN Antwortkopf, unserer)",
      b"zu gro" in a["body"] and a["body"].count(b"{") == 1, a["body"][:200])

t, n = multipart_teile(4 * MB)
a, g = lauf("/klein", t, n, kopf_extra=[("Authorization", "Bearer nix")], ziel=app2)
check("ohne Anmeldung bleibt es 401 (Anmeldung vor Groesse)", a["status"] == 401 and g["n"] == 0, (a, g))

# Plattenplatz
FREI["n"] = 2 * 1024 * MB + 10 * MB          # 10 MB ueber der Reserve
t, n = multipart_teile(20 * MB)
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("Platz: 20 MB angekuendigt, 10 MB ueber Reserve frei -> 507 ohne Lesen",
      a["status"] == 507 and g["n"] == 0, (a["status"], g))
t, n = multipart_teile(5 * MB)
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("Platz: 5 MB passen -> 200", a["status"] == 200, (a["status"], a["body"][:120]))

fremd = rg.BUCH.anmelden(8 * MB)              # ein anderer Upload hat 8 MB angekuendigt
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("Platz: dieselben 5 MB, aber ein laufender Upload hat 8 MB angekuendigt -> 507",
      a["status"] == 507 and g["n"] == 0, (a["status"], g))
rg.BUCH.abmelden(fremd)

FREI["n"] = 100 * 1024 * MB
stand = {"n": 0}


def frei_sinkt(pfad):
    # faellt unter die Reserve, sobald 16 MB empfangen sind
    return 100 * 1024 * MB if stand["n"] < 16 * MB else 1 * MB


rg.BUCH._frei = frei_sinkt
t, n = multipart_teile(64 * MB)
_alt_empf = rg.BUCH.empfangen


def _empf(k, b):
    stand["n"] += b
    _alt_empf(k, b)


rg.BUCH.empfangen = _empf
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2, ohne_laenge=True)
check("Platz faellt waehrend des Empfangs (ohne Ankuendigung) -> 507", a["status"] == 507, (a["status"], a["body"][:160]))
check("... Abbruch frueh (%.0f MB von 64 MB gelesen)" % (g["n"] / MB), g["n"] < 32 * MB, g)
# P19 (Befund Mythos 5.2, 2026-12-07): angekuendigt ist nicht gesendet
stand["n"] = 0
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("Platz faellt waehrend des Empfangs (MIT Ankuendigung) -> 507", a["status"] == 507, (a["status"], a["body"][:160]))
check("... Abbruch frueh (%.0f MB von 64 MB gelesen)" % (g["n"] / MB), g["n"] < 32 * MB, g)


def frei_knapp(pfad):
    # nach 16 MB: noch 10 MB ueber der Reserve – genug fuer "nichts mehr", zu wenig fuer den REST
    return 100 * 1024 * MB if stand["n"] < 16 * MB else 2 * 1024 * MB + 10 * MB


rg.BUCH._frei = frei_knapp
stand["n"] = 0
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("Platz reicht nicht mehr fuer den angekuendigten REST -> 507", a["status"] == 507, (a["status"], a["body"][:160]))
rg.BUCH.empfangen = _alt_empf
rg.BUCH._frei = lambda pfad: FREI["n"]
FREI["n"] = 50 * 1024 * MB                  # ohne P19: 50 - 2 - 48 GB = 0 -> jeder Upload 507
stau = rg.BUCH.anmelden(48 * 1024 * MB)       # 48 GB angekuendigt, nichts gesendet
t, n = multipart_teile(5 * MB)
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("P19: fremde Ankuendigung OHNE Daten blockiert keinen anderen Upload (5 MB -> 200)",
      a["status"] == 200, (a["status"], a["body"][:120]))
check("P19: sie belegt nur den Vorschuss", rg.BUCH._fremd_offen(-1) == rg.VORSCHUSS, rg.BUCH._fremd_offen(-1))
rg.BUCH.empfangen(stau, 20 * 1024 * MB)       # sobald Daten fliessen, waechst die Belegung
check("P19: gesendet 20 GB -> belegt 20 GB + Vorschuss",
      rg.BUCH._fremd_offen(-1) == 20 * 1024 * MB + rg.VORSCHUSS, rg.BUCH._fremd_offen(-1))
FREI["n"] = 22 * 1024 * MB
a, g = lauf("/platz", t, n, kopf_extra=GUT, ziel=app2)
check("P19: ein Upload, der Daten schickt, haelt seinen Platz weiter frei -> 507",
      a["status"] == 507 and g["n"] == 0, (a["status"], g))
rg.BUCH.abmelden(stau)
FREI["n"] = 100 * 1024 * MB
check("Buch nach allen Laeufen leer (keine haengende Ankuendigung)", rg.BUCH._offen == {}, rg.BUCH._offen)

# ═════════════════════════════════════════════════════════════════════════════
print("\n[E] Tabelle _RUMPF_GRENZEN in main.py")


def _mit_file(f):
    for d in list(f.args.defaults) + [x for x in f.args.kw_defaults if x is not None]:
        if isinstance(d, ast.Call) and ast.unparse(d.func) == "File":
            return True
    return False


upload_routen = {n for n, f in FUNK.items() if _mit_file(f)
                 and any(isinstance(d, ast.Call) and ast.unparse(d.func).startswith("app.")
                         for d in f.decorator_list)}
if len(upload_routen) < 10:
    abbruch("nur %d Upload-Routen mit File(...) gefunden" % len(upload_routen))
tab = next((n for n in BAUM.body if isinstance(n, ast.AnnAssign)
            and ast.unparse(n.target) == "_RUMPF_GRENZEN"), None)
if tab is None or not isinstance(tab.value, ast.Dict):
    abbruch("_RUMPF_GRENZEN fehlt in main.py")
schluessel = {k.value for k in tab.value.keys if isinstance(k, ast.Constant)}
check("Positivkontrolle: %d Upload-Routen, %d Eintraege" % (len(upload_routen), len(schluessel)),
      len(schluessel) >= 10)
check("jede Route mit File(...) steht in _RUMPF_GRENZEN", not (upload_routen - schluessel),
      sorted(upload_routen - schluessel))
check("kein Eintrag ohne Route", not (schluessel - upload_routen), sorted(schluessel - upload_routen))


def _modul_konst(modul, name):
    """Konstante eines backend-Moduls aus dessen Syntaxbaum (ohne Import)."""
    b = ast.parse((ROOT / "backend" / (modul + ".py")).read_text(encoding="utf-8"))
    for n in b.body:
        if isinstance(n, ast.Assign) and any(ast.unparse(t) == name for t in n.targets):
            return eval(compile(ast.Expression(n.value), modul, "eval"), {})
    raise KeyError("%s.%s" % (modul, name))


def _main_konst(name):
    for n in BAUM.body:
        if isinstance(n, ast.Assign) and any(ast.unparse(t) == name for t in n.targets):
            return eval(compile(ast.Expression(n.value), "main", "eval"), {})
    raise KeyError(name)


class _StStub:
    MAX_REFERENZEN = _modul_konst("short_tracks", "MAX_REFERENZEN")

    @staticmethod
    def ref_max_bytes():
        return 7 * MB

    @staticmethod
    def max_dateien_je_drop():
        return 3

    @staticmethod
    def max_datei_bytes():
        return 11 * MB


nsg = {"_rumpf_grenze_mod": rg, "_st_mod": lambda: _StStub,
       "_konst": _modul_konst,
       "_PPTX_TPL_MAX_BYTES": _main_konst("_PPTX_TPL_MAX_BYTES"),
       "_DOCX_TPL_MAX_BYTES": _main_konst("_DOCX_TPL_MAX_BYTES"),
       "_EXTRAKT_MAX_BYTES": _main_konst("_EXTRAKT_MAX_BYTES")}
teile_g = [FUNK["_tracks_grenze"], FUNK["_rumpf_grenze"], tab]
exec(compile(ast.Module(body=teile_g, type_ignores=[]), "main.py", "exec"), nsg)
TAB = nsg["_RUMPF_GRENZEN"]

# Was der Endpunkt selbst als Hoechstmass prueft (Datei-Inhalt, ohne Koepfe)
ERWARTET = {
    "upload_branding_pptx_template": nsg["_PPTX_TPL_MAX_BYTES"],
    "upload_branding_docx_template": nsg["_DOCX_TPL_MAX_BYTES"],
    "upload_branding_font": _modul_konst("branding_schriften", "MAX_BYTES"),
    "tracks_ref_upload": _StStub.MAX_REFERENZEN * 7 * MB,
    "tracks_drop": 3 * 11 * MB,
    "ai_mouse_signatur_setzen": _modul_konst("ai_mouse_signatur", "MAX_PFX_BYTES"),
    "wissen_extract_upload": 50 * MB,
    "knowledge_extract_upload": 50 * MB,
    "info_files_upload": _modul_konst("info_files", "MAX_UPLOAD_BYTES"),
    "api_issues_attach": _modul_konst("issues", "MAX_ATTACHMENT_SIZE"),
}
for name, mindest in ERWARTET.items():
    f = TAB.get(name)
    wert = f() if callable(f) else None
    check("%s: Grenze %s >= Endpunkt-Grenze %d" % (name, wert, mindest),
          isinstance(wert, int) and mindest < wert <= mindest + 4 * MB, (wert, mindest))
ohne = sorted(n for n, f in TAB.items() if f is None)
check("ohne feste Grenze (nur Platz) genau die bewusst unbegrenzten Routen: %s" % ", ".join(ohne),
      set(ohne) == set(TAB) - set(ERWARTET), ohne)


class _R:
    """Route-Attrappe: ``endpoint`` ist wie bei FastAPI eine FUNKTION mit __name__.
    (Erste Fassung nahm ``type(...)`` – dessen __name__ ist der Klassenname,
    jede Pruefung auf None war damit trivial wahr.)"""
    def __init__(self, name):
        def ep():
            return None
        ep.__name__ = name
        self.endpoint = ep


check("_rumpf_grenze: Route mit fester Grenze liefert die Zahl",
      nsg["_rumpf_grenze"](_R("api_issues_attach")) == TAB["api_issues_attach"]())
check("_rumpf_grenze: unbegrenzte Route -> None", nsg["_rumpf_grenze"](_R("wissen_upload")) is None)
TAB["api_issues_attach"] = lambda: 1 // 0
try:
    _erg = nsg["_rumpf_grenze"](_R("api_issues_attach"))
except Exception as e:  # noqa: BLE001
    _erg = "WURF: %r" % e
check("_rumpf_grenze: Fehler beim Ausrechnen -> None (nur Platz)", _erg is None, _erg)
for n in ("wissen_extract_upload", "knowledge_extract_upload"):
    check("%s prueft gegen _EXTRAKT_MAX_BYTES (dieselbe Zahl wie die Tabelle)" % n,
          "_EXTRAKT_MAX_BYTES" in {x.id for x in ast.walk(FUNK[n]) if isinstance(x, ast.Name)})
verdrahtet2 = False
for n in ast.walk(BAUM):
    if (isinstance(n, ast.Call) and ast.unparse(n.func) == "app.add_middleware" and n.args
            and ast.unparse(n.args[0]) == "_zugang_regel.ZugangsMiddleware"):
        verdrahtet2 = {k.arg: ast.unparse(k.value) for k in n.keywords}.get("rumpf_grenze") == "_rumpf_grenze"
check("ZugangsMiddleware bekommt rumpf_grenze=_rumpf_grenze", verdrahtet2)

print("\nBilanz: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
