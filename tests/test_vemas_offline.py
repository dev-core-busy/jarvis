#!/usr/bin/env python3
"""Waechter: Kachel /vemas ohne Internet (backend/vemas_offline.py).

Betreibervorgabe 2026-12-20: "VEMAS darf GAR NICHT ins Internet" – und zwar
AUSSCHLIESSLICH fuer die Kachel /vemas und die dort angebotenen Werkzeuge.
Was mit VEMAS-Daten in anderen Laeufen geschieht, ist NICHT gemeint: ein
normaler Chat, der ein vemas_*-Werkzeug ruft, bleibt unveraendert.

  A  Modul: ausserhalb der Kachel sperrt es nichts (Positivkontrolle), in der
     Klammer die Werkzeuge mit Netz nach aussen; Kind-Tasks erben die Klammer
  B  Dispatch (agent.py), das echte Codestueck ausgefuehrt: im Kachel-Lauf
     abgewiesen, im Chat-Lauf mit vemas_*-Werkzeug nicht; die bestehende
     Internetsperre (``internet: False``) weist Browser, MCP und Shell mit Netz
     ab, und die Shell waehlt den netzgesperrten Sandbox-Benutzer
  C  REGEL: die Sperre haengt NUR an den Kachel-Einstiegen – jeder Lauf aus
     einer Route /api/vemas/* steht in der Klammer und laeuft ohne Internet;
     sonst benutzt niemand die Klammer; agent.py fragt nur werkzeug_grund,
     kein Modell- oder Verlaufsbezug (llm*.py kennen das Modul nicht)

VEMAS_OFFLINE_MODUL / _AGENT / _MAIN legen sabotierte KOPIEN vor
(Gegenprobe tests/gegen_vemas_offline.py).

Exit 0 = bestanden, 1 = Befund, 2 = konnte nicht laufen.
    venv/bin/python tests/test_vemas_offline.py
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  OK   {label}")
    else:
        _fail += 1
        print(f"  FAIL {label}" + (f" – {detail}" if detail else ""))


def section(t):
    print(f"\n── {t}")


def abbruch(t):
    print("ABBRUCH: " + t)
    sys.exit(2)


def pfad(env, rel):
    return Path(os.environ.get(env) or ROOT / rel)


try:
    spec = importlib.util.spec_from_file_location(
        "backend.vemas_offline", pfad("VEMAS_OFFLINE_MODUL", "backend/vemas_offline.py"))
    V = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(V)
except Exception as e:  # noqa: BLE001
    abbruch(f"vemas_offline nicht ladbar: {type(e).__name__}: {e}")

NETZ = ("copilot_recherche", "whatsapp_send", "telegram_send", "desktop_control",
        "vision_control", "windows_desktop", "android_desktop")
FREI = ("vemas_query", "vemas_get", "knowledge_search", "jira_search", "email_lesen",
        "office_create_excel", "create_chart")

# ── A ─────────────────────────────────────────────────────────────────────
section("A  Modul")
check(not V.aktiv(), "ausserhalb: kein Kachel-Lauf")
aussen = {n: V.werkzeug_grund(n) for n in NETZ}
check(all(g == "" for g in aussen.values()),
      "Positivkontrolle: ausserhalb der Kachel sperrt das Modul NICHTS (Chat bleibt unveraendert)", aussen)
with V.scope():
    check(V.aktiv(), "in scope(): Kachel-Lauf")
    for n in NETZ:
        g = V.werkzeug_grund(n)
        check(g.startswith("Zugriff verweigert") and n in g, f"Kachel: {n} abgewiesen", g)
    for n in FREI:
        check(V.werkzeug_grund(n) == "", f"Kachel: {n} bleibt erlaubt (kein Netz nach aussen)")
check(not V.aktiv(), "nach scope(): kein Kachel-Lauf")


async def _kind():
    with V.scope():
        return await asyncio.ensure_future(asyncio.sleep(0, result=V.werkzeug_grund("copilot_recherche")))

check(bool(asyncio.run(_kind())), "Kind-Task eines Kachel-Laufs erbt die Klammer (Unter-Agent, Werkzeug-Task)")

# ── B ─────────────────────────────────────────────────────────────────────
section("B  Dispatch in agent.py (echtes Codestueck ausgefuehrt)")
AGENT_SRC = pfad("VEMAS_OFFLINE_AGENT", "backend/agent.py").read_text(encoding="utf-8")
ABAUM = ast.parse(AGENT_SRC)
AFUNK = {n.name: n for n in ast.walk(ABAUM) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
ex = AFUNK.get("_execute_tool")
if ex is None:
    abbruch("_execute_tool fehlt in agent.py")


def attr_von(knoten, modul="_vemas_offline"):
    return [n for n in ast.walk(knoten) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id == modul]


def aufrufe(knoten, name):
    return [c for c in ast.walk(knoten) if isinstance(c, ast.Call)
            and (getattr(c.func, "attr", "") == name or getattr(c.func, "id", "") == name)]


# Die Absage: ein If, dessen Bedingung werkzeug_grund(name) ruft und dessen
# Rumpf zurueckkehrt. Es wird WIRKLICH ausgefuehrt.
sperre = [n for n in ast.walk(ex) if isinstance(n, ast.If) and aufrufe(n.test, "werkzeug_grund")]
check(len(sperre) == 1, "_execute_tool: genau eine Kachel-Absage (If ueber werkzeug_grund)", len(sperre))
check(bool(sperre) and any(isinstance(b, ast.Return) for b in sperre[0].body),
      "die Kachel-Absage kehrt zurueck")
ausf = [c.lineno for c in aufrufe(ex, "execute")]
check(bool(sperre) and bool(ausf) and sperre[0].lineno < min(ausf),
      "die Absage steht VOR jeder Werkzeugausfuehrung")
# Fehlt die Absage, ist das ein Befund (oben FAIL) – die Wirkung wird dann am
# leeren Dispatch gemessen und faellt ebenfalls durch.
_fn = ast.AsyncFunctionDef(
    name="_probe", args=ast.arguments(posonlyargs=[], args=[ast.arg("self"), ast.arg("name")],
                                      kwonlyargs=[], kw_defaults=[], defaults=[]),
    body=sperre[:1] + [ast.Return(ast.Constant("DURCH"))], decorator_list=[], returns=None,
    type_params=[])
_ns = {"_vemas_offline": V, "print": lambda *a, **k: None}
exec(compile(ast.fix_missing_locations(ast.Module([_fn], [])), "agent_schnitt", "exec"), _ns)
_ag = types.SimpleNamespace(agent_id="t")


def disp(name):
    return asyncio.run(_ns["_probe"](_ag, name))


r = disp("copilot_recherche")
check(r == "DURCH", "Positivkontrolle: Chat-Lauf (ausserhalb der Kachel) – copilot_recherche geht durch", r)
check(disp("whatsapp_send") == "DURCH" and disp("vemas_query") == "DURCH",
      "Chat-Lauf mit vemas_*-Werkzeug: Messenger bleibt erlaubt (keine Markierung durch VEMAS-Aufrufe)")
with V.scope():
    r = disp("copilot_recherche")
    check(r != "DURCH" and "copilot_recherche" in r, "Kachel-Lauf: copilot_recherche im Dispatch abgewiesen", r)
    check(disp("desktop_control") != "DURCH", "Kachel-Lauf: Desktop (Browser mit Netz) abgewiesen")
    check(disp("vemas_query") == "DURCH", "Kachel-Lauf: vemas_query laeuft")

# Bestehende Internetsperre: im Kachel-Lauf (internet False) wirkt sie.
inet = [n for n in ast.walk(ex) if isinstance(n, ast.If)
        and "_current_user_internet" in ast.unparse(n.test) and "_ldap_blocked" in ast.unparse(n.test)]
if len(inet) != 1:
    abbruch(f"Internetsperre in _execute_tool nicht eindeutig gefunden ({len(inet)})")
_fn2 = ast.FunctionDef(
    name="_inet", args=ast.arguments(posonlyargs=[], args=[ast.arg("self"), ast.arg("name"),
                                                          ast.arg("tool"), ast.arg("args")],
                                     kwonlyargs=[], kw_defaults=[], defaults=[]),
    body=[ast.Assign([ast.Name("_ldap_blocked", ast.Store())], ast.Constant(False)),
          ast.Assign([ast.Name("result", ast.Store())], ast.Constant(None)),
          ast.Assign([ast.Name("_uname", ast.Store())], ast.Constant("anna")),
          inet[0], ast.Return(ast.Name("result", ast.Load()))],
    decorator_list=[], returns=None, type_params=[])
_inet_ns = {"print": lambda *a, **k: None}
for _hilf in ("_INTERNET_TOOLS",):
    _z = next((n for n in ABAUM.body if isinstance(n, ast.Assign)
               and any(getattr(t, "id", "") == _hilf for t in n.targets)), None)
    if _z is None:
        abbruch(f"{_hilf} fehlt in agent.py")
    exec(compile(ast.Module([_z], []), "agent_schnitt", "exec"), _inet_ns)
_inet_ns["_shell_internet_hit"] = lambda cmd: "curl" if "curl" in cmd else ""
exec(compile(ast.fix_missing_locations(ast.Module([_fn2], [])), "agent_schnitt", "exec"), _inet_ns)


class _Mcp:
    requires_internet = True


def mit_netz(internet, name, tool=None, args=None):
    return _inet_ns["_inet"](types.SimpleNamespace(_current_user_internet=internet), name, tool, args or {})


check(mit_netz(True, "browser_control") is None, "Positivkontrolle: Lauf MIT Internet – Browser geht durch")
check(bool(mit_netz(False, "browser_control")), "internet False: Browser abgewiesen")
check(bool(mit_netz(False, "mcp_x", _Mcp())), "internet False: MCP-Werkzeug (requires_internet) abgewiesen")
check(bool(mit_netz(False, "shell_execute", args={"command": "curl https://x.example"})),
      "internet False: Shell mit Netz-Treffer abgewiesen")
check(mit_netz(False, "shell_execute", args={"command": "ls /tmp"}) is None,
      "internet False: Shell ohne Netz bleibt erlaubt")
sbx = [n for n in ast.walk(ex) if isinstance(n, ast.Assign)
       and any(getattr(t, "id", "") == "_sbx_inet" for t in n.targets)]
check(len(sbx) == 1 and "_current_user_internet" in ast.unparse(sbx[0].value),
      "Shell-Sandbox folgt dem Lauf-Internet (internet False -> netzgesperrter Benutzer)")

# ── C ─────────────────────────────────────────────────────────────────────
section("C  REGEL: die Sperre haengt NUR an der Kachel")
MAIN_SRC = pfad("VEMAS_OFFLINE_MAIN", "backend/main.py").read_text(encoding="utf-8")
MBAUM = ast.parse(MAIN_SRC)
MFUNK = [n for n in MBAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
ELTERN = {}
for f in MFUNK:
    for n in ast.walk(f):
        for k in ast.iter_child_nodes(n):
            ELTERN[k] = n


def route(fn):
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant) \
                and isinstance(d.args[0].value, str):
            return d.args[0].value
    return ""


def in_klammer(n):
    while n in ELTERN:
        n = ELTERN[n]
        if isinstance(n, (ast.With, ast.AsyncWith)):
            for it in n.items:
                c = it.context_expr
                if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "scope" \
                        and getattr(c.func.value, "id", "") == "_vemas_offline":
                    return True
    return False


def internet_falsch(call):
    for k in call.keywords:
        if k.arg == "actor" and isinstance(k.value, ast.Dict):
            for key, val in zip(k.value.keys, k.value.values):
                if isinstance(key, ast.Constant) and key.value == "internet":
                    return isinstance(val, ast.Constant) and val.value is False
    return False


kachel = [f for f in MFUNK if route(f).startswith("/api/vemas")]
laeufe = [(f, c) for f in kachel for c in aufrufe(f, "run_task_headless")]
namen = sorted({f.name for f, _ in laeufe})
check({"vemas_ask", "vemas_sales_lauf"} <= set(namen),
      "Positivkontrolle: Kachel-Laeufe /api/vemas/ask und /api/vemas/sales gefunden", namen)
if len(laeufe) < 2:
    abbruch("Kachel-Laeufe nicht gefunden – die Regel waere trivial")
for f, c in laeufe:
    check(in_klammer(c), f"{f.name} ({route(f)}): Lauf in der Kachel-Klammer")
    check(internet_falsch(c), f"{f.name}: Lauf mit internet False")
nutzer = sorted({f.name for f in MFUNK if attr_von(f)})
check(set(nutzer) == set(namen),
      "die Klammer benutzen NUR die Kachel-Laeufe (kein /support, kein Chat, keine Eingabepruefung)", nutzer)
check(all(a.attr == "scope" for f in MFUNK for a in attr_von(f)), "main.py nutzt vom Modul nur scope()")
# Jede Klammer umschliesst einen Kachel-Lauf – sonst waere etwas anderes
# (Eingabepruefung, Zusammenfassung) in die Sperre geraten.
klammern = [n for f in MFUNK for n in ast.walk(f) if isinstance(n, (ast.With, ast.AsyncWith))
            and any(isinstance(it.context_expr, ast.Call)
                    and getattr(it.context_expr.func, "attr", "") == "scope"
                    and getattr(it.context_expr.func.value, "id", "") == "_vemas_offline"
                    for it in n.items)]
check(len(klammern) == len(laeufe) and all(any(x is c for _f, c in laeufe for x in ast.walk(k)) for k in klammern),
      "jede Kachel-Klammer umschliesst genau einen Kachel-Lauf", (len(klammern), len(laeufe)))
ag_attr = sorted({a.attr for a in attr_von(ABAUM)})
check(ag_attr == ["werkzeug_grund"],
      "agent.py fragt nur werkzeug_grund (keine Markierung ueber Werkzeugaufrufe oder Verlauf)", ag_attr)
for rel in ("backend/llm.py", "backend/llm_standort.py"):
    check("vemas_offline" not in (ROOT / rel).read_text(encoding="utf-8"),
          f"{rel} kennt das Modul nicht (keine Modell-Einschraenkung)")
fremd = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "backend").rglob("*.py")
               if p.name not in ("vemas_offline.py", "main.py", "agent.py")
               and "vemas_offline" in p.read_text(encoding="utf-8", errors="replace"))
check(not fremd, "sonst benutzt kein Backend-Modul die Kachel-Klammer", fremd)

print(f"\nErgebnis: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
