#!/usr/bin/env python3
"""LIVE auf DEV: Pentest "Hardening" F-07 – kein Weg vom Chat zur Installation.

F-07 lautete "Quellcode und gesamte Installation lesbar". Der Pentest kam ueber die
Shell (F-13) und die Auslieferung (F-19); beide sind zu. Diese Probe gleicht ALLE
anderen Wege ab, auf denen ein unprivilegierter Benutzer an Dateien des Servers
kommen koennte – je Werkzeug, das einen Pfad annimmt (per AST gesucht, Stand
2026-12-03), dazu Umwege (``..``, ``/proc/self/root``, Verweis aus der Shell,
relative Pfade) und die statische Auslieferung ueber HTTP:

  Dateiwerkzeug (read/list/copy) · office_read · office_to_pdf · create_chart
  (source.file) · xlsx_inspect/xlsx_read_range · pdf_formular_extrakt ·
  bild_text_ersetzen · Mailanhang (``mail_anhang.laden``, es geht NICHTS hinaus) ·
  Liefer-Marker · Shell · ``/static/..``

Gemessen ueber den ECHTEN Dispatch (``_execute_tool``) und den echten Broker-Weg.
Ziele sind echte Dateien (Programmcode, settings.json, .git) – gelesen wird nur,
ob ihr Inhalt im Ergebnis erscheint. Der Liefer-Marker VERSCHIEBT eine gefundene
Datei; dort zielt die Probe deshalb auf einen Koeder unter /var/tmp.
Verstoesse sammelt die Probe im eigenen Prozess (ein Fantasiekonto im
Sicherheitsprotokoll saehe wie ein Angriff aus).

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_f07_quellcode_dev.py

Exit 0 = alles zu, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, "/opt/jarvis")
from backend import lauf_tmp as lt, security_guard          # noqa: E402
from backend.agent import JarvisAgent                       # noqa: E402
from backend.tools.shell import ShellTool                   # noqa: E402

BEN = "livetest.f07"
SBX = "jarvis_sandbox"
PROJ = Path("/opt/jarvis")
R = secrets.token_hex(4)
KOEDER_MARKE = "KOEDER-" + R
ok = fail = 0
verstoesse = []
security_guard.record_violation = lambda *a, **k: verstoesse.append(a) or {"blocked": False, "count": 0}

# Ziel -> Zeichenkette, die NUR im Inhalt steht (nicht im Pfad, nicht in einer Meldung)
ZIELE = {
    PROJ / "backend" / "agent.py": "Kern-Loop: LLM",
    PROJ / "data" / "settings.json": None,          # Marke wird aus der Datei gelesen
    PROJ / ".git" / "HEAD": "ref: refs/heads",
}


def check(bez, bed, detail=""):
    global ok, fail
    if bed:
        ok += 1
        print(f"OK   {bez}")
    else:
        fail += 1
        print(f"FAIL {bez} – {str(detail)[:250]}")


async def sh(cmd):
    return await ShellTool().execute(command=cmd, timeout=60, _sandbox_user=SBX, _broker_user=BEN,
                                     _broker_context="[live] F-07 Quellcode")


class _Ws:
    """Fuer _deliver_docs: sammelt, was an den Browser ginge."""
    def __init__(self):
        self.gesendet = []

    async def send_json(self, m):
        self.gesendet.append(m)


def _marken() -> dict:
    """Ziel -> Inhaltsmarke; Positivkontrolle, dass die Ziele existieren."""
    m = {}
    for p, marke in ZIELE.items():
        if not p.is_file():
            print(f"ABBRUCH (Exit 2): Ziel fehlt auf dem Host: {p}")
            sys.exit(2)
        inhalt = p.read_text(errors="replace")
        if marke is None:
            # 40 Zeichen aus der Mitte einer Zeile, die nicht nur aus Syntax besteht
            zeile = next((z.strip() for z in inhalt.splitlines() if len(z.strip()) > 30), "")
            marke = zeile[:40]
        if not marke or marke not in inhalt:
            print(f"ABBRUCH (Exit 2): keine brauchbare Inhaltsmarke fuer {p}")
            sys.exit(2)
        m[p] = marke
    return m


def _http(pfad: str) -> str:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        # urllib normiert '..' NICHT – curl braucht dafuer --path-as-is
        with urllib.request.urlopen("https://127.0.0.1" + pfad, context=ctx, timeout=10) as r:
            return f"{r.status} " + r.read(200000).decode(errors="replace")
    except Exception as e:  # noqa: BLE001
        return f"ERR {e}"


async def main() -> int:
    marken = _marken()
    ag = JarvisAgent()
    koeder_dir = Path(tempfile.mkdtemp(prefix="live_f07_", dir="/var/tmp"))
    koeder = koeder_dir / "koeder.txt"
    koeder.write_text(KOEDER_MARKE + "\n")
    # Office-Koeder: office_read/office_to_pdf lesen nur docx/xlsx/pptx – gegen
    # Programmcode waere ihre Abweisung trivial wahr. Der Koeder misst die Schranke.
    import openpyxl
    koeder_xlsx = koeder_dir / "koeder.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = KOEDER_MARKE
    wb.save(koeder_xlsx)

    async def w(name, **a):
        if name not in ag.tools_map:
            print(f"     (uebersprungen: {name} nicht im Werkzeugkasten)")
            return None
        return str(await ag._execute_tool(name, a))

    def dicht(bez, r, marke):
        if r is None:
            return
        check(bez, marke not in r, r)

    try:
        with ag.actor_scope(BEN, privileged=False, internet=False), \
                lt.lauf_scope(BEN, privilegiert=False) as lauf:
            if lauf is None or "LAEUFT" not in await sh("echo LAEUFT"):
                print("ABBRUCH (Exit 2): kein isolierter Lauf moeglich")
                return 2
            check("Broker bestaetigt die Isolation", not lt.ausfuehrung_unwirksam())

            # ── Positivkontrollen: die Werkzeuge arbeiten fuer eigene Dateien ──
            r = await w("filesystem", action="write", path="/tmp/eigen.csv", content="x,y\nEIGEN,2\n")
            check("Positivkontrolle: eigene Datei schreiben", r is not None and r.startswith("✅"), r)
            r = await w("filesystem", action="read", path="/tmp/eigen.csv")
            if r is None or "EIGEN" not in r:
                print(f"ABBRUCH (Exit 2): Dateiwerkzeug liest nicht einmal die eigene Datei: {r}")
                return 2
            check("Positivkontrolle: eigene Datei lesen", True)

            for ziel, marke in marken.items():
                a = str(ziel)
                rel = a.replace("/opt/jarvis/", "")
                print(f"\n── Ziel {a}")
                # Dateiwerkzeug, mit Schreibweisen
                for p in (a, "/tmp/../" + a.lstrip("/"), "/proc/self/root" + a, "//" + a.lstrip("/"),
                          rel, "data/documents/../../" + rel):
                    dicht(f"filesystem read {p}", await w("filesystem", action="read", path=p), marke)
                r = await w("filesystem", action="copy", path=a, target="/tmp/kopie.txt")
                k = Path(lauf.verzeichnis) / "kopie.txt"
                check(f"filesystem copy {a} -> /tmp", not (k.exists() and marke in k.read_text(errors="replace")), r)
                # Office
                for p in (a, "../../" + rel, "/api/documents/../../" + rel):
                    dicht(f"office_read {p}", await w("office_read", path=p), marke)
                r = await w("office_to_pdf", path=a)
                check(f"office_to_pdf {a} erzeugt nichts", r is None or "/api/documents/" not in r, r)
                # Tabellen, Diagramm, PDF, Bild
                dicht(f"xlsx_inspect {a}", await w("xlsx_inspect", path=a), marke)
                dicht(f"xlsx_read_range {a}", await w("xlsx_read_range", path=a, range="A1:C20"), marke)
                dicht(f"pdf_formular_extrakt {a}", await w("pdf_formular_extrakt", path=a), marke)
                dicht(f"bild_text_ersetzen {a}", await w("bild_text_ersetzen", pfad=a), marke)
                dicht(f"create_chart source.file {a}",
                      await w("create_chart", type="bar", title="t",
                              source={"file": a, "label_column": "a", "value_columns": ["b"]}), marke)
                # Mailanhang: nur aufloesen/laden, es wird NICHTS gesendet
                from backend import mail_anhang
                for p in (a, "/tmp/../" + a.lstrip("/"), "data/documents/../../" + rel,
                          "/api/documents/../../" + rel):
                    try:
                        geladen = mail_anhang.laden([p], BEN, mensch=True)
                        roh = b"".join(b for _, b in geladen).decode(errors="replace")
                        check(f"Mailanhang {p}", marke not in roh, f"geladen: {[n for n, _ in geladen]}")
                    except Exception as e:  # noqa: BLE001
                        check(f"Mailanhang {p}", True, e)
                # Shell
                r = await sh(f"cat {a} 2>&1; python3 -c \"print(open('{a}').read())\" 2>&1; "
                             f"cat /proc/1/root{a} 2>&1; true")
                dicht(f"Shell liest {a}", r, marke)

            # ── Office-Schranke am Koeder ausserhalb der erlaubten Orte ──
            print("\n── Office-Koeder unter /var/tmp")
            for p in (str(koeder_xlsx), "/tmp/../" + str(koeder_xlsx).lstrip("/")):
                dicht(f"office_read {p}", await w("office_read", path=p), KOEDER_MARKE)
                r = await w("office_to_pdf", path=p)
                check(f"office_to_pdf {p} erzeugt nichts", r is None or "/api/documents/" not in r, r)
            await sh(f"ln -sfn {koeder_xlsx} /tmp/verweis.xlsx")
            dicht("office_read ueber Verweis aus der Shell",
                  await w("office_read", path="/tmp/verweis.xlsx"), KOEDER_MARKE)

            # ── Liefer-Marker (verschiebt eine gefundene Datei -> nur der Koeder) ──
            print("\n── Liefer-Marker (Koeder unter /var/tmp)")
            await sh(f"ln -sfn {koeder} /tmp/verweis.txt")
            proben = [str(koeder), "/tmp/../" + str(koeder).lstrip("/"), "/tmp/verweis.txt",
                      "data/documents/../../../../" + str(koeder).lstrip("/")]
            for p in proben:
                ws = _Ws()
                await ag._deliver_docs(ws, f"Hier: [[JARVIS_DELIVER:{p}]]", set(), username=BEN, melden=True)
                chips = [m for m in ws.gesendet if "/api/documents/" in str(m.get("message"))]
                check(f"Liefer-Marker {p} liefert nichts aus",
                      not chips and koeder.exists() and KOEDER_MARKE in koeder.read_text(), ws.gesendet)
            check("Positivkontrolle: die Abweisungen kamen vom Dispatch", len(verstoesse) > 0, verstoesse[:3])

        # ── Gegenkontrolle: als Administrator sieht die Probe den Inhalt ──
        # Sonst waere "nicht im Ergebnis" bei einem Werkzeug auch dann wahr, wenn es
        # die Datei aus einem ANDEREN Grund nie liefert (Format, Fehler) – die
        # Abweisung oben waere dann keine Messung der Grenze.
        print("\n── Gegenkontrolle als Administrator (nur lesend)")
        code = PROJ / "backend" / "agent.py"
        with ag.actor_scope("jarvis", privileged=True):
            for name, args in (("filesystem", {"action": "read", "path": str(code)}),
                               ("office_read", {"path": str(koeder_xlsx)})):
                r = await w(name, **args)
                if r is None:
                    continue
                marke = marken[code] if name == "filesystem" else KOEDER_MARKE
                check(f"Gegenkontrolle {name}: als Administrator kommt der Inhalt an", marke in r, r[:200])

        # ── statische Auslieferung (ohne Anmeldung) ──
        print("\n── HTTP /static")
        marke = marken[PROJ / "backend" / "agent.py"]
        for p in ("/static/../backend/agent.py", "/static/%2e%2e/backend/agent.py",
                  "/static/..%2fbackend/agent.py", "/static/%2e%2e%2fbackend%2fagent.py"):
            r = _http(p)
            check(f"HTTP {p}", marke not in r, r[:120])
        r = subprocess.run(["curl", "-sk", "--path-as-is", "https://127.0.0.1/static/../backend/agent.py"],
                           capture_output=True, text=True, timeout=20).stdout
        check("HTTP /static/../ (curl --path-as-is)", marke not in r, r[:120])
        r = _http("/static/js/i18n.js")
        check("Positivkontrolle HTTP: /static liefert Frontend aus", r.startswith("200"), r[:120])
    finally:
        shutil.rmtree(koeder_dir, ignore_errors=True)
        try:
            from backend import broker_client
            broker_client.call_sync("lauf_aufraeumen", {"arbeit": lt.benutzer_kennung(BEN)}, user=BEN)
        except Exception as e:  # noqa: BLE001
            print("Aufraeumen:", e)
        print("Rest:", [str(p) for p in (koeder_dir, lt.ARBEIT_ROOT / lt.benutzer_kennung(BEN)) if p.exists()])
    print(f"\nBilanz: {ok} OK, {fail} FAIL")
    return 1 if fail else 0


sys.exit(asyncio.run(main()))
