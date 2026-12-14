"""Desktop Tool – Maus, Tastatur und Fenster-Steuerung."""

import asyncio
import os
import re
import shlex
from pathlib import Path

from backend.tools.base import BaseTool


def _get_env() -> dict:
    return os.environ.copy()


# Befund Mythos 5.2 P14 (2026-12-07): Koordinaten, Tasten, Fenster-ID und Texte
# kamen vom Modell in Shell-Zeilen (``xdotool key {keys}``, ``wmctrl -i -a
# {window_id}``) – ``keys="ctrl+c; id"`` lief als Dienstbenutzer, ohne Sandbox
# und ohne Bestaetigungskarte. Seitdem laeuft jeder Aufruf als Argumentliste ohne
# Shell; Zahlen und Fenster-IDs sind geprueft, freier Text ist genau EIN Argument
# (bzw. kommt ueber stdin) und beginnt dort, wo er als Option gelesen wuerde,
# nie mit '-'.
_ZAHL = re.compile(r"[+-]?\d{1,6}", re.ASCII)
_FENSTER_ID = re.compile(r"0[xX][0-9a-fA-F]{1,8}|\d{1,10}", re.ASCII)
_MAX_SCROLL = 100
# Befund Mythos 5.2 Q12: ``xdotool key`` beendet die Tastenliste am ersten Wort,
# das ein xdotool-BEFEHL ist (Vergleich ohne Gross-/Kleinschreibung), und fuehrt
# ab dort weiter aus – ``keys="ctrl+c exec sh -c …"`` startete ein Programm
# (auf Xvfb gemessen, auch mit ``EXEC``). Erlaubt sind deshalb nur Tastennamen
# und Kombinationen aus [A-Za-z0-9_+] UND kein Wort, das ein Befehlsname ist.
# Die Liste deckt xdotool 3.20160805 (``xdotool help``) und die Befehle neuerer
# Fassungen ab (windowstate, windowquit, windowlower, getwindowclassname …).
_TASTE = re.compile(r"[A-Za-z0-9_+]+", re.ASCII)
_XDOTOOL_BEFEHLE = frozenset("""
    behave behave_screen_edge click exec get_desktop get_desktop_for_window
    get_desktop_viewport get_num_desktops getactivewindow getchildwindows
    getdisplaygeometry getmouselocation getwindowclassname getwindowfocus
    getwindowgeometry getwindowname getwindowpid help key keydown keyup
    mousedown mousemove mousemove_relative mouseup search selectwindow
    set_desktop set_desktop_for_window set_desktop_viewport set_num_desktops
    set_window sleep type version windowactivate windowclose windowfocus
    windowkill windowlower windowmap windowminimize windowmove windowquit
    windowraise windowreparent windowsize windowstate windowunmap
""".split())


class _Ungueltig(ValueError):
    """Unzulaessiger Parameter vom Modell – wird als Fehlertext gemeldet."""


def _zahl(wert, name: str, minimum: int | None = None) -> int:
    """Ganzzahl aus einem Modellparameter (int, ganzzahliger float oder Ziffernfolge)."""
    if isinstance(wert, bool):
        raise _Ungueltig(f"'{name}' muss eine ganze Zahl sein.")
    if isinstance(wert, int):
        zahl = wert
    elif isinstance(wert, float) and wert.is_integer():
        zahl = int(wert)
    elif isinstance(wert, str) and _ZAHL.fullmatch(wert.strip()):
        zahl = int(wert.strip())
    else:
        raise _Ungueltig(f"'{name}' muss eine ganze Zahl sein.")
    if abs(zahl) > 999_999 or (minimum is not None and zahl < minimum):
        raise _Ungueltig(f"'{name}' liegt außerhalb des erlaubten Bereichs.")
    return zahl


def _taste(wort: str) -> str:
    """Ein Tastenname/eine Kombination fuer ``xdotool key``, sonst Fehler."""
    if not _TASTE.fullmatch(wort) or wort.lower() in _XDOTOOL_BEFEHLE:
        raise _Ungueltig(
            f"'{wort}' ist kein Tastenname (erlaubt: Buchstaben, Ziffern, "
            "'_' und '+', z.B. ctrl+c).")
    return wort


def _fenster_id(wert) -> str:
    """Fenster-ID dezimal oder hexadezimal (``0x…``), sonst Fehler."""
    text = str(wert or "").strip()
    if not _FENSTER_ID.fullmatch(text):
        raise _Ungueltig("'window_id' muss eine Fenster-ID sein (Zahl oder 0x…).")
    return text


def _kein_schalter(text: str, name: str) -> str:
    """Freier Text an einer Stelle, an der ein fuehrendes '-' eine Option waere."""
    if str(text).startswith("-"):
        raise _Ungueltig(f"'{name}' darf nicht mit '-' beginnen.")
    return str(text)


# Die Konsole wird nach dem Hochfahren gesperrt (desktop_control.lock_desktop_screen,
# Betreiberentscheid 2026-12-02). Ohne Entsperren saehe der Agent nur den
# Sperrbildschirm und tippte ins Kennwortfeld. Der Broker bremst selbst (10 s),
# hier zusaetzlich, damit nicht jeder Klick einen Broker-Aufruf kostet.
_ENTSPERR_TAKT_S = 60.0
_zuletzt_entsperrt = -1e9


async def desktop_bereit() -> None:
    """Hebt eine Konsolensperre auf, bevor der Agent den Desktop bedient."""
    global _zuletzt_entsperrt
    import time
    jetzt = time.monotonic()
    if jetzt - _zuletzt_entsperrt < _ENTSPERR_TAKT_S:
        return
    _zuletzt_entsperrt = jetzt
    try:
        from backend import broker_client
        res = await broker_client.call("unlock_screen", {"target_user": "jarvis"},
                                       user="system", timeout=60)
        if not res.get("ok"):
            print(f"[Desktop] Entsperren vor Agent-Aktion fehlgeschlagen: "
                  f"{res.get('error') or res.get('stderr')}", flush=True)
    except Exception as e:
        print(f"[Desktop] Entsperren vor Agent-Aktion fehlgeschlagen: {e}", flush=True)



class DesktopTool(BaseTool):
    """Steuert den Linux-Desktop: Mausklicks, Tastatur, Fenster, Programme."""

    @property
    def name(self) -> str:
        return "desktop_control"

    @property
    def description(self) -> str:
        return (
            "Steuert den Linux-Desktop (X11). Aktionen: "
            "'click' – Mausklick an Position (x, y). "
            "'double_click' – Doppelklick an Position (x, y). "
            "'right_click' – Rechtsklick an Position (x, y). "
            "'middle_click' – Mittelklick an Position (x, y). "
            "'triple_click' – Dreifachklick an Position (x, y) (z.B. Zeile markieren). "
            "'type_text' – Text tippen. "
            "'key_press' – Tastenkombination drücken (z.B. 'ctrl+c', 'Return', 'alt+F4'). "
            "'move_mouse' – Maus bewegen. "
            "'scroll' – Mausrad scrollen (direction: up/down/left/right, amount: Klicks). "
            "'drag_and_drop' – Drag & Drop von (x, y) nach (x2, y2). "
            "'open_app' – Programm starten (z.B. 'firefox', 'nautilus'). "
            "'get_active_window' – Info über aktives Fenster. "
            "'list_windows' – Alle offenen Fenster auflisten. "
            "'focus_window' – Fenster fokussieren (per Name oder ID). "
            "'close_window' – Aktives Fenster schließen. "
            "'minimize_window' – Fenster minimieren. "
            "'maximize_window' – Fenster maximieren. "
            "'resize_window' – Fenstergröße ändern (width, height). "
            "'move_window' – Fenster verschieben (x, y). "
            "'clipboard_get' – Zwischenablage lesen. "
            "'clipboard_set' – Text in Zwischenablage setzen."
        )

    def parameters_schema(self) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Aktion: click, double_click, right_click, middle_click, triple_click, "
                        "type_text, key_press, move_mouse, scroll, drag_and_drop, open_app, "
                        "get_active_window, list_windows, focus_window, close_window, "
                        "minimize_window, maximize_window, resize_window, move_window, "
                        "clipboard_get, clipboard_set"
                    ),
                },
                "x": {
                    "type": "INTEGER",
                    "description": "X-Koordinate (für click/move_mouse/drag_and_drop/move_window)",
                },
                "y": {
                    "type": "INTEGER",
                    "description": "Y-Koordinate (für click/move_mouse/drag_and_drop/move_window)",
                },
                "x2": {
                    "type": "INTEGER",
                    "description": "Ziel-X-Koordinate (für drag_and_drop)",
                },
                "y2": {
                    "type": "INTEGER",
                    "description": "Ziel-Y-Koordinate (für drag_and_drop)",
                },
                "text": {
                    "type": "STRING",
                    "description": "Text zum Tippen, Programmname, Fenstername oder Clipboard-Inhalt",
                },
                "app_name": {
                    "type": "STRING",
                    "description": "Programmname zum Starten (z.B. bei open_app)",
                },
                "keys": {
                    "type": "STRING",
                    "description": "Tastenkombination (z.B. 'ctrl+c', 'Return', 'alt+F4')",
                },
                "key_combination": {
                    "type": "STRING",
                    "description": "Tastenkombination (z.B. 'ctrl+c', alternativ zu 'keys')",
                },
                "direction": {
                    "type": "STRING",
                    "description": "Scroll-Richtung: up, down, left, right",
                },
                "amount": {
                    "type": "INTEGER",
                    "description": "Scroll-Menge in Klicks (Standard: 3)",
                },
                "width": {
                    "type": "INTEGER",
                    "description": "Fensterbreite (für resize_window)",
                },
                "height": {
                    "type": "INTEGER",
                    "description": "Fensterhöhe (für resize_window)",
                },
                "window_id": {
                    "type": "STRING",
                    "description": "Fenster-ID (für focus_window, optional)",
                },
            },
            "required": ["action"],
        }

    async def execute(
        self,
        action: str,
        x: int = 0,
        y: int = 0,
        x2: int = 0,
        y2: int = 0,
        text: str = "",
        keys: str = "",
        app_name: str = "",
        key_combination: str = "",
        direction: str = "down",
        amount: int = 3,
        width: int = 0,
        height: int = 0,
        window_id: str = "",
        **kwargs,
    ) -> str:
        """Führt Desktop-Aktion aus."""

        await desktop_bereit()
        try:
            if action in ("click", "double_click", "right_click", "middle_click",
                          "triple_click", "move_mouse", "scroll", "drag_and_drop"):
                px, py = str(_zahl(x, "x")), str(_zahl(y, "y"))

            if action == "click":
                return await self._run(["xdotool", "mousemove", "--sync", px, py,
                                        "sleep", "0.05", "click", "1"])

            elif action == "double_click":
                return await self._run(["xdotool", "mousemove", px, py,
                                        "click", "--repeat", "2", "--delay", "100", "1"])

            elif action == "right_click":
                return await self._run(["xdotool", "mousemove", px, py, "click", "3"])

            elif action == "middle_click":
                return await self._run(["xdotool", "mousemove", px, py, "click", "2"])

            elif action == "triple_click":
                return await self._run(["xdotool", "mousemove", px, py,
                                        "click", "--repeat", "3", "--delay", "80", "1"])

            elif action == "type_text":
                # xdotool type mit kurzer Verzögerung für Zuverlässigkeit; nach '--'
                # ist der Text genau EIN Argument, auch mit fuehrendem '-'.
                return await self._run(["xdotool", "type", "--clearmodifiers",
                                        "--delay", "20", "--", str(text)])

            elif action == "key_press":
                # z.B. "ctrl+c" → "xdotool key ctrl+c"; mehrere Tasten durch Leerzeichen
                actual_keys = keys if keys else key_combination
                if not actual_keys:
                    return "Fehler: Keine Taste in 'keys' oder 'key_combination' angegeben."
                tasten = [_taste(t) for t in str(actual_keys).split()]
                return await self._run(["xdotool", "key", "--clearmodifiers", *tasten])

            elif action == "move_mouse":
                return await self._run(["xdotool", "mousemove", px, py])

            elif action == "scroll":
                # Button 4=up, 5=down, 6=left, 7=right
                button_map = {"up": 4, "down": 5, "left": 6, "right": 7}
                btn = button_map.get(direction, 5)
                clicks = min(max(1, _zahl(amount, "amount")), _MAX_SCROLL)
                return await self._run(["xdotool", "mousemove", px, py, "click",
                                        "--repeat", str(clicks), "--delay", "50", str(btn)])

            elif action == "drag_and_drop":
                return await self._run([
                    "xdotool", "mousemove", px, py, "mousedown", "1", "sleep", "0.1",
                    "mousemove", "--sync", str(_zahl(x2, "x2")), str(_zahl(y2, "y2")),
                    "sleep", "0.1", "mouseup", "1"])

            elif action == "open_app":
                # Programm im Hintergrund starten
                # LLM nutzt manchmal 'text' und manchmal fälschlicherweise 'app_name'
                actual_text = f"{text} {app_name}".strip()
                app_cmd = text if text else app_name
                
                # Intelligenter Wrapper für VM/root Chrome
                if "firefox" in actual_text.lower() or "chrome" in actual_text.lower() or "browser" in actual_text.lower():
                    # Extrahiere URL falls mitgeliefert (z.B. "firefox https://...")
                    url = ""
                    for part in actual_text.split():
                        if "http://" in part or "https://" in part or "www." in part or ".de" in part or ".com" in part:
                            url = part
                            break
                    
                    # Pentest C8 (2026-11-05): die URL stand in '…' in einer
                    # Shell-Zeile – ein Hochkomma in der URL beendete das Zitat
                    # und der Rest lief als Shell-Befehl. Jetzt eine Argumentliste
                    # ohne Shell; die URL ist genau EIN Argument.
                    app_argv = ["google-chrome", "--no-sandbox", "--remote-debugging-port=9222",
                                "--user-data-dir=/tmp/jarvis-chrome"]
                    if url.startswith("-"):
                        # Ein "URL"-Teil mit fuehrendem '-' waere eine Chrome-OPTION
                        # (z.B. --renderer-cmd-prefix=…) – nie als Argument durchreichen.
                        return f"Fehler: '{url}' ist keine Adresse."
                    if url:
                        # Starte direkt Chrome mit der URL (schnellstes Erreichen der Seite)
                        app_argv.append(url)
                else:
                    # Programmname mit Argumenten wie in einer Kommandozeile,
                    # aber OHNE Shell: ';', '|', '$(…)' haben keine Wirkung.
                    try:
                        app_argv = shlex.split(app_cmd or "")
                    except ValueError as e:
                        return f"Fehler: Programmaufruf nicht lesbar ({e})."

                if not app_argv:
                    return "Fehler: Kein Programmname (weder in text noch app_name) angegeben."

                # Eigene Sitzung (frueher `setsid … &`), Ausgaben verworfen – das
                # Programm laeuft weiter, ein nicht gelesenes PIPE wuerde es blockieren.
                try:
                    await asyncio.create_subprocess_exec(
                        *app_argv,
                        stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        start_new_session=True,
                    )
                except (FileNotFoundError, PermissionError) as e:
                    return f"Fehler: Programm '{app_argv[0]}' konnte nicht gestartet werden ({e})."
                await asyncio.sleep(1)  # Kurz warten bis Programm startet
                return f"Programm '{shlex.join(app_argv)}' gestartet"

            elif action == "get_active_window":
                wid = await self._run(["xdotool", "getactivewindow"])
                name = await self._run(["xdotool", "getactivewindow", "getwindowname"])
                geo = await self._run(["xdotool", "getactivewindow", "getwindowgeometry"])
                return f"Fenster-ID: {wid}\nName: {name}\nPosition: {geo}"

            elif action == "list_windows":
                return await self._run_erstes(
                    ["wmctrl", "-l"],
                    ["xdotool", "search", "--name", "", "getwindowname", "%@"])

            elif action == "focus_window":
                if window_id:
                    wid = _fenster_id(window_id)
                    return await self._run_erstes(["wmctrl", "-i", "-a", wid],
                                                  ["xdotool", "windowactivate", wid])
                elif text:
                    name = _kein_schalter(text, "text")
                    return await self._run_erstes(
                        ["wmctrl", "-a", name],
                        ["xdotool", "search", "--name", name, "windowactivate"])
                else:
                    return "Fehler: Kein Fenstername (text) oder window_id angegeben."

            elif action == "close_window":
                if window_id:
                    wid = _fenster_id(window_id)
                    return await self._run_erstes(["wmctrl", "-i", "-c", wid],
                                                  ["xdotool", "windowclose", wid])
                else:
                    return await self._run(["xdotool", "getactivewindow", "windowclose"])

            elif action == "minimize_window":
                if window_id:
                    return await self._run(["xdotool", "windowminimize", _fenster_id(window_id)])
                else:
                    return await self._run(["xdotool", "getactivewindow", "windowminimize"])

            elif action == "maximize_window":
                if window_id:
                    return await self._run(["wmctrl", "-i", "-r", _fenster_id(window_id),
                                            "-b", "add,maximized_vert,maximized_horz"])
                else:
                    return await self._run(["wmctrl", "-r", ":ACTIVE:",
                                            "-b", "add,maximized_vert,maximized_horz"])

            elif action == "resize_window":
                if not width or not height:
                    return "Fehler: width und height müssen angegeben werden."
                w, h = str(_zahl(width, "width", 1)), str(_zahl(height, "height", 1))
                if window_id:
                    return await self._run(["xdotool", "windowsize", _fenster_id(window_id), w, h])
                else:
                    return await self._run(["xdotool", "getactivewindow", "windowsize", w, h])

            elif action == "move_window":
                px, py = str(_zahl(x, "x")), str(_zahl(y, "y"))
                if window_id:
                    return await self._run(["xdotool", "windowmove", _fenster_id(window_id), px, py])
                else:
                    return await self._run(["xdotool", "getactivewindow", "windowmove", px, py])

            elif action == "clipboard_get":
                return await self._run_erstes(
                    ["xclip", "-selection", "clipboard", "-o"],
                    ["xsel", "--clipboard", "--output"],
                    sonst="Zwischenablage leer oder xclip/xsel nicht installiert")

            elif action == "clipboard_set":
                if not text:
                    return "Fehler: Kein Text für die Zwischenablage angegeben."
                # Der Text geht ueber stdin, nie als Argument oder Shell-Wort.
                return await self._run_erstes(
                    ["xclip", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"],
                    eingabe=str(text))

            else:
                return f"Unbekannte Aktion: {action}"

        except _Ungueltig as e:
            return f"Fehler: {e}"
        except Exception as e:
            return f"Desktop-Fehler: {str(e)}"

    async def _ausfuehren(self, argv: list[str], eingabe: str | None = None
                          ) -> tuple[int, str, str]:
        """Programm OHNE Shell ausfuehren; (Rueckgabewert, stdout, stderr).

        Ein fehlendes Programm ergibt Rueckgabewert 127 wie in der Shell."""
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE if eingabe is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=_get_env(),
            )
        except (FileNotFoundError, PermissionError) as e:
            return 127, "", f"{argv[0]}: {e}"
        stdout, stderr = await proc.communicate(
            eingabe.encode("utf-8") if eingabe is not None else None)
        return (proc.returncode or 0,
                stdout.decode("utf-8", errors="replace").strip(),
                stderr.decode("utf-8", errors="replace").strip())

    async def _run(self, argv: list[str]) -> str:
        """Ein Programm ausfuehren; Ausgabe samt stderr als Text."""
        _rc, result, err = await self._ausfuehren(argv)
        if err:
            result += f"\n(stderr: {err})"
        return result or "(OK)"

    async def _run_erstes(self, *argvs: list[str], eingabe: str | None = None,
                          sonst: str | None = None) -> str:
        """Wie frueher ``a 2>/dev/null || b``: der Reihe nach, bis einer gelingt.

        stderr der fehlgeschlagenen Vorgaenger bleibt stumm; scheitert auch der
        letzte, gilt ``sonst`` (falls gesetzt) bzw. dessen Ausgabe."""
        for i, argv in enumerate(argvs):
            rc, out, err = await self._ausfuehren(argv, eingabe)
            letzter = i == len(argvs) - 1
            if rc == 0 or (letzter and sonst is None):
                if err and letzter:
                    out += f"\n(stderr: {err})"
                return out or "(OK)"
        return sonst or "(OK)"
