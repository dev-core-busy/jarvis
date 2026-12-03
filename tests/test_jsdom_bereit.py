#!/usr/bin/env python3
"""Waechter: jsdom auf jeder Installation (backend/jsdom_bereit.py).

DIE WICHTIGSTE PRUEFUNG IST DIE DRIFT-SCHRANKE: `installieren()` schreibt nach
`ZIEL`, und `pfad()` sucht dort. Laufen die beiden Orte auseinander, kann auf
einem Server kein UI-Waechter laufen, und niemand sieht warum.

Seit 2026-11-28 stellt dasselbe Modul auch **acorn** bereit (Abschnitt 8):
Fassung wie in package.json, beide Pakete in EINEM npm-Aufruf (sonst raeumt npm
das jeweils andere als ueberzaehlig weg).

    python3 tests/test_jsdom_bereit.py
"""
import ast
import os
import re
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import quell_ausschnitt  # noqa: E402  (linear statt ast.get_source_segment)

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))

_ok = _fail = 0


def check(name: str, cond, detail: str = "") -> None:
    """(Beschreibung, Bedingung) – NICHT umgekehrt.

    Harte Abbruchbedingung wie in tests/test_vemas.py: eine nicht-leere
    Zeichenkette ist wahr, vertauschte Argumente liessen jeden Aufruf gruen
    durchlaufen (57 Faelle in test_jira_vorlagen.py).
    """
    global _ok, _fail
    if isinstance(name, bool) or not isinstance(name, str):
        print("\033[31mABBRUCH: check() falsch herum aufgerufen\033[0m")
        sys.exit(2)
    if cond:
        _ok += 1
        print(f"  \033[32m✓\033[0m {name}")
    else:
        _fail += 1
        print(f"  \033[31m✗\033[0m {name}" + (f" – {detail}" if detail else ""))


def abschnitt(t: str) -> None:
    print(f"\n\033[1m{t}\033[0m")


from backend import jsdom_bereit as jb  # noqa: E402

# ══════════════════════════════════════════════════════════════════════════
abschnitt("1) Der Ort ist EINE Quelle – Installation und Riegel dieselbe Stelle")
# ══════════════════════════════════════════════════════════════════════════
check("ZIEL liegt neben dem Repo, nicht darin (data/node_modules)",
      jb.ZIEL == WURZEL / "data" / "node_modules", str(jb.ZIEL))
# Der eigentliche Drift: findet `pfad()` auch das, was `installieren()` anlegt?
check("pfad() sucht genau dort, wo installieren() schreibt",
      any(p == jb.ZIEL / "jsdom" for p in jb._orte()),
      " | ".join(str(p) for p in jb._orte()))
# Und der Ort MUSS in .gitignore stehen: 58 Pakete im oeffentlichen Repo wuerden
# bei jedem `git clone --depth 1` des Auftrags mitkommen.
def _wird_ignoriert(pfad: str) -> bool:
    """Wird dieser Pfad von .gitignore gedeckt?

    ⚠ Ueber `git check-ignore`, NICHT ueber eine Textsuche in der .gitignore
    (2026-09-07): dort stand die Regel frueher als Einzeleintrag, heute deckt
    sie `/data/*` pauschal ab - eine Textsuche haette den Umbau als Fehler
    gemeldet, obwohl die Zusage unveraendert gilt. Geprueft gehoert die
    WIRKUNG, nicht der Wortlaut.
    """
    import subprocess as _sp
    return _sp.run(["git", "-C", str(WURZEL), "check-ignore", "-q", pfad],
                   stdout=_sp.DEVNULL, stderr=_sp.DEVNULL).returncode == 0


check("data/node_modules/ ist von git ausgenommen",
      _wird_ignoriert("data/node_modules/jsdom/package.json"))
check("und der npm-Cache ebenfalls", _wird_ignoriert("data/.npm-cache/x"))
# Positivkontrolle: eine Projektdatei darf NICHT ignoriert sein, sonst waere
# die Pruefung oben trivial wahr (z.B. bei kaputtem git-Aufruf).
check("Positivkontrolle: backend/main.py bleibt sichtbar",
      not _wird_ignoriert("backend/main.py"))

# ══════════════════════════════════════════════════════════════════════════
abschnitt("2) Eine gesetzte Umgebungsvariable gewinnt")
# ══════════════════════════════════════════════════════════════════════════
with tempfile.TemporaryDirectory() as tmp:
    eigen = Path(tmp) / "meinjsdom"
    eigen.mkdir()
    (eigen / "package.json").write_text("{}", encoding="utf-8")
    alt = os.environ.get("JSDOM_PATH")
    os.environ["JSDOM_PATH"] = str(eigen)
    try:
        check("JSDOM_PATH steht an erster Stelle", jb._orte()[0] == eigen,
              str(jb._orte()[0]))
        check("und pfad() liefert genau diesen Ort", jb.pfad() == str(eigen),
              jb.pfad())
        # Ein gesetzter, aber LEERER Ort darf nicht als vorhanden gelten.
        os.environ["JSDOM_PATH"] = str(Path(tmp) / "gibtsnicht")
        check("ein Ort ohne package.json zaehlt nicht",
              jb.pfad() != str(Path(tmp) / "gibtsnicht"), jb.pfad())
    finally:
        if alt is None:
            os.environ.pop("JSDOM_PATH", None)
        else:
            os.environ["JSDOM_PATH"] = alt

# ══════════════════════════════════════════════════════════════════════════
abschnitt("3) Die Automatik ist abschaltbar – und eine FUNKTION")
# ══════════════════════════════════════════════════════════════════════════
alt = os.environ.get("JARVIS_JSDOM_AUTO")
try:
    os.environ.pop("JARVIS_JSDOM_AUTO", None)
    check("Vorgabe ist AN", jb.automatik_an() is True)
    os.environ["JARVIS_JSDOM_AUTO"] = "0"
    check("JARVIS_JSDOM_AUTO=0 schaltet sie aus", jb.automatik_an() is False)
    os.environ["JARVIS_JSDOM_AUTO"] = "1"
    check("und 1 wieder an", jb.automatik_an() is True)
finally:
    if alt is None:
        os.environ.pop("JARVIS_JSDOM_AUTO", None)
    else:
        os.environ["JARVIS_JSDOM_AUTO"] = alt
# Eine Modulkonstante waere bis zum Dienstneustart wirkungslos (Register).
quelle = (WURZEL / "backend" / "jsdom_bereit.py").read_text(encoding="utf-8")
check("automatik_an ist eine Funktion, keine Konstante",
      "def automatik_an" in quelle and not re.search(r"^JARVIS_JSDOM_AUTO\s*=", quelle, re.M))

# ══════════════════════════════════════════════════════════════════════════
abschnitt("4) sicherstellen() meldet nur bei einem Problem")
# ══════════════════════════════════════════════════════════════════════════
# Eine Zeile bei jedem Start, die immer dasselbe sagt, wird nach zwei Tagen
# nicht mehr gelesen.
if jb.vorhanden():
    check("bei vorhandenem jsdom bleibt es still", jb.sicherstellen() == "",
          jb.sicherstellen())
else:
    check("(uebersprungen: hier liegt kein jsdom)", True)
check("bericht() sagt in JEDEM Fall etwas", bool(jb.bericht()))

# Abgeschaltete Automatik + fehlendes jsdom = Meldung, KEINE Installation.
alt_a = os.environ.get("JARVIS_JSDOM_AUTO")
alt_p = os.environ.get("JSDOM_PATH")
try:
    os.environ["JARVIS_JSDOM_AUTO"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["JSDOM_PATH"] = str(Path(tmp) / "leer")
        echtes_ziel, echte_wurzel = jb.ZIEL, jb.WURZEL
        jb.ZIEL = Path(tmp) / "ziel"          # nichts am echten Baum anfassen
        # ⚠ AUCH DIE WURZEL UMBIEGEN. Sonst findet `_orte()` das jsdom im
        # node_modules des Entwicklungsrechners, `vorhanden()` ist True und
        # sicherstellen() meldet nichts – der Test prueste dann die falsche
        # Lage und war rot, ohne dass am Code etwas fehlte.
        jb.WURZEL = Path(tmp) / "kein-repo"
        try:
            text = jb.sicherstellen()
            check("ohne Automatik: Meldung statt Installation",
                  "JARVIS_JSDOM_AUTO=0" in text, text)
            check("und nichts wurde angelegt", not (Path(tmp) / "ziel").exists())
        finally:
            jb.ZIEL, jb.WURZEL = echtes_ziel, echte_wurzel
finally:
    for k, v in (("JARVIS_JSDOM_AUTO", alt_a), ("JSDOM_PATH", alt_p)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

# ══════════════════════════════════════════════════════════════════════════
abschnitt("6) Der Start stellt es bereit – auf JEDER Installation")
# ══════════════════════════════════════════════════════════════════════════
mn = (WURZEL / "backend" / "main.py").read_text(encoding="utf-8")
check("es gibt einen Startup-Hook", "async def startup_jsdom" in mn)
hook = mn[mn.find("async def startup_jsdom"):][:1800]
check("er ruft sicherstellen()", "jsdom_bereit.sicherstellen" in hook)
check("im HINTERGRUND (der Start darf nicht warten)", "create_task" in hook)
check("und in einem Thread (npm ist blockierend)", "to_thread" in hook)
check("mit Verzoegerung, damit die Oberflaeche zuerst steht",
      "asyncio.sleep" in hook)
# An keine Freigabe gekoppelt: es gibt Installationen ohne Zugriff.
check("nicht an eine Bereichs-Freigabe gekoppelt",
      "allowed_users" not in hook and "_skill_active" not in hook)

# ══════════════════════════════════════════════════════════════════════════
abschnitt("7) Die Fassung ist festgenagelt – und LADBARKEIT wird geprueft")
# ══════════════════════════════════════════════════════════════════════════
# ⚠ DER TEUERSTE FUND DES TAGES: `npm install jsdom` zog Fassung 30.0.1, deren
# engines `^22.22.2 || ^24.15.0 || >=26.0.0` verlangt. Auf dem Server laeuft
# Node v20.19.2 – die Installation MELDETE ERFOLG, und `require` warf danach
# "webidl.util.markAsUncloneable is not a function". Der Riegel uebersprang
# seinen jsdom-Abschnitt und war gruen, OHNE etwas zu pruefen.
check("das Paket ist auf eine Fassung festgenagelt",
      "@" in jb.PAKET and jb.PAKET.split("@")[-1][0].isdigit(), jb.PAKET)
check("und auf eine, die Node 18+ genuegt (jsdom 25)",
      jb.PAKET.startswith("jsdom@25"), jb.PAKET)
check("installieren() benutzt PAKET, nicht 'jsdom'",
      "PAKET, ACORN_PAKET]" in quelle and '"jsdom"]' not in quelle)
# Der Kern: eine daliegende package.json ist KEIN Nachweis.
check("es gibt eine Ladbarkeits-Pruefung", hasattr(jb, "lauffaehig"))
check("sicherstellen() entscheidet an der LADBARKEIT, nicht am Dateisystem",
      "if alles_lauffaehig():" in quelle)
check("installieren() prueft nach dem npm-Lauf ebenfalls die Ladbarkeit (beider Pakete)",
      "or not lauffaehig() or not acorn_lauffaehig()" in quelle)
with tempfile.TemporaryDirectory() as tmp:
    # Eine Attrappe mit package.json, die sich NICHT laden laesst.
    fake = Path(tmp) / "jsdom"
    fake.mkdir()
    (fake / "package.json").write_text('{"name":"jsdom","main":"index.js"}',
                                       encoding="utf-8")
    (fake / "index.js").write_text("throw new Error('kaputt');", encoding="utf-8")
    check("eine nicht ladbare Attrappe gilt als vorhanden …",
          (fake / "package.json").is_file())
    check("… wird aber NICHT als lauffaehig gemeldet",
          jb.lauffaehig(str(fake)) is False)
    # Und ein Paket ohne JSDOM-Export ebenfalls nicht.
    (fake / "index.js").write_text("module.exports = {};", encoding="utf-8")
    check("ein Paket ohne JSDOM-Export ebenfalls nicht",
          jb.lauffaehig(str(fake)) is False)

# ══════════════════════════════════════════════════════════════════════════
abschnitt("8) acorn: Fassung, Ort, EIN npm-Aufruf, Riegel")
# ══════════════════════════════════════════════════════════════════════════
import json  # noqa: E402
pin = json.loads((WURZEL / "package.json").read_text(encoding="utf-8")).get("devDependencies", {})
check("Positivkontrolle: package.json nennt jsdom und acorn", "jsdom" in pin and "acorn" in pin, str(pin))
check("PAKET entspricht package.json", jb.PAKET == "jsdom@" + str(pin.get("jsdom")), jb.PAKET)
check("ACORN_PAKET entspricht package.json", getattr(jb, "ACORN_PAKET", "") == "acorn@" + str(pin.get("acorn")),
      getattr(jb, "ACORN_PAKET", "(fehlt)"))
_al = (WURZEL / "tests" / "lib" / "acorn_laden.js").read_text(encoding="utf-8")
check("acorn_laden.js sucht dort, wo installieren() schreibt (data/node_modules/acorn) und fragt ACORN_PATH",
      "data/node_modules/acorn" in _al and "ACORN_PATH" in _al
      and jb.ZIEL == WURZEL / "data" / "node_modules")
alt_ap = os.environ.get("ACORN_PATH")
try:
    with tempfile.TemporaryDirectory() as tmp:
        eigen = Path(tmp) / "mein-acorn"
        eigen.mkdir()
        (eigen / "package.json").write_text("{}", encoding="utf-8")
        os.environ["ACORN_PATH"] = str(eigen)
        check("ACORN_PATH hat Vorrang", jb.acorn_pfad() == str(eigen), jb.acorn_pfad())
        # Attrappen: nicht ladbar / ohne parse
        (eigen / "index.js").write_text("throw new Error('kaputt');", encoding="utf-8")
        (eigen / "package.json").write_text('{"name":"acorn","main":"index.js"}', encoding="utf-8")
        check("nicht ladbares acorn gilt nicht als lauffaehig", jb.acorn_lauffaehig(str(eigen)) is False)
        (eigen / "index.js").write_text("module.exports = {};", encoding="utf-8")
        check("acorn ohne parse() ebenfalls nicht", jb.acorn_lauffaehig(str(eigen)) is False)
finally:
    if alt_ap is None:
        os.environ.pop("ACORN_PATH", None)
    else:
        os.environ["ACORN_PATH"] = alt_ap
_echt_acorn = jb.acorn_pfad()
if _echt_acorn:
    check("Positivkontrolle: das echte acorn dieses Rechners gilt als lauffaehig",
          jb.acorn_lauffaehig(_echt_acorn) is True, _echt_acorn)

# ⚠ EIN npm-AUFRUF FUER BEIDE – gemessen an einer npm-ATTRAPPE im PATH, die
# ihre Argumente mitschreibt. Fall: jsdom ist da, acorn fehlt. Ein Aufruf nur
# mit acorn liesse npm das jsdom als ueberzaehlig entfernen.
_echt_jsdom = jb.pfad() if jb.lauffaehig() else ""
alt_env = {k: os.environ.get(k) for k in ("PATH", "JSDOM_PATH", "ACORN_PATH", "JARVIS_JSDOM_AUTO")}
try:
    with tempfile.TemporaryDirectory() as tmp:
        bin_ = Path(tmp) / "bin"
        bin_.mkdir()
        log = Path(tmp) / "npm.log"
        attrappe = bin_ / "npm"
        attrappe.write_text("#!/bin/sh\necho \"$*\" >> '%s'\nexit 0\n" % log, encoding="utf-8")
        attrappe.chmod(0o755)
        os.environ["PATH"] = str(bin_) + os.pathsep + (alt_env["PATH"] or "")
        os.environ.pop("ACORN_PATH", None)
        os.environ.pop("JARVIS_JSDOM_AUTO", None)
        if _echt_jsdom:
            os.environ["JSDOM_PATH"] = _echt_jsdom
        else:
            os.environ.pop("JSDOM_PATH", None)
        echtes_ziel, echte_wurzel = jb.ZIEL, jb.WURZEL
        jb.ZIEL = Path(tmp) / "data" / "node_modules"
        jb.WURZEL = Path(tmp) / "kein-repo"
        try:
            check("Positivkontrolle: Ausgangslage acorn fehlt", jb.acorn_pfad() == "", jb.acorn_pfad())
            ok_, meldung = jb.installieren(timeout=30)
            aufrufe = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            check("die npm-Attrappe wurde gerufen (Positivkontrolle)", len(aufrufe) >= 1, str(aufrufe))
            check("GENAU EIN npm-Aufruf", len(aufrufe) == 1, str(aufrufe))
            check("… mit BEIDEN Paketen in der festgenagelten Fassung",
                  bool(aufrufe) and jb.PAKET in aufrufe[0].split() and jb.ACORN_PAKET in aufrufe[0].split(),
                  aufrufe[0] if aufrufe else "")
            check("… in das Ziel (--prefix data)", bool(aufrufe) and str(jb.ZIEL.parent) in aufrufe[0])
            check("ohne ladbares acorn danach: KEIN Erfolg gemeldet", ok_ is False and "acorn" in meldung, meldung)
            # WIRKUNG von sicherstellen(): jsdom da, acorn fehlt -> es MUSS
            # installieren (eine Entscheidung nur an jsdom bliebe still).
            if _echt_jsdom:
                log.unlink(missing_ok=True)
                text = jb.sicherstellen()
                aufrufe = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
                check("sicherstellen(): jsdom da, acorn fehlt -> installiert (npm gerufen)",
                      len(aufrufe) == 1, str(aufrufe))
                check("… und meldet es (Startzeile nicht leer)", bool(text), repr(text))
            else:
                check("(uebersprungen: hier liegt kein ladbares jsdom fuer den Fall 'nur acorn fehlt')", True)
        finally:
            jb.ZIEL, jb.WURZEL = echtes_ziel, echte_wurzel
finally:
    for k, v in alt_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

print(f"\n{'═' * 52}")
print(f"Ergebnis: {_ok}/{_ok + _fail} bestanden")
sys.exit(0 if _fail == 0 else 1)
