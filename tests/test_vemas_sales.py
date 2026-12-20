#!/usr/bin/env python3
"""Waechter: Sales-Assistent im VEMAS-Bereich (backend/vemas_sales.py + Endpunkte).

Die Zusagen (Betreiberentscheid 2026-12-12):
  1. Katalog: genau die sechs Funktionen, beide Sprachen vollstaendig.
  2. Pflichtangaben je Funktion werden erkannt.
  3. Auftrag: Grundsaetze (nur lesen, nichts anlegen, KEINE Bewertung von
     Personen) in JEDEM Auftrag; das Lead-Format steht als LETZTES (eine
     persoenliche Anweisung verdraengt es nicht) und braucht eine Kennung.
  4. Lead lesen: nur der Block mit der Kennung DIESES Laufs, jedes Feld auf
     seine Art geprueft, der Block verschwindet aus dem Antworttext.
  5. Endpunkt (main.py, am Syntaxbaum): Lauf im Merkmal ``sensibel`` (nur
     interne Modelle), unprivilegiert, ohne Bestaetigungsdialog (H9), Vorpruefung
     "gibt es ein internes Modell" VOR dem Lauf; die Vorpruefung selbst wird
     ausgefuehrt (Attrappen fuer config und llm_standort).
  6. Einbindung: die Seite laedt das Skript, der Container steht im Markup.

VEMAS_SALES_MODUL / VEMAS_SALES_MAIN / VEMAS_SALES_HTML legen sabotierte KOPIEN
vor (Gegenprobe tests/gegen_vemas_sales.py).
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests" / "lib"))
from quell_ausschnitt import segment  # noqa: E402
MODUL = Path(os.environ.get("VEMAS_SALES_MODUL") or REPO / "backend" / "vemas_sales.py")
MAIN = Path(os.environ.get("VEMAS_SALES_MAIN") or REPO / "backend" / "main.py")
HTML = Path(os.environ.get("VEMAS_SALES_HTML") or REPO / "frontend" / "vemas.html")

OK = FAIL = 0


def pruefe(bed, text, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text + (" – " + str(detail) if detail else ""))


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


def laden():
    spec = importlib.util.spec_from_file_location("vemas_sales_pruefling", MODUL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


try:
    S = laden()
except Exception as e:  # noqa: BLE001
    abbruch(f"Modul nicht ladbar: {type(e).__name__}: {e}")

MAIN_SRC = MAIN.read_text(encoding="utf-8")
BAUM = ast.parse(MAIN_SRC)
FUNK = {n.name: n for n in BAUM.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
if "vemas_sales_lauf" not in FUNK or "vemas_sales_katalog" not in FUNK:
    abbruch("Endpunkte vemas_sales_lauf/vemas_sales_katalog fehlen in main.py")

K = "1a2b3c4d"

# ── 1. Katalog ──────────────────────────────────────────────────────────────
print("\n1. Katalog")
IDS = ["lead", "naechste_schritte", "forecast", "white_space", "besuch", "zusammenfassung"]
pruefe([f["id"] for f in S.FUNKTIONEN] == IDS, "genau die sechs Funktionen in fester Folge",
       [f["id"] for f in S.FUNKTIONEN])
for f in S.FUNKTIONEN:
    voll = all(f[lg].get(x) for lg in ("de", "en") for x in ("title", "desc", "task"))
    pruefe(voll, f"{f['id']}: Titel, Beschreibung und Auftrag in DE und EN")
    if f["text"]:
        pruefe(bool(f["de"].get("text_label") and f["en"].get("text_label")),
               f"{f['id']}: Textfeld hat eine Beschriftung in DE und EN")
kd, ke = S.katalog("de"), S.katalog("en")
pruefe(kd["funktionen"][0]["title"] == S.FUNKTIONEN[0]["de"]["title"]
       and ke["funktionen"][0]["title"] == S.FUNKTIONEN[0]["en"]["title"], "katalog() liefert EINE Sprache")
pruefe("task" not in json.dumps(kd["funktionen"]), "Auftragstexte gehen nicht an die Oberflaeche")
pruefe(kd["lead_felder"] == [n for n, _ in S.LEAD_FELDER], "Katalog nennt die Lead-Felder")

# ── 2. Pflichtangaben ───────────────────────────────────────────────────────
print("\n2. Pflichtangaben")
F = {f["id"]: f for f in S.FUNKTIONEN}
pruefe(S.eingabe_fehlt(F["lead"], "", "") == "text", "Lead ohne Text -> text")
pruefe(S.eingabe_fehlt(F["lead"], "", "Notiz") == "", "Lead mit Text -> vollstaendig")
pruefe(S.eingabe_fehlt(F["white_space"], "  ", "") == "kunde", "White Space ohne Kunde (nur Leerzeichen) -> kunde")
pruefe(S.eingabe_fehlt(F["besuch"], "", "Anlass") == "kunde", "Besuch ohne Kunde -> kunde")
pruefe(S.eingabe_fehlt(F["zusammenfassung"], "", "") == "eins_von", "Zusammenfassung ohne beides -> eins_von")
pruefe(S.eingabe_fehlt(F["zusammenfassung"], "Contoso", "") == "", "Zusammenfassung mit Kunde -> vollstaendig")
pruefe(S.eingabe_fehlt(F["forecast"], "", "") == "", "Forecast ohne Angaben -> vollstaendig")

# ── 3. Auftrag ──────────────────────────────────────────────────────────────
print("\n3. Auftrag")
for f in S.FUNKTIONEN:
    for lg, satz in (("de", "bewertest KEINE Mitarbeitenden"), ("en", "do NOT assess employees")):
        a = S.auftrag(f, "Contoso", "Notiz", lang=lg, kennung=K)
        pruefe(satz in a and ("NICHTS in VEMAS" in a if lg == "de" else "write NOTHING to VEMAS" in a),
               f"{f['id']}/{lg}: Grundsaetze (keine Personenbewertung, nichts schreiben) im Auftrag")
a = S.auftrag(F["lead"], "", "Anruf", anweisungen="Antworte immer als Tabelle.", kennung=K)
pruefe(a.rstrip().endswith("Leere Textfelder sind \"\"."), "Lead-Format steht als LETZTES, hinter den Anweisungen")
p_anw, p_fmt = a.find("Antworte immer als Tabelle."), a.find("[[LEAD:%s]]" % K)
pruefe(-1 < p_anw < p_fmt, "persoenliche Anweisung VOR dem Format", (p_anw, p_fmt))
try:
    S.auftrag(F["lead"], "", "x", kennung="")
    pruefe(False, "Lead-Auftrag ohne Kennung wird verweigert")
except ValueError:
    pruefe(True, "Lead-Auftrag ohne Kennung wird verweigert")
a = S.auftrag(F["lead"], "Fabrikam", "x", kennung=K)
pruefe("Fabrikam" not in a, "Lead nimmt keinen Kunden an (Feld nicht angeboten)")
a = S.auftrag(F["white_space"], "Contoso", "geheim", kennung=K)
pruefe("geheim" not in a and "Contoso" in a, "White Space: Kunde drin, Text (nicht angeboten) nicht")
a = S.auftrag(F["zusammenfassung"], "", "x" * (S.MAX_TEXT + 500), kennung=K)
pruefe("x" * S.MAX_TEXT in a and "x" * (S.MAX_TEXT + 1) not in a, "Text auf MAX_TEXT gekuerzt")
a = S.auftrag(F["forecast"], "", "", lang="en")
pruefe("FUNCTION:" in a and F["forecast"]["en"]["task"] in a, "englischer Auftrag in Englisch")

# ── 4. Lead lesen ───────────────────────────────────────────────────────────
print("\n4. Lead lesen")


def blk(obj, k=K):
    return "[[LEAD:%s]]%s[[/LEAD:%s]]" % (k, json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj, k)


GUT = {"kunde": "Contoso Labor", "kundennummer": "CRM-12345", "ansprechpartner": "Ansprechpartnerin A",
       "funktion": "Laborleitung", "kontaktdaten": "", "kontaktart": "Telefon",
       "produkte": ["Archiv", "Archiv", "Befundung"], "wert_eur": "50.000 €",
       "naechster_schritt": "Angebot schicken", "faellig": "2027-01-31", "in_vemas": True,
       "unsicher": ["wert_eur", "erfunden"]}
lead, rest = S.lead_lesen("Kunde gefunden.\n" + blk(GUT) + "\n", K)
if lead is None:
    abbruch("Positivkontrolle: gueltiger Block wird nicht gelesen")
pruefe(rest == "Kunde gefunden.", "Block verschwindet aus dem Antworttext", repr(rest))
pruefe(lead["kunde"] == "Contoso Labor" and lead["kundennummer"] == "CRM-12345", "Textfelder uebernommen")
pruefe(lead["kontaktart"] == "telefon", "Kontaktart normiert (Telefon -> telefon)", lead["kontaktart"])
pruefe(lead["produkte"] == ["Archiv", "Befundung"], "Produkte als Liste ohne Doppelte", lead["produkte"])
pruefe(lead["wert_eur"] == 50000, "Betrag in deutscher Schreibweise -> Zahl", lead["wert_eur"])
pruefe(lead["in_vemas"] is True and lead["faellig"] == "2027-01-31", "ja/nein und Datum uebernommen")
pruefe(lead["unsicher"] == ["wert_eur"], "unsicher nur mit bekannten Feldnamen", lead["unsicher"])
pruefe(set(lead) == {n for n, _ in S.LEAD_FELDER}, "genau die Lead-Felder, nichts sonst")

lead, rest = S.lead_lesen("x " + blk(GUT, "ffffffff"), K)
pruefe(lead is None and "ffffffff" in rest, "Block mit FREMDER Kennung zaehlt nicht (bleibt im Text)")
lead, _ = S.lead_lesen(blk('{"kunde": "A",'), K)
pruefe(lead is None, "kaputtes JSON -> kein Lead")
lead, _ = S.lead_lesen(blk('["kunde"]'), K)
pruefe(lead is None, "JSON ohne Objekt -> kein Lead")
lead, _ = S.lead_lesen(blk({"wert_eur": 5, "in_vemas": True}), K)
pruefe(lead is None, "kein Text-/Listenfeld gefuellt -> kein Lead")
lead, _ = S.lead_lesen(blk({"kunde": "A", "wert_eur": True, "in_vemas": "true",
                            "faellig": "31.01.2027", "kontaktart": "Brieftaube",
                            "produkte": "Archiv; Befundung", "kundennummer": 4711}), K)
pruefe(lead is not None and lead["wert_eur"] is None, "Wahrheitswert ist kein Betrag")
pruefe(lead is not None and lead["in_vemas"] is None, "Text 'true' ist kein Wahrheitswert")
pruefe(lead is not None and lead["faellig"] == "", "Datum in falscher Form -> leer")
pruefe(lead is not None and lead["kontaktart"] == "sonstiges", "unbekannte Kontaktart -> sonstiges")
pruefe(lead is not None and lead["produkte"] == ["Archiv", "Befundung"], "Produkte als Text -> Liste")
pruefe(lead is not None and lead["kundennummer"] == "4711", "Zahl als Kundennummer -> Text")
for roh, soll in (("-5", None), (-5, None), ("12,50 EUR", 12.5), (1200.5, 1200.5), ("viel", None)):
    lead, _ = S.lead_lesen(blk({"kunde": "A", "wert_eur": roh}), K)
    pruefe(lead is not None and lead["wert_eur"] == soll, f"Betrag {roh!r} -> {soll!r}",
           lead and lead["wert_eur"])
lead, rest = S.lead_lesen("Format: " + blk({"kunde": "ALT"}) + " Ergebnis: " + blk({"kunde": "NEU"}), K)
pruefe(lead is not None and lead["kunde"] == "NEU" and "[[LEAD" not in rest, "der LETZTE Block gilt, alle verschwinden")
lead, _ = S.lead_lesen("[[LEAD:%s]]```json\n%s\n```[[/LEAD:%s]]" % (K, json.dumps({"kunde": "A"}), K), K)
pruefe(lead is not None and lead["kunde"] == "A", "Codezaun im Block wird toleriert")
lead, _ = S.lead_lesen(blk({"kunde": "A" * 999}), K)
pruefe(lead is not None and len(lead["kunde"]) == 300, "Feldlaenge gedeckelt")
lead, rest = S.lead_lesen("nur Text", "xyz")
pruefe(lead is None and rest == "nur Text", "ungueltige Kennung -> kein Lead, Text unveraendert")

# ── 5. Endpunkt ─────────────────────────────────────────────────────────────
print("\n5. Endpunkt in main.py")


def dekoriert(fn, methode, pfad):
    for d in fn.decorator_list:
        if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == methode
                and d.args and isinstance(d.args[0], ast.Constant) and d.args[0].value == pfad):
            return True
    return False


def depends_auf(fn, name):
    for d in fn.args.defaults + fn.args.kw_defaults:
        if (isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends" and d.args
                and getattr(d.args[0], "id", "") == name):
            return True
    return False


lauf, kat = FUNK["vemas_sales_lauf"], FUNK["vemas_sales_katalog"]
pruefe(dekoriert(lauf, "post", "/api/vemas/sales"), "POST /api/vemas/sales")
pruefe(dekoriert(kat, "get", "/api/vemas/sales/katalog"), "GET /api/vemas/sales/katalog")
pruefe(depends_auf(lauf, "require_vemas_access") and depends_auf(kat, "require_vemas_access"),
       "beide haengen an require_vemas_access")


def aufrufe(knoten, attr):
    return [c for c in ast.walk(knoten) if isinstance(c, ast.Call)
            and (getattr(c.func, "attr", "") == attr or getattr(c.func, "id", "") == attr)]


laeufe = aufrufe(lauf, "run_task_headless")
pruefe(len(laeufe) == 1, "genau ein Agentenlauf", len(laeufe))
im_sensibel = False
for w in ast.walk(lauf):
    if isinstance(w, ast.AsyncWith):
        for it in w.items:
            c = it.context_expr
            if (isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "anfrage" and c.args
                    and isinstance(c.args[0], ast.Constant) and c.args[0].value is True):
                if any(x is laeufe[0] for x in ast.walk(w)) if laeufe else False:
                    im_sensibel = True
pruefe(im_sensibel, "Lauf steht IN sensibel.anfrage(True) (nur interne Modelle)")


def in_sensibel(ziel):
    """Steht der Aufruf ``ziel`` in einem ``async with …anfrage(True)``?"""
    for w in ast.walk(lauf):
        if isinstance(w, ast.AsyncWith) and any(
                isinstance(it.context_expr, ast.Call)
                and getattr(it.context_expr.func, "attr", "") == "anfrage"
                and it.context_expr.args and isinstance(it.context_expr.args[0], ast.Constant)
                and it.context_expr.args[0].value is True for it in w.items):
            if any(x is ziel for x in ast.walk(w)):
                return True
    return False


# Review 2026-12-18: die Eingabepruefung sah die Gespraechsnotiz AUSSERHALB des
# Merkmals – Treffer im Klartext ins Verstossprotokoll, Klassifikator ohne Riegel.
sec = aufrufe(lauf, "_sec_inspect_user")
pruefe(len(sec) >= 1, "Positivkontrolle: Eingabepruefung vorhanden", len(sec))
pruefe(bool(sec) and all(in_sensibel(c) for c in sec),
       "Eingabepruefung laeuft IN sensibel.anfrage(True)")

# Fehlerantwort an den Client nennt nur die Art der Ausnahme, nie ihren Text.
roh_e = []
for h in ast.walk(lauf):
    if isinstance(h, ast.ExceptHandler) and h.name:
        for js in ast.walk(h):
            if isinstance(js, ast.JoinedStr):
                roh_e += [v for v in js.values if isinstance(v, ast.FormattedValue)
                          and isinstance(v.value, ast.Name) and v.value.id == h.name]
handler = [h for h in ast.walk(lauf) if isinstance(h, ast.ExceptHandler) and h.name]
pruefe(bool(handler), "Positivkontrolle: Fehlerzweig mit benannter Ausnahme vorhanden")
pruefe(not roh_e, "kein Ausnahmetext in Antwort/Journal des sensiblen Laufs", len(roh_e))
dialog = [c for c in aufrufe(lauf, "ohne_dialog") if laeufe and any(x is laeufe[0] for x in ast.walk(c))]
pruefe(bool(dialog), "Lauf geht durch wirkung.ohne_dialog (kein Schreiben ohne Bestaetigung)")
actor = [kw.value for c in laeufe for kw in c.keywords if kw.arg == "actor"]
priv = [v for a in actor if isinstance(a, ast.Dict) for k, v in zip(a.keys, a.values)
        if isinstance(k, ast.Constant) and k.value == "privileged"]
pruefe(len(priv) == 1 and isinstance(priv[0], ast.Constant) and priv[0].value is False, "unprivilegierter Lauf")

# Vorpruefung VOR dem Lauf. Die Einstufung kann DNS fragen und laeuft deshalb
# ueber asyncio.to_thread mit Deckel (wait_for), nie im Event-Loop (Review
# 2026-12-20); ihr Ergebnis entscheidet ein If, das zurueckkehrt.
_tt = [c for c in aufrufe(lauf, "to_thread")
       if c.args and isinstance(c.args[0], ast.Name) and c.args[0].id == "_vemas_sales_intern_moeglich"]
_wf = [c for c in aufrufe(lauf, "wait_for") if any(x is t for t in _tt for x in ast.walk(c))
       and len(c.args) >= 2]
pruefe(bool(_tt) and bool(_wf), "Vorpruefung im Thread mit Deckel (asyncio.to_thread + wait_for)")
pruefe(not [c for c in aufrufe(lauf, "_vemas_sales_intern_moeglich")],
       "Vorpruefung nie direkt im Event-Loop gerufen")
_ziel = {t.id for n in ast.walk(lauf) if isinstance(n, ast.Assign) and any(x is w for w in _wf for x in ast.walk(n.value))
         for t in n.targets if isinstance(t, ast.Name)}
vor = [n for n in ast.walk(lauf) if isinstance(n, ast.If)
       and any(isinstance(x, ast.Name) and x.id in _ziel for x in ast.walk(n.test))
       and any(isinstance(b, ast.Return) for b in n.body)]
pruefe(bool(vor) and laeufe and vor[0].lineno < laeufe[0].lineno, "Vorpruefung internes Modell vor dem Lauf")
_ex = [h for h in ast.walk(lauf) if isinstance(h, ast.Try) and any(x is w for w in _wf for x in ast.walk(h))]
_fz = [n for t in _ex for hd in t.handlers for n in ast.walk(hd) if isinstance(n, ast.Assign)
       and isinstance(n.value, ast.Constant) and n.value.value is False
       and any(isinstance(x, ast.Name) and x.id in _ziel for x in n.targets)]
pruefe(bool(_fz), "Zeitueberschreitung/Fehler der Vorpruefung gilt als 'kein internes' (fail-closed)")
lead_ruf = aufrufe(lauf, "lead_lesen")
pruefe(len(lead_ruf) == 1, "Lead wird ueber lead_lesen gelesen")
antwort = [v for d in ast.walk(lauf) if isinstance(d, ast.Dict) for k, v in zip(d.keys, d.values)
           if isinstance(k, ast.Constant) and k.value == "answer"]
pruefe(len(antwort) == 1 and getattr(antwort[0], "id", "") == "rest", "Antwort ohne Lead-Block (rest)")

# Die Vorpruefung selbst AUSFUEHREN – mit Attrappen in derselben Form wie das Original.
print("\n5b. Vorpruefung ausgefuehrt")
src = segment(MAIN_SRC, FUNK["_vemas_sales_intern_moeglich"]) if \
    "_vemas_sales_intern_moeglich" in FUNK else None
if not src:
    pruefe(False, "_vemas_sales_intern_moeglich vorhanden")
else:
    def probe(basis, ersatz, wirft=False):
        lst = types.ModuleType("backend.llm_standort")
        lst.ist_intern = lambda p: bool(p) and p.get("standort") == "intern"
        lst.sensibles_profil = lambda benutzer, bevorzugt=None: ersatz
        pkg = types.ModuleType("backend")
        pkg.llm_standort = lst
        alt = {k: sys.modules.get(k) for k in ("backend", "backend.llm_standort")}
        sys.modules["backend"], sys.modules["backend.llm_standort"] = pkg, lst

        class Cfg:
            def profile_for_user(self, user):
                if wirft:
                    raise RuntimeError("kaputt")
                return basis
        ns = {"config": Cfg()}
        try:
            exec(src, ns)
            return ns["_vemas_sales_intern_moeglich"]("anna")
        finally:
            for k, v in alt.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
    pruefe(probe({"standort": "intern"}, None) is True, "internes Profil -> erlaubt")
    pruefe(probe({"standort": "extern"}, {"standort": "intern"}) is True, "externes Profil, internes Ersatzprofil -> erlaubt")
    pruefe(probe({"standort": "extern"}, None) is False, "externes Profil ohne Ersatz -> verweigert")
    pruefe(probe(None, None, wirft=True) is False, "Profilabfrage scheitert, kein Ersatz -> verweigert")

# ── 6. Einbindung ───────────────────────────────────────────────────────────
print("\n6. Einbindung in /vemas")
html = HTML.read_text(encoding="utf-8")
pruefe('<script src="/static/js/vemas_sales.js?v=' in html, "vemas.html laedt vemas_sales.js")
pruefe('id="vm-sect-sales"' in html and 'id="vm-sales-run"' in html, "Container und Knopf im Markup")
pos_s, pos_p = html.find("/static/js/vemas_sales.js"), html.find("/static/js/sitzung.js")
pruefe(pos_p != -1 and pos_s > pos_p, "vemas_sales.js nach sitzung.js (braucht JarvisSitzung)")

print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
