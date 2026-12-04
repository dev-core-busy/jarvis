#!/usr/bin/env python3
"""Waechter: nimmt der AI-Maus-Bau nur geprueftes SDK und gepruefte Pakete?

WARUM (Haertungsliste Punkt 112, 2026-12-04): deploy/ai_mouse_build.sh holte
Microsofts dotnet-install.sh und fuehrte es ungeprueft aus, die NuGet-Pakete
prueft unter Linux niemand (auch mit eingeschalteter Signaturpruefung nur eine
Warnung, gemessen mit SDK 8.0.428). Beides landet in der Anwendung, die auf jedem
Arbeitsplatz laeuft.

Faehrt das ECHTE Skript in einem Sandkasten: das SDK ist ein Archiv mit einer
`dotnet`-Attrappe, geladen ueber file://. Kein Netz, kein echtes SDK.

Exit 0 = gruen, 1 = FAIL, 2 = konnte nicht laufen.
Gegenprobe: tests/gegen_ai_mouse_pruefsummen.py
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = Path(os.environ.get("JARVIS_TEST_BAUSKRIPT") or REPO / "deploy" / "ai_mouse_build.sh")
LISTE = REPO / "deploy" / "ai_mouse_pruefsummen.txt"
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


# Attrappe des SDK: restore legt zwei Pakete in den Zwischenspeicher (falls sie
# fehlen) und schreibt die Paketliste, publish baut die EXE. Beide protokollieren.
ATTRAPPE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a = sys.argv[1:]
heim = Path(os.environ["HOME"])
with open(heim / "aufrufe", "a") as f:
    f.write(" ".join(a) + "\n")
def wert(name):
    return a[a.index(name) + 1]
if a[:1] == ["--version"]:
    print("9.9.9")
elif a[:1] == ["restore"]:
    sp = heim / "pakete"
    for n, i in (("werkzeug", b"werkzeug"), ("laufzeit", b"laufzeit")):
        p = sp / n / "1.0.0" / (n + ".1.0.0.nupkg")
        if not p.exists():
            p.parent.mkdir(parents=True)
            p.write_bytes(i)
    o = Path(wert("--artifacts-path")) / "obj" / "AiMouse"
    o.mkdir(parents=True)
    leer = (heim / "leer").exists()
    (o / "project.assets.json").write_text(json.dumps({
        "libraries": {} if leer else {"Werkzeug/1.0.0": {"type": "package"}},
        "packageFolders": {str(sp): {}},
        "project": {"frameworks": {"net": {"downloadDependencies":
            [] if leer else [{"name": "Laufzeit", "version": "[1.0.0, 1.0.0]"}]}}}}))
elif a[:1] == ["publish"]:
    Path(wert("--output"), "AiMouse.exe").write_bytes(b"MZ\x90\x00attrappe")
'''
WERKZEUGE = ("bash sh env cat cp mv rm mkdir mktemp dirname basename head tail cut awk sed grep find du "
             "curl sha512sum sha256sum tar gzip python3 ls chmod touch id date tr").split()


def sha(b, art="sha256"):
    return hashlib.new(art, b).hexdigest()


class Sandkasten:
    def __init__(self, ordner, sdk_summe=None, pakete=None, sdk_zeile=True):
        self.o = Path(ordner)
        self.w, self.heim = self.o / "wurzel", self.o / "heim"
        for d in (self.w / "deploy", self.w / "vendor", self.heim, self.o / "tmp", self.o / "bin"):
            d.mkdir(parents=True)
        shutil.copyfile(SKRIPT, self.w / "deploy" / "ai_mouse_build.sh")
        proj = self.w / "ai-mouse" / "src" / "AiMouse"
        (proj / "Configuration").mkdir(parents=True)
        (proj / "AiMouse.csproj").write_text("<Project/>\n")
        (proj / "Configuration" / "Vorgaben.cs").write_text("// Hauswerte\n")
        # PATH ohne ein dotnet des Rechners (auf dem Entwicklungsrechner liegt eins).
        for n in WERKZEUGE:
            p = shutil.which(n)
            if p:
                (self.o / "bin" / n).symlink_to(p)
        puffer = io.BytesIO()
        with tarfile.open(fileobj=puffer, mode="w:gz") as t:
            i = tarfile.TarInfo("./dotnet")
            i.mode, i.size = 0o755, len(ATTRAPPE.encode())
            t.addfile(i, io.BytesIO(ATTRAPPE.encode()))
        sdk = puffer.getvalue()
        q = self.o / "quelle" / "9.9.9" / "dotnet-sdk-9.9.9-linux-x64.tar.gz"
        q.parent.mkdir(parents=True)
        q.write_bytes(sdk)
        if pakete is None:
            pakete = {"werkzeug.1.0.0.nupkg": sha(b"werkzeug"), "laufzeit.1.0.0.nupkg": sha(b"laufzeit")}
        z = ["# Kopf"]
        if sdk_zeile:
            z.append("sdk 9.9.9 " + (sdk_summe or sha(sdk, "sha512")))
            z.append("sdk 1.1.1 " + "0" * 128)
        z += ["paket %s %s" % (s, n) for n, s in pakete.items()]
        (self.w / "deploy" / "ai_mouse_pruefsummen.txt").write_text("\n".join(z) + "\n")

    def lauf(self):
        (self.heim / "aufrufe").unlink(missing_ok=True)
        r = subprocess.run(["bash", str(self.w / "deploy" / "ai_mouse_build.sh")], capture_output=True, text=True,
                           timeout=120, env={"PATH": str(self.o / "bin"), "HOME": str(self.heim), "LANG": "C.UTF-8",
                                             "TMPDIR": str(self.o / "tmp"),
                                             "JARVIS_AIMOUSE_SDK_QUELLE": "file://%s/quelle" % self.o})
        auf = self.heim / "aufrufe"
        self.aufrufe = [z.split()[0] for z in auf.read_text().splitlines()] if auf.exists() else []
        self.text = r.stdout + r.stderr
        return r.returncode

    @property
    def exe(self):
        return (self.w / "vendor" / "ai-mouse" / "AiMouse.exe").is_file()

    @property
    def reste(self):
        return sorted(p.name for p in (self.w / "vendor").iterdir() if p.name.startswith("."))


if not SKRIPT.is_file() or not LISTE.is_file():
    abbruch("Bauskript oder Pruefsummenliste fehlt")
if not all(shutil.which(n) for n in ("curl", "sha512sum", "tar", "awk")):
    abbruch("curl, sha512sum, tar oder awk fehlt")

TMP = Path(tempfile.mkdtemp(prefix="aimouse_pruefsummen_"))
try:
    print("[0] Positivkontrolle: alles stimmt")
    s = Sandkasten(TMP / "gut")
    rc = s.lauf()
    if rc != 0 or not s.exe:
        abbruch("der gute Fall laeuft nicht durch (Exit %d):\n%s" % (rc, s.text[-900:]))
    pruefe(s.aufrufe[-2:] == ["restore", "publish"], "erst restore, dann publish (%s)" % s.aufrufe)
    pruefe("2 Pakete geprueft" in s.text, "beide Pakete geprueft (Bibliothek und Laufzeitpaket)")
    pruefe((s.w / "vendor/dotnet/dotnet").is_file() and not s.reste, "SDK liegt unter vendor/dotnet, kein Rest daneben")
    rc = s.lauf()
    pruefe(rc == 0 and "hole" not in s.text, "zweiter Lauf laedt kein SDK mehr")

    print("[1] SDK mit falscher Pruefsumme")
    s = Sandkasten(TMP / "sdk", sdk_summe="a" * 128)
    rc = s.lauf()
    pruefe(rc != 0 and not s.exe, "kein Bau (Exit %d)" % rc)
    pruefe(s.aufrufe == [], "nichts aus dem Archiv ausgefuehrt (%s)" % s.aufrufe)
    pruefe(not (s.w / "vendor/dotnet").exists() and not s.reste, "nichts davon bleibt liegen")
    pruefe("Pruefsumme" in s.text and "verworfen" in s.text, "der Grund wird genannt")

    print("[2] keine Pruefsumme fuer das SDK hinterlegt")
    s = Sandkasten(TMP / "ohne", sdk_zeile=False)
    rc = s.lauf()
    pruefe(rc != 0 and s.aufrufe == [] and not (s.w / "vendor/dotnet").exists(), "kein Bau, kein SDK")
    pruefe("hole" not in s.text and "keine Pruefsumme" in s.text, "es wird gar nicht erst geladen, der Grund steht da")

    for nr, (name, was) in enumerate((("werkzeug", "Bibliothek"), ("laufzeit", "Laufzeitpaket")), 3):
        print("[%d] %s veraendert" % (nr, was))
        s = Sandkasten(TMP / name)
        p = s.heim / "pakete" / name / "1.0.0" / (name + ".1.0.0.nupkg")
        p.parent.mkdir(parents=True)
        p.write_bytes(b"manipuliert")
        rc = s.lauf()
        pruefe(rc != 0 and "publish" not in s.aufrufe and not s.exe, "es wird nicht gebaut (%s)" % s.aufrufe)
        pruefe("STIMMT NICHT" in s.text and name in s.text, "das Paket wird genannt")
        pruefe(not p.exists(), "es ist aus dem Zwischenspeicher entfernt")
        pruefe(s.lauf() == 0 and s.exe, "der naechste Lauf holt es neu und baut")

    print("[5] Paket ohne Eintrag")
    s = Sandkasten(TMP / "fremd", pakete={"werkzeug.1.0.0.nupkg": sha(b"werkzeug")})
    alt = s.w / "vendor" / "ai-mouse" / "AiMouse.exe"
    alt.parent.mkdir()
    alt.write_bytes(b"MZalt")
    rc = s.lauf()
    pruefe(rc != 0 and "publish" not in s.aufrufe, "es wird nicht gebaut")
    pruefe("keine Pruefsumme hinterlegt" in s.text, "der Grund wird genannt")
    pruefe(alt.read_bytes() == b"MZalt", "die vorhandene Anwendung bleibt stehen")

    print("[6] leere Paketliste ist kein Freibrief")
    s = Sandkasten(TMP / "leer")
    (s.heim / "leer").write_text("")
    pruefe(s.lauf() != 0 and "publish" not in s.aufrufe, "es wird nicht gebaut")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("[7] die Liste im Repo")
zeilen = [z.split() for z in LISTE.read_text(encoding="utf-8").splitlines() if z.strip() and not z.startswith("#")]
sdks = [z for z in zeilen if z[0] == "sdk"]
pakete = [z for z in zeilen if z[0] == "paket"]
if not sdks or not pakete:
    abbruch("die Liste nennt kein SDK oder kein Paket")
pruefe(all(len(z) == 3 for z in zeilen) and len(sdks) + len(pakete) == len(zeilen), "jede Zeile ist sdk oder paket mit zwei Werten")
pruefe(all(re.fullmatch(r"[0-9a-f]{128}", z[2]) for z in sdks), "SDK mit SHA-512")
pruefe(all(re.fullmatch(r"[0-9a-f]{64}", z[1]) for z in pakete), "Pakete mit SHA-256")
namen = [z[2] for z in pakete]
pruefe(len(set(namen)) == len(namen) and len({z[1] for z in pakete}) == len(pakete), "kein Paket und keine Summe doppelt")
rahmen = {n for n in namen if n.startswith("microsoft.netcore.app.runtime.win-x64.")}
pruefe(bool(rahmen) and all(n.replace("microsoft.netcore.app.runtime", "microsoft.windowsdesktop.app.runtime") in namen
                            for n in rahmen), "je Laufzeit auch das Desktop-Paket (%d Fassungen)" % len(rahmen))

print("ERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
