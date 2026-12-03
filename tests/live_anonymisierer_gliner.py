#!/usr/bin/env python3
"""Live-Probe: laeuft die GLiNER-Stufe des Anonymisierers auf DIESEM Server?

ANLASS (ECHT 2026-12-03): GLiNER war eingeschaltet und fiel bei jedem Aufruf aus
("`tiktoken` is required to read a `tiktoken` file"). Ursache: sentencepiece
0.2.3 bringt ein ``sentencepiece_model_pb2`` mit, das protobuf >= 7.36.1
verlangt; auf den Servern laeuft protobuf 6.x. transformers konnte den
Tokenizer von mdeberta deshalb nicht lesen und fiel auf tiktoken zurueck.
Regel dazu: ``tests/test_skill_lock.py`` Abschnitt 6.

Laeuft AUF dem Server als Dienstbenutzer (dessen Modell-Cache wird benutzt),
startet den ECHTEN Hilfsprozess wie ``anonymisieren._Helfer._starten`` und
schickt ihm einen GLiNER-Auftrag – unabhaengig vom Schalter in den
Einstellungen, es wird nichts gespeichert:

    runuser -u jarvis -- /opt/jarvis/venv/bin/python tests/live_anonymisierer_gliner.py
    runuser -u jarvis -- /opt/jarvis/venv/bin/python -I /var/tmp/<kopie>.py --wurzel /opt/jarvis

  [1] sentencepiece_model_pb2 laesst sich mit dem installierten protobuf laden
      (die Ursache selbst, ohne Modell).
  [2] Positivkontrolle: der Hilfsprozess meldet sich bereit.
  [3] GLiNER antwortet ohne Fehler und findet einen Namen ohne Anrede.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# ``--wurzel /opt/jarvis``: fuer Server ohne tests/ (die Probe liegt dann in /var/tmp).
ROOT = (Path(sys.argv[sys.argv.index("--wurzel") + 1]) if "--wurzel" in sys.argv[:-1]
        else Path(__file__).resolve().parent.parent)
HELFER = ROOT / "backend" / "anonym_helfer.py"
MODELL = ROOT / "backend" / "modelle" / "face_detection_yunet_2023mar.onnx"
NAME = "Erika Mustermann"          # Platzhaltername, keine reale Person
TEXT = f"Bitte rufen Sie {NAME} wegen der Rechnung zurueck."
OK = FAIL = 0


def check(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}  {detail}")


def abbruch(grund):
    print(f"ABBRUCH (konnte nicht laufen): {grund}")
    sys.exit(2)


def main() -> int:
    if not HELFER.is_file():
        abbruch(f"{HELFER} fehlt")
    print("[1] sentencepiece passt zu protobuf")
    r = subprocess.run([sys.executable, "-I", "-c",
                        "import google.protobuf as p, sentencepiece as s\n"
                        "from sentencepiece import sentencepiece_model_pb2\n"
                        "print(s.__version__, p.__version__)"],
                       capture_output=True, text=True, timeout=120)
    check(r.returncode == 0, "sentencepiece_model_pb2 laedt (sentencepiece, protobuf: "
          f"{r.stdout.strip() or '-'})", r.stderr.strip()[-300:])

    print("[2] Hilfsprozess")
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp"),
           "LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1", "PYTHONUNBUFFERED": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.Popen([sys.executable, "-I", str(HELFER), str(MODELL)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            # stderr NICHT als Pipe: transformers schreibt dort viel, eine
                            # volle Pipe haelt den Hilfsprozess an (Fehler stehen in der Antwort).
                            stderr=subprocess.DEVNULL, text=True, env=env)
    try:
        kopf = json.loads(proc.stdout.readline() or "{}")
        if not kopf.get("bereit"):
            abbruch(f"Hilfsprozess meldet sich nicht bereit: {kopf}")
        check(True, "Hilfsprozess bereit (Positivkontrolle)")
        print("[3] GLiNER")
        proc.stdin.write(json.dumps({"op": "gliner", "texte": [TEXT], "labels": ["person", "name"],
                                     "schwelle": 0.5, "modell": ""}) + "\n")
        proc.stdin.flush()
        antw = json.loads(proc.stdout.readline() or "{}")
        check(antw.get("ok") is True, "GLiNER antwortet ohne Fehler", antw.get("fehler"))
        funde = [TEXT[int(t["start"]):int(t["end"])] for t in
                 ((antw.get("treffer") or [[]])[0] if antw.get("ok") else [])]
        check(any(NAME in f or f in NAME and len(f) > 3 for f in funde),
              f"GLiNER findet den Namen ohne Anrede ({funde})", antw)
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=30)
        except Exception:  # noqa: BLE001
            proc.kill()
    print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
