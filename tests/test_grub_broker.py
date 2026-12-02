#!/usr/bin/env python3
"""Waechter: GRUB-Kennwort aus der Oberflaeche (backend/broker/grub.py, meta.py, main.py).

Zusagen:
  [1] Der Broker ERZEUGT das Kennwort: 20 Zeichen, jedes Mal anders, nur Zeichen, die
      das Skript annimmt; es gehoert wirklich zur eingerichteten grub.cfg.
  [2] Setzen und Entfernen nur mit Freigabe-Code. Ohne Code aendert sich nichts.
  [3] Das Kennwort steht NUR in der Antwort: nicht im Audit, in keiner Datei, in keinem
      Aufruf. Ein gescheiterter Versuch liefert keines und laesst den alten Schutz stehen.
  [4] Status: nicht verfuegbar / aus / geschuetzt / eingerichtet, aber unwirksam.
  [5] Endpunkt (am Syntaxbaum aus main.py geschnitten): Admin-Schranke, no-store, das
      Kennwort nur bei gelungenem Setzen, der Grund eines falschen Codes kommt durch.
  [6] AIDE: beide Dateien stehen im Register der eigenen Broker-Schreibungen.

Das echte deploy/security/grub_kennwort.sh laeuft im Sandkasten. Gegenprobe:
JARVIS_GRUBPY_PRUEFLING / JARVIS_META_PRUEFLING / JARVIS_MAIN_PRUEFLING.
Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import asyncio
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
GRUBPY = Path(os.environ.get("JARVIS_GRUBPY_PRUEFLING") or ROOT / "backend" / "broker" / "grub.py")
META = Path(os.environ.get("JARVIS_META_PRUEFLING") or ROOT / "backend" / "broker" / "meta.py")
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


for w in ("grub-mkpasswd-pbkdf2", "grub-script-check"):
    if not shutil.which(w, path="/usr/bin:/usr/sbin:/bin:/sbin"):
        abbruch(f"{w} fehlt")
SK = Path(tempfile.mkdtemp(prefix="jv_grubbr_"))
BIN, GRUB_D, CFG, LOG = SK / "bin", SK / "grub.d", SK / "boot" / "grub.cfg", SK / "aufrufe.log"
for p in (BIN, GRUB_D, CFG.parent, SK / "etc"):
    p.mkdir(parents=True)
LINUX = '''#!/bin/sh
echo "menuentry 'Debian GNU/Linux' \\$menuentry_id_option 'gnulinux-simple-x' {"
echo "	echo Start"
echo "}"
'''
(GRUB_D / "10_linux").write_text(LINUX)
(GRUB_D / "10_linux").chmod(0o755)
(BIN / "grub-mkconfig").write_text(f'''#!/bin/sh
echo "grub-mkconfig $*" >> "{LOG}"
[ -f "{SK}/kaputt" ] && exit 1
: > "$2"
for i in "{GRUB_D}"/*; do
  [ -x "$i" ] && {{ echo "### BEGIN /etc/grub.d/$(basename "$i") ###"; "$i"; echo "### END /etc/grub.d/$(basename "$i") ###"; }} >> "$2" 2>/dev/null
done
chmod 600 "$2"; grub-script-check "$2"
''')
(BIN / "grub-mkpasswd-pbkdf2").write_text(f'#!/bin/sh\necho "grub-mkpasswd-pbkdf2 $*" >> "{LOG}"\nexec /usr/bin/grub-mkpasswd-pbkdf2 "$@"\n')
for p in BIN.iterdir():
    p.chmod(0o755)
os.environ.update({
    "PATH": f"{BIN}:/usr/bin:/usr/sbin:/bin:/sbin", "JARVIS_GRUB_D": str(GRUB_D), "JARVIS_GRUB_CFG": str(CFG), "JARVIS_GRUB_TEST": "1",
    "JARVIS_BROKER_FREIGABE_KEY": str(SK / "etc" / "freigabe.key"), "JARVIS_BROKER_FREIGABE_STATE": str(SK / "etc" / "freigabe.state"),
    "JARVIS_BROKER_POLICY": str(SK / "etc" / "policy.json"), "JARVIS_BROKER_AUDIT": str(SK / "audit.jsonl"),
    "JARVIS_AIDE_WURZEL": str(SK / "aide")})
subprocess.run([str(BIN / "grub-mkconfig"), "-o", str(CFG)], check=True)


def laden(name, pfad):
    sp = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


gr = laden("backend.broker.grub", GRUBPY)
import backend.broker as paket  # noqa: E402
paket.grub = gr
meta = laden("backend.broker.meta", META)
freigabe = importlib.import_module("backend.broker.freigabe")
from backend import eigene_dateien  # noqa: E402
if not str(gr.DATEI).startswith(str(SK)) or not str(freigabe.SCHLUESSEL).startswith(str(SK)) or not gr.SKRIPT.is_file():
    abbruch("Pfad zeigt aus dem Sandkasten oder das Skript fehlt")


def passt(pw):
    m = re.search(r"grub\.pbkdf2\.sha512\.(\d+)\.([0-9A-F]+)\.([0-9A-F]+)", CFG.read_text())
    if not m or not pw:
        return False
    w = bytes.fromhex(m.group(3))
    return hashlib.pbkdf2_hmac("sha512", pw.encode(), bytes.fromhex(m.group(2)), int(m.group(1)), len(w)) == w


def spuren():
    return "".join(p.read_text(errors="replace") for p in SK.rglob("*") if p.is_file())


freigabe.einrichten()
schluessel = freigabe._lade()


def op(aktion, code=True):
    args = {"aktion": aktion, "by": "admin"}
    if code is True:
        freigabe.ZUSTAND.unlink(missing_ok=True)
        args["nachweis"] = freigabe._code(schluessel, int(time.time() // freigabe.SCHRITT_S))
    elif code:
        args["nachweis"] = code
    return meta.behandeln("broker.grub", args)


print("[2] Freigabe-Code")
vor = CFG.read_bytes()
for a in ("setzen", "entfernen"):
    r = op(a, None)
    check(f"{a} ohne Code: abgewiesen, nichts geaendert", r.get("grund") == "nachweis_fehlt" and "kennwort" not in r
          and CFG.read_bytes() == vor and not gr.DATEI.exists(), r)
r = op("setzen", "000000")
check("setzen mit falschem Code: abgewiesen", r.get("ok") is False and r.get("grund") and not gr.DATEI.exists(), r)
check("unbekannte Aktion: abgewiesen", op("irgendwas").get("ok") is False)
st = meta.behandeln("broker.grub_status", {})
check("Status braucht keinen Code: verfuegbar, aus", st.get("ok") and st["verfuegbar"] and not st["eingerichtet"] and not st["geschuetzt"], st)

print("[1] Setzen")
r = op("setzen")
pw = r.get("kennwort") or ""
check("gelingt, Benutzer und Kennwort in der Antwort", r.get("ok") is True and r.get("benutzer") == "grubadmin" and len(pw) == 20, {k: v for k, v in r.items() if k != "kennwort"})
check("Kennwort gehoert zur eingerichteten grub.cfg", passt(pw))
check("Zeichen: keine, die auf der GRUB-Tastatur woanders liegen oder verwechselt werden",
      bool(re.fullmatch(r"[a-xA-X0-9]+", gr.ZEICHEN)) and not set("lIoO01yzYZ") & set(gr.ZEICHEN) and len(set(gr.ZEICHEN)) == len(gr.ZEICHEN) >= 50, gr.ZEICHEN)
r2 = op("setzen")
pw2 = r2.get("kennwort") or ""
check("jedes Mal ein anderes, das alte gilt nicht mehr", len(pw2) == 20 and pw2 != pw and passt(pw2) and not passt(pw))

print("[3] Kein Kennwort ausserhalb der Antwort")
alles = spuren()
check("in keiner Datei, keinem Aufruf, keinem Audit", bool(pw) and pw not in alles and pw2 not in alles)
audit = [json.loads(z) for z in (SK / "audit.jsonl").read_text().splitlines() if z.strip()]
check("Audit nennt Setzen und Abweisung", {("broker.grub:setzen", "executed"), ("broker.grub:setzen", "abgewiesen")}
      <= {(e.get("key"), e.get("decision")) for e in audit}, audit[-3:])
(SK / "kaputt").write_text("")
vor, vor_d = CFG.read_bytes(), gr.DATEI.read_bytes()
r = op("setzen")
check("gescheitert: kein Kennwort in der Antwort, Grund genannt", r.get("ok") is False and "kennwort" not in r and "grub-mkconfig" in r.get("meldung", ""), r)
check("gescheitert: das bisherige gilt weiter", CFG.read_bytes() == vor and gr.DATEI.read_bytes() == vor_d and passt(pw2))
(SK / "kaputt").unlink()

print("[4] Status")
st = gr.status()
check("geschuetzt, mit Zeitpunkt, ohne Hinweise", st["geschuetzt"] and st["eingerichtet"] and abs(st["seit"] - time.time()) < 120 and st["hinweise"] == [], st)
CFG.write_text(LINUX)
st = gr.status()
check("eingerichtet, aber unwirksam: nicht geschuetzt, Grund genannt", st["eingerichtet"] and not st["geschuetzt"] and st["hinweise"], st)
r = op("entfernen")
st = gr.status()
check("entfernen: aus", r.get("ok") is True and not st["eingerichtet"] and not st["geschuetzt"] and "superusers" not in CFG.read_text(), (r, st))
(BIN / "grub-mkconfig").rename(BIN / "weg")
pfad = os.environ["PATH"]
os.environ["PATH"] = str(BIN)
st = gr.status()
os.environ["PATH"] = pfad
(BIN / "weg").rename(BIN / "grub-mkconfig")
check("ohne GRUB-Werkzeuge: nicht verfuegbar", st["verfuegbar"] is False and st["geschuetzt"] is False, st)

print("[5] Endpunkte")
baum = ast.parse(MAIN.read_text(encoding="utf-8"))
fn = {k.name: k for k in baum.body if isinstance(k, ast.AsyncFunctionDef) and k.name in ("broker_grub", "broker_grub_status")}
if len(fn) != 2:
    abbruch("Endpunkte fehlen in main.py")
for n, k in fn.items():
    dep = [a.value.args[0].id for a in [types.SimpleNamespace(value=d) for d in k.args.defaults] if isinstance(a.value, ast.Call) and a.value.args]
    check(f"{n}: nur fuer Admins", dep == ["require_local_auth"], dep)


class Antwort:
    def __init__(self, inhalt, status_code=200, headers=None):
        self.inhalt, self.status, self.headers = inhalt, status_code, headers or {}


ruf = []


def endpunkt(body, antwort):
    import backend
    bc = types.ModuleType("backend.broker_client")

    async def call(o, args=None, *, user="", timeout=0, stream_cb=None):
        ruf.append((o, args))
        return dict(antwort)
    bc.call = call
    sys.modules["backend.broker_client"] = bc
    backend.broker_client = bc

    async def _json(_r):
        return body
    k = ast.AsyncFunctionDef(**{f: getattr(fn["broker_grub"], f) for f in fn["broker_grub"]._fields})
    k.decorator_list, k.args = [], ast.arguments(posonlyargs=[], args=[ast.arg("request"), ast.arg("user")], kwonlyargs=[], kw_defaults=[], defaults=[])
    ns = {"JSONResponse": Antwort, "_json_objekt": _json}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[k], type_ignores=[])), "main", "exec"), ns)
    return asyncio.run(ns["broker_grub"](None, "admin"))


a = endpunkt({"aktion": "setzen", "nachweis": "123456", "kennwort": "eigenes"}, {"ok": True, "benutzer": "grubadmin", "kennwort": "ABC", "meldung": "x"})
check("Setzen: Kennwort in der Antwort, no-store", a.status == 200 and a.inhalt.get("kennwort") == "ABC" and "no-store" in a.headers.get("Cache-Control", ""), (a.inhalt, a.headers))
check("an den Broker gehen nur Aktion, Benutzer und Code", ruf[-1] == ("broker.grub", {"aktion": "setzen", "by": "admin", "nachweis": "123456"}), ruf[-1])
a = endpunkt({"aktion": "entfernen", "nachweis": "1"}, {"ok": True, "kennwort": "ABC"})
check("Entfernen liefert nie ein Kennwort", "kennwort" not in a.inhalt, a.inhalt)
a = endpunkt({"aktion": "setzen"}, {"ok": False, "kennwort": "ABC", "meldung": "kaputt"})
check("Fehlschlag: 409 ohne Kennwort", a.status == 409 and "kennwort" not in a.inhalt and a.inhalt["meldung"] == "kaputt", a.inhalt)
a = endpunkt({"aktion": "setzen"}, {"ok": False, "grund": "nachweis_falsch", "error": "e"})
check("falscher Code: 403 mit Grund", a.status == 403 and a.inhalt.get("grund") == "nachweis_falsch", a.inhalt)
n = len(ruf)
a = endpunkt({"aktion": "lesen"}, {"ok": True})
check("unbekannte Aktion: 400, Broker nicht gefragt", a.status == 400 and len(ruf) == n)

print("[6] AIDE-Register")
check("Quelldatei und grub.cfg stehen in eigene_dateien.PFADE", {"/etc/grub.d/01_jarvis_kennwort", "/boot/grub/grub.cfg"} <= set(eigene_dateien.PFADE))

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
