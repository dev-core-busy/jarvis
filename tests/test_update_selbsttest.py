#!/usr/bin/env python3
"""Waechter: ein Programmstand, der nicht starten wuerde, wird nicht eingespielt.

WARUM (Haertungsliste Punkt 118, 2026-12-04): das Update tauschte die Dateien und
startete den Dienst neu; ein halb gestagter Commit haette ECHT stillgelegt.

  [1] die Regel (backend/update_selbsttest.py) an kleinen Staenden, beide Richtungen
  [2] der ganze Weg mit echtem git: abgelehnt heisst NICHTS geaendert
  [3] der aktuelle Stand des Repos: nur die bekannten alten Aufrufe ins Leere

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
Gegenprobe: tests/gegen_update_selbsttest.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAUM = Path(os.environ.get("JARVIS_SELBSTTEST_BAUM") or ROOT)
GIT = shutil.which("git") or "/usr/bin/git"
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + ((" – " + str(detail)[:300]) if detail else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace()
sys.path.insert(0, str(BAUM))
sys.modules["backend.config"] = _cfg
from backend import update_manager as um  # noqa: E402
from backend import update_selbsttest as st  # noqa: E402

if Path(um.__file__).resolve().parent != (BAUM / "backend").resolve():
    abbruch("falscher Baum geladen: " + um.__file__)

print("[1] die Regel")
GUT = {"backend/__init__.py": "", "backend/a.py": "from backend.b import f, WERT\nfrom backend import b\nimport backend.b\n",
       "backend/b.py": "WERT = 1\ndef f(): pass\n", "skills/x/skill.json": "{}", "skills/x/main.py": "import os\n",
       "backend/texte.json": "{}"}


def maengel(**anders):
    d = dict(GUT)
    for k, v in anders.items():
        pfad = k.replace("__", "/").replace("_py", ".py").replace("_json", ".json")
        if v is None:
            d.pop(pfad)
        else:
            d[pfad] = v
    return st.pruefen({k: v.encode() for k, v in d.items()})


if maengel():
    abbruch("der gute Stand gilt als mangelhaft: %s" % maengel())
SCHLECHT = [
    ("Syntaxfehler", {"backend__b_py": "def f(:\n"}, "b.py, Zeile 1"),
    ("Konfliktmarker", {"backend__b_py": "WERT = 1\n<<<<<<< HEAD\ndef f(): pass\n"}, "b.py, Zeile 2"),
    ("Fehler erst beim Uebersetzen (return ausserhalb)", {"backend__b_py": "WERT = 1\ndef f(): pass\nreturn 1\n"}, "b.py, Zeile 3"),
    ("Syntaxfehler in einem Skill", {"skills__x__main_py": "x = = 1\n"}, "skills/x/main.py"),
    ("Modul fehlt", {"backend__b_py": None}, "backend.b fehlt"),
    ("Name fehlt", {"backend__b_py": "WERT = 1\n"}, "kennt f nicht"),
    ("from backend import fehlt", {"backend__a_py": "from backend import gibtsnicht\n"}, "kennt gibtsnicht nicht"),
    ("relativer Import ins Leere", {"backend__a_py": "from .weg import x\n"}, "backend.weg fehlt"),
    ("relativer Name ins Leere", {"backend__a_py": "from .b import weg\n"}, "kennt weg nicht"),
    # Auf DEV am 2026-12-04 durchgerutscht, solange nur die Modulebene zaehlte:
    ("Modul fehlt, Import in einer Funktion", {"backend__a_py": "def g():\n    from backend import weg\n"}, "kennt weg nicht"),
    ("Name fehlt, Import in einer Methode", {"backend__a_py": "class K:\n    def g(self):\n        from backend.b import weg\n"}, "kennt weg nicht"),
    ("Zugriff modul.name ins Leere", {"backend__a_py": "from backend import b\ndef g():\n    return b.weg()\n"}, "kennt weg nicht"),
    ("Zugriff ueber einen Alias", {"backend__a_py": "import backend.b as _b\nx = _b.weg\n"}, "kennt weg nicht"),
    ("except Exception ist keine Freiwilligkeit", {"backend__a_py": "try:\n    from backend import weg\nexcept Exception:\n    pass\n"}, "kennt weg nicht"),
    ("skill.json kaputt", {"skills__x__skill_json": "{,}"}, "kein gültiges JSON"),
    ("JSON des Backends kaputt", {"backend__texte_json": "{"}, "kein gültiges JSON"),
]
for name, anders, text in SCHLECHT:
    m = maengel(**anders)
    check("erkannt: " + name, any(text in x for x in m), m)
UNKLAR = [
    ("Alias heisst woanders anders (Parameter)", {"backend__a_py": "from backend import b\ndef g(b):\n    return b.weg\n"}),
    ("Alias neu zugewiesen", {"backend__a_py": "from backend import b\nb = object()\nx = b.weg\n"}),
    ("derselbe Name fuer ein fremdes Modul", {"backend__a_py": "def g():\n    from backend import b\ndef h():\n    import os as b\n    return b.weg\n"}),
    ("mit hasattr geprueft", {"backend__a_py": "from backend import b\nif hasattr(b, 'weg'):\n    b.weg()\n"}),
    ("gleicher Name aus einem Objekt", {"backend__a_py": "from backend.b import WERT\nx = WERT.weg\n"}),
    ("Import mit Rueckfall (try)", {"backend__a_py": "try:\n    from backend import weg\nexcept ImportError:\n    weg = None\n"}),
    ("fremdes Paket", {"backend__a_py": "import fastapi_gibtsnicht\n"}),
    ("Name in if/try gebunden", {"backend__b_py": "try:\n    WERT = 1\nexcept Exception:\n    WERT = 2\nif WERT:\n    def f(): pass\n"}),
    ("Name per for/with/walrus/Entpacken", {"backend__b_py": "for WERT, _ in []:\n    pass\n(f, *r) = 1, 2\n"}),
    ("Name als Alias importiert", {"backend__b_py": "import os as WERT\nfrom os import path as f\n"}),
    ("Name aus global in einer Funktion", {"backend__b_py": "WERT = 1\ndef _l():\n    global f\n    f = 1\n"}),
    ("dynamische Namen (globals)", {"backend__b_py": "globals().update(f=1, WERT=1)\n"}),
    ("dynamische Namen (__getattr__)", {"backend__b_py": "def __getattr__(n): return 1\n"}),
    ("Sternimport", {"backend__b_py": "from os.path import *\n"}),
    ("Annotierte Zuweisung", {"backend__b_py": "WERT: int = 1\nf: object = None\n"}),
    ("fremde JSON-Datei", {"skills__x__daten_json": "{,}"}),
]
for name, anders in UNKLAR:
    m = maengel(**anders)
    check("kein Fehlalarm: " + name, m == [], m)

alt_d = {k: v.encode() for k, v in dict(GUT, **{"backend/a.py": "def g():\n    from backend.b import weg\n"}).items()}
neu_d = dict(alt_d, **{"backend/a.py": b"\n\n\n" + alt_d["backend/a.py"]})
geholt = []
check("alter Mangel zaehlt nicht, auch an anderer Zeile", st.neue_maengel(neu_d, lambda: geholt.append(1) or alt_d) == [] and geholt == [1])
neu_d["backend/b.py"] = b"def f(): pass\n"
neu_d["backend/c.py"] = b"from backend.b import WERT\n"
m = st.neue_maengel(neu_d, lambda: alt_d)
check("ein neuer daneben schon", len(m) == 1 and "kennt WERT nicht" in m[0], m)
geholt.clear()
check("ohne Mangel wird der alte Stand gar nicht gelesen",
      st.neue_maengel({k: v.encode() for k, v in GUT.items()}, lambda: geholt.append(1) or {}) == [] and not geholt)

print("[2] der ganze Weg mit echtem git")
TMP = Path(tempfile.mkdtemp(prefix="waechter-selbsttest-"))
try:
    GENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t",
                GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")
    os.environ.update({k: v for k, v in GENV.items() if k.startswith("GIT_")})

    def sh(*a, cwd=None):
        return subprocess.run([GIT, *a], cwd=cwd, env=GENV, capture_output=True, text=True)

    origin, arbeit, server = TMP / "origin.git", TMP / "arbeit", TMP / "server"
    sh("init", "-q", "--bare", "-b", "master", str(origin))
    sh("clone", "-q", str(origin), str(arbeit))

    def stand(msg, **dateien):
        for k, v in dateien.items():
            p = arbeit / k.replace("__", "/").replace("_py", ".py")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(v)
        sh("add", "-A", cwd=arbeit)
        r = sh("commit", "-q", "-m", msg, cwd=arbeit)
        if r.returncode or sh("push", "-q", "origin", "HEAD:master", cwd=arbeit).returncode:
            abbruch("commit/push %s: %s" % (msg, r.stderr[-200:]))

    stand("basis", backend__a_py="from backend.b import f\n", backend__b_py="def f(): pass\n", lokal="a\n")
    sh("clone", "-q", str(origin), str(server))
    um.PROJECT_ROOT, um.SIGNATUR_ANKER = server, TMP / "kein-anker"

    def lage():
        return (sh("rev-parse", "HEAD", cwd=server).stdout, sh("status", "--porcelain", cwd=server).stdout,
                sh("stash", "list", cwd=server).stdout, (server / "backend/b.py").read_text(), (server / "lokal").read_text())

    stand("gut", backend__b_py="def f(): return 1\n")
    (server / "lokal").write_text("a\nvon hand\n")
    r = um.apply_update()
    if not r.get("ok") or "return 1" not in (server / "backend/b.py").read_text():
        abbruch("Positivkontrolle: das gute Update laeuft nicht durch: %s" % str(r)[:300])
    check("Positivkontrolle: ein guter Stand wird eingespielt, die lokale Aenderung bleibt",
          (server / "lokal").read_text() == "a\nvon hand\n" and not lage()[2], lage())

    vorher = lage()
    stand("kaputt", backend__b_py="def g(): return 1\n")
    r = um.apply_update()
    check("kaputter Stand abgelehnt", r.get("ok") is False and bool(r.get("selbsttest")), r)
    check("... mit Grund und Datei", um.SELBSTTEST_HINWEIS in (r.get("error") or "") and "kennt f nicht" in r["error"], r.get("error"))
    check("... nichts geaendert: Stand, Baum, Stash, lokale Aenderung", lage() == vorher, (vorher, lage()))

    stand("repariert", backend__b_py="def f(): return 2\n")
    r = um.apply_update()
    check("der naechste gute Stand kommt durch", r.get("ok") is True and "return 2" in (server / "backend/b.py").read_text(), r)

    viele = {"backend__k%d_py" % i: "from backend import weg%d\n" % i for i in range(20)}
    stand("viele", **viele)
    r = um.apply_update()
    check("lange Liste gekuerzt und beziffert", r.get("error", "").count("\n") < 14 and "und 12 weitere" in r.get("error", ""), r.get("error"))

    # Unsigniert bei gesetztem Anker: die Signaturmeldung, nicht der Selbsttest – der
    # Inhalt eines fremden Stands wird gar nicht gelesen.
    um.SIGNATUR_ANKER = TMP / "anker"
    um.SIGNATUR_ANKER.write_text("")
    gelesen = []
    echt = st.pruefen
    st.pruefen = lambda d: gelesen.append(1) or echt(d)
    r = um.apply_update()
    st.pruefen = echt
    check("unsignierter Stand: Signaturmeldung, Inhalt nicht gelesen", r.get("signatur") == "fehlt" and not gelesen, r)
    um.SIGNATUR_ANKER = TMP / "kein-anker"

    # Ein Fehler im Test selbst sperrt das Update nicht.
    sh("revert", "--no-edit", "HEAD", cwd=arbeit)
    sh("push", "-q", "origin", "HEAD:master", cwd=arbeit)

    def wirft(_d):
        raise RuntimeError("Probe")
    st.pruefen = wirft
    r = um.apply_update()
    st.pruefen = echt
    check("kaputter Test sperrt kein Update", r.get("ok") is True, r)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("[3] der aktuelle Stand")
dateien = {}
for ort in st.ORTE:
    p = ROOT / ort
    liste = [p] if p.is_file() else [x for x in p.rglob("*") if x.suffix in (".py", ".json") and x.is_file()
                                     and not {"node_modules", "__pycache__", "venv"} & set(x.parts)]
    dateien.update({x.relative_to(ROOT).as_posix(): x.read_bytes() for x in liste})
if len(dateien) < 200:
    abbruch("nur %d Dateien gefunden" % len(dateien))
# Alte Aufrufe ins Leere, beim ersten Lauf am 2026-12-04 gefunden; alle hinter
# ``except Exception``. Wer einen behebt, streicht ihn hier. Nie erweitern: ein neuer
# Eintrag ist ein Aufruf, den es nicht gibt.
BEKANNT = {
    "backend/main.py: backend.learning kennt _index_immediately nicht",
    "backend/tools/reflection.py: backend.config kennt current_model nicht",
    "skills/cognitive_evolution/engine.py: backend.config kennt current_model nicht",
    "skills/telegram/main.py: backend.main kennt _get_main_loop nicht",
    "deploy/security/security_retest.py: backend.agent kennt _LDAP_SHELL_WRITE_REDIRECT nicht",
}
m = {st._kern(x) for x in st.pruefen(dateien)}
check("kein neuer Mangel (%d Dateien)" % len(dateien), not m - BEKANNT, sorted(m - BEKANNT))
check("die Liste der bekannten ist aktuell", not BEKANNT - m, sorted(BEKANNT - m))

print("\n%d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
