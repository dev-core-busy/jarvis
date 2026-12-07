#!/usr/bin/env python3
"""Waechter: wartende Sprachausgaben belegen keinen Thread des gemeinsamen Pools (P11, 2026-12-07).

Befund Mythos 5.2 P11: ``/api/tts`` rief ``asyncio.to_thread(sprachausgabe.synthese)``,
die Grenze von GLEICHZEITIG Laeufen war ein blockierendes ``threading.BoundedSemaphore``
IM Thread. Jeder wartende Aufruf hielt so einen Thread des GEMEINSAMEN Pools; mit einer
1-s-Attrappe und 40 Aufrufen wartete ein fremdes ``to_thread`` 12-18 s (alles im Dienst,
was ``to_thread`` nutzt: Anmeldung, Dateiablage, Wissenssuche). Dazu rief
``vision_profile_update`` die Synthese (bis 2 min) DIREKT auf der Ereignisschleife.

Die Zusagen:
  0. Positivkontrolle: die Piper-Attrappe liefert Audio, und der ALTE Weg
     (``to_thread`` je Aufruf) laesst ein fremdes ``to_thread`` messbar warten –
     sonst waere die Wirkungsmessung in B trivial wahr (Exit 2).
  A. Wirkung: dieselbe Last ueber ``sprachausgabe.ausfuehren`` – ein fremdes
     ``to_thread`` wartet nicht; die Synthese laeuft nur in den Threads des eigenen
     Pools, nie mehr als GLEICHZEITIG zugleich.
  B. Deckel: hoechstens GLEICHZEITIG + WARTEND_MAX Auftraege offen, der Rest bekommt
     sofort ``Ausgelastet("voll")``; je Benutzer hoechstens JE_BENUTZER
     (``Ausgelastet("benutzer")``), ein anderer Benutzer kommt weiter dran.
  C. Die Zaehler werden frei: nach Erfolg, nach einem Fehler in der Synthese und nach
     dem Abbruch wartender Auftraege (Client weg).
  D. Regel am Syntaxbaum von main.py: ``tts_synthesize`` ruft ``ausfuehren`` mit
     ``sprachausgabe.synthese`` und antwortet bei ``Ausgelastet`` mit 429;
     ``vision_profile_update`` wartet ``ausfuehren(engine.generate_greet_audio …)``;
     KEINE async-Funktion in main.py ruft ``synthese``/``datei_erzeugen``/
     ``generate_greet_audio`` direkt oder ueber ``to_thread``.

Lauf:  python3 tests/test_tts_warteschlange.py [sprachausgabe.py] [main.py]
       (die Argumente nimmt die Gegenprobe – sie sabotiert KOPIEN)
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODUL = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend" / "sprachausgabe.py"
MAIN = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "backend" / "main.py"

OK = FAIL = 0
DAUER = 0.2           # Sekunden je Attrappen-Synthese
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


# ── Modul laden, Piper durch eine Attrappe ersetzen ──────────────────────────
spec = importlib.util.spec_from_file_location("sprachausgabe_pruefling", MODUL)
sa = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(sa)
except Exception as e:  # noqa: BLE001
    abbruch(f"Modul nicht ladbar: {e!r}")

for name in ("synthese", "ausfuehren", "Ausgelastet", "GLEICHZEITIG", "WARTEND_MAX", "JE_BENUTZER"):
    if not hasattr(sa, name):
        abbruch(f"sprachausgabe.{name} fehlt")

_spur_lock = threading.Lock()
spur = {"gleichzeitig": 0, "max": 0, "threads": set()}


def _attrappe_lauf(befehl, eingabe, tmp, frist):
    """Echte Signatur von ``_lauf``; schlaeft DAUER und legt eine WAV ab."""
    with _spur_lock:
        spur["gleichzeitig"] += 1
        spur["max"] = max(spur["max"], spur["gleichzeitig"])
        spur["threads"].add(threading.current_thread().name)
    try:
        time.sleep(DAUER)
        if "-f" in befehl:
            ziel = Path(befehl[befehl.index("-f") + 1])
            ziel.write_bytes(b"RIFF" + b"\0" * 100)
        return subprocess.CompletedProcess(befehl, 0, b"", b"")
    finally:
        with _spur_lock:
            spur["gleichzeitig"] -= 1


sa.paket_vorhanden = lambda: True
sa._bereit_oder_werfen = lambda kennung: None
sa._lauf = _attrappe_lauf
sa.shutil.which = lambda *a, **k: None   # kein ffmpeg -> WAV, ein Prozess je Synthese


def spur_leeren():
    with _spur_lock:
        spur.update(gleichzeitig=0, max=0, threads=set())


POOL = min(32, (os.cpu_count() or 1) + 4)   # Groesse des asyncio-Standardpools
LAST = POOL + 10                            # mehr Aufrufe, als der Standardpool Threads hat


async def _fremd_warten() -> float:
    t = time.monotonic()
    await asyncio.to_thread(lambda: None)
    return time.monotonic() - t


# ── 0. Positivkontrolle ──────────────────────────────────────────────────────
print("=== 0. Positivkontrolle ===")


async def _positiv():
    audio, typ = sa.synthese("hallo welt", "", "de")
    if typ != "audio/wav" or not audio.startswith(b"RIFF"):
        abbruch(f"Attrappe liefert kein Audio ({typ})")
    # Der ALTE Weg nachgebaut: Grenze IM Thread (eigene Semaphore des Tests, damit eine
    # Sabotage an ``_gleichzeitig`` die Kontrolle nicht mit abschaltet).
    alt_grenze = threading.BoundedSemaphore(sa.GLEICHZEITIG)

    def alt_weg():
        with alt_grenze:
            return sa.synthese("hallo", "", "de")

    tasks = [asyncio.create_task(asyncio.to_thread(alt_weg)) for _ in range(LAST)]
    await asyncio.sleep(0.05)
    gewartet = await _fremd_warten()
    await asyncio.gather(*tasks, return_exceptions=True)
    return gewartet


alt_wartezeit = asyncio.run(_positiv())
check(f"alter Weg (to_thread x {LAST}): fremdes to_thread wartet > {FREMD_GRENZE} s",
      alt_wartezeit > FREMD_GRENZE, f"{alt_wartezeit:.2f} s")
if alt_wartezeit <= FREMD_GRENZE:
    abbruch("die Messung sieht den Befund am alten Weg nicht – Wirkungsmessung waere trivial")

# ── A + B. Wirkung und Deckel ────────────────────────────────────────────────
print("\n=== A. Wirkung / B. Deckel ===")
spur_leeren()
GRENZE = sa.GLEICHZEITIG + sa.WARTEND_MAX


async def _neu():
    tasks = [asyncio.create_task(sa.ausfuehren(sa.synthese, "hallo", "", "de", benutzer=f"b{i}"))
             for i in range(LAST)]
    await asyncio.sleep(0.05)
    gewartet = await _fremd_warten()
    erg = await asyncio.gather(*tasks, return_exceptions=True)
    return gewartet, erg


neu_wartezeit, erg = asyncio.run(_neu())
fertig = [e for e in erg if isinstance(e, tuple)]
voll = [e for e in erg if isinstance(e, sa.Ausgelastet) and e.grund == "voll"]
sonst = [e for e in erg if not isinstance(e, tuple) and not (isinstance(e, sa.Ausgelastet) and e.grund == "voll")]
check(f"A: fremdes to_thread wartet < {FREMD_GRENZE} s (alt {alt_wartezeit:.2f} s)",
      neu_wartezeit < FREMD_GRENZE, f"{neu_wartezeit:.2f} s")
check(f"A: hoechstens GLEICHZEITIG ({sa.GLEICHZEITIG}) Synthesen zugleich",
      0 < spur["max"] <= sa.GLEICHZEITIG, str(spur["max"]))
check("A: Synthese laeuft nur in Threads des eigenen Pools (jarvis-tts*)",
      bool(spur["threads"]) and all(n.startswith("jarvis-tts") for n in spur["threads"]),
      str(sorted(spur["threads"])))
check(f"B: genau GLEICHZEITIG + WARTEND_MAX ({GRENZE}) angenommen", len(fertig) == GRENZE, str(len(fertig)))
check(f"B: der Rest ({LAST - GRENZE}) bekommt Ausgelastet('voll')", len(voll) == LAST - GRENZE, str(len(voll)))
check("B: keine anderen Ergebnisse", not sonst, repr(sonst[:3]))


async def _versuch(benutzer):
    """Ergebnis ODER Ausnahme – ein Wurf soll ein FAIL sein, kein Abbruch ohne Bilanz."""
    try:
        return await sa.ausfuehren(sa.synthese, "x", "", "de", benutzer=benutzer)
    except Exception as e:  # noqa: BLE001
        return e


async def _je_benutzer():
    tasks = [asyncio.create_task(_versuch("Alice")) for _ in range(sa.JE_BENUTZER)]
    await asyncio.sleep(0)
    zu_viel = await _versuch("alice ")
    anderer = await _versuch("bob")
    await asyncio.gather(*tasks)
    nachher = await _versuch("alice")
    return zu_viel, anderer, nachher


zu_viel, anderer, nachher = asyncio.run(_je_benutzer())
check(f"B: {sa.JE_BENUTZER + 1}. offener Auftrag desselben Benutzers -> Ausgelastet('benutzer') "
      "(Gross-/Kleinschreibung und Leerraum egal)",
      isinstance(zu_viel, sa.Ausgelastet) and zu_viel.grund == "benutzer", repr(zu_viel))
check("B: ein anderer Benutzer kommt trotzdem dran", isinstance(anderer, tuple), repr(anderer))
check("B: nach dem Ende ist der Benutzer wieder frei", isinstance(nachher, tuple), repr(nachher))

# ── C. Zaehler werden frei ───────────────────────────────────────────────────
print("\n=== C. Zaehler ===")
check("C: nach allen Laeufen nichts mehr offen",
      sa._offen_gesamt == 0 and not sa._offen_je, f"{sa._offen_gesamt} {sa._offen_je}")


def _kaputt(*a):
    raise RuntimeError("synthese kaputt")


async def _fehler():
    try:
        await sa.ausfuehren(_kaputt, benutzer="c")
    except RuntimeError:
        return True
    return False


check("C: Fehler der Synthese kommt beim Aufrufer an", asyncio.run(_fehler()))
check("C: nach einem Fehler nichts mehr offen",
      sa._offen_gesamt == 0 and not sa._offen_je, f"{sa._offen_gesamt} {sa._offen_je}")


async def _abbruch():
    tasks = [asyncio.create_task(sa.ausfuehren(sa.synthese, "x", "", "de", benutzer=f"k{i}"))
             for i in range(GRENZE)]
    await asyncio.sleep(0.05)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    sofort = sa._offen_gesamt
    await asyncio.sleep(DAUER * 3)   # laufende Threads zu Ende kommen lassen
    return sofort


sofort = asyncio.run(_abbruch())
check("C: abgebrochene Auftraege geben ihren Platz sofort frei",
      sofort == 0 and not sa._offen_je, f"{sofort} {sa._offen_je}")

# ── D. Regel am Syntaxbaum von main.py ───────────────────────────────────────
print("\n=== D. main.py ===")
try:
    baum = ast.parse(MAIN.read_text(encoding="utf-8"))
except Exception as e:  # noqa: BLE001
    abbruch(f"main.py nicht lesbar: {e!r}")
asyncs = {n.name: n for n in ast.walk(baum) if isinstance(n, ast.AsyncFunctionDef)}
if "tts_synthesize" not in asyncs or "vision_profile_update" not in asyncs:
    abbruch("tts_synthesize / vision_profile_update nicht gefunden")


def _name(knoten):
    if isinstance(knoten, ast.Attribute):
        return knoten.attr
    if isinstance(knoten, ast.Name):
        return knoten.id
    return ""


def ausfuehren_awaits(fn, ziel):
    """``await <x>.ausfuehren(<y>.<ziel>, …)`` irgendwo in ``fn``?"""
    for a in ast.walk(fn):
        if (isinstance(a, ast.Await) and isinstance(a.value, ast.Call)
                and _name(a.value.func) == "ausfuehren" and a.value.args
                and _name(a.value.args[0]) == ziel):
            return True
    return False


tts = asyncs["tts_synthesize"]
check("D: tts_synthesize wartet ausfuehren(sprachausgabe.synthese, …)", ausfuehren_awaits(tts, "synthese"))
mit_429 = False
for h in ast.walk(tts):
    if isinstance(h, ast.ExceptHandler) and h.type is not None and _name(h.type) == "Ausgelastet":
        for c in ast.walk(h):
            if isinstance(c, ast.keyword) and c.arg == "status_code" and isinstance(c.value, ast.Constant) \
                    and c.value.value == 429:
                mit_429 = True
check("D: tts_synthesize antwortet bei Ausgelastet mit 429", mit_429)
check("D: vision_profile_update wartet ausfuehren(engine.generate_greet_audio, …)",
      ausfuehren_awaits(asyncs["vision_profile_update"], "generate_greet_audio"))

BLOCKIEREND = {"synthese", "datei_erzeugen", "generate_greet_audio"}
verstoesse = []
for name, fn in asyncs.items():
    for c in ast.walk(fn):
        if not isinstance(c, ast.Call):
            continue
        if _name(c.func) in BLOCKIEREND:
            verstoesse.append(f"{name}: {_name(c.func)}() direkt")
        if _name(c.func) in ("to_thread", "run_in_executor"):
            for arg in c.args:
                if _name(arg) in BLOCKIEREND:
                    verstoesse.append(f"{name}: {_name(c.func)}({_name(arg)})")
check("D: keine async-Funktion ruft Synthese direkt oder ueber den gemeinsamen Pool",
      not verstoesse, "; ".join(verstoesse))

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
