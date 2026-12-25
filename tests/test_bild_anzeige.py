#!/usr/bin/env python3
"""Erzeugte Bilder muessen im Chat ANKOMMEN – auch auf den Notpfaden.

DER VORFALL (2026-08-26, ECHT, gemeldet von j.schulz): Orchestrierung mit
Bildgenerierung in /chat. Das Bild wurde erzeugt, die Antwort lautete

    "Die Base64-codierte Bilddaten-URL war vermutlich zu lang fuer die Anzeige.
     Hier ist das Bild als Download:"

– und dahinter stand nichts. Der Satz ist Modell-Prosa: das Modell RAET (daher
"vermutlich"), warum sein Bild nicht erscheint, und erfindet eine Erklaerung.

ZWEI URSACHEN, jede fuer sich hinreichend:

1. `_clean_doc_refs` ZERSTOERTE die Bildreferenz. Die Regel "Markdown-Link auf
   Dokument -> nur Label behalten" trifft jeden absoluten Pfad mit Bildendung,
   also auch `/api/generated/<hex>.png`. Aus
       ![Ein Hund](/api/generated/<hex>.png)
   wurde der Textrest
       !Ein Hund
   Fuer `/api/documents/…` ist das richtig (dort liefert `_deliver_docs` einen
   Chip nach). Fuer `/api/generated/…` ist es das GEGENTEIL: dafuer gibt es
   KEINEN Chip, die Markdown-Referenz im Anzeigetext ist der einzige Weg zum
   Bild.

2. Die NOTPFADE sendeten den Modelltext ROH. `_ohne_tool_markup`,
   `_clean_doc_refs`, `_expand_charts` und vor allem `_mit_bildern` liefen nur
   im Regelweg. Nach MAX_STEPS / Endlosschleife / "Abschluss ohne Antwort"
   uebernimmt `_try_final` – und dessen zweiter Versuch bekommt die
   Werkzeug-Ergebnisse gar nicht mehr zu sehen ("Antworte direkt aus deinem
   Wissen"). Das Modell weiss dort nichts von `/api/generated/…` und formuliert
   frei. `_mit_bildern` haette das Bild deterministisch nachgetragen, lief auf
   diesem Pfad aber nie. Eine Orchestrierung braucht viele Schritte – MAX_STEPS
   ist dort der Normalfall, nicht die Ausnahme.

DIE ZUSAGE, die dieser Test festschreibt:
  a) `/api/generated/…` ueberlebt `_clean_doc_refs` unveraendert, waehrend
     Dokumentpfade weiterhin verschwinden.
  b) JEDE Stelle in `run_task`, die MODELLTEXT als Antwort sendet, laeuft durch
     `_anzeigetext`. Geprueft per `ast` ueber die REGEL (nicht ueber eine
     gepflegte Liste), damit auch ein KUENFTIGER Notpfad auffaellt.
  c) In `_anzeigetext` kommt der Bild-Nachtrag ZULETZT – sonst wuerde
     `_clean_doc_refs` die gerade angehaengte Referenz gleich wieder bearbeiten.

Kein Import von backend.agent (zieht fastapi/config und wuerde die
Live-settings.json anfassen): Methoden und Konstanten werden per Quelltext
herausgeschnitten und wirklich ausgefuehrt.

Lauf:  python3 tests/test_bild_anzeige.py
"""
import ast
import re
import sys
# ⚠ UEBERSPRUNGEN IST NICHT BESTANDEN (2026-10-25 gemessen: sechs Waechter
# uebersprangen lokal ohne venv ganze Abschnitte und meldeten Exit 0 – hier
# 154 von 220 Pruefungen). Was mangels Modul nicht laufen kann, wird vermerkt;
# ohne echten Befund endet der Lauf dann mit Exit 2 ("konnte nicht laufen").
_UEBERSPRUNGEN: list = []
import textwrap
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import quell_ausschnitt  # noqa: E402  (linear statt ast.get_source_segment)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
QUELLE = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
BAUM = ast.parse(QUELLE)

OK = "\033[32m✓\033[0m"
FAIL = "\033[31m✗\033[0m"
_zaehler = {"ok": 0, "fail": 0}


def check(bedingung, text, detail=""):
    if bedingung:
        _zaehler["ok"] += 1
        print(f"  {OK} {text}")
    else:
        _zaehler["fail"] += 1
        print(f"  {FAIL} {text}" + (f"  [{detail}]" if detail else ""))


def kopf(text):
    print(f"\n\033[1m{text}\033[0m")


# ── Quelltext-Werkzeuge ──────────────────────────────────────────────────────

def methode(name: str) -> ast.FunctionDef:
    for node in ast.walk(BAUM):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"Methode {name} nicht gefunden")


def quelle_von(name: str) -> str:
    return textwrap.dedent(quell_ausschnitt.segment(QUELLE, methode(name)))


def _ohne_docstring(fn) -> str:
    """Der Rumpf einer Funktion OHNE ihren Docstring.

    Ein Waechter, der den Docstring mitliest, findet dort seine eigene
    Begruendung wieder und ist gruen, ohne den Code geprueft zu haben.
    """
    koerper = fn.body
    if (koerper and isinstance(koerper[0], ast.Expr)
            and isinstance(koerper[0].value, ast.Constant)
            and isinstance(koerper[0].value.value, str)):
        koerper = koerper[1:]
    return "\n".join(quell_ausschnitt.segment(QUELLE, k) or "" for k in koerper)


def konstante(name: str):
    m = re.search(r"^%s = re\.compile\(" % re.escape(name), QUELLE, re.M)
    if not m:
        raise AssertionError(f"Konstante {name} nicht gefunden")
    i = m.start()
    j = QUELLE.index("\n", QUELLE.index(")\n", i))
    u = {"re": re}
    exec(QUELLE[i:j], u)
    return u[name]


def modul_konstanten() -> dict:
    """Namensraum mit ALLEN modulweiten Konstanten aus agent.py – als REGEL.

    ⚠ EINE GEPFLEGTE LISTE WAR HIER EIN FEHLER. Der Harness nannte nur
    ``_GENERATED_URL_RE``; als ``_clean_doc_refs`` eine zweite Konstante
    (``_NETZQUELLE_RE``) hinzubekam, brach der Lauf mit einem nackten
    NameError ab – kein FAIL, keine Bilanzzeile, also von "nicht gelaufen"
    nicht zu unterscheiden. Dieselbe Falle wie bei den Funktionslisten der
    Popup-Harnesse.

    Ausgefuehrt wird in QUELLTEXT-Reihenfolge (Konstanten bauen aufeinander
    auf); was ohne fremde Importe nicht auswertbar ist, wird uebersprungen.
    Das darf nicht still bleiben: ``pruefe_vorhanden()`` verlangt danach
    ausdruecklich jeden Namen, den die geschnittene Funktion wirklich benutzt.
    """
    import ast as _ast
    aus = {"re": re}
    for k in _ast.parse(QUELLE).body:
        # Helfer auf Modulebene, den _clean_doc_refs ruft – der echte
        if isinstance(k, _ast.FunctionDef) and k.name == "_luecken_schliessen":
            exec(quell_ausschnitt.segment(QUELLE, k), aus)
        if not isinstance(k, _ast.Assign) or len(k.targets) != 1:
            continue
        ziel = getattr(k.targets[0], "id", "")
        if not ziel.startswith("_") or not ziel.isupper() and ziel.upper() != ziel:
            continue
        try:
            exec(quell_ausschnitt.segment(QUELLE, k), aus)
        except Exception:      # braucht einen fremden Import – nicht noetig
            pass
    return aus


def pruefe_vorhanden(umg: dict, quelle_der_funktion: str) -> None:
    """Jede ``_..._X``-Konstante, die die geschnittene Funktion nennt, MUSS da
    sein – sonst stirbt der Lauf spaeter mitten in einer Pruefung."""
    # Namen, die die Funktion SELBST setzt (``_EXT_RE = self._liefer_ext_re()``),
    # sind lokal und gehoeren nicht in den Namensraum.
    lokal = set(re.findall(r"^\s*(_[A-Z][A-Z0-9_]*)\s*(?::[^=\n]+)?=",
                           quelle_der_funktion, re.M))
    fehlt = sorted({n for n in re.findall(r"\b_[A-Z][A-Z0-9_]*\b", quelle_der_funktion)
                    if n not in umg and n not in lokal})
    if fehlt:
        raise AssertionError("Konstanten fehlen im Testnamensraum: " + ", ".join(fehlt))


def liefer_ext() -> tuple:
    i = QUELLE.index("_LIEFER_EXT = (")
    j = QUELLE.index("\n    )", i) + len("\n    )")
    u = {}
    exec(textwrap.dedent(QUELLE[i:j]), u)
    return u["_LIEFER_EXT"]


# ═════════════════════════════════════════════════════════════════════════════
# 1) _clean_doc_refs laesst generierte Bilder in Ruhe
# ═════════════════════════════════════════════════════════════════════════════

def teil1():
    kopf("1) _clean_doc_refs: /api/generated ueberlebt, Dokumentpfade nicht")

    ext = liefer_ext()
    umg = modul_konstanten()
    _q = quelle_von("_clean_doc_refs")
    pruefe_vorhanden(umg, _q)
    exec(_q, umg)
    roh = umg["_clean_doc_refs"]

    class Stub:
        def _liefer_ext_re(self):
            return "|".join(re.escape(e) for e in ext)

    stub = Stub()

    def clean(t):
        return roh(stub, t)

    H = "a" * 32
    bild = f"/api/generated/{H}.png"

    # ── Der gemeldete Fall, wortgleich in der Form ───────────────────────────
    aus = clean(f"Hier ist dein Bild:\n\n![Ein Hund]({bild})")
    check(bild in aus, "die Bild-URL ueberlebt", aus)
    check("![Ein Hund](" in aus,
          "die Markdown-Bildreferenz bleibt INTAKT (nicht nur die URL)", aus)
    check("!Ein Hund" not in aus.replace("![Ein Hund]", ""),
          "kein Textrest '!Label' – genau der gemeldete Anblick", aus)

    # Auch die nackte URL (das Modell schreibt sie manchmal ohne Markdown)
    check(bild in clean(f"Das Bild liegt unter {bild}"),
          "auch die nackte Bild-URL ueberlebt")

    # Alle ueblichen Bildendungen, nicht nur png
    for e in ("jpg", "jpeg", "gif", "webp", "svg"):
        u = f"/api/generated/{H}.{e}"
        check(u in clean(f"![x]({u})"), f"…auch als .{e}")

    # ── Die Gegenrichtung: die Bereinigung darf NICHT schwaecher werden ──────
    check("/api/documents/" not in clean(f"![doc](/api/documents/{'c'*32}__Bild.png)"),
          "ein Dokument-Bild wird WEITERHIN entfernt (dafuer gibt es den Chip)")

    # ── Kein Textrest "!Label" bei LOKALEN Bildverweisen (ECHT 2026-10-12) ───
    # Die Antwort endete mit "!Auftragsnummer C128": die Dokument-Link-Regel
    # (Bildendungen sind Liefer-Endungen) nahm Klammer und Pfad, liess das `!`
    # und den Titel stehen. Gemessen an beiden Formen, die vorkommen.
    for verweis in ("![Auftragsnummer C128](/tmp/Auftragsnummer_C128-1.jpg)",
                    f"![Auftragsnummer C128](/api/documents/{'c'*32}__Auftragsnummer_C128-1.jpg)",
                    "![Auftragsnummer C128](data/documents/Auftragsnummer_C128-1.jpg)"):
        aus = clean(f"Hier ist die umgewandelte Datei als JPEG mit 300 dpi:\n\n{verweis}")
        check("!Auftragsnummer" not in aus and "Auftragsnummer C128" not in aus,
              f"lokaler Bildverweis verschwindet OHNE Rest: {verweis[:40]}…", repr(aus))
        check("umgewandelte Datei" in aus,
              "…und der Satz davor bleibt stehen (Positivkontrolle)", repr(aus))
    # Gegenrichtung: ein gewoehnlicher Dokument-LINK behaelt sein Label.
    aus = clean("Siehe [Bericht Q3](/tmp/bericht.pdf) fuer Details.")
    check("Bericht Q3" in aus and "/tmp/" not in aus,
          "ein Dokument-Link (ohne !) wird weiterhin auf sein Label reduziert", repr(aus))
    check("/tmp/" not in clean("Ergebnis unter /tmp/auswertung.xlsx"),
          "ein /tmp-Pfad wird weiterhin entfernt")
    check("/tmp/" not in clean("Bild unter /tmp/diagramm.png"),
          "ein lokaler /tmp-BILDpfad wird weiterhin entfernt")
    check("JARVIS_DELIVER" not in clean("[[JARVIS_DELIVER:/tmp/x.zip]] fertig"),
          "der Liefer-Marker wird weiterhin entfernt")

    # ── Gemischt: beides im selben Text ──────────────────────────────────────
    aus = clean(f"Bild ![B]({bild}) und Tabelle /tmp/a.csv")
    check(bild in aus and "/tmp/a.csv" not in aus,
          "gemischter Text: Bild bleibt, Dokumentpfad geht")

    # ── Der Platzhalter darf nie sichtbar werden ─────────────────────────────
    check("JVGEN" not in clean(f"![x]({bild}) und ![y]({bild})") and "\x00" not in
          clean(f"![x]({bild}) und ![y]({bild})"),
          "die interne Maskierung ist vollstaendig zurueckgebaut (auch mehrfach)")

    # BESTANDSBEFUND, bewusst festgehalten statt stillschweigend mitgeaendert:
    # eine EXTERNE Bild-URL ueberlebt NICHT. Die Dokument-Link-Regel greift vor
    # den Bild-Regeln und trifft jedes `](…​.png)`, auch `https://…`. Der
    # Kommentar an Regel (2) in `_clean_doc_refs` behauptet das Gegenteil
    # ("Externe http(s)-Bild-URLs bleiben unangetastet") – das gilt nur fuer die
    # Bild-Regeln selbst, nicht fuer die Regel davor. Das ist ein EIGENER Fehler
    # (ein vom Modell verlinktes Firmenbild verschwindet) und gehoert nicht in
    # diesen Fix; der Test haelt den Ist-Zustand fest, damit die Aenderung
    # auffaellt, wenn ihn jemand angeht.
    check("https://example.com/b.png" not in clean("![e](https://example.com/b.png)"),
          "BEFUND: externe Bild-URLs verschwinden weiterhin (eigener Fehler, "
          "siehe Kommentar im Test)")


# ═════════════════════════════════════════════════════════════════════════════
# 2) JEDE Antwort-Ausgabe in run_task laeuft durch _anzeigetext
# ═════════════════════════════════════════════════════════════════════════════

def _ist_fester_text(knoten) -> bool:
    """Ist das Argument ein vom PROGRAMM formulierter Text?

    Konstanten und f-Strings sind Statusmeldungen ("⏳ Warte auf LLM-Antwort…",
    "⚠️ Keine Antwort vom LLM erhalten."). Alles andere – eine Variable oder ein
    Funktionsergebnis – ist MODELLTEXT und muss aufbereitet werden.
    """
    return isinstance(knoten, (ast.Constant, ast.JoinedStr))


def _ist_anzeigetext_aufruf(knoten) -> bool:
    return (isinstance(knoten, ast.Call)
            and isinstance(knoten.func, ast.Attribute)
            and knoten.func.attr == "_anzeigetext")


# Variablen, die KEINEN Modelltext tragen und deshalb nicht aufbereitet werden
# duerfen. EINZELN eingetragen und begruendet – keine Sammelfreigabe.
_KEIN_MODELLTEXT = {
    # `_friendly_api_error(e)`: eine vom PROGRAMM formulierte Fehlermeldung.
    # Durch `_anzeigetext` geschickt wuerde `_mit_bildern` ihr am Ende noch ein
    # Bild anhaengen ("Verbindung fehlgeschlagen" + Katzenbild).
    "err_msg",
    # `_sens_zeile` (2026-11-24): vom PROGRAMM formulierte Zeile, welches
    # Modell im sensiblen Lauf arbeitet (agent._sensibel_statuszeile) – kein
    # Modelltext, und ein angehaengtes Bild waere dort genauso falsch.
    "_sens_zeile",
}


def _sammle_aufbereitete(fn) -> set:
    """Namen, denen im Rumpf ein `_anzeigetext(...)`-Ergebnis zugewiesen wurde.

    Ohne das meldet die Regel den Regelweg selbst als Verstoss: dort steht
    `_display = self._anzeigetext(...)` und gesendet wird `_display`.
    """
    namen = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and _ist_anzeigetext_aufruf(node.value):
            for ziel in node.targets:
                if isinstance(ziel, ast.Name):
                    namen.add(ziel.id)
    return namen


def teil2():
    kopf("2) Jede Antwort-Ausgabe in run_task wird aufbereitet (Regel, nicht Liste)")

    fn = methode("run_task")
    aufbereitet = _sammle_aufbereitete(fn)
    check("_display" in aufbereitet,
          "der Regelweg weist aufbereiteten Text einer Variablen zu", str(aufbereitet))

    verstoesse = []
    geprueft = 0

    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if not (isinstance(f, ast.Attribute) and f.attr == "_send_status"):
            continue
        # Nur Antworten zaehlen: highlight=True kennzeichnet sie.
        if not any(k.arg == "highlight" and isinstance(k.value, ast.Constant)
                   and k.value.value is True for k in node.keywords):
            continue
        if len(node.args) < 2:
            continue
        arg = node.args[1]
        if _ist_fester_text(arg):
            continue  # Statusmeldung des Programms
        if isinstance(arg, ast.Name) and arg.id in _KEIN_MODELLTEXT:
            continue  # begruendete Ausnahme, siehe _KEIN_MODELLTEXT
        geprueft += 1
        # Die Quellenliste (backend/quellen.py) haengt HINTER der aufbereiteten
        # Antwort: sie stammt vom Code und darf nicht durch _anzeigetext.
        if (isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add)
                and ast.unparse(arg.right) in ("_anhang", "_fertig[1]")):
            arg = arg.left
        ok = (_ist_anzeigetext_aufruf(arg)
              or (isinstance(arg, ast.Name) and arg.id in aufbereitet))
        if not ok:
            verstoesse.append((node.lineno, ast.unparse(arg)[:70]))

    check(geprueft >= 3,
          f"es wurden {geprueft} Modelltext-Ausgaben gefunden (Regelweg + Notpfade)",
          "zu wenige – schneidet der Test noch den richtigen Rumpf?")
    check(not verstoesse,
          "ALLE senden aufbereiteten Text",
          "; ".join(f"Zeile {z}: {t}" for z, t in verstoesse))

    # Die drei bekannten Pfade muessen einzeln belegt sein – als Positivkontrolle
    # dafuer, dass die Regel oben nicht an einer zu engen Auswahl gruen wird.
    q = quelle_von("run_task")
    check(q.count("self._anzeigetext(") >= 3,
          "mindestens drei Aufrufstellen (Regelweg, Kurz-Neuversuch, _try_final)",
          f"gefunden: {q.count('self._anzeigetext(')}")
    # Beide Notpfade gehen seit 2026-12-25 vorher durch die Belegpruefung.
    q0 = q.replace(" ", "").replace("\n", "")
    check("ws,retry_text,task_text" in q0 and q0.count("_anzeigetext(_fertig[0]") == 2,
          "der Kurz-Prompt-Neuversuch ist verdrahtet")
    check("ws,_final_text,task_text" in q0,
          "der _try_final-Pfad ist verdrahtet")


# ═════════════════════════════════════════════════════════════════════════════
# 3) _anzeigetext: Reihenfolge und Bild-Nachtrag
# ═════════════════════════════════════════════════════════════════════════════

def teil3():
    kopf("3) _anzeigetext: Reihenfolge ist Semantik")

    q = quelle_von("_anzeigetext")
    # OHNE DOCSTRING messen. Er nennt alle vier Namen in erklaerendem Fliesstext
    # und in anderer Reihenfolge – ein Waechter, der ihn mitliest, prueft seine
    # eigene Begruendung statt des Codes (Register).
    rumpf = _ohne_docstring(methode("_anzeigetext"))
    pos = {n: rumpf.index(n) for n in ("_ohne_tool_markup", "_clean_doc_refs",
                                       "_expand_charts", "_ohne_tote_bildrefs",
                                       "_mit_bildern")}
    check(pos["_ohne_tool_markup"] < pos["_clean_doc_refs"] < pos["_expand_charts"]
          < pos["_ohne_tote_bildrefs"] < pos["_mit_bildern"],
          "Tool-Syntax → Dokumentpfade → Diagramme → tote Referenzen → BILDER ZULETZT")

    # Der Bild-Nachtrag muss abschaltbar sein (Zwischentexte), sonst erschiene
    # ein Bild, das an einem Zwischenstand haengt, doppelt.
    fn = methode("_anzeigetext")
    args = [a.arg for a in fn.args.args]
    check("mit_bildern" in args, "Zwischentexte koennen den Bild-Nachtrag abschalten")

    # Funktional: mit einem Stub wirklich ausfuehren.
    aufrufe = []

    class Stub:
        def _ohne_tool_markup(self, t):
            aufrufe.append("markup"); return t

        # Seit 2026-11-18 (Pentest F-02): woertlich wiedergegebene interne
        # Anweisungen werden ersetzt – direkt nach der Tool-Syntax, vor allem
        # anderen (eigener Waechter: tests/test_prompt_schutz.py).
        def _ohne_prompt_leck(self, t, melden=True):
            aufrufe.append("leck"); return t

        # Seit 2026-08-26 (zweiter Teil): base64-Bilddaten im ANTWORTTEXT
        # werden ausgelagert. Muss VOR _clean_doc_refs laufen, sonst greift die
        # Bereinigung in den Blob. Gemeldet von ECHT als "das Bild wird nur als
        # Zeichen angezeigt".
        def _bilddaten_bergen(self, tool_name, t, fuer_anzeige=False):
            aufrufe.append("bergen"); return t

        def _clean_doc_refs(self, t):
            aufrufe.append("clean"); return t

        def _expand_charts(self, t):
            aufrufe.append("charts"); return t

        # Seit 2026-08-29: eine vom Modell verstuemmelt abgeschriebene Adresse
        # fliegt raus, BEVOR _mit_bildern die richtige nachtraegt – sonst haelt
        # der Nachtrag die kaputte fuer vorhanden und ergaenzt nichts.
        def _ohne_tote_bildrefs(self, t):
            aufrufe.append("tote"); return t

        def _mit_bildern(self, t):
            aufrufe.append("bilder"); return t + "\n\n![Bild](/api/generated/x.png)"

    # Quellenmarken (2026-12-25): ausserhalb eines Laufs gibt es kein Register.
    from types import SimpleNamespace
    umg = {"_quellen": SimpleNamespace(aktuell=lambda: None)}
    exec(q, umg)
    Stub._anzeigetext = umg["_anzeigetext"]
    s = Stub()

    aus = s._anzeigetext("Fertig.")
    check(aufrufe == ["markup", "leck", "bergen", "clean", "charts", "tote", "bilder"],
          "alle sieben Schritte laufen, in dieser Reihenfolge", str(aufrufe))
    check("/api/generated/x.png" in aus, "das Bild wird nachgetragen")

    aufrufe.clear()
    s._anzeigetext("Ich schaue kurz nach…", mit_bildern=False)
    check("bilder" not in aufrufe, "bei einem Zwischentext KEIN Bild-Nachtrag")
    check("tote" not in aufrufe,
          "bei einem Zwischentext auch keine Referenz-Pruefung – es wird nichts nachgetragen")

    aufrufe.clear()
    check(s._anzeigetext("   ") == "", "leerer Text ergibt leeren Text")
    check("clean" not in aufrufe, "…und laeuft nicht unnoetig durch die Kette")


# ═════════════════════════════════════════════════════════════════════════════

def teil4():
    """ECHTE run_task-Laeufe: der gemeldete Fall, funktional nachgestellt.

    Braucht fastapi (nur im venv auf DEV vorhanden). Ohne die Abschnitte oben
    ist das hier der einzige Beweis, dass die Kette im ZUSAMMENSPIEL haelt –
    Quelltext-Pruefungen koennen eine falsch verdrahtete Reihenfolge uebersehen.
    """
    kopf("4) Echte Laeufe: Bild erreicht den Benutzer (auch ueber den Notpfad)")

    try:
        import asyncio
        from backend import agent as A
        from backend.llm import LLMResponse, LLMPart
        from backend.tools.image_gen import record_task_image
        from google.genai import types
    except Exception as e:  # noqa: BLE001
        print(f"  … uebersprungen: {type(e).__name__} ({e}) – auf DEV im venv ausfuehren")
        _UEBERSPRUNGEN.append(f"Laeufe mit dem Agenten ({type(e).__name__}: {e})")
        return

    import tempfile as _tf
    from backend import conv_log as _CL

    # SANDKASTEN: run_task schreibt in den LLM-Verlauf. Umbiegen UND nachweisen,
    # sonst verschmutzt der Test den echten Verlauf des laufenden Servers.
    _SAND = Path(_tf.mkdtemp(prefix="bild_anzeige_conv_"))
    _ECHT = _CL._CONV_DIR
    _CL._CONV_DIR = _SAND / "conv"
    _CL._INDEX = _CL._CONV_DIR / "index.jsonl"
    _CL._OLD_FILE = _SAND / "conv_log.json"
    if _CL._CONV_DIR.resolve() == _ECHT.resolve() or _SAND not in _CL._CONV_DIR.resolve().parents:
        print("ABBRUCH: conv_log zeigt nicht in das Wegwerf-Verzeichnis.")
        sys.exit(2)

    BILD = "/api/generated/" + "d" * 32 + ".png"
    # ⚠ DAS BILD MUSS ES GEBEN (2026-10-25). Der Pruefstand meldete es per
    # record_task_image an, legte die Datei aber nie an – `_ohne_tote_bildrefs`
    # entfernte darauf ZU RECHT den Verweis des Modells (ein Bild, das es nicht
    # gibt), und `_mit_bildern` trug es mit dem Vorgabetext "Bild" nach. Fall B
    # war damit seit Einfuehrung der Pruefung auf tote Verweise rot – ein
    # Messaufbau, der den Regelfall nicht herstellt (Register). Im Betrieb legt
    # generate_image die Datei an; hier geschieht das im SANDKASTEN, nicht im
    # echten data/generated.
    import backend.tools.image_gen as _IG
    _ECHT_IMG = _IG._IMG_DIR
    _IG._IMG_DIR = _SAND / "generated"
    _IG._IMG_DIR.mkdir(parents=True, exist_ok=True)
    (_IG._IMG_DIR / ("d" * 32 + ".png")).write_bytes(b"\x89PNG\r\n\x1a\n")
    if Path(_IG._IMG_DIR).resolve() == Path(_ECHT_IMG).resolve() \
            or _SAND not in Path(_IG._IMG_DIR).resolve().parents:
        print("ABBRUCH: das Bildverzeichnis zeigt nicht in den Sandkasten.")
        sys.exit(2)

    def teil_text(t):
        return LLMPart(text=t, function_call=None)

    class FCall:
        def __init__(self, name, args):
            self.name, self.args = name, args

    class WSAttrappe:
        def __init__(self):
            self.nachrichten = []

        async def send_json(self, d):
            self.nachrichten.append(d)

    class Stub:
        def __init__(self, folge):
            self.folge = list(folge)

        async def generate_response(self, model=None, system_prompt=None, contents=None,
                                    tools=None, **kw):
            parts = self.folge.pop(0) if self.folge else [teil_text("Standardantwort")]
            return LLMResponse(parts=parts, raw=None, usage={})

    # ⚠ ERST ATTRAPPE UND ANBIETER FESTLEGEN, DANN BAUEN (2026-10-25): der
    # Konstruktor ruft get_provider bereits – ohne Server-Konfiguration (CI)
    # griff er zum echten Google-Anbieter und starb an "Missing key inputs".
    # Der Anbieter wird festgelegt statt vom Server geborgt: der google-Zweig
    # liest response.raw.candidates, das die Attrappe nicht hat. Dieselbe
    # Lehre wie in test_empty_answer und test_agent_roles.
    _halter = {"s": None}
    A.get_provider = lambda *a, **kw: _halter["s"]
    A.JarvisAgent.LLM_PROVIDER = property(lambda self: "openai_compatible")
    _agent = A.JarvisAgent()

    # Das "Werkzeug" traegt ein Bild ein – genau wie generate_image es tut.
    async def _fake_tool(self, name, args, ws=None, **kw):
        if name == "generate_image":
            record_task_image("/tmp/x.png", BILD)
            return ("BILD_ERZEUGT. Gib in deiner finalen Antwort EXAKT die folgende "
                    f"Markdown-Bildreferenz unveraendert aus:\n\n![Hund]({BILD})")
        return "ok"

    _orig_exec = A.JarvisAgent._execute_tool
    A.JarvisAgent._execute_tool = _fake_tool

    def antwort_texte(ws):
        """Alle als Antwort markierten Texte des Laufs."""
        out = []
        for m in ws.nachrichten:
            if m.get("type") == "status" and m.get("highlight") and not m.get("intermediate"):
                out.append(m.get("message") or "")
        return out

    def lauf(folge, max_steps=None):
        _halter["s"] = Stub(folge)
        _agent.provider = _halter["s"]
        _agent._user_histories.clear()
        if max_steps is not None:
            _agent._max_steps = lambda _m=max_steps: _m
        ws = WSAttrappe()
        asyncio.run(_agent.run_task("Erzeuge ein Bild von einem Hund", ws, username="jarvis"))
        return ws

    try:
        # ── Fall A: Regelweg. Das Modell formuliert NEU und nennt das Bild
        #    nicht – genau das Verhalten des Orchestrators bei einer Delegation.
        ws = lauf([
            [LLMPart(text=None, function_call=FCall("generate_image", {"prompt": "Hund"}))],
            [teil_text("Die Base64-codierte Bilddaten-URL war vermutlich zu lang fuer die "
                       "Anzeige. Hier ist das Bild als Download:")],
        ])
        texte = "\n".join(antwort_texte(ws))
        check(BILD in texte,
              "Regelweg: das Bild kommt an, obwohl die Antwort es nicht nennt",
              texte[:160])

        # ── Fall B: DER GEMELDETE FALL. Das Modell gibt die Referenz brav aus –
        #    frueher zerstoerte `_clean_doc_refs` sie zu "!Hund".
        ws = lauf([
            [LLMPart(text=None, function_call=FCall("generate_image", {"prompt": "Hund"}))],
            [teil_text(f"Bitte sehr:\n\n![Hund]({BILD})")],
        ])
        texte = "\n".join(antwort_texte(ws))
        check(f"![Hund]({BILD})" in texte,
              "die vom Modell ausgegebene Bildreferenz bleibt INTAKT", texte[:160])
        check(texte.count(BILD) == 1,
              "…und wird NICHT zusaetzlich angehaengt (kein doppeltes Bild)",
              f"{texte.count(BILD)}x")

        # ── Fall C: DER NOTPFAD. MAX_STEPS erreicht -> _try_final. Der
        #    Reset-Versuch kennt die Werkzeug-Ergebnisse nicht und kann das Bild
        #    unmoeglich nennen. Vor dem Fix ging es hier verloren.
        ws = lauf([
            [LLMPart(text=None, function_call=FCall("generate_image", {"prompt": "Hund"}))],
            [teil_text("Das Bild ist fertig, hier als Download:")],
            [teil_text("Das Bild ist fertig, hier als Download:")],
        ], max_steps=1)
        texte = "\n".join(antwort_texte(ws))
        check(BILD in texte,
              "Notpfad (_try_final nach MAX_STEPS): das Bild kommt trotzdem an",
              texte[:200])
    finally:
        A.JarvisAgent._execute_tool = _orig_exec
        _CL._CONV_DIR, _CL._INDEX = _ECHT, _ECHT / "index.jsonl"


# ═════════════════════════════════════════════════════════════════════════════
# 3b) Eine ENTFERNTE Bildzusage darf nicht STILL bleiben (Vorfall 2026-09-15)
# ═════════════════════════════════════════════════════════════════════════════

def klassen_konstante(name: str) -> str:
    """Den Wert einer Klassen-Konstante aus agent.py holen - NICHT abtippen.

    Eine abgetippte Zweitfassung liefe beim naechsten Feinschliff auseinander,
    und der Waechter prueefte dann seinen eigenen Text statt des Codes.
    """
    for node in ast.walk(BAUM):
        if isinstance(node, ast.Assign):
            for z in node.targets:
                if isinstance(z, ast.Name) and z.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError(f"Klassen-Konstante {name} nicht gefunden")


def teil3b():
    kopf("3b) Bild angekuendigt, keines da -> der Benutzer erfaehrt es")

    HINWEIS = klassen_konstante("_KEIN_BILD_HINWEIS")
    check(len(HINWEIS) > 40 and "Bild" in HINWEIS,
          "es gibt einen Hinweistext, und er nennt das Bild beim Namen")

    q = quelle_von("_anzeigetext")

    class Stub:
        """Die Kette, aber mit einem _ohne_tote_bildrefs, das WIRKLICH entfernt."""
        _KEIN_BILD_HINWEIS = HINWEIS
        nachtrag = ""          # was _mit_bildern anhaengt
        entfernen = True       # ob die Referenz als tot gilt

        def _ohne_tool_markup(self, t):
            return t

        def _ohne_prompt_leck(self, t, melden=True):  # Pentest F-02, durchlaessig
            return t

        def _bilddaten_bergen(self, tool_name, t, fuer_anzeige=False):
            return t

        def _clean_doc_refs(self, t):
            return t

        def _expand_charts(self, t):
            return t

        def _ohne_tote_bildrefs(self, t):
            if not self.entfernen:
                return t
            return re.sub(r"!\[[^\]]*\]\(/api/generated/[^)]*\)", "", t)

        def _mit_bildern(self, t):
            return (t + self.nachtrag) if self.nachtrag else t

    from types import SimpleNamespace
    umg = {"_quellen": SimpleNamespace(aktuell=lambda: None)}
    exec(q, umg)
    Stub._anzeigetext = umg["_anzeigetext"]
    s = Stub()

    # ── Der gemeldete Fall, WOERTLICH ──────────────────────────────────────
    # m.mustermann, "playground COMMON", 15.09.2026 13:41. Das Modell rief
    # KEIN Werkzeug (steps=0) und erfand die Adresse; die Datei existiert nicht.
    ECHT = ("Hier ist das generierte Bild mit der deutschen Übersetzung:\n\n"
            "![Wissensebene Slide](/api/generated/8f03991e6d02785630884b246d0390e3.png)\n\n"
            "*(Hinweis: KI-Bildgeneratoren haben oft Schwierigkeiten...)*")
    s.entfernen, s.nachtrag = True, ""
    aus = s._anzeigetext(ECHT)
    check("/api/generated/" not in aus,
          "die erfundene Referenz ist weg (das war schon richtig)")
    check(HINWEIS in aus,
          "…aber der Benutzer erfaehrt, dass kein Bild erzeugt wurde", aus[-160:])
    check("Hier ist das generierte Bild" in aus,
          "der Modelltext selbst bleibt unangetastet")

    # ── Gegenrichtung 1: _mit_bildern traegt das ECHTE Bild nach ───────────
    # Das ist der Fall, fuer den `_ohne_tote_bildrefs` urspruenglich gebaut
    # wurde (Modell verzaehlt sich beim Abschreiben, 2026-08-29). Hier WAERE
    # ein Hinweis eine Falschaussage - es ist ja ein Bild da.
    s.entfernen, s.nachtrag = True, "\n\n![Bild](/api/generated/echt.png)"
    aus = s._anzeigetext(ECHT)
    check(HINWEIS not in aus,
          "wird ein echtes Bild nachgetragen, gibt es KEINEN Hinweis")
    check("/api/generated/echt.png" in aus, "…und das Bild ist da")

    # ── Gegenrichtung 2: die Referenz lebt ─────────────────────────────────
    s.entfernen, s.nachtrag = False, ""
    aus = s._anzeigetext(ECHT)
    check(HINWEIS not in aus, "eine gueltige Bildreferenz loest keinen Hinweis aus")

    # ── Gegenrichtung 3: gar kein Bildanspruch ─────────────────────────────
    s.entfernen, s.nachtrag = True, ""
    aus = s._anzeigetext("Von heute bis zum 31.12. sind es 113 Tage.")
    check(HINWEIS not in aus,
          "eine Antwort ohne Bildanspruch bekommt keinen Hinweis")

    # ── Zwischentexte: der Zweig darf dort gar nicht laufen ────────────────
    aus = s._anzeigetext(ECHT, mit_bildern=False)
    check(HINWEIS not in aus,
          "ein Zwischentext bekommt keinen Hinweis (dort wird nichts nachgetragen)")

    # ── Die Messung muss VOR der Bereinigung stattfinden ───────────────────
    rumpf = _ohne_docstring(methode("_anzeigetext"))
    i_mess = rumpf.find("nannte_bild")
    i_tot = rumpf.find("_ohne_tote_bildrefs")
    check(0 <= i_mess < i_tot,
          "gemessen wird VOR dem Entfernen - danach ist die Frage nicht mehr beantwortbar",
          f"mess={i_mess} tot={i_tot}")

    # ── Der Prompt verbietet das Erfinden ausdruecklich ────────────────────
    kopf("3b2) Die Prompt-Regeln zum Vorfall")
    sp = konstante_text("SYSTEM_PROMPT")
    check("ERFINDE NIEMALS SELBST EINE `/api/generated/...`-ADRESSE" in sp,
          "Punkt 15 verbietet das Erfinden einer Bildadresse")
    # ⚠ DIE ZUSAGE HAT SICH GEAENDERT, und der Waechter musste mit. Bis zum
    # Nachmittag des 2026-09-15 stand hier "Bildbearbeitung ist unmoeglich" -
    # richtig, SOLANGE es kein Werkzeug dafuer gab. Seit `bild_text_ersetzen`
    # existiert, waere dieselbe Pruefung eine Regression, die jede Erweiterung
    # ablehnt (Register: ein Waechter, der das Symptom fuer die Zusage haelt,
    # macht sie dauerhaft). Gemessen wird jetzt die EIGENSCHAFT: der Prompt
    # nennt den richtigen Weg und verbietet den falschen.
    check("bild_text_ersetzen" in sp,
          "…und nennt bild_text_ersetzen als Weg fuer Text IN einem Bild")
    i_reg = sp.find("TEXT IN EINEM VORHANDENEN BILD ERSETZEN")
    check(i_reg >= 0 and "NIEMALS `generate_image`" in sp[i_reg:i_reg + 260],
          "…und verbietet generate_image genau dafuer")


def konstante_text(name: str) -> str:
    """Eine String-Konstante des Moduls (der System-Prompt) im Original."""
    for node in ast.walk(BAUM):
        if isinstance(node, ast.Assign):
            for z in node.targets:
                if isinstance(z, ast.Name) and z.id == name:
                    try:
                        return ast.literal_eval(node.value)
                    except Exception:
                        return quell_ausschnitt.segment(QUELLE, node.value) or ""
    raise AssertionError(f"Konstante {name} nicht gefunden")


def main():
    print("\033[1mErzeugte Bilder muessen im Chat ankommen (Vorfall 2026-08-26)\033[0m")
    teil1()
    teil2()
    teil3()
    teil3b()
    teil4()
    print("\n" + "=" * 62)
    n = _zaehler["ok"] + _zaehler["fail"]
    if _zaehler["fail"]:
        print(f"\033[31m{_zaehler['ok']} ok, {_zaehler['fail']} Fehler ({n} Pruefungen)\033[0m")
        return 1
    print(f"\033[32m{_zaehler['ok']} ok, 0 Fehler ({n} Pruefungen)\033[0m")
    if _UEBERSPRUNGEN:
        print("UNVOLLSTAENDIG (Exit 2): uebersprungen – " + "; ".join(_UEBERSPRUNGEN))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
