#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_dlp_r2.py (Befund R2, DLP haelt den Dienst an)?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
(backend/anonym_regeln.py, dlp.py, main.py, mail_accounts.py, der Waechter) in
einem Wegwerf-Verzeichnis; der Waechter leitet seine Wurzel aus dem eigenen Pfad ab.

Je Probe GENAU EINE Ersetzung (Anker genau einmal, sonst "???"). Erwartet wird
Exit 1 mit Bilanzzeile – ein Absturz zaehlt nicht als Biss.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
REGELN = "backend/anonym_regeln.py"
DLP = "backend/dlp.py"
MAIN = "backend/main.py"
MAIL = "backend/mail_accounts.py"

# (Name, Datei, alt, neu)
PROBEN = [
    ("Suche wieder am Stueck (keine Fenster)", REGELN,
     "    if n <= STUECK + UEBERLAPP:\n", "    if True:\n"),
    ("Programmname liest wieder bis 300 Zeichen voraus", REGELN,
     '|winexe|net))\\b")', '|winexe|net))\\b(?=[^\\n|;&]{0,300}?(?<!\\S)-)")'),
    ("Treffer am Fensterende nicht neu gelesen", REGELN,
     "            if ende < n and m.end() + _RAND >= ende:\n", "            if False:\n"),
    ("Neulesen ungedeckelt", REGELN,
     "                voll = muster.match(text, m.start(), min(n, m.start() + NEU_LESEN_MAX))\n",
     "                voll = muster.match(text, m.start())\n"),
    ("ueberlappende Geheimnisse nicht vereint", REGELN,
     "        if vereint and t.start < vereint[-1].ende:\n", "        if False:\n"),
    ("Trenner zwischen Programm und Schalter ignoriert", REGELN,
     "            if _SCHALTER_TRENNER.search(text, e_liste[k], a):\n", "            if False:\n"),
    ("Abstand Programm-Schalter ungedeckelt", REGELN,
     "            if k < 0 or a - e_liste[k] > s.weite:\n", "            if k < 0:\n"),
    ("Schalter ohne Leerraum davor", REGELN,
     '_SCHALTER_MYSQL_OPT = re.compile(r"(?i)-(?<!\\S-)p"', '_SCHALTER_MYSQL_OPT = re.compile(r"(?i)-p"'),
    ("eigener Wert ungedeckelt", DLP,
     "len(w) > (WERT_MAX if e else SERVER_WERT_MAX)", "len(w) > SERVER_WERT_MAX"),
    ("Server-Wert wie eigener gedeckelt", DLP,
     "len(w) > (WERT_MAX if e else SERVER_WERT_MAX)", "len(w) > WERT_MAX"),
    ("Suchfenster hinterlegter Werte ohne Ueberlapp", DLP,
     "        ende = min(grenze + laengste + 1, n_text)\n", "        ende = grenze\n"),
    ("base64 nur im ersten Stueck geprueft", DLP,
     "    for i in range(ab, n, _DATEN_STUECK):\n", "    for i in range(ab, min(n, ab + 1), _DATEN_STUECK):\n"),
    ("Mailkennwort ungedeckelt", MAIL,
     "        if len(pw.strip()) > KENNWORT_MAX:\n", "        if False:\n"),
    ("WebSocket schwaerzt grosse Nachrichten in der Schleife", MAIN,
     "        if _dlp.umfang(data) > _dlp.ANTWORT_MAX:\n", "        if False:\n"),
    ("WebSocket ohne Sperre (Reihenfolge)", MAIN,
     '    async def send_json(data, mode: str = "text"):\n        async with sperre:\n',
     '    async def send_json(data, mode: str = "text"):\n        if True:\n'),
    ("Rumpf: Ankuendigung nicht geprueft", MAIN,
     "    if angekuendigt > grenze:\n", "    if False:\n"),
    ("Rumpf: gelesene Menge nicht gezaehlt", MAIN,
     "        if n > grenze:\n            raise HTTPException(413", "        if False:\n            raise HTTPException(413"),
    ("Verlauf anhaengen ohne Rumpfgrenze", MAIN,
     '    body = await _json_objekt(request, VERLAUF_RUMPF_MAX)\n    msg = body.get("message")',
     '    body = await _json_objekt(request)\n    msg = body.get("message")'),
]

KOPIEREN = ["backend/__init__.py", REGELN, DLP, MAIN, MAIL, "tests/test_dlp_r2.py"]


def kopie_anlegen(ziel: Path) -> None:
    for rel in KOPIEREN:
        q, z = ROOT / rel, ziel / rel
        z.parent.mkdir(parents=True, exist_ok=True)
        if q.exists():
            shutil.copy2(q, z)
        else:
            z.write_text("", encoding="utf-8")


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / "tests" / "test_dlp_r2.py")], capture_output=True,
                       text=True, env=env, cwd=str(wurzel))
    return r.returncode, "Ergebnis:" in r.stdout, r.stdout.count("  FAIL "), r.stdout


def main() -> int:
    fehlt = sorted({p[1] for p in PROBEN if not (ROOT / p[1]).is_file()} - set())
    nicht_kopiert = sorted({p[1] for p in PROBEN} - set(KOPIEREN))
    if fehlt or nicht_kopiert:
        print("ABBRUCH: Dateien der Proben fehlen %s / nicht in KOPIEREN %s" % (fehlt, nicht_kopiert))
        return 2
    with tempfile.TemporaryDirectory(prefix="gegen_dlp_r2_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        rc, bilanz, fails, aus = lauf(basis)
        if rc != 0 or not bilanz:
            print("ABBRUCH: Basislauf nicht gruen (rc=%s, Bilanz=%s, FAIL=%d)\n%s" % (rc, bilanz, fails, aus[-2000:]))
            return 2
        print("Basislauf gruen", flush=True)

        def probe(i: int, name: str, datei: str, alt: str, neu: str) -> str:
            w = Path(tmp) / ("p%02d" % i)
            kopie_anlegen(w)
            ziel = w / datei
            text = ziel.read_text(encoding="utf-8")
            if text.count(alt) != 1:
                return "  ??? %-55s Anker %dx" % (name, text.count(alt))
            ziel.write_text(text.replace(alt, neu), encoding="utf-8")
            rc, bilanz, fails, aus = lauf(w)
            shutil.rmtree(w, ignore_errors=True)
            ok = rc == 1 and bilanz and fails > 0
            erste = next((z.strip() for z in aus.splitlines() if z.startswith("  FAIL ")), "")
            return "  %s %-55s rc=%s FAIL=%d%s  %s" % ("BISS " if ok else "ZAHN?", name, rc, fails,
                                                       "" if bilanz else " (ohne Bilanz)", erste[:90])

        # Wenige gleichzeitig: [A]/[E] messen Verhaeltnisse (lastfest), aber jede
        # Probe belegt einen Kern ueber Sekunden
        parallel = max(1, int(os.environ.get("GEGEN_DLP_R2_PARALLEL", "3") or 1))
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            zukunft = [pool.submit(probe, i, *p) for i, p in enumerate(PROBEN, 1)]
            gebissen = 0
            for z in zukunft:
                zeile = z.result()
                gebissen += zeile.startswith("  BISS")
                print(zeile, flush=True)
        print("ERGEBNIS: %d/%d Proben beissen" % (gebissen, len(PROBEN)))
        return 0 if gebissen == len(PROBEN) else 1


if __name__ == "__main__":
    sys.exit(main())
