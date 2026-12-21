#!/usr/bin/env python3
"""Waechter: wartende Sichtbarkeitspruefungen belegen den gemeinsamen Thread-Pool nicht (Q11, 2026-12-14).

Befund Mythos 5.2 Q11 (Rest von P1): ``mail_sichtbar.aus_html`` wartete bis zu ZEIT_S
blockierend auf einen der GLEICHZEITIG Plaetze und lief danach bis zu ZEIT_S – im Thread
von ``asyncio.to_thread``, also im GEMEINSAMEN Pool. Die Add-in-Wege
(``nachrichten_aus_client`` mit bis zu 30 Nachrichten, ``_nachricht_aus_addin``) liefen
so; nachgestellt: 6 gleichzeitige Aufrufe zu je 3 langsamen Nachrichten liessen ein
fremdes ``to_thread`` 29,5 s warten.

Die Zusagen:
  0. Positivkontrolle: die Kindprozess-Attrappe liefert Text, und dieselbe Last ueber
     ``asyncio.to_thread`` laesst ein fremdes ``to_thread`` messbar warten – sonst waere
     die Wirkungsmessung in C trivial wahr (Exit 2).
  A. Belegte Plaetze: ``aus_html`` haelt SOFORT zurueck (kein Warten, kein Kindprozess).
  B. Budget: ``budget()`` deckelt die Frist des Kindprozesses auf den Rest; ist es
     aufgebraucht, wird ohne Kindprozess zurueckgehalten; ein inneres Budget verlaengert
     ein aeusseres nie; ohne Budget gilt ZEIT_S.
  C. ``ausfuehren``: rechnet im eigenen Pool (Threads ``jarvis-sichtbar*``, hoechstens
     POOL_GROESSE zugleich) unter einem Budget; fremdes ``to_thread`` wartet nicht;
     Deckel gesamt (``Ausgelastet('voll')``) und je Benutzer (``'benutzer'``); Zaehler
     werden frei (Erfolg, Fehler, Abbruch).
  D. Regel am Syntaxbaum: kein Modul in ``backend/`` gibt ``nachrichten_aus_client``
     oder ``_nachricht_aus_addin`` an ``to_thread``/``run_in_executor``; die
     Postfach-Endpunkte warten ``client_nachrichten``, ``addin_pruefen`` ruft
     ``ausfuehren`` und macht ``Ausgelastet`` zu ``MailFehler``; die Server-Wege
     (``server_verlauf``, ``server_nachrichten``) laufen in ``budget()``.

Lauf:  python3 tests/test_mail_sichtbar_pool.py [mail_sichtbar.py] [main.py] [mail_runner.py] [mail_postfach.py]
       (die Argumente nimmt die Gegenprobe – sie sabotiert KOPIEN)
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import types
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODUL = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend" / "mail_sichtbar.py"
MAIN = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "backend" / "main.py"
RUNNER = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "backend" / "mail_runner.py"
POSTFACH = Path(sys.argv[4]) if len(sys.argv) > 4 else ROOT / "backend" / "mail_postfach.py"

OK = FAIL = 0
DAUER = 0.3           # Sekunden je Attrappen-Kindprozess
FREMD_GRENZE = 0.5    # so lange darf ein fremdes to_thread hoechstens warten


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


# ── Modul laden, Kindprozess durch eine Attrappe ersetzen ────────────────────
spec = importlib.util.spec_from_file_location("mail_sichtbar_pruefling", MODUL)
ms = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ms      # dataclass braucht das Modul in sys.modules
try:
    spec.loader.exec_module(ms)
except Exception as e:  # noqa: BLE001
    abbruch(f"Modul nicht ladbar: {e!r}")

for name in ("aus_html", "ausfuehren", "budget", "Ausgelastet", "GLEICHZEITIG", "ZEIT_S",
             "POOL_GROESSE", "WARTEND_MAX", "JE_BENUTZER", "DIREKT_MAX", "_plaetze", "fuer"):
    if not hasattr(ms, name):
        abbruch(f"mail_sichtbar.{name} fehlt")

_spur_lock = threading.Lock()
spur = {"aufrufe": 0, "fristen": [], "threads": set(), "gleichzeitig": 0, "max": 0}


def _attrappe_run(befehl, input=None, stdout=None, stderr=None, timeout=None, check=False):  # noqa: A002
    """Echte Signatur der genutzten ``subprocess.run``-Form: braucht DAUER, haelt die
    Frist ein wie das Original (``TimeoutExpired`` nach ``timeout``)."""
    with _spur_lock:
        spur["aufrufe"] += 1
        spur["fristen"].append(timeout)
        spur["threads"].add(threading.current_thread().name)
        spur["gleichzeitig"] += 1
        spur["max"] = max(spur["max"], spur["gleichzeitig"])
    try:
        if timeout is not None and timeout < DAUER:
            time.sleep(max(0.0, timeout))
            raise subprocess.TimeoutExpired(befehl, timeout)
        time.sleep(DAUER)
        aus = json.dumps(asdict(ms.Ergebnis(text="sichtbar"))).encode()
        return subprocess.CompletedProcess(befehl, 0, aus, None)
    finally:
        with _spur_lock:
            spur["gleichzeitig"] -= 1


ms.subprocess = types.SimpleNamespace(run=_attrappe_run, TimeoutExpired=subprocess.TimeoutExpired,
                                      PIPE=subprocess.PIPE, CompletedProcess=subprocess.CompletedProcess)
LANG = "<p>" + "x" * (ms.DIREKT_MAX + 100) + "</p>"


def spur_leeren():
    with _spur_lock:
        spur.update(aufrufe=0, fristen=[], threads=set(), gleichzeitig=0, max=0)


POOL = min(32, (os.cpu_count() or 1) + 4)   # Groesse des asyncio-Standardpools
LAST = POOL + 10


def drei_nachrichten(_arg=None):
    """Die Last aus dem Befund: eine Anfrage mit drei langsamen Nachrichten."""
    return [ms.aus_html(LANG) for _ in range(3)]


async def _fremd_warten() -> float:
    t = time.monotonic()
    await asyncio.to_thread(lambda: None)
    return time.monotonic() - t


# ── 0. Positivkontrolle ──────────────────────────────────────────────────────
print("=== 0. Positivkontrolle ===")
e0 = ms.aus_html(LANG)
if e0.text != "sichtbar" or e0.zurueckgehalten:
    abbruch(f"Attrappe liefert keinen Text ({e0!r})")
check("0: Attrappe liefert Text ueber den Kindprozess-Weg", spur["aufrufe"] == 1, str(spur["aufrufe"]))


async def _positiv():
    tasks = [asyncio.create_task(asyncio.to_thread(time.sleep, DAUER * 3)) for _ in range(LAST)]
    await asyncio.sleep(0.05)
    gewartet = await _fremd_warten()
    await asyncio.gather(*tasks, return_exceptions=True)
    return gewartet


alt = asyncio.run(_positiv())
check(f"0: Last ueber to_thread ({LAST}x): fremdes to_thread wartet > {FREMD_GRENZE} s",
      alt > FREMD_GRENZE, f"{alt:.2f} s")
if alt <= FREMD_GRENZE:
    abbruch("die Messung sieht den Befund am alten Weg nicht – Wirkungsmessung waere trivial")

# ── A. Belegte Plaetze ───────────────────────────────────────────────────────
print("\n=== A. Belegte Plaetze ===")
spur_leeren()
belegt = 0
# Alle als Regel-Laeufer belegt (R5): dann haelt NUR die Gesamtgrenze – Deckel je
# Benutzer und Reserve greifen nicht, die Probe misst genau eine Schranke
for _ in range(ms.GLEICHZEITIG):
    if ms._plaetze.nehmen("fuell", True) is None:
        belegt += 1
if belegt != ms.GLEICHZEITIG:
    abbruch(f"Plaetze nicht belegbar ({belegt}/{ms.GLEICHZEITIG})")
ergebnis = {}


def _a():
    t = time.monotonic()
    ergebnis["e"] = ms.aus_html(LANG)
    ergebnis["t"] = time.monotonic() - t


th = threading.Thread(target=_a, daemon=True)
th.start()
th.join(FREMD_GRENZE * 4)
for _ in range(belegt):
    ms._plaetze.geben("fuell", True)
th.join(ms.ZEIT_S + 5)
dauer_a = ergebnis.get("t", 99.0)
e_a = ergebnis.get("e")
check(f"A: alle Plaetze belegt -> Antwort in < {FREMD_GRENZE} s (kein Warten)",
      dauer_a < FREMD_GRENZE, f"{dauer_a:.2f} s")
check("A: Text zurueckgehalten", e_a is not None and e_a.zurueckgehalten and not e_a.text, repr(e_a))
check("A: kein Kindprozess gestartet", spur["aufrufe"] == 0, str(spur["aufrufe"]))

# ── B. Budget ────────────────────────────────────────────────────────────────
print("\n=== B. Budget ===")
spur_leeren()
ms.aus_html(LANG)
check(f"B: ohne Budget gilt ZEIT_S ({ms.ZEIT_S}) als Frist",
      spur["fristen"] == [ms.ZEIT_S] or spur["fristen"] == [float(ms.ZEIT_S)], str(spur["fristen"]))

spur_leeren()
t = time.monotonic()
with ms.budget(DAUER * 1.5):
    erg_b = [ms.aus_html(LANG) for _ in range(5)]
dauer_b = time.monotonic() - t
check(f"B: fuenf langsame Nachrichten unter Budget {DAUER * 1.5:.2f} s dauern hoechstens "
      f"Budget + Rest ({DAUER * 2.5:.2f} s)", dauer_b < DAUER * 2.5, f"{dauer_b:.2f} s")
check("B: die erste Nachricht kommt durch", bool(erg_b) and erg_b[0].text == "sichtbar", repr(erg_b[:1]))
check("B: Nachrichten nach Ablauf des Budgets werden zurueckgehalten",
      all(e.zurueckgehalten and not e.text for e in erg_b[2:]), repr(erg_b[2:]))
check("B: nach Ablauf kein weiterer Kindprozess", spur["aufrufe"] <= 2, str(spur["aufrufe"]))
check("B: die Frist des Kindprozesses ist nie laenger als der Rest des Budgets",
      bool(spur["fristen"]) and all(f is not None and f <= DAUER * 1.5 + 0.01 for f in spur["fristen"]),
      str(spur["fristen"]))

spur_leeren()
with ms.budget(DAUER * 0.5):
    with ms.budget(60):
        e_inner = ms.aus_html(LANG)
check("B: inneres Budget verlaengert ein aeusseres nicht",
      bool(spur["fristen"]) and all(f <= DAUER * 0.5 + 0.01 for f in spur["fristen"]) and e_inner.zurueckgehalten,
      f"{spur['fristen']} {e_inner!r}")
check("B: nach dem Block ist kein Budget mehr gesetzt", ms._frist.get() is None, repr(ms._frist.get()))

# ── C. ausfuehren ────────────────────────────────────────────────────────────
print("\n=== C. ausfuehren ===")
spur_leeren()
GRENZE = ms.POOL_GROESSE + ms.WARTEND_MAX


async def _neu():
    tasks = [asyncio.create_task(ms.ausfuehren(drei_nachrichten, None, benutzer=f"b{i}"))
             for i in range(LAST)]
    await asyncio.sleep(0.05)
    gewartet = await _fremd_warten()
    erg = await asyncio.gather(*tasks, return_exceptions=True)
    return gewartet, erg


neu, erg = asyncio.run(_neu())
fertig = [e for e in erg if isinstance(e, list)]
voll = [e for e in erg if isinstance(e, ms.Ausgelastet) and e.grund == "voll"]
sonst = [e for e in erg if not isinstance(e, list) and not (isinstance(e, ms.Ausgelastet) and e.grund == "voll")]
check(f"C: fremdes to_thread wartet < {FREMD_GRENZE} s (to_thread-Last: {alt:.2f} s)",
      neu < FREMD_GRENZE, f"{neu:.2f} s")
check("C: Pruefung laeuft nur in Threads des eigenen Pools (jarvis-sichtbar*)",
      bool(spur["threads"]) and all(n.startswith("jarvis-sichtbar") for n in spur["threads"]),
      str(sorted(spur["threads"])))
check(f"C: hoechstens POOL_GROESSE ({ms.POOL_GROESSE}) Kindprozesse zugleich",
      0 < spur["max"] <= ms.POOL_GROESSE, str(spur["max"]))
check(f"C: genau POOL_GROESSE + WARTEND_MAX ({GRENZE}) angenommen", len(fertig) == GRENZE, str(len(fertig)))
check(f"C: der Rest ({LAST - GRENZE}) bekommt Ausgelastet('voll')", len(voll) == LAST - GRENZE, str(len(voll)))
check("C: keine anderen Ergebnisse", not sonst, repr(sonst[:3]))
check("C: nach der Last nichts mehr offen",
      ms._offen_gesamt == 0 and not ms._offen_je, f"{ms._offen_gesamt} {ms._offen_je}")


def _budget_sehen(_arg):
    return ms._frist.get()


try:
    ende = asyncio.run(ms.ausfuehren(_budget_sehen, None, benutzer="x", sekunden=5))
except Exception as e:  # noqa: BLE001 – ein Wurf ist ein FAIL, kein Abbruch ohne Bilanz
    ende = e
check("C: im Auftrag ist ein Budget gesetzt (hoechstens 5 s voraus)",
      isinstance(ende, float) and 0 < ende - time.monotonic() <= 5, repr(ende))


async def _versuch(benutzer):
    try:
        return await ms.ausfuehren(drei_nachrichten, None, benutzer=benutzer)
    except Exception as e:  # noqa: BLE001
        return e


async def _je_benutzer():
    tasks = [asyncio.create_task(_versuch("Alice")) for _ in range(ms.JE_BENUTZER)]
    await asyncio.sleep(0)
    zu_viel = await _versuch("alice ")
    anderer = await _versuch("bob")
    await asyncio.gather(*tasks)
    nachher = await _versuch("alice")
    return zu_viel, anderer, nachher


zu_viel, anderer, nachher = asyncio.run(_je_benutzer())
check(f"C: {ms.JE_BENUTZER + 1}. offener Auftrag desselben Benutzers -> Ausgelastet('benutzer') "
      "(Gross-/Kleinschreibung und Leerraum egal)",
      isinstance(zu_viel, ms.Ausgelastet) and zu_viel.grund == "benutzer", repr(zu_viel))
check("C: ein anderer Benutzer kommt trotzdem dran", isinstance(anderer, list), repr(anderer))
check("C: nach dem Ende ist der Benutzer wieder frei", isinstance(nachher, list), repr(nachher))
check("C: nach allen Laeufen nichts mehr offen",
      ms._offen_gesamt == 0 and not ms._offen_je, f"{ms._offen_gesamt} {ms._offen_je}")


def _kaputt(_arg):
    raise RuntimeError("kaputt")


async def _fehler():
    try:
        await ms.ausfuehren(_kaputt, None, benutzer="c")
    except RuntimeError:
        return True
    return False


check("C: Fehler kommt beim Aufrufer an", asyncio.run(_fehler()))
check("C: nach einem Fehler nichts mehr offen",
      ms._offen_gesamt == 0 and not ms._offen_je, f"{ms._offen_gesamt} {ms._offen_je}")


async def _abbruch():
    tasks = [asyncio.create_task(ms.ausfuehren(drei_nachrichten, None, benutzer=f"k{i}"))
             for i in range(GRENZE)]
    await asyncio.sleep(0.05)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    return ms._offen_gesamt


sofort = asyncio.run(_abbruch())
check("C: abgebrochene Auftraege geben ihren Platz sofort frei",
      sofort == 0 and not ms._offen_je, f"{sofort} {ms._offen_je}")

# ── D. Regeln am Syntaxbaum ──────────────────────────────────────────────────
print("\n=== D. Syntaxbaum ===")


def _baum(p: Path):
    try:
        return ast.parse(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        abbruch(f"{p} nicht lesbar: {e!r}")


def _name(k):
    if isinstance(k, ast.Attribute):
        return k.attr
    if isinstance(k, ast.Name):
        return k.id
    return ""


def _funktionen(baum):
    return {n.name: n for n in ast.walk(baum) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


PRUEFEND = {"nachrichten_aus_client", "_nachricht_aus_addin"}
dateien = sorted(p for p in (ROOT / "backend").rglob("*.py") if p.name not in {MAIN.name, RUNNER.name, POSTFACH.name})
dateien += [MAIN, RUNNER, POSTFACH]
verstoesse = []
for p in dateien:
    try:
        b = ast.parse(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        continue
    for c in ast.walk(b):
        if isinstance(c, ast.Call) and _name(c.func) in ("to_thread", "run_in_executor"):
            for a in c.args:
                if _name(a) in PRUEFEND:
                    verstoesse.append(f"{p.name}:{c.lineno} {_name(c.func)}({_name(a)})")
check("D: kein Modul gibt die Add-in-Pruefung an den gemeinsamen Pool", not verstoesse, "; ".join(verstoesse))

fm = _funktionen(_baum(MAIN))
for ep in ("email_postfach_verlauf", "email_postfach_auswerten"):
    f = fm.get(ep)
    if f is None:
        abbruch(f"{ep} nicht gefunden")
    wartet = any(isinstance(a, ast.Await) and isinstance(a.value, ast.Call)
                 and _name(a.value.func) == "client_nachrichten" for a in ast.walk(f))
    check(f"D: {ep} wartet client_nachrichten(…)", wartet)

fr = _funktionen(_baum(RUNNER))
ap = fr.get("addin_pruefen")
check("D: mail_runner.addin_pruefen existiert", ap is not None)
if ap is not None:
    ruft = any(isinstance(a, ast.Await) and isinstance(a.value, ast.Call)
               and _name(a.value.func) == "ausfuehren" for a in ast.walk(ap))
    check("D: addin_pruefen wartet mail_sichtbar.ausfuehren(…)", ruft)
    # MailFehler selbst oder eine Unterklasse aus mail_runner (seit 2026-12-20
    # ``PruefungAusgelastet(MailFehler)``, damit die Endpunkte 503/429 waehlen) –
    # gemessen an den Basisklassen im Syntaxbaum, nicht am Namen.
    _fehlerklassen = {"MailFehler"} | {
        k.name for k in _baum(RUNNER).body if isinstance(k, ast.ClassDef)
        and any(_name(b) == "MailFehler" for b in k.bases)}
    faengt = False
    for h in ast.walk(ap):
        if isinstance(h, ast.ExceptHandler) and h.type is not None and _name(h.type) == "Ausgelastet":
            faengt = any(isinstance(r, ast.Raise) and isinstance(r.exc, ast.Call)
                         and _name(r.exc.func) in _fehlerklassen for r in ast.walk(h))
    check("D: addin_pruefen macht Ausgelastet zu MailFehler (oder Unterklasse)", faengt)
for fn in ("antwort_vorschlag", "vorlage_auswerten"):
    f = fr.get(fn)
    ok_fn = f is not None and any(isinstance(a, ast.Await) and isinstance(a.value, ast.Call)
                                  and _name(a.value.func) == "addin_pruefen"
                                  and a.value.args and _name(a.value.args[0]) == "_nachricht_aus_addin"
                                  for a in ast.walk(f))
    check(f"D: {fn} liest die Add-in-Nachricht ueber addin_pruefen", ok_fn)

fp = _funktionen(_baum(POSTFACH))
cn = fp.get("client_nachrichten")
check("D: mail_postfach.client_nachrichten wartet addin_pruefen(nachrichten_aus_client, …)",
      cn is not None and any(isinstance(a, ast.Await) and isinstance(a.value, ast.Call)
                             and _name(a.value.func) == "addin_pruefen" and a.value.args
                             and _name(a.value.args[0]) == "nachrichten_aus_client" for a in ast.walk(cn)))
for fn in ("server_verlauf", "server_nachrichten"):
    f = fp.get(fn)
    mit = False
    if f is not None:
        for w in ast.walk(f):
            if isinstance(w, (ast.With, ast.AsyncWith)) and any(
                    isinstance(i.context_expr, ast.Call) and _name(i.context_expr.func) == "budget"
                    for i in w.items):
                mit = any(isinstance(c, ast.Call) and _name(c.func) == "to_thread" for c in ast.walk(w))
    check(f"D: {fn} liest unter mail_sichtbar.budget()", mit)

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
