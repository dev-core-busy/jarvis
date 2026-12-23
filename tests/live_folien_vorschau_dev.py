#!/usr/bin/env python3
"""Live auf DEV: Folienvorschau ueber den ECHTEN Chat-WebSocket mit echtem Modell.

Drei Auftraege gleichzeitig:
  normal    – gewoehnlicher Foliensatz: Bild nach dem Chip, abrufbar fuer den
              Benutzer, 404 fuer ein fremdes Konto.
  voll      – per Shell absichtlich ueberladen: kommt der Befund beim Modell an,
              und ist die letzte Fassung danach sauber?
  sensibel  – die Vorschau traegt das Merkmal und verfaellt mit der Datei.

  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_folien_vorschau_dev.py <benutzer> [ordner]

``ordner``: dorthin kommen Bilder und Nachrichten fuer die optische Abnahme.
Eigene Dateien und Sitzungen (Kennung ``vorschauprobe``) werden abgeraeumt.
Exit 0 = gehalten, 1 = Befund, 2 = konnte nicht laufen.
"""

import asyncio
import json
import re
import shutil
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KTX = ssl._create_unverified_context()          # der eigene Dienst auf 127.0.0.1
DOCS = ROOT / "data" / "documents"
MARKE = "vorschauprobe" + uuid.uuid4().hex[:6]
AUFTRAG = {
    "normal": "Erstelle eine PowerPoint-Präsentation '{n}' mit vier Folien für ein Projekttreffen: Ausgangslage, "
              "Kosten (Variante A 10.000 €, Variante B 20.000 €), Vorgänge je Quartal (120, 135, 150, 168), nächste Schritte.",
    "voll": "Führe mit der Shell genau dieses Python-Programm aus und liefere mir die Datei: "
            "from pptx import Presentation; p=Presentation(); s=p.slides.add_slide(p.slide_layouts[1]); "
            "s.shapes.title.text='Maßnahmen'; s.placeholders[1].text='\\n'.join(['Die Einführung des neuen Systems "
            "reduziert den manuellen Aufwand in der Sachbearbeitung deutlich und dauerhaft.']*10); p.save('/tmp/{n}.pptx')",
    "sensibel": "Erstelle eine PowerPoint-Präsentation '{n}' mit zwei Folien: Ziele und nächste Schritte einer Schulung.",
}
_fehler = 0


def pruefe(ok, text, detail=""):
    global _fehler
    _fehler += not ok
    print(f"  {'✓' if ok else '✗'} {text}" + (f" – {str(detail)[:400]}" if detail and not ok else ""), flush=True)


async def lauf(tok, art, sid):
    import websockets
    n = {"type": "task", "text": AUFTRAG[art].format(n=f"{MARKE}{art}"), "token": tok, "lang": "de",
         "bestaetigung": True, "session_id": sid, "attachments": []}
    if art == "sensibel":
        n["sensibel"] = True
    zeilen, ende = [], time.time() + 400
    async with websockets.connect("wss://127.0.0.1/ws", ssl=KTX, max_size=None) as ws:
        await ws.send(json.dumps(n))
        while time.time() < ende:
            try:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            except asyncio.TimeoutError:
                continue
            if m.get("type") == "status" and m.get("highlight"):
                zeilen.append((round(time.time(), 2), str(m.get("message") or "")))
            if m.get("type") == "agent_event" and m.get("event") == "finished":
                break
        await asyncio.sleep(3)
    return zeilen


def abruf(tok, url):
    try:
        with urllib.request.urlopen(urllib.request.Request("https://127.0.0.1" + url,
                                    headers={"Authorization": "Bearer " + tok}), context=KTX, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


async def main() -> int:
    from backend import chat_sessions as cs, documents, folien_vorschau as fv, main as M
    benutzer = sys.argv[1]
    ablage = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    tok = M.generate_token(benutzer)
    if not M.verify_token(tok):
        print("ABBRUCH: Token gilt nicht – ueber als_dienst.sh starten")
        return 2
    sitzung = {a: cs.create_session(benutzer, MARKE)["id"] for a in ("normal", "voll")}
    sitzung["sensibel"] = "sens-" + uuid.uuid4().hex[:12]
    start = time.time()
    try:
        erg = dict(zip(AUFTRAG, await asyncio.gather(*[lauf(tok, a, sitzung[a]) for a in AUFTRAG])))
        print(f"drei Laeufe in {time.time() - start:.0f} s")
        if not any("herunterladen" in t for z in erg.values() for _, t in z):
            print(f"ABBRUCH: kein einziger Chip – {erg}")
            return 2
        for art, zeilen in erg.items():
            print(f"── {art}")
            chips = [(t, u) for t, z in zeilen for u in re.findall(r"\[📥[^\]]*\]\((/api/documents/[^)]+\.pptx)\)", z)]
            bilder = [(t, u) for t, z in zeilen for u in re.findall(r"!\[Vorschau: [^\]]*\]\((/api/documents/[^)]+)\)", z)]
            pruefe(bool(chips) and len(chips) == len(bilder), "zu jeder Praesentation eine Vorschau", (chips, bilder))
            if not chips or not bilder:
                continue
            pruefe(all(c[0] <= b[0] for c, b in zip(chips, bilder)), "Chip zuerst")
            print(f"    Fassungen: {len(chips)}, Vorschau nach {bilder[0][0] - chips[0][0]:.1f} s")
            status, roh = abruf(tok, bilder[-1][1])
            pruefe(status == 200 and roh[:4] == b"\x89PNG", "der Benutzer kann sie abrufen", status)
            pruefe(abruf(M.generate_token("vorschau.niemand"), bilder[-1][1])[0] in (401, 403, 404), "ein anderer nicht")
            name = bilder[-1][1].rsplit("/", 1)[-1]
            pruefe(documents.ist_sensibel(name) == (art == "sensibel"), "Merkmal „sensibel“ wie im Lauf")
            if art != "sensibel":
                letzte = DOCS / chips[-1][1].rsplit("/", 1)[-1]
                weg, befund = fv.erzeugen(letzte, "/tmp")
                (Path("/tmp") / weg).unlink(missing_ok=True) if weg else None
                gemeldet = any(z.startswith("⚠️ ") and MARKE in z for _, z in zeilen)
                print(f"    letzte Fassung: {befund or 'ohne Befund'}")
                pruefe(bool(befund) == gemeldet, "was offen blieb, steht im Chat – und nur das", (befund, gemeldet))
                from pptx import Presentation
                ohne = [i for i, s in enumerate(Presentation(str(letzte)).slides, 1)
                        if s.shapes.title is not None and not s.shapes.title.text_frame.text.strip()]
                pruefe(not ohne, "jede Folie der letzten Fassung hat eine Überschrift", ohne)
            if art == "voll":
                treffer = sum(f"Sichtprüfung von {MARKE}voll" in p.read_text("utf-8", "replace")
                              for p in (ROOT / "data" / "logs").rglob("*") if p.is_file() and p.stat().st_mtime >= start)
                pruefe(treffer > 0, "der Befund stand im Werkzeugergebnis")
            print("    Antwort: " + " ⏎ ".join(z for _, z in zeilen if "/api/documents/" not in z)[-300:])
            if ablage:
                ablage.mkdir(exist_ok=True)
                (ablage / f"{art}.png").write_bytes(roh)
                (ablage / f"{art}.json").write_text(json.dumps([z for _, z in zeilen], ensure_ascii=False))
    finally:
        for p in DOCS.glob(f"*__{MARKE}*"):
            documents.entfernen(p.name)
        for a in ("normal", "voll"):
            cs.delete_session(benutzer, sitzung[a])
    print(f"Reste: {len(list(DOCS.glob(f'*__{MARKE}*')))}")
    print("Ergebnis: " + ("gehalten" if not _fehler else f"{_fehler} Befund(e)"))
    return 1 if _fehler else 0


sys.exit(asyncio.run(main()))
