#!/usr/bin/env python3
"""Waechter: deploy/security/verdeckt.sh (Haertungsliste, Punkt 84).

Zusage: ein Geheimnis kommt beim Befehl an, steht aber in KEINER Befehlszeile und
in KEINER Umgebung – gemessen an /proc waehrend der Befehl laeuft, nicht am Text des
Skripts. systemd-ask-password ist eine Attrappe (braucht sonst ein Terminal).

Aufruf: python3 tests/test_verdeckt.py   (Exit 2 = konnte nicht laufen)
"""
import os
import pathlib
import stat
import subprocess
import sys
import tempfile

SKRIPT = pathlib.Path(os.environ.get(
    "VERDECKT_SKRIPT", pathlib.Path(__file__).resolve().parents[1] / "deploy/security/verdeckt.sh"))
WERT = "probe Wert-%s $HOME 'x' \\n"
ok = fehl = 0


def pruefe(name, bedingung, zeige=""):
    global ok, fehl
    if bedingung:
        ok += 1
        print("  OK  ", name)
    else:
        fehl += 1
        print("  FAIL", name, str(zeige)[:300])


# Sammelt Befehlszeilen und Umgebungen der eigenen Prozesskette (Kind bis Skript)
SPION = r'''
import os, sys
ein = sys.stdin.read() if sys.argv[1] == "stdin" else open(sys.argv[1]).read()
ganz = b""
pid = os.getpid()
stufen = 0
while pid > 1 and stufen < 3:
    for teil in ("cmdline", "environ"):
        ganz += open(f"/proc/{pid}/{teil}", "rb").read()
    pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    stufen += 1
aus = {"ein": ein, "sichtbar": os.fsencode(os.environ["PROBE_ERWARTET_DATEI"]) and
       open(os.environ["PROBE_ERWARTET_DATEI"], "rb").read() in ganz,
       "kette": b"verdeckt" in ganz, "pfad": sys.argv[1]}
if sys.argv[1] != "stdin":
    aus["rechte"] = oct(os.stat(sys.argv[1]).st_mode & 0o777)
    aus["ordner"] = oct(os.stat(os.path.dirname(sys.argv[1])).st_mode & 0o777)
import json
print(json.dumps(aus))
sys.exit(int(os.environ.get("PROBE_RC", "0")))
'''


def main():
    import json
    if not SKRIPT.is_file() or not pathlib.Path("/proc/self/cmdline").exists():
        print("konnte nicht laufen: Skript oder /proc fehlt")
        return 2
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        (t / "bin").mkdir()
        (t / "run").mkdir()
        (t / "wert").write_text(WERT)
        (t / "spion.py").write_text(SPION)
        att = t / "bin/systemd-ask-password"

        def attrappe(inhalt):
            att.write_text("#!/bin/sh\n" + inhalt)
            att.chmod(0o755)

        gut = f'printf "%s" "$1" > "{t}/frage"\ncat "{t}/wert"\n'
        attrappe(gut)
        env = {**os.environ, "PATH": f"{t}/bin:{os.environ['PATH']}",
               "JARVIS_VERDECKT_ABLAGE": str(t / "run"), "PROBE_ERWARTET_DATEI": str(t / "wert")}

        def lauf(*a, bash=(), **e):
            return subprocess.run(["bash", *bash, str(SKRIPT), *a], env={**env, **e},
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)

        spion = [sys.executable, "-I", str(t / "spion.py")]
        r = lauf("Token fuer Probe", "--", *spion, "stdin")
        try:
            d = json.loads(r.stdout)
        except ValueError:
            print("konnte nicht laufen: Spion ohne Antwort", r.returncode, r.stderr[-300:])
            return 2
        # Positivkontrolle: der Spion findet einen Wert, der in der Befehlszeile steht
        k = subprocess.run([*spion, "stdin", WERT], env=env, input="", capture_output=True, text=True)
        if not json.loads(k.stdout)["sichtbar"] or not d["kette"]:
            print("konnte nicht laufen: der Spion sieht Befehlszeilen nicht")
            return 2

        print("[1] Standardeingabe")
        pruefe("der Befehl bekommt genau den Wert", d["ein"] == WERT + "\n", repr(d["ein"]))
        pruefe("in keiner Befehlszeile und keiner Umgebung", d["sichtbar"] is False)
        pruefe("die Frage kommt an", (t / "frage").read_text() == "Token fuer Probe")
        pruefe("Exit-Code des Befehls", lauf("F", "--", *spion, "stdin", PROBE_RC="7").returncode == 7)
        pruefe("Befehl ohne Lesen: Exit-Code bleibt 0", lauf("F", "--", "true").returncode == 0)

        print("[2] Datei")
        r = lauf("--datei", "F", "--", *spion, "{}")
        d = json.loads(r.stdout or "{}")
        pruefe("Inhalt genau der Wert", d.get("ein") == WERT, r.stderr)
        pruefe("in keiner Befehlszeile und keiner Umgebung", d.get("sichtbar") is False)
        pruefe("Datei 0600, Ordner 0700", (d.get("rechte"), d.get("ordner")) == ("0o600", "0o700"), d)
        pruefe("liegt in der Ablage", str(d.get("pfad", "")).startswith(str(t / "run") + "/"), d)
        pruefe("danach geloescht", list((t / "run").iterdir()) == [])
        r = lauf("--datei", "F", "--", *spion, "{}", PROBE_RC="9")
        pruefe("bei Fehler ebenso, Exit-Code bleibt", r.returncode == 9 and list((t / "run").iterdir()) == [], r.returncode)
        pruefe("ohne {} abgewiesen", lauf("--datei", "F", "--", "true").returncode == 2)

        print("[3] Ausgabe und Aufruf")
        r = lauf("F", "--", "true", bash=("-x",))
        pruefe("bash -x zeigt den Wert nicht", "probe Wert" not in r.stderr + r.stdout, r.stderr)
        r = lauf("--datei", "F", "--", "test", "-s", "{}", bash=("-x",))
        pruefe("bash -x zeigt ihn auch mit --datei nicht", "probe Wert" not in r.stderr + r.stdout, r.stderr)
        for a in ((), ("F",), ("F", "true"), ("F", "true", "x", "y"), ("F", "--"), ("", "--", "true")):
            pruefe(f"falscher Aufruf {a!r} = 2", lauf(*a).returncode == 2)
        spur = t / "gelaufen"
        attrappe("exit 1\n")
        pruefe("Abbruch der Eingabe = 3, Befehl laeuft nicht",
               lauf("F", "--", "touch", str(spur)).returncode == 3 and not spur.exists())
        attrappe("printf ''\n")
        pruefe("leere Eingabe = 3, Befehl laeuft nicht",
               lauf("F", "--", "touch", str(spur)).returncode == 3 and not spur.exists())
        pruefe("Skript selbst nicht fuer andere schreibbar", not SKRIPT.stat().st_mode & stat.S_IWOTH)
    print(f"\nErgebnis: {ok} OK, {fehl} FAIL")
    return 1 if fehl else 0


if __name__ == "__main__":
    sys.exit(main())
