"""Hilfsprozess fuer ``backend/anonymisieren.py``: Namen (Presidio) und Gesichter (YuNet).

WARUM EIN EIGENER PROZESS (Entscheidung des Betreibers, 2026-10-27)
==================================================================
Presidio mit dem spaCy-Modell ``de_core_news_md`` belegt gemessen rund 760 MB
(DEV, RSS nach dem ersten Lauf). Python gibt diesen Speicher nicht verlaesslich
an das System zurueck – im Dienstprozess waere er bis zum naechsten Neustart weg,
auch wenn niemand je wieder anonymisiert. Dieser Prozess wird beim ersten
Gebrauch gestartet und vom Dienst nach einer Leerlauffrist beendet; dann ist der
Speicher wirklich frei.

⚠ KEIN IMPORT AUS ``backend``. Der Prozess wird mit ``python -I <datei>``
gestartet (isoliert: kein PYTHONPATH, kein Arbeitsverzeichnis im Suchpfad) und
soll ohne den Backend-Stack laufen. ``backend.config`` zu importieren hiesse
ausserdem, die Live-``settings.json`` aus einem zweiten Prozess anzufassen.

PROTOKOLL – eine JSON-Zeile je Anfrage auf stdin, eine je Antwort auf stdout:
  Start:  {"bereit": true, "personen": bool, "gesichter": bool, "fehler": {...}}
  {"op": "personen", "text": "..."}  -> {"ok": true, "treffer": [{"start","end","typ","score"}]}
  {"op": "gesichter", "pfad": "..."} -> {"ok": true, "boxen": [[x, y, w, h, score], ...]}
  {"op": "pii", "texte": [...], "arten": [...]} -> {"ok": true, "treffer": [[{start,end,typ,score}], ...]}
  {"op": "gliner", "texte": [...], "labels": [...], "schwelle": 0.5, "modell": "<ordner>"} -> wie "pii"
      (nur ein geprueft abgelegter Ordner unter data/anonym/gliner, backend/gliner_modell.py)
  (beide fuer den Anonymisierer, backend/anonymisierer.py)
Fehlt eine Faehigkeit (Paket nicht installiert), meldet der Start das, statt zu
sterben: das Anonymisieren laeuft dann ohne diesen Teil und SAGT das.

Bilder kommen als PFAD, nicht als base64 auf der Leitung: der Dienst legt sie in
ein privates Wegwerfverzeichnis (0700) und raeumt es nach dem Lauf selbst ab.
"""

import json
import os
import re
import sys

# Welche Arten Presidio melden soll. ORGANIZATION und URL liefert es ebenfalls
# (gemessen am 2026-10-27) – sie sind keine personenbezogenen Daten im Sinne
# dieser Aktion: ein Firmenname im Screenshot ist meist genau der Inhalt, um den
# es geht, und eine geschwaerzte Adresszeile macht das Bild unbrauchbar.
ARTEN = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE"]
# Unter diesem Wert gilt ein Treffer als Rauschen. Telefonnummern kommen mit 0,4
# (gemessen), deshalb liegt die Grenze darunter.
MIN_SCORE = 0.35
# Gesichter: Mindestwert des Detektors. Ein faelschlich verpixelter Fleck kostet
# wenig, ein uebersehenes Gesicht ist der Schaden – deshalb niedriger als die
# 0,6 der OpenCV-Beispiele.
GESICHT_SCORE = 0.5

_analyzer = None
_gesicht_modell = ""

# ⚠ stdout IST DER PROTOKOLLKANAL – und nur fuer die Antworten. Eine Bibliothek,
# die beim Laden etwas druckt (Fortschritt, Hinweise), wuerde sonst eine Zeile
# einschieben, die der Dienst als Antwort liest. Alles andere geht auf stderr
# und landet damit im Journal des Dienstes.
_KANAL = sys.stdout
sys.stdout = sys.stderr


def _antwort(obj: dict) -> None:
    _KANAL.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _KANAL.flush()


def _presidio_laden() -> str:
    """Presidio mit dem deutschen spaCy-Modell. Rueckgabe: Fehlertext oder ``""``."""
    global _analyzer
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        prov = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "de", "model_name": "de_core_news_md"}]})
        _analyzer = AnalyzerEngine(nlp_engine=prov.create_engine(),
                                   supported_languages=["de"])
        return ""
    except Exception as e:  # noqa: BLE001
        _analyzer = None
        return "%s: %s" % (type(e).__name__, str(e)[:200])


def _gesichter_laden(modell: str) -> str:
    """YuNet ueber OpenCV pruefen. Rueckgabe: Fehlertext oder ``""``."""
    global _gesicht_modell
    try:
        import os
        import cv2
        if not modell or not os.path.isfile(modell):
            return "Modelldatei fehlt: %s" % (modell or "-")
        # EIN Kern: der Dienst laeuft daneben weiter, und die Bilder sind klein.
        cv2.setNumThreads(1)
        cv2.FaceDetectorYN.create(modell, "", (320, 320), GESICHT_SCORE)
        _gesicht_modell = modell
        return ""
    except Exception as e:  # noqa: BLE001
        _gesicht_modell = ""
        return "%s: %s" % (type(e).__name__, str(e)[:200])


def personen(text: str) -> list:
    if _analyzer is None:
        raise RuntimeError("Namenserkennung nicht verfügbar")
    if not text.strip():
        return []
    raus = []
    for r in _analyzer.analyze(text=text, language="de", entities=ARTEN):
        if r.score < MIN_SCORE:
            continue
        raus.append({"start": int(r.start), "end": int(r.end),
                     "typ": str(r.entity_type), "score": round(float(r.score), 3)})
    return raus


# Anonymisierer (backend/anonymisierer.py): lange Texte in Stuecken, damit
# spaCy nicht an seiner Laengengrenze scheitert und ein einzelnes riesiges
# Werkzeugergebnis den Prozess nicht minutenlang belegt. Die Ueberlappung
# faengt einen Namen auf, der genau auf der Schnittkante liegt.
PII_STUECK = 20000
PII_UEBERLAPP = 200
PII_ARTEN = ("PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "CREDIT_CARD")


def _stuecke(text: str):
    """(versatz, stueck) – mit Ueberlappung, damit kein Name zerschnitten wird."""
    if len(text) <= PII_STUECK:
        yield 0, text
        return
    pos = 0
    while pos < len(text):
        yield pos, text[pos:pos + PII_STUECK]
        pos += PII_STUECK - PII_UEBERLAPP


# Haeufige Nachnamen, die zugleich Hauptwoerter sind: hier entscheidet die
# Namenserkennung allein (gemessen 2026-12-22: sonst fielen 17 von 118 Treffern weg).
# Ergaenzt 2026-12-23 ("Brand bittet um Rueckruf" ging im Klartext hinaus). Mit
# Absicht NICHT dabei: Alltagswoerter aus Tickets (Strom, Feld, Block, Freitag …).
_NACHNAME_UND_WORT = frozenset("""
Acker Bach Bauer Baum Becker Berg Bergmann Blum Brandt Braun Brunner Busch Decker Engel Fink
Fischer Förster Frank Fuchs Gärtner Graf Groß Haas Hahn Hammer Hase Herbst Herzog Hirsch Hof Holz
Horn Jäger Kaiser Kaufmann Kern Klein Koch König Kraft Krämer Krug Kühn Lang Lange Lehmann Lorenz
Maurer Meister Metzger Müller Nagel Pfeiffer Pohl Reich Richter Ritter Roth Sauer Schäfer Schmidt
Schmied Schneider Schreiber Schreiner Schulz Schuster Schwarz Seiler Sommer Stein Stern Stock
Straub Strauß Vogel Vogt Wagner Walter Weber Weiß Winkler Winter Wirth Wolf Ziegler Zimmermann
Adler Amann Anger Apel Arndt Bader Baier Balke Bär Barth Bäcker Beck Beil Bender Berger Besen Beyer
Binder Bischof Bischoff Böhm Bohne Born Böttcher Brand Brauer Breuer Brink Brück Buchholz Büchner
Buck Bürger Burg Burger Busse Dachs Degen Dorn Drechsler Dreher Eberle Ecker Eiche Eichel Erdmann
Esser Falk Falke Färber Faust Feder Feldmann Fiedler Fleischer Fleischmann Flügel Förstner Forster
Freund Friedrich Fromm Frosch Funk Funke Fürst Fuß Gabel Gans Geier Geiger Geist Gerber Gerste
Giese Glaser Glück Gold Götz Graben Gruber Gürtler Hafer Hafner Hagen Hammerschmidt Harnisch
Hauptmann Hausmann Hecht Heck Heide Heil Heller Henkel Herold Herrmann Hering Heu Himmel Hirte Hirt
Hoffmann Hofer Hofmann Höfer Hölle Hopf Huber Hübner Hut Huth Igel Imhof Jahn Junge Junker
Kaltenbach Kamm Kapp Karl Käfer Kegel Keil Keller Kellermann Kessel Kessler Keßler Kiefer Kirch
Kirchner Kirsch Klee Klinge Knecht Knopf Knorr Köhler Kohl Köhn Kolb Korn Kramer Kranz Kraus Krause
Krebs Kreuz Krieg Krieger Krone Krüger Kübler Küfer Kugel Kuhn Kunz Küster Lamm Lauer Laub Lechner
Lerche Linde Lindner Löffler Löwe Luchs Ludwig Maier Martin May Mayer Mehl Meier Meiser
Mertens Meyer Michel Mohr Mond Moor Moos Moser Motz Münch Mühle Müllner Nuss Nuß Oster Ott Otto
Pabst Papst Peters Pfaff Pfau Pfeffer Pfeifer Pfeil Pfister Pflüger Pflug Pilz Pfarrer Probst Rabe
Rademacher Rath Rau Raab Rebe Reif Reiter Reis Reuter Riedel Riedl Riemer Riese Rose Rosen Roß Rost
Rupp Ruß Sachs Sack Salz Sand Sander Sattler Sauter Schade Schaller Schatz Schenk Scherer Schilling
Schindler Schirmer Schlegel Schlüter Schmid Schmitt Schmitz Schnabel Schnee Schön Schott Schramm
Schrader Schreier Schröder Schubert Schuhmacher Schüler Schulte Schultheiß Schultz Schulze
Schumacher Schumann Schütz Schütze Schwab Schwabe Schwalbe Schwan Seidel Seifert Senf
Siegel Siegmund Silber Singer Sonne Specht Speck Sperling Spieß Springer Stadler Stahl Stark Stau
Steffen Steiger Steiner Steinmetz Stiefel Stiller Stolz Storch Storm Strauch Strobel Stroh Stumpf
Sturm Suhr Süß Tanne Taube Teich Teufel Thaler Thiele Thoma Thomas Tischler Töpfer Traub Trommler
Ullrich Ulrich Unger Urban Vetter Voigt Volk Vollmer Voß Wacker Wächter Wald Walz Wall Wallner
Wanner Weide Weigel Weiler Wein Weise Weller Wendt Wenzel Werner Wetzel Wiese Wild Winzer Wirtz
Witt Witte Wittmann Wulf Wunder Wunderlich Zander Zeller Zink Zorn Zucker Zwick Zweig
""".split())
_NACHNAMEN_KLEIN = frozenset(n.casefold() for n in _NACHNAME_UND_WORT)


def _ist_nachname(wort: str) -> bool:
    """Steht das Wort – auch im Genitiv ("Brands", "Voss'") – in der Liste?"""
    w = wort.casefold().rstrip("'’")
    return w in _NACHNAMEN_KLEIN or (w.endswith("s") and w[:-1].rstrip("'’") in _NACHNAMEN_KLEIN)


def _nur_hauptwort(doc, start: int, ende: int) -> bool:
    """EIN Wort, das die Wortart-Bestimmung als gewoehnliches Hauptwort liest.

    Live gemessen 2026-12-22: 13 von 14 Fehlalarmen an kurzen Fachtexten
    ("Papierstau", "Rechner haengt", "Problem") waren solche Einzelwoerter
    (``NOUN``), alle erkannten echten Namen dagegen ``PROPN``. Mehrteilige
    Treffer ("Frau Klein") bleiben immer."""
    span = doc.char_span(start, ende, alignment_mode="expand")
    return (span is not None and len(span) == 1 and span[0].pos_ == "NOUN"
            and not _ist_nachname(span[0].text))


def pii(texte: list, arten: list) -> list:
    """Je Text die Presidio-Treffer der gewuenschten Arten (Anonymisierer)."""
    if _analyzer is None:
        raise RuntimeError("Namenserkennung nicht verfügbar")
    arten = [a for a in arten if a in PII_ARTEN] or ["PERSON"]
    raus = []
    for text in texte:
        text = str(text or "")
        funde, gesehen = [], set()
        for versatz, stueck in _stuecke(text):
            if not stueck.strip():
                continue
            nlp = _analyzer.nlp_engine.process_text(stueck, "de")
            for r in _analyzer.analyze(text=stueck, language="de", entities=arten,
                                       nlp_artifacts=nlp):
                if r.score < MIN_SCORE:
                    continue
                if r.entity_type == "PERSON" and _nur_hauptwort(nlp.tokens, r.start, r.end):
                    continue
                schl = (versatz + int(r.start), versatz + int(r.end), str(r.entity_type))
                if schl in gesehen:
                    continue
                gesehen.add(schl)
                funde.append({"start": schl[0], "end": schl[1], "typ": schl[2],
                              "score": round(float(r.score), 3)})
        raus.append(funde)
    return raus


_gliner_modell = None
_gliner_name = ""
# GLiNER liest je Aufruf hoechstens ``max_len`` WOERTER (gliner_config.json, beim
# Modell gliner_multi_pii-v1: 384) und schneidet den Rest mit einer Warnung ab.
# WARUM (ECHT 2026-12-10, gemessen): mit den 20.000-Zeichen-Stuecken von ``pii``
# sah GLiNER von jedem laengeren Text nur den Anfang („Sentence of length 3860 has
# been truncated to 384“) – Namen dahinter blieben dieser Stufe verborgen, ohne
# Luecke im Bericht. Deshalb eigene Fenster nach GLiNERs eigener Wortzerlegung
# (``WhitespaceTokenSplitter``, 0.2.30), deutlich unter der Grenze, weil das
# Sprachmodell darunter je Wort mehrere Teilstuecke braucht und die Labels mitzaehlen.
GLINER_WORT_RE = re.compile(r"\w+(?:[-_]\w+)*|\S")
GLINER_FENSTER = 256
# Ueberlappung in Woertern: ein Name auf der Kante liegt so ganz in einem Fenster
# (max_width des Modells: 12 Woerter je Fund).
GLINER_UEBERLAPP = 32
# Einziger Ort, aus dem ein GLiNER-Modell geladen wird (backend/gliner_modell.WURZEL – kein
# Import, s. Kopf). Der Dienst legt dort nur geprueft ab (feste Revision, sha256; Mythos P17).
GLINER_WURZEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "data", "anonym", "gliner")


def gliner_ordner_pruefen(modell: str) -> str:
    """Nur ein abgelegter Ordner direkt unter GLINER_WURZEL – nie ein Name aus dem Netz."""
    modell = str(modell or "")
    if (not os.path.isabs(modell) or os.path.dirname(modell) != GLINER_WURZEL
            or not re.fullmatch(r"[A-Za-z0-9._-]+", os.path.basename(modell))
            or os.path.islink(modell) or not os.path.isfile(os.path.join(modell, ".fertig"))):
        raise ValueError("GLiNER-Modell nicht geprüft abgelegt")
    return modell


def _torch_threads_begrenzen() -> None:
    """torch auf die OpenMP-Grenze des Prozesses setzen, BEVOR GLiNER rechnet.

    ⚠ WARUM (DEV 2026-12-03, gemessen): der Dienst startet diesen Prozess mit
    ``OMP_THREAD_LIMIT=1`` (``anonymisieren._Helfer._starten``). torch richtet
    seinen Pool trotzdem nach der Kernzahl ein (8) – und GLiNER liefert dann
    STILL eine leere Trefferliste, ohne Fehler (auch mit Grenze 2). Mit
    ``torch.set_num_threads`` auf die Grenze stimmt das Ergebnis wieder, mit
    derselben Rechenlast-Bremse. Ohne Grenze bleibt torch unberuehrt."""
    import os  # noqa: PLC0415
    try:
        grenze = int(os.environ.get("OMP_THREAD_LIMIT") or 0)
    except ValueError:
        grenze = 0
    if grenze < 1:
        return
    import torch  # noqa: PLC0415
    if torch.get_num_threads() > grenze:
        torch.set_num_threads(grenze)


def gliner_fenster(text: str, fenster: int = GLINER_FENSTER, ueberlapp: int = GLINER_UEBERLAPP):
    """(versatz, stueck) – hoechstens ``fenster`` GLiNER-Woerter je Stueck, mit
    ``ueberlapp`` Woertern Ueberlappung. Jedes Wort liegt in mindestens einem Stueck."""
    fenster = max(1, int(fenster))
    ueberlapp = max(0, min(int(ueberlapp), fenster - 1))
    woerter = [(m.start(), m.end()) for m in GLINER_WORT_RE.finditer(text)]
    if not woerter:
        return
    i = 0
    while True:
        ende = min(i + fenster, len(woerter))
        a, b = woerter[i][0], woerter[ende - 1][1]
        yield a, text[a:b]
        if ende >= len(woerter):
            return
        i = ende - ueberlapp


def _gliner_fenstergroesse() -> int:
    """Fenster nie groesser als die Grenze des geladenen Modells."""
    try:
        grenze = int(getattr(getattr(_gliner_modell, "config", None), "max_len", 0) or 0)
    except (TypeError, ValueError):
        grenze = 0
    return min(GLINER_FENSTER, grenze) if grenze > 0 else GLINER_FENSTER


# Kurze Stuecke gehen gebuendelt durch das Modell. WARUM (2026-12-25, ein Kern): die sechs
# Pruefsaetze je Fund (``anonym_ausgang``) kosteten einzeln gut vier Sekunden vor jedem
# Mailversand; im Buendel ein Viertel davon, bei gleichen Treffern. Lange Stuecke bleiben
# einzeln: ein Buendel wird auf das laengste aufgefuellt und braeuchte ein Vielfaches Speicher.
GLINER_BUENDEL = 24
GLINER_BUENDEL_ZEICHEN = 200


def _gliner_vorhersagen(stuecke: list, labels: list, schwelle: float) -> list:
    """Je Stueck die Funde des Modells, in der Reihenfolge von ``stuecke``."""
    raus: list = [None] * len(stuecke)
    kurz = [i for i, s in enumerate(stuecke) if len(s) <= GLINER_BUENDEL_ZEICHEN]
    if len(kurz) > 1:
        antwort = _gliner_modell.inference([stuecke[i] for i in kurz], labels, threshold=schwelle,
                                           batch_size=GLINER_BUENDEL)
        for i, funde in zip(kurz, antwort, strict=True):
            raus[i] = funde
    for i, s in enumerate(stuecke):
        if raus[i] is None:
            raus[i] = _gliner_modell.predict_entities(s, labels, threshold=schwelle)
    return raus


def gliner(texte: list, labels: list, schwelle: float, modell: str) -> list:
    """GLiNER-Namenserkennung (zuschaltbar, Apache-2.0). Das Modell wird erst
    beim ERSTEN Gebrauch geladen – wer den Schalter nie setzt, bezahlt keinen
    Speicher dafuer. Fehlt Paket oder Modell, wirft es: der Aufrufer nennt die
    Luecke, statt still ohne diese Stufe zu laufen."""
    global _gliner_modell, _gliner_name
    modell = gliner_ordner_pruefen(modell)
    if _gliner_modell is None or _gliner_name != modell:
        _torch_threads_begrenzen()
        from gliner import GLiNER  # noqa: PLC0415
        # Lokaler Ordner als model_id: GLiNER nimmt einen vorhandenen Ordner ohne Download
        # und setzt model_dir selbst (ein eigenes model_dir= wirft in 0.2.30). Ohne Netz:
        # der Prozess laeuft mit HF_HUB_OFFLINE=1.
        _gliner_modell = GLiNER.from_pretrained(modell, local_files_only=True)
        _gliner_name = modell
    labels = [str(x) for x in labels if str(x).strip()] or ["person"]
    groesse = _gliner_fenstergroesse()
    texte = [str(t or "") for t in texte]
    stuecke = [(i, versatz, stueck) for i, text in enumerate(texte)
               for versatz, stueck in gliner_fenster(text, groesse)]
    ergebnisse = _gliner_vorhersagen([x[2] for x in stuecke], labels, schwelle)
    je_text: list = [[] for _ in texte]
    for (i, versatz, _stueck), funde in zip(stuecke, ergebnisse, strict=True):
        je_text[i].append((versatz, funde))
    raus = []
    for teile in je_text:
        funde, gesehen = [], set()
        for versatz, treffer in teile:
            for e in treffer:
                schl = (versatz + int(e["start"]), versatz + int(e["end"]), str(e["label"]))
                if schl in gesehen:      # derselbe Fund aus zwei Fenstern
                    continue
                gesehen.add(schl)
                funde.append({"start": schl[0], "end": schl[1], "typ": schl[2],
                              "score": round(float(e.get("score", 0)), 3)})
        raus.append(funde)
    return raus


def _faktor(breite: int, hoehe: int) -> int:
    """Hochskalieren fuer kleine Gesichter – gemessen, nicht geschaetzt.

    YuNet findet ein Gesicht direkt erst ab rund 30 px. Am 2026-10-27 auf DEV:
    ein Profilbild von 40 px (Gesicht ~12 px) wird erst mit Faktor 3 gefunden,
    48/64 px schon mit Faktor 2, 32 px auch mit 3 nicht. Ein Bildschirmausschnitt
    mit Kontaktliste ist genau dieser Fall. Grosse Ausschnitte werden nicht
    vergroessert – dort sind die Gesichter gross, und die Rechenzeit waechst mit
    der Flaeche.
    """
    seite = max(breite, hoehe)
    if seite <= 1000:
        return 3
    if seite <= 2000:
        return 2
    return 1


def gesichter(pfad: str) -> list:
    if not _gesicht_modell:
        raise RuntimeError("Gesichtserkennung nicht verfügbar")
    import cv2
    bild = cv2.imread(pfad, cv2.IMREAD_COLOR)
    if bild is None:
        raise RuntimeError("Bild nicht lesbar")
    h, w = bild.shape[:2]
    fak = _faktor(w, h)
    if fak > 1:
        bild = cv2.resize(bild, (w * fak, h * fak), interpolation=cv2.INTER_CUBIC)
    hh, ww = bild.shape[:2]
    det = cv2.FaceDetectorYN.create(_gesicht_modell, "", (ww, hh), GESICHT_SCORE)
    _, funde = det.detect(bild)
    raus = []
    for f in (funde if funde is not None else []):
        raus.append([float(f[0]) / fak, float(f[1]) / fak,
                     float(f[2]) / fak, float(f[3]) / fak, round(float(f[14]), 3)])
    return raus


def main() -> int:
    modell = sys.argv[1] if len(sys.argv) > 1 else ""
    fehler = {}
    f = _presidio_laden()
    if f:
        fehler["personen"] = f
    f = _gesichter_laden(modell)
    if f:
        fehler["gesichter"] = f
    _antwort({"bereit": True, "personen": _analyzer is not None,
              "gesichter": bool(_gesicht_modell), "fehler": fehler})
    for zeile in sys.stdin:
        zeile = zeile.strip()
        if not zeile:
            continue
        try:
            auftrag = json.loads(zeile)
            op = auftrag.get("op")
            if op == "personen":
                _antwort({"ok": True, "treffer": personen(str(auftrag.get("text") or ""))})
            elif op == "pii":
                _antwort({"ok": True, "treffer": pii(auftrag.get("texte") or [],
                                                     auftrag.get("arten") or ["PERSON"])})
            elif op == "gliner":
                _antwort({"ok": True, "treffer": gliner(auftrag.get("texte") or [],
                                                        auftrag.get("labels") or [],
                                                        float(auftrag.get("schwelle") or 0.5),
                                                        str(auftrag.get("modell") or ""))})
            elif op == "gesichter":
                _antwort({"ok": True, "boxen": gesichter(str(auftrag.get("pfad") or ""))})
            else:
                _antwort({"ok": False, "fehler": "unbekannte Operation"})
        except Exception as e:  # noqa: BLE001
            _antwort({"ok": False, "fehler": "%s: %s" % (type(e).__name__, str(e)[:200])})
    return 0


if __name__ == "__main__":
    sys.exit(main())
