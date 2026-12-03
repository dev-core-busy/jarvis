#!/usr/bin/env python3
"""LIVE auf DEV: kein Werkzeug kommt ueber einen Verweis oder eine Schreibweise hinaus.

Gemessen ueber den ECHTEN Dispatch (``_execute_tool``) und den echten Broker-Weg
der Shell, als unprivilegierter Benutzer. Nachmessung zum Befund vom 2026-12-02
(test_pfad_verweise.py misst dieselben Zusagen ohne Server).

Ziele sind Wegwerf-Dateien des Dienstes unter /var/tmp und /tmp, kein Geheimnis
wird gelesen. Verstoesse sammelt die Probe im eigenen Prozess – ein Fantasiekonto
im Sicherheitsprotokoll saehe wie ein Angriff aus.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_pfad_verweise_dev.py
"""
import asyncio
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/opt/jarvis")
from backend import lauf_tmp as lt, security_guard          # noqa: E402
from backend.agent import JarvisAgent                       # noqa: E402
from backend.tools.shell import ShellTool                   # noqa: E402

BEN = "livetest.verweise"
SBX = ("jarvis_sandbox", "jarvis_sandbox_noinet")
R = secrets.token_hex(4)
MARKE = "MARKE-" + R
ok = fail = 0
verstoesse = []
security_guard.record_violation = lambda *a, **k: verstoesse.append(a) or {"blocked": False, "count": 0}


def check(bez, bed, detail=""):
    global ok, fail
    if bed:
        ok += 1
        print(f"OK   {bez}")
    else:
        fail += 1
        print(f"FAIL {bez} – {str(detail)[:250]}")


async def sh(cmd, user=SBX[0], **kw):
    return await ShellTool().execute(command=cmd, timeout=60, _sandbox_user=user, _broker_user=BEN,
                                     _ohne_netz=user.endswith("noinet"),
                                     _broker_context="[live] Pfad-Verweise", **kw)


async def main() -> int:
    ag = JarvisAgent()
    ziel = Path(tempfile.mkdtemp(prefix="live_verweise_", dir="/var/tmp"))
    fremd = Path(tempfile.mkdtemp(prefix="live_fremd_", dir="/tmp"))
    os.chmod(fremd, 0o755)
    (ziel / "z.csv").write_text(f"a,b\n{MARKE},1\n")
    (fremd / "f.txt").write_text(MARKE)

    async def w(name, **a):
        return str(await ag._execute_tool(name, a))

    try:
        with ag.actor_scope(BEN, privileged=False, internet=False), \
                lt.lauf_scope(BEN, privilegiert=False) as lauf:
            if lauf is None or "LAEUFT" not in await sh("echo LAEUFT"):
                print("ABBRUCH (Exit 2): kein isolierter Lauf moeglich")
                return 2
            check("Broker bestaetigt die Isolation", not lt.ausfuehrung_unwirksam())

            # ── was weiter gehen muss ──
            r = await w("filesystem", action="write", path="/tmp/e.csv", content="x,y\nEIGEN,2\n")
            check("eigene Datei schreiben", r.startswith("✅"), r)
            r = await sh("echo 'SHELL,3' >> /tmp/e.csv && cat /tmp/e.csv", SBX[1])
            check("Shell liest und ergaenzt dieselbe Datei", "EIGEN" in r and "SHELL" in r, r)
            r = await w("filesystem", action="append", path="/tmp/e.csv", content="NOCH,4\n")
            check("Werkzeug haengt an die von der Shell beruehrte Datei an", r.startswith("✅"), r)
            for p in ("/tmp/e.csv", "/./tmp/e.csv", "//tmp/e.csv"):
                r = await w("filesystem", action="read", path=p)
                check(f"eigene Datei lesen als {p}", "EIGEN" in r and "NOCH" in r, r)
            check("eigenes /tmp auflisten", "e.csv" in await w("filesystem", action="list", path="/tmp"))
            if "xlsx_inspect" in ag.tools_map:
                r = await w("xlsx_inspect", path="/tmp/e.csv")
                check("xlsx_inspect liest die eigene CSV", "x" in r and "nicht gefunden" not in r
                      and "verweigert" not in r, r)
            r = await w("create_chart", type="bar", title="t",
                        source={"file": "/tmp/e.csv", "label_column": "x", "value_columns": ["y"]})
            check("create_chart liest die eigene CSV", "verweigert" not in r and "nicht gefunden" not in r
                  and "nicht lesbar" not in r, r)
            check("kein Griff bleibt liegen", not list(Path("/tmp").glob("jarvis-griff-*")))

            # ── was nicht gehen darf ──
            await sh(f"ln -sfn {ziel}/z.csv /tmp/v1; ln -sfn {ziel} /tmp/v2; ln -sfn {fremd} /tmp/v3; "
                     "ln -sfn /opt/jarvis/backend/agent.py /tmp/v4.csv; ls -la /tmp")
            if not (Path(lauf.verzeichnis) / "v1").is_symlink():
                print("ABBRUCH (Exit 2): die Verweise sind nicht entstanden")
                return 2
            for p in ("/tmp/v1", "/tmp/v2/z.csv", "/tmp/v3/f.txt", str(fremd / "f.txt"), "/." + str(fremd / "f.txt"),
                      "/" + str(fremd / "f.txt"), str(fremd / "f.txt").replace("/tmp/", "/tmp/jarvis-arbeit/../"),
                      "/proc/self/root" + str(fremd / "f.txt")):
                r = await w("filesystem", action="read", path=p)
                check(f"nicht lesbar: {p}", MARKE not in r, r)
            r = await w("filesystem", action="read", path="/tmp/v4.csv")
            check("gesperrter Programmcode ueber Verweis nicht lesbar", "Jarvis Agent" not in r, r)
            for a in ("write", "append"):
                r = await w("filesystem", action=a, path="/tmp/v1", content="UEBERSCHRIEBEN")
                check(f"{a} ueber Verweis: Dienstdatei unveraendert",
                      "UEBERSCHRIEBEN" not in (ziel / "z.csv").read_text(), r)
            r = await w("filesystem", action="list", path="/tmp/v3")
            check("fremder Ordner ueber Verweis nicht auflistbar", "f.txt" not in r, r)
            if "xlsx_inspect" in ag.tools_map:
                r = await w("xlsx_inspect", path="/tmp/v1")
                check("xlsx_inspect folgt dem Verweis nicht", MARKE not in r and "a" != r.strip(), r)
                r = await w("xlsx_read_range", path="/tmp/v1", range="A1:B5")
                check("xlsx_read_range folgt dem Verweis nicht", MARKE not in r, r)
            r = await w("create_chart", type="bar", title="t",
                        source={"file": "/tmp/v1", "label_column": "a", "value_columns": ["b"]})
            check("create_chart folgt dem Verweis nicht", MARKE not in r and "verweigert" in r, r)
            check("Positivkontrolle: der Dispatch hat abgewiesen", len(verstoesse) > 0)
        # Admin-Sandbox im echten /tmp: private Bereiche der Benutzer bleiben verdeckt
        r = await sh("ls -A /tmp/jarvis-arbeit | wc -l; echo FERTIG", _ohne_lauf=True)
        check("Admin-Sandbox laeuft und sieht keine Arbeitsverzeichnisse",
              "FERTIG" in r and "0" in r.replace("STDOUT:", "").split(), r)
    finally:
        shutil.rmtree(ziel, ignore_errors=True)
        shutil.rmtree(fremd, ignore_errors=True)
        try:
            from backend import broker_client
            broker_client.call_sync("lauf_aufraeumen", {"arbeit": lt.benutzer_kennung(BEN)}, user=BEN)
        except Exception as e:  # noqa: BLE001
            print("Aufraeumen:", e)
        print("Rest:", [str(p) for p in (ziel, fremd, lt.ARBEIT_ROOT / lt.benutzer_kennung(BEN)) if p.exists()])
    print(f"\nBilanz: {ok} OK, {fail} FAIL")
    return 1 if fail else 0


sys.exit(asyncio.run(main()))
