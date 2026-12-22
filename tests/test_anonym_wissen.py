#!/usr/bin/env python3
"""Waechter: abgeleitete Wissensdaten ohne personenbezogene Angaben (anonym_wissen.py).

ZUSAGEN (Betreiberentscheid 2026-12-22, "Nur abgeleitete Daten"):
  [1] Namen, Kontakte, Kennnummern -> neutrale Begriffe; Funktionsadressen und
      einzelne Hauptwoerter bleiben; Skill aus = unveraendert; ohne
      Namenserkennung wirft es.
  [2] Extraktor: der Entwurf auf der Platte ist sauber, Quelle bleibt; scheitert
      die Erkennung, entsteht keine Datei.
  [3] Wissensgraph: Personen fallen samt Beziehungen heraus.
  [4] Lernnotiz: gespeichert ohne Namen, bei Ausfall gar nicht.
  [5] Verdrahtung am Syntaxbaum: jede Speicherstelle geht vorher hindurch.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import re
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(bed, text, detail=""):
    global OK, FAIL
    OK, FAIL = (OK + 1, FAIL) if bed else (OK, FAIL + 1)
    print(f"  {'OK  ' if bed else 'FAIL'} {text}" + ("" if bed or detail == "" else f"  ({str(detail)[:300]})"))


_ZUSTAND = {"anonymisierer": {"enabled": True, "config": {}}}
_cfg_mod = types.ModuleType("backend.config")
_cfg_mod.config = type("C", (), {"profiles": [], "get_setting": lambda s, k, d=None: d,
                                 "get_skill_states": lambda s: _ZUSTAND,
                                 "__getattr__": lambda s, n: None})()
sys.modules["backend.config"] = _cfg_mod
try:
    from backend import anonym_wissen as W, anonymisierer as A, learning as L, web_extractor as X
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: {type(e).__name__}: {e}")
    sys.exit(2)


class _Helfer:
    fehler = None

    async def anfrage(self, auftrag, frist=None):
        if self.fehler:
            raise self.fehler
        return {"ok": True, "treffer": [
            [{"start": m.start(), "end": m.end(), "typ": "PERSON", "score": 0.85}
             for m in re.finditer(r"Anna Schulz|Bernd Vogt|Ordner", t)] for t in auftrag["texte"]]}


H = _Helfer()
A._helfer = lambda: H
TMP = Path(tempfile.mkdtemp(prefix="test_anonym_wissen_"))
X.PENDING_DIR = TMP / "pending"


def wirft(coro):
    H.fehler = RuntimeError("weg")
    try:
        asyncio.run(coro)
        return False
    except A.AnonymFehler:
        return True
    finally:
        H.fehler = None


print("[1] Ersetzen")
neu = asyncio.run(W.schuetzen(
    "Anna Schulz meldet: Ordner fehlt. Schulz erreichbar unter anna@beispielhaus.de, sonst support@haus.de. "
    "Frau Meier zahlt mit DE89 3704 0044 0532 0130 00."))
check(not any(w in neu for w in ("Schulz", "anna@", "Meier", "0532")), "Name, Nachname allein, Adresse, IBAN weg", neu)
check("N. N." in neu and "«" not in neu, "neutrale Begriffe, keine Platzhalter", neu)
check("Ordner fehlt" in neu and "support@haus.de" in neu, "Hauptwort und Funktionsadresse bleiben", neu)
check(asyncio.run(W.schuetzen(neu)) == neu, "zweiter Durchgang aendert nichts")
_ZUSTAND["anonymisierer"]["enabled"] = False
check(asyncio.run(W.schuetzen("Anna Schulz")) == "Anna Schulz", "Skill aus: unveraendert")
_ZUSTAND["anonymisierer"]["enabled"] = True
asyncio.run(W.bereit())
check(wirft(W.schuetzen("Anna Schulz rief an")) and wirft(W.bereit()), "ohne Namenserkennung: Fehler, auch vorab")

print("[2] Extraktor")


async def _struktur(*a, **k):
    return {"title": "Fall Anna Schulz", "summary": "Bernd Vogt hat neu gestartet.", "facts": ["Vogt hilft"],
            "qa_pairs": [{"q": "Wer ist Anna Schulz?", "a": "Kundin"}], "coverage": None}
X.extract_structured_from_text = _struktur
p = asyncio.run(X.extract_to_pending("x", "t", "https://wiki.beispiel.de/7"))
platte = (X.PENDING_DIR / f"{p['id']}.json").read_text(encoding="utf-8")
check(not re.search("Schulz|Vogt", platte + str(p)), "Entwurf sauber (Titel, Text, Fakten, Fragen)", platte)
check(p["url"] == "https://wiki.beispiel.de/7" and p["qa_pairs"][0]["approved"] is True and p["qa_pairs"][0]["id"],
      "Quelle und Kennungen bleiben", p)
_struktur_alt = _struktur


async def _struktur_neu(*a, **k):
    return {**await _struktur_alt(), "summary": "Neuer Text ueber Anna Schulz"}
X.extract_structured_from_text = _struktur_neu
vorher = len(list(X.PENDING_DIR.iterdir()))
check(wirft(X.extract_to_pending("x")) and len(list(X.PENDING_DIR.iterdir())) == vorher, "Ausfall: keine Datei")

print("[3] Wissensgraph")
e, r = asyncio.run(W.graph(
    [{"name": "Anna Schulz", "typ": "person", "beschreibung": ""},
     {"name": "Sabine", "typ": "person", "beschreibung": ""},
     {"name": "Projekt Bernd Vogt", "typ": "konzept", "beschreibung": ""},
     {"name": "Druckserver", "typ": "system", "beschreibung": "betreut von Bernd Vogt"},
     {"name": "Spooler", "typ": "system", "beschreibung": "Dienst"}],
    [{"von": "Anna Schulz", "nach": "Druckserver", "art": "betreut"},
     {"von": "Druckserver", "nach": "Spooler", "art": "nutzt"}]))
check([x["name"] for x in e] == ["Druckserver", "Spooler"], "Personen und Begriffe mit Namen fallen heraus", e)
check("Vogt" not in str(e) and r == [{"von": "Druckserver", "nach": "Spooler", "art": "nutzt"}], "Rest bleibt", (e, r))
b = asyncio.run(W.befunde([{"id": "1", "a": "data/rag/x", "aussage_a": "Anna Schulz sagt 5", "zeit": 1}]))
check(b[0]["aussage_a"] == "N. N. sagt 5" and b[0]["a"] == "data/rag/x", "Widerspruch: Aussage ersetzt", b)

print("[4] Lernnotiz")
gespeichert = []
L._save_and_index = lambda task, text, user="": gespeichert.append(text)
L.bereits_gelernt = lambda t: None


async def _fakten(*a, **k):
    return "- [Server]: Der Druckserver heisst Spooler01, Ansprechpartner Anna Schulz\n- [Port]: Port 9100 fuer den Druck verwenden"
L._extract_facts_llm = _fakten
gespraech = [{"role": "tool", "tool": "jira_get_issue", "content": "ok " * 100, "ok": True} for _ in range(5)]
L._should_learn = lambda m: True
asyncio.run(L.learn_from_conversation("Drucker", gespraech, None, "m"))
check(len(gespeichert) == 1 and "Schulz" not in gespeichert[0] and "9100" in gespeichert[0], "ohne Namen gespeichert", gespeichert)


async def _andere(*a, **k):      # neuer Text: die Erkennung merkt sich bekannte
    return "- [Server]: Der Mailserver heisst Post02, Ansprechpartner Bernd Vogt\n- [Port]: Port 25 fuer den Versand verwenden"
L._extract_facts_llm = _andere
H.fehler = RuntimeError("weg")
asyncio.run(L.learn_from_conversation("Drucker", gespraech, None, "m"))
H.fehler = None
check(len(gespeichert) == 1, "Ausfall: nichts gelernt")

print("[5] Verdrahtung")


def funktion(datei, name):
    for k in ast.walk(ast.parse((ROOT / datei).read_text(encoding="utf-8"))):
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name == name:
            return k
    print(f"ABBRUCH: {datei}:{name} nicht gefunden")
    sys.exit(2)


def zeile(knoten, name, letzte=False):
    z = [k.lineno for k in ast.walk(knoten) if (isinstance(k, ast.Name) and k.id == name)
         or (isinstance(k, ast.Attribute) and k.attr == name)]
    return (max(z) if letzte else min(z)) if z else None


for datei, fn, schutz, speichern in (
        ("backend/main.py", "wissen_destillat_uebernehmen", "entwurf", "to_thread"),
        ("backend/knowledge_compactor.py", "compact_learned", "schuetzen", "_apply_result"),
        ("backend/wissensgraph_extraktion.py", "eine_datei_bearbeiten", "bereit", "extrahiere_datei"),
        ("backend/wissensgraph_extraktion.py", "extrahiere_datei", "graph", "hinzu"),
        ("backend/wissensgraph_wiki.py", "seite_erzeugen", "schuetzen", "_seite_ablegen"),
        ("backend/wissensgraph_wiki.py", "seite_erzeugen", "bereit", "pflege_aufruf"),
        ("backend/wissensgraph_widerspruch.py", "begriff_pruefen", "bereit", "pflege_aufruf")):
    f = funktion(datei, fn)
    a, b = zeile(f, schutz), zeile(f, speichern, letzte=True)
    check(a and b and a < b, f"{fn}: {schutz} vor {speichern}", (a, b))
check(zeile(funktion("backend/wissensgraph_widerspruch.py", "begriff_pruefen"), "befunde") is not None,
      "begriff_pruefen: Befunde gehen hindurch")
f = funktion("backend/main.py", "_enrich")
erste = min((k.lineno for k in ast.walk(f) if isinstance(k, ast.Assign) and isinstance(k.targets[0], ast.Subscript)), default=0)
check((zeile(f, "extract_structured_from_text") or 0) < (zeile(f, "entwurf") or 0) < erste,
      "Wissensexport mit KI-Fakten: geschuetzt, bevor sie ins Dokument kommen")
baum = ast.parse((ROOT / "backend/web_extractor.py").read_text(encoding="utf-8"))
wer = {f.name for f in ast.walk(baum) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
       and zeile(f, "save_pending")}
check(wer == {"_entwurf_sichern", "update_pending", "approve_pending"} or
      not {n for n in wer if n.startswith("extract")}, "kein Erzeuger speichert am Schutz vorbei", wer)
print(f"\n{OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
