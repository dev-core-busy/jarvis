#!/usr/bin/env python3
"""Gegenproben zur Haertung der E-Mail-Funktion (Mythos 5.2, 2026-12-03).

Je Probe wird GENAU EINE Stelle sabotiert; gezaehlt wird am Exit-Code UND an der
Bilanz des zustaendigen Waechters. Exit 2 ist "konnte nicht laufen", kein Biss.
Gearbeitet wird auf einer KOPIE des Baums – im Arbeitsbaum wird nichts
angefasst (dort arbeitet der Betreiber parallel, und ein Deploy waehrend eines
Laufs traefe sonst die Sabotage).

    venv/bin/python tests/gegen_mail_haertung.py [Teil eines Probennamens …]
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
S, C, R = "backend/mail_sichtbar.py", "backend/mail_client.py", "backend/mail_runner.py"
WI, A, Z = "backend/wirkung.py", "backend/agent.py", "backend/mail_zusammenfassung.py"
L, CH = "frontend/js/linkwarnung.js", "frontend/js/chatlib.js"
SICHT, H9, LINK = "test_mail_sichtbar.py", "test_bsi_h9.py", "test_linkwarnung_ui.js"
H9UI, VORL = "test_bsi_h9_ui.js", "test_mail_vorlagen_ui.js"

PROBEN = [
    # unsichtbarer Text
    ("display:none wird nicht erkannt", SICHT, S, '    if s("display") == "none" or ', "    if "),
    ("Schriftgroesse egal", SICHT, S, "        if self.schrift < SCHRIFT_MIN_PX - 0.01:\n", "        if False:\n"),
    ("Kontrast egal", SICHT, S, "self.grund) >= KONTRAST_MIN", "self.grund) >= 0"),
    ("Hintergrund immer weiss", SICHT, S, "            if f[3] >= 0.999:\n                z.grund = f\n",
     "            if f[3] >= 0.999:\n                pass\n"),
    ("style-Bloecke ungelesen", SICHT, S, '                regeln.einlesen(m.group("inhalt") or "")\n', "                pass\n"),
    ("@media gilt nie", SICHT, S, "        if trifft is True:\n            return True\n", "        if False:\n            return True\n"),
    ("@media gilt immer", SICHT, S, "        if trifft is True:\n", "        if True:\n"),
    ("letztes doppeltes Attribut gewinnt", SICHT, S, 'a.setdefault((n or "").lower(), "" if w is None else str(w))',
     'a[(n or "").lower()] = "" if w is None else str(w)'),
    ("Formatierung oeffnet sich nicht wieder", SICHT, S, "        for e in offen:\n            self._auf(e.tag, e.attrs)\n", ""),
    ("Tabellenzelle ist keine Grenze", SICHT, S, '_GRENZE = {"table", "caption", "td", "th", "object", "marquee", "applet"}', "_GRENZE = set()"),
    ("verfallenes Ende-Tag schliesst doch", SICHT, S, "            i = self._suche({t}, _BESONDERS)\n", "            i = self._suche({t}, set())\n"),
    ("zu tief gilt als sichtbar", SICHT, S, "        if self.zu_tief or not all(", "        if not all("),
    ("Kommentarende wie im alten Parser", SICHT, S, "(?:-?>|.*?(?:--!?>|", "(?:-?>|.*?(?:--!?\\s*>|"),
    ("Kennzeichnungszeichen bleiben", SICHT, S, '    t, n = _TRAEGER.subn("", t)\n', "    n = 0\n"),
    ("Abgleich ohne Deckel", SICHT, S, "SCHRITTE_MAX = 4_000_000", "SCHRITTE_MAX = 10 ** 12"),
    # P1 (2026-12-07): quadratische Ausdruecke, Kindprozess mit Frist
    ("Laengenmuster wieder mehrdeutig", SICHT, S, r'_LAENGE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)',
     r'_LAENGE = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)'),
    # R4: das strenge Laengenmuster (``@media`` fragt es zuerst) – gleiche Sprache, quadratisch.
    ("strenges Laengenmuster mehrdeutig", SICHT, S, r'_ZAHL_STRENG = r"[+-]?(?:\d+(?:\.\d+)?',
     r'_ZAHL_STRENG = r"[+-]?(?:\d+\d*(?:\.\d+)?'),
    ("Auswahl ungekuerzt zerlegt", SICHT, S, '_auswahl_kuerzen(_entkommen(a)) for a in kopf.split(",")',
     '_entkommen(a.strip()) for a in kopf.split(",")'),
    ("Auswahl von hinten gekuerzt", SICHT, S, "    return letztes if 0 < len(letztes) <= AUSWAHL_MAX else \"*\"\n",
     "    return a[:AUSWAHL_MAX]\n"),
    ("REGELN_MAX nur je Block", SICHT, S, "        if self.anzahl >= REGELN_MAX:\n            self.voll = True\n            return\n", ""),
    ("Regelueberlauf still", SICHT, S, "        if regeln.voll:\n", "        if False:\n"),
    ("alles im Dienst gerechnet", SICHT, S, "    if len(roh) <= DIREKT_MAX:\n", "    if True:\n"),
    ("Frist abgelaufen: Text ungeprueft durch", SICHT, S,
     '        return _zurueck("Frist von %.1f s abgelaufen" % frist)\n', "        return _aus_html_direkt(roh)\n"),
    ("Kind mit Fehler: Text ungeprueft durch", SICHT, S,
     '        return _zurueck("Pruefprozess endete mit %s" % p.returncode)\n', "        return _aus_html_direkt(roh)\n"),
    ("!important nur am ganzen Wert", SICHT, S, "        wichtig = bool(_WICHTIG.search(w[-40:]))\n",
     "        wichtig = bool(_WICHTIG.search(w[:WERT_MAX]))\n"),
    ("Textteil gewinnt gegen HTML", SICHT, C, 'if (html or "").strip() else mail_sichtbar.aus_text(text)',
     'if not (text or "").strip() else mail_sichtbar.aus_text(text)'),
    ("EWS nimmt wieder die Textfassung", SICHT, C, '_text_setzen(n, str(roh) if ist_html else "",', '_text_setzen(n, "",'),
    ("Hinweis geht verloren", SICHT, C, "    n.hinweis = mail_sichtbar.hinweis(e)\n", ""),
    ("Add-in-HTML wird ignoriert", SICHT, R, '_text_setzen(n, _s("html", mail_sichtbar.HTML_MAX + 1), ', '_text_setzen(n, "", '),
    ("Add-in liest nur Text", VORL, "frontend/addin/addin.js", "lesen(arten.Html || 'html',", "lesen(arten.Text || 'text',"),
    # Bestaetigung nach gelesener Mail
    ("Dispatch reicht die Marke nicht durch", H9, A, "                    nach_mail=_mail_im_gespraech(),\n", "                    nach_mail=False,\n"),
    ("gelesene Mail wird nicht gemerkt", H9, A, "                    _wirkung.mail_merken(name)\n", ""),
    ("frueherer Verlauf zaehlt nicht", H9, WI, '["gelesen"]) or mail_im_verlauf(verlauf)', '["gelesen"])'),
    ("Verbots- statt Erlaubnisliste", H9, WI, "    return None if nach_mail_frei(name, args) else NACH_MAIL\n",
     '    return NACH_MAIL if name == "memory_manage" else None\n'),
    ("Gedaechtnis speichern ist frei", H9, WI, '"memory_manage": {"get",', '"memory_manage": {"save", "get",'),
    ("/tmp-Pruefung ohne ..", H9, WI, ' and ".." not in p.split("/")', ""),
    ("Sandbox mit Internet fragt nicht", H9, WI, "        return NACH_MAIL if netz else None\n", "        return None\n"),
    ("gilt auch fuer Mail-Regeln", H9, WI, "not nach_mail or kanal_cv.get() is None", "not nach_mail"),
    ("stilles Lernen aus Mails", H9, A, "steps >= 1 and not _mail_im_gespraech():", "steps >= 1:"),
    ("Marke geht beim Verdichten verloren", H9, A, "{_mail_marke}{summary_text}", "{summary_text}"),
    ("von einer Rolle gelesene Mail geht nach der Frage verloren", H9, WI,
     '    return VERLAUF_MARKE + "\\n" + str(ergebnis or "")\n', "    return ergebnis\n"),
    ("Unter-Agent bekommt eine eigene Marke", H9, WI, "    if isinstance(mail_cv.get(), dict):\n        return None\n", ""),
    ("Karte sagt loeschen statt speichern", H9UI, "frontend/js/bestaetigung.js", "if (klasse === 'nach_mail') keys", "if (false) keys"),
    # Zusammenfassung
    ("Zusammenfassung mit Werkzeugen", H9, Z, "        tools=[], reasoning", '        tools=["x"], reasoning'),
    ("Fremdtext nicht entschaerft", H9, Z, '            _fremdtext_entschaerfen(text) or "(kein', '            text or "(kein'),
    ("Betreff mit Umbruch", H9, Z, '    return " ".join(str(wert or "").split())[:n]\n', '    return str(wert or "")[:n]\n'),
    ("Umfang ungedeckelt", H9, Z, "        if len(text) > je:\n", "        if False:\n"),
    ("Anmeldefehler je Nachricht erneut", H9, "skills/email/main.py", '                    if f.kategorie != "nicht_da":\n', "                    if False:\n"),
    ("Zusammenfassung gilt nicht als Mail", H9, WI, '"email_lesen", "email_zusammenfassen",', '"email_lesen",'),
    # Links
    ("Klick wird nicht aufgehalten", LINK, L, "        if (!istExtern(roh)) return;\n        ev.preventDefault();\n", "        if (!istExtern(roh)) return;\n"),
    ("mittlere Taste vergessen", LINK, L, "    document.addEventListener('auxclick', _klick, true);\n", ""),
    ("Rechnername nur als Anfang verglichen", LINK, L, "(_hosts || []).indexOf(u.host.toLowerCase()) < 0",
     "!(_hosts || []).some(function (h) { return u.host.indexOf(h) === 0; })"),
    ("Zugangsdaten in der Adresse gelten als Haus-Link", LINK, L, "!!(u.username || u.password) || ", ""),
    ("Port egal", LINK, L, ".indexOf(u.host.toLowerCase())", ".indexOf(u.hostname.toLowerCase())"),
    ("ungeladene Liste gibt alles frei", LINK, L, "    function istExtern(roh) {\n", "    function istExtern(roh) {\n        if (!_hosts) return false;\n"),
    ("Öffnen ist vorbelegt", LINK, L, "        nein.focus();", "        ja.focus();"),
    ("abweichender Linktext wird nicht benannt", LINK, L, "if (textTaeuscht(linktext, u))", "if (false)"),
    ("nackte Adressen ohne Kennzeichen", LINK, CH, ' rel="noopener noreferrer" class="jv-ext">${url}', ' rel="noopener noreferrer">${url}'),
    ("Markdown-Links ohne Kennzeichen", LINK, CH, "' class=\"jv-ext\"' : ''", "'' : ''"),
    ("eine Seite laedt den Riegel nicht", LINK, "frontend/support.html", '<script src="/static/js/linkwarnung.js?v=1"></script>\n', ""),
]

if sys.argv[1:]:
    PROBEN = [p for p in PROBEN if any(a.lower() in p[0].lower() for a in sys.argv[1:])]
    if not PROBEN:
        print("ABBRUCH: keine Probe mit diesem Namen")
        sys.exit(2)

tmp = Path(tempfile.mkdtemp(prefix="jarvis_gegen_mail_"))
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
