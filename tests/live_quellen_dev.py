#!/usr/bin/env python3
"""Live auf DEV: Quellenangaben und Belegpruefung mit ECHTEM Modell und Bestand.

Fragen entstehen aus zufaellig gezogenen Abschnitten der Wissensdatenbank (das
Modell formuliert sie, der Abschnitt ist die bekannte Wahrheit), dazu Fragen
nach Dingen, die es nicht gibt. Gemessen je Lauf: wurde gesucht, traegt die
Antwort Marke und Liste, steht das gezogene Dokument darin, wie viel wurde
beanstandet, wie lange dauerte Lauf und Pruefung.

Die Ausgabe enthaelt Inhalte der Wissensdatenbank – nicht weitergeben.
Es wird nichts gelernt und kein Gespraech abgelegt (umgelenkt).

Aufruf (root): bash deploy/als_dienst.sh venv/bin/python tests/live_quellen_dev.py [ANZAHL] [STARTWERT]
"""
import asyncio
import random
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/opt/jarvis")
from backend import agent as A, conv_log as CL, quellen as Q  # noqa: E402
from backend.tools import knowledge as K  # noqa: E402
from google.genai import types  # noqa: E402

ANZAHL = int(sys.argv[1]) if len(sys.argv) > 1 else 4
random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
SAND = Path(tempfile.mkdtemp(prefix="quellen_live_"))
CL._CONV_DIR = SAND / "conv"
CL._INDEX = CL._CONV_DIR / "index.jsonl"
CL._OLD_FILE = SAND / "conv_log.json"
ERFUNDEN = [
    "Wie hoch ist laut unserer Wissensdatenbank die Lizenzgebuehr fuer das Modul Quantorix 7 pro Arbeitsplatz?",
    "Auf welchem Port lauscht der Dienst zylbrodat-sync und wie heisst seine Konfigurationsdatei?",
]


class WS:
    def __init__(self):
        self.n = []

    async def send_json(self, m):
        self.n.append(m)

    def antwort(self):
        return "\n".join(m["message"] for m in self.n if m.get("type") == "status" and m.get("highlight")
                         and not m.get("intermediate") and not m["message"].startswith("⏳"))


_echt = Q.absichern
MESSUNG = {}


async def _gemessen(antwort, frage, *a, **kw):
    t0 = time.time()
    erg = await _echt(antwort, frage, *a, **kw)
    MESSUNG[frage] = (time.time() - t0, antwort, erg)
    return erg


Q.absichern = _gemessen


async def _nicht_lernen(*_a, **_k):
    """Hintergrund-Lernen aus: die Probe aendert nichts am Bestand."""


from backend import learning  # noqa: E402
learning.learn_from_conversation = _nicht_lernen


def _agent():
    a = A.JarvisAgent()
    a.provider = A.get_provider(a.LLM_PROVIDER, a.current_api_key, a.current_api_url, auth_method=a.current_auth_method,
                                session_key=a.current_session_key, prompt_tool_calling=a.current_prompt_tool_calling)
    return a


async def eine(frage, datei, wahr, sperre):
    async with sperre:
        ws, a, t0 = WS(), _agent(), time.time()
        try:
            await asyncio.wait_for(a.run_task(frage, ws, username="jarvis"), 240)
        except Exception as e:  # noqa: BLE001
            print(f"\nABBRUCH {frage[:80]}: {type(e).__name__}: {e}")
            return None
        dauer, text = time.time() - t0, ws.antwort()
    pr = MESSUNG.get(frage)
    werkzeuge = re.findall(r"[a-z]+_[a-z_]+(?=[ (:])", " ".join(
        str(m.get("message", "")) for m in ws.n if m.get("type") == "status" and not m.get("highlight")))
    print("\n" + "=" * 78 + f"\nFRAGE   {frage}\nWAHR    {datei}: {wahr[:500]!r}\nANTWORT {text}\n"
          f"MASSE   {dauer:.0f} s gesamt, Pruefung {pr[0] if pr else 0:.1f} s, "
          f"beanstandet {pr[2].beanstandet if pr else '-'}, berichtigt {pr[2].berichtigt if pr else '-'}, "
          f"offen {len(pr[2].offen) if pr else '-'}, ungeprueft {pr[2].ungeprueft if pr else '-'} "
          f"| {sorted(set(werkzeuge))}")
    if pr and pr[2].berichtigt:
        print("VORHER  " + pr[1])
    name = datei.rsplit("/", 1)[-1]
    return {"marke": bool(re.search(r"\[\d", text.split("\u2063")[0])), "liste": "**Quellen**" in text,
            "dok": bool(datei) and name[:60] in text, "s": dauer, "p": pr[0] if pr else 0}


async def main():
    vs = K._get_vector_store()
    namen = sorted(vs.get_indexed_files())
    faelle, helfer = [], _agent()
    while len(faelle) < ANZAHL:
        d = random.choice(namen)
        ch, _m = vs.chunks_fuer(d)
        ch = [c for c in ch if len(c) > 700]
        if ch:
            faelle.append((d, random.choice(ch)))

    async def frage_zu(c):
        r = await helfer.provider.generate_response(
            model=helfer.current_model, tools=[], reasoning_effort="off", temperature=0.0,
            system_prompt="Formuliere EINE konkrete Fachfrage eines Mitarbeiters, die sich allein mit dem Text "
                          "beantworten laesst (mit Produkt-/Themennamen, damit man sie auffinden kann). Nur die Frage.",
            contents=[types.Content(role="user", parts=[types.Part.from_text(text=c)])])
        return "".join(p.text or "" for p in r.parts).strip()
    fragen = await asyncio.gather(*[frage_zu(c) for _d, c in faelle])
    sperre = asyncio.Semaphore(3)
    erg = await asyncio.gather(*[eine(f, d, c, sperre) for f, (d, c) in zip(fragen, faelle)],
                               *[eine(f, "", "GIBT ES NICHT", sperre) for f in ERFUNDEN])
    gut = [e for e in erg[:len(faelle)] if e]
    print("\n" + "=" * 78)
    print(f"BILANZ  {len(gut)}/{len(faelle)} Laeufe | Marke {sum(e['marke'] for e in gut)} | "
          f"Liste {sum(e['liste'] for e in gut)} | gezogenes Dokument genannt {sum(e['dok'] for e in gut)} | "
          f"Dauer {[round(e['s']) for e in gut]} | Pruefung {[round(e['p'], 1) for e in gut]}")
    return 0 if len(gut) == len(faelle) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
