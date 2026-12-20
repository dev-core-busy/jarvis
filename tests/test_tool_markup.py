#!/usr/bin/env python3
"""Tool-Syntax darf NIE beim Benutzer landen – und ein Selbstgespraech ist keine Antwort.

DER VORFALL (2026-08-12, ECHT, Lauf 17865353985320004, firma\\l.platz):
Auf die Bitte, 54 Adressen aus einem PDF zu extrahieren, bekam der Benutzer als
ENDANTWORT das Selbstgespraech des Modells samt Bruchstuecken der Aufruf-Syntax:

    Die PDF-Datei ist bereits von einem vorherigen Schritt als Text extrahiert
    worden … Aber warte - der Prompt enthaelt bereits den extrahierten Text …
    Ich werde den Text aus dem Prompt in eine Datei schreiben und dann parsen.
    </parameter>
    </function>
    </tool_call>

HERGANG (aus dem Verlauf auf ECHT belegt): Qwen3.6-35B hinter vLLM, natives
Tool-Calling (prompt_tool_calling=false). Das Modell schreibt Aufrufe im
Hermes-/Qwen-XML-Format; vLLM hat den Aufruf nur TEILWEISE geparst – ausgefuehrt
wurde er (die Datei entstand, siehe Werkzeug-Ergebnis "✅ Datei geschrieben:
/tmp/parse_pdf.py"), die schliessenden Marken blieben im content zurueck. Der
Agent hatte damit Text ohne Function-Call und hat ihn als Endantwort gesendet.

Bei selbst gehosteten Modellen ist das der Normalfall, nicht die Ausnahme: ein
anderer --tool-call-parser, eine Modell-Aktualisierung oder ein Abbruch an
max_tokens loesen es erneut aus. Deshalb wird die Antwort maschinell
geradegezogen statt das Modell zu bitten.

Lauf:  python3 tests/test_tool_markup.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ok = 0
fehler = 0


def pruefe(was, bedingung, detail=""):
    global ok, fehler
    if bedingung:
        ok += 1
        print(f"  \033[32m✓\033[0m {was}")
    else:
        fehler += 1
        print(f"  \033[31m✗\033[0m {was}" + (f" – {detail}" if detail else ""))


def abschnitt(t):
    print(f"\n\033[1m{t}\033[0m")


# Der Text aus dem Verlauf, Zeichen fuer Zeichen.
ECHT_ANTWORT = (
    "Die PDF-Datei ist bereits von einem vorherigen Schritt als Text extrahiert "
    "worden (im Prompt sichtbar als [PDF-Inhalt von "
    "Einsender_KIM_Anbindung_compressed.pdf]). Ich muss diesen Text nicht erneut "
    "mit pdftotext extrahieren, sondern kann direkt mit dem bereits vorliegenden "
    "Text arbeiten.\n\nLass mich den Text im Prompt analysieren und eine "
    "Python-Datei erstellen, die diesen Text verwendet.\n\nAber warte - der Prompt "
    "enthält bereits den extrahierten Text. Ich kann diesen direkt in eine Datei "
    "schreiben und dann parsen.\n\nIch werde den Text aus dem Prompt in eine Datei "
    "schreiben und dann parsen.\n</parameter>\n</function>\n</tool_call>"
)

MARKEN = ("</tool_call>", "<tool_call>", "</function>", "<function=",
          "</parameter>", "<parameter=", "<|tool_call|>")


_UEBERSPRUNGEN: list = []


def main() -> int:
    try:
        from backend.llm import berge_tool_syntax, ist_nur_selbstgespraech
    except Exception as e:
        print(f"ABBRUCH: backend.llm nicht ladbar ({e})")
        return 2

    abschnitt("1) DER GEMELDETE TEXT, wortgleich")
    rein, calls = berge_tool_syntax(ECHT_ANTWORT)
    for m in MARKEN:
        pruefe(f"keine Marke {m} mehr im Text", m not in rein)
    pruefe("kein vollstaendiger Aufruf zu bergen (nur Bruchstuecke)", calls == [],
           str([c.name for c in calls]))
    pruefe("der Fliesstext bleibt erhalten", "pdftotext" in rein and "Prompt" in rein)
    pruefe("dieser Text gilt NICHT als Antwort", ist_nur_selbstgespraech(rein),
           repr(rein[-120:]))

    abschnitt("2) Vollstaendige Aufrufe werden GEBORGEN, nicht nur entfernt")
    xml = ('Ich schreibe die Datei.\n<tool_call><function=filesystem>'
           '<parameter=action>write</parameter>'
           '<parameter=path>/tmp/parse_pdf.py</parameter>'
           '<parameter=content>print("hallo")\nprint(2)</parameter>'
           '</function></tool_call>')
    rein, calls = berge_tool_syntax(xml)
    pruefe("ein Aufruf geborgen", len(calls) == 1, str(len(calls)))
    if calls:
        c = calls[0]
        pruefe("Werkzeugname erkannt", c.name == "filesystem", c.name)
        pruefe("Parameter vollstaendig", set(c.args) == {"action", "path", "content"},
               str(sorted(c.args)))
        pruefe("Zeilenumbruch im Inhalt erhalten", c.args.get("content", "").count("\n") == 1,
               repr(c.args.get("content")))
    pruefe("Text ohne Marken", not any(m in rein for m in MARKEN), repr(rein))

    js = ('Kurz nachgesehen.\n<tool_call>\n{"name": "shell_execute", '
          '"arguments": {"command": "ls -la /tmp", "timeout": 30}}\n</tool_call>')
    rein, calls = berge_tool_syntax(js)
    pruefe("JSON-Form geborgen", len(calls) == 1 and calls[0].name == "shell_execute",
           str([c.name for c in calls]))
    if calls:
        pruefe("Argumente typrichtig (Zahl bleibt Zahl)",
               calls[0].args.get("timeout") == 30, repr(calls[0].args))

    abschnitt("3) Werte werden richtig gedeutet")
    x = ('<function=cron_create><parameter=once>true</parameter>'
         '<parameter=n>42</parameter><parameter=liste>[1, 2]</parameter>'
         '<parameter=text>nicht: json</parameter></function>')
    _, calls = berge_tool_syntax(x)
    a = calls[0].args if calls else {}
    pruefe("true -> bool", a.get("once") is True, repr(a.get("once")))
    pruefe("42 -> int", a.get("n") == 42, repr(a.get("n")))
    pruefe("Liste -> list", a.get("liste") == [1, 2], repr(a.get("liste")))
    pruefe("Text bleibt Text", a.get("text") == "nicht: json", repr(a.get("text")))

    abschnitt("4) Echte Antworten bleiben unangetastet")
    for t in (
        "Die Auswertung ergab 54 Adressen. Die wichtigsten drei:\n- Otterberg\n- "
        "Heiligenhaus\n- Neubrandenburg",
        "Der Umsatz lag bei 1.216.500 EUR, das sind 12 % mehr als im Vorquartal.",
        "Ich habe 54 Einträge extrahiert und in eine Tabelle geschrieben.",
        "In der Datei stehen 3 Zeilen mit Fehlern; Zeile 7 ist unvollständig.",
    ):
        rein, calls = berge_tool_syntax(t)
        pruefe(f"unveraendert: {t[:42]}…", rein == t and not calls)
        pruefe(f"gilt als Antwort: {t[:42]}…", not ist_nur_selbstgespraech(rein))

    abschnitt("4b) Ein '<' ist noch keine Tool-Syntax (ECHT 2026-11-05)")
    # Positivkontrolle: dieser Weg MUSS Klammerzeilen weiter entfernen, sonst
    # waeren die Pruefungen darunter auch ohne jede Bereinigung gruen.
    verwaist = 'Das Ergebnis steht fest.\n<tool_call>\n{"name": \n}\n</tool_call>\n}'
    rein, _ = berge_tool_syntax(verwaist)
    pruefe("Kontrolle: mit echter Tool-Marke verschwinden verwaiste Klammern",
           "}" not in rein and "Ergebnis" in rein, repr(rein))
    for name, t in (
        ("JSON mit Platzhalter", '{\n  "loesung": "fuser <Pfad> ausfuehren",\n'
                                 '  "schlagworte": [\n    "a"\n  ]\n}'),
        ("JSON mit SQL-Vergleich", '{\n  "loesung": "WHERE a < b",\n  "x": [\n  ]\n}'),
        ("C-Code", '```c\nfor (i = 0; i < n; i++) {\n    f(i);\n}\n```'),
        ("HTML-Code", '```html\n<script>\nfunction f() {\n  return 1;\n}\n</script>\n```'),
    ):
        rein, calls = berge_tool_syntax(t)
        pruefe(f"Zeichen fuer Zeichen unveraendert: {name}", rein == t and not calls, repr(rein))

    abschnitt("5) Selbstgespraech-Erkennung ist ENG gefasst")
    pruefe("reine Absicht wird erkannt",
           ist_nur_selbstgespraech("Ich werde jetzt die Datei schreiben und dann parsen."))
    pruefe("englische Absicht wird erkannt",
           ist_nur_selbstgespraech("Let me write the file and parse it."))
    pruefe("Absicht MIT Ergebnis gilt als Antwort",
           not ist_nur_selbstgespraech(
               "Ich habe die Datei geschrieben. Ergebnis: 54 Adressen gefunden."))
    pruefe("langer Text gilt als Antwort",
           not ist_nur_selbstgespraech("Ich werde erklaeren. " + "Fachtext. " * 90))
    pruefe("leerer Text ist keine Antwort", ist_nur_selbstgespraech(""))
    # Review 2026-12-18: eine kurze, fertige Antwort mit Hoeflichkeitsfloskel am
    # Ende ist eine Antwort, kein Selbstgespraech (sonst ueberfluessiger Nachschlag).
    pruefe("Antwort mit 'Lass mich wissen, ob …' gilt als Antwort",
           not ist_nur_selbstgespraech("Der Server laeuft wieder. Lass mich wissen, ob du weitere Details brauchst."))
    pruefe("Antwort mit 'Let me know …' gilt als Antwort",
           not ist_nur_selbstgespraech("The server is back up. Let me know whether you need more."))
    pruefe("Floskel hebt eine echte Absicht davor NICHT auf",
           ist_nur_selbstgespraech("Ich werde jetzt die Datei schreiben. Lass mich wissen, ob das passt."))

    abschnitt("6) Verdrahtung im Provider und im Agenten")
    llm_src = (ROOT / "backend" / "llm.py").read_text(encoding="utf-8")
    ag_src = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
    # Seit llm.py den Inhalt ueber `inhalt_als_text(...)` liest (der kommt auch
    # mit Inhalt als LISTE zurecht), stand hier eine veraltete Schreibweise –
    # der Waechter war damit rot, obwohl bereinigt wird (2026-10-25).
    pruefe("Provider bereinigt den content",
           re.search(r"berge_tool_syntax\((?:str|inhalt_als_text)\(message\[", llm_src)
           is not None)
    pruefe("geborgene Aufrufe werden zu Function-Calls",
           "_geborgen and not message.get(\"tool_calls\")" in llm_src)
    pruefe("kein doppelter Aufruf, wenn der Server schon geparst hat",
           "sonst wuerde ein Aufruf doppelt" in llm_src)
    pruefe("Agent hat die zweite Schicht", "_ohne_tool_markup" in ag_src)
    pruefe("Selbstgespraech setzt _answer_sent NICHT", "_nur_absicht" in ag_src)
    pruefe("kein print/_log-Fehler: llm.py nutzt print",
           "_log(" not in llm_src.split("def berge_tool_syntax")[1][:4000])

    abschnitt("7) ECHTER Lauf: der Benutzer sieht keine Marken und bekommt eine Antwort")
    # Braucht fastapi (agent.py). Fehlt es, wird der Abschnitt ausdruecklich
    # uebersprungen statt gruen gemeldet.
    try:
        import asyncio
        from google.genai import types            # noqa: F401
        import backend.agent as A
        from backend.llm import LLMResponse
        machbar = True
    except Exception as e:                        # noqa: BLE001
        print(f"  (uebersprungen: {type(e).__name__}: {e})")
        _UEBERSPRUNGEN.append(f"echter Lauf ({type(e).__name__}: {e})")
        machbar = False

    if machbar:
        class WSAttrappe:
            def __init__(self):
                self.nachrichten = []

            async def send_json(self, msg):
                self.nachrichten.append(msg)

            def endantworten(self):
                return [m["message"] for m in self.nachrichten
                        if m.get("type") == "status" and m.get("highlight")
                        and not m.get("intermediate")]

            def alle(self):
                return [str(m.get("message", "")) for m in self.nachrichten]

        def teil(t):
            return types.Part.from_text(text=t)

        class Stub:
            def __init__(self, folge):
                self.folge = list(folge)
                self.aufrufe = []

            async def generate_response(self, model=None, system_prompt=None,
                                        contents=None, tools=None, **kw):
                self.aufrufe.append({"tools": bool(tools)})
                parts = self.folge.pop(0) if self.folge else [teil("Standardantwort")]
                return LLMResponse(parts=parts, raw=None, usage={})

        try:
            # ERST Attrappe und Anbieter festlegen, DANN bauen: der Konstruktor
            # ruft get_provider – ohne Server-Konfiguration (CI) starb er am
            # echten Google-Anbieter (2026-10-25, wie test_empty_answer).
            halter = {"s": None}
            A.get_provider = lambda *a, **kw: halter["s"]
            A.JarvisAgent.LLM_PROVIDER = property(lambda self: "openai_compatible")
            agent = A.JarvisAgent()

            # 1. Antwort: genau der gemeldete Muell. 2. Antwort: echtes Ergebnis
            # (das holt der Nachschlag).
            stub = Stub([[teil(ECHT_ANTWORT)],
                         [teil("Ich habe 54 Adressen extrahiert. Die Liste liegt bereit.")]])
            halter["s"] = stub
            agent.provider = stub
            agent._user_histories.clear()
            ws = WSAttrappe()
            outcome = asyncio.run(agent.run_task("Extrahiere die Adressen", ws,
                                                 username="jarvis"))

            alles = "\n".join(ws.alle())
            for m in MARKEN:
                pruefe(f"nichts vom Benutzer Sichtbaren enthaelt {m}", m not in alles)
            pruefe("es wurde ein zweites Mal gefragt (Nachschlag)", len(stub.aufrufe) >= 2,
                   str(len(stub.aufrufe)))
            # Seit 2026-12-13 (Vorfall ECHT, angekuendigte Mail nie gesendet): der
            # Text endet mit einer Ankuendigung ("Ich werde den Text … schreiben"),
            # also wird ZUERST einmal MIT Werkzeugen nachgefasst – genau das, was
            # der verstuemmelte Aufruf tun wollte. Kein Neustart des Laufs: der
            # Verlauf bleibt, nichts laeuft doppelt. Der werkzeuglose Nachschlag
            # bleibt der Rueckfall (naechster Fall).
            pruefe("das Nachfassen bietet Werkzeuge an (verstuemmelter Aufruf nachholbar)",
                   len(stub.aufrufe) >= 2 and stub.aufrufe[1]["tools"] is True,
                   str(stub.aufrufe))
            end = ws.endantworten()
            pruefe("der Benutzer bekommt am Ende ein echtes Ergebnis",
                   any("54 Adressen" in t for t in end), str(end)[:200])
            pruefe("das Selbstgespraech gilt NICHT als Endantwort",
                   not any("Aber warte" in t for t in end), str(end)[:200])
            pruefe("Lauf-Ergebnis ist nicht 'empty'", outcome != "empty", str(outcome))

            # Rueckfall: auch nach dem Nachfassen nur Selbstgespraech -> der
            # Nachschlag laeuft OHNE Werkzeuge und liefert das Ergebnis.
            stub = Stub([[teil(ECHT_ANTWORT)],
                         [teil("Lass mich das noch einmal ansehen.")],
                         [teil("Ich habe 54 Adressen extrahiert. Die Liste liegt bereit.")]])
            halter["s"] = stub
            agent.provider = stub
            agent._user_histories.clear()
            ws = WSAttrappe()
            outcome = asyncio.run(agent.run_task("Extrahiere die Adressen", ws,
                                                 username="jarvis"))
            pruefe("Rueckfall: der Nachschlag lief OHNE Werkzeuge",
                   len(stub.aufrufe) == 3 and stub.aufrufe[-1]["tools"] is False,
                   str(stub.aufrufe))
            pruefe("Rueckfall: der Benutzer bekommt am Ende ein echtes Ergebnis",
                   any("54 Adressen" in t for t in ws.endantworten()),
                   str(ws.endantworten())[:200])
        except Exception as e:                    # noqa: BLE001
            pruefe(f"echter Lauf durchfuehrbar ({type(e).__name__}: {e})", False)

    print(f"\n{ok} ok, {fehler} Fehler ({ok + fehler} Pruefungen)")
    # Uebersprungen ist nicht bestanden (2026-10-25, Regel wie in den anderen
    # Waechtern): ohne fastapi lief der echte Lauf nicht, und Exit 0 sah aus
    # wie bestanden.
    if not fehler and _UEBERSPRUNGEN:
        print("UNVOLLSTAENDIG (Exit 2): uebersprungen – " + "; ".join(_UEBERSPRUNGEN))
        return 2
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
