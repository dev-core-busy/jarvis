#!/usr/bin/env python3
"""Waechter: ein Auftrag aus Telegram laeuft auf der Hauptschleife des Dienstes, das
Senden aus dem Dienst auf der Schleife des Bots.

Der Bot hat einen eigenen Thread mit eigener Schleife. Der HTTP-Client der Modelle ist
geteilt; ein Lauf auf der Schleife des Bots scheitert mit "bound to a different event
loop" und kann den Client auch fuer den Chat unbrauchbar machen (gemessen 2026-12-04).
Bis dahin fragte der Skill ``backend.main._get_main_loop`` – die Funktion gab es nicht,
und ein ``except Exception`` schwieg.

Echt sind der Skill und ``backend/file_watcher.py``; Attrappen: Konfiguration, watchdog,
die Telegram-Objekte und der Agent.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import os
import sys
import threading
import types
from pathlib import Path

ROOT = Path(os.environ.get("JARVIS_TELEGRAM_BAUM") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))

_cfg = types.ModuleType("backend.config")      # der echte Import schreibt settings.json
_cfg.config = types.SimpleNamespace(get_skill_states=dict)
sys.modules["backend.config"] = _cfg
for _name, _felder in (("watchdog", ()), ("watchdog.observers", ("Observer",)),
                       ("watchdog.events", ("FileSystemEventHandler", "FileCreatedEvent", "FileModifiedEvent",
                                            "FileDeletedEvent", "FileMovedEvent"))):
    _m = types.ModuleType(_name)
    for _f in _felder:
        setattr(_m, _f, type(_f, (), {}))
    sys.modules[_name] = _m

OK = FAIL = 0


def check(name, gut, info=""):
    global OK, FAIL
    OK, FAIL = OK + bool(gut), FAIL + (not gut)
    print(f"  {'OK  ' if gut else 'FAIL'} {name}{'' if gut else f' – {str(info)[:300]}'}")


try:
    from backend import file_watcher as fw
    from skills.telegram import main as tg
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Import gescheitert: {type(e).__name__}: {e}")
    sys.exit(2)


class Nachricht:
    text = "Auftrag"

    def __init__(self):
        self.antworten = []

    async def reply_text(self, text, **_):
        self.antworten.append(text)


async def _tippt(**_):
    pass


def senden(dauer=0.0):
    """Eine Nachricht auf der Schleife des Bots; liefert (Antworten, Schleife des Laufs, Takte)."""
    bot = tg.TelegramBotManager("t", [], "")
    bot._agent_manager = object()
    lief_auf, takte, nachricht = [], [], Nachricht()

    async def agent(text, chat_id=None):
        lief_auf.append(asyncio.get_running_loop())
        await asyncio.sleep(dauer)
        return "fertig: " + text, []

    bot._run_agent = agent
    update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), message=nachricht,
                                   effective_user=types.SimpleNamespace(first_name="Test"))
    umfeld = types.SimpleNamespace(bot=types.SimpleNamespace(send_chat_action=_tippt))

    async def bot_schleife():
        async def takt():
            while True:
                takte.append(1)
                await asyncio.sleep(0.02)
        t = asyncio.create_task(takt())
        await asyncio.wait_for(bot._on_message(update, umfeld), 20)
        t.cancel()

    asyncio.run(bot_schleife())
    return nachricht.antworten, lief_auf, len(takte)


haupt = asyncio.new_event_loop()
threading.Thread(target=haupt.run_forever, daemon=True).start()

print("[1] vor dem Start des Dienstes")
fw._loop = None
antworten, lief_auf, _ = senden()
check("kein Lauf auf der Schleife des Bots", lief_auf == [], lief_auf)
check("der Absender erfaehrt es", len(antworten) == 1 and "startet noch" in antworten[0], antworten)

print("[2] im Betrieb")


class Beobachter:
    """Attrappe fuer watchdog.Observer."""

    def start(self):
        pass


async def dienststart():
    """Der echte Start der Trigger – er merkt sich die Hauptschleife."""
    w = fw.watcher_manager
    w._observer, w._load, w._llm_poll_task = Beobachter(), lambda: None, object()
    w.start()


try:
    asyncio.run_coroutine_threadsafe(dienststart(), haupt).result(10)
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Start der Trigger gescheitert: {type(e).__name__}: {e}")
    sys.exit(2)
antworten, lief_auf, takte = senden(dauer=0.5)
check("der Lauf liegt auf der Hauptschleife", lief_auf == [haupt], lief_auf)
check("die Antwort kommt an", antworten == ["fertig: Auftrag"], antworten)
check("der Bot bleibt waehrend des Laufs ansprechbar", takte >= 5, takte)

print("[3] Senden aus dem Dienst")


class BotAttrappe:
    """Wie telegram.Bot: die Verbindungen haengen an der Schleife des Bots."""

    def __init__(self):
        self.lief_auf, self.gesendet, self.haengt = [], [], False

    async def send_message(self, chat_id, text):
        self.lief_auf.append(asyncio.get_running_loop())
        if self.haengt:
            await asyncio.sleep(30)
        if text == "wirft":
            raise RuntimeError("Probe")
        self.gesendet.append((chat_id, text))


def aus_dienst(mgr, text):
    return asyncio.run_coroutine_threadsafe(mgr.send_message(7, text), haupt).result(15)


bot_haupt = asyncio.new_event_loop()
bot_thread = threading.Thread(target=bot_haupt.run_forever, daemon=True)
mgr, bot = tg.TelegramBotManager("t", [], ""), BotAttrappe()
check("vor dem Start des Bots: nicht gesendet, kein Absturz", aus_dienst(mgr, "a") is False)
mgr._app, mgr._loop = types.SimpleNamespace(bot=bot), bot_haupt
check("Schleife des Bots laeuft noch nicht: nicht gesendet", aus_dienst(mgr, "a") is False and not bot.lief_auf)
bot_thread.start()
check("gesendet", aus_dienst(mgr, "hallo") is True and bot.gesendet == [(7, "hallo")], bot.gesendet)
check("auf der Schleife des Bots", bot.lief_auf == [bot_haupt], bot.lief_auf)
check("ein Fehler beim Senden heisst nicht gesendet", aus_dienst(mgr, "wirft") is False)
tg.SENDE_FRIST, bot.haengt = 0.3, True
try:
    ergebnis = aus_dienst(mgr, "spaet")
except Exception as e:  # noqa: BLE001
    ergebnis = type(e).__name__
check("haengendes Senden endet mit der Frist", ergebnis is False, ergebnis)

print("[4] nach dem Ende der Hauptschleife")
haupt.call_soon_threadsafe(haupt.stop)
for _ in range(200):
    if not haupt.is_running():
        break
    threading.Event().wait(0.02)
check("eine beendete Schleife wird nicht benutzt", fw.hauptschleife() is None)

print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
