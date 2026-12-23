#!/usr/bin/env python3
"""Live auf DEV: Hausvorlage in der Shell und heile Dateien (Vorfall ECHT 2026-12-23).

Dort las ein python-pptx-Skript ``data/vorlagen/standard.pptx``; in der Shell gab
es den Ordner nicht, das Modell wich auf ``Presentation()`` aus, und halbierte
Masse ("3579876.0") liessen PowerPoint ein Problem melden. Je Runde
vier Auftraege ueber den ECHTEN Chat-WebSocket, je zwei gleichzeitig:
  schaubild – der Auftrag des Vorfalls, das Modell waehlt den Weg selbst
  skript    – Skript auf der Hausvorlage mit einem krummen Verbinder
  ohne      – Skript mit ``Presentation()``: erfaehrt es das Modell oder der Benutzer?
  fassung   – dieselbe Word-Datei zweimal geschrieben: kommt die zweite an?

  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_hausvorlage_shell_dev.py <benutzer> [runden]

Der Benutzer muss unprivilegiert laufen (gewoehnliche Sitzung), sonst gibt es
keine Isolation und die Probe misst nichts. Eigene Dateien werden abgeraeumt.
Exit 0 = gehalten, 1 = Befund, 2 = konnte nicht laufen.
"""

import asyncio
import json
import re
import ssl
import sys
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KTX = ssl._create_unverified_context()          # der eigene Dienst auf 127.0.0.1
DOCS = ROOT / "data" / "documents"
MARKE = "hausprobe" + uuid.uuid4().hex[:6]
SKRIPT = ("Führe mit der Shell genau dieses Python-Programm aus und liefere mir die Datei: from pptx import Presentation; "
          "from pptx.util import Inches; p=Presentation({v}); l=[x for x in p.slide_layouts if len(x.placeholders)>1][0]; "
          "s=p.slides.add_slide(l); s.shapes.title.text='Ablauf der Prüfung'; "
          "c=s.shapes.add_connector(1,0,0,914400,0); x=c._element.spPr.find('{{http://schemas.openxmlformats.org/drawingml/2006/main}}xfrm'); "
          "x[0].set('x',str(Inches(1)/2)); p.save('/tmp/{n}.pptx')")
AUFTRAG = {
    "schaubild": "Erstelle eine PowerPoint-Präsentation '{n}' mit 6 Folien über die Vorteile von Prozessautomatisierung. "
                 "Baue auf einer Folie ein echtes Schaubild mit Kästen und Verbindungspfeilen (kein Aufzählungstext) für den "
                 "Ablauf: Auslöser → Prüfung → Verarbeitung → Benachrichtigung.",
    "skript": SKRIPT.replace("{v}", "'/opt/jarvis/data/vorlagen/standard.pptx'"),
    "ohne": SKRIPT.replace("{v}", ""),
    "fassung": "Führe zwei getrennte Shell-Aufrufe nacheinander aus. Erster: python3 -c \"import docx; d=docx.Document(); "
               "d.add_paragraph('ERSTFASSUNG'); d.save('/tmp/{n}.docx'); print('/tmp/{n}.docx')\" – zweiter genauso, aber mit "
               "'ZWEITFASSUNG' statt 'ERSTFASSUNG'. Liefere mir danach die Datei.",
}
_fehler = 0


def pruefe(ok, text, detail=""):
    global _fehler
    _fehler += not ok
    print(f"  {'✓' if ok else '✗'} {text}" + (f" – {str(detail)[:500]}" if detail and not ok else ""), flush=True)


async def lauf(tok, art, runde, sid):
    import websockets
    zeilen, ende = [], time.time() + 400
    async with websockets.connect("wss://127.0.0.1/ws", ssl=KTX, max_size=None) as ws:
        await ws.send(json.dumps({"type": "task", "text": AUFTRAG[art].replace("{n}", f"{MARKE}{art}{chr(97 + runde)}").replace("{{", "{").replace("}}", "}"),
                                  "token": tok, "lang": "de", "bestaetigung": True, "session_id": sid, "attachments": []}))
        while time.time() < ende:
            try:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            except asyncio.TimeoutError:
                continue
            if m.get("type") == "status":
                zeilen.append(str(m.get("message") or ""))
            if m.get("type") == "agent_event" and m.get("event") == "finished":
                break
        await asyncio.sleep(3)
    return zeilen


def gedaechtnis(tok, methode="GET", key=""):
    """Ueber den Dienst: er haelt das Gedaechtnis im Speicher."""
    a = urllib.request.Request("https://127.0.0.1/api/memory", method=methode, data=json.dumps({"key": key}).encode() if key else None,
                               headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    with urllib.request.urlopen(a, context=KTX, timeout=30) as antwort:
        return json.loads(antwort.read())


def merkeintraege_weg(tok, vorher):
    """Was das Modell sich WAEHREND der Probe zu Office-Dateien gemerkt hat: Lehren
    aus kuenstlichen Auftraegen, die den Benutzer spaeter in die Irre fuehren."""
    for e in gedaechtnis(tok)["eintraege"]:
        if e["key"] not in vorher and re.search(r"pptx|docx|powerpoint|word|praesentation|shell", e["key"], re.I):
            gedaechtnis(tok, "DELETE", e["key"])
            print(f"Merkeintrag der Probe entfernt: {e['key']}")


async def main() -> int:
    from backend import chat_sessions as cs, documents, folien_vorschau as fv, main as M
    benutzer, runden = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
    tok = M.generate_token(benutzer)
    if not M.verify_token(tok):
        print("ABBRUCH: Token gilt nicht – ueber als_dienst.sh starten")
        return 2
    sids, chips_gesamt = [], 0
    vorher = {e["key"] for e in gedaechtnis(tok)["eintraege"]}
    try:
        for runde in range(runden):
            start = time.time()
            ids = [cs.create_session(benutzer, MARKE)["id"] for _ in AUFTRAG]
            sids += ids
            paare, erg = list(zip(AUFTRAG, ids)), {}
            for teil in (paare[:2], paare[2:]):        # hoechstens drei Auftraege je Benutzer gleichzeitig
                erg |= dict(zip([a for a, _ in teil], await asyncio.gather(*[lauf(tok, a, runde, i) for a, i in teil])))
            print(f"── Runde {runde + 1}: {time.time() - start:.0f} s")
            for art, zeilen in erg.items():
                alles = "\n".join(zeilen)
                # Das Werkzeugergebnis wird mit angezeigt und nennt denselben Link noch einmal.
                chips = list(dict.fromkeys(re.findall(r"\[📥[^\]]*\]\(/api/documents/([^)]+\.(?:pptx|docx))\)", alles)))
                chips_gesamt += len(chips)
                weg = "Skript" if "python" in alles and art == "schaubild" and "office_create_powerpoint" not in alles else "Werkzeug"
                print(f" {art}: {len(chips)} Fassung(en)" + (f", Weg: {weg}" if art == "schaubild" else ""))
                if len(chips) > 1:
                    print("    " + " ⏎ ".join(z[:200].replace("\n", " ") for z in zeilen if "/documents/" in z or z.startswith("⚠️")))
                pruefe(bool(chips), "eine Datei kommt an", alles[-600:])
                if not chips:
                    continue
                letzte = DOCS / chips[-1]
                if art == "fassung":
                    with zipfile.ZipFile(letzte) as z:
                        text = z.read("word/document.xml").decode()
                    pruefe("ZWEITFASSUNG" in text, "die letzte Fassung kommt an", text[-300:])
                    continue
                alle = {c: fv.datei_fehler(DOCS / c) for c in chips}
                pruefe(all(fv.BESCHAEDIGT not in f for f in alle.values()), "keine Fassung ist beschaedigt", alle)
                if art == "ohne" and fv.OHNE_VORLAGE in alle[chips[-1]]:
                    pruefe(fv.OHNE_VORLAGE in alles, "fehlende Hausvorlage steht im Chat", alles[-400:])
                else:
                    from pptx import Presentation
                    print(f"    Folien: {len(Presentation(str(letzte)).slides)}")
                    pruefe(not alle[chips[-1]], "die letzte Fassung beruht auf der Hausvorlage", alle)
                pruefe("PackageNotFound" not in alles and "Package.open" not in alles, "die Hausvorlage wurde gefunden")
        if not chips_gesamt:
            print("ABBRUCH: kein einziger Chip")
            return 2
    finally:
        merkeintraege_weg(tok, vorher)
        for p in DOCS.glob("*__hausprobe*"):       # das Modell benennt auch einmal selbst
            documents.entfernen(p.name)
        for i in sids:
            cs.delete_session(benutzer, i)
    print("Ergebnis: " + ("gehalten" if not _fehler else f"{_fehler} Befund(e)"))
    return 1 if _fehler else 0


sys.exit(asyncio.run(main()))
