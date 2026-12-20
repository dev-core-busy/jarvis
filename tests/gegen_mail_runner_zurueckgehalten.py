#!/usr/bin/env python3
"""Gegenprobe: beisst tests/test_mail_runner_zurueckgehalten.py?

Befund 7 (2026-12-20): der Regel-Lauf hakte Mails ab, deren Text die
Sichtbarkeitspruefung zurueckgehalten hatte.

Sabotierte KOPIEN von backend/mail_runner.py, mail_client.py und main.py in einem
Wegwerf-Verzeichnis, uebergeben ueber MAIL_RUNNER_PFAD / MAIL_CLIENT_PFAD / MAIN_PFAD – die
echten Dateien werden nie angefasst. Vorher ein gruener Basislauf; eine
Probe "beisst" nur mit Exit 1 UND mindestens einem FAIL (Exit 2 und Abstuerze
zaehlen nicht). Jede Probe darf mehrere Ersetzungen tragen (eine Zusage, die an
zwei Stellen haengt, wird in einem Zug sabotiert).

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen
"""

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
ROOT = HIER.parent
PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
WAECHTER = [PY, str(HIER / "test_mail_runner_zurueckgehalten.py")]
# Datei -> Umgebungsvariable, ueber die der Waechter die sabotierte Kopie laedt
DATEIEN = {
    "backend/mail_runner.py": "MAIL_RUNNER_PFAD",
    "backend/mail_client.py": "MAIL_CLIENT_PFAD",
    "backend/main.py": "MAIN_PFAD",
    "backend/mail_postfach.py": "MAIL_POSTFACH_PFAD",
}
R, C, M = "backend/mail_runner.py", "backend/mail_client.py", "backend/main.py"
P = "backend/mail_postfach.py"

# (Name, Datei, [(alt, neu), …])
PROBEN = [
    ("Lauf trotz zurueckgehaltenem Text", R, [
        ("        if n.zurueckgehalten:\n", "        if False:\n")]),
    ("Zurueckgehalten zaehlt als Erfolg", R, [
        ("            zurueck, ok, ergebnis = True, False, ZURUECKGEHALTEN_ERGEBNIS\n",
         "            zurueck, ok, ergebnis = True, True, ZURUECKGEHALTEN_ERGEBNIS\n")]),
    ("Ueberlast zaehlt als Fehlversuch (alter Weg)", R, [
        ("        elif zurueck:\n", "        elif False:\n")]),
    ("Deckel greift nie", R, [
        ("    return anzahl >= ZURUECK_MIN_DURCHGAENGE and (t - float(seit)) >= ZURUECK_FRIST_S\n",
         "    return False\n")]),
    ("Deckel nur nach Zahl (Frist ignoriert)", R, [
        ("    return anzahl >= ZURUECK_MIN_DURCHGAENGE and (t - float(seit)) >= ZURUECK_FRIST_S\n",
         "    return anzahl >= ZURUECK_MIN_DURCHGAENGE\n")]),
    ("Deckel nur nach Frist (Mindestzahl ignoriert)", R, [
        ("    return anzahl >= ZURUECK_MIN_DURCHGAENGE and (t - float(seit)) >= ZURUECK_FRIST_S\n",
         "    return (t - float(seit)) >= ZURUECK_FRIST_S\n")]),
    ("Aufgeben hakt nicht ab", R, [
        ("                mail_rules.merke_verarbeitet(regel[\"id\"], n.schluessel, n.zeitstempel)\n"
         "                ergebnis += (\n                    \" Der Text",
         "                ergebnis += (\n                    \" Der Text")]),
    ("Aufgeben loescht den Zaehler nicht", R, [
        ("            if _zurueck_deckel(anzahl, seit):\n"
         "                _zurueck_vergessen(regel[\"id\"], n.schluessel)\n",
         "            if _zurueck_deckel(anzahl, seit):\n")]),
    ("Erfolg loescht den Zaehler nicht", R, [
        ("            mail_rules.vergiss_fehlversuche(regel[\"id\"], n.schluessel)\n"
         "            _zurueck_vergessen(regel[\"id\"], n.schluessel)\n",
         "            mail_rules.vergiss_fehlversuche(regel[\"id\"], n.schluessel)\n")]),
    ("Beginn des Zurueckhaltens wandert mit (Frist laeuft nie ab)", R, [
        ("        anzahl, seit = int(alt[0]), float(alt[1])\n",
         "        anzahl, seit = int(alt[0]), time.time()\n")]),
    ("Pruefung vor dem Nachladen (alte Reihenfolge)", R, [
        ("        await _rumpf_laden(n, konto)\n        if n.zurueckgehalten:\n",
         "        if n.zurueckgehalten:\n")]),
    ("Nachladen uebernimmt zurueckgehalten nicht", R, [
        ('        for feld in ("hinweis", "verborgen", "vollstaendig", "zurueckgehalten",\n',
         '        for feld in ("hinweis", "verborgen", "vollstaendig",\n')]),
    ("Nachladen uebernimmt nur Text und Anhaenge", R, [
        ('        for feld in ("hinweis", "verborgen", "vollstaendig", "zurueckgehalten",\n'
         '                     "roh_html", "roh_text"):\n',
         "        for feld in ():\n")]),
    ("Rumpf wird nie nachgeladen", R, [
        ("    if (n.text or getattr(n, \"vollstaendig\", False) or getattr(n, \"zurueckgehalten\", False)\n",
         "    if (True or getattr(n, \"vollstaendig\", False) or getattr(n, \"zurueckgehalten\", False)\n")]),
    ("Vorschlag laeuft auf zurueckgehaltenem Text", R, [
        ("    _nicht_zurueckgehalten(n)\n\n    # Sichtbarkeit VOR dem Lauf – wie beim Regel-Lauf.",
         "\n    # Sichtbarkeit VOR dem Lauf – wie beim Regel-Lauf.")]),
    ("Auswertung laeuft auf zurueckgehaltenem Text", R, [
        ("    # Wie beim Antwortvorschlag: kein Lauf auf zurueckgehaltenem Text.\n"
         "    _nicht_zurueckgehalten(n)\n", "")]),
    ("Pruefung fuer Vorschlag/Auswertung wirft nie", R, [
        ("    if n.zurueckgehalten:\n        raise TextZurueckgehalten()\n",
         "    if False:\n        raise TextZurueckgehalten()\n")]),
    ("_text_setzen setzt das Merkmal nicht", C, [
        ("    n.zurueckgehalten = bool(e.zurueckgehalten)\n", "    n.zurueckgehalten = False\n")]),
    ("Endpunkt Vorschlag faengt TextZurueckgehalten nicht", M, [
        ("antwort_id=antwort_id)\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n",
         "antwort_id=antwort_id)\n")]),
    ("Endpunkt Auswertung faengt TextZurueckgehalten nicht", M, [
        ("ist_admin=_is_admin_user(user))\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n",
         "ist_admin=_is_admin_user(user))\n")]),
    ("Status 400 statt 503", M, [
        ('        status_code=503, headers={"Retry-After": str(int(mail_sichtbar.ZEIT_S))})\n',
         '        status_code=400, headers={"Retry-After": str(int(mail_sichtbar.ZEIT_S))})\n')]),
    ("ohne Retry-After", M, [
        ('        status_code=503, headers={"Retry-After": str(int(mail_sichtbar.ZEIT_S))})\n',
         '        status_code=503)\n')]),
    # ── Volle Pruefwarteschlange (2026-12-20) ──
    ("Warteschlange voll = gewoehnlicher MailFehler (alter Weg, 400)", R, [
        ('        raise PruefungAusgelastet(getattr(e, "grund", "voll")) from e\n',
         '        raise MailFehler(AUSGELASTET_TEXT, "grenze") from e\n')]),
    ("Grund der Warteschlange geht verloren (immer voll)", R, [
        ('        raise PruefungAusgelastet(getattr(e, "grund", "voll")) from e\n',
         '        raise PruefungAusgelastet("voll") from e\n')]),
    ("immer 503, nie 429", M, [
        ('        status_code=429 if getattr(f, "grund", "voll") == "benutzer" else 503,\n',
         '        status_code=503,\n')]),
    ("Ausgelastet ohne Retry-After", M, [
        ('else 503,\n        headers={"Retry-After": str(int(mail_sichtbar.ZEIT_S))})\n',
         'else 503)\n')]),
    ("Endpunkt Vorschlag faengt PruefungAusgelastet nicht", M, [
        ("antwort_id=antwort_id)\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n"
         "    except mail_runner.PruefungAusgelastet as f:\n"
         "        return _mail_ausgelastet_antwort(f)\n",
         "antwort_id=antwort_id)\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n")]),
    ("Endpunkt Auswertung faengt PruefungAusgelastet nicht", M, [
        ("ist_admin=_is_admin_user(user))\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n"
         "    except mail_runner.PruefungAusgelastet as f:\n"
         "        return _mail_ausgelastet_antwort(f)\n",
         "ist_admin=_is_admin_user(user))\n    except mail_runner.TextZurueckgehalten:\n"
         "        return _mail_zurueckgehalten_antwort()\n")]),
    ("Postfach-Endpunkte: Warteschlange voll = 400", M, [
        ("    if isinstance(e, mail_runner.PruefungAusgelastet):\n"
         "        return _mail_ausgelastet_antwort(e)\n", "")]),
    ("Postfach-Endpunkte: zurueckgehalten = 400", M, [
        ("    if isinstance(e, mail_runner.TextZurueckgehalten):\n"
         "        return _mail_zurueckgehalten_antwort()\n", "")]),
    # ── Auswertung mehrerer Nachrichten ──
    ("Zurueckgehaltene gehen mit ins Modell", P, [
        ("    nachrichten = [n for n in nachrichten if not n.zurueckgehalten]\n", "")]),
    ("alle zurueckgehalten: Modell laeuft trotzdem", P, [
        ("    if not nachrichten:\n        from backend.mail_runner import TextZurueckgehalten",
         "    if False:\n        from backend.mail_runner import TextZurueckgehalten")]),
    ("Zahl der zurueckgehaltenen fehlt im Ergebnis", P, [
        ('"zurueckgehalten": zurueck,', '"zurueckgehalten": 0,')]),
]


def lauf(umgebung: dict) -> tuple:
    """Waechterlauf; Rueckgabe (Exit, FAIL-Zahl oder None, Ausgabe)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **umgebung)
    r = subprocess.run(WAECHTER, cwd=str(ROOT), env=env, capture_output=True, text=True,
                       timeout=300)
    m = re.search(r"(\d+) OK, (\d+) FAIL", r.stdout)
    return r.returncode, (int(m.group(2)) if m else None), r.stdout + r.stderr


def main() -> int:
    code, fails, aus = lauf({})
    if code != 0 or fails != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (Exit {code}, FAIL {fails})")
        print(aus[-2000:])
        return 2
    print("Basislauf gruen.\n")
    texte = {d: (ROOT / d).read_text(encoding="utf-8") for d in DATEIEN}
    stumm = 0
    with tempfile.TemporaryDirectory(prefix="gegen_mail_runner_zurueck_") as tmp:
        for i, (name, datei, ersetzungen) in enumerate(PROBEN, 1):
            neu_text, kaputt = texte[datei], ""
            for alt, neu in ersetzungen:
                n = neu_text.count(alt)
                if n != 1:
                    kaputt = f"Anker {n}x gefunden (erwartet 1): {alt[:60]!r}"
                    break
                neu_text = neu_text.replace(alt, neu)
            if kaputt:
                print(f"  ??     {i:2d} {name} – {kaputt}")
                stumm += 1
                continue
            ziel = Path(tmp) / f"probe{i}_{Path(datei).name}"
            ziel.write_text(neu_text, encoding="utf-8")
            code, fails, aus = lauf({DATEIEN[datei]: str(ziel)})
            if code == 1 and fails:
                print(f"  BEISST {i:2d} {name} ({fails} FAIL)")
            else:
                stumm += 1
                print(f"  STUMM  {i:2d} {name} (Exit {code}, FAIL {fails})")
    print(f"\nErgebnis: {len(PROBEN) - stumm}/{len(PROBEN)} Proben beissen")
    return 1 if stumm else 0


if __name__ == "__main__":
    sys.exit(main())
