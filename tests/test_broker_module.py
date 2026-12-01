#!/usr/bin/env python3
"""Waechter: welche Aenderung startet beim Update den Root-Broker neu?

Bis 2026-12-01 entschied das eine GEPFLEGTE Liste (``_BROKER_PFADE`` in
backend/update_manager.py) – und ihr fehlten 13 Module, die der Broker direkt
importiert, darunter ``lauf_tmp.py`` (daraus baut er die Wurzel jedes
Shell-Laufs; so lief 82669d49 auf ECHT ohne wirksame Shell-Wurzel). Seitdem
leitet ``_broker_module`` die Menge aus den Importen ab:

  1. alles, was backend/broker/*.py importiert (jede Ebene),
  2. davon die Importe in Funktionen, eine Ebene tief,
  3. fuer alles Weitere nur Importe auf Modulebene (transitiv).

AUSGEFUEHRT, nicht gelesen:
  [1] an einem synthetischen Baum, in dem JEDE Stufe genau einen Fall hat –
      und je einen Fall, der NICHT dazugehoeren darf
  [2] am echten Baum: die 13 frueher fehlenden Module sind drin, main.py nicht
  [3] _broker_betroffen mit einer git-Attrappe in echter Signatur, fail-closed

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
OK = FAIL = 0


def pruefe(name, bedingung, info=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  \033[32m✓\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {name}" + (f" – {info}" if info else ""))


def abbruch(grund):
    print(f"\033[31mABBRUCH:\033[0m {grund}")
    sys.exit(2)


SRC = (ROOT / "backend" / "update_manager.py").read_text(encoding="utf-8")
BAUM = ast.parse(SRC)
NAMEN = {"_BROKER_PFADE", "_broker_module", "_broker_ausloeser", "_broker_betroffen"}
teile = [n for n in BAUM.body if (isinstance(n, ast.FunctionDef) and n.name in NAMEN)
         or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in NAMEN for t in n.targets))]
gefunden = {getattr(n, "name", None) or n.targets[0].id for n in teile}
if gefunden != NAMEN:
    abbruch(f"in update_manager.py fehlt: {sorted(NAMEN - gefunden)}")
_git_aus = {"rc": 0, "out": ""}
NS = {"Path": Path, "PROJECT_ROOT": ROOT, "print": lambda *a, **k: None,
      # echte Signatur: _git(*args, timeout=20) -> (rc, stdout, stderr)
      "_git": lambda *a, timeout=20: (_git_aus["rc"], _git_aus["out"], "")}
exec(compile(ast.Module(body=teile, type_ignores=[]), "update_manager.py", "exec"), NS)
module = NS["_broker_module"]

# ── [1] synthetischer Baum ──────────────────────────────────────────────────
print("\033[1m[1] Regel an einem synthetischen Baum\033[0m")
with tempfile.TemporaryDirectory(prefix="broker_module_") as tmp:
    w = Path(tmp)

    def datei(rel, text):
        p = w / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    datei("backend/__init__.py", "")
    datei("backend/broker/__init__.py", "")
    datei("backend/tools/__init__.py", "")
    # Broker-Datei: ein Import auf Modulebene, einer in einer Funktion
    datei("backend/broker/ops.py",
          "from backend import oben\n"
          "from backend.broker import policy\n"
          "def op():\n    from backend import infunktion\n    from backend.tools import werkzeug\n")
    datei("backend/broker/policy.py", "")
    # Stufe 2: Funktions-Import eines direkt importierten Moduls -> dabei
    datei("backend/infunktion.py", "def f():\n    from backend import stufe2\n")
    # Stufe 3: Modulebene transitiv -> dabei; Funktions-Import tiefer -> NICHT
    datei("backend/stufe2.py", "import backend.modulebene\n")
    datei("backend/modulebene.py",
          "try:\n    from backend import im_try\nexcept ImportError:\n    pass\n"
          "def g():\n    from backend import zu_tief\n")
    datei("backend/im_try.py", "")
    datei("backend/zu_tief.py", "")
    datei("backend/oben.py", "class K:\n    def m(self):\n        from backend import in_methode\n")
    datei("backend/in_methode.py", "")
    datei("backend/tools/werkzeug.py", "")
    # Teilstring-Falle: broker_client liegt NICHT im Broker-Verzeichnis
    datei("backend/broker_client.py", "")
    datei("backend/broker/admin.py", "from backend import broker_client\n")
    datei("backend/unbeteiligt.py", "")

    m = module(w)
    pruefe("Positivkontrolle: ein direkt importiertes Modul ist dabei", "backend/oben.py" in m, sorted(m))
    pruefe("Stufe 1: Import IN einer Funktion der Broker-Datei", "backend/infunktion.py" in m)
    pruefe("Stufe 1: Unterpaket (backend.tools.werkzeug)", "backend/tools/werkzeug.py" in m)
    pruefe("Stufe 2: Funktions-Import eines direkt importierten Moduls", "backend/stufe2.py" in m)
    pruefe("Stufe 3: Modulebene transitiv (import backend.x)", "backend/modulebene.py" in m)
    pruefe("Stufe 3: Modulebene im try-Block", "backend/im_try.py" in m)
    pruefe("NICHT: Funktions-Import ab der dritten Ebene (sonst Explosion bis main.py)",
           "backend/zu_tief.py" not in m)
    pruefe("Stufe 2 gilt auch fuer Methoden eines direkt importierten Moduls",
           "backend/in_methode.py" in m)
    pruefe("broker_client.py zaehlt (Verzeichnis, nicht Teilstring)", "backend/broker_client.py" in m)
    pruefe("Broker-Dateien selbst stehen nicht doppelt drin (decken backend/broker/ ab)",
           not any(p.startswith("backend/broker/") for p in m))
    pruefe("Unbeteiligtes Modul nicht dabei", "backend/unbeteiligt.py" not in m)

# ── [2] echter Baum ─────────────────────────────────────────────────────────
print("\033[1m[2] Am echten Baum\033[0m")
echt = module(ROOT)
frueher_fehlend = {"lauf_tmp", "egress_guard", "desktop_control", "apt_upgrades", "paket_updates",
                   "sandbox_guard", "sandbox_grenzen", "mount_quelle", "geheimnis_tresor",
                   "url_geheimnis", "cve_apt", "auth_state_sperre", "tools/onenote"}
fehlt = sorted(n for n in frueher_fehlend if f"backend/{n}.py" not in echt)
pruefe("Positivkontrolle: die Menge ist nicht leer", len(echt) >= 10, str(len(echt)))
pruefe("die 13 frueher fehlenden Broker-Module sind drin", not fehlt, str(fehlt))
pruefe("main.py und agent.py sind NICHT drin (keine Explosion)",
       "backend/main.py" not in echt and "backend/agent.py" not in echt)
# Formel statt fester Zahl: hoechstens ein Viertel aller Backend-Module.
alle = len(list((ROOT / "backend").rglob("*.py")))
pruefe("Menge bleibt klein (hoechstens ein Viertel des Backends)", len(echt) * 4 <= alle,
       f"{len(echt)} von {alle}")
pruefe("jede Datei der Menge existiert", all((ROOT / p).is_file() for p in echt))

# ── [3] Update-Entscheidung ─────────────────────────────────────────────────
print("\033[1m[3] _broker_betroffen (git-Attrappe in echter Signatur)\033[0m")


def betroffen(dateien, rc=0):
    _git_aus.update(rc=rc, out="\n".join(dateien) + "\n")
    return NS["_broker_betroffen"]("abc123")


pruefe("Positivkontrolle: reine CSS-Aenderung -> kein Neustart", betroffen(["frontend/css/theme.css"]) is False)
pruefe("main.py allein -> kein Neustart (laeuft nicht im Broker)", betroffen(["backend/main.py"]) is False)
pruefe("lauf_tmp.py -> Neustart (aus der Regel, nicht aus der Liste)",
       "backend/lauf_tmp.py" not in NS["_BROKER_PFADE"] and betroffen(["backend/lauf_tmp.py"]) is True)
pruefe("sandbox_grenzen.py -> Neustart", betroffen(["backend/sandbox_grenzen.py"]) is True)
pruefe("feste Pfade wirken weiter (start_jarvis_root.sh)", betroffen(["start_jarvis_root.sh"]) is True)
pruefe("git scheitert -> fail-closed Neustart", betroffen(["frontend/x.css"], rc=1) is True)
pruefe("ohne alten Stand -> fail-closed Neustart", NS["_broker_betroffen"]("") is True)
_echt_mod = NS["_broker_module"]
NS["_broker_module"] = lambda *a, **k: (_ for _ in ()).throw(SyntaxError("kaputte Datei"))
pruefe("Ableitung scheitert -> fail-closed Neustart", betroffen(["frontend/x.css"]) is True)
NS["_broker_module"] = _echt_mod

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
