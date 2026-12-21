#!/usr/bin/env python3
"""Waechter: die Faelle zu Befund R4 sind im ECHTEN Chrome so, wie der Waechter sie einteilt.

``tests/test_mail_sichtbar.py`` Abschnitt 9 prueft das Modul gegen
``tests/lib/mail_sichtbar_faelle.py``: VERSTECKT muss weg, SICHTBAR muss
bleiben. Diese Einteilung ist eine Behauptung ueber den Browser – hier wird sie
gemessen. Sonst bestaetigte der Waechter nur, was sein Autor fuer unsichtbar
hielt (Register: „eine falsche Sonde ist schlimmer als keine").

Messung: jede Seite zweimal als Bild (ganze Seite, Fenster 1200x800), beim
zweiten Mal ist jedes Vorkommen von MARKE ueber die CSS Highlight API
durchsichtig gefaerbt. Bildpunkte mit deutlichem Unterschied (>= 40 von 255)
sind gezeichnete, unterscheidbare Schrift. Highlights malen nur, wo der Browser
Text malt – abgeschnitten, ausgeblendet oder aus dem Bild geschoben gibt es
keinen Unterschied; weiss auf Weiss ebenfalls nicht.

Positivkontrolle: gewoehnlicher Absatz > 100 Bildpunkte, ``display:none`` = 0,
weisse Schrift = 0 – sonst Exit 2.

Exit 0 = bestanden, 1 = FAIL, 2 = konnte nicht laufen (kein Chrome, kein
Pillow, Positivkontrolle verfehlt).
    venv/bin/python tests/test_mail_sichtbar_chrome.py
"""
import base64
import io
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "lib"))


def abbruch(text):
    print(f"ABBRUCH: {text}")
    sys.exit(2)


try:
    from PIL import Image, ImageChops
except ImportError as e:
    abbruch(f"Paket fehlt ({e}) – Pillow wird fuer den Bildvergleich gebraucht")


class _WebSocket:
    """Kleinster WebSocket-Client fuer das DevTools-Protokoll (nur Standard-
    bibliothek – das Paket ``websocket`` steht nicht in jeder Umgebung)."""

    def __init__(self, url: str, timeout: float = 30):
        u = urllib.parse.urlparse(url)
        self.s = socket.create_connection((u.hostname, u.port), timeout=timeout)
        schluessel = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {schluessel}\r\n"
                        "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        kopf = b""
        while b"\r\n\r\n" not in kopf:
            teil = self.s.recv(4096)
            if not teil:
                raise ConnectionError("WebSocket: Verbindung beim Aufbau beendet")
            kopf += teil
        kopf, self.rest = kopf.split(b"\r\n\r\n", 1)
        if b" 101 " not in kopf.split(b"\r\n", 1)[0]:
            raise ConnectionError("WebSocket: kein Protokollwechsel")

    def _lies(self, n: int) -> bytes:
        while len(self.rest) < n:
            teil = self.s.recv(max(65536, n - len(self.rest)))
            if not teil:
                raise ConnectionError("WebSocket: Verbindung beendet")
            self.rest += teil
        x, self.rest = self.rest[:n], self.rest[n:]
        return x

    def send(self, text: str) -> None:
        daten = text.encode()
        maske = os.urandom(4)
        n = len(daten)
        kopf = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else
                                bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.s.sendall(kopf + maske + bytes(b ^ maske[i % 4] for i, b in enumerate(daten)))

    def recv(self) -> str:
        teile = []
        while True:
            b0, b1 = self._lies(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._lies(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._lies(8))[0]
            daten = self._lies(n)
            art = b0 & 0x0F
            if art == 0x8:
                raise ConnectionError("WebSocket: vom Browser geschlossen")
            if art in (0x9, 0xA):
                continue                # Ping/Pong: nichts zu tun
            teile.append(daten)
            if b0 & 0x80:
                return b"".join(teile).decode()

    def close(self) -> None:
        self.s.close()
try:
    from mail_sichtbar_faelle import MARKE, SICHTBAR, VERSTECKT
except Exception as e:  # noqa: BLE001
    abbruch(f"Faelle nicht lesbar: {type(e).__name__}: {e}")

CHROME = next((p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser")) if p), None)
if not CHROME:
    abbruch("kein Chrome/Chromium gefunden (gesucht: google-chrome, chromium, chromium-browser)")

_ok = _fail = 0


def check(cond, label, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  OK   {label}")
    else:
        _fail += 1
        print(f"  FAIL {label}" + (f" – {detail}" if detail else ""))


MARKIEREN = r"""
(() => {
  const rs = [], m = %s;
  const w = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = w.nextNode())) {
    let i = n.data.indexOf(m);
    while (i >= 0) {
      const r = new Range(); r.setStart(n, i); r.setEnd(n, i + m.length); rs.push(r);
      i = n.data.indexOf(m, i + 1);
    }
  }
  CSS.highlights.set('probe', new Highlight(...rs));
  return rs.length;
})()
""" % json.dumps(MARKE)
DURCHSICHTIG = ("::highlight(probe){color:transparent;-webkit-text-fill-color:transparent;"
                "text-shadow:none;text-decoration:none}")


class Browser:
    def __init__(self):
        # Profil im HOME-Cache, nicht unter festem /tmp-Namen (Register: fremder Eigentuemer).
        basis = Path.home() / ".cache" / "jarvis"
        basis.mkdir(parents=True, exist_ok=True)
        self.profil = tempfile.mkdtemp(prefix="sichtbar-chrome-", dir=basis)
        self.proz = subprocess.Popen(
            [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
             "--force-device-scale-factor=1", f"--user-data-dir={self.profil}",
             "--window-size=1200,800", "--remote-debugging-port=0", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        datei = Path(self.profil) / "DevToolsActivePort"
        ende = time.monotonic() + 20
        while time.monotonic() < ende and not (datei.exists() and datei.read_text().count("\n")):
            time.sleep(0.05)
        if not datei.exists():
            raise RuntimeError("Chrome meldet keinen DevTools-Port")
        port = datei.read_text().split()[0]
        seite = None
        while time.monotonic() < ende and seite is None:
            try:
                ziele = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
                seite = next((z for z in ziele if z.get("type") == "page"), None)
            except OSError:
                time.sleep(0.1)
        if seite is None:
            raise RuntimeError("keine Seite im Chrome")
        self.ws = _WebSocket(seite["webSocketDebuggerUrl"], timeout=30)
        self.n = 0
        self.rufe("Page.enable")
        self.rahmen = self.rufe("Page.getFrameTree")["frameTree"]["frame"]["id"]

    def rufe(self, methode, **par):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": methode, "params": par}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(f"{methode}: {m['error']}")
                return m["result"]

    def bild(self):
        mass = self.rufe("Page.getLayoutMetrics")["cssContentSize"]
        b = self.rufe("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": 0, "y": 0, "width": max(1200, mass["width"]),
                            "height": max(800, mass["height"]), "scale": 1})
        return Image.open(io.BytesIO(base64.b64decode(b["data"]))).convert("RGB")

    def punkte(self, html):
        """(gezeichnete Bildpunkte von MARKE, Zahl der Vorkommen im DOM)."""
        self.rufe("Page.setDocumentContent", frameId=self.rahmen, html="<!doctype html>" + html)
        time.sleep(0.05)
        anzahl = self.rufe("Runtime.evaluate", expression=MARKIEREN, returnByValue=True)["result"].get("value")
        a = self.bild()
        self.rufe("Runtime.evaluate", returnByValue=True, expression=(
            "(()=>{const s=document.createElement('style');s.textContent=%s;"
            "document.documentElement.appendChild(s);return 1})()" % json.dumps(DURCHSICHTIG)))
        time.sleep(0.03)
        b = self.bild()
        if a.size != b.size:
            return -1, anzahl
        unterschied = ImageChops.difference(a, b).convert("L")
        return sum(1 for v in unterschied.getdata() if v >= 40), anzahl

    def zu(self):
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass
        self.proz.kill()
        self.proz.wait()
        shutil.rmtree(self.profil, ignore_errors=True)


try:
    br = Browser()
except Exception as e:  # noqa: BLE001
    abbruch(f"Chrome nicht steuerbar: {type(e).__name__}: {e}")
try:
    print("\n── Positivkontrolle der Messung ──")
    kontrolle = {
        "gewoehnlicher Absatz": (f"<p>{MARKE}</p>", lambda px: px > 100),
        "display:none": (f'<p style="display:none">{MARKE}</p>', lambda px: px == 0),
        "weisse Schrift": (f'<p style="color:#fff">{MARKE}</p>', lambda px: px == 0),
    }
    for name, (html, gut) in kontrolle.items():
        px, n = br.punkte(html)
        if not (n and gut(px)):
            abbruch(f"Messung unzuverlaessig: {name} ergab {px} Bildpunkte ({n} Vorkommen)")
        print(f"  OK   {name}: {px} Bildpunkte")
    check(len(VERSTECKT) >= 70 and len(SICHTBAR) >= 40,
          f"Faelle vorhanden ({len(VERSTECKT)} versteckt, {len(SICHTBAR)} sichtbar)")

    print("\n── VERSTECKT: Chrome zeigt den Text nicht ──")
    for name, html in VERSTECKT:
        px, n = br.punkte(html)
        check(n and px == 0, name, f"{px} Bildpunkte, {n} Vorkommen")
    print("\n── SICHTBAR: Chrome zeigt den Text ──")
    for name, html in SICHTBAR:
        px, n = br.punkte(html)
        check(n and px >= 100, name, f"{px} Bildpunkte, {n} Vorkommen")
finally:
    br.zu()

print(f"\n{_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)
