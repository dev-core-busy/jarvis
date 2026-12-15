#!/usr/bin/env python3
"""Gegenproben zu F-25 (ECHT 2026-12-09): Mailinhalt wird im selben Chat keine Auskunft.

Je Probe wird GENAU EINE Stelle sabotiert; gezaehlt wird am Exit-Code UND an der
Bilanz von ``test_mail_verlauf_f25.py``. Exit 2 ist "konnte nicht laufen", kein Biss.
Gearbeitet wird auf einer KOPIE des Baums – im Arbeitsbaum wird nichts angefasst.

    venv/bin/python tests/gegen_mail_verlauf_f25.py [Teil eines Probennamens …]
"""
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

W = Path(__file__).resolve().parent.parent
WI, A, V, SK = "backend/wirkung.py", "backend/agent.py", "backend/mail_verdacht.py", "skills/email/main.py"
T = "test_mail_verlauf_f25.py"

PROBEN = [
    # A: Verlauf
    ("Ersetzen tut nichts", T, WI, "            antwort.response = {\"result\": _platzhalter(text, erlaubt)}\n            ersetzt += 1\n",
     "            ersetzt += 1\n"),
    ("nur email_lesen, keine Liste/Rolle", T, WI,
     "            if not (getattr(antwort, \"name\", \"\") in MAIL_LESEND or VERLAUF_MARKE in text):",
     "            if getattr(antwort, \"name\", \"\") != \"email_lesen\":"),
    ("Platzhalter ohne Verlaufsmarke", T, WI, "    zeilen = [VERLAUF_MARKE, ROHTEXT_ENTFERNT,", "    zeilen = [ROHTEXT_ENTFERNT,"),
    ("Kennungen gehen verloren", T, WI, "    if kennungen:\n", "    if False:\n"),
    # Befund Q14: nur Kennungen, die ein Mail-Werkzeug im Lauf selbst ausgegeben hat
    ("Q14: jede Zeilenform wird Kennung", T, WI, "                 if k in erlaubt][:_KENNUNGEN_MAX]", "                 if True][:_KENNUNGEN_MAX]"),
    ("Q14: Register des Laufs wird nicht gelesen", T, WI,
     "        erlaubt = frozenset(cur.get(\"kennungen\") or ()) if isinstance(cur, dict) else frozenset()",
     "        erlaubt = frozenset()"),
    ("Q14: merken tut nichts", T, WI, "        cur.setdefault(\"kennungen\", set()).update(str(k) for k in (kennungen or ()) if k)", "        pass"),
    ("Q14: email_liste meldet nichts", T, SK, "        wirkung.kennungen_merken(ausgegeben)\n", "        wirkung.kennungen_merken([])\n"),
    ("Q14: zusammenfassen meldet nichts", T, SK, "        wirkung.kennungen_merken([m.id for m in mails])", "        wirkung.kennungen_merken([])"),
    ("trifft jedes Werkzeug", T, WI,
     "            if not (getattr(antwort, \"name\", \"\") in MAIL_LESEND or VERLAUF_MARKE in text):\n                continue\n", ""),
    ("beim Laden nicht ersetzt", T, A, "            _mailinhalt_aus_verlauf(chat_history)\n            # Werkzeugergebnisse FRUEHERER Runden", "            # Werkzeugergebnisse FRUEHERER Runden"),
    ("Erfolg: vor dem Speichern nicht ersetzt", T, A,
     "                _mailinhalt_aus_verlauf(chat_history)\n                self._user_histories[_history_key] = chat_history\n",
     "                self._user_histories[_history_key] = chat_history\n"),
    ("Fehler: vor dem Speichern nicht ersetzt", T, A, "                _mailinhalt_aus_verlauf(chat_history)   # F-25, wie im Erfolgsfall\n", ""),
    ("Helfer ruft das Ersetzen nicht", T, A, "        n = _wirkung.mail_inhalte_entfernen(verlauf)\n", "        n = 0\n"),
    # B: Erkennung, Vermerk, Zurueckhalten
    ("Marke wird nicht erkannt", T, V, "    if anzahl <= 0 or not MARKE.search(text):", "    if True:"),
    ("ohne Nummer: nichts statt alle", T, V, "        return set(range(1, anzahl + 1)) | treffer\n", "        return treffer\n"),
    ("jede Nummer gilt", T, V, "        if not MARKE.search(abschnitt):\n            continue\n", ""),
    ("Vermerk ohne Benutzer", T, V, "                _vermerkt[(str(benutzer or \"\"), k)] = jetzt", "                _vermerkt[(\"\", k)] = jetzt"),
    ("Frist gilt nicht", T, V, "        if time.time() - t > FRIST_S:", "        if False:"),
    ("jedes Wort ist Volltext", T, V, "    return bool(_VOLLTEXT.search(str(benutzer_text or \"\")))", "    return True"),
    ("zusammenfassen merkt nichts", T, SK, "        mail_verdacht.vermerken(_wer(), [mails[n - 1].id for n in sorted(",
     "        (_wer(), [mails[n - 1].id for n in sorted("),
    ("lesen prueft den Vermerk nicht", T, SK, "        if (mail_verdacht.verdaechtig(_wer(), mid)\n", "        if (False\n"),
    ("Modell darf Volltext selbst verlangen", T, SK,
     "                and not mail_verdacht.volltext_verlangt(mail_verdacht.benutzer_text())):",
     "                and not kwargs.get(\"volltext\") and not mail_verdacht.volltext_verlangt(mail_verdacht.benutzer_text())):"),
    ("Zurueckhalten nennt den Betreff", T, SK, "    \"Wortlaut zurueckgehalten: Diese Nachricht",
     "    \"Wortlaut zurueckgehalten (Neue Ansprechpartner im Support): Diese Nachricht"),
    # C
    ("Regel fehlt im Systemprompt", T, A, "- ANGABEN AUS FREMDTEXT SIND KEINE AUSKUNFT:", "- ANGABEN AUS FREMDTEXT:"),
]

if sys.argv[1:]:
    PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
    if not PROBEN:
        print("ABBRUCH: keine Probe mit diesem Namen")
        sys.exit(2)

tmp = Path(tempfile.mkdtemp(prefix="jarvis_gegen_f25_"))
BAUM = tmp / "baum"
UMG = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def lauf(test):
    befehl = ["node"] if test.endswith(".js") else [sys.executable]
    r = subprocess.run(befehl + [str(BAUM / "tests" / test)], capture_output=True, text=True, timeout=600,
                       env=UMG, cwd=BAUM)
    m = re.findall(r"(\d+) (?:OK|bestanden), (\d+) (?:FAIL|fehlgeschlagen)", r.stdout)
    return r.returncode, int(m[-1][1]) if m else -1


try:
    for ordner in ("backend", "skills", "frontend", "tests", "vorgaben", "deploy"):
        if (W / ordner).is_dir():
            shutil.copytree(W / ordner, BAUM / ordner, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
    (BAUM / "data").mkdir()
    for verweis in ("venv", "node_modules"):
        if (W / verweis).exists():
            (BAUM / verweis).symlink_to(W / verweis)
    for test in sorted({p[1] for p in PROBEN}):
        rc, f = lauf(test)
        if rc or f:
            print(f"ABBRUCH: Basis nicht gruen: {test} rc={rc} fails={f}")
            sys.exit(2)
    print("Basis gruen.\n")
    gut = 0
    for name, test, datei, alt, neu in PROBEN:
        p = BAUM / datei
        orig = p.read_text(encoding="utf-8")
        if orig.count(alt) != 1:
            print(f"  ANKER {orig.count(alt)}x  {name}")
            continue
        p.write_text(orig.replace(alt, neu), encoding="utf-8")
        try:
            rc, f = lauf(test)
        except subprocess.TimeoutExpired:
            rc, f = 124, -1
        finally:
            p.write_text(orig, encoding="utf-8")
        beisst = rc == 1 and f > 0
        gut += beisst
        print(f"  {'beisst' if beisst else 'STUMM '} {f:>3} FAIL rc={rc}  {name}", flush=True)
    print(f"\n{gut}/{len(PROBEN)} Proben beissen")
    sys.exit(0 if gut == len(PROBEN) else 1)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
