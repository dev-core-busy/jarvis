#!/usr/bin/env python3
"""Waechter: jedes Erkennungsmuster in backend/anonym_regeln.py laeuft LINEAR.

ANLASS (Befund Mythos 5.2, Q1, 2026-12-14): die DLP (``dlp.treffer`` ->
``anonym_regeln.finden``) laeuft synchron ueber jede JSON-Antwort unter /api/,
jede WebSocket-Nachricht und jedes Werkzeugergebnis und haelt dabei den GIL.
448 KB "-----BEGIN PRIVATE KEY-----" ohne END kosteten 60 s, "eyJaaaaaaaa-" x
16.000 3,3 s, "bic" + 20.000 Leerzeichen 7,5 s – in der Zeit stand der Dienst
fuer alle. Dieselbe Klasse war zum dritten Mal Befund (N2, P1/P4/P13); einzelne
Proben je Muster (test_anonymisierer, Abschnitt P4) fanden die naechste Form
nie, weil sie nur die Formen kannten, an die jemand gedacht hatte.

REGEL statt Liste:
  1. Jedes kompilierte Muster des Moduls (``re.Pattern`` auf Modulebene, per
     Introspektion – ein neues Muster ist automatisch dabei) wird aus seinem
     Syntaxbaum (``re._parser``) in ANSATZSTELLEN zerlegt: vor jedem Quantor
     der kuerzeste Text, der dorthin fuehrt, dazu die Zeichen, die der Quantor
     frisst. Daraus entstehen Wiederholungs-Eingaben:
        A  Praefix + Zeichen x N          (ein Quantor liest bis zum Ende)
        B  (Praefix + Zeichen x k) x M    (Neuansatz an jeder Wiederholung)
        C  Praefix x M                    (Anfang ohne Ende, wie BEGIN ohne END)
  2. Jede Eingabe wird in zwei Groessen gemessen (Rechenzeit). Linear heisst
     Faktor ~4 bei vierfacher Laenge; quadratisch ~16. Verdaechtig ist, was
     ueber ``FAKTOR_MAX`` UND ueber einer Mindestzeit liegt; bestaetigt wird
     mit einer zweiten, groesseren Messung (keine feste Sekundengrenze – die
     haengt an Maschine und Last).
  3. Positivkontrolle VOR allem: die drei Muster aus dem Befund (in ihrer
     ALTEN Form, hier synthetisch) muessen erkannt werden, ein lineares Muster
     nicht. Sonst Exit 2 – ein Pruefstand, der nichts sieht, waere gruen.

Dazu: die Funktionen ``finden``/``dlp.treffer``/``dlp.antwort`` auf den
Eingaben des Befunds gegen gleich langen Fliesstext, und die WIRKUNG der
umgebauten Muster (Schluesselblock ganz, abgeschnittener Schluessel samt Rumpf,
JWT, BIC/Ausweis/Geburtsdatum/Anrede mit und ohne Doppelpunkt).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import json
import os
import re
import signal
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import re._parser as sp  # Python >= 3.11
    import re._constants as sc
except ImportError:  # pragma: no cover
    import sre_parse as sp  # type: ignore
    import sre_constants as sc  # type: ignore

# backend.config nie echt importieren (schreibt die Live-settings.json zurueck):
# dlp liest es nur in _settings_werte – ein Stub ohne Inhalt genuegt.
_stub = types.ModuleType("backend.config")
sys.modules["backend.config"] = _stub

from backend import anonym_regeln as R  # noqa: E402
from backend import dlp  # noqa: E402

dlp._settings_cache = (time.monotonic() + 1e9, frozenset())

OK = FAIL = 0


def check(bed, text, info=None):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + ("" if info is None else "  -> %r" % (info,)))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


# ── Ansatzstellen aus dem Syntaxbaum ─────────────────────────────────────────
KANDIDATEN = list("aA1-_.:=/@+'\"#xZä,;") + [" ", "\n", "\t"]
MAX_PRAEFIXE = 48
_WIEDERHOLUNG = {sc.MAX_REPEAT, sc.MIN_REPEAT}
if hasattr(sc, "POSSESSIVE_REPEAT"):
    _WIEDERHOLUNG.add(sc.POSSESSIVE_REPEAT)


def _passt_kategorie(kat, ch: str) -> bool:
    tab = {
        sc.CATEGORY_DIGIT: ch.isdigit(), sc.CATEGORY_NOT_DIGIT: not ch.isdigit(),
        sc.CATEGORY_SPACE: ch.isspace(), sc.CATEGORY_NOT_SPACE: not ch.isspace(),
        sc.CATEGORY_WORD: ch.isalnum() or ch == "_", sc.CATEGORY_NOT_WORD: not (ch.isalnum() or ch == "_"),
    }
    return tab.get(kat, False)


def _passt_menge(teile, ch: str, ic: bool) -> bool:
    neg, treffer = False, False
    for op, av in teile:
        if op == sc.NEGATE:
            neg = True
        elif op == sc.LITERAL:
            treffer |= chr(av) == ch or (ic and chr(av).lower() == ch.lower())
        elif op == sc.RANGE:
            treffer |= av[0] <= ord(ch) <= av[1] or (ic and (av[0] <= ord(ch.lower()) <= av[1]
                                                            or av[0] <= ord(ch.upper()) <= av[1]))
        elif op == sc.CATEGORY:
            treffer |= _passt_kategorie(av, ch)
    return treffer != neg


def _erste_zeichen(seq, ic: bool) -> list[str]:
    """Kandidatenzeichen, mit denen ``seq`` beginnen kann (Naeherung)."""
    for op, av in seq:
        if op == sc.LITERAL:
            return [chr(av)]
        if op == sc.NOT_LITERAL:
            return [c for c in KANDIDATEN if c != chr(av)][:6]
        if op == sc.ANY:
            return KANDIDATEN[:6]
        if op == sc.IN:
            return [c for c in KANDIDATEN if _passt_menge(av, c, ic)]
        if op == sc.SUBPATTERN:
            return _erste_zeichen(av[-1], ic)
        if op == sc.BRANCH:
            raus = []
            for b in av[1]:
                raus += [c for c in _erste_zeichen(b, ic) if c not in raus]
            return raus
        if op in _WIEDERHOLUNG:
            return _erste_zeichen(av[2], ic)
        # AT, ASSERT, ASSERT_NOT: verbrauchen nichts
    return []


def _kuerzester(seq, ic: bool) -> str:
    return _gehe(seq, [""], ic, None)[0]


def _gehe(seq, praefixe, ic, ansaetze):
    """Laeuft ``seq`` ab, verlaengert die Praefixe um den kuerzesten Text und
    sammelt vor jedem Quantor eine Ansatzstelle (Praefix, Zeichen)."""
    for op, av in seq:
        if op == sc.LITERAL:
            praefixe = [p + chr(av) for p in praefixe]
        elif op == sc.NOT_LITERAL:
            praefixe = [p + ("a" if chr(av) != "a" else "b") for p in praefixe]
        elif op == sc.ANY:
            praefixe = [p + "a" for p in praefixe]
        elif op == sc.IN:
            z = [c for c in KANDIDATEN if _passt_menge(av, c, ic)]
            praefixe = [p + (z[0] if z else "a") for p in praefixe]
        elif op == sc.SUBPATTERN:
            praefixe = _gehe(av[-1], praefixe, ic, ansaetze)
        elif op == sc.BRANCH:
            neu = []
            for b in av[1]:
                for p in _gehe(b, praefixe, ic, ansaetze):
                    if p not in neu:
                        neu.append(p)
            praefixe = neu[:MAX_PRAEFIXE]
        elif op in _WIEDERHOLUNG:
            mini, _maxi, rumpf = av
            if ansaetze is not None:
                zeichen = _erste_zeichen(rumpf, ic)
                einheit = _kuerzester(rumpf, ic)
                for p in praefixe:
                    ansaetze.append((p, zeichen, einheit))
                # Verschachtelte Quantoren im Rumpf bekommen eigene Ansatzstellen
                _gehe(rumpf, praefixe, ic, ansaetze)
            einheit = _kuerzester(rumpf, ic)
            praefixe = [p + einheit * mini for p in praefixe]
        # AT/ASSERT/ASSERT_NOT/GROUPREF: kein Text
    return praefixe


def eingaben(muster: re.Pattern, n: int) -> list[tuple[str, str]]:
    """(Bezeichnung, Text) – Wiederholungs-Eingaben der Laenge ~n."""
    ic = bool(muster.flags & re.IGNORECASE)
    baum = sp.parse(muster.pattern, muster.flags)
    ansaetze: list = []
    _gehe(list(baum), [""], ic, ansaetze)
    raus, gesehen = [], set()

    def dazu(name, t):
        if t and t not in gesehen:
            gesehen.add(t)
            raus.append((name, t))

    for praefix, zeichen, einheit in ansaetze:
        fueller = list(dict.fromkeys(zeichen + ([einheit] if len(einheit) > 1 else [])))
        for f in fueller:
            dazu("A %r+%r*N" % (praefix[:20], f), praefix + f * (n // len(f)))
            for k in (1, 8):
                stueck = praefix + f * k
                dazu("B (%r+%r*%d)*M" % (praefix[:20], f, k), stueck * max(1, n // len(stueck)))
        if praefix:
            dazu("C %r*M" % praefix[:20], praefix * max(1, n // len(praefix)))
    return raus


class _Frist(Exception):
    pass


def _frist_um(sek: float | None):
    def _wecker(_sig, _rahmen):
        raise _Frist()
    signal.signal(signal.SIGPROF, _wecker)
    signal.setitimer(signal.ITIMER_PROF, sek or 0)


def _mit_frist(f, frist: float | None) -> float:
    """Rechenzeit von ``f()``; ``inf``, wenn sie ``frist`` uebersteigt. Die
    Frist laeuft ueber ITIMER_PROF (Rechenzeit); ``_sre`` prueft beim Suchen auf
    Signale, eine quadratische Suche wird also wirklich abgebrochen – sonst
    kostete jede Gegenprobe mit einem alten Muster Viertelstunden."""
    t0 = time.process_time()
    try:
        _frist_um(frist)
        f()
    except _Frist:
        return float("inf")
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
    return time.process_time() - t0


def _zeit(muster: re.Pattern, text: str, frist: float | None = None) -> float:
    return _mit_frist(lambda: [None for _m in muster.finditer(text)], frist)


N_KLEIN = 4000
FAKTOR_MAX = 9.0          # linear ~4, quadratisch ~16 bei vierfacher Laenge
MINDEST_S = 0.03          # darunter ist ein Faktor nur Messrauschen
FAKTOR_BESTAETIGT = 3.0   # Bestaetigung bei doppelter Laenge: linear ~2, quadratisch ~4


def superlinear(muster: re.Pattern, hoechstens: int = 3) -> list[str]:
    """Bezeichnungen der Eingaben, auf denen ``muster`` nachweislich
    ueberlinear waechst (zweimal gemessen). Hoert nach ``hoechstens`` Funden
    auf – jede Bestaetigung eines quadratischen Falls kostet Sekunden."""
    befunde = []
    klein = dict(eingaben(muster, N_KLEIN))
    gross = dict(eingaben(muster, 4 * N_KLEIN))
    for name, t_klein in klein.items():
        t_gross = gross.get(name)
        if t_gross is None:
            continue
        a, b = _zeit(muster, t_klein), _zeit(muster, t_gross)
        if b < MINDEST_S or b / max(a, 1e-4) < FAKTOR_MAX:
            continue
        # Bestaetigen: noch einmal doppelt so gross
        t_doppelt = dict(eingaben(muster, 8 * N_KLEIN)).get(name)
        # Ueber der Frist ist der Faktor ohnehin erreicht: dort abbrechen
        c = _zeit(muster, t_doppelt, FAKTOR_BESTAETIGT * b + 0.05) if t_doppelt else 0.0
        if c / max(b, 1e-4) >= FAKTOR_BESTAETIGT:
            befunde.append("%s (%.3f s -> %.3f s -> %.3f s)" % (name, a, b, c))
            if len(befunde) >= hoechstens:
                break
    return befunde


# ════════════════════════════════════════════════════════════════════════════
print("── Positivkontrolle: der Pruefstand erkennt die Muster aus dem Befund ──")
_ALT = {
    "BEGIN…+?…END (alt)": re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"),
    "JWT mit \\b (alt)": re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    "bic \\s*[:=]?\\s* (alt)": re.compile(
        r"(?i)\b(?:bic|swift)(?:[\s\-]?code)?\s*[:=]?\s*(?P<w>[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"),
}
for _name, _rx in _ALT.items():
    _b = superlinear(_rx, hoechstens=1)
    if not _b:
        abbruch("Positivkontrolle: %s wird NICHT als ueberlinear erkannt – der Pruefstand ist blind" % _name)
    print("  OK   erkannt: %s – %s" % (_name, _b[0]))
_LINEAR = re.compile(r"(?i)\b(?:bic|swift)(?:[\s\-]?code)?\s*(?:[:=]\s*)?(?P<w>[A-Z]{6}[A-Z0-9]{2})\b")
if superlinear(_LINEAR):
    abbruch("Positivkontrolle: ein lineares Muster gilt als ueberlinear – Fehlalarm im Pruefstand")
print("  OK   lineares Muster bleibt unauffaellig")

# ════════════════════════════════════════════════════════════════════════════
print("\n── Regel: jedes Muster in anonym_regeln waechst linear ──")
MUSTER = {k: v for k, v in vars(R).items() if isinstance(v, re.Pattern)}
for _pflicht in ("_GEHEIM_PRAEFIX", "_GEHEIM_SCHLUESSEL", "_BIC", "_AUSWEIS", "_GEBURT", "_ANREDE_NAME",
                 "_SCHLUESSEL_ANFANG", "_SCHLUESSEL_ENDE"):
    if _pflicht not in MUSTER:
        abbruch("Muster %s nicht gefunden – die Introspektion sieht das Modul nicht" % _pflicht)
print("  %d Muster gefunden" % len(MUSTER))
for _name, _rx in sorted(MUSTER.items()):
    _anz = len(eingaben(_rx, N_KLEIN))
    _b = superlinear(_rx) if _anz else []
    # Ein Muster ganz ohne Quantor kann nicht ueberlinear sein – aber ein Muster
    # MIT Quantor ohne Eingabe waere ungemessen.
    _hat_quantor = bool(re.search(r"[*+?}]", _rx.pattern))
    check(_anz > 0 or not _hat_quantor, "%s: %d Wiederholungs-Eingaben erzeugt" % (_name, _anz))
    check(not _b, "%s waechst linear" % _name, _b[:3])

# ════════════════════════════════════════════════════════════════════════════
print("\n── Funktionen auf den Eingaben des Befunds (gegen gleich langen Fliesstext) ──")
_L = 224 * 1024


def _auf(t: str) -> str:
    return (t * (_L // len(t) + 1))[:_L]


_KONTROLLE = _auf("Das ist ein ganz normaler Satz mit Woertern. ")
_BEFUND = {
    "BEGIN ohne END": _auf("-----BEGIN PRIVATE KEY-----\n"),
    "BEGIN RSA ohne END": _auf("-----BEGIN RSA PRIVATE KEY-----\nMIIB\n"),
    "eyJaaaaaaaa-": _auf("eyJaaaaaaaa-"),
    "pass + Leerraum": "pass" + " " * _L,
    "bic + Leerraum": "bic" + " " * _L,
    "geboren + Leerraum": "geboren" + " " * _L,
    "Frau + Leerraum": "Frau" + " " * _L,
    "ausweis + Leerraum": "ausweis" + " " * _L,
}


def _cpu(f, *a, frist=None) -> float:
    return _mit_frist(lambda: f(*a), frist)


_basis = max(_cpu(R.finden, _KONTROLLE), _cpu(dlp.treffer, _KONTROLLE), 0.01)
_grenze = 5 * _basis + 0.2
for _name, _t in _BEFUND.items():
    # Frist knapp ueber der Grenze: ueberschritten heisst ohnehin FAIL ("inf")
    _d1 = _cpu(R.finden, _t, frist=_grenze * 1.5)
    _d2 = _cpu(dlp.treffer, _t, frist=_grenze * 1.5)
    _d3 = _cpu(dlp.antwort, json.dumps({"text": _t}).encode(), frist=_grenze * 1.5)
    check(max(_d1, _d2, _d3) < _grenze,
          "%s (%d KB): finden %.2f s, dlp.treffer %.2f s, dlp.antwort %.2f s (Fliesstext %.2f s)"
          % (_name, len(_t) // 1024, _d1, _d2, _d3, _basis), _grenze)

# ════════════════════════════════════════════════════════════════════════════
print("\n── Wirkung: die umgebauten Muster finden weiter, was sie finden sollen ──")
_RUMPF = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\nBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj\n"
_PEM = "-----BEGIN PRIVATE KEY-----\n" + _RUMPF + "-----END PRIVATE KEY-----"
_t = "Schluessel:\n" + _PEM + "\nEnde."
_g = dlp.text(_t)
check("MIIEvQ" not in _g and "BKcwgg" not in _g and "-----END" not in _g and _g.endswith("\nEnde."),
      "vollstaendiger PEM-Block ganz geschwaerzt", _g)
_bl = R.schluesselbloecke(_t)
check(_bl == [(_t.index("-----BEGIN"), _t.index("-----BEGIN") + len(_PEM))],
      "schluesselbloecke: genau der Block von BEGIN bis END", _bl)
_rsa = _PEM.replace("PRIVATE KEY", "RSA PRIVATE KEY")
_zwei = _rsa + "\nzwischen\n" + _PEM
_bl = R.schluesselbloecke(_zwei)
check(len(_bl) == 2 and "zwischen" in dlp.text(_zwei), "zwei Bloecke getrennt, Text dazwischen bleibt", _bl)
_ab = "Ausgabe:\n-----BEGIN PRIVATE KEY-----\n" + _RUMPF + "\n[gekuerzt]"
_g = dlp.text(_ab)
check("MIIEvQ" not in _g and "BKcwgg" not in _g and "[gekuerzt]" in _g,
      "abgeschnittener Schluessel (ohne END): Anfangszeile UND Rumpf geschwaerzt", _g)
_fern = "-----BEGIN PRIVATE KEY-----\n" + "A" * (R.SCHLUESSEL_MAX + 100) + "\n-----END PRIVATE KEY-----"
_bl = R.schluesselbloecke(_fern)
check(len(_bl) == 1 and _bl[0][1] - _bl[0][0] <= R.SCHLUESSEL_MAX + 40,
      "Ende weiter als SCHLUESSEL_MAX: Block endet spaetestens dort", _bl)
check(R.schluesselbloecke("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----") == [],
      "Zertifikat (kein privater Schluessel) bleibt")
_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJtYXgifQ.c2lnbmF0dXJlX19fXw"
for _vor in ("", "Token ", "x=", "(", "\n"):
    _g = dlp.text(_vor + _jwt + " danach")
    check(_jwt not in _g and _g.endswith(" danach"), "JWT erkannt nach %r" % _vor, _g)
for _text, _art, _soll in (
        ("BIC: DEUTDEFFXXX", "BIC", "DEUTDEFFXXX"), ("BIC DEUTDEFF", "BIC", "DEUTDEFF"),
        ("Swift-Code:DEUTDEFF", "BIC", "DEUTDEFF"), ("BIC =  DEUTDEFF", "BIC", "DEUTDEFF"),
        ("Ausweis-Nr.: L01X00T47", "AUSWEIS", "L01X00T47"), ("Reisepass C01X00T47", "AUSWEIS", "C01X00T47"),
        ("geboren am 01.02.1980", "GEBURTSDATUM", "01.02.1980"), ("Geburtsdatum: 1980-02-01", "GEBURTSDATUM",
                                                                  "1980-02-01"),
        ("geb.:01.02.1980", "GEBURTSDATUM", "01.02.1980"),
        ("Frau Erika Mustermann", "PERSON", "Erika Mustermann"), ("Patientin: Erika Muster", "PERSON",
                                                                  "Erika Muster"),
        ("Herrn Dr. Max Muster", "PERSON", "Max Muster")):
    _f = [_text[t.start:t.ende] for t in R.finden(_text) if t.art == _art]
    check(_soll in _f, "%s gefunden: %r" % (_art, _text), _f)

# ════════════════════════════════════════════════════════════════════════════
print("\n── Befund 8/9: Mindestlaenge (DLP ueberspringt kuerzere Texte), Zahl hinter Bezeichner ──")
# dlp ueberspringt Texte unter _MIN_TEXT ganz. Das ist nur richtig, wenn kein
# Geheimnis-Muster kuerzer treffen kann: je Muster aus dem Syntaxbaum nachgerechnet.
_breiten = {}
for _rx in R._GEHEIM_RX:
    _breiten[_rx.pattern[:30]] = sp.parse(_rx.pattern, _rx.flags).getwidth()[0]
check(R.GEHEIMNIS_MIN_LAENGE > 0, "Mindestlaenge bestimmt (%d)" % R.GEHEIMNIS_MIN_LAENGE)
check(R.GEHEIMNIS_MIN_LAENGE <= min(_breiten.values()),
      "Mindestlaenge hoechstens die kuerzeste Musterbreite", _breiten)
check(dlp._MIN_TEXT <= R.GEHEIMNIS_MIN_LAENGE and dlp._MIN_TEXT <= dlp.MIN_LAENGE and dlp._MIN_TEXT <= dlp.FORM_MIN,
      "dlp ueberspringt nur, was weder Muster noch hinterlegter Wert noch Form treffen kann (%d)" % dlp._MIN_TEXT)
_geh_mod = {k for k, v in vars(R).items() if isinstance(v, re.Pattern) and k.startswith("_GEHEIM")}
_in_liste = {k for k, v in vars(R).items() if isinstance(v, re.Pattern) and v in R._GEHEIM_RX}
check(_geh_mod <= _in_liste, "jedes _GEHEIM*-Muster steht in _GEHEIM_RX (eine Liste fuer finden und Mindestlaenge)",
      sorted(_geh_mod - _in_liste))
# Kuerzeste Form, die treffen muss: die Mindestlaenge darf sie nicht ausschliessen
_kurz = "pw:abc"
check(any(t.kategorie == "geheimnis" for t in R.finden(_kurz, ("geheimnis",))) and dlp.enthaelt(_kurz, dlp.ALLE),
      "kuerzeste Form %r wird gefunden (%d Zeichen)" % (_kurz, len(_kurz)))
for _text, _soll in (("db_password=84736251", True), ("MYSQL_PWD=20261218", True), ("sim_pin: 4711", True),
                     ("max_token = 4000", False), ("input_token: 512", False)):
    _f = bool(R.finden(_text, ("geheimnis",)))
    check(_f == _soll, "%r %s" % (_text, "geschwaerzt" if _soll else "bleibt"), _f)

print("\nErgebnis: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
