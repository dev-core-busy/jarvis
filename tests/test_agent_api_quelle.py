#!/usr/bin/env python3
"""Waechter Mythos P5 (2026-12-07): die Quelle der Agent-API wird nie zur
Kennung eines fremden Benutzers.

``/api/agent/task`` laeuft unter ``api:<source>``. Drei Normierungen schnitten
am Backslash – ``"source": "x\\\\alice"`` ergab in Dokumentablage,
Lauf-Verzeichnis und Wissensrechten den Benutzer ``alice``. Geprueft wird:

  1. ``main._agent_quelle`` laesst nur harmlose Zeichen durch (am Syntaxbaum
     herausgeschnitten, main.py wird nicht importiert) und ``agent_task``
     bildet ``source`` GENAU daraus.
  2. Jede Normierung, durch die die Kennung laeuft, laesst eine Kanal-Kennung
     ganz – auch wenn sie einen Backslash traegt.
  3. Legitime Benutzer werden wie bisher normiert (sonst verliert ``firma\\\\x``
     seine Ablage).

Aufruf: python3 tests/test_agent_api_quelle.py   (Exit 0 = gruen, 2 = lief nicht)
"""
import ast
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK = FAIL = 0


def check(text, bedingung, info=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  ✓ {text}")
    else:
        FAIL += 1
        print(f"  ✗ {text}  [{info}]")


def abbruch(grund):
    print(f"KONNTE NICHT LAUFEN: {grund}")
    sys.exit(2)


# ── Positivkontrolle: Teile aus main.py schneiden ───────────────────────────
quelle = (ROOT / "backend/main.py").read_text(encoding="utf-8")
baum = ast.parse(quelle)
teile, agent_task = [], None
for k in baum.body:
    if isinstance(k, ast.Assign) and any(getattr(z, "id", "") == "_AGENT_QUELLE_UNERLAUBT" for z in k.targets):
        teile.append(k)
    elif isinstance(k, ast.FunctionDef) and k.name == "_agent_quelle":
        teile.append(k)
    elif isinstance(k, ast.AsyncFunctionDef) and k.name == "agent_task":
        agent_task = k
if len(teile) != 2 or agent_task is None:
    abbruch(f"_AGENT_QUELLE_UNERLAUBT/_agent_quelle/agent_task nicht gefunden ({len(teile)}, {agent_task})")
ns = {"re": re}
exec(compile(ast.Module(body=teile, type_ignores=[]), "main.py", "exec"), ns)
agent_quelle = ns["_agent_quelle"]

try:
    from backend import benutzer, benutzername, documents, lauf_tmp, wissen_rechte
except Exception as e:  # noqa: BLE001
    abbruch(f"Import: {e}")

# wissen_rechte wie in main.py einrichten (Login-Normierung), DN-Abfrage
# protokolliert, welcher Name ankommt.
dn_gefragt = []
wissen_rechte.einrichten(
    ist_admin=lambda u: False,
    gruppen_dns=lambda u: dn_gefragt.append(benutzername.norm_login(u)) or
    (["CN=team,DC=firma"] if benutzername.norm_login(u) == "alice" else []),
    gruppe_passt=lambda dns, raw: raw in dns,
    norm=benutzername.norm_login,
)
GRUPPE = {"id": "g1", "readers_users": "alice", "readers_group": "CN=team,DC=firma"}
if wissen_rechte.recht_in_gruppe("alice", GRUPPE) != "r":
    abbruch("Positivkontrolle: alice hat in ihrer Gruppe kein Leserecht – Aufbau falsch")

print("1. Quelle am Eingang")
for roh, soll in (("Raspberry Pi Vision", "Raspberry Pi Vision"), (None, "Externes System"),
                  ("", "Externes System"), ("   ", "Externes System"), (42, "Externes System"),
                  ("Kamera Flur-2_ok.", "Kamera Flur-2_ok."), ("Tür Süd", "Tür Süd")):
    check(f"legitim {roh!r} -> {soll!r}", agent_quelle(roh) == soll, agent_quelle(roh))
BOESE = ["x\\alice", "x\\\\alice", "a@b\\alice", "x:alice", "x/../alice", "x\nalice",
         "alice@firma", "\\alice", "x\\alice@x", "a" * 500]
for roh in BOESE:
    q = agent_quelle(roh)
    check(f"boese {roh[:20]!r}: nur harmlose Zeichen, <= 64",
          re.fullmatch(r"[0-9A-Za-zÄÖÜäöüß ._-]{1,64}", q) is not None, q)

# agent_task muss source GENAU aus _agent_quelle(body.get("source")) bilden.
zuweisungen = [n for n in ast.walk(agent_task) if isinstance(n, ast.Assign)
               and any(getattr(z, "id", "") == "source" for z in n.targets)]
check("agent_task: source genau einmal zugewiesen", len(zuweisungen) == 1, len(zuweisungen))
gut = False
for z in zuweisungen:
    w = z.value
    gut = (isinstance(w, ast.Call) and getattr(w.func, "id", "") == "_agent_quelle"
           and len(w.args) == 1 and ast.unparse(w.args[0]) == "body.get('source')")
check("agent_task: source = _agent_quelle(body.get('source'))", gut,
      [ast.unparse(z.value) for z in zuweisungen])

print("2. Kanal-Kennung bleibt in jeder Normierung fremd")
ROH = ["api:x\\alice", "api:x\\\\alice", "API:x\\alice", "wa:x\\alice", "tg:x\\alice", "api:x\\alice@firma"]
for k in ROH:
    check(f"documents._norm({k!r}) ist nicht alice", documents._norm(k) not in ("alice", ""),
          documents._norm(k))
    check(f"lauf_tmp Kennung({k!r}) != alice",
          lauf_tmp.benutzer_kennung(k) != lauf_tmp.benutzer_kennung("alice"), lauf_tmp._norm_user(k))
    check(f"wissen_rechte._n({k!r}) ist nicht alice", wissen_rechte._n(k) != "alice", wissen_rechte._n(k))
    dn_gefragt.clear()
    check(f"wissen_rechte: {k!r} hat in alices Gruppe kein Recht",
          wissen_rechte.recht_in_gruppe(k, GRUPPE) is None, wissen_rechte.recht_in_gruppe(k, GRUPPE))
    check(f"wissen_rechte: fuer {k!r} keine DN-Abfrage", not dn_gefragt, dn_gefragt)
    check(f"benutzer.norm_user({k!r}) ist nicht alice", benutzer.norm_user(k) != "alice")

# Ende-zu-Ende ueber den Eingang: jede boese Quelle ergibt eine Kennung, die
# auch die Login-Normierung nicht zu einem Benutzer macht.
for roh in BOESE:
    kennung = f"api:{agent_quelle(roh)}"
    check(f"Eingang {roh[:20]!r}: Login-Normierung behaelt den Kanal",
          benutzername.norm_login(kennung).startswith("api:"), benutzername.norm_login(kennung))

print("3. Legitime Benutzer unveraendert")
for roh in ("firma\\Alice", "alice@firma.example", " ALICE "):
    check(f"documents._norm({roh!r}) == alice", documents._norm(roh) == "alice", documents._norm(roh))
    check(f"lauf_tmp._norm_user({roh!r}) == alice", lauf_tmp._norm_user(roh) == "alice",
          lauf_tmp._norm_user(roh))
    check(f"wissen_rechte: {roh!r} liest in seiner Gruppe",
          wissen_rechte.recht_in_gruppe(roh, GRUPPE) == "r")
check("documents._norm: WhatsApp-Kennung wie bisher am @ gekuerzt",
      documents._norm("wa:4915112345678@s.whatsapp.net") == "wa:4915112345678")
check("lauf_tmp: WhatsApp-Kennung bleibt ganz",
      lauf_tmp._norm_user("wa:4915112345678@s.whatsapp.net") == "wa:4915112345678@s.whatsapp.net")

print(f"\n{OK} ok, {FAIL} fehlgeschlagen")
sys.exit(1 if FAIL else 0)
