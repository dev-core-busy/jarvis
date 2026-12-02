#!/usr/bin/env python3
"""Gegenproben zum Waechter der Mustererkennung (tests/test_mustererkennung.py).

Jede Probe dreht GENAU EINE Zusage zurueck und misst, ob der Waechter das
meldet. Eine Probe, die nicht beisst, ist ein Testmangel – kein Beweis.

Regeln als Code: jede angefasste Datei steht geprueft in der Sicherung
(Exit 2), eine Laufmarke nimmt den Rueckstand eines abgeschossenen Laufs
zurueck, ein gruener Basislauf ist Bedingung, und am Ende wird die
Byte-Gleichheit des Arbeitsbaums geprueft. Laeuft ohne Bytecode
(PYTHONDONTWRITEBYTECODE – Register: eine .pyc aus einer Probe ueberlebt sonst).
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import atexit  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ABL = Path.home() / ".gegen-mustererkennung"
MARKE = ABL / "LAUF"
# Ablage nach geordnetem Ende abraeumen (tests/lib/gegen_ablage.py) - VOR jedem
# atexit.register dieses Skripts, damit es als Letztes laeuft (atexit: LIFO).
import gegen_ablage  # noqa: E402
gegen_ablage.abraeumen_bei_ende(ABL, marke=MARKE)

AB = "backend/muster_ablage.py"
EI = "backend/muster_einlesen.py"
AN = "backend/muster_analyse.py"
MAIN = "backend/main.py"
SB = "backend/sandbox.py"
ZR = "backend/zugang_regel.py"
NL = "frontend/js/i18n_nl.js"
SK = "skills/mustererkennung/main.py"
JS = "frontend/js/muster.js"
PR = "backend/muster_einlesen_prozess.py"
RP = "backend/muster_repo.py"
DATEIEN = [AB, EI, AN, MAIN, SB, ZR, NL, SK, JS, PR, RP]

W = [sys.executable, str(ROOT / "tests" / "test_mustererkennung.py")]
W_UI = ["node", str(ROOT / "tests" / "test_muster_ui.js")]


def sichern() -> None:
    ABL.mkdir(parents=True, exist_ok=True)
    for rel in DATEIEN:
        shutil.copy2(ROOT / rel, ABL / rel.replace("/", "__"))
    MARKE.write_text("laeuft\n", encoding="utf-8")


def zurueck() -> None:
    for rel in DATEIEN:
        q = ABL / rel.replace("/", "__")
        if q.is_file():
            shutil.copy2(q, ROOT / rel)


def aufraeumen() -> None:
    zurueck()
    if MARKE.exists():
        MARKE.unlink()


if MARKE.exists():
    print("⚠ Rueckstand eines frueheren Laufs gefunden – wird zurueckgenommen.")
    zurueck()
    MARKE.unlink()


def lauf(cmd) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600, env=env)
    return p.returncode, p.stdout + p.stderr


def bewerte(cmd) -> tuple[bool, str]:
    rc, aus = lauf(cmd)
    bilanz = [z for z in aus.splitlines() if "Ergebnis:" in z]
    if not bilanz:
        # Ein Absturz ist KEIN Biss (Register) – er wird als stumm gezaehlt.
        return False, "ABGEBROCHEN (keine Bilanz) – zaehlt nicht als Biss"
    fails = sum(1 for z in aus.splitlines() if "✗" in z)
    return (rc == 1 and fails > 0), f"{bilanz[-1].strip()} / {fails} FAIL"


PROBEN = [
    # (Name, Datei, alt, neu)
    # ── Befund N7: Host ohne Port gibt nur 443 frei ──
    ("N7: Host ohne Port erlaubt jeden Port", RP,
     "    if mit_port not in hosts and not (host in hosts and port in (None, 443)):",
     "    if mit_port not in hosts and host not in hosts:"),
    # ── Befund N9: .bak bleibt liegen ──
    ("N9: Sicherung (.bak) wird nicht mitgeloescht", AB,
     "    for q in (p, atomar._sicherung(p)):", "    for q in (p,):"),
    # ── Befund N2: Grenzen beim Einlesen ──
    ("N2: HTML wieder ueber quadratische Ausdruecke", EI,
     "def _html_text(s: str) -> str:\n    p = _HtmlText()",
     "def _html_text(s: str) -> str:\n    s = re.sub(r\"(?is)<(script|style)\\b.*?</\\1>\", \" \", s)\n"
     "    s = re.sub(r\"(?s)<[^>]+>\", \" \", s)\n    import html as _h\n"
     "    return re.sub(r\"[ \\t]+\", \" \", _h.unescape(s))\n    p = _HtmlText()"),
    ("N2: Spaltenkopf nicht gekuerzt", EI,
     'str(kopf or "")[:MAX_KOPF_ZEICHEN].lower()', 'str(kopf or "").lower()'),
    ("N2: Pfad-Ausdruck wieder mit Start an jedem '-'", AN,
     'r"(?<![\\w/.-])(?:[\\w-]++/)+[\\w-]++', 'r"(?<![\\w/.])(?:[\\w-]+/)+[\\w-]+'),
    ("N2: Textformate wieder mit 200 MB", EI,
     "    return MAX_EINTRAG_BYTES if endung in BINAER_ENDUNGEN else MAX_TEXT_EINTRAG_BYTES",
     "    return MAX_EINTRAG_BYTES"),
    ("N2: kein Summendeckel", EI,
     "                rest = MAX_SUMME_BYTES - summe", "                rest = MAX_EINTRAG_BYTES"),
    ("N2: kein Adressraum-Deckel im Kind", PR,
     "    resource.setrlimit(resource.RLIMIT_AS, (speicher, speicher))\n", ""),
    ("N2: keine Wanduhr", PR,
     "proc.communicate(), timeout=ZEIT_S)", "proc.communicate(), timeout=None)"),
    ("N2: drei gleichzeitig", PR, "GLEICHZEITIG = 2", "GLEICHZEITIG = 3"),
    ("N2: Ueberzaehliges still verworfen", PR,
     "    if len(aus) < len(doks):\n        abgelehnt.append(", "    if False:\n        abgelehnt.append("),
    ("N2: Upload wieder im Thread des Dienstes zerlegt", MAIN,
     "                doks, abgl = await _mp.ablage_lesen(name, f.file, arbeit)",
     "                from backend import muster_einlesen as _me\n"
     "                doks, abgl = await asyncio.to_thread(_me.ablage_lesen, name, f.file, arbeit)"),
    ("N2: Repo-Abruf ohne Platz", MAIN,
     "        async with _mp.platz():\n            doks = await _mp.gitlog_zerlegen(",
     "        if True:\n            doks = await _mp.gitlog_zerlegen("),
    ("Besitz: jede Analyse fuer jeden sichtbar", AB,
     "    b = _norm_benutzer(meta.get(\"besitzer\", \"\"))\n    return bool(b) and b == _norm_benutzer(benutzer)",
     "    return True"),
    ("Admin sieht fremde Analyse nicht mehr", AB,
     "    if admin:\n        return True\n    b = _norm_benutzer", "    b = _norm_benutzer"),
    ("Kennung laesst Pfadteile zu", AB,
     '_KENNUNG = re.compile(r"^[a-f0-9]{12}$")', '_KENNUNG = re.compile(r"^.+$")'),
    ("gleicher Schluessel wird nicht mehr ersetzt", AB,
     "            if s and s in nach_schluessel:", "            if False:"),
    ("Ordner 0755 statt 0750", AB, "DIR_MODUS = 0o750", "DIR_MODUS = 0o755"),
    ("Quelle loeschen waehrend eines Laufs erlaubt", AB,
     "        _quelle_finden(m, qid)\n        if (m.get(\"lauf\") or {}).get(\"laeuft\"):\n"
     "            raise AblageFehler(\"Die Analyse läuft gerade – bitte erst abbrechen.\")\n",
     "        _quelle_finden(m, qid)\n"),
    ("verwaiste Laeufe bleiben gesperrt", AB,
     "        if m and (m.get(\"lauf\") or {}).get(\"laeuft\"):", "        if False:"),
    ("Einstellungsgrenzen nicht geprueft", AB,
     "        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:",
     "        if isinstance(v, bool) or not isinstance(v, int):"),
    ("Verknuepfungen im Archiv werden gelesen", EI,
     "                if (info.external_attr >> 16) & 0o170000 == 0o120000:", "                if False:"),
    ("Arbeitsordner bleibt liegen", EI,
     "    finally:\n        shutil.rmtree(arbeitsordner, ignore_errors=True)\n    return doks, abgelehnt",
     "    finally:\n        pass\n    return doks, abgelehnt"),
    ("US-Datum immer Monat zuerst", EI,
     "        return _baue(int(m[3]), a, b) if a <= 12 else _baue(int(m[3]), b, a)",
     "        return _baue(int(m[3]), a, b)"),
    ("XML mit DTD wird gelesen (forbid_dtd aus)", EI,
     "        wurzel = _sicher_lesen(text, forbid_dtd=True)",
     "        wurzel = _sicher_lesen(text, forbid_dtd=False)"),
    ("XML mit Entitaeten wird gelesen (unsicherer Parser)", EI,
     "        wurzel = _sicher_lesen(text, forbid_dtd=True)",
     "        wurzel = ElementTree.fromstring(text)"),
    ("XML: alte Textsperre nur ueber 100.000 Zeichen (N6)", EI,
     "        wurzel = _sicher_lesen(text, forbid_dtd=True)",
     "        if re.search(r\"<!ENTITY\", text[:100000], re.I):\n"
     "            raise EinlesenFehler(\"x\")\n"
     "        wurzel = ElementTree.fromstring(text)"),
    ("Zeit-Test gegen das GESAMTvolumen statt das uebrige", AN,
     "                    p = fisher_rechts(k_n, r_n, k_v, r_v)\n                    if g[",
     "                    p = fisher_rechts(k_n, n_n, k_v, n_v)\n                    if g["),
    ("keine Bonferroni-Korrektur je Begriff", AN,
     'pwerte.append(min(1.0, g["bester"]["p"] * g["m"]) if g["bester"] else 1.0)',
     'pwerte.append(g["bester"]["p"] if g["bester"] else 1.0)'),
    ("keine feste p-Grenze und keine FDR-Korrektur", AN,
     "        if gilt and p_k <= P_GRENZE:", "        if p_k <= 0.05:"),
    ("Welle nur ueber die Tage des Clusters korrigiert (aus den Daten gewaehlt)", AN,
     "        p = min(1.0, bestes[0] * spanne * max(1, len(cluster)))",
     "        p = min(1.0, bestes[0] * len(starts) * max(1, len(cluster)))"),
    ("Welle ohne Korrektur fuer die Fensterwahl", AN,
     "        p = min(1.0, bestes[0] * spanne * max(1, len(cluster)))",
     "        p = bestes[0]"),
    ("Einbettungstext behaelt Ticketschluessel und Zahlen", AN,
     "    return \" \".join(_RE_SCHLUESSEL.sub(\" \", t).split())[:1200]", "    return \" \".join(t.split())[:1200]"),
    ("Ausloeser ohne gemeinsamen Begriff zugelassen", AN,
     "                    if gemeinsam:\n                        ausloeser.append(",
     "                    if True:\n                        ausloeser.append("),
    ("Deutung laesst erfundene Kennungen zu", AN,
     '        bef = [x for x in (h.get("befunde") or []) if isinstance(x, str) and x in kennungen]',
     '        bef = [x for x in (h.get("befunde") or []) if isinstance(x, str)]'),
    ("Fremdtext im Auftrag nicht entschaerft", AN,
     "        return fremdtext.entschaerfen(str(x or \"\"), s)", "        return str(x or \"\")"),
    ("Seite bekommt den Begriffsindex mit", AN,
     '    return {k: v for k, v in e.items() if k != "index"}', "    return dict(e)"),
    ("Beleg-Kennung ohne Pruefung", AN,
     '    if not isinstance(did, str) or not re.fullmatch(r"[dg]\\d{5}", did):\n        return None\n',
     '    if not isinstance(did, str):\n        return None\n'),
    ("Fisher-Test falsch summiert (nur der Einzelwert)", AN,
     "    for x in range(a, min(zeile1, spalte1) + 1):", "    for x in range(a, a + 1):"),
    ("eine Route haengt an require_auth", MAIN,
     '@app.get("/api/muster/gruppen")\nasync def muster_gruppen(user: str = Depends(require_muster_access)):',
     '@app.get("/api/muster/gruppen")\nasync def muster_gruppen(user: str = Depends(require_auth)):'),
    ("Kachel ohne Skill-Pruefung", MAIN,
     '"muster": _user_may_use_muster(user) and _skill_active(_MUSTER_SKILL),',
     '"muster": _user_may_use_muster(user),'),
    ("Freigabe mit Admin-Bypass", MAIN,
     "    u = (user or \"\").strip()\n    if not u:\n        return False\n    users_raw = config.get_setting(\"muster_allowed_users\"",
     "    u = (user or \"\").strip()\n    if _user_is_admin(u):\n        return True\n    users_raw = config.get_setting(\"muster_allowed_users\""),
    ("Sandbox: Ordner fehlt in PRIVATE_DIRS", SB,
     '                # Mustererkennung: Analysen aller Benutzer (siehe _APP_DENY_REL)\n                "data/muster_analysen",\n', ""),
    ("Sandbox: Shell-Sperre kennt den Ordner nicht", SB, "    r'muster_analysen\\b|'\n", ""),
    ("Seitenrahmen fehlt in den Ausnahmen", ZR,
     '    ("GET", "/muster"): ("seite", "Seitenrahmen (Daten ueber /api/muster/*, require_muster_access)"),\n', ""),
    ("NL-Schluessel fehlt", NL, '    "mu.no_cluster": "Geen themaclusters gevonden.",\n', ""),
    ("Werkzeug fehlt in get_tools", SK,
     "    return [MusterAnalysenTool(), MusterBefundeTool(), MusterFrageTool(), MusterDokumentTool()]",
     "    return [MusterAnalysenTool(), MusterBefundeTool(), MusterFrageTool()]"),
    ("muster_dokument: Gesamtlaenge aus dem Abschnitt", SK, "bis {bis} von {len(text)}\"", "bis {bis} von {len(text[:8000])}\""),
    ("muster_dokument: 'ab' wirkungslos", SK, "        ab = _zahl(ab)\n", "        ab = 0\n"),
    ("muster_dokument: Abschnitte ueberlappen", SK, "– weiter mit ab={bis}\\n", "– weiter mit ab={bis - 10}\\n"),
    ("muster_dokument: Kopf ungekappt", SK, "{str(d.get('herkunft'))[:400]}", "{str(d.get('herkunft')) * 3}"),
    ("muster_dokument: Agent kappt nach (ergebnis_max fehlt)", SK, "    ergebnis_max = 6000\n\n", ""),
    ("muster_dokument: Unsinn in 'ab' wirft", SK, "    except (ValueError, OverflowError):\n        return 0\n",
     "    except OverflowError:\n        return 0\n"),
    ("Seite prueft permissions.muster nicht", JS,
     "if (!d.permissions || !d.permissions.muster) { toPortal(); return; }", "if (!d.permissions) { toPortal(); return; }"),
    # ── Oberflaeche (test_muster_ui.js) ──
    ("UI: esc maskiert nicht", JS, "        return String(s == null ? '' : s).replace(/[&<>\"]/g, function (c) {",
     "        return String(s == null ? '' : s).replace(/[]/g, function (c) {", W_UI),
    ("UI: Ablegen ohne preventDefault", JS, "            if (!z) return;\n            e.preventDefault();\n            z.classList.remove('is-ueber');",
     "            if (!z) return;\n            z.classList.remove('is-ueber');", W_UI),
    ("UI: Hintergrundklick schliesst das Fenster", JS, "        $('mu-dialog-zu').addEventListener('click', dialogZu);\n",
     "        $('mu-dialog-zu').addEventListener('click', dialogZu);\n"
     "        $('mu-dialog').addEventListener('click', function (e) { if (e.target === this) dialogZu(); });\n", W_UI),
    ("UI: kein drehender Kreis beim Lesen", JS, "(laedt ? '<span class=\"jv-pkg-spin\"", "(false ? '<span class=\"jv-pkg-spin\"", W_UI),
    ("UI: Gruppen schicken alle statt der angehakten", JS, "box.querySelectorAll('input:checked')", "box.querySelectorAll('input')", W_UI),
    ("UI: Start ohne die Einstellungen zu speichern", JS,
     "        einstellungenSpeichern().then(function () {\n            return api('POST'",
     "        Promise.resolve().then(function () {\n            return api('POST'", W_UI),
]

# ── Regel: jede angefasste Datei ist gesichert ──────────────────────────────
fehlt = {rel for _, rel, *_ in PROBEN} - set(DATEIEN)
if fehlt:
    print(f"\033[31mABBRUCH:\033[0m nicht gesicherte Dateien in den Proben: {sorted(fehlt)}")
    sys.exit(2)

sichern()
atexit.register(aufraeumen)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

print("\033[1mBasislauf\033[0m")
for cmd in (W, W_UI):
    rc, aus = lauf(cmd)
    bil = [z for z in aus.splitlines() if "Ergebnis:" in z]
    print(f"  {Path(cmd[-1]).name}: {bil[-1].strip() if bil else 'KEINE BILANZ'}")
    if rc != 0 or not bil:
        print("\033[31mABBRUCH:\033[0m Basis nicht gruen – Gegenproben waeren nicht deutbar")
        sys.exit(2)

print(f"\n\033[1m{len(PROBEN)} Gegenproben\033[0m")
beissen, stumm = 0, []
for name, rel, alt, neu, *rest in PROBEN:
    cmd = rest[0] if rest else W
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    if s.count(alt) != 1:
        print(f"  \033[33m⚠\033[0m {name}: SABOTAGE TRIFFT NICHT ({s.count(alt)}x) – Probe unbrauchbar")
        stumm.append(name + " (trifft nicht)")
        continue
    p.write_text(s.replace(alt, neu, 1), encoding="utf-8")
    try:
        gemeldet, info = bewerte(cmd)
    finally:
        zurueck()
    if gemeldet:
        beissen += 1
        print(f"  \033[32m✓\033[0m {name} → {info}")
    else:
        stumm.append(name)
        print(f"  \033[31m✗\033[0m {name} → BEISST NICHT ({info})")

abweichend = [rel for rel in DATEIEN
              if (ROOT / rel).read_bytes() != (ABL / rel.replace("/", "__")).read_bytes()]
print(f"\n\033[1mErgebnis: {beissen}/{len(PROBEN)} Proben beissen\033[0m")
print(f"Arbeitsbaum wiederhergestellt: {'ja' if not abweichend else 'NEIN – ' + str(abweichend)}")
if stumm:
    print("Stumm: " + "; ".join(stumm))
sys.exit(1 if (stumm or abweichend) else 0)
