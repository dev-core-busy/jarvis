"""Client fuer den Root-Broker (backend/broker/daemon.py).

Nutzung im Backend:
    from backend import broker_client
    res = await broker_client.call("systemctl", {"action": "restart", "unit": "jarvis.service"}, user=...)
    res = broker_client.call_sync(...)   # aus Threads / Sync-Kontexten

Rueckgabe-Dict: {ok, decision(allowed|pending|denied|...), key, rc, stdout, stderr, error, result}

Fallback-Modi (fuer nicht migrierte Alt-Installationen, Backend laeuft als root):
- Socket vorhanden  -> Broker (normaler, getrennter Betrieb)
- Socket fehlt, euid==0 -> lokale Ausfuehrung ueber dieselbe ops-Registry
  (inkl. Policy + Audit – Verhalten identisch, nur ohne Prozess-Trennung)
- Socket fehlt, unprivilegiert -> Fehler "Broker nicht erreichbar"
"""

import asyncio
import json
import os
import socket
import time

from backend.broker import SOCKET_PATH

DEFAULT_TIMEOUT = 120


def mode() -> str:
    """'broker' | 'local-root' | 'none' – fuer Status-Anzeigen."""
    if os.path.exists(SOCKET_PATH):
        return "broker"
    if os.geteuid() == 0:
        return "local-root"
    return "none"


def _local_dispatch(op: str, args: dict, user: str, stream_cb) -> dict:
    """Fallback: direkte Ausfuehrung im eigenen (root-)Prozess."""
    from backend.broker import ops

    # Meta-Ops ueber DIESELBE Fassung wie der Daemon (backend/broker/meta.py) –
    # hier stand bis 2026-09-29 eine zweite, die beim Loeschen nicht protokollierte.
    from backend.broker import meta
    antwort = meta.behandeln(op, args or {}, peer=f"lokal uid={os.geteuid()}")
    if antwort is not None:
        return antwort
    return ops.dispatch(op, args or {}, user, stream_cb)


def call_sync(op: str, args: dict | None = None, *, user: str = "",
              timeout: int = DEFAULT_TIMEOUT, stream_cb=None) -> dict:
    """Synchroner Broker-Aufruf (fuer Threads/Sync-Code). stream_cb(line) wird
    fuer Live-Ausgabezeilen aufgerufen (sofern die Op streamt).

    Sensibler Lauf (backend/sensibel.py): das Merkmal reist als Argument
    ``sensibel`` mit – der Broker ist ein eigener Prozess und sieht die
    ContextVar nicht. Er schwaerzt dann Journalzeile und Audit bis auf die
    Metadaten (``ops.redact_args``). ``to_thread`` kopiert den Kontext, der
    asynchrone Weg landet also ebenfalls hier."""
    try:
        from backend import sensibel as _sens
        if _sens.aktiv():
            args = {**(args or {}), "sensibel": True}
    except Exception:  # noqa: BLE001
        pass
    if not os.path.exists(SOCKET_PATH):
        if os.geteuid() == 0:
            return _local_dispatch(op, args or {}, user, stream_cb)
        return {"ok": False, "decision": "unreachable",
                "error": "Root-Broker nicht erreichbar (jarvis-broker.service laeuft nicht?)"}

    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout + 60)   # Netz-Timeout > Op-Timeout (Broker meldet selbst)
        try:
            s.connect(SOCKET_PATH)
        except (FileNotFoundError, ConnectionRefusedError, PermissionError) as e:
            # Der Auftrag hat den Broker NICHT erreicht (Socket gerade angelegt,
            # noch ohne Rechte oder ohne Zuhoerer) – anders als ein Abbruch
            # danach darf das wiederholt werden (call_wartend).
            return {"ok": False, "decision": "unreachable", "error": f"Root-Broker nicht erreichbar ({e.strerror})"}
        req = json.dumps({"op": op, "args": args or {}, "user": user,
                          "timeout": timeout}, ensure_ascii=False) + "\n"
        s.sendall(req.encode())

        buf = b""
        f = s.makefile("rb")
        for raw in f:
            try:
                msg = json.loads(raw.decode("utf-8", errors="replace"))
            except Exception:  # noqa: BLE001
                continue
            if msg.get("type") == "stream":
                if stream_cb:
                    try:
                        stream_cb(msg.get("line", ""))
                    except Exception:  # noqa: BLE001
                        pass
                continue
            if msg.get("type") == "result":
                msg.pop("type", None)
                return msg
        return {"ok": False, "decision": "error",
                "error": "Broker-Verbindung ohne Ergebnis beendet"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "decision": "error", "error": f"Broker-Fehler: {e}"}
    finally:
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass


async def call(op: str, args: dict | None = None, *, user: str = "",
               timeout: int = DEFAULT_TIMEOUT, stream_cb=None) -> dict:
    """Asynchroner Broker-Aufruf. stream_cb darf eine Coroutine-Funktion sein –
    Zeilen werden dann in den Event-Loop uebergeben (Live-Streaming ins WS)."""
    loop = asyncio.get_running_loop()

    if stream_cb is not None and asyncio.iscoroutinefunction(stream_cb):
        _async_cb = stream_cb

        def _cb(line):
            asyncio.run_coroutine_threadsafe(_async_cb(line), loop)
    else:
        _cb = stream_cb

    return await asyncio.to_thread(call_sync, op, args, user=user,
                                   timeout=timeout, stream_cb=_cb)


async def call_wartend(op: str, args: dict | None = None, *, user: str = "",
                       timeout: int = DEFAULT_TIMEOUT, warte_s: float = 180, schritt_s: float = 2) -> dict:
    """Wie ``call``, wartet aber bis zu ``warte_s`` auf einen Broker, der noch
    nicht bereit ist – fuer Auftraege beim Systemstart. ``After=`` in der Unit
    genuegt dafuer nicht: der Broker gilt systemd schon als gestartet, waehrend
    er noch seine Kopie installiert (DEV 2026-12-02: Auftrag eine Sekunde vor
    "Bereit", ECHT 2026-11-13 ebenso).

    Wiederholt wird NUR ``unreachable``: dann ist nachweislich nichts ausgefuehrt
    worden. Jede andere Antwort gilt sofort – ein vom Dateiserver abgelehntes
    Kennwort zu wiederholen sperrte das Konto im Verzeichnis."""
    ende = time.monotonic() + warte_s
    while True:
        res = await call(op, args, user=user, timeout=timeout)
        if res.get("decision") != "unreachable" or time.monotonic() >= ende:
            return res
        await asyncio.sleep(schritt_s)


def _sysctl_args(action: str, unit: str, context: str) -> dict:
    args = {"action": action, "unit": unit}
    if context:
        # Rein informativer Ausloeser fuers Audit-Log (ops.py liest args["_context"]) –
        # fliesst nie in Policy/Befehl ein.
        args["_context"] = context
    return args


async def systemctl(action: str, unit: str, *, user: str = "", context: str = "") -> dict:
    """Komfort-Wrapper fuer die haeufigste Operation."""
    return await call("systemctl", _sysctl_args(action, unit, context), user=user, timeout=90)


def systemctl_sync(action: str, unit: str, *, user: str = "", context: str = "") -> dict:
    return call_sync("systemctl", _sysctl_args(action, unit, context), user=user, timeout=90)
