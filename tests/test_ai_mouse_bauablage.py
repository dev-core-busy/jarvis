#!/usr/bin/env python3
"""Waechter: legt der AI-Maus-Bau (deploy/ai_mouse_build.sh) nichts unter dem
Quellbaum ab?

WARUM (ECHT 28.11.2026, AIDE-Mail „nicht erklaert"): `dotnet publish` legte
seine Zwischenstaende als obj/ und bin/ neben das Projekt, also unter
/opt/jarvis. Beides ist gitignoriert, steht in keinem signierten Stand, und der
AIDE-Abgleich meldete nach jedem Bau 17 Dateien, die niemand ausfuehrt und
niemand ausliefert.

Gemessen wird die WIRKUNG: das echte Skript laeuft in einem Sandkasten gegen
eine `dotnet`-Attrappe, die sich verhaelt wie das SDK (ohne --artifacts-path
schreibt sie obj/ und bin/ neben das Projekt, mit nur dorthin). Die Zusagen:
  1. nach dem Bau gibt es im Projektordner weder obj/ noch bin/ – auch die
     Reste frueherer Baue sind weg;
  2. die Zwischenstaende liegen im Arbeitsordner des Laufs (TMPDIR), nicht
     unter der Wurzel;
  3. der Arbeitsordner ist nach dem Lauf geloescht;
  4. der uebrige Quellbaum bleibt unberuehrt, die EXE liegt in vendor/;
  5. JEDER dotnet-Aufruf laeuft mit abgeschalteter Telemetrie
     (DOTNET_CLI_TELEMETRY_OPTOUT=1) – auch wenn der Aufrufer 0 vererbt.
     Anlass 2026-12-06: Verbindungen zu dc.services.visualstudio.com
     (Application Insights), das Bauskript setzte den Schalter nicht.

JARVIS_TEST_BAUSKRIPT: Pfad einer (sabotierten) Kopie des Skripts – fuer
tests/gegen_ai_mouse_bauablage.py; der Arbeitsbaum wird nie angefasst.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = Path(os.environ.get("JARVIS_TEST_BAUSKRIPT") or REPO / "deploy" / "ai_mouse_build.sh")
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


# Attrappe fuer `dotnet publish`: Ablage wie das SDK (gemessen 28.11.2026
# lokal mit 8.0.425, 04.12.2026 mit 10.0.404: mit --artifacts-path landen bin/ und obj/ darunter, der
# Projektordner bleibt leer).
ATTRAPPE = r'''#!/usr/bin/env python3
import os, sys
from pathlib import Path
a = sys.argv[1:]
# Je Aufruf: erstes Argument + Telemetrie-Schalter, wie ihn das SDK saehe.
with open(os.environ["ATTRAPPE_UMGEBUNG"], "a") as f:
    f.write("%s\t%s\n" % ((a[:1] or ["-"])[0], os.environ.get("DOTNET_CLI_TELEMETRY_OPTOUT", "<fehlt>")))
def wert(name):
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None
# restore legt nur die Paketliste ab (seit 2026-12-04 ein eigener Schritt): ein
# Paket, dessen Pruefsumme der Sandkasten unten eintraegt.
if a[:1] == ["restore"]:
    import json
    speicher = Path(os.environ["HOME"]) / "pakete"
    ort = speicher / "beispiel" / "1.0.0"
    ort.mkdir(parents=True, exist_ok=True)
    (ort / "beispiel.1.0.0.nupkg").write_bytes(b"paket")
    art = wert("--artifacts-path")
    o = (Path(art) / "obj" / "AiMouse") if art else Path(a[1]).parent / "obj"
    o.mkdir(parents=True, exist_ok=True)
    (o / "project.assets.json").write_text(json.dumps({
        "libraries": {"Beispiel/1.0.0": {"type": "package"}}, "packageFolders": {str(speicher): {}},
        "project": {"frameworks": {}}}))
    sys.exit(0)
if a[:1] == ["--version"]:
    print("9.9.9")
if a[:1] != ["publish"]:
    sys.exit(0)
Path(os.environ["ATTRAPPE_PROTOKOLL"]).write_text("\n".join(a))
projekt = Path(a[1]).parent
art, aus = wert("--artifacts-path"), wert("--output")
if art:
    obj, binr = Path(art) / "obj" / "AiMouse", Path(art) / "bin" / "AiMouse"
else:
    obj, binr = projekt / "obj" / "Release", projekt / "bin" / "Release"
for d in (obj, binr):
    d.mkdir(parents=True, exist_ok=True)
(obj / "project.assets.json").write_text("{}")
(binr / "AiMouse.dll").write_bytes(b"MZdll")
Path(aus).mkdir(parents=True, exist_ok=True)
(Path(aus) / "AiMouse.exe").write_bytes(b"MZ\x90\x00attrappe")
'''

if not SKRIPT.is_file():
    abbruch("Bauskript fehlt: %s" % SKRIPT)

SANDKASTEN = Path(tempfile.mkdtemp(prefix="aimouse_bauablage_"))
try:
    W = SANDKASTEN / "wurzel"
    (W / "deploy").mkdir(parents=True)
    shutil.copyfile(SKRIPT, W / "deploy" / "ai_mouse_build.sh")
    (W / "deploy" / "ai_mouse_pruefsummen.txt").write_text(
        "sdk 9.9.9 " + "0" * 128 + "\npaket %s beispiel.1.0.0.nupkg\n" % hashlib.sha256(b"paket").hexdigest())
    PROJ = W / "ai-mouse" / "src" / "AiMouse"
    (PROJ / "Configuration").mkdir(parents=True)
    (PROJ / "AiMouse.csproj").write_text("<Project Sdk=\"Microsoft.NET.Sdk\"></Project>\n")
    (PROJ / "Program.cs").write_text("static class Program {}\n")
    (PROJ / "Configuration" / "Vorgaben.cs").write_text("// Hauswerte\n")
    # Reste eines frueheren Baus im Projektordner (Zustand von DEV und ECHT)
    for rest in ("obj/Release/net8.0-windows/win-x64/PublishOutputs.1b6d4a0ff0.txt",
                 "bin/Release/net8.0-windows/win-x64/AiMouse.deps.json"):
        (PROJ / rest).parent.mkdir(parents=True, exist_ok=True)
        (PROJ / rest).write_text("alt\n")
    ATT = SANDKASTEN / "attrappe"
    ATT.mkdir()
    (ATT / "dotnet").write_text(ATTRAPPE)
    os.chmod(ATT / "dotnet", 0o755)
    TMPD = SANDKASTEN / "tmp"
    TMPD.mkdir()
    PROT = SANDKASTEN / "dotnet.args"
    UMG = SANDKASTEN / "dotnet.umgebung"
    # Ohne Python-Interpreter unter der Wurzel scheitern Hauswerte und Signatur
    # (fail-open, je eine Warnung) – beides ist hier nicht Gegenstand.
    env = {"PATH": "%s:/usr/bin:/bin" % ATT, "HOME": str(SANDKASTEN), "TMPDIR": str(TMPD),
           "LANG": "C", "JARVIS_AIMOUSE_SDK_AUTO": "0", "ATTRAPPE_PROTOKOLL": str(PROT),
           "ATTRAPPE_UMGEBUNG": str(UMG),
           # Geerbte 0: der Bau muss die Telemetrie trotzdem abschalten
           "DOTNET_CLI_TELEMETRY_OPTOUT": "0"}
    r = subprocess.run(["bash", str(W / "deploy" / "ai_mouse_build.sh")], env=env, capture_output=True,
                       text=True, timeout=120)
    ausgabe = (r.stdout + r.stderr).strip()

    print("[0] Positivkontrolle")
    exe = W / "vendor" / "ai-mouse" / "AiMouse.exe"
    if r.returncode != 0 or not PROT.is_file() or not exe.is_file():
        abbruch("Bau lief nicht durch (Exit %d, Attrappe gerufen: %s):\n%s"
                % (r.returncode, PROT.is_file(), ausgabe[-800:]))
    argv = PROT.read_text().split("\n")
    pruefe(argv[:1] == ["publish"] and exe.read_bytes()[:2] == b"MZ",
           "dotnet publish gerufen, EXE liegt in vendor/ai-mouse")

    print("[1] Projektordner ohne Bauausgabe")
    pruefe(not (PROJ / "obj").exists(), "kein obj/ im Projektordner")
    pruefe(not (PROJ / "bin").exists(), "kein bin/ im Projektordner")
    reste = sorted(str(p.relative_to(W)) for p in W.rglob("*")
                   if p.is_file() and p.parts[-1] in ("project.assets.json", "AiMouse.dll",
                                                      "PublishOutputs.1b6d4a0ff0.txt", "AiMouse.deps.json"))
    pruefe(not reste, "keine Bauausgabe irgendwo unter der Wurzel (%s)" % (reste or "keine"))

    print("[2] Zwischenstaende im Arbeitsordner des Laufs")
    art = None
    for i, x in enumerate(argv):
        if x == "--artifacts-path" and i + 1 < len(argv):
            art = argv[i + 1]
    pruefe(art is not None, "dotnet publish bekommt --artifacts-path (%s)" % art)
    if art is not None:
        ap = Path(art).resolve()
        pruefe(ap.is_relative_to(TMPD.resolve()) and not ap.is_relative_to(W.resolve()),
               "--artifacts-path liegt im TMPDIR, nicht unter der Wurzel")

    print("[3] Arbeitsordner aufgeraeumt")
    pruefe(not any(TMPD.iterdir()), "TMPDIR nach dem Lauf leer (%s)" % [p.name for p in TMPD.iterdir()])

    print("[4] Quellbaum sonst unberuehrt")
    pruefe((PROJ / "Program.cs").read_text() == "static class Program {}\n"
           and (PROJ / "AiMouse.csproj").is_file() and (PROJ / "Configuration" / "Vorgaben.cs").is_file(),
           "Quelldateien und Vorgaben.cs stehen unveraendert")

    print("[5] Telemetrie bei jedem dotnet-Aufruf aus")
    aufrufe = [z.split("\t") for z in (UMG.read_text().splitlines() if UMG.is_file() else []) if z]
    befehle = {z[0] for z in aufrufe}
    # Positivkontrolle: die Attrappe hat restore UND publish mitgeschrieben
    if not {"restore", "publish"} <= befehle:
        abbruch("Umgebung der dotnet-Aufrufe nicht erfasst (gesehen: %s)" % sorted(befehle))
    falsch = ["%s=%s" % (z[0], z[1] if len(z) > 1 else "?") for z in aufrufe if len(z) < 2 or z[1] != "1"]
    pruefe(not falsch, "alle %d dotnet-Aufrufe mit DOTNET_CLI_TELEMETRY_OPTOUT=1 (abweichend: %s)"
           % (len(aufrufe), falsch or "keine"))
finally:
    shutil.rmtree(SANDKASTEN, ignore_errors=True)

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
