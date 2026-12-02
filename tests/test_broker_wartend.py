#!/usr/bin/env python3
"""Waechter: Netzlaufwerke werden nach einem Systemstart auch dann eingehaengt,
wenn der Root-Broker erst nach dem Dienst bereit ist.

Vorfall DEV 2026-12-02 07:15 (ECHT 2026-11-13 ebenso): der Start-Haken versuchte
das Einhaengen genau einmal, der Broker war eine Sekunde spaeter bereit – alle
Freigaben fehlten bis zum naechsten Dienst-Neustart.

Zusagen (gemessen an einem ECHTEN Unix-Socket, nicht an einer Attrappe von call):
  [1] ``call_wartend`` wartet auf einen Broker, der spaeter kommt, und fuehrt den
      Auftrag GENAU EINMAL aus – auch wenn der Socket schon da ist, aber noch
      niemand lauscht oder die Rechte noch fehlen.
  [2] Jede Antwort des Brokers gilt sofort. Ein abgelehntes Kennwort wird nicht
      wiederholt (sonst sperrt das Verzeichnis das Konto), ein Abbruch mitten im
      Auftrag auch nicht (er kann ausgefuehrt sein).
  [3] Kommt der Broker nie, endet das Warten nach der Frist mit ``unreachable``.
  [4] Der ECHTE Start-Haken aus main.py (am Syntaxbaum geschnitten) haengt mit
      einem spaeten Broker alle Freigaben ein, versucht eine abgelehnte genau
      einmal, laesst manuell getrennte aus und gibt ohne Broker nach der ersten auf.

Gegenprobe: JARVIS_BC_PRUEFLING / JARVIS_MAIN_PRUEFLING zeigen auf Kopien.
``backend.config`` wird nicht importiert. Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import contextlib
import importlib.util
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BC = Path(os.environ.get("JARVIS_BC_PRUEFLING") or ROOT / "backend" / "broker_client.py")
MAIN = Path(os.environ.get("JARVIS_MAIN_PRUEFLING") or ROOT / "backend" / "main.py")
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:300]}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


if os.geteuid() == 0:
    abbruch("als root faehrt der Client die Op lokal aus – als normaler Benutzer starten")
SK = Path(tempfile.mkdtemp(prefix="jv_bw_"))
import backend  # noqa: E402
spec = importlib.util.spec_from_file_location("backend.broker_client", BC)
bc = importlib.util.module_from_spec(spec)
sys.modules["backend.broker_client"] = bc
backend.broker_client = bc
spec.loader.exec_module(bc)
if not hasattr(bc, "call_wartend"):
    print("  FAIL broker_client.call_wartend fehlt")
    print("\nERGEBNIS: 0 OK, 1 FAIL")
    sys.exit(1)


class Broker:
    """Echter Unix-Socket-Server mit dem Protokoll des Brokers."""

    def __init__(self, name, antwort=None, nach_s=0.0, ohne_lauscher_s=0.0, ohne_rechte_s=0.0, abbrechen=False):
        self.pfad = str(SK / f"{name}.sock")
        self.antwort = antwort or (lambda req: {"ok": True, "decision": "allowed", "rc": 0})
        self.anfragen, self.abbrechen, self.zu = [], abbrechen, False
        bc.SOCKET_PATH = self.pfad
        if nach_s or ohne_lauscher_s or ohne_rechte_s:
            threading.Thread(target=self._spaet, args=(nach_s, ohne_lauscher_s, ohne_rechte_s), daemon=True).start()
        else:
            self._auf()

    def _spaet(self, nach_s, ohne_lauscher_s, ohne_rechte_s):
        time.sleep(nach_s)
        if ohne_lauscher_s:
            # Datei da, niemand lauscht: connect -> ConnectionRefused
            s = socket.socket(socket.AF_UNIX)
            s.bind(self.pfad)
            time.sleep(ohne_lauscher_s)
            s.close()
            os.unlink(self.pfad)
        self._auf(0o000 if ohne_rechte_s else None)
        if ohne_rechte_s:
            time.sleep(ohne_rechte_s)
            os.chmod(self.pfad, 0o600)

    def _auf(self, modus=None):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.bind(self.pfad)
        if modus is not None:
            os.chmod(self.pfad, modus)
        self.s.listen(8)
        threading.Thread(target=self._bedienen, daemon=True).start()

    def _bedienen(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            with c:
                zeile = c.makefile("rb").readline()
                if not zeile:
                    continue
                req = json.loads(zeile)
                self.anfragen.append(req)
                if not self.abbrechen:
                    c.sendall((json.dumps({"type": "result", **self.antwort(req)}) + "\n").encode())


def wartend(warte_s=3.0):
    t = time.monotonic()
    r = asyncio.run(bc.call_wartend("mount_share", {"source": "//a/b"}, user="system", timeout=5, warte_s=warte_s, schritt_s=0.05))
    return r, time.monotonic() - t


print("[0] Positivkontrolle")
b = Broker("sofort")
r, _ = wartend()
if not r.get("ok") or len(b.anfragen) != 1:
    abbruch(f"der Pruefstand-Broker antwortet nicht: {r}")
print("  OK   echter Socket antwortet")

print("[1] Broker kommt spaeter")
for name, kw in (("Socket fehlt noch", {"nach_s": 0.5}), ("Socket da, niemand lauscht", {"nach_s": 0.1, "ohne_lauscher_s": 0.5}),
                 ("Socket da, Rechte fehlen noch", {"nach_s": 0.1, "ohne_rechte_s": 0.5})):
    b = Broker("spaet" + str(abs(hash(name)) % 9999), **kw)
    r, t = wartend()
    check(f"{name}: wartet, dann genau ein Auftrag", r.get("ok") is True and len(b.anfragen) == 1 and t >= 0.4, (r, len(b.anfragen), round(t, 2)))

print("[2] Antworten gelten sofort")
b = Broker("kennwort", antwort=lambda q: {"ok": False, "decision": "allowed", "rc": 32, "stderr": "mount error(13): Permission denied"})
r, t = wartend()
check("abgelehntes Kennwort: genau ein Versuch", r.get("rc") == 32 and len(b.anfragen) == 1 and t < 1, (r, len(b.anfragen)))
b = Broker("abbruch", abbrechen=True)
r, t = wartend()
check("Abbruch mitten im Auftrag: nicht wiederholt", r.get("decision") == "error" and len(b.anfragen) == 1 and t < 1, (r, len(b.anfragen)))

print("[3] Broker kommt nie")
bc.SOCKET_PATH = str(SK / "nie.sock")
r, t = wartend(warte_s=0.6)
check("endet nach der Frist mit unreachable", r.get("decision") == "unreachable" and 0.5 <= t < 3, (r, round(t, 2)))

print("[4] Der echte Start-Haken")
baum = ast.parse(MAIN.read_text(encoding="utf-8"))
haken = [k for k in ast.walk(baum) if isinstance(k, ast.AsyncFunctionDef) and k.name == "_auto_remount_shares"]
if len(haken) != 1:
    abbruch(f"_auto_remount_shares in main.py: {len(haken)}x")
gestartet = [k for k in ast.walk(baum) if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute) and k.func.attr == "create_task"
             and k.args and isinstance(k.args[0], ast.Call) and getattr(k.args[0].func, "id", "") == "_auto_remount_shares"]
check("wird beim Start angestossen", len(gestartet) == 1)
kn = types.ModuleType("backend.tools.knowledge")
neu_indiziert = []
kn.force_reindex = lambda incremental=False: neu_indiziert.append(incremental)
vs = types.ModuleType("backend.tools.vector_store")
vs.release_memory_to_os = lambda: None
tools = types.ModuleType("backend.tools")
tools.__path__ = []
sys.modules.update({"backend.tools": tools, "backend.tools.knowledge": kn, "backend.tools.vector_store": vs})
MOUNTS = [{"source": "//srv/eins", "type": "smb", "username": "leser"},
          {"source": "//srv/zwei", "type": "smb", "username": "leser"},
          {"source": "//srv/getrennt", "type": "smb", "auto_mount": False},
          {"source": "//srv/drei", "type": "smb", "username": "leser"}]


class Punkt:
    def __init__(self, i):
        self.i = i

    def __str__(self):
        return f"/mnt/rag/share_{self.i}"

    def is_mount(self):
        return False


def haken_lauf(warte_s=3.0):
    """Haken ausfuehren; nur die Wartezeiten sind verkuerzt."""
    neu_indiziert.clear()
    ns = {"_get_mounts_config": lambda: [dict(m) for m in MOUNTS], "_mount_path": lambda i, m=None: Punkt(i),
          "_mc_kennwort": lambda m: "geheim-probe", "asyncio": asyncio, "print": print}
    exec(compile(ast.Module(body=[haken[0]], type_ignores=[]), str(MAIN), "exec"), ns)
    echt_wartend, echt_schlaf = bc.call_wartend, asyncio.sleep

    async def kurz(op, args=None, **kw):
        kw.update(warte_s=warte_s, schritt_s=0.05)
        return await echt_wartend(op, args, **kw)

    async def schlaf(s, *a):
        return await echt_schlaf(0 if s >= 5 else s, *a)
    aus = io.StringIO()
    bc.call_wartend, asyncio.sleep = kurz, schlaf
    try:
        with contextlib.redirect_stdout(aus):
            asyncio.run(asyncio.wait_for(ns["_auto_remount_shares"](), 30))
    finally:
        bc.call_wartend, asyncio.sleep = echt_wartend, echt_schlaf
    return aus.getvalue()


def ziele(b):
    return [q["args"]["source"] for q in b.anfragen if q["op"] == "mount_share"]


b = Broker("haken_spaet", nach_s=0.5)
aus = haken_lauf()
check("spaeter Broker: alle drei eingehaengt, je ein Auftrag", ziele(b) == ["//srv/eins", "//srv/zwei", "//srv/drei"], (ziele(b), aus))
check("manuell getrennte Freigabe bleibt aus", "//srv/getrennt" not in ziele(b))
check("danach nur ergaenzend indiziert", neu_indiziert == [True], neu_indiziert)
b = Broker("haken_kennwort", antwort=lambda q: {"ok": False, "decision": "allowed", "rc": 32, "stderr": "error(13)"}
           if q["args"]["source"].endswith("eins") else {"ok": True, "decision": "allowed", "rc": 0})
aus = haken_lauf()
check("abgelehnte Freigabe genau einmal versucht, die uebrigen laufen weiter",
      ziele(b) == ["//srv/eins", "//srv/zwei", "//srv/drei"] and "fehlgeschlagen (//srv/eins)" in aus, (ziele(b), aus))
bc.SOCKET_PATH = str(SK / "nie2.sock")
t = time.monotonic()
aus = haken_lauf(warte_s=0.6)
t = time.monotonic() - t
check("ohne Broker: nach einer Frist Schluss, mit Meldung", "unerreichbar" in aus and aus.count("Auto-Mount") == 1 and t < 1.5, (round(t, 2), aus))
check("kein Kennwort in der Ausgabe", "geheim-probe" not in aus)

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.stdout.flush()
os._exit(1 if FAIL else 0)
