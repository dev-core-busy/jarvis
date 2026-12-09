#!/usr/bin/env python3
"""Waechter: eine Denkschleife am Laengenlimit endet nicht als "Antwort".

Vorfall ECHT 2026-12-09 (Qwen3.6 ueber LiteLLM): nach drei Werkzeugen dachte das
Modell 116 s lang 32.768 Token (= max_tokens) und lieferte weder Text noch
Werkzeugaufruf. Uebrig blieb ``llm.HINWEIS_UNVOLLSTAENDIG``, der Agent nahm ihn
als Antwort ("✅ Aufgabe abgeschlossen") – die bestellte Mail ging nie raus.

Gemessen wird die WIRKUNG der echten ``JarvisAgent._llm_schritt`` (am
Syntaxbaum aus agent.py geschnitten – agent selbst braucht fastapi):
  [1] normale Antwort / abgeschnittener Werkzeugaufruf: kein Neuversuch
  [2] Laengenlimit ohne Werkzeugaufruf: EIN Neuversuch ohne Denken, auf einer
      Kopie des Providers, Verbrauch beider Aufrufe gezaehlt
  [3] Neuversuch ebenfalls abgeschnitten / Fehler: erste Antwort, keine Schleife
  [4] echter OpenAI-kompatibler Provider: "off" + denken_aus schaltet das Denken
      in der Chat-Vorlage ab
  [5] Regeln am Syntaxbaum: alle Schritte der Agentenschleife gehen hierueber

    python3 tests/test_denkschleife.py   Exit 0 gruen, 1 rot, 2 konnte nicht laufen
"""
import ast
import asyncio
import copy
import sys
import types as _pytypes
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
        print(f"  FAIL {label}" + (f" – {str(detail)[:300]}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH (Exit 2): {grund}")
    sys.exit(2)


# backend.config nur als Attrappe – der echte Import schreibt settings.json zurueck.
_cfg_mod = _pytypes.ModuleType("backend.config")
_cfg_mod.config = _pytypes.SimpleNamespace(LLM_REASONING_EFFORT=None, LLM_MAX_TOKENS=32768)
sys.modules["backend.config"] = _cfg_mod

try:
    from backend import llm  # noqa: E402
except Exception as e:  # noqa: BLE001
    abbruch(f"backend.llm nicht importierbar: {e}")

AG = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
BAUM = ast.parse(AG)


def funktion(name, baum=BAUM):
    f = next((n for n in ast.walk(baum) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name == name), None)
    if f is None:
        abbruch(f"{name} fehlt in agent.py")
    return f


LOG = []
NS = {"_llm_abbruch_grund": llm.abbruch_grund, "_log": LOG.append, "copy": copy}
_f = funktion("_llm_schritt")
exec(compile(ast.Module([_f], []), "_llm_schritt", "exec"), NS)
llm_schritt = NS["_llm_schritt"]


def antwort(text=None, fc=None, finish="stop", aus=100):
    parts = []
    if text is not None:
        parts.append(llm.LLMPart(text=text))
    if fc:
        parts.append(llm.LLMPart(function_call=llm.MockFC(fc, {"a": 1})))
    return llm.LLMResponse(parts=parts, raw={"choices": [{"finish_reason": finish}]},
                           usage={"input_tokens": 1000, "output_tokens": aus})


SCHLEIFE = lambda: antwort(llm.HINWEIS_UNVOLLSTAENDIG, finish="length", aus=32768)  # noqa: E731


class Provider:
    """Attrappe mit der echten Signatur von generate_response."""

    def __init__(self, folge):
        self.folge = list(folge)
        self.denken_aus = False
        self.aufrufe = []

    async def generate_response(self, model, system_prompt, contents, tools=None,
                                reasoning_effort=None, temperature=None):
        self.aufrufe.append({"effort": reasoning_effort, "denken_aus": self.denken_aus,
                             "tools": tools, "contents": contents, "selbst": id(self)})
        nxt = self.folge.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


class Agent:
    def __init__(self, folge):
        self.provider = Provider(folge)
        self.status = []

    async def _send_status(self, ws, text, **kw):
        self.status.append(text)


KW = {"model": "m", "system_prompt": "s", "contents": ["verlauf"], "tools": ["t1"],
      "reasoning_effort": "high", "temperature": None}


def lauf(folge, ws="WS"):
    a = Agent(folge)
    # Aufrufe auch der KOPIE mitschreiben: die Liste ist ein geteiltes Objekt.
    r = asyncio.run(llm_schritt(a, ws, **KW))
    return a, r


# ── [1] ─────────────────────────────────────────────────────────────────────
print("[1] kein Neuversuch, wo keiner hingehoert")
a, r = lauf([antwort("Fertig.")])
if not (r and r.parts and r.parts[0].text == "Fertig." and len(a.provider.aufrufe) == 1):
    abbruch("Positivkontrolle: eine gewoehnliche Antwort kommt nicht unveraendert durch")
check(True, "Positivkontrolle: gewoehnliche Antwort unveraendert, ein Aufruf")
check(a.provider.aufrufe[0]["effort"] == "high", "erster Aufruf mit der eingestellten Stufe")
a, r = lauf([antwort(fc="mail_senden", finish="length")])
check(len(a.provider.aufrufe) == 1 and r.parts[0].function_call,
      "Laengenlimit MIT Werkzeugaufruf: kein Neuversuch (Entscheidung ist gefallen)")
a, r = lauf([antwort("Teil", finish="stop")])
check(len(a.provider.aufrufe) == 1, "sauberes Ende: kein Neuversuch")

# ── [2] ─────────────────────────────────────────────────────────────────────
print("[2] Denkschleife -> ein Neuversuch ohne Denken")
a, r = lauf([SCHLEIFE(), antwort(fc="mail_senden", aus=50)])
auf = a.provider.aufrufe
check(len(auf) == 2, "genau zwei Aufrufe", len(auf))
check(len(auf) == 2 and auf[1]["effort"] == "off", "Neuversuch mit Stufe 'off'", auf[1:])
check(len(auf) == 2 and auf[1]["denken_aus"] is True, "Neuversuch mit denken_aus", auf[1:])
check(len(auf) == 2 and auf[1]["selbst"] != auf[0]["selbst"] and a.provider.denken_aus is False,
      "…auf einer KOPIE – der geteilte Provider denkt weiter")
check(len(auf) == 2 and auf[1]["tools"] == ["t1"] and auf[1]["contents"] == ["verlauf"],
      "gleicher Verlauf, gleiche Werkzeuge")
check(r.parts and r.parts[0].function_call and r.parts[0].function_call.name == "mail_senden",
      "Ergebnis ist die Entscheidung des Neuversuchs")
check(not any(llm.HINWEIS_UNVOLLSTAENDIG[:40] in (p.text or "") for p in r.parts),
      "kein Hinweis 'nicht abschliessen' mehr in der Antwort")
check(r.usage == {"input_tokens": 2000, "output_tokens": 32818},
      "Verbrauch beider Aufrufe gezaehlt", r.usage)
check(any("verfangen" in s for s in a.status), "Benutzer sieht, dass neu gefragt wird", a.status)
a, r = lauf([SCHLEIFE(), antwort("Die Mail ist raus.")], ws=None)
check(len(a.provider.aufrufe) == 2 and r.parts[0].text == "Die Mail ist raus." and not a.status,
      "ohne Oberflaeche (headless): Neuversuch ohne Statuszeile")

# ── [3] ─────────────────────────────────────────────────────────────────────
print("[3] keine Schleife")
a, r = lauf([SCHLEIFE(), SCHLEIFE()])
check(len(a.provider.aufrufe) == 2 and r.parts[0].text == llm.HINWEIS_UNVOLLSTAENDIG,
      "Neuversuch ebenfalls abgeschnitten: erste Antwort, kein dritter Aufruf")
check(r.usage and r.usage.get("output_tokens") == 65536, "…Verbrauch beider gezaehlt", r.usage)
a, r = lauf([SCHLEIFE(), antwort("Die Mail an den Empfaenger ist vorbereitet, aber", finish="length")])
check(len(a.provider.aufrufe) == 2 and r.parts and r.parts[0].text.startswith("Die Mail"),
      "Neuversuch liefert abgeschnittenen TEXT: der Text kommt an, nicht der Hinweis",
      [p.text for p in (r.parts or [])])
a, r = lauf([SCHLEIFE(), RuntimeError("503")])
check(len(a.provider.aufrufe) == 2 and r.parts[0].text == llm.HINWEIS_UNVOLLSTAENDIG,
      "Neuversuch scheitert: erste Antwort statt Ausnahme")
a, r = lauf([SCHLEIFE(), llm.LLMResponse(parts=[], raw={"choices": [{"finish_reason": "stop"}]})])
check(r.parts and r.parts[0].text == llm.HINWEIS_UNVOLLSTAENDIG, "Neuversuch leer: erste Antwort")

# ── [4] ─────────────────────────────────────────────────────────────────────
print("[4] echter OpenAI-kompatibler Provider")
p = llm.OpenAICompatibleProvider(api_key="", base_url="http://127.0.0.1:9/v1")
k = copy.copy(p)
k.denken_aus = True
pl_k, pl_p = {}, {}
k._apply_reasoning(pl_k, llm.normalize_effort("off"))
p._apply_reasoning(pl_p, llm.normalize_effort("high"))
check(pl_k.get("chat_template_kwargs") == {"enable_thinking": False},
      "Kopie mit denken_aus: Denken in der Chat-Vorlage aus", pl_k)
check("chat_template_kwargs" not in pl_p and p.denken_aus is False,
      "Original unberuehrt", pl_p)
check(llm.normalize_effort("off") == "off", "'off' ist eine gueltige Stufe")

# ── [5] ─────────────────────────────────────────────────────────────────────
print("[5] Regeln am Syntaxbaum")


def aufrufe(baum, name):
    return [n for n in ast.walk(baum) if isinstance(n, ast.Call)
            and getattr(n.func, "attr", getattr(n.func, "id", "")) == name]


for fn in ("run_task", "_run_headless"):
    f = funktion(fn)
    gewartet = [c.args[0] for c in aufrufe(f, "_await_or_stop") if c.args]
    modell = [c for c in gewartet if isinstance(c, ast.Call)
              and ast.unparse(c.func) in ("self._llm_schritt", "self.provider.generate_response")]
    check(len(modell) >= 2 and all(ast.unparse(c.func) == "self._llm_schritt" for c in modell),
          f"{fn}: jeder Schritt der Agentenschleife geht ueber _llm_schritt",
          [ast.unparse(c.func) for c in modell])

print(f"\nBilanz: {_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
