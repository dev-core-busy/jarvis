#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_anmelde_drossel.py (Befund R3)?

DER ARBEITSBAUM WIRD NIE ANGEFASST. Jede Probe laeuft in einer frischen KOPIE
von backend/ und tests/ in einem Wegwerf-Verzeichnis; der Waechter leitet seine
Wurzel aus dem eigenen Pfad ab und prueft damit die Kopie. Ein abgebrochener
Lauf hinterlaesst so keine Sabotage, und ein Deploy waehrend des Laufs erwischt
keine Probe.

Eine Probe darf mehrere Ersetzungen tragen (eine Zusage an zwei Stellen wird in
einem Zug sabotiert); jeder Anker muss genau einmal stehen. Biss = Exit 1 mit
Bilanzzeile und mindestens einem FAIL – ein Absturz zaehlt nicht.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = "tests/test_anmelde_drossel.py"

D = "backend/anmelde_drossel.py"
MA = "backend/mail_accounts.py"
MC = "backend/mail_client.py"
VK = "backend/vemas_accounts.py"
VC = "backend/vemas_client.py"
SA = "backend/sap_accounts.py"

PROBEN = [
    ("keine Grenze je Auftraggeber", [
        (D, "        if len(eigen) >= grenze:\n", "        if False:\n")]),
    ("keine Grenze je Zielkonto", [
        (D, "        elif zk and len(zl) >= ZIEL_MAX:\n", "        elif False:\n")]),
    ("Zielgrenze ueber der AD-Sperrgrenze", [
        (D, "ZIEL_MAX = 2 ", "ZIEL_MAX = 3 ")]),
    ("Zielkonto ohne Normalisierung", [
        (D, "    zk = norm(ziel)\n    grenze", "    zk = (ziel or '').strip()\n    grenze")]),
    ("Admin-Grenze fuer alle", [
        (D, "    grenze = MAX_ADMIN if _ist_admin(benutzer, admin) else MAX\n",
         "    grenze = MAX_ADMIN\n")]),
    ("Admin ohne Pruefer (fail-open)", [
        (D, "    if admin_pruefer is None:\n        return False\n",
         "    if admin_pruefer is None:\n        return True\n")]),
    ("Erfolg gibt Zielkonto nicht frei", [
        (D, '        if d["ziel"].pop(zk, None) is None:\n', '        if d["ziel"].get(zk) is None or True:\n')]),
    ("nicht buchbar = trotzdem anmelden", [
        (D, '                raise Gedrosselt(1, "benutzer") from e\n', "                pass\n")]),
    ("abgewiesener Versuch wird mitgebucht", [
        (D, '    spur("anmeldung_gedrosselt", benutzer,',
         "    with _lock:\n        d = _laden(datei)\n"
         "        d['benutzer'].setdefault(wer, []).append(jetzt)\n"
         "        _schreiben(datei, d)\n"
         '    spur("anmeldung_gedrosselt", benutzer,')]),
    ("Zaehler nur im Speicher", [
        # Jeder Prozess beginnt leer (der erste Ladevorgang je Datei ignoriert sie).
        (D, "def _laden(datei: Path) -> dict:\n    try:\n",
         "_GESEHEN = set()\n\n\ndef _laden(datei: Path) -> dict:\n"
         "    if str(datei) not in _GESEHEN:\n        _GESEHEN.add(str(datei))\n"
         "        return {'benutzer': {}, 'ziel': {}}\n    try:\n")]),
    ("keine Spur bei Drosselung", [
        (D, '    spur("anmeldung_gedrosselt", benutzer,', '    (lambda *a, **k: None)("anmeldung_gedrosselt", benutzer,')]),
    ("fremder Name ohne Spur", [
        (D, "    if fremd(benutzer, ziel):\n        spur(", "    if False:\n        spur(")]),
    ("Wache bucht bei jedem Aufruf", [
        (D, "            self._offen = False\n", "            pass\n")]),
    ("Wache bucht auch Bewaehrtes", [
        (D, "        self._offen = bool(buchen)\n", "        self._offen = True\n")]),
    ("Altbestand ohne Fehlerpruefung", [
        (D, "            and not int(k.get(\"anmeldefehler\", 0) or 0)\n", "")]),
    ("Abdruck ohne Geheimnis", [
        (D, '    roh = "|".join([bereich, norm(name)] + [str(t or "") for t in teile])\n',
         '    roh = "|".join([bereich, norm(name)])\n')]),
    ("Mail: gespeicherter Stand nie gebucht (der Befund)", [
        (MA, "    ist_bewaehrt = not abweichend and bewaehrt(gespeichert)\n",
         "    ist_bewaehrt = not abweichend\n")]),
    ("Mail: fremder Name beim Speichern ohne Spur", [
        (MA, '        anmelde_drossel.fremder_name_gespeichert(un, "email", _anmeldename(k))\n',
         "        pass\n")]),
    ("Mail: Speichern macht Unbewaehrtes bewaehrt", [
        (MA, '    k["erfolg_abdruck"] = abdruck_vorher if war_bewaehrt else ""\n',
         '    k["erfolg_abdruck"] = _abdruck(k)\n')]),
    ("Mail: Bewaehrt nach neuem Kennwort (Abdruck ohne Geheimnis)", [
        (MA, '    return anmelde_drossel.abdruck("mail", _anmeldename(k), [k.get("pw_enc") or ""])',
         '    return anmelde_drossel.abdruck("mail", _anmeldename(k), [])')]),
    # Zwei Stellen fuer dieselbe Zusage, bewusst: ``merke_ergebnis`` (Test,
    # Regel-Lauf) und der Rueckruf am Client (jeder Weg ueber ``konto_fuer``).
    ("Mail: Anmeldefehler loescht den Vermerk nicht", [
        (MA, '            k["erfolg_abdruck"] = ""    # Befund R3: nicht mehr bewaehrt\n', "            pass\n"),
        (MA, '            _abdruck_setzen(un, abdruck, "")\n', "            pass\n")]),
    ("Mail: Client meldet Erfolg nicht", [
        (MC, "                self._erfolg_melden()\n                return ergebnis\n",
         "                return ergebnis\n")]),
    ("Mail: bewaehrter Stand bucht trotzdem", [
        (MA, "    if not ist_bewaehrt:\n        try:\n            anmelde_drossel.buchen(",
         "    if True:\n        try:\n            anmelde_drossel.buchen(")]),
    ("Mail: Automatik wartet nach einer Ablehnung nicht", [
        (MA, "    if not trotz_aussetzer and not f and (rest := _pause_rest(k)):\n",
         "    if False and (rest := _pause_rest(k)):\n")]),
    ("Mail: Pause gilt auch fuer ein neues Kennwort", [
        (MA, '    if k["abgelehnt_abdruck"] != _abdruck(k):\n        return 0\n', "")]),
    ("Mail: Ablehnung bewaehrter Daten nicht nachgebucht", [
        (MA, "                anmelde_drossel.fehlschlag_nachbuchen(anmeldename, DATA_DIR)\n",
         "                pass\n")]),
    ("Mail: Pause auch fuer den Test von Hand", [
        (MA, "    if not trotz_aussetzer and not f and (rest", "    if not f and (rest")]),
    ("Mail: Pause ohne Ende", [
        (MA, "    return int(PAUSE_NACH_ABLEHNUNG_S - seit) if 0 <= seit < PAUSE_NACH_ABLEHNUNG_S else 0\n",
         "    return 60\n")]),
    ("VEMAS: Wache fehlt am Client", [
        (VK, "                c.wache = _wache(k, un)", "                pass  # c.wache = _wache(k, un)")]),
    ("VEMAS: Anfrage ohne Wache", [
        (VC, "        url = self._url(_pfad_sauber(pfad))\n        self._wache_vor()\n",
         "        url = self._url(_pfad_sauber(pfad))\n")]),
    ("VEMAS: Erfolg nicht gemeldet", [
        (VC, "        self._wache_ergebnis(None)\n        if not (r.text", "        if not (r.text")]),
    ("SAP: Wache fehlt am Client", [
        (SA, "                        c.wache_setzen(_wache(k, un))   # Befund R3\n", "")]),
]


def kopie_anlegen(ziel: Path) -> None:
    for rel in ("backend", "tests"):
        shutil.copytree(ROOT / rel, ziel / rel,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "vendor", "node_modules"))


def lauf(wurzel: Path) -> tuple:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, str(wurzel / WAECHTER)], capture_output=True, text=True,
                       timeout=600, env=env, cwd=str(wurzel))
    m = re.search(r"ERGEBNIS: (\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None), r.stdout + r.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gegen_anmelde_drossel_") as tmp:
        basis = Path(tmp) / "basis"
        kopie_anlegen(basis)
        rc, fails, aus = lauf(basis)
        if rc != 0 or fails != 0:
            print("ABBRUCH: Basislauf nicht gruen (Exit %s, FAIL %s)\n%s" % (rc, fails, aus[-2000:]))
            return 2
        print("Basislauf gruen.\n")
        stumm = 0
        for i, (name, ersetzungen) in enumerate(PROBEN, 1):
            wurzel = Path(tmp) / "probe"
            if wurzel.exists():
                shutil.rmtree(wurzel)
            shutil.copytree(basis, wurzel)
            kaputt = ""
            for rel, alt, neu in ersetzungen:
                p = wurzel / rel
                text = p.read_text(encoding="utf-8")
                if text.count(alt) != 1:
                    kaputt = "Anker %dx in %s: %r" % (text.count(alt), rel, alt[:60])
                    break
                p.write_text(text.replace(alt, neu), encoding="utf-8")
            if kaputt:
                stumm += 1
                print("  ??     %2d %s – %s" % (i, name, kaputt))
                continue
            rc, fails, _ = lauf(wurzel)
            if rc == 1 and fails:
                print("  BEISST %2d %s (%d FAIL)" % (i, name, fails))
            else:
                stumm += 1
                print("  STUMM  %2d %s (Exit %s, FAIL %s)" % (i, name, rc, fails))
    print("\nErgebnis: %d/%d Proben beissen" % (len(PROBEN) - stumm, len(PROBEN)))
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
