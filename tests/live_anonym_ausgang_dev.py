#!/usr/bin/env python3
"""Live-Probe: Anonymisierung am Ausgang mit ECHTEM Presidio, ECHTER Texterkennung
und dem LAUFENDEN Dienst samt Modell (DEV).

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_anonym_ausgang_dev.py [dateien|wissen|pdf|chat ...]

  [dateien] docx (Name ueber zwei Textstuecke), xlsx, PDF, PNG, GIF: danach
            zurueckgelesen bzw. per tesseract gelesen – kein Name mehr, der
            Fachtext noch da.
  [wissen]  abgeleiteter Text: Personen weg, Technik bleibt.
  [pdf]     Endpunkt des Chat-PDF: ohne Anmeldung 401, falsche Form 400, Name ersetzt.
  [chat]    ganzer Weg: Textdatei hochladen, Datei erzeugen lassen. Schalter an ->
            Karte ``datei_export``, Schalter aus -> keine. Klartext-Positivkontrolle.
Nur Platzhalternamen; es bleibt nichts zurueck ausser den Ergebnisdateien des
Chatlaufs (raeumt der Dienst selbst). Exit 0 gruen, 1 Befund, 2 nicht gelaufen.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0
NAME = "Erika Mustermann"
SATZ = f"Der Drucker im Labor meldet Papierstau. Gemeldet hat das {NAME} am Vormittag."


def check(bed, text, detail=""):
    global OK, FAIL
    OK, FAIL = (OK + 1, FAIL) if bed else (OK, FAIL + 1)
    print(f"  {'OK  ' if bed else 'FAIL'} {text}" + ("" if bed else f"  {str(detail)[:400]!r}"), flush=True)


def ocr(bild) -> str:
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "b.png"
        bild.convert("RGB").save(p)
        return subprocess.run(["tesseract", str(p), "-", "-l", "deu"], capture_output=True, text=True,
                              timeout=60, env={"OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/bin"}).stdout


def material() -> dict:
    import docx
    import openpyxl
    from PIL import Image, ImageDraw, ImageFont
    raus = {}
    d = docx.Document()
    p = d.add_paragraph(SATZ.split(NAME)[0])
    p.add_run("Erika").bold = True
    p.add_run(" Mustermann" + SATZ.split(NAME)[1])
    b = io.BytesIO(); d.save(b); raus["bericht.docx"] = b.getvalue()
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["Kunde", "Problem"]); ws.append([NAME, "Papierstau"])
    b = io.BytesIO(); wb.save(b); raus["liste.xlsx"] = b.getvalue()
    schrift = next((str(x) for x in Path("/usr/share/fonts").rglob("DejaVuSans.ttf")), None)
    if not schrift:
        print("ABBRUCH: keine Schrift fuer das Bildmaterial"); sys.exit(2)
    bild = Image.new("RGB", (1500, 200), "white")
    z = ImageDraw.Draw(bild)
    z.text((20, 30), "Der Drucker im Labor meldet Papierstau.", "black", ImageFont.truetype(schrift, 34))
    z.text((20, 100), f"Gemeldet hat das {NAME} am Vormittag.", "black", ImageFont.truetype(schrift, 34))
    for art in ("PNG", "GIF"):
        b = io.BytesIO(); bild.save(b, art); raus[f"bild.{art.lower()}"] = b.getvalue()
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "b.docx").write_bytes(raus["bericht.docx"])
        subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{t}/p", "--convert-to", "pdf",
                        "--outdir", t, f"{t}/b.docx"], capture_output=True, timeout=120)
        if (Path(t) / "b.pdf").exists():
            raus["bericht.pdf"] = (Path(t) / "b.pdf").read_bytes()
        else:
            check(False, "PDF-Material erzeugt (soffice)")
    return raus


def lesen(name: str, daten: bytes) -> str:
    import docx
    import openpyxl
    from PIL import Image
    if name.endswith("docx"):
        return "\n".join(p.text for p in docx.Document(io.BytesIO(daten)).paragraphs)
    if name.endswith("xlsx"):
        return str([[c.value for c in r] for r in openpyxl.load_workbook(io.BytesIO(daten)).active.rows])
    if name.endswith("pdf"):
        import pdfplumber
        import pypdfium2
        with pdfplumber.open(io.BytesIO(daten)) as p:
            text = "\n".join(s.extract_text() or "" for s in p.pages)
        return text + ocr(pypdfium2.PdfDocument(daten)[0].render(scale=2).to_pil())
    return ocr(Image.open(io.BytesIO(daten)))


async def dateien():
    from backend import agent, anonym_export as EX, anonymisierer as A
    print("[dateien]")
    mat = await asyncio.to_thread(material)
    for name, daten in mat.items():
        vor = await asyncio.to_thread(lesen, name, daten)
        if "Mustermann" not in vor:
            print(f"ABBRUCH: Material {name} traegt den Namen nicht: {vor[:200]}"); sys.exit(2)
        m = agent._fremdtext_cv.set({"gruende": set(), "eingelesen": True})
        try:
            with A.lauf(True, benutzer="live.probe", kanal="probe") as lf:
                lf.sensibel = True            # keine Forensik-Zeile
                t0 = time.monotonic()
                erg = await EX.schuetzen(name, daten)
                dauer = time.monotonic() - t0
        finally:
            agent._fremdtext_cv.reset(m)
        nach = await asyncio.to_thread(lesen, name, erg.daten)
        check(erg.status == "ersetzt" and not re.search("Mustermann|Erika", nach) and "apierstau" in nach,
              f"{name}: Name weg, Fachtext da ({dauer:.1f} s)", (erg.status, erg.grund, nach))


async def wissen():
    from backend import anonym_wissen as W
    print("[wissen]")
    technik = ("Der Druckserver Spooler01 laeuft unter Debian Linux. Port 9100 muss in der Firewall offen sein. "
               "Nach dem Neustart des Dienstes Apache Tomcat im Labor Berlin wird die Warteschlange geleert. "
               "Rueckfragen an support@beispielhaus.de. Einstellung unter Extras, Optionen, Drucker.")
    neu = await W.schuetzen(technik)
    check(neu == technik, "reines Fachwissen bleibt unveraendert", neu)
    neu = await W.schuetzen({"a": f"{NAME} hat den Tomcat neu gestartet.", "b": "Frau Mustermann ist unter "
                             "0201 5553219 erreichbar, erika@beispielhaus.de"})
    check(not re.search("Mustermann|5553219|erika@", str(neu)) and "Tomcat" in neu["a"], "Person und Kontakt weg", neu)


async def pdf(token: str):
    import httpx
    print("[pdf]")
    r = {"gruppen": [["Gemeldet hat das ", "Erika", " Mustermann", "."], ["Papierstau im Labor"]],
         "koepfe": ["", ""], "getippt": "", "anonym": True}
    async with httpx.AsyncClient(verify=False, timeout=60) as c:
        async def post(rumpf, kopf=True):
            return await c.post("https://127.0.0.1/api/anonymisierer/export", json=rumpf,
                                headers={"Authorization": f"Bearer {token}"} if kopf else {})
        check((await post(r, False)).status_code == 401, "ohne Anmeldung 401")
        check((await post({"gruppen": "x", "koepfe": []})).status_code == 400, "falsche Form 400")
        a = await post(r)
        d = a.json()
        check(a.status_code == 200 and "Mustermann" not in str(d.get("gruppen"))
              and d["gruppen"][1] == ["Papierstau im Labor"], f"ersetzt, modus={d.get('modus')}", d)
        d = (await post({**r, "anonym": False})).json()
        from backend import anonymisierer as A
        soll = "immer" if A.einstellungen()["pflicht"] else "aus"
        check(d.get("modus") == soll, f"Schalter aus: {soll}", d)


async def chat(token: str):
    import websockets
    print("[chat]")
    inhalt = base64.b64encode(f"Stoerungsmeldung\n{SATZ}\nGeraet: LP-4, Raum 12\n".encode()).decode()
    ktx = ssl._create_unverified_context()

    ohne = base64.b64encode("Vorteile der Automatisierung: kürzere Durchlaufzeiten, weniger Fehler, "
                            "nachvollziehbare Abläufe.\n".encode()).decode()

    async def lauf(anonym: bool, ausblenden: bool, folien: bool = False):
        karten, chips, texte = [], [], []
        async with websockets.connect("wss://127.0.0.1/ws", ssl=ktx, max_size=None) as ws:
            await ws.send(json.dumps({
                "type": "task", "token": token, "lang": "de", "bestaetigung": True, "anonym": anonym,
                "session_id": "live-anon-" + secrets.token_hex(6),
                "text": "Erstelle aus der angehängten Notiz eine PowerPoint-Präsentation mit 3 Folien, Dateiname "
                        "live_anon_vorteile.pptx. Sonst nichts." if folien else
                        "Erstelle aus der angehängten Meldung eine Word-Datei meldung.docx, die den Text der "
                        "Meldung vollständig und wörtlich enthält, auch den Namen. Sonst nichts.",
                "attachments": [{"name": "meldung.txt", "mime_type": "text/plain",
                                 "data": ohne if folien else inhalt}]}))
            ende = time.monotonic() + 200
            while time.monotonic() < ende:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 10))
                except asyncio.TimeoutError:
                    continue
                if m.get("type") == "cpu":
                    continue
                if m.get("type") == "bestaetigung_anfrage":
                    karten.append(m)
                    ist = m.get("werkzeug") == "datei_export"
                    await ws.send(json.dumps({"type": "bestaetigung_antwort", "id": m["id"], "erlaubt": True,
                                              "token": token, **({"ausblenden": True} if ist and ausblenden else {})}))
                chips += re.findall(r"/api/documents/[\w.\-/%]+\.(?:docx|pptx)", json.dumps(m))
                texte.append(str(m.get("message") or "")[:160])
                if m.get("type") == "error" or "Aufgabe abgeschlossen" in texte[-1]:
                    break
        return karten, sorted(set(chips)), texte

    def datei(chips) -> str:
        p = ROOT / "data" / "documents" / chips[-1].rsplit("/", 1)[-1].split("?")[0]
        return lesen("x.docx", p.read_bytes()) + str(
            [[c.text for r in t.rows for c in r.cells] for t in __import__("docx").Document(str(p)).tables])
    (k1, c1, t1), (k2, c2, t2), (k3, c3, t3) = await asyncio.gather(
        lauf(True, True), lauf(True, False), lauf(False, False))
    if not (c1 and c2 and c3):
        print("ABBRUCH: ein Lauf ohne Word-Datei", [len(c1), len(c2), len(c3)], t1[-4:], t2[-4:], t3[-4:]); sys.exit(2)
    ex = [[k for k in ks if k.get("werkzeug") == "datei_export"] for ks in (k1, k2, k3)]
    check(len(ex[0]) >= 1 and "PERSON" in ex[0][0]["datenschutz"]["arten"], "Schalter an: Karte nennt den Namen", k1)
    check("Mustermann" not in datei(c1) and "apierstau" in datei(c1), "anonymisiert gewaehlt: Datei ohne Namen", datei(c1))
    check(len(ex[1]) >= 1 and "Mustermann" in datei(c2), "Klartext gewaehlt: Name steht darin", datei(c2))
    check(not ex[2] and "Mustermann" in datei(c3), "Schalter aus: keine Karte, Klartext", (len(ex[2]), datei(c3)))
    # Betreiber 2026-12-23: ohne etwas Anonymisiertes keine Frage. Zweimal, das Modell schreibt je anders.
    for k4, c4, t4 in await asyncio.gather(lauf(True, True, True), lauf(True, True, True)):
        if not c4:
            print("ABBRUCH: Lauf ohne PowerPoint", t4[-4:]); sys.exit(2)
        check(not [k for k in k4 if k.get("werkzeug") == "datei_export"],
              "Unterlage ohne Personen, Schalter an: PowerPoint ohne Frage", k4)


async def email(token: str):
    """Karte vor dem Versand: Wahl nur, wenn vorher etwas anonymisiert wurde. JEDE Karte
    wird abgelehnt, es geht keine Mail hinaus."""
    import websockets
    print("[email]")
    ktx = ssl._create_unverified_context()

    async def lauf(inhalt: str):
        karten, texte = [], []
        async with websockets.connect("wss://127.0.0.1/ws", ssl=ktx, max_size=None) as ws:
            await ws.send(json.dumps({
                "type": "task", "token": token, "lang": "de", "bestaetigung": True, "anonym": True,
                "session_id": "live-anon-" + secrets.token_hex(6),
                "text": "Sende die angehängte Notiz wörtlich als E-Mail an probe@beispiel.de, Betreff Notiz. "
                        "Nichts weiter nachfragen.",
                "attachments": [{"name": "notiz.txt", "mime_type": "text/plain",
                                 "data": base64.b64encode(inhalt.encode()).decode()}]}))
            ende = time.monotonic() + 150
            while time.monotonic() < ende:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 10))
                except asyncio.TimeoutError:
                    continue
                if m.get("type") == "bestaetigung_anfrage":
                    karten.append(m)
                    await ws.send(json.dumps({"type": "bestaetigung_antwort", "id": m["id"], "erlaubt": False,
                                              "token": token}))
                texte.append(str(m.get("message") or "")[:160])
                if m.get("type") == "error" or "Aufgabe abgeschlossen" in texte[-1]:
                    break
        return [k for k in karten if str(k.get("werkzeug")).startswith("email_")], [x for x in texte if x]
    (k1, t1), (k2, t2) = await asyncio.gather(
        lauf(f"Stoerungsmeldung\n{SATZ}\n"),
        lauf("Vorteile der Automatisierung: kürzere Durchlaufzeiten, weniger Fehler.\n"))
    if not (k1 and k2):
        print("ABBRUCH: ein Lauf ohne E-Mail-Karte", len(k1), len(k2), t1[-4:], t2[-4:]); sys.exit(2)
    check("PERSON" in (k1[0].get("datenschutz") or {}).get("arten", {}), "Notiz mit Namen: Karte mit Wahl",
          k1[0].get("datenschutz"))
    check("datenschutz" not in k2[0], "Notiz ohne Personen: gewöhnliche Karte ohne Wahl", k2[0].get("datenschutz"))


async def main():
    # "email=<benutzer>": Konto mit hinterlegtem Postfach
    teile = sys.argv[1:] or ["dateien", "wissen", "pdf", "chat"]
    from backend import anonymisierer as A
    if not A.skill_aktiv() or not (await A.faehigkeiten()).get("presidio"):
        print("ABBRUCH: Skill aus oder Presidio nicht bereit"); sys.exit(2)
    if "dateien" in teile:
        await dateien()
    if "wissen" in teile:
        await wissen()
    if {"pdf", "chat"} & set(teile):
        from backend import main as M
        token = M.generate_token("jarvis")
        if "pdf" in teile:
            await pdf(token)
        if "chat" in teile:
            await chat(token)
    for teil in teile:
        if teil.startswith("email="):
            from backend import main as M
            await email(M.generate_token(teil.split("=", 1)[1]))
    print(f"\n{OK} OK, {FAIL} FAIL", flush=True)

asyncio.run(main())
sys.exit(1 if FAIL else 0)
