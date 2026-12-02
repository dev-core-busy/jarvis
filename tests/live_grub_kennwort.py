#!/usr/bin/env python3
"""Boot-Probe: startet GRUB mit dem Kennwortschutz WIRKLICH wie zugesagt? (D6)

Bootet eine Wegwerf-VM (QEMU, 128 MB, keine Platte) und drueckt Tasten ueber die
serielle Konsole. Der Schutz stammt aus dem ECHTEN deploy/security/grub_kennwort.sh.

  python3 tests/live_grub_kennwort.py                eigene kleine grub.cfg
  python3 tests/live_grub_kennwort.py <cfg> <datei>  die grub.cfg eines Servers; in
        ihr werden nur die Kernelzeilen durch eine Ausgabe ersetzt. <datei> enthaelt
        das Probe-Kennwort (nie das echte).

Gemessen: der Start (auch der eines aelteren Kernels) laeuft unbeaufsichtigt durch;
"e" und "c" verlangen die Anmeldung, ein falsches Kennwort wird abgewiesen, das
richtige oeffnet den Editor. Zwei Kontrollen zeigen, dass die Probe den Unterschied
sieht: ohne Schutz oeffnet "e" sofort, und ohne --unrestricted bleibt der Start stehen.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen (QEMU/GRUB-Werkzeuge fehlen).
"""
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = REPO / "deploy" / "security" / "grub_kennwort.sh"
I386 = Path("/usr/lib/grub/i386-pc")
MENU = r"Advanced options|Erweiterte Optionen"
WARTE_S = 14
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
    else:
        FAIL += 1
    print(f"  {'OK  ' if bed else 'FAIL'} {name}" + ("" if bed else f" – {detail}"))


for w in ("qemu-system-x86_64", "grub-mkrescue", "xorriso", "grub-script-check", "grub-mkpasswd-pbkdf2"):
    if not shutil.which(w):
        print(f"ABBRUCH: {w} fehlt")
        sys.exit(2)
if not I386.is_dir():
    print(f"ABBRUCH: {I386} fehlt (BIOS-GRUB)")
    sys.exit(2)

D = Path(tempfile.mkdtemp(prefix="jv_grub_vm_"))
KOPF = '''if [ x"${feature_menuentry_id}" = xy ]; then
  menuentry_id_option="--id"
else
  menuentry_id_option=""
fi
export menuentry_id_option
'''
EINTRAEGE = '''menuentry 'Debian GNU/Linux' --class debian --class os $menuentry_id_option 'gnulinux-simple-x' {
	linux	/boot/vmlinuz-neu
	initrd	/boot/initrd-neu
}
submenu 'Advanced options for Debian' $menuentry_id_option 'gnulinux-advanced-x' {
	menuentry 'Debian, with Linux alt' --class debian --class os $menuentry_id_option 'gnulinux-alt-advanced-x' {
		linux	/boot/vmlinuz-alt
	}
}
'''
LINUX_VORLAGE = '''#!/bin/sh
echo "menuentry 'x' \\$menuentry_id_option 'x' {"
echo "submenu 'x' \\$menuentry_id_option 'x' {"
'''


def schutz_text(pw):
    """Die Ausgabe der Datei, die grub_kennwort.sh --setzen anlegt."""
    g = D / "grub.d"
    g.mkdir(exist_ok=True)
    (D / "bin").mkdir(exist_ok=True)
    (g / "10_linux").write_text(LINUX_VORLAGE)
    mk = D / "bin" / "grub-mkconfig"
    mk.write_text(f'#!/bin/sh\n{{ "{g}/01_jarvis_kennwort"; cat "{D}/eintraege"; }} > "$2"\n')
    mk.chmod(0o755)
    (D / "eintraege").write_text(EINTRAEGE)
    (D / "grub.cfg").write_text("")
    env = dict(os.environ, PATH=f"{D}/bin:/usr/bin:/usr/sbin:/bin", JARVIS_GRUB_D=str(g),
               JARVIS_GRUB_CFG=str(D / "grub.cfg"), JARVIS_GRUB_TEST="1")
    p = subprocess.run(["bash", str(SKRIPT), "--setzen"], input=f"{pw}\n{pw}\n", capture_output=True, text=True, env=env)
    if p.returncode != 0:
        print(f"ABBRUCH: grub_kennwort.sh --setzen scheitert: {p.stderr[-300:]}")
        sys.exit(2)
    return subprocess.run([str(g / "01_jarvis_kennwort")], capture_output=True, text=True, check=True).stdout


def entschaerfen(cfg):
    """Kernelzeilen durch eine Ausgabe ersetzen, alles auf die serielle Konsole.
    Ohne Sprache: ein Server mit lang=de_DE fragt "Benutzername eingeben" – die
    Probe suchte den englischen Text und hielt die Abfrage fuer ausgeblieben."""
    cfg = re.sub(r"(?m)^\s*linux\s+(\S+).*$", lambda m: f"echo GEBOOTET:{m.group(1)}:\nsleep 30", cfg)
    cfg = re.sub(r"(?m)^\s*(initrd|load_video|gfxmode|insmod|search|echo\s+'|set root=|set lang=|terminal_output|background_image|play)\b.*$", "true", cfg)
    return cfg + "\nserial --unit=0 --speed=115200\nterminal_input serial\nterminal_output serial\n"


def boot(cfg, timeout, schritte=(), default=None):
    iso = D / "iso"
    shutil.rmtree(iso, ignore_errors=True)
    (iso / "boot" / "grub").mkdir(parents=True)
    text = entschaerfen(cfg) + f"set timeout_style=menu\nset timeout={timeout}\n" + (f'set default="{default}"\n' if default else "set default=0\n")
    ziel = iso / "boot" / "grub" / "grub.cfg"
    ziel.write_text(text)
    c = subprocess.run(["grub-script-check", str(ziel)], capture_output=True, text=True)
    if c.returncode:
        print(f"ABBRUCH: grub.cfg der Probe ungueltig: {c.stderr[:300]}")
        sys.exit(2)
    subprocess.run(["grub-mkrescue", "-d", str(I386), "-o", str(D / "t.iso"), str(iso)], capture_output=True, check=True)
    m, s = pty.openpty()
    kvm = ["-enable-kvm"] if os.access("/dev/kvm", os.W_OK) else []
    p = subprocess.Popen(["qemu-system-x86_64", *kvm, "-m", "128", "-display", "none", "-no-reboot", "-nic", "none",
                          "-cdrom", str(D / "t.iso"), "-serial", "stdio"], stdin=s, stdout=s, stderr=subprocess.DEVNULL)
    os.close(s)
    aus, i, marke, ende = "", 0, 0, time.time() + WARTE_S + 4 * len(schritte)
    klar = ""
    try:
        while time.time() < ende:
            if select.select([m], [], [], 0.2)[0]:
                try:
                    aus += os.read(m, 65536).decode("utf-8", "replace")
                except OSError:
                    break
            klar = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]", "", aus)
            if i < len(schritte) and re.search(schritte[i][0], klar[marke:]):
                time.sleep(0.4)
                marke = len(klar)
                os.write(m, schritte[i][1].encode())
                i += 1
            if i == len(schritte) and re.search(r"GEBOOTET:\S+?:|setparams", klar[marke:]):
                break
    finally:
        p.kill()
        p.wait()
        os.close(m)
    g = re.search(r"GEBOOTET:(\S+?):", klar)
    return {"gebootet": g.group(1) if g else None, "fragt": "Enter username" in klar, "editor": "setparams" in klar,
            "konsole": "grub>" in klar, "schritte": i == len(schritte)}


def main():
    if len(sys.argv) == 3:
        cfg, pw = Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text().strip()
        print(f"grub.cfg von {sys.argv[1]}")
    else:
        pw = "abcdef0123456789"
        cfg = KOPF + schutz_text(pw) + EINTRAEGE
    ohne = re.sub(r'(?m)^\s*(set superusers=|export superusers|password_pbkdf2 ).*$', "true", cfg)
    gesperrt = cfg.replace("--unrestricted --id", "--id").replace('"--unrestricted"', '""')
    if ohne == cfg or gesperrt == cfg:
        print("ABBRUCH: die grub.cfg traegt keinen Schutz")
        return 2
    print("Kontrollen")
    r = boot(ohne, 20, [(MENU, "e")])
    check("ohne Kennwort oeffnet 'e' den Editor sofort", r["editor"] and not r["fragt"], r)
    r = boot(gesperrt, 2)
    check("ohne --unrestricted bleibt der Start an der Abfrage stehen", r["gebootet"] is None and r["fragt"], r)
    if FAIL:
        print("ABBRUCH: die Probe sieht den Unterschied nicht")
        return 2
    print("Mit Schutz")
    r = boot(cfg, 2)
    erster = r["gebootet"]
    check("Standardstart laeuft unbeaufsichtigt durch", erster is not None and not r["fragt"], r)
    ids = re.findall(r"(?m)^\s*menuentry .*\$menuentry_id_option '(gnulinux-[^']*-advanced-[^']*)'", cfg)
    ober = re.search(r"(?m)^submenu .*\$menuentry_id_option '([^']+)'", cfg)
    if ids and ober:
        r = boot(cfg, 2, default=f"{ober.group(1)}>{ids[-1]}")
        check("aelterer Kernel (wie grub-reboot) ebenfalls", r["gebootet"] is not None and not r["fragt"], r)
    else:
        check("Untermenue fuer aeltere Kernel gefunden", False, (ids, ober))
    r = boot(cfg, 20, [(MENU, "e")])
    check("'e' verlangt die Anmeldung", r["fragt"] and not r["editor"] and r["schritte"], r)
    r = boot(cfg, 20, [(MENU, "c")])
    check("'c' verlangt die Anmeldung", r["fragt"] and not r["konsole"] and r["schritte"], r)
    r = boot(cfg, 20, [(MENU, "e"), ("Enter username", "grubadmin\r"), ("Enter password", "falsch123\r")])
    check("falsches Kennwort: kein Editor", r["schritte"] and not r["editor"], r)
    r = boot(cfg, 20, [(MENU, "e"), ("Enter username", "grubadmin\r"), ("Enter password", pw + "\r")])
    check("richtiges Kennwort oeffnet den Editor", r["schritte"] and r["editor"], r)
    print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(D, ignore_errors=True)
    sys.exit(code)
