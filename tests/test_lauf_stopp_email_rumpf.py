#!/usr/bin/env python3
"""Waechter: /api/{sap,vemas,email}/stop trifft nur eigene Laeufe; Mail-Ruempfe sind gedeckelt.

Restliste der Sicherheitspruefung vom 2026-12-14:
[1] Die Stopp-Endpunkte hielten den geteilten Agenten an – und damit den Lauf
    JEDES Benutzers. Gemessen am echten ``backend/lauf_sperre.py`` und den
    echten Endpunkten, mit einem Agenten, der wie das Original global stoppt.
[2] Jeder Lauf auf einem dieser Agenten ist angemeldet und prueft den Stopp vor
    dem Start (Syntaxbaum); ein gestoppter Mail-Lauf beginnt nicht von vorn.
[3] Jede Rumpf-Lesung unter ``/api/email/`` traegt eine Grenze, und kein
    ``except Exception`` macht aus dem 413 einen "Ungueltigen Rumpf" (Regel am
    Syntaxbaum ueber alle Routen, keine Liste).
[4] Wirkung an der echten Lesefunktion: 413 ohne zu lesen, 413 beim Zaehlen,
    die groesste Anfrage des Add-ins passt.

    venv/bin/python tests/test_lauf_stopp_email_rumpf.py
Exit 0 gruen, 1 rot, 2 konnte nicht laufen.
``VSER_MAIN``/``VSER_SPERRE``/``VSER_MAIL`` = andere Fassung der Datei.
"""
import ast
import asyncio
import importlib.util
import json
import os
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get("VSER_MAIN") or ROOT / "backend" / "main.py")
SPERRE = Path(os.environ.get("VSER_SPERRE") or ROOT / "backend" / "lauf_sperre.py")
MAIL = Path(os.environ.get("VSER_MAIL") or ROOT / "backend" / "mail_runner.py")
BAUM = ast.parse(MAIN.read_text(encoding="utf-8"))
MAILBAUM = ast.parse(MAIL.read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("lauf_sperre_pruefling", SPERRE)
LS = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(LS)
_ok = _fail = 0


def check(cond, label, mehr=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  OK   {label}")
    else:
        _fail += 1
        print(f"  FAIL {label}  {mehr}")


def abbruch(text):
    print(f"ABBRUCH: {text}")
    sys.exit(2)


KNOTEN = {n.name: n for n in BAUM.body
          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def konstante(name):
    for n in BAUM.body:
        if isinstance(n, ast.Assign) and any(getattr(z, "id", "") == name for z in n.targets):
            return eval(compile(ast.Expression(n.value), "main", "eval"), {})  # noqa: S307
    abbruch(f"Konstante {name} fehlt")


MAILKNOTEN = {n.name: n for n in MAILBAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def laden(ns, *namen, knoten=None):
    """Echte Definitionen aus main.py (oder ``knoten``), ohne Routen-Dekorator, in ``ns``."""
    for name in namen:
        k = (KNOTEN if knoten is None else knoten).get(name)
        if k is None:
            abbruch(f"{name} fehlt")
        kopie = ast.parse(ast.unparse(k)).body[0]
        kopie.decorator_list = [d for d in kopie.decorator_list if "app." not in ast.unparse(d)]
        exec(compile(ast.Module(body=[kopie], type_ignores=[]), "main.py", "exec"), ns)
    return ns


class HTTPException(Exception):
    def __init__(self, status_code, detail=None):
        super().__init__(detail)
        self.status_code = status_code


# ── [1] Wirkung des Stopps ──────────────────────────────────────────────────
print("[1] Stopp trifft nur eigene Laeufe")


class Agent:
    """Wie ``JarvisAgent.stop()`` ohne Benutzer: haelt an, was gerade laeuft."""
    def __init__(self):
        self.halt = asyncio.Event()
        self.stopps = 0

    def stop(self, username=None):
        if username is not None:
            return          # headless-Laeufe stehen nicht unter dem Benutzernamen
        self.stopps += 1
        self.halt.set()


def pruefstand(bereich):
    """(ns, sperre, agent, stopp-Koroutine) mit den echten Endpunkten."""
    sperre, agent = LS.LaufSperre(asyncio.Lock()), Agent()
    ns = {"asyncio": asyncio, "Depends": lambda *_: None,
          "JSONResponse": lambda d, status_code=200: (status_code, d),
          "require_vemas_access": None, "require_sap_access": None, "require_email_access": None}
    if bereich == "email":
        mail = laden({"_laeufe": sperre, "_agent": agent}, "stop", knoten=MAILKNOTEN)
        sys.modules.setdefault("backend", types.ModuleType("backend"))
        sys.modules["backend"].mail_runner = types.SimpleNamespace(stop=mail["stop"])
    else:
        ns[f"_{bereich}_laeufe"], ns[f"_{bereich}_agent"] = sperre, agent
    laden(ns, f"{bereich}_stop")
    return sperre, agent, ns[f"{bereich}_stop"]


async def lauf(sperre, agent, wer, protokoll):
    async with sperre.lauf(wer) as l:
        if l.stopp:
            protokoll.append((wer, "nie gestartet"))
            return
        agent.halt.clear()
        try:
            await asyncio.wait_for(agent.halt.wait(), 0.15)
            protokoll.append((wer, "abgebrochen"))
        except asyncio.TimeoutError:
            protokoll.append((wer, "fertig"))


async def szene(bereich, starter, stopper, *, fremdsperre=False):
    sperre, agent, stopp = pruefstand(bereich)
    p = []
    if fremdsperre:         # Support-Lauf: haelt nur die Sperre, ohne Anmeldung
        await sperre.sperre.acquire()
    tasks = []
    for wer in starter:
        tasks.append(asyncio.create_task(lauf(sperre, agent, wer, p)))
        await asyncio.sleep(0.01)
    antwort = await stopp(user=stopper)
    if fremdsperre:
        sperre.sperre.release()
    await asyncio.gather(*tasks)
    return sperre, agent, sorted(p), antwort

for bereich in ("sap", "vemas", "email"):
    def s_(*a, **k):
        return asyncio.run(szene(bereich, *a, **k))
    sp, ag, p, r = s_(["anna"], "anna")
    check(p == [("anna", "abgebrochen")] and r[0] == 200, f"{bereich}: eigener Lauf wird abgebrochen", p)
    sp, ag, p, r = s_(["anna"], "FIRMA\\Anna")
    check(p == [("anna", "abgebrochen")], f"{bereich}: auch in anderer Schreibweise des Kontos", p)
    sp, ag, p, r = s_(["anna"], "bernd")
    check(p == [("anna", "fertig")] and ag.stopps == 0, f"{bereich}: fremder Lauf laeuft weiter", p)
    sp, ag, p, r = s_(["anna", "bernd"], "bernd")
    check(p == [("anna", "fertig"), ("bernd", "nie gestartet")],
          f"{bereich}: wartender eigener startet nicht, laufender fremder bleibt", p)
    sp, ag, p, r = s_(["anna", "bernd"], "anna")
    check(p == [("anna", "abgebrochen"), ("bernd", "fertig")],
          f"{bereich}: danach laeuft der wartende andere Benutzer normal", p)
    check(sp.laeufe == [], f"{bereich}: am Ende ist niemand mehr angemeldet", sp.laeufe)
    sp, ag, p, r = s_(["bernd"], "bernd", fremdsperre=True)
    check(ag.stopps == 0 and p == [("bernd", "nie gestartet")],
          f"{bereich}: ein nicht angemeldeter Lauf (Support) wird nicht getroffen", p)
sp, ag, p, r = asyncio.run(szene("email", [""], ""))
check(p == [("", "fertig")] and ag.stopps == 0, "leerer Benutzername stoppt nichts (Regel ohne Besitzer)", p)


async def abbruch_im_lauf():
    sperre, agent, _ = pruefstand("vemas")
    t = asyncio.create_task(lauf(sperre, agent, "anna", []))
    await asyncio.sleep(0.01)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    return sperre
sp = asyncio.run(abbruch_im_lauf())
check(sp.laeufe == [] and not sp.sperre.locked(), "Abbruch der Anfrage meldet ab und gibt die Sperre frei")

# ── [2] Die Laeufe benutzen es ──────────────────────────────────────────────
print("[2] Laeufe sind angemeldet")


def rufe(baum, name):
    return [c for c in ast.walk(baum) if isinstance(c, ast.Call)
            and (getattr(c.func, "id", "") == name or getattr(c.func, "attr", "") == name)]


def namen(baum):
    return {n.id for n in ast.walk(baum) if isinstance(n, ast.Name)}


# (Funktion, Name der LaufSperre): alle, die auf einem der drei Agenten laufen.
# _support_fach_lauf ist bewusst nicht angemeldet (kein Stopp-Knopf dort).
nutzer = [(n, f"_{b}_laeufe") for b in ("sap", "vemas") for n in KNOTEN.values()
          if rufe(n, "run_task_headless") and f"_{b}_agent" in namen(n) and n.name != "_support_fach_lauf"]
nutzer += [(n, "_laeufe") for n in MAILKNOTEN.values() if rufe(n, "run_task_headless")]
erwartet = {"sap_ask", "vemas_ask", "vemas_sales_lauf", "_lauf_fuer_nachricht", "antwort_vorschlag", "vorlage_auswerten"}
if erwartet - {n.name for n, _ in nutzer}:
    abbruch(f"Lauf-Funktionen nicht erkannt: {erwartet - {n.name for n, _ in nutzer}}")
for n, sperre in nutzer:
    w = next((k for k in ast.walk(n) if isinstance(k, ast.AsyncWith)
              and ast.unparse(k.items[0].context_expr).startswith(sperre + ".lauf(")), None)
    alle = rufe(n, "run_task_headless")
    check(w is not None and len(rufe(w, "run_task_headless")) == len(alle), f"{n.name}: jeder Lauf ist angemeldet")
    erstes = ast.unparse(w.body[0]) if w else ""
    check(erstes == "_abgebrochen(lauf)" or (erstes.startswith("if _lauf.stopp:") and "return" in erstes),
          f"{n.name}: prueft den Stopp vor dem Start", erstes[:60])
    if len(alle) > 1:       # Neuversuch
        zweig = [k for k in ast.walk(n) if isinstance(k, ast.If) and rufe(k.test, "_kein_ergebnis")
                 and rufe(k, "run_task_headless")]
        check(len(zweig) == 1 and ast.unparse(zweig[0].body[0]) == "_abgebrochen(lauf)",
              f"{n.name}: gestoppt heisst kein Neuversuch")
for baum, var, sperre in ((BAUM, "_sap_laeufe", "_sap_agent_lock"), (BAUM, "_vemas_laeufe", "_vemas_agent_lock"),
                          (MAILBAUM, "_laeufe", "_agent_lock")):
    z = [ast.unparse(k.value) for k in baum.body if isinstance(k, ast.Assign) and ast.unparse(k.targets[0]) == var]
    check(len(z) == 1 and z[0].endswith(f"LaufSperre({sperre})"), f"{var} haengt an {sperre}", z)


class MailFehler(Exception):
    def __init__(self, text, kategorie=""):
        super().__init__(text)
        self.kategorie = kategorie


def mail_lauf(stoppt):
    """Echtes ``vorlage_auswerten`` mit einem Agenten, der nichts liefert."""
    aufrufe = []
    sperre = LS.LaufSperre(asyncio.Lock())

    class A:
        def stop(self):
            pass

        async def run_task_headless(self, *a, **k):
            aufrufe.append(k)
            if stoppt:
                sperre.stoppen("anna", self)
            return ""

    async def nichts(*a, **k):
        return types.SimpleNamespace(betreff="")
    be = sys.modules["backend"]
    be.mail_vorlagen = types.SimpleNamespace(eintrag_fuer=lambda *a: {"name": "v", "id": "1"})
    sys.modules["backend.agent"] = types.SimpleNamespace(JarvisAgent=A)
    import secrets
    ns_ = {"_agent": A(), "_laeufe": sperre, "MailFehler": MailFehler, "secrets": secrets,
           "addin_pruefen": nichts, "_injektion_pruefen": nichts, "_nachricht_aus_addin": None,
           "_nicht_zurueckgehalten": lambda n: None, "_auswertung_auftrag": lambda *a: "x",
           "_rechte": lambda u: (False, False, False), "_lauf_abgewiesen": lambda a: False,
           "_kein_ergebnis": lambda a: not a, "_auswertung_saeubern": lambda a: a,
           "mail_rules": types.SimpleNamespace(norm_user=lambda u: u),
           "mail_accounts": types.SimpleNamespace(
               current_mail_user=types.SimpleNamespace(set=lambda u: None, reset=lambda m: None))}
    laden(ns_, "_abgebrochen", "vorlage_auswerten", knoten=MAILKNOTEN)
    try:
        asyncio.run(ns_["vorlage_auswerten"]("anna", "1", {}))
        return len(aufrufe), None
    except MailFehler as e:
        return len(aufrufe), e.kategorie


check(mail_lauf(False) == (2, "llm"), "Positivkontrolle: ohne Stopp gibt es den Neuversuch", mail_lauf(False))
check(mail_lauf(True) == (1, "abbruch"), "nach dem Stopp kein zweiter Anlauf", mail_lauf(True))

# Regel-Durchgang: "Stoppen" beendet ihn ganz, nicht nur die laufende Nachricht
# (Review 2026-12-22: danach begann sofort die naechste).
def regel_durchgang(stoppt="", regeln=1, mails=3):
    """Echtes ``regel_lauf``/``automatik_durchgang``; gestoppt wird waehrend der ersten Nachricht."""
    sperre, dran, vermerkt = LS.LaufSperre(asyncio.Lock()), [], []

    async def eine(client, regel, n, *rest):
        dran.append((regel["id"], n))
        if stoppt and len(dran) == 1:
            sperre.stoppen(stoppt, None)
        rest[-1]["verarbeitet"] += 1

    class Klammer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None
    sys.modules["backend"].mail_sichtbar = types.SimpleNamespace(fuer=lambda *a, **k: Klammer())
    import functools
    liste = [{"id": str(i), "name": "r", "owner": o} for i, o in enumerate(["anna"] * regeln + ["bernd"])]
    ns_ = {"_agent": None, "_laeufe": sperre, "asyncio": asyncio, "functools": functools, "MailFehler": MailFehler,
           "klartext": str, "MailClient": lambda k: types.SimpleNamespace(schliessen=lambda: None),
           "_neue_nachrichten": lambda *a: list(range(mails)), "_actor_fuer": lambda r: {}, "_verarbeite_eine": eine,
           "MAX_LAEUFE_JE_DURCHGANG": 10,
           "mail_accounts": types.SimpleNamespace(
               konto_fuer=lambda *a, **k: None, kategorie_name=lambda: "", merke_ergebnis=lambda *a: None,
               skill_aktiv=lambda: True, server_zugriff=lambda o: True),
           "mail_rules": types.SimpleNamespace(werkzeuge_fuer=lambda b: set(), faellige=lambda: liste,
                                               merke_lauf=vermerkt.append)}
    laden(ns_, "regel_lauf", "automatik_durchgang", knoten=MAILKNOTEN)
    erg = asyncio.run(ns_["automatik_durchgang"]())
    return dran, vermerkt, erg["berichte"], sperre


d, v, b, sp = regel_durchgang()
check(len(d) == 6 and not any(x["gestoppt"] for x in b), "Positivkontrolle: ohne Stopp laufen alle Nachrichten", d)
d, v, b, sp = regel_durchgang("ANNA", regeln=2)
check([x for x in d if x[0] == "0"] == [("0", 0)], "Stopp beendet die Regel nach der laufenden Nachricht", d)
check(not [x for x in d if x[0] == "1"] and "1" not in v, "und beginnt keine weitere Regel dieses Benutzers", (d, v))
check(len([x for x in d if x[0] == "2"]) == 3, "die Regel eines anderen Benutzers laeuft ganz durch", d)
check(b[0]["ok"] is False and "2 Nachricht" in b[0]["fehler"], "der Bericht nennt die offenen Nachrichten", b[0])
check(sp.laeufe == [], "danach ist kein Durchgang mehr angemeldet", sp.laeufe)
d, v, b, sp = regel_durchgang("bernd")
check(len(d) == 6, "Stopp eines anderen Benutzers beendet den Durchgang nicht", d)

# ── [3] Mail-Ruempfe: Regel ueber alle Routen ───────────────────────────────
print("[3] Rumpfgrenze /api/email/")
GRENZEN = {n: konstante(n) for n in ("EMAIL_INHALT_RUMPF_MAX", "EMAIL_FORM_RUMPF_MAX")}
LESER = {"_json_objekt", "_json_rumpf"}


def route(fn):
    for d in getattr(fn, "decorator_list", []):
        if isinstance(d, ast.Call) and getattr(getattr(d.func, "value", None), "id", "") == "app" \
                and d.args and isinstance(d.args[0], ast.Constant):
            return d.args[0].value
    return ""


mail = [n for n in KNOTEN.values() if route(n).startswith("/api/email/")]
# direkt gerufene Helfer in main.py mitpruefen (_postfach_rumpf)
helfer = {c.func.id for n in mail for c in ast.walk(n) if isinstance(c, ast.Call)
          and isinstance(c.func, ast.Name) and c.func.id in KNOTEN and c.func.id not in LESER
          and not isinstance(KNOTEN[c.func.id], ast.ClassDef)
          and "request" in [getattr(a, "id", "") for a in c.args]}
gelesen = 0
for n in mail + [KNOTEN[h] for h in sorted(helfer)]:
    roh = [c for c in ast.walk(n) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
           and c.func.attr in ("json", "body", "form", "stream")
           and getattr(c.func.value, "id", "") in ("request", "req")]
    if roh:
        check(False, f"{n.name}: liest den Rumpf ungedeckelt", roh[0].lineno)
    for l in LESER:
        for c in rufe(n, l):
            gelesen += 1
            if not (len(c.args) == 2 and getattr(c.args[1], "id", "") in GRENZEN):
                check(False, f"{n.name}: {l} ohne Grenze", c.lineno)
    for t in [t for t in ast.walk(n) if isinstance(t, ast.Try)]:
        if any(rufe(b, "_json_objekt") for b in t.body):
            h = t.handlers[0]
            if not (getattr(h.type, "id", "") == "_RumpfZuGross" and isinstance(h.body[0], ast.Raise)):
                check(False, f"{n.name}: 413 wird verschluckt", t.lineno)
if "_postfach_rumpf" not in helfer or gelesen < 10:
    abbruch(f"Sonde findet die Rumpf-Lesungen nicht ({gelesen}, {helfer})")
check(True, f"{gelesen} Rumpf-Lesungen in {len(mail)} Routen und {len(helfer)} Helfern geprueft")

# ── [4] Wirkung ─────────────────────────────────────────────────────────────
print("[4] Lesen mit Grenze")
ns = {"HTTPException": HTTPException, "Request": object, "json": json, **GRENZEN,
      "_rumpf_grenze_mod": types.SimpleNamespace(_text_zu_gross=str),
      "_email_skill_hinweis": lambda: None,
      "JSONResponse": lambda d, status_code=200: (status_code, d)}
laden(ns, "_RumpfZuGross", "_rumpf_gedeckelt", "_json_objekt", "_json_rumpf", "_postfach_rumpf")


class Anfrage:
    def __init__(self, roh, laenge=None, stueck=65536):
        self.roh, self.stueck, self.gelesen = roh, stueck, 0
        self.headers = {} if laenge is None else {"content-length": str(laenge)}

    async def stream(self):
        for i in range(0, len(self.roh), self.stueck):
            t = self.roh[i:i + self.stueck]
            self.gelesen += len(t)
            yield t


def lesen(fn, *a):
    try:
        return asyncio.run(ns[fn](*a))
    except HTTPException as e:
        return e.status_code


F, I = GRENZEN["EMAIL_FORM_RUMPF_MAX"], GRENZEN["EMAIL_INHALT_RUMPF_MAX"]
check(lesen("_json_rumpf", Anfrage(b'{"a":1}'), F) == {"a": 1}, "kleiner Rumpf wird gelesen")
check(lesen("_json_rumpf", Anfrage(b"kaputt"), F) == {}, "kaputter Rumpf bleibt {} (_json_rumpf)")
q = Anfrage(b"x" * 100, laenge=F + 1)
check(lesen("_json_rumpf", q, F) == 413 and q.gelesen == 0, "angekuendigt zu gross: 413, nichts gelesen")
q = Anfrage(b"x" * (3 * F))
check(lesen("_json_rumpf", q, F) == 413 and q.gelesen <= F + q.stueck, "ohne Ankuendigung: Lesen bricht ab")
q = Anfrage(b"x" * 100, laenge=I + 1)
check(lesen("_postfach_rumpf", q) == 413, "Postfach-Helfer reicht das 413 durch")
check((lesen("_postfach_rumpf", Anfrage(b"[]")) or (None, (0,)))[1][0] == 400,
      "kaputter Rumpf dort weiter 400")

ews = (ROOT / "frontend/addin/ews.js").read_text(encoding="utf-8")
add = (ROOT / "frontend/addin/addin.js").read_text(encoding="utf-8")
je = re.search(r"HTML_JE_MAIL = (\d+)", ews)
anz = re.search(r"\(ids \|\| \[\]\)\.filter\(Boolean\)\.slice\(0, (\d+)\)", ews)
eins = re.search(r"HTML_MAX = (\d+)", add)
if not (je and anz and eins):
    abbruch("Grenzen des Add-ins nicht lesbar")
je, anz, eins = int(je[1]), int(anz[1]), int(eins[1])
# Echtes Mail-HTML: Tags, Anfuehrungszeichen (werden im JSON verdoppelt), Umlaute
muster = '<p class="MsoNormal" style="margin:0">Grüße aus Köln, die Prüfung läuft.</p>\n'


def rumpf(n, laenge):
    html = (muster * (laenge // len(muster) + 1))[:laenge]
    return json.dumps({"nachrichten": [{"html": html, "text": html[:20000]}] * n},
                      ensure_ascii=False).encode()


for name, roh in ((f"{anz} Nachrichten", rumpf(anz, je)), ("eine sehr grosse Nachricht", rumpf(1, eins))):
    check(isinstance(lesen("_json_objekt", Anfrage(roh, len(roh)), I), dict),
          f"groesste Anfrage des Add-ins passt: {name}, {len(roh) / 1048576:.1f} MB")

print(f"\nBilanz: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
