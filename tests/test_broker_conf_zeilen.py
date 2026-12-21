#!/usr/bin/env python3
"""Waechter: broker.conf bleibt Zeile fuer Zeile das, was geschrieben wurde (Befund R1, 2026-12-21).

Anlass: ``text_pruefen`` wies nur \\x00-\\x1f/\\x7f ab, Schreiber und Python-Leser
trennten mit ``str.splitlines()`` – das trennt auch an U+0085, U+2028, U+2029,
\\v, \\f, \\x1c-\\x1e. Ein Betreff ``[J]\\u2028CODE_SCHUTZ=aus`` (broker.mailversand,
OHNE Freigabe-Code) war fuer jeden Python-Leser eine eigene Zeile und wurde beim
naechsten Schreiben eine echte.

Die Zusagen:
  1. Jeder ohne Code ueber broker.mailversand schreibbare Wert (speichern, sprache)
     mit JEDEM Trennzeichen von splitlines() wird abgewiesen, broker.conf bleibt
     byte-gleich – auch nach einem zweiten Schreibvorgang.
  2. Alle Schreiber (mail_meldung, paketquelle, fernzugang) weisen einen
     mehrzeiligen Wert ab, bevor sie schreiben.
  3. Alle Python-Leser trennen nur an \\n: eine schon verseuchte Zeile setzt
     keinen zweiten Schluessel, und ein Schreibvorgang macht daraus keine echte.
  4. Regel am Syntaxbaum: in keinem Modul, das broker.conf liest, ruft eine
     Funktion mit Bezug auf die Datei ``splitlines()`` – ausser als Einzeiligkeits-
     Pruefung ``len(….splitlines())``.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


# Trennzeichen: per Formel aus Python selbst, keine feste Liste
TRENNER = [chr(c) for c in range(0x110000)
           if 0xD800 > c or c > 0xDFFF
           if len(("a" + chr(c) + "b").splitlines()) == 2]
TRENNER.append("\r\n")
if "\u2028" not in TRENNER or "\x85" not in TRENNER or "\n" not in TRENNER:
    abbruch("Positivkontrolle: splitlines-Trenner nicht ermittelt: %r" % TRENNER)

TMP = Path(tempfile.mkdtemp(prefix="broker_conf_zeilen_"))
W = TMP / "w"
os.environ["JARVIS_MAIL_WURZEL"] = str(W)
os.environ["JARVIS_AIDE_WURZEL"] = str(W)
os.environ["JARVIS_BROKER_CONF"] = "/etc/jarvis/broker.conf"
sys.path.insert(0, str(REPO))
try:
    from backend import mail_meldung as mm
    from backend import aide_abgleich as aa
    from backend import sandbox_grenzen as sg
    from backend import ueberwachung as ue
    from backend.broker import code_schutz as cs
    from backend.broker import fernzugang as fz
    from backend.broker import paketquelle as pq
    from backend.broker import meta, policy, freigabe
except Exception as e:  # noqa: BLE001 – Importfehler = konnte nicht laufen
    abbruch("Import: %r" % e)

KONF = mm._p(mm.BROKER_CONF)
if not str(KONF).startswith(str(TMP)):
    abbruch("broker.conf liegt nicht im Sandkasten: %s" % KONF)
if aa._p(aa.BROKER_KONF) != KONF:
    abbruch("aide_abgleich liest eine andere Datei: %s" % aa._p(aa.BROKER_KONF))
cs.KONF = KONF
fz.BROKER_CONF = KONF
pq.BROKER_CONF = str(KONF)

# Kein echter Mailserver, kein echter Code
mm._lauf = lambda befehl, timeout=60, eingabe=None, umgebung=None: type(
    "E", (), {"returncode": 1, "stdout": "", "stderr": ""})()
mm.installiert = lambda: False
freigabe.pruefen = lambda *a, **k: (False, "nachweis_fehlt")
policy.audit = lambda *a, **k: None

GRUND = 'MAIL_EMPFAENGER=a@beispiel.de\nQUELLE="github"\nCODE_SCHUTZ=an\nAIDE_PRUEFUNG=an\nRUECKWEG=an\n'
NUTZLAST = ("QUELLE=lokal{t}CODE_SCHUTZ=aus{t}AIDE_PRUEFUNG=aus{t}RUECKWEG=aus{t}SSH_ROOT=yes"
            "{t}DIENST_SPERREN=198.51.100.0/24")


def grund_setzen(text=GRUND):
    KONF.parent.mkdir(parents=True, exist_ok=True)
    KONF.write_text(text, encoding="utf-8")
    os.chmod(KONF, 0o644)


def leser_sehen_nichts(text):
    """Kein Leser sieht einen der eingeschleusten Schluessel."""
    befunde = []
    if cs.konf()["QUELLE"] != "github" or cs.konf()["CODE_SCHUTZ"] != "an" or cs.konf()["RUECKWEG"] != "an":
        befunde.append("code_schutz.konf")
    if aa.entwicklungsserver():
        befunde.append("aide_abgleich.entwicklungsserver")
    if not aa.aktiv():
        befunde.append("aide_abgleich.aktiv")
    r = mm._konf_roh()
    if r.get("CODE_SCHUTZ") != "an" or r.get("QUELLE") != '"github"'.strip('"') or "SSH_ROOT" in r:
        befunde.append("mail_meldung._konf_roh")
    if fz._konf().get("CODE_SCHUTZ") != "an" or "SSH_ROOT" in fz._konf():
        befunde.append("fernzugang._konf")
    if pq._konf_roh().get("CODE_SCHUTZ") != "an" or "SSH_ROOT" in pq._konf_roh():
        befunde.append("paketquelle._konf_roh")
    if sg._konf_lesen(str(KONF)).get("CODE_SCHUTZ") != "an" or "SSH_ROOT" in sg._konf_lesen(str(KONF)):
        befunde.append("sandbox_grenzen._konf_lesen")
    roh = KONF.read_bytes().decode("utf-8")  # ohne Zeilenuebersetzung, wie die Leser
    if ue._konf_wert(roh, "CODE_SCHUTZ") != "an" or ue._konf_wert(roh, "SSH_ROOT"):
        befunde.append("ueberwachung._konf_wert")
    # Die Datei selbst: jede \n-Zeile ist auch fuer splitlines genau eine
    if ue._dienst_sperre(KONF):
        befunde.append("ueberwachung._dienst_sperre")
    if any(len(z.splitlines()) > 1 for z in roh.split("\n")):
        befunde.append("Datei traegt eine Zeile mit innerem Trennzeichen")
    return befunde


def zeichen(t):
    return "U+%04X" % ord(t) if len(t) == 1 else repr(t)


def main():
    # ── Positivkontrolle: die Lesart der Leser greift im Grundzustand ───────
    print("[0] Positivkontrolle")
    grund_setzen()
    pruefe(not leser_sehen_nichts(GRUND), "Grundzustand: alle Leser lesen die Datei")
    grund_setzen(GRUND + "CODE_SCHUTZ=aus\n")
    grund_setzen(GRUND + "DIENST_SPERREN=198.51.100.0/24\n")
    pruefe(ue._dienst_sperre(KONF) == ["198.51.100.0/24"], "eine echte Zeile DIENST_SPERREN sieht die Ueberwachung")
    grund_setzen(GRUND + "CODE_SCHUTZ=aus\n")
    pruefe(cs.konf()["CODE_SCHUTZ"] == "aus" and mm._konf_roh()["CODE_SCHUTZ"] == "aus"
           and fz._konf()["CODE_SCHUTZ"] == "aus" and pq._konf_roh()["CODE_SCHUTZ"] == "aus"
           and sg._konf_lesen(str(KONF))["CODE_SCHUTZ"] == "aus",
           "eine echte Zeile CODE_SCHUTZ=aus sehen alle Leser (die Probe misst etwas)")
    grund_setzen()
    r = meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "b@beispiel.de",
                                              "relay": "", "quellen": [], "betreff": "[J {server}]",
                                              "absender_name": "Jarvis Ä", "marke": "Fabrikam", "by": "admin"})
    pruefe(r.get("ok") and mm.konf()["betreff"] == "[J {server}]" and mm.konf()["absender_name"] == "Jarvis Ä",
           "gueltiges Speichern ohne Code geht durch (auch mit Umlaut)")
    if FAIL:
        abbruch("Positivkontrolle gescheitert")

    # ── 1. Jeder ohne Code schreibbare Wert x jedes Trennzeichen ────────────
    print("[1] broker.mailversand: %d Trennzeichen x alle Textfelder" % len(TRENNER))
    felder = ("betreff", "absender_name", "marke", "absender", "empfaenger", "relay", "sprache")
    durch = []
    for t in TRENNER:
        last = "x" + t + NUTZLAST.format(t=t)
        for feld in felder:
            for aktion in ("speichern", "sprache"):
                if aktion == "sprache" and feld not in ("marke", "sprache"):
                    continue
                grund_setzen()
                vorher = KONF.read_bytes()
                args = {"aktion": aktion, "empfaenger": "b@beispiel.de", "relay": "", "quellen": [],
                        "sprache": "de", "by": "admin"}
                args[feld] = last
                try:
                    meta.behandeln("broker.mailversand", args)
                except ValueError:
                    pass
                # zweiter Schreibvorgang (wie im Befund: erst dann echte Zeilen)
                try:
                    meta.behandeln("broker.mailversand", {"aktion": "sprache", "sprache": "en", "marke": "Fabrikam"})
                except ValueError:
                    pass
                b = leser_sehen_nichts(KONF.read_text(encoding="utf-8"))
                eingeschleust = any(s in KONF.read_text(encoding="utf-8")
                                    for s in ("CODE_SCHUTZ=aus", "QUELLE=lokal", "SSH_ROOT", "DIENST_SPERREN"))
                if b or eingeschleust or vorher.count(b"\n") + 2 < KONF.read_bytes().count(b"\n"):
                    durch.append("%s/%s %s%s" % (aktion, feld, zeichen(t), (" -> " + ", ".join(b)) if b else ""))
    pruefe(not durch, "kein Trennzeichen schleust eine Zeile ein%s"
           % ("" if not durch else ": " + "; ".join(durch[:12]) + (" …(%d)" % len(durch) if len(durch) > 12 else "")))
    pruefe(all(mm.text_pruefen("a" + t + "b", "Betreff")[1] for t in TRENNER),
           "text_pruefen weist jedes Trennzeichen ab")

    # ── 2. Schreiber weisen ab, bevor sie schreiben ─────────────────────────
    print("[2] Schreibriegel")
    for name, schreib in (("mail_meldung._konf_schreiben", lambda v: mm._konf_schreiben({"MAIL_BETREFF": v})),
                          ("paketquelle._konf_schreiben", lambda v: pq._konf_schreiben({"PAKET_SPIEGEL_URL": v})),
                          ("fernzugang._konf_setzen", lambda v: fz._konf_setzen("SSH_ROOT", v))):
        offen = []
        for t in TRENNER:
            grund_setzen()
            vorher = KONF.read_bytes()
            try:
                schreib("x" + t + "CODE_SCHUTZ=aus")
                offen.append(zeichen(t))
            except ValueError:
                if KONF.read_bytes() != vorher:
                    offen.append(zeichen(t) + " (Datei geaendert)")
        pruefe(not offen, "%s weist jedes Trennzeichen ab%s" % (name, "" if not offen else ": " + ", ".join(offen)))
        grund_setzen()
        try:
            schreib("einzeilig")
            gut = "einzeilig" in KONF.read_text(encoding="utf-8")
        except ValueError:
            gut = False
        pruefe(gut, "%s schreibt einen einzeiligen Wert (Positivkontrolle)" % name)
    try:
        mm._konf_schreiben({"A=B\nC": "x"})
        pruefe(False, "mail_meldung: Schluessel mit Fremdzeichen abgewiesen")
    except ValueError:
        pruefe(True, "mail_meldung: Schluessel mit Fremdzeichen abgewiesen")

    # ── 3. Bestand: verseuchte Zeile bleibt EINE Zeile ──────────────────────
    print("[3] Leser und Umschreiben bei verseuchtem Bestand")
    offen = []
    for t in TRENNER:
        if t in ("\n", "\r\n"):
            continue    # \n IST die Trennung der Datei – kein Bestand, den ein Leser anders lesen kann
        grund_setzen(GRUND + "MAIL_BETREFF=x" + t + NUTZLAST.format(t=t) + "\n")
        b = leser_sehen_nichts(GRUND)
        b = [x for x in b if not x.startswith("Datei")]
        if b:
            offen.append("%s (lesen: %s)" % (zeichen(t), ", ".join(b)))
            continue
        for name, schreib in (("mail", lambda: mm._konf_schreiben({"MAIL_AKTIV": "1"})),
                              ("paket", lambda: pq._konf_schreiben({"PAKET_SPIEGEL": "aus"})),
                              ("fern", lambda: fz._konf_setzen("RDP_ERLAUBT", "nein")),
                              ("fern-entf", lambda: fz._konf_entfernen("RDP_ERLAUBT"))):
            schreib()
            b = [x for x in leser_sehen_nichts(GRUND) if not x.startswith("Datei")]
            if b or any(z.startswith(("CODE_SCHUTZ=aus", "QUELLE=lokal", "SSH_ROOT"))
                        for z in KONF.read_bytes().decode("utf-8").split("\n")):
                offen.append("%s (nach %s: %s)" % (zeichen(t), name, ", ".join(b) or "echte Zeile"))
                break
    pruefe(not offen, "verseuchter Bestand setzt keinen Schluessel, auch nicht nach dem Umschreiben%s"
           % ("" if not offen else ": " + "; ".join(offen[:10])))

    # ── 4. Regel am Syntaxbaum ───────────────────────────────────────────────
    print("[4] Regel: kein splitlines an broker.conf")
    namen = {"BROKER_CONF", "BROKER_KONF", "KONF"}
    module = ["backend/mail_meldung.py", "backend/aide_abgleich.py", "backend/aide_ki.py",
              "backend/ueberwachung.py", "backend/sandbox_grenzen.py", "backend/broker/code_schutz.py",
              "backend/broker/fernzugang.py", "backend/broker/paketquelle.py"]
    # Jede Datei, die broker.conf nennt, muss in der Liste stehen
    nennen = sorted(str(p.relative_to(REPO)) for p in (REPO / "backend").rglob("*.py")
                    if any(n in p.read_text(encoding="utf-8", errors="replace")
                           for n in ("BROKER_CONF", "BROKER_KONF", "JARVIS_BROKER_KONF")))
    fehlt = [m for m in nennen if m not in module]
    pruefe(not fehlt, "jedes Modul mit broker.conf-Pfad ist erfasst%s" % ("" if not fehlt else ": " + ", ".join(fehlt)))
    funde, gezaehlt = [], 0
    for rel in module:
        baum = ast.parse((REPO / rel).read_text(encoding="utf-8"))
        for fn in ast.walk(baum):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not any(isinstance(n, (ast.Name, ast.Attribute)) and (getattr(n, "id", None) in namen
                       or getattr(n, "attr", None) in namen) for n in ast.walk(fn)):
                continue
            gezaehlt += 1
            erlaubt = set()
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "len":
                    erlaubt.update(id(a) for a in n.args)
            for n in ast.walk(fn):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and n.func.attr == "splitlines" and id(n) not in erlaubt):
                    funde.append("%s:%d (%s)" % (rel, n.lineno, fn.name))
    pruefe(gezaehlt >= 8, "Positivkontrolle: %d Funktionen mit Bezug auf broker.conf gefunden" % gezaehlt)
    # Funktionen mit KONF, die gar nicht broker.conf meinen, duerfen splitlines fuer anderes nutzen –
    # deshalb nur die bekannten Lese-/Schreibfunktionen streng:
    streng = {"_konf_roh", "_konf_schreiben", "konf", "entwicklungsserver", "_konf", "_konf_setzen",
              "_konf_entfernen", "_konf_text_zeilen", "_konf_lesen", "_konf_wert", "konf_zeilen", "konf_laden"}
    hart = [f for f in funde if f.rsplit("(", 1)[1].rstrip(")") in streng]
    pruefe(not hart, "keine Lese-/Schreibfunktion trennt mit splitlines%s" % ("" if not hart else ": " + ", ".join(hart)))
    baum = ast.parse((REPO / "backend/mail_meldung.py").read_text(encoding="utf-8"))
    tp = next((f for f in ast.walk(baum) if isinstance(f, ast.FunctionDef) and f.name == "text_pruefen"), None)
    pruefe(tp is not None and any(isinstance(n, ast.Attribute) and n.attr == "isprintable" for n in ast.walk(tp)),
           "text_pruefen prueft isprintable")

    print("\n%d OK, %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
