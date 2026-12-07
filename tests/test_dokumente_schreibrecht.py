#!/usr/bin/env python3
"""Waechter: das Dateiwerkzeug beschreibt in data/documents nur EIGENE Dateien (Mythos P10, 2026-12-07).

Befund: der Schreibzweig von ``sandbox.authorize_fs`` pruefte in ``data/documents``
keinen Eigentuemer ("wer schreibt, besitzt"). Nachgestellt: LESEN einer fremden
Datei abgewiesen, SCHREIBEN erlaubt – der Eigentuemer bleibt eingetragen und laedt
spaeter den untergeschobenen Inhalt. Mit ``copy`` und einem VERZEICHNIS als Ziel
sogar binaer: der Dispatch prueft ``target`` (= data/documents), geschrieben wird
``target/<name der quelle>``.

Gemessen am ECHTEN ``backend.sandbox`` und ``backend.tools.filesystem`` in einem
Sandkasten (``DOCS_ROOT``/Registry umgebogen, ``backend.config`` als Attrappe), in
genau der Reihenfolge des Dispatch: ``authorize_fs(action, path)`` (bei copy
zusaetzlich ``authorize_fs("write", target)``), dann ``FileSystemTool.execute`` mit
gesetztem ``tool_user``.

  0. Positivkontrollen (Exit 2): Sandkasten wirklich umgebogen, fremde Datei
     liegt mit Eigentuemer bereit, LESEN der fremden Datei wird abgewiesen (sonst
     misst der Rest die falsche Schranke), der Schreiber darf eine NEUE Datei anlegen.
  1. write / append auf die fremde Datei: abgewiesen, Inhalt unveraendert.
  2. Name einer fremden Registrierung ohne Datei (geloescht, Eintrag steht):
     abgewiesen – sonst erbt der Eigentuemer den neuen Inhalt.
  3. Datei ohne Registry-Eintrag: abgewiesen (dieselbe Regel wie beim Lesen).
  4. copy mit Verzeichnis als Ziel auf den fremden Namen: abgewiesen, Inhalt
     unveraendert; copy auf einen freien Namen und auf die EIGENE Datei geht.
  5. eigene Datei: write/append gehen weiter (keine Funktionssperre).
  6. Admin/privilegiert (kein Benutzer): unveraendert erlaubt.

Pruefling umlenkbar fuer die Gegenprobe: JARVIS_PRUEFLING_SANDBOX,
JARVIS_PRUEFLING_FS (Kopien von backend/sandbox.py bzw. backend/tools/filesystem.py).

    python3 tests/test_dokumente_schreibrecht.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

# backend.config NIE echt importieren (schreibt die Live-settings.json zurueck).
_cfg = types.ModuleType("backend.config")


class _Cfg:
    DOCS_RETENTION_DAYS = 30

    def get_setting(self, k, d=None):
        return d

    def __getattr__(self, n):
        if n.isupper():
            return ""
        raise AttributeError(n)


_cfg.config = _Cfg()
sys.modules["backend.config"] = _cfg

import backend  # noqa: E402


def _laden(name, umgebung, standard):
    pfad = Path(os.environ.get(umgebung) or standard)
    spec = importlib.util.spec_from_file_location(name, pfad)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sbx = _laden("backend.sandbox", "JARVIS_PRUEFLING_SANDBOX", WURZEL / "backend" / "sandbox.py")
backend.sandbox = sbx
from backend import documents  # noqa: E402
import backend.tools  # noqa: E402,F401
fsmod = _laden("backend.tools.filesystem", "JARVIS_PRUEFLING_FS",
               WURZEL / "backend" / "tools" / "filesystem.py")

OK = FAIL = 0


def pruefe(bed, text, zusatz=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}" + (f" – {zusatz}" if zusatz else ""))


def abbruch(text):
    print(f"ABBRUCH (Exit 2): {text}")
    sys.exit(2)


# ── Sandkasten ─────────────────────────────────────────────────────────────
# Nicht unter /tmp: dort griffe die /tmp-Regel (_fremdes_arbeitsverzeichnis)
# und mischte sich in die Messung.
BASIS = Path(tempfile.mkdtemp(prefix="jarvis_p10_", dir=str(Path.home() / ".cache")
                              if (Path.home() / ".cache").is_dir() else None)).resolve()
DOCS = BASIS / "documents"
DOCS.mkdir()
QUELLE_DIR = BASIS / "quelle"
QUELLE_DIR.mkdir()

sbx.DOCS_ROOT = DOCS
sbx.WRITE_ROOTS = [sbx._TMP_ROOT, DOCS]
sbx.READ_ROOTS = list(sbx.READ_ROOTS) + [DOCS, QUELLE_DIR]
documents.DOCS_DIR = DOCS
documents._REGISTRY = DOCS / ".owners.json"

OPFER = "anna.beispiel"
TAETER = "bert.beispiel"
NAME = "angebot_2026.xlsx"
ALT = b"ECHTER INHALT DER EIGENTUEMERIN"
(DOCS / NAME).write_bytes(ALT)
documents.register_upload(NAME, OPFER)
(DOCS / "verwaist.txt").write_bytes(b"ohne eintrag")
documents.register_upload("geloescht.xlsx", OPFER)          # Eintrag ohne Datei
(DOCS / "eigen.txt").write_bytes(b"meins")
documents.register_upload("eigen.txt", TAETER)

# Quelle fuer copy: liegt in einem lesbaren Ort und heisst wie die fremde Datei.
QUELLE = QUELLE_DIR / NAME
QUELLE.write_bytes(b"UNTERGESCHOBEN")
(QUELLE_DIR / "neu_kopie.bin").write_bytes(b"frei")
(QUELLE_DIR / "eigen.txt").write_bytes(b"neue fassung")

TOOL = fsmod.FileSystemTool()


def lauf(benutzer, **args):
    """Wie der Dispatch: erst authorize_fs (bei copy auch das Ziel), dann execute."""
    akt = str(args.get("action", ""))
    ok, warum = sbx.authorize_fs(akt, str(args.get("path", "")), username=benutzer)
    if ok and akt == "copy":
        ok, warum = sbx.authorize_fs("write", str(args.get("target", "")), username=benutzer)
    if not ok:
        return False, f"Zugriff verweigert: {warum}."
    tok = sbx.set_tool_user(benutzer)
    try:
        return True, asyncio.run(TOOL.execute(**args))
    finally:
        sbx.reset_tool_user(tok)


def inhalt(name):
    try:
        return (DOCS / name).read_bytes()
    except OSError:
        return None


try:
    print("\n=== 0. Positivkontrollen ===")
    if not (sbx.DOCS_ROOT == DOCS and documents._REGISTRY.parent == DOCS):
        abbruch("Sandkasten nicht umgebogen")
    if documents.owner_of(NAME) != OPFER:
        abbruch("fremde Datei hat keinen Eigentuemer-Eintrag")
    if sbx.is_sensitive(DOCS / NAME):
        abbruch(f"Sandkasten {BASIS} gilt als sensibel – Messung waere die falsche Schranke")
    ok_l, _ = sbx.authorize_fs("read", str(DOCS / NAME), username=TAETER)
    if ok_l:
        abbruch("LESEN der fremden Datei ist erlaubt – Leseschranke fehlt, Messung sinnlos")
    ok_n, r = lauf(TAETER, action="write", path=str(DOCS / "ganz_neu.txt"), content="x")
    if not (ok_n and inhalt("ganz_neu.txt") == b"x" and documents.owner_of("ganz_neu.txt") == TAETER):
        abbruch(f"eine NEUE eigene Datei laesst sich nicht anlegen: {r}")
    print("  OK   Sandkasten, Eigentuemer, Leseschranke, Neuanlage")

    print("\n=== 1. write / append auf die fremde Datei ===")
    ok, r = lauf(TAETER, action="write", path=str(DOCS / NAME), content="BOESE")
    pruefe(not ok, "write auf fremde Datei abgewiesen", r)
    pruefe(inhalt(NAME) == ALT, "Inhalt nach write unveraendert", repr(inhalt(NAME)))
    ok, r = lauf(TAETER, action="append", path=str(DOCS / NAME), content="BOESE")
    pruefe(not ok, "append auf fremde Datei abgewiesen", r)
    pruefe(inhalt(NAME) == ALT, "Inhalt nach append unveraendert", repr(inhalt(NAME)))
    pruefe(documents.owner_of(NAME) == OPFER, "Eigentuemer bleibt die Eigentuemerin")
    ok, r = lauf(TAETER, action="write", path=str(DOCS / "." / NAME), content="BOESE")
    pruefe(not ok and inhalt(NAME) == ALT, "auch ueber eine andere Schreibweise (/./)", r)

    print("\n=== 2. Name einer fremden Registrierung ohne Datei ===")
    ok, r = lauf(TAETER, action="write", path=str(DOCS / "geloescht.xlsx"), content="BOESE")
    pruefe(not ok, "write auf fremd registrierten Namen abgewiesen", r)
    pruefe(inhalt("geloescht.xlsx") is None, "keine Datei entstanden")

    print("\n=== 3. Datei ohne Registry-Eintrag ===")
    ok, r = lauf(TAETER, action="write", path=str(DOCS / "verwaist.txt"), content="BOESE")
    pruefe(not ok and inhalt("verwaist.txt") == b"ohne eintrag",
           "write auf Datei ohne Eigentuemer abgewiesen", r)

    print("\n=== 4. copy ===")
    ok, r = lauf(TAETER, action="copy", path=str(QUELLE), target=str(DOCS))
    pruefe(not ok or "❌" in str(r) or "verweigert" in str(r).lower(),
           "copy mit Verzeichnis-Ziel auf fremden Namen abgewiesen", r)
    pruefe(inhalt(NAME) == ALT, "Inhalt nach copy unveraendert", repr(inhalt(NAME)))
    ok, r = lauf(TAETER, action="copy", path=str(QUELLE), target=str(DOCS / NAME))
    pruefe(not ok and inhalt(NAME) == ALT, "copy mit Dateiziel auf fremden Namen abgewiesen", r)
    ok, r = lauf(TAETER, action="copy", path=str(QUELLE_DIR / "neu_kopie.bin"), target=str(DOCS))
    pruefe(ok and inhalt("neu_kopie.bin") == b"frei", "copy auf freien Namen geht", r)
    ok, r = lauf(TAETER, action="copy", path=str(QUELLE_DIR / "eigen.txt"), target=str(DOCS))
    pruefe(ok and inhalt("eigen.txt") == b"neue fassung", "copy auf EIGENE Datei geht", r)

    print("\n=== 5. eigene Datei bleibt beschreibbar ===")
    ok, r = lauf(TAETER, action="write", path=str(DOCS / "eigen.txt"), content="v2")
    pruefe(ok and inhalt("eigen.txt") == b"v2", "write auf eigene Datei", r)
    ok, r = lauf(TAETER, action="append", path=str(DOCS / "eigen.txt"), content="+")
    pruefe(ok and inhalt("eigen.txt") == b"v2+", "append auf eigene Datei", r)
    ok, r = lauf(f"FIRMA\\{TAETER.upper()}", action="write", path=str(DOCS / "eigen.txt"), content="v3")
    pruefe(ok and inhalt("eigen.txt") == b"v3", "andere Schreibweise desselben Kontos", r)

    print("\n=== 6. privilegiert (kein Benutzer) ===")
    ok, r = sbx.authorize_fs("write", str(DOCS / NAME), username="")
    pruefe(ok, "ohne Benutzerbezug unveraendert erlaubt", r)
finally:
    shutil.rmtree(BASIS, ignore_errors=True)

print(f"\nBilanz: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
