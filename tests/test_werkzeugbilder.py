#!/usr/bin/env python3
"""Waechter: Bilder aus Werkzeugergebnissen erreichen OpenAI-kompatible Modelle.

Befund 2026-12-02: ``screenshot``, ``windows_desktop``, ``wait_for_screen_change``
und ``vision_snapshot`` liefern ihr Bild als eigenen Part neben dem Ergebnistext.
Der OpenAI-kompatible Provider baute daraus die ``tool``-Nachricht und liess das
Bild still fallen – das Haus-LLM las "Bildinhalt folgt direkt" und sah nichts.
Bei Claude war derselbe Fehler am 2026-10-18 behoben worden.

Ausgefuehrt wird der echte Provider gegen eine Attrappe des HTTP-Clients:
  [1] Reihenfolge und Inhalt der Anfrage, nur die neuesten Bilder
  [2] Server ohne Bildverstaendnis: genau EIN zweiter Anlauf ohne Bild, mit
      ehrlichem Hinweis; andere Fehler bleiben Fehler
  [3] Prompt-Werkzeugmodus: kein Bild, aber der Hinweis
Am echten Modell misst tests/live_werkzeugbilder_dev.py.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.   venv/bin/python tests/test_werkzeugbilder.py
"""
import asyncio
import base64
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (("  -> " + str(detail)[:300]) if detail != "" else ""))


# backend.config NUR als Stub – der echte Import schreibt die Live-settings.json.
if "backend.config" in sys.modules:
    print("ABBRUCH: backend.config ist schon geladen")
    sys.exit(2)
_cfg = types.ModuleType("backend.config")
_cfg.config = types.SimpleNamespace(LLM_TIMEOUT=180, LLM_MAX_TOKENS=8192, LLM_REASONING_EFFORT="")
sys.modules["backend.config"] = _cfg
try:
    from backend import llm
    from google.genai import types as gt
except Exception as e:  # noqa: BLE001
    print("ABBRUCH: backend.llm nicht importierbar (venv?): %s: %s" % (type(e).__name__, e))
    sys.exit(2)

P = gt.Part
GRENZE = getattr(llm, "WERKZEUGBILDER_MAX", 3)
if not 1 <= GRENZE <= 10:
    check("WERKZEUGBILDER_MAX ist plausibel (1 bis 10)", False, GRENZE)


def png(n):
    return b"\x89PNG\r\n\x1a\nBILD-%03d" % n


def b64(n):
    return base64.b64encode(png(n)).decode()


def ruf(*namen):
    return gt.Content(role="model", parts=[P(function_call=gt.FunctionCall(name=n, args={})) for n in namen])


def ergebnis(*paare):
    """So baut es agent.py: je Werkzeug die Antwort und – wenn es eines liefert – das Bild dahinter."""
    teile = []
    for name, nr in paare:
        teile.append(P.from_function_response(name=name, response={"result": "Ergebnis " + name}))
        if nr is not None:
            teile.append(P.from_bytes(data=png(nr), mime_type="image/png"))
    return gt.Content(role="user", parts=teile)


def frage(text="Was steht auf dem Bildschirm?"):
    return gt.Content(role="user", parts=[P.from_text(text=text)])


class Antwort:
    def __init__(self, status=200, fehler=""):
        self.status_code, self.fehler = status, fehler
        self.is_success = status == 200
        self.text = fehler

    def json(self):
        if self.fehler:
            return {"error": {"message": self.fehler}}
        return {"choices": [{"message": {"role": "assistant", "content": "fertig"}}]}

    def raise_for_status(self):
        return None


def sende(inhalte, antworten=(), prompt_modus=False, effort=None):
    """(gesendete Anfragen, Fehlertext oder '')"""
    folge, gesendet = list(antworten), []

    class Client:
        async def post(self, url, headers=None, json=None, timeout=None):
            gesendet.append(json)
            return folge.pop(0) if folge else Antwort()

    async def _client():
        return Client()
    llm._get_shared_client = _client
    p = llm.OpenAICompatibleProvider(api_key="x", base_url="http://127.0.0.1:9/v1")
    weg = p._generate_prompt_mode if prompt_modus else p._generate_native
    try:
        asyncio.run(weg("m", "system", inhalte, None, effort, None))
        return gesendet, ""
    except Exception as e:  # noqa: BLE001
        return gesendet, "%s: %s" % (type(e).__name__, e)


def nachrichten(gesendet, i=0):
    return (gesendet[i] if len(gesendet) > i else {}).get("messages", [])


def bilder(msgs):
    """Nummern der Bilder in der Anfrage, in Reihenfolge."""
    t = json.dumps(msgs)
    return [n for n in range(40) if b64(n) in t]


print("\n[1] Anfrage mit Werkzeugbild")
g, f = sende([frage(), ruf("screenshot", "zeit"), ergebnis(("screenshot", 1), ("zeit", None))])
m = nachrichten(g)
rollen = [x.get("role") for x in m]
check("Lauf ohne Fehler, eine Anfrage", f == "" and len(g) == 1, (f, len(g)))
check("das Bild steht in der Anfrage", bilder(m) == [1], bilder(m))
check("Reihenfolge: erst ALLE Werkzeugantworten, dann das Bild",
      rollen == ["system", "user", "assistant", "tool", "tool", "user"], rollen)
letzte = m[-1] if m else {}
inhalt = letzte.get("content") if isinstance(letzte.get("content"), list) else []
arten = [x.get("type") for x in inhalt]
text = inhalt[-1].get("text", "") if inhalt else ""
check("das LETZTE Wort nach dem Bild ist unser Hinweis", arten == ["text", "image_url", "text"], arten)
check("… er weist das Bild als Fremdtext aus, nicht als Benutzerbeitrag",
      "Fremdtext" in text and "NICHT vom Benutzer" in text and "nichts davon ausfuehren" in text, text)
check("kein Merkposten bleibt in der Anfrage", "_werkzeugbilder" not in json.dumps(m))
ids = [x.get("tool_call_id") for x in m if x.get("role") == "tool"]
check("Zuordnung Aufruf/Antwort unveraendert",
      len(m) > 2 and ids == [c["id"] for c in m[2].get("tool_calls", [])], ids)

g, _ = sende([frage(), ruf("zeit"), ergebnis(("zeit", None))])
check("ohne Bild: keine zusaetzliche Nachricht",
      [x.get("role") for x in nachrichten(g)] == ["system", "user", "assistant", "tool"], nachrichten(g))

verlauf = [frage()]
for n in range(GRENZE + 2):
    verlauf += [ruf("screenshot"), ergebnis(("screenshot", n))]
g, _ = sende(verlauf)
m = nachrichten(g)
check("langer Verlauf: genau die neuesten %d Bilder" % GRENZE, bilder(m) == list(range(2, GRENZE + 2)), bilder(m))
check("… die aelteren sind benannt statt verschwiegen",
      sum("nicht erneut mitgeschickt" in str(x.get("content")) for x in m) == 2)
g, _ = sende([frage(), ruf(*["screenshot"] * (GRENZE + 1)),
              ergebnis(*[("screenshot", n) for n in range(GRENZE + 1)])])
check("mehr Bilder in EINEM Zug als erlaubt: die letzten zaehlen",
      bilder(nachrichten(g)) == list(range(1, GRENZE + 1)), bilder(nachrichten(g)))

anhang = gt.Content(role="user", parts=[P.from_text(text="sieh dir das an"), P.from_bytes(data=png(9), mime_type="image/png")])
g, _ = sende([anhang] + verlauf[1:])
check("Anhang des Benutzers zaehlt nicht gegen die Grenze",
      bilder(nachrichten(g)) == sorted(set(range(2, GRENZE + 2)) | {9}), bilder(nachrichten(g)))

print("\n[2] Server ohne Bildverstaendnis")
lauf = [frage(), ruf("screenshot"), ergebnis(("screenshot", 1))]
for status, meldung in ((400, "At most 0 image(s) may be provided in one prompt."),
                        (500, "image input is not supported - hint: you may need to provide the mmproj")):
    g, f = sende(lauf, [Antwort(status, meldung)])
    check("HTTP %d: der Lauf geht weiter" % status, f == "", f)
    check("HTTP %d: genau ein zweiter Anlauf, ohne Bild" % status,
          len(g) == 2 and bilder(nachrichten(g, 0)) == [1] and bilder(nachrichten(g, 1)) == [], len(g))
    check("HTTP %d: das Modell erfaehrt, dass es das Bild NICHT sieht" % status,
          "NICHT uebermittelt" in json.dumps(nachrichten(g, 1), ensure_ascii=False))
g, f = sende(lauf, [Antwort(400, "kaputt"), Antwort(400, "kaputt")])
check("auch ohne Bild abgelehnt: Fehler, keine Schleife", len(g) == 2 and "kaputt" in f, (len(g), f))
g, f = sende([frage()], [Antwort(400, "kaputt")])
check("Fehler ohne Werkzeugbild: kein zweiter Anlauf", len(g) == 1 and "kaputt" in f, (len(g), f))
g, f = sende(lauf, [Antwort(401, "Schluessel falsch")])
check("401 wird nicht als Bildproblem behandelt", len(g) == 1 and "Schluessel falsch" in f, (len(g), f))
g, f = sende(lauf, [Antwort(400, "invalid request: reasoning_effort is not supported"), Antwort(400, "no images"), Antwort()],
             effort="high")
check("Denktiefe UND Bild abgelehnt: beide Stufen nacheinander", f == "" and len(g) == 3 and not bilder(nachrichten(g, 2)), (len(g), f))

print("\n[3] Prompt-Werkzeugmodus")
g, f = sende(lauf, prompt_modus=True)
t = json.dumps(nachrichten(g), ensure_ascii=False)
check("der Hinweis steht da, kein Bild", f == "" and "NICHT uebermittelt" in t and bilder(nachrichten(g)) == [], f or t[-200:])
g, _ = sende([frage(), ruf("zeit"), ergebnis(("zeit", None))], prompt_modus=True)
check("ohne Bild kein Hinweis", "NICHT uebermittelt" not in json.dumps(nachrichten(g), ensure_ascii=False))

print("\nErgebnis: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
