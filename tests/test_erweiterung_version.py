#!/usr/bin/env python3
"""Waechter: die ausgelieferte Version der Browser-Erweiterung sinkt nie
(backend/broker/erweiterung.py, Befund Niedrig 1 vom 2026-12-20).

Anlass: ``jarvis-rueckweg zurueck`` setzt den Code (und damit
``browser-addon/manifest.json``) auf einen alten Stand. Der Broker baut danach
aus seiner neuen Kopie; der Stand unter /var/lib/jarvis-erweiterung bleibt. Mit
dem alten Stamm der Quelle entstand ``x.y.(z-1).(N+1)`` – kleiner als das schon
ausgelieferte ``x.y.z.N``. Chrome und Edge holen ein Update nur bei HOEHERER
Version: die Browser blieben auf dem alten Paket stehen.

Zusagen:
  [1] Rueckweg auf einen aelteren Stamm: neues Paket, Version > der vorigen.
  [2] Wieder vorwaerts auf den frueheren Stamm: Version > der vorigen
      (nicht ``x.y.z.1``).
  [3] Ein wirklich hoeherer Stamm beginnt weiter bei 1 (Q14 bleibt).
  [4] Gleicher Inhalt nach dem Rueckweg: kein neues Paket, Version bleibt.
  [5] Der Merker (Stand) liegt ausserhalb von data/ und wird vom Rueckweg nicht
      angefasst – auch ``--mit-daten`` legt ihn nicht zurueck.

Vergleich der Versionen hier UNABHAENGIG vom Pruefling (Teile als Zahlen, wie
Chrome). Pruefling austauschbar ueber JARVIS_ERW_PRUEFLING / JARVIS_RW_PRUEFLING
(Gegenprobe tests/gegen_erweiterung_version.py).
Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
"""
import ast
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

P_ERW = Path(os.environ.get("JARVIS_ERW_PRUEFLING") or ROOT / "backend/broker/erweiterung.py")
P_RW = Path(os.environ.get("JARVIS_RW_PRUEFLING") or ROOT / "backend/broker/rueckweg.py")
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


def vt(v):
    """Chrome-Vergleich: Teile als Zahlen. Unlesbar -> None (faellt in jedem Vergleich durch)."""
    try:
        t = tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return None
    return t if 1 <= len(t) <= 4 else None


def groesser(a, b):
    ta, tb = vt(a), vt(b)
    return ta is not None and tb is not None and ta > tb


if not shutil.which("openssl"):
    abbruch("openssl fehlt")
for p in (P_ERW, P_RW, ROOT / "browser-addon/manifest.json"):
    if not p.is_file():
        abbruch(f"fehlt: {p}")

SK = Path(tempfile.mkdtemp(prefix="jv_erw_version_"))
W = SK / "wurzel"
(W / "etc/jarvis").mkdir(parents=True)
(W / "var/lib").mkdir(parents=True)
QUELLE = SK / "browser-addon"
shutil.copytree(ROOT / "browser-addon", QUELLE)
os.environ.update({"JARVIS_ERWEITERUNG_WURZEL": str(W), "PYTHONDONTWRITEBYTECODE": "1"})

# backend.config nie echt laden (schriebe die Live-settings.json zurueck)
import types  # noqa: E402
sys.modules.setdefault("backend.config", types.ModuleType("backend.config"))

import backend.broker  # noqa: E402

spec = importlib.util.spec_from_file_location("backend.broker.erweiterung", P_ERW)
E = importlib.util.module_from_spec(spec)
sys.modules["backend.broker.erweiterung"] = E
spec.loader.exec_module(E)
E.QUELLE = QUELLE
if E.W != str(W):
    abbruch("Sandkasten undicht: Wurzel des Prueflings")
STAND = W / E.STAND.lstrip("/")
MANIFEST = QUELLE / "manifest.json"
BASIS, JIRA = "https://jarvis.beispiel.de", "https://jira.beispiel.de"


def version():
    return json.loads(STAND.read_text()).get("version")


def stamm_setzen(stamm, popup_zusatz=""):
    """Simuliert den Rueckweg: andere Fassung der Quelle (Stamm + Inhalt)."""
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    m["version"] = stamm
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    orig = (ROOT / "browser-addon/popup.js").read_text(encoding="utf-8")
    (QUELLE / "popup.js").write_text(orig + popup_zusatz, encoding="utf-8")


# ── Positivkontrollen ──────────────────────────────────────────────────────
print("[0] Positivkontrollen")
check("Vergleich: alter Stamm mit hoeherer Nummer ist KLEINER", groesser("0.13.1.6", "0.13.0.7")
      and not groesser("0.13.0.7", "0.13.1.6") and not groesser("x", "1"))
r = E.einrichten(BASIS, JIRA)
if not r.get("ok"):
    abbruch(f"Einrichten im Sandkasten scheitert: {r}")
stamm_setzen("3.4.5")
for i, marke in enumerate(("Contoso", "Fabrikam", "Contoso Neu")):
    r = E.bauen(marke, "", {})
    if not r.get("ok") or r.get("neu") is not True:
        abbruch(f"Paketbau im Sandkasten scheitert: {r}")
v_a = version()
check("Ausgangslage: Stand A = 3.4.5.3", v_a == "3.4.5.3", v_a)

# ── [1] Rueckweg auf aelteren Stamm ────────────────────────────────────────
print("[1] Rueckweg auf einen aelteren Stand der Quelle")
stamm_setzen("3.4.4", "\n// alter Stand\n")
r = E.bauen("Contoso Neu", "", {})
v_b = version()
check("Positivkontrolle: der alte Stand baut wirklich neu", r.get("ok") is True and r.get("neu") is True, r)
check("Positivkontrolle: Quelle traegt jetzt einen kleineren Stamm", groesser(v_a, "3.4.4"))
check("Version nach dem Rueckweg > vorher ausgelieferte", groesser(v_b, v_a), (v_a, v_b))
check("Antwort nennt dieselbe Version wie der Stand", r.get("version") == v_b, (r.get("version"), v_b))

stamm_setzen("3.3.9", "\n// noch aelter\n")
r = E.bauen("Contoso Neu", "", {})
v_c = version()
check("zweiter Rueckweg, noch aelter: Version steigt weiter", r.get("neu") is True and groesser(v_c, v_b), (v_b, v_c))

# ── [4] gleicher Inhalt ────────────────────────────────────────────────────
print("[4] Gleicher Inhalt nach dem Rueckweg")
r = E.bauen("Contoso Neu", "", {})
check("kein neues Paket, Version bleibt", r.get("neu") is False and version() == v_c, (r, version()))

# ── [2] wieder vorwaerts ───────────────────────────────────────────────────
print("[2] Wieder vorwaerts auf den frueheren Stamm")
stamm_setzen("3.4.5")
r = E.bauen("Contoso Neu", "", {})
v_d = version()
check("Version > der zuletzt ausgelieferten (nicht 3.4.5.1)", r.get("neu") is True and groesser(v_d, v_c)
      and groesser(v_d, v_a), (v_c, v_d))

# ── [3] hoeherer Stamm ─────────────────────────────────────────────────────
print("[3] Wirklich hoeherer Stamm")
stamm_setzen("3.5.0", "\n// neue Fassung\n")
r = E.bauen("Contoso Neu", "", {})
v_e = version()
check("hoeherer Stamm beginnt bei 1 und ist groesser", v_e == "3.5.0.1" and groesser(v_e, v_d), (v_d, v_e))
check("Nummer im Stand passt zur Version", json.loads(STAND.read_text()).get("nummer") == 1)

# ── [5] Merker ausserhalb des Rueckwegs ────────────────────────────────────
print("[5] Merker ausserhalb des Rueckwegs")
konst = {k.value for k in ast.walk(ast.parse(P_RW.read_text(encoding="utf-8")))
         if isinstance(k, ast.Constant) and isinstance(k.value, str)}
if not any("/var/lib/jarvis-rueckweg" in k for k in konst):
    abbruch("Positivkontrolle: Ablagepfad des Rueckwegs nicht im Syntaxbaum gefunden")
check("Stand liegt unter /var/lib, nicht in data/ oder im Code",
      E.ZUSTAND_DIR.startswith("/var/lib/") and "/opt/jarvis" not in E.STAND and "data/" not in E.STAND, E.STAND)
check("Rueckweg nennt den Zustand der Erweiterung nirgends",
      not any("jarvis-erweiterung" in k for k in konst), [k for k in konst if "jarvis-erweiterung" in k])

shutil.rmtree(SK, ignore_errors=True)
print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
