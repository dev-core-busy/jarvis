"""Waechter: SQL-Schema-Vorauswahl fuer NEUE Chats (Backend, seit 2026-12-13).

Teil der "Wissensquellen fuer neue Chats" im Einstellungen-Dialog von /chat.

Geprueft werden EIGENSCHAFTEN:

  1. Rundlauf speichern/lesen ueber die ECHTEN Funktionen; ohne Datei = []
     (Vorgabe des Betreibers 2026-11-07: kein Schema).
  2. ⚠ GESPEICHERT WIRD DIE AUSWAHL (Feld 'an'), nicht die Abwahl – anders als
     bei den Wissensgruppen. Ein spaeter angelegtes Schema darf NICHT von selbst
     in neuen Chats landen (sonst bekaeme jeder neue Chat still SQL-Werkzeuge).
  3. Fremdeingabe wird verworfen, nicht geraten; leere Liste entfernt die Datei.
  4. Der Benutzer kommt AUSSCHLIESSLICH aus der Anmeldung (Endpunkt-Rumpf
     WIRKLICH ausgefuehrt, mit fremdem Benutzer im Rumpf).
  5. Beide Endpunkte haengen an require_auth.
  6. Die Sitzungsantwort meldet `sql_schemata_set` – sonst kann /chat einen
     frischen Chat nicht von "bewusst kein Schema" unterscheiden.

SANDKASTEN-SCHRANKE: _ROOT zeigt auf ein Wegwerf-Verzeichnis, sonst Exit 2.
"""
import ast
import asyncio
import copy
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

res = []


def check(name, cond, detail=""):
    res.append(bool(cond))
    mark = "\033[32m✓\033[0m" if cond else "\033[31m✗\033[0m"
    print(f"  {mark} {name}" + ("" if cond else f" – {detail}"))


def section(t):
    print(f"\n\033[1m{t}\033[0m")


def sicher(fn, *a, **k):
    """Wurf -> Meldung statt Abbruch (sonst fehlt die Bilanzzeile)."""
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        return f"WURF: {type(e).__name__}: {e}"


from backend import chat_sessions as cs  # noqa: E402

fehlt = [n for n in ("get_sql_default", "save_sql_default") if not hasattr(cs, n)]
if fehlt:
    print(f"\033[31mABBRUCH\033[0m: chat_sessions kennt nicht: {', '.join(fehlt)}")
    print("Ergebnis: 0 OK, 1 FAIL (alter Stand)")
    sys.exit(1)

TMP = Path(tempfile.mkdtemp(prefix="sqlvor-"))
cs._ROOT = TMP / "chats"
if not str(cs._ROOT).startswith(str(TMP)):
    print("\033[31mABBRUCH\033[0m: Sandkasten greift nicht")
    sys.exit(2)

U = "firma\\pruef.person"
HAUPT = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
BAUM = ast.parse(HAUPT)
FNS = {n.name: n for n in ast.walk(BAUM) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

try:
    section("1. Rundlauf")
    check("ohne Datei: [] (Vorgabe kein Schema)", sicher(cs.get_sql_default, U) == [])
    check("speichern liefert den gespeicherten Stand",
          sicher(cs.save_sql_default, U, ["erp", "hr"]) == ["erp", "hr"])
    check("lesen liefert denselben Stand", sicher(cs.get_sql_default, U) == ["erp", "hr"])
    check("ueberschreiben ersetzt", sicher(cs.save_sql_default, U, ["hr"]) == ["hr"]
          and cs.get_sql_default(U) == ["hr"])

    section("2. Gespeichert wird die AUSWAHL")
    cs.save_sql_default(U, ["erp"])
    p = cs._user_dir(U) / "sql_default.json"
    inhalt = sicher(lambda: json.loads(p.read_text(encoding="utf-8")))
    check("Datei fuehrt genau das Feld 'an'",
          isinstance(inhalt, dict) and set(inhalt) == {"an"} and inhalt["an"] == ["erp"], repr(inhalt))
    check("eigene Datei, NICHT die der Wissensgruppen (kb_default.json bleibt unberuehrt)",
          not (cs._user_dir(U) / "kb_default.json").exists())

    section("3. Fremdeingabe")
    check("Nicht-Strings und Leeres fallen heraus",
          sicher(cs.save_sql_default, U, ["ok", 5, None, "", "  "]) == ["ok"])
    check("Duplikate zusammengefasst", sicher(cs.save_sql_default, U, ["a", "a", "b"]) == ["a", "b"])
    check("Unsinn statt Liste -> [] ohne Wurf",
          sicher(cs.save_sql_default, U, "erp") == [] and sicher(cs.save_sql_default, U, None) == [])
    cs.save_sql_default(U, ["erp"])
    check("Datei ist vorher da", p.exists())
    check("leere Liste -> []", sicher(cs.save_sql_default, U, []) == [])
    check("… und die Datei ist weg", not p.exists())
    cs._user_dir(U).mkdir(parents=True, exist_ok=True)
    p.write_text("{kaputt", encoding="utf-8")
    check("beschaedigte Datei -> [] (Vorgabe), kein Wurf", sicher(cs.get_sql_default, U) == [])
    p.write_text(json.dumps({"an": "erp"}), encoding="utf-8")
    check("falscher Typ -> []", sicher(cs.get_sql_default, U) == [])

    section("4. Der Benutzer kommt aus der Anmeldung")
    cs.save_sql_default("alice", ["a1"])
    cs.save_sql_default("bob", ["b1"])
    check("zwei Benutzer, zwei Staende",
          cs.get_sql_default("alice") == ["a1"] and cs.get_sql_default("bob") == ["b1"])
    fn = FNS.get("chat_sql_default_save")
    check("PUT-Endpunkt vorhanden", fn is not None)
    if fn is not None:
        schnitt = copy.deepcopy(fn)
        schnitt.decorator_list = []
        schnitt.name = "_f"
        schnitt.args.defaults = []
        schnitt.args.args = [ast.arg(arg="request"), ast.arg(arg="user")]
        schnitt.args.kwonlyargs = []
        schnitt.args.kw_defaults = []
        schnitt.returns = None
        rumpf = ast.unparse(ast.fix_missing_locations(schnitt))
        gesehen = {}

        class _CS:
            @staticmethod
            def save_sql_default(user, ids):
                gesehen["user"] = user
                gesehen["ids"] = ids
                return cs._kb_ids_saeubern(ids)

        class _Req:
            async def json(self):
                return {"an": ["erp"], "user": "fremd", "username": "fremd", "benutzer": "fremd"}

        ns = {"JSONResponse": lambda d, **k: d, "Request": object, "_CS": _CS}
        anzahl = rumpf.count("from backend import chat_sessions as cs")
        check("Positivkontrolle: der Rumpf importiert chat_sessions genau einmal", anzahl == 1, anzahl)
        erg = sicher(exec, compile(rumpf.replace("from backend import chat_sessions as cs", "cs = _CS"),
                                   "<schnitt>", "exec"), ns)
        if isinstance(erg, str):
            check("Endpunkt-Rumpf ausfuehrbar geschnitten", False, erg)
        else:
            out = sicher(asyncio.run, ns["_f"](_Req(), "angemeldet"))
            check("Endpunkt WIRKLICH ausgefuehrt", isinstance(out, dict) and out.get("ok") is True, repr(out))
            check("gespeichert fuer den ANGEMELDETEN, nicht den aus dem Rumpf",
                  gesehen.get("user") == "angemeldet", repr(gesehen.get("user")))
            check("Liste aus dem Rumpf-Feld 'an'", gesehen.get("ids") == ["erp"], repr(gesehen.get("ids")))
            check("Antwort nennt den gespeicherten Stand", isinstance(out, dict) and out.get("an") == ["erp"])

    section("5. Rechte")
    for m, route in (("get", "/api/chat/sql-default"), ("put", "/api/chat/sql-default")):
        pat = re.compile(r'@app\.' + m + r'\("' + re.escape(route) + r'"\)\s*\nasync def \w+\(([^)]*)\)', re.S)
        mm = pat.search(HAUPT)
        check(f"{m.upper()} {route} haengt an require_auth",
              bool(mm) and "require_auth" in (mm.group(1) if mm else ""),
              (mm.group(1) if mm else "Route nicht gefunden"))

    section("6. Sitzungsantwort meldet sql_schemata_set")
    fn = FNS.get("chat_sessions_get")
    schluessel = set()
    if fn is not None:
        for n in ast.walk(fn):
            if isinstance(n, ast.Dict):
                schluessel |= {k.value for k in n.keys if isinstance(k, ast.Constant)}
    check("Positivkontrolle: Antwort-Dict gefunden (traegt sql_schemata)", "sql_schemata" in schluessel,
          sorted(schluessel))
    check("Feld sql_schemata_set vorhanden", "sql_schemata_set" in schluessel)
    # Wirkung des Ausdrucks: gespeichert [] -> True, nie gespeichert -> False
    wert = None
    if fn is not None:
        for n in ast.walk(fn):
            if isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant) and k.value == "sql_schemata_set":
                        wert = ast.unparse(v)
    if wert:
        f_eval = lambda meta: eval(wert, {"isinstance": isinstance, "list": list}, {"meta": meta})  # noqa: E731
        check("gespeichertes [] gilt als gesetzt", sicher(f_eval, {"sql_schemata": []}) is True)
        check("nie gespeichert gilt als NICHT gesetzt", sicher(f_eval, {}) is False)
        check("gespeicherte Liste gilt als gesetzt", sicher(f_eval, {"sql_schemata": ["erp"]}) is True)
    else:
        check("Ausdruck fuer sql_schemata_set auswertbar", False, "nicht gefunden")

finally:
    shutil.rmtree(TMP, ignore_errors=True)

ok = sum(1 for r in res if r)
print(f"\n\033[1mErgebnis: {ok} OK, {len(res) - ok} FAIL\033[0m")
sys.exit(0 if all(res) else 1)
