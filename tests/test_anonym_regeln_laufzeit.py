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
     ueber ``SICHTUNG`` UND ueber einer Mindestzeit liegt; entschieden wird mit
     Minima aus Wiederholungen gegen ``FAKTOR_MAX`` (``ueberlinear``) – keine
     feste Sekundengrenze, die haengt an Maschine und Last (2026-12-20: die
     quadratische Sabotage in ``schluesselbloecke`` blieb unter Last stumm).
  3. Positivkontrolle VOR allem: die drei Muster aus dem Befund (in ihrer
     ALTEN Form, hier synthetisch) muessen erkannt werden, ein lineares Muster
     nicht. Sonst Exit 2 – ein Pruefstand, der nichts sieht, waere gruen.

Dazu: dieselbe Wachstumsmessung fuer jede Text-Funktion des Moduls (per
Introspektion) und ``dlp.treffer``/``dlp.antwort`` auf den Eingaben des
Befunds und auf Tabellen, mit eigener Positivkontrolle, und die WIRKUNG der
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


# Der Wecker wirft nur, solange eine Messung "scharf" ist. Python fuehrt den
# Signal-Handler erst am naechsten Bytecode aus: ein Signal, das kurz vor dem
# Ende von f() faellig wird, warf sonst im ``finally`` oder erst NACH der
# Messung beim Aufrufer – der Waechter brach dann ohne Bilanz ab (gesehen
# 2026-12-20 in der Gegenprobe, seit die Nachmessung mit knappen Fristen misst).
_SCHARF = False


def _wecker(_sig, _rahmen):
    if _SCHARF:
        raise _Frist()


def _frist_um(sek: float | None):
    signal.signal(signal.SIGPROF, _wecker)
    signal.setitimer(signal.ITIMER_PROF, sek or 0)


def _mit_frist(f, frist: float | None) -> float:
    """Rechenzeit von ``f()``; ``inf``, wenn sie ``frist`` uebersteigt. Die
    Frist laeuft ueber ITIMER_PROF (Rechenzeit); ``_sre`` prueft beim Suchen auf
    Signale, eine quadratische Suche wird also wirklich abgebrochen – sonst
    kostete jede Gegenprobe mit einem alten Muster Viertelstunden.

    Gemessen wird mit ``thread_time``, NICHT ``process_time`` (2026-12-20):
    solange ein ITIMER_PROF scharf ist, liefert der Kernel die Prozess-
    Rechenzeit aus dem Sammelzaehler der Prozessgruppe, der nur je Zeittakt
    (4 ms) nachgefuehrt wird – gemessen 4,0 ms statt 4,2 ms, im Waechter auch
    0,000 s fuer eine 4-ms-Suche. Eine Nachmessung mit Frist bekam so ein
    falsches Minimum und meldete ein lineares Muster als quadratisch. Die
    Thread-Uhr bleibt auch mit Zeitgeber genau (Test ist einfaedig)."""
    global _SCHARF
    t0 = time.thread_time()
    try:
        try:
            _SCHARF = True
            _frist_um(frist)
            f()
        finally:
            # Ein hier noch geworfenes _Frist faengt der aeussere Block.
            _SCHARF = False
            signal.setitimer(signal.ITIMER_PROF, 0)
    except _Frist:
        _SCHARF = False
        return float("inf")
    return time.thread_time() - t0


N_KLEIN = 4000
# Lastfest (2026-12-20): unter Last (Lastmittel ~ Kernzahl) blaeht sich auch die
# RECHENZEIT auf (geteilte Kerne/Caches, Taktwechsel) und schwankt je Messung.
# Eine Messung gegen eine feste Grenze (frueher "5 x Fliesstext + 0,2 s") wurde
# dann stumm: die quadratische Sabotage in ``schluesselbloecke`` lag bei 1,44 s
# unter 1,51 s. Deshalb zaehlt hier nur noch das WACHSTUM (Verhaeltnis zweier
# Laengen derselben Eingabe, dieselbe Last wirkt auf beide), und jede Seite des
# Verhaeltnisses, die ueber Befund oder Entwarnung entscheidet, ist ein MINIMUM
# aus Wiederholungen – Last macht eine Messung nur langsamer, nie schneller.
FAKTOR_MAX = 8.0          # bei vierfacher Laenge: linear ~4, quadratisch ~16 (Exponent 1,5)
SICHTUNG = 5.0            # Vorfilter (eine Messung je Seite); nur darueber wird nachgemessen
MINDEST_S = 0.02          # darunter ist ein Faktor nur Messrauschen
WDH = 4                   # Messrunden (klein + gross abwechselnd) in der Nachmessung


def ueberlinear(klein, gross, mindest: float = MINDEST_S, faktor: float = FAKTOR_MAX,
                deckel: float | None = None) -> tuple:
    """(Befund, t_klein, t_gross) fuer zwei Aufrufe derselben Eingabe in
    einfacher und vierfacher Laenge.

    Sichtung: je eine Messung (die grosse mit Frist); unter ``SICHTUNG``
    (oder unter ``mindest``) ist die Eingabe unauffaellig. Ein quadratischer Fall (~16) muesste dafuer um
    Faktor 3 verzerrt sein. Nachmessung in ``WDH`` Runden, klein und gross
    ABWECHSELND (gemessen: unter Last schwankt dieselbe Messung um Faktor 2,
    Takt und Nachbarn wechseln – abwechselnd sehen beide Seiten dieselben
    Phasen). Je Seite zaehlt das Minimum: Last verlangsamt nur. Die kleine Seite
    laeuft mit Frist = bisheriges Minimum (kostet nie mehr), die grosse mit Frist
    ``faktor x t_klein``: bleibt sie EINMAL darunter, ist das Wachstum widerlegt
    (Entwarnung); reisst sie die Frist in jeder Runde, ist es belegt – ohne dass
    ein quadratischer Fall je bis zum Ende gerechnet werden muss.

    ``deckel``: Obergrenze fuer JEDE Messung; reisst eine sie, gilt die Eingabe
    als Befund (zu teuer, Rueckgabe ``inf``) – sonst rechnete eine Gegenprobe mit
    quadratischem Muster jede Funktion minutenlang zu Ende."""
    def miss(f, frist):
        return _mit_frist(f, frist if deckel is None else min(frist or deckel, deckel))

    a = miss(klein, None)
    if a == float("inf"):
        return True, a, a
    # Schon die Sichtung rechnet die grosse Seite hoechstens bis ``faktor x a``:
    # wer die Frist reisst, ist verdaechtig, sein Wert gilt als Untergrenze.
    sichtfrist = max(faktor * a, mindest)
    b = miss(gross, sichtfrist)
    if b == float("inf"):
        if deckel is not None and deckel <= sichtfrist:
            return True, a, b
        b = sichtfrist
    if b < mindest or b < SICHTUNG * a:
        return False, a, b
    for _i in range(WDH - 1):
        a = min(a, miss(klein, max(a, 1e-3)))
        grenze = faktor * a
        if b < grenze:
            return False, a, b
        b2 = miss(gross, max(grenze, 1e-3))
        if b2 == float("inf") and deckel is not None and deckel <= grenze:
            return True, a, b2
        b = min(b, b2)
        if b < grenze:
            return False, a, b
    return True, a, b


def superlinear(muster: re.Pattern, hoechstens: int = 3) -> list[str]:
    """Bezeichnungen der Eingaben, auf denen ``muster`` nachweislich
    ueberlinear waechst. Hoert nach ``hoechstens`` Funden auf."""
    befunde = []
    klein = dict(eingaben(muster, N_KLEIN))
    gross = dict(eingaben(muster, 4 * N_KLEIN))
    for name, t_klein in klein.items():
        t_gross = gross.get(name)
        if t_gross is None:
            continue
        treffer, a, b = ueberlinear(lambda t=t_klein: [None for _m in muster.finditer(t)],
                                    lambda t=t_gross: [None for _m in muster.finditer(t)])
        if treffer:
            befunde.append("%s (%.3f s -> %s)" % (name, a, "> %.3f s" % (FAKTOR_MAX * a)))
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
print("\n── Funktionen auf den Eingaben des Befunds: Wachstum bei vierfacher Laenge ──")
# REGEL wie bei den Mustern: jede Funktion des Moduls, die einen Text nimmt
# (erster Parameter ``text``, alle weiteren mit Vorgabe – per Introspektion,
# eine neue ist automatisch dabei), dazu die Engstellen dlp.treffer/dlp.antwort.
# Gemessen wird das WACHSTUM von L/4 auf L, nicht die Zeit gegen eine Grenze:
# ``schluesselbloecke`` arbeitet mit ``str.find``/bisect, ein Rueckfall auf
# "Ende je Anfang neu suchen" ist quadratisch mit KLEINER Konstante (C-Suche)
# und lag im zusammengesetzten ``finden`` nur knapp ueber dem Fliesstext.
_L = 128 * 1024


def _auf(t: str, n: int) -> str:
    return (t * (n // len(t) + 1))[:n]


_BEFUND = {
    "BEGIN ohne END": lambda n: _auf("-----BEGIN PRIVATE KEY-----\n", n),
    "BEGIN RSA ohne END": lambda n: _auf("-----BEGIN RSA PRIVATE KEY-----\nMIIB\n", n),
    "eyJaaaaaaaa-": lambda n: _auf("eyJaaaaaaaa-", n),
    "pass + Leerraum": lambda n: "pass" + " " * n,
    "bic + Leerraum": lambda n: "bic" + " " * n,
    "geboren + Leerraum": lambda n: "geboren" + " " * n,
    "Frau + Leerraum": lambda n: "Frau" + " " * n,
    "ausweis + Leerraum": lambda n: "ausweis" + " " * n,
    # Tabellen (tabellen_werte): viele Datenzeilen, viele Tabellen, eine lange Zeile
    "Tabelle mit vielen Zeilen": lambda n: "| pw |\n|---|\n" + _auf("| geheim1 |\n", n),
    "Tabelle je Zeile neu": lambda n: _auf("| pw |\n|---|\n", n),
    "Tabelle mit langer Zeile": lambda n: "| pw |\n|---|\n|" + _auf("x|", n),
    "Trennzeilen ohne Kopf": lambda n: _auf("|---|\n", n),
}


def _funktion_wachstum(f, erzeuger, n: int = _L, deckel: float | None = None) -> tuple:
    klein, gross = erzeuger(n // 4), erzeuger(n)
    return ueberlinear(lambda: f(klein), lambda: f(gross), deckel=deckel)


# Positivkontrolle: die Sabotage aus der Gegenprobe ("Ende je Anfang neu gesucht")
# als eigene Funktion MUSS anschlagen, dieselbe Funktion mit bisect nicht.
def _bloecke(text: str, neu_suchen: bool) -> list:
    import bisect
    enden = [(m.start(), m.end()) for m in R._SCHLUESSEL_ENDE.finditer(text)]
    starts = [x for x, _y in enden]
    raus, i = [], text.find("-----BEGIN ")
    while i >= 0:
        m = R._SCHLUESSEL_ANFANG.match(text, i)
        if m:
            if neu_suchen:
                e2 = R._SCHLUESSEL_ENDE.search(text, m.end())
                ende = e2.end() if e2 and e2.start() - m.end() <= R.SCHLUESSEL_MAX else m.end()
            else:
                k = bisect.bisect_left(starts, m.end())
                ende = enden[k][1] if k < len(enden) and enden[k][0] - m.end() <= R.SCHLUESSEL_MAX else m.end()
            raus.append((m.start(), ende))
        i = text.find("-----BEGIN ", i + 1)
    return raus


_pk, _a, _b = _funktion_wachstum(lambda t: _bloecke(t, True), _BEFUND["BEGIN ohne END"])
if not _pk:
    abbruch("Positivkontrolle: quadratische Endsuche NICHT erkannt (%.3f s -> %.3f s) – Pruefstand blind" % (_a, _b))
print("  OK   erkannt: quadratische Endsuche (%.3f s -> > %.3f s)" % (_a, FAKTOR_MAX * _a))
_pk, _a, _b = _funktion_wachstum(lambda t: _bloecke(t, False), _BEFUND["BEGIN ohne END"])
if _pk:
    abbruch("Positivkontrolle: lineare Endsuche gilt als ueberlinear (%.3f s -> %.3f s) – Fehlalarm" % (_a, _b))
print("  OK   lineare Endsuche bleibt unauffaellig (%.3f s -> %.3f s)" % (_a, _b))


def _nimmt_text(f) -> bool:
    import inspect
    try:
        ps = list(inspect.signature(f).parameters.values())
    except (TypeError, ValueError):
        return False
    return bool(ps) and ps[0].name == "text" and all(q.default is not q.empty for q in ps[1:])


FUNKTIONEN = {"anonym_regeln." + k: v for k, v in vars(R).items()
              if callable(v) and getattr(v, "__module__", "") == R.__name__ and not isinstance(v, type)
              and _nimmt_text(v)}
for _pflicht in ("finden", "schluesselbloecke", "tabellen_werte"):
    if "anonym_regeln." + _pflicht not in FUNKTIONEN:
        abbruch("Funktion %s nicht gefunden – die Introspektion sieht das Modul nicht" % _pflicht)
FUNKTIONEN["dlp.treffer"] = dlp.treffer
FUNKTIONEN["dlp.antwort"] = lambda t: dlp.antwort(json.dumps({"text": t}).encode())
print("  %d Funktionen: %s" % (len(FUNKTIONEN), ", ".join(sorted(FUNKTIONEN))))

# Grobe Obergrenze gegen gleich langen Fliesstext: faengt einen LINEAREN, aber
# drastisch teuren Weg (das Wachstum sieht ihn nicht). Bewusst weit (Faktor 20),
# damit Last sie nie reisst – die eigentliche Pruefung ist das Wachstum.
_KONTROLLE = _auf("Das ist ein ganz normaler Satz mit Woertern. ", _L)
_basis = max(min(_mit_frist(lambda: R.finden(_KONTROLLE), None) for _i in range(2)),
             min(_mit_frist(lambda: dlp.treffer(_KONTROLLE), None) for _i in range(2)), 0.01)
_grenze = 20 * _basis + 0.5
for _name, _erz in _BEFUND.items():
    _zeilen, _schlecht = [], []
    for _fn, _f in sorted(FUNKTIONEN.items()):
        _treffer, _a, _b = _funktion_wachstum(_f, _erz, deckel=_grenze)
        _zeilen.append("%s %.2f/%.2f" % (_fn.split(".")[-1], _a, _b))
        if _treffer or _b >= _grenze:
            _schlecht.append("%s %.3f s -> %.3f s%s" % (_fn, _a, _b, " (zu teuer)" if _b >= _grenze else " (ueberlinear)"))
    check(not _schlecht, "%s (%d KB): waechst linear – %s" % (_name, _L // 1024, ", ".join(_zeilen)), _schlecht)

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
