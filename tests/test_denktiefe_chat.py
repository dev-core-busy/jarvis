#!/usr/bin/env python3
"""Waechter: Denktiefe im Chat – Ablage und Endpunkte (2026-12-13).

  1. Ablage (chat_sessions) im Sandkasten: Vorgabe je Benutzer, Wahl je
     Sitzung, "Auto" als eigene Wahl (Schluessel bleibt), Ungueltiges abgelehnt.
  2. Die Stufen sind dieselben wie llm.REASONING_LEVELS (am Syntaxbaum gelesen,
     ohne llm.py zu importieren).
  3. Endpunkte AUSGEFUEHRT (per ast geschnitten, mit Attrappen fuer FastAPI):
     Benutzer aus der Anmeldung, nie aus dem Rumpf; unbekannte Stufe 400;
     fremde/unbekannte Sitzung 404; Einzelabruf meldet denktiefe(_set).
  4. Kein Rueckfall auf dem Server: die Vorgaben werden NUR im GET-Endpunkt
     gelesen – der WebSocket-Weg fuellt ein fehlendes `reasoning_effort` nicht
     daraus auf (sonst waere "Auto" bei einer Vorgabe nicht waehlbar).

⚠ SANDKASTEN MIT EXIT 2: chat_sessions schreibt sonst unter data/chats/.

    python3 tests/test_denktiefe_chat.py
"""
import ast
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import quell_ausschnitt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def check(text, bedingung, info=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print(f"  OK   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


def sicher(text, fn, info=""):
    """Ein Wurf ist ein FAIL, kein Abbruch ohne Bilanz."""
    try:
        check(text, fn(), info)
    except Exception as e:  # noqa: BLE001
        check(text, False, f"wirft: {type(e).__name__}: {e}")


def ende(code=None):
    print("\n" + "=" * 74)
    print(f"Ergebnis: {_ok} OK, {_fail} FAIL")
    print("=" * 74)
    shutil.rmtree(SAND, ignore_errors=True)
    sys.exit(code if code is not None else (1 if _fail else 0))


print("=" * 74)
print("Waechter: Denktiefe im Chat")
print("=" * 74)

SAND = Path(tempfile.mkdtemp(prefix="jarvis-denktiefe-"))
os.environ.setdefault("JARVIS_TEST", "1")

from backend import chat_sessions as cs  # noqa: E402

_echt = cs._ROOT
cs._ROOT = SAND / "chats"
if not str(cs._ROOT).startswith(str(SAND)) or str(_echt) == str(cs._ROOT):
    print(f"ABBRUCH: Wurzel nicht im Sandkasten ({cs._ROOT}).")
    shutil.rmtree(SAND, ignore_errors=True)
    sys.exit(2)

U = "pruef.benutzer"
F = "fremd.benutzer"

# ─────────────────────────────────────────────────────────────────────────────
print("\n[1] Ablage")
# ─────────────────────────────────────────────────────────────────────────────
sicher("ohne Datei: Auto ('')", lambda: cs.get_denktiefe(U) == "")
sicher("Vorgabe 'high' wird gespeichert und gelesen",
       lambda: cs.save_denktiefe(U, "high") == "high" and cs.get_denktiefe(U) == "high")
sicher("sie liegt im Ordner GENAU dieses Benutzers",
       lambda: (cs._user_dir(U) / "denktiefe.json").exists()
       and not (cs._user_dir(F) / "denktiefe.json").exists())
sicher("Auto entfernt die Datei (keine Karteileiche)",
       lambda: cs.save_denktiefe(U, "") == "" and not (cs._user_dir(U) / "denktiefe.json").exists())
sicher("kaputte Datei -> Auto, kein Wurf",
       lambda: (cs._user_dir(U).mkdir(parents=True, exist_ok=True),
                (cs._user_dir(U) / "denktiefe.json").write_text("{kein json", encoding="utf-8"),
                cs.get_denktiefe(U))[2] == "")
sicher("unbekannter Wert in der Datei -> Auto",
       lambda: ((cs._user_dir(U) / "denktiefe.json").write_text('{"wert": "ultra"}', encoding="utf-8"),
                cs.get_denktiefe(U))[1] == "")

# Befund 7 (Review 2026-12-20): ein Schreibfehler wurde verschluckt und als
# Erfolg gemeldet. Hergestellt wird er, indem an Stelle der Datei ein ORDNER liegt
# – write_text und unlink scheitern dann beide (kein chmod: als root gaebe es keinen).
def _schreibfehler(wert):
    dt = cs._user_dir(U) / "denktiefe.json"
    if dt.is_file():
        dt.unlink()
    dt.mkdir(parents=True, exist_ok=True)
    try:
        cs.save_denktiefe(U, wert)
        return "kein Wurf"
    except OSError:
        return "OSError"
    finally:
        dt.rmdir()


def _ordner_blockiert():
    dt = cs._user_dir(U) / "denktiefe.json"
    if dt.is_file():
        dt.unlink()
    dt.mkdir(parents=True, exist_ok=True)
    try:
        dt.write_text("x", encoding="utf-8")
        return False
    except OSError:
        return True
    finally:
        dt.rmdir()


sicher("Positivkontrolle: liegt dort ein Ordner, scheitert ein Schreiben wirklich", _ordner_blockiert)
sicher("Schreibfehler beim Speichern einer Stufe: OSError geht nach oben",
       lambda: _schreibfehler("high") == "OSError")
sicher("Schreibfehler beim Zuruecksetzen auf Auto: OSError geht nach oben",
       lambda: _schreibfehler("") == "OSError")
sicher("Auto ohne vorhandene Datei: kein Fehler",
       lambda: not (cs._user_dir(U) / "denktiefe.json").exists() and cs.save_denktiefe(U, "") == "")

for roh, soll in (("high", "high"), (" MAX ", "max"), ("auto", ""), ("", ""), (None, ""),
                  ("hoch", None), ("xhigh", None), (3, None), (["low"], None)):
    sicher(f"pruefen({roh!r}) -> {soll!r}", lambda roh=roh, soll=soll: cs.denktiefe_pruefen(roh) == soll)

s1 = cs.create_session(U, "Eins")
s2 = cs.create_session(U, "Zwei")
sicher("frische Sitzung: kein Schluessel (folgt der Vorgabe)",
       lambda: "denktiefe" not in (cs.get_meta(U, s1["id"]) or {}))
sicher("Wahl 'low' an der Sitzung",
       lambda: cs.save_session_denktiefe(U, s1["id"], "low") == "low"
       and (cs.get_meta(U, s1["id"]) or {}).get("denktiefe") == "low")
sicher("gilt NUR fuer diese Sitzung", lambda: "denktiefe" not in (cs.get_meta(U, s2["id"]) or {}))
sicher("⚠ 'Auto' ist eine eigene Wahl: Schluessel bleibt mit ''",
       lambda: cs.save_session_denktiefe(U, s1["id"], "auto") == ""
       and (cs.get_meta(U, s1["id"]) or {}).get("denktiefe", "FEHLT") == "")
sicher("Titel bleibt unangetastet", lambda: (cs.get_meta(U, s1["id"]) or {}).get("title") == "Eins")
sicher("unbekannte Sitzung: None, nichts angelegt",
       lambda: cs.save_session_denktiefe(U, "gibtsnicht", "low") is None
       and not (cs._user_dir(U) / "gibtsnicht").exists())

# ─────────────────────────────────────────────────────────────────────────────
print("\n[2] Stufen gleich llm.REASONING_LEVELS")
# ─────────────────────────────────────────────────────────────────────────────
lq = (ROOT / "backend" / "llm.py").read_text(encoding="utf-8")
levels = None
for n in ast.parse(lq).body:
    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "REASONING_LEVELS" for t in n.targets):
        try:
            levels = tuple(ast.literal_eval(n.value))
        except Exception:  # noqa: BLE001
            levels = None
if levels is None:
    print("ABBRUCH: REASONING_LEVELS in llm.py nicht lesbar.")
    ende(2)
check("Positivkontrolle: REASONING_LEVELS gelesen", len(levels) >= 3, repr(levels))
check("DENKTIEFE_STUFEN == REASONING_LEVELS (gleiche Folge)", tuple(cs.DENKTIEFE_STUFEN) == levels,
      f"{cs.DENKTIEFE_STUFEN} / {levels}")
jsq = (ROOT / "frontend" / "js" / "denktiefe_chat.js").read_text(encoding="utf-8")
check("Pulldown (denktiefe_chat.js) kennt dieselben Stufen",
      "var STUFEN = ['', " + ", ".join(f"'{x}'" for x in levels) + "];" in jsq)

# ─────────────────────────────────────────────────────────────────────────────
print("\n[3] Endpunkte – ausgefuehrt")
# ─────────────────────────────────────────────────────────────────────────────
mq = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
baum = ast.parse(mq)
NAMEN = ("chat_denktiefe_get", "chat_denktiefe_save", "chat_session_denktiefe_save", "chat_sessions_get")
knoten = {n.name: n for n in ast.walk(baum)
          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in NAMEN}
if set(knoten) != set(NAMEN):
    print(f"ABBRUCH: Endpunkte fehlen: {sorted(set(NAMEN) - set(knoten))}")
    ende(2)


class _App:
    def __init__(self):
        self.routen = {}

    def _deko(self, verb):
        def mit_pfad(pfad, **_):
            def wrap(fn):
                self.routen[fn.__name__] = (verb, pfad)
                return fn
            return wrap
        return mit_pfad

    def __getattr__(self, verb):
        if verb in ("get", "put", "post", "patch", "delete"):
            return self._deko(verb)
        raise AttributeError(verb)


class _Antwort:
    def __init__(self, inhalt, status_code=200):
        self.inhalt, self.status_code = inhalt, status_code


class _Anfrage:
    def __init__(self, rumpf):
        self._rumpf = rumpf

    async def json(self):
        if isinstance(self._rumpf, Exception):
            raise self._rumpf
        return self._rumpf


app = _App()
ns = {"app": app, "JSONResponse": _Antwort, "Depends": lambda f: None,
      "require_auth": object(), "Request": _Anfrage}
# Dekoratoren gehoeren zum Schnitt: segment() liefert nur ab `async def`.
quelle = "\n\n".join(
    "\n".join("@" + (quell_ausschnitt.segment(mq, d) or "") for d in knoten[n].decorator_list)
    + "\n" + quell_ausschnitt.segment(mq, knoten[n]) for n in NAMEN)
exec(compile(quelle, "main.py<schnitt>", "exec"), ns)


def rufe(name, *a, **kw):
    return asyncio.run(ns[name](*a, **kw))


check("Routen wie zugesagt",
      app.routen.get("chat_denktiefe_get") == ("get", "/api/chat/denktiefe")
      and app.routen.get("chat_denktiefe_save") == ("put", "/api/chat/denktiefe")
      and app.routen.get("chat_session_denktiefe_save") == ("put", "/api/chat/sessions/{sid}/denktiefe"),
      repr(app.routen))
for n in ("chat_denktiefe_get", "chat_denktiefe_save", "chat_session_denktiefe_save"):
    src = quell_ausschnitt.segment(mq, knoten[n])
    check(f"{n}: Benutzer aus Depends(require_auth)", "user: str = Depends(require_auth)" in src)

cs.save_denktiefe(U, "")
r = rufe("chat_denktiefe_save", _Anfrage({"wert": "medium", "user": F, "username": F}), user=U)
check("PUT Vorgabe: 200 und Wert zurueck", r.status_code == 200 and r.inhalt.get("wert") == "medium", repr(r.inhalt))
check("⚠ Benutzer aus dem Rumpf wird IGNORIERT",
      cs.get_denktiefe(U) == "medium" and cs.get_denktiefe(F) == "")
r = rufe("chat_denktiefe_get", user=U)
check("GET Vorgabe liefert sie samt Stufenliste",
      r.inhalt.get("wert") == "medium" and r.inhalt.get("stufen") == list(levels), repr(r.inhalt))
r = rufe("chat_denktiefe_save", _Anfrage({"wert": "turbo"}), user=U)
check("unbekannte Stufe: 400, Vorgabe unveraendert",
      r.status_code == 400 and cs.get_denktiefe(U) == "medium", repr(r.inhalt))
r = rufe("chat_denktiefe_save", _Anfrage(ValueError("kein json")), user=U)
check("kaputter Rumpf: 400 statt 'Auto'", r.status_code == 400 and cs.get_denktiefe(U) == "medium")
r = rufe("chat_denktiefe_save", _Anfrage({"wert": "auto"}), user=U)
check("'auto' setzt zurueck", r.status_code == 200 and cs.get_denktiefe(U) == "")
# Befund 7: Schreibfehler -> kein ok, Fehlerstatus mit Text
cs.save_denktiefe(U, "low")
_dt_datei = cs._user_dir(U) / "denktiefe.json"
_dt_datei.unlink()
_dt_datei.mkdir()
try:
    r = rufe("chat_denktiefe_save", _Anfrage({"wert": "max"}), user=U)
finally:
    _dt_datei.rmdir()
check("⚠ Schreibfehler: KEIN ok, Status 500 mit Fehlertext",
      r.status_code == 500 and r.inhalt.get("ok") is False
      and r.inhalt.get("error") == "Die Denktiefe konnte nicht gespeichert werden.", repr(r.inhalt))
check("…und nichts gespeichert (Auto, da die Datei fehlt)", cs.get_denktiefe(U) == "")

sid = s2["id"]
r = rufe("chat_session_denktiefe_save", sid, _Anfrage({"wert": "max"}), user=U)
check("PUT Sitzung: 200 und gespeichert",
      r.status_code == 200 and (cs.get_meta(U, sid) or {}).get("denktiefe") == "max", repr(r.inhalt))
r = rufe("chat_session_denktiefe_save", sid, _Anfrage({"wert": "max"}), user=F)
check("⚠ fremder Benutzer auf dieselbe Kennung: 404", r.status_code == 404)
r = rufe("chat_session_denktiefe_save", "../" + sid, _Anfrage({"wert": "low"}), user=U)
check("Traversal in der Kennung: 404", r.status_code == 404)
r = rufe("chat_session_denktiefe_save", sid, _Anfrage({"wert": "turbo"}), user=U)
check("unbekannte Stufe an der Sitzung: 400, Wert bleibt",
      r.status_code == 400 and (cs.get_meta(U, sid) or {}).get("denktiefe") == "max")
# Restpunkt 2026-12-20: Schreibfehler an der SITZUNG -> 500 MIT Text (vorher
# ein nackter 500 ohne Antwortrumpf). Die Attrappe wirft wie ein volles
# Dateisystem; die Positivkontrolle "200 und gespeichert" steht oben.
_wm_echt = cs._write_meta


def _wm_kaputt(sd, meta):
    raise OSError(28, "Auf dem Geraet ist kein Speicherplatz mehr verfuegbar")


cs._write_meta = _wm_kaputt
try:
    try:
        r = rufe("chat_session_denktiefe_save", sid, _Anfrage({"wert": "low"}), user=U)
    except OSError as _e:
        r = None
finally:
    cs._write_meta = _wm_echt
check("⚠ Schreibfehler an der Sitzung: 500 mit Fehlertext, kein ok",
      r is not None and r.status_code == 500 and r.inhalt.get("ok") is False
      and r.inhalt.get("error") == "Die Denktiefe konnte nicht gespeichert werden.",
      "Ausnahme geht durch" if r is None else repr(r.inhalt))
check("…und der alte Wert der Sitzung bleibt", (cs.get_meta(U, sid) or {}).get("denktiefe") == "max")

r = rufe("chat_sessions_get", sid, user=U)
check("Einzelabruf meldet denktiefe + denktiefe_set",
      r.inhalt.get("denktiefe") == "max" and r.inhalt.get("denktiefe_set") is True, repr(r.inhalt)[:200])
r = rufe("chat_sessions_get", s1["id"], user=U)
check("⚠ 'Auto' gewaehlt: denktiefe '' mit denktiefe_set True",
      r.inhalt.get("denktiefe") == "" and r.inhalt.get("denktiefe_set") is True)
s3 = cs.create_session(U, "Drei")
r = rufe("chat_sessions_get", s3["id"], user=U)
check("nie verstellt: denktiefe_set False", r.inhalt.get("denktiefe_set") is False)

# ─────────────────────────────────────────────────────────────────────────────
print("\n[4] Kein Rueckfall auf dem Server")
# ─────────────────────────────────────────────────────────────────────────────
leser = []
for n in ast.walk(baum):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for k in ast.walk(n):
            if (isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)
                    and k.func.attr == "get_denktiefe"):
                leser.append(n.name)
check("Positivkontrolle: der GET-Endpunkt liest die Vorgabe", "chat_denktiefe_get" in leser, repr(leser))
check("⚠ sonst liest NIEMAND in main.py die Vorgabe (kein Auffuellen im WebSocket)",
      set(leser) == {"chat_denktiefe_get"}, repr(leser))
meta_leser = sorted({n.name for n in ast.walk(baum) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     for k in ast.walk(n)
                     if isinstance(k, ast.Constant) and k.value == "denktiefe"})
check("⚠ der Sitzungswert wird nur im Einzelabruf ausgegeben", meta_leser == ["chat_sessions_get"], repr(meta_leser))

ende()
