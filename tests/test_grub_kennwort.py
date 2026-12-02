#!/usr/bin/env python3
"""Waechter: GRUB-Kennwort (Haertung D6, deploy/security/grub_kennwort.sh).

Zusagen:
  [1] --setzen richtet den Schutz ein: gueltige grub.cfg (grub-script-check),
      Kennwort-Wert passt zum eingegebenen Kennwort (mit hashlib nachgerechnet),
      Freigabe des Starts steht VOR dem ersten Eintrag, Dateien nur fuer root.
      Das Kennwort steht nirgends im Klartext, auch nicht in einem Aufruf.
  [2] Unbrauchbare Kennwoerter aendern nichts: zu kurz, verschieden, Zeichen,
      die auf der GRUB-Tastatur woanders liegen.
  [3] Aendert sich 10_linux so, dass ein Eintrag die Freigabe nicht mehr traegt,
      richtet --setzen nichts ein, und die schon eingerichtete Datei gibt beim
      naechsten update-grub KEIN Kennwort aus – sonst bliebe der Server stehen.
  [4] Jeder Fehlschlag laesst grub.cfg byte-gleich und stellt die vorherige
      Quelldatei wieder her.
  [5] Wechseln und Entfernen. 10_linux (Paketdatei) wird nie angefasst.
  [6] Die Pruefung passt zur ECHTEN 10_linux dieses Rechners (falls Debian).

Was der Waechter nicht sieht – ob GRUB wirklich so startet – misst
tests/live_grub_kennwort.py in QEMU.

Gegenprobe: JARVIS_GRUB_PRUEFLING zeigt auf eine Kopie.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = Path(os.environ.get("JARVIS_GRUB_PRUEFLING") or REPO / "deploy" / "security" / "grub_kennwort.sh")
PW = "abcdef0123456789.,X"
PW2 = "Xwvutsrq9876543210"
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:300]}" if detail != "" else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


for w in ("grub-mkpasswd-pbkdf2", "grub-script-check"):
    if not shutil.which(w, path="/usr/bin:/usr/sbin:/bin:/sbin"):
        abbruch(f"{w} fehlt")
if not SKRIPT.is_file():
    abbruch(f"Pruefling fehlt: {SKRIPT}")

SK = Path(tempfile.mkdtemp(prefix="jv_grub_"))
KOPF = '''#!/bin/sh
cat <<'E'
if [ x"${feature_menuentry_id}" = xy ]; then
  menuentry_id_option="--id"
else
  menuentry_id_option=""
fi
export menuentry_id_option
E
'''
# Die echo-Zeilen haben die Form von Debians 10_linux (daran misst das Skript)
LINUX = '''#!/bin/sh
CLASS="--class gnu-linux --class os"
      echo "menuentry 'Debian GNU/Linux' ${CLASS} \\$menuentry_id_option 'gnulinux-simple-x' {"
      echo "	echo Start"
      echo "}"
    echo "submenu 'Advanced options' \\$menuentry_id_option 'gnulinux-advanced-x' {"
      echo "menuentry 'Alter Kernel' ${CLASS} \\$menuentry_id_option 'gnulinux-alt-x' {"
      echo "	echo Alt"
      echo "}"
echo "}"
'''
ANDERE = '''#!/bin/sh
echo "menuentry 'Firmware' { echo fw; }" | sed 's/{ echo fw; }/{\\n\\techo fw\\n}/'
'''


class Kasten:
    """Eigenes grub.d + grub.cfg und ein grub-mkconfig, das wie Debians die
    ausfuehrbaren Dateien der Reihe nach laufen laesst."""

    def __init__(self, name):
        self.d = SK / name
        self.grubd, self.bin = self.d / "grub.d", self.d / "bin"
        self.cfg = self.d / "boot" / "grub.cfg"
        self.log = self.d / "aufrufe.log"
        for p in (self.grubd, self.bin, self.cfg.parent):
            p.mkdir(parents=True)
        for n, t in (("00_header", KOPF), ("10_linux", LINUX), ("30_uefi-firmware", ANDERE)):
            (self.grubd / n).write_text(t)
            (self.grubd / n).chmod(0o755)
        (self.bin / "grub-mkconfig").write_text(f'''#!/bin/sh
echo "grub-mkconfig $*" >> "{self.log}"
[ -f "{self.d}/mkconfig_kaputt" ] && exit 1
umask 077
: > "$2.new"
for i in "{self.grubd}"/*; do
  if [ -x "$i" ]; then
    {{ echo; echo "### BEGIN /etc/grub.d/$(basename "$i") ###"; "$i"; echo "### END /etc/grub.d/$(basename "$i") ###"; }} >> "$2.new" 2>>"{self.log}" || exit 1
  fi
done
# gueltige Syntax, aber keine Freigabe – der Fall, in dem der Server stehen bliebe
[ -f "{self.d}/frei_weg" ] && sed -i -e 's/--unrestricted --id/--id/' -e 's/"--unrestricted"/""/' "$2.new"
grub-script-check "$2.new" || exit 1
mv -f "$2.new" "$2"
''')
        (self.bin / "grub-mkconfig").chmod(0o755)
        (self.bin / "grub-mkpasswd-pbkdf2").write_text(f'''#!/bin/sh
echo "grub-mkpasswd-pbkdf2 $*" >> "{self.log}"
exec /usr/bin/grub-mkpasswd-pbkdf2 "$@"
''')
        (self.bin / "grub-mkpasswd-pbkdf2").chmod(0o755)
        subprocess.run([self.bin / "grub-mkconfig", "-o", self.cfg], check=True, capture_output=True, env=self.env())
        self.datei = self.grubd / "01_jarvis_kennwort"

    def env(self):
        return dict(os.environ, PATH=f"{self.bin}:/usr/bin:/usr/sbin:/bin:/sbin", JARVIS_GRUB_D=str(self.grubd),
                    JARVIS_GRUB_CFG=str(self.cfg), JARVIS_GRUB_TEST="1", LC_ALL="C.UTF-8")

    def lauf(self, aktion, eingabe=""):
        p = subprocess.run(["bash", str(SKRIPT), aktion], input=eingabe, capture_output=True, text=True,
                           timeout=60, env=self.env())
        return p.returncode, p.stdout + p.stderr

    def setzen(self, pw=PW, zwei=None):
        return self.lauf("--setzen", f"{pw}\n{pw if zwei is None else zwei}\n")

    def alles(self):
        return "".join(p.read_text(errors="replace") for p in self.d.rglob("*") if p.is_file())


def modus(p):
    return stat.S_IMODE(p.stat().st_mode) if p.exists() else None


def passt(cfg_text, pw):
    """Gehoert der gespeicherte Wert zu diesem Kennwort? Unabhaengig nachgerechnet."""
    m = re.search(r"password_pbkdf2 (\S+) grub\.pbkdf2\.sha512\.(\d+)\.([0-9A-F]+)\.([0-9A-F]+)", cfg_text)
    if not m:
        return None, 0
    salz, wert = bytes.fromhex(m.group(3)), bytes.fromhex(m.group(4))
    return hashlib.pbkdf2_hmac("sha512", pw.encode(), salz, int(m.group(2)), len(wert)) == wert, int(m.group(2))


print("[0] Positivkontrolle")
k = Kasten("basis")
if "menuentry 'Debian" not in k.cfg.read_text() or "superusers" in k.cfg.read_text():
    abbruch("der Sandkasten erzeugt keine brauchbare grub.cfg")
rc, aus = k.lauf("--pruefen")
check("ohne Kennwort meldet --pruefen 'fehlt' mit Exit 1", rc == 1 and "fehlt" in aus, (rc, aus))

print("[1] Einrichten")
linux_vorher = (k.grubd / "10_linux").read_bytes()
rc, aus = k.setzen()
cfg = k.cfg.read_text()
check("--setzen gelingt", rc == 0 and "gesetzt" in aus, aus)
check("grub.cfg ist gueltig", subprocess.run(["grub-script-check", str(k.cfg)], capture_output=True).returncode == 0)
gut, iterationen = passt(cfg, PW)
check("gespeicherter Wert gehoert zum Kennwort", gut is True, gut)
check("und nicht zu einem anderen", passt(cfg, PW2)[0] is False)
check("mindestens 100000 Iterationen", iterationen >= 100000, iterationen)
pos = [cfg.find(t) for t in ('set superusers="grubadmin"', 'menuentry_id_option="--unrestricted --id"', "menuentry 'Debian")]
check("Reihenfolge: Kennwort, Freigabe, erster Eintrag", -1 not in pos and pos == sorted(pos), pos)
check("Variable wird exportiert (Untermenues)", "export menuentry_id_option" in cfg[pos[1]:pos[2]])
check("Quelldatei 0700, grub.cfg 0600", (modus(k.datei), modus(k.cfg)) == (0o700, 0o600), (modus(k.datei), modus(k.cfg)))
check("Kennwort nirgends im Klartext (Dateien, Aufrufe, Ausgabe)", PW not in k.alles() and PW not in aus)
check("keine Zwischendatei bleibt liegen", sorted(p.name for p in k.cfg.parent.iterdir()) == ["grub.cfg"],
      [p.name for p in k.cfg.parent.iterdir()])
check("10_linux (Paketdatei) unveraendert", (k.grubd / "10_linux").read_bytes() == linux_vorher)
rc, aus = k.lauf("--pruefen")
check("--pruefen: ok, Exit 0", rc == 0 and "ok " in aus, (rc, aus))
k.cfg.chmod(0o644)
rc, aus = k.lauf("--pruefen")
check("--pruefen meldet eine fuer andere lesbare grub.cfg", rc == 1 and "lesbar" in aus, (rc, aus))
k.cfg.chmod(0o600)

print("[2] Unbrauchbare Kennwoerter")
for name, a, b in (("zu kurz", "abc123", None), ("verschieden", PW, PW + "a"), ("z (Tastatur)", "abcdefgz01234567", None),
                   ("Y (Tastatur)", "abcdefgY01234567", None), ("Bindestrich (Tastatur)", "abcdefg-01234567", None),
                   ("Umlaut", "abcdefgä01234567", None), ("leer", "", None)):
    q = Kasten("schlecht_" + re.sub(r"\W", "", name))
    vor = q.cfg.read_bytes()
    rc, aus = q.setzen(a, b)
    check(f"{name}: abgewiesen, nichts geaendert", rc == 1 and q.cfg.read_bytes() == vor and not q.datei.exists(), (rc, aus))

print("[3] 10_linux traegt die Freigabe nicht mehr")
ohne = LINUX.replace("${CLASS} \\$menuentry_id_option 'gnulinux-simple-x'", "${CLASS} 'x'")
if ohne == LINUX:
    abbruch("die veraenderte 10_linux gleicht der alten – Abschnitt 3 waere trivial")
q = Kasten("vorlage")
(q.grubd / "10_linux").write_text(ohne)
vor = q.cfg.read_bytes()
rc, aus = q.setzen()
check("--setzen weigert sich", rc == 1 and q.cfg.read_bytes() == vor and not q.datei.exists(), (rc, aus))
(k.grubd / "10_linux").write_text(ohne)
rc, aus = k.lauf("--pruefen")
check("--pruefen warnt schon VOR dem naechsten update-grub", rc == 1 and "10_linux" in aus, (rc, aus))
p = subprocess.run([str(k.datei)], capture_output=True, text=True)
check("eingerichtete Datei gibt kein Kennwort aus und sagt es", p.returncode == 0 and p.stdout == "" and "WARNUNG" in p.stderr,
      (p.returncode, p.stdout[:80], p.stderr[:80]))
subprocess.run([k.bin / "grub-mkconfig", "-o", k.cfg], check=True, capture_output=True, env=k.env())
check("update-grub danach: startet ohne Abfrage (kein superusers)", "superusers" not in k.cfg.read_text())
(k.grubd / "10_linux").unlink()
p = subprocess.run([str(k.datei)], capture_output=True, text=True)
check("10_linux fehlt: ebenfalls kein Kennwort", p.returncode == 0 and p.stdout == "", p.stdout[:80])

print("[4] Fehlschlag laesst alles, wie es war")
for marke, name in (("mkconfig_kaputt", "grub-mkconfig scheitert"), ("frei_weg", "erzeugte grub.cfg ohne Freigabe")):
    q = Kasten("fehl_" + marke)
    vor = q.cfg.read_bytes()
    (q.d / marke).write_text("")
    rc, aus = q.setzen()
    if marke == "frei_weg":
        check("der Grund nennt die fehlende Freigabe (nicht bloss einen Syntaxfehler)", "NICHT frei" in aus, aus)
    check(f"{name}, zum ersten Mal: cfg gleich, keine Quelldatei", rc == 1 and q.cfg.read_bytes() == vor and not q.datei.exists(), (rc, aus))
    (q.d / marke).unlink()
    q.setzen()
    vor, vor_d = q.cfg.read_bytes(), q.datei.read_bytes() if q.datei.exists() else b""
    (q.d / marke).write_text("")
    rc, aus = q.setzen(PW2)
    check(f"{name}, beim Wechsel: altes Kennwort gilt byte-gleich weiter",
          rc == 1 and q.cfg.read_bytes() == vor and q.datei.exists() and q.datei.read_bytes() == vor_d and modus(q.datei) == 0o700, (rc, aus))
    check(f"{name}: keine Zwischendatei", sorted(p.name for p in q.cfg.parent.iterdir()) == ["grub.cfg"],
          [p.name for p in q.cfg.parent.iterdir()])

print("[5] Wechseln und Entfernen")
q = Kasten("wechsel")
q.setzen()
rc, aus = q.setzen(PW2)
check("Wechsel: nur das neue Kennwort gilt", rc == 0 and passt(q.cfg.read_text(), PW2)[0] is True
      and passt(q.cfg.read_text(), PW)[0] is False, aus)
vor, vor_d = q.cfg.read_bytes(), q.datei.read_bytes() if q.datei.exists() else b""
(q.d / "mkconfig_kaputt").write_text("")
rc, aus = q.lauf("--entfernen")
check("Entfernen scheitert: Schutz besteht byte-gleich weiter", rc == 1 and q.cfg.read_bytes() == vor
      and q.datei.exists() and q.datei.read_bytes() == vor_d, (rc, aus))
(q.d / "mkconfig_kaputt").unlink()
rc, aus = q.lauf("--entfernen")
check("Entfernen: kein Kennwort mehr, Datei weg", rc == 0 and "superusers" not in q.cfg.read_text() and not q.datei.exists(), (rc, aus))
check("zweites Entfernen schadet nicht", q.lauf("--entfernen")[0] == 0)

print("[6] Echte 10_linux dieses Rechners")
echt = Path("/etc/grub.d/10_linux")
if echt.is_file():
    q = Kasten("echt")
    (q.grubd / "10_linux").write_text(echt.read_text())
    q.datei.write_text("x")
    _, aus = q.lauf("--pruefen")
    check("Vorlage erkannt", "10_linux hat sich geaendert" not in aus, aus)
else:
    print("  ---  /etc/grub.d/10_linux gibt es hier nicht (nicht geprueft)")

shutil.rmtree(SK, ignore_errors=True)
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
