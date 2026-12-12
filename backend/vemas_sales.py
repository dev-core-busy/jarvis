"""Sales-Assistent im VEMAS-Bereich (``/vemas``, Container "Sales-Assistent").

Anlass (Betreiber 2026-12-12): ein Ideensteckbrief des Vertriebs wuenscht eine
KI-Assistenzschicht NEBEN dem CRM – VEMAS bleibt fuehrendes System. Umgesetzt
sind die sechs Bausteine, die sich allein aus den VEMAS-Daten bedienen lassen:

* ``lead``              – Lead aus Freitext/Notiz erfassen (strukturiert, zum
                          Pruefen und Kopieren; es wird NICHTS angelegt),
* ``naechste_schritte`` – priorisierte naechste Schritte mit Begruendung,
* ``forecast``          – gewichtete Pipeline und Risikohinweise,
* ``white_space``       – ungenutzte Module / Cross-Selling je Kunde,
* ``besuch``            – Kurzbriefing fuer einen Kundenbesuch,
* ``zusammenfassung``   – Gespraechsnotiz oder Kundenhistorie verdichten.

Bewusst NICHT gebaut (Entscheid des Betreibers 2026-12-12): Tourenplanung mit
Routingdienst (externer Dienst, Auftragsverarbeitung), Zielerreichung je
Mitarbeitendem (mitbestimmungspflichtig; KI zur Leistungsbewertung waere nach
der EU-KI-Verordnung Hochrisiko) und eine Sicht ueber weitere CRM-Systeme.
Der gemeinsame Vorspann verbietet deshalb ausdruecklich jede Bewertung oder
Rangfolge von Personen.

Drei Festlegungen, die der Endpunkt in ``main.py`` durchsetzt (nicht dieses
Modul – hier stehen nur Katalog, Auftrag und das Lesen des Leads):

1. **Nur lesend.** Der Lauf traegt ``vemas: True`` wie ``/api/vemas/ask``; ein
   ``vemas_write`` scheitert dort an ``wirkung.ohne_dialog`` (keine
   Bestaetigungskarte auf dieser Seite). Der Vorspann sagt es zusaetzlich.
2. **Nur internes Modell.** Der Lauf steht im Merkmal ``sensibel`` – damit
   wechselt der Agent auf ein internes Profil, der Riegel in ``llm.py`` sperrt
   jedes externe, und Inhalte bleiben nicht in Protokollen liegen
   (Kontaktdaten, Konditionen, Gespraechsnotizen).
3. **Lead nur anzeigen.** Das Modell liefert die Felder zwischen Marken mit
   einer Kennung JE LAUF (``lead_lesen``); ein Datensatz aus VEMAS kann die
   Marke nicht vorwegnehmen, weil er die Kennung nicht kennt.

Katalog und Auftraege liegen hier und nicht in ``i18n.js`` – dieselbe Begruendung
wie in ``vemas_analyses``: Titel und Auftrag muessen zusammenpassen, also EINE
Quelle mit beiden Sprachen.
"""

from __future__ import annotations

import json
import re

# Hoechstlaengen der Eingaben. Der Freitext traegt eine Gespraechsnotiz oder
# eine E-Mail – 8000 Zeichen reichen fuer beides, ohne den Auftrag zu sprengen.
MAX_KUNDE = 200
MAX_TEXT = 8000

# Eingabe-Arten je Funktion:
#   "pflicht"  – ohne diese Angabe laeuft die Funktion nicht,
#   "optional" – Feld wird angeboten,
#   ""         – Feld wird nicht angeboten.
# ``eins_von`` = mindestens eines der beiden Felder muss gefuellt sein.
FUNKTIONEN: list[dict] = [
    {
        "id": "lead", "kunde": "", "text": "pflicht",
        "de": {
            "title": "Lead aus Notiz erfassen",
            "desc": "Aus einer Notiz, E-Mail oder Gesprächsmitschrift werden Kunde, "
                    "Ansprechpartner, Kontaktart, Produkte, Wert und nächster Schritt "
                    "erkannt und mit VEMAS abgeglichen. Du prüfst das Ergebnis und "
                    "übernimmst es selbst – angelegt wird nichts.",
            "text_label": "Notiz, E-Mail oder Mitschrift",
            "task": "Erkenne aus dem Text unten einen Vertriebs-Lead. Pruefe LESEND in "
                    "VEMAS, ob es den Kunden und den Ansprechpartner schon gibt, und "
                    "uebernimm dann deren Schreibweise und die Kundennummer. Lege "
                    "NICHTS an. Was der Text nicht hergibt, bleibt leer – rate nicht.",
        },
        "en": {
            "title": "Capture a lead from a note",
            "desc": "Customer, contact, contact type, products, value and next step are "
                    "extracted from a note, e-mail or call transcript and matched "
                    "against VEMAS. You check the result and enter it yourself – "
                    "nothing is created.",
            "text_label": "Note, e-mail or transcript",
            "task": "Extract a sales lead from the text below. Check READ-ONLY in VEMAS "
                    "whether the customer and the contact already exist and, if so, use "
                    "their spelling and the customer number. Create NOTHING. Whatever "
                    "the text does not state stays empty – do not guess.",
        },
    },
    {
        "id": "naechste_schritte", "kunde": "optional", "text": "optional",
        "de": {
            "title": "Meine nächsten Schritte",
            "desc": "Die wichtigsten nächsten Schritte aus offenen Angeboten, "
                    "Verkaufschancen und Aktivitäten – priorisiert und jeweils mit "
                    "Begründung aus den Daten.",
            "text_label": "Einschränkung (optional)",
            "task": "Ermittle aus offenen Angeboten, Verkaufschancen, Aktivitaeten und "
                    "Besuchen hoechstens zehn naechste Schritte und ordne sie nach "
                    "Dringlichkeit. Typische Anlaesse: grosses Angebot ohne Aktivitaet "
                    "seit mehr als 30 Tagen, ueberschrittener Abschlusstermin, "
                    "Verkaufschance ohne Phasenwechsel seit langem, wichtiger Kunde ohne "
                    "Besuch in den letzten sechs Monaten. Beschraenke dich auf Vorgaenge, "
                    "die dem angemeldeten VEMAS-Benutzer zugeordnet sind, wenn die Daten "
                    "das erlauben; sonst sage, dass die Liste alle Vorgaenge umfasst. "
                    "Antworte als Tabelle: Rang, Kunde, Vorgang, Schritt, Begruendung "
                    "(mit dem Datum oder Wert, auf dem sie beruht).",
        },
        "en": {
            "title": "My next steps",
            "desc": "The most important next steps from open quotations, opportunities "
                    "and activities – prioritised, each with a reason taken from the data.",
            "text_label": "Restriction (optional)",
            "task": "From open quotations, opportunities, activities and visits, derive at "
                    "most ten next steps and order them by urgency. Typical triggers: a "
                    "large quotation without activity for more than 30 days, an overdue "
                    "close date, an opportunity stuck in the same stage for a long time, an "
                    "important customer without a visit in the last six months. Restrict "
                    "yourself to items assigned to the signed-in VEMAS user if the data "
                    "allows it; otherwise state that the list covers all items. Answer as a "
                    "table: rank, customer, item, step, reason (with the date or value it "
                    "is based on).",
        },
    },
    {
        "id": "forecast", "kunde": "optional", "text": "optional",
        "de": {
            "title": "Forecast und Risiken der Pipeline",
            "desc": "Gewichtete Pipeline für das laufende Zieljahr nach Monat und Phase, "
                    "dazu Risikohinweise wie überschrittene Abschlusstermine oder "
                    "stagnierende Verkaufschancen.",
            "text_label": "Einschränkung (optional)",
            "task": "Erstelle den gewichteten Forecast fuer das laufende Zieljahr "
                    "(01.01. bis 31.12. des aktuellen Jahres): offene Verkaufschancen und "
                    "Angebote nach erwartetem Abschlussmonat und Phase, Volumen und "
                    "gewichtetes Volumen. Nimm die Wahrscheinlichkeit je Vorgang aus "
                    "VEMAS; fehlt sie, nenne die angenommene Wahrscheinlichkeit je Phase "
                    "ausdruecklich. Gibt es abgeschlossene Vorgaenge (gewonnen/verloren), "
                    "nenne die tatsaechliche Abschlussquote je Phase daneben. Liste danach "
                    "die Risiken: ueberschrittene Abschlusstermine, Vorgaenge ohne "
                    "Aktivitaet seit mehr als 30 Tagen, lange ohne Phasenwechsel. "
                    "Vergleiche KEINE Personen oder Teams.",
        },
        "en": {
            "title": "Pipeline forecast and risks",
            "desc": "Weighted pipeline for the current target year by month and stage, "
                    "plus risk indicators such as overdue close dates or stalled "
                    "opportunities.",
            "text_label": "Restriction (optional)",
            "task": "Build the weighted forecast for the current target year (1 January to "
                    "31 December of the current year): open opportunities and quotations "
                    "by expected close month and stage, volume and weighted volume. Take "
                    "the probability per item from VEMAS; if it is missing, state the "
                    "assumed probability per stage explicitly. If closed items (won/lost) "
                    "exist, show the actual win rate per stage next to it. Then list the "
                    "risks: overdue close dates, items without activity for more than 30 "
                    "days, items stuck in a stage for a long time. Do NOT compare people "
                    "or teams.",
        },
    },
    {
        "id": "white_space", "kunde": "pflicht", "text": "",
        "de": {
            "title": "White Space und Cross-Selling",
            "desc": "Welche Module oder Produkte ein Bestandskunde noch nicht nutzt und "
                    "welche vergleichbare Kunden zusätzlich haben – als begründete "
                    "Vorschläge.",
            "task": "Ermittle fuer den genannten Kunden die installierten bzw. "
                    "vertraglich genutzten Produkte und Module und gleiche sie mit dem "
                    "Portfolio in VEMAS ab. Suche danach vergleichbare Kunden (Branche, "
                    "Groesse, aehnlicher Bestand) und nenne Produkte, die dort ueblich "
                    "sind und hier fehlen. Antworte als Tabelle: Produkt, Begruendung "
                    "(welche Daten dafuer sprechen), Anzahl vergleichbarer Kunden mit "
                    "diesem Produkt.",
        },
        "en": {
            "title": "White space and cross-selling",
            "desc": "Which modules or products an existing customer does not use yet and "
                    "which comparable customers additionally have – as reasoned suggestions.",
            "task": "Determine the installed or contracted products and modules of the "
                    "named customer and compare them with the portfolio in VEMAS. Then look "
                    "for comparable customers (industry, size, similar installed base) and "
                    "name products that are common there and missing here. Answer as a "
                    "table: product, reason (which data supports it), number of comparable "
                    "customers with this product.",
        },
    },
    {
        "id": "besuch", "kunde": "pflicht", "text": "optional",
        "de": {
            "title": "Besuchsbriefing",
            "desc": "Kurzbriefing für einen Kundenbesuch: Ansprechpartner, letzte "
                    "Kontakte, offene Angebote und Vorgänge, Gesprächsansätze.",
            "text_label": "Anlass des Besuchs (optional)",
            "task": "Erstelle ein Kurzbriefing fuer einen Besuch beim genannten Kunden: "
                    "Stammdaten in einer Zeile, Ansprechpartner mit Funktion, die letzten "
                    "Kontakte und Besuche mit Datum, offene Angebote und Verkaufschancen, "
                    "offene Tickets oder Forderungen, installierte Produkte. Schliesse mit "
                    "drei bis fuenf Gespraechsansaetzen, jeder mit der Beobachtung aus den "
                    "Daten, auf der er beruht. Hoechstens eine Seite.",
        },
        "en": {
            "title": "Visit briefing",
            "desc": "Short briefing for a customer visit: contacts, recent interactions, "
                    "open quotations and items, conversation starters.",
            "text_label": "Purpose of the visit (optional)",
            "task": "Write a short briefing for a visit to the named customer: master data "
                    "in one line, contacts with their role, the most recent contacts and "
                    "visits with dates, open quotations and opportunities, open tickets or "
                    "receivables, installed products. Close with three to five "
                    "conversation starters, each with the observation from the data it is "
                    "based on. One page at most.",
        },
    },
    {
        "id": "zusammenfassung", "kunde": "optional", "text": "optional", "eins_von": True,
        "de": {
            "title": "Zusammenfassung",
            "desc": "Fasst eine Gesprächsnotiz zusammen oder verdichtet die "
                    "Kundenhistorie aus VEMAS: Kernaussagen, Vereinbarungen, offene "
                    "Punkte, nächste Schritte.",
            "text_label": "Gesprächsnotiz (oder leer lassen und einen Kunden nennen)",
            "task": "Fasse zusammen. Steht unten ein Text, ist er die Grundlage: "
                    "Kernaussagen, Vereinbarungen, offene Punkte, naechste Schritte mit "
                    "Verantwortlichem, sofern genannt. Ist nur ein Kunde genannt, "
                    "verdichte dessen Historie aus VEMAS (Kontakte, Angebote, Auftraege, "
                    "Tickets der letzten zwoelf Monate) in dieselbe Gliederung. Ist "
                    "beides genannt, ordne die Notiz in die Historie des Kunden ein.",
        },
        "en": {
            "title": "Summary",
            "desc": "Summarises a call note or condenses the customer history from VEMAS: "
                    "key points, agreements, open points, next steps.",
            "text_label": "Call note (or leave empty and name a customer)",
            "task": "Summarise. If a text is given below, it is the basis: key points, "
                    "agreements, open points, next steps with the person responsible if "
                    "named. If only a customer is named, condense their history from VEMAS "
                    "(contacts, quotations, orders, tickets of the last twelve months) into "
                    "the same structure. If both are given, place the note in the context "
                    "of the customer's history.",
        },
    },
]

# Gemeinsamer Vorspann. Die drei Grundsaetze stehen hier EINMAL, damit sie
# zwischen den Funktionen nicht auseinanderlaufen. Schritt (1) wie in
# vemas_analyses: ohne ihn raet das Modell Ressourcenpfade.
_VORSPANN = {
    "de": (
        "Du bist Vertriebsassistenz und liest ein VEMAS.NET-System LESEND ueber dessen "
        "REST-Schnittstelle. Vorgehen: (1) Ermittle ZUERST mit 'vemas_resources', welche "
        "Ressourcen hinterlegt sind; reicht das nicht, 'vemas_discover'. RATE KEINE "
        "PFADE. (2) Hole die Daten mit 'vemas_query' in sinnvoll begrenzter Menge. "
        "Grundsaetze, die immer gelten: Du schlaegst vor, der Mensch entscheidet – jede "
        "Empfehlung traegt eine nachvollziehbare Begruendung aus den gelesenen Daten. Du "
        "schreibst NICHTS in VEMAS und legst nichts an. Du bewertest KEINE Mitarbeitenden: "
        "keine Leistungsbeurteilung, keine Rangfolge oder Vergleiche von Personen, keine "
        "Zielerreichung einzelner Personen. Erfinde keine Zahlen; was nicht ermittelbar "
        "war, nennst du ausdruecklich."
    ),
    "en": (
        "You are a sales assistant reading a VEMAS.NET system READ-ONLY via its REST "
        "interface. Procedure: (1) FIRST use 'vemas_resources' to find the configured "
        "resources; if that is not enough, 'vemas_discover'. DO NOT GUESS PATHS. (2) Fetch "
        "the data with 'vemas_query' in a sensibly limited volume. Principles that always "
        "apply: you suggest, the human decides – every recommendation carries a traceable "
        "reason from the data you read. You write NOTHING to VEMAS and create nothing. You "
        "do NOT assess employees: no performance assessment, no ranking or comparison of "
        "people, no target achievement of individuals. Never invent figures; state "
        "explicitly what could not be determined."
    ),
}

# Felder des Leads: Name -> Art. Die Reihenfolge ist die der Anzeige und der
# CSV-Spalten in vemas_sales.js – dort steht dieselbe Liste (Waechter prueft
# den Gleichstand).
LEAD_FELDER: list[tuple[str, str]] = [
    ("kunde", "text"),
    ("kundennummer", "text"),
    ("ansprechpartner", "text"),
    ("funktion", "text"),
    ("kontaktdaten", "text"),
    ("kontaktart", "art"),
    ("produkte", "liste"),
    ("wert_eur", "zahl"),
    ("naechster_schritt", "text"),
    ("faellig", "datum"),
    ("in_vemas", "janein"),
    ("unsicher", "liste"),
]

KONTAKTARTEN = ("telefon", "email", "messe", "demo", "besuch", "kampagne", "sonstiges")

_MAX_FELD = 300
_MAX_LISTE = 20

_KENNUNG = re.compile(r"^[0-9a-f]{8}$")


def _lang(lang: str) -> str:
    """Alles ausser ``en`` ist Deutsch (wie ``vemas_analyses._lang``)."""
    return "en" if str(lang or "").strip().lower().startswith("en") else "de"


def finden(funktion_id: str) -> dict | None:
    """Funktion nach Id (None, wenn unbekannt)."""
    for f in FUNKTIONEN:
        if f["id"] == funktion_id:
            return f
    return None


def katalog(lang: str = "de") -> dict:
    """Funktionen in EINER Sprache, samt den Eingabefeldern, die sie brauchen."""
    lg = _lang(lang)
    out = []
    for f in FUNKTIONEN:
        t = f[lg]
        out.append({
            "id": f["id"], "title": t["title"], "desc": t["desc"],
            "kunde": f["kunde"], "text": f["text"], "eins_von": bool(f.get("eins_von")),
            "text_label": t.get("text_label", ""),
        })
    return {"lang": lg, "funktionen": out,
            "lead_felder": [n for n, _ in LEAD_FELDER], "kontaktarten": list(KONTAKTARTEN)}


def eingabe_fehlt(f: dict, kunde: str, text: str) -> str:
    """Welche Pflichtangabe fehlt? ``""`` = alles da, sonst
    ``kunde`` | ``text`` | ``eins_von``."""
    kunde, text = (kunde or "").strip(), (text or "").strip()
    if f.get("eins_von") and not kunde and not text:
        return "eins_von"
    if f["kunde"] == "pflicht" and not kunde:
        return "kunde"
    if f["text"] == "pflicht" and not text:
        return "text"
    return ""


def _lead_format(lg: str, kennung: str) -> str:
    """Die Vorgabe fuer den Lead-Block. Eine Zeile JSON zwischen Marken mit der
    Kennung dieses Laufs – mehrzeiliges JSON verlor schon einmal seine
    schliessenden Klammern in einer Anzeige-Bereinigung (Register)."""
    felder = ", ".join(n for n, _ in LEAD_FELDER)
    arten = "|".join(KONTAKTARTEN)
    if lg == "en":
        return ("OUTPUT FORMAT (always applies): first two or three sentences on what you "
                "found in VEMAS. Then exactly one line\n[[LEAD:%s]]{...}[[/LEAD:%s]]\nwith "
                "a JSON object on ONE line and the fields %s. kontaktart is one of %s. "
                "produkte and unsicher are lists of strings (unsicher = names of the fields "
                "you are not sure about). wert_eur is a number or null. faellig is a date "
                "YYYY-MM-DD or empty. in_vemas is true if the customer was found in VEMAS. "
                "Empty text fields are \"\"." % (kennung, kennung, felder, arten))
    return ("AUSGABEFORMAT (gilt immer): zuerst zwei bis drei Saetze, was du in VEMAS "
            "gefunden hast. Danach genau eine Zeile\n[[LEAD:%s]]{...}[[/LEAD:%s]]\nmit "
            "einem JSON-Objekt in EINER Zeile und den Feldern %s. kontaktart ist eines von "
            "%s. produkte und unsicher sind Listen von Texten (unsicher = Namen der Felder, "
            "bei denen du dir nicht sicher bist). wert_eur ist eine Zahl oder null. faellig "
            "ist ein Datum JJJJ-MM-TT oder leer. in_vemas ist true, wenn der Kunde in VEMAS "
            "gefunden wurde. Leere Textfelder sind \"\"." % (kennung, kennung, felder, arten))


def auftrag(f: dict, kunde: str = "", text: str = "", anweisungen: str = "",
            lang: str = "de", kennung: str = "") -> str:
    """Arbeitsauftrag fuer den Agenten.

    Reihenfolge wie in ``vemas_analyses.build_task``: Vorspann, Funktion,
    Eingaben, persoenliche Anweisungen – Spaeteres praezisiert Frueheres. Das
    Lead-Format steht als LETZTES: eine persoenliche Anweisung ("antworte immer
    als Tabelle") darf die Marken nicht verdraengen, sonst kommt kein Lead an."""
    lg = _lang(lang)
    t = f[lg]
    teile = [_VORSPANN[lg], ("FUNCTION" if lg == "en" else "FUNKTION") + ": "
             + t["title"] + "\n" + t["task"]]
    kunde = (kunde or "").strip()[:MAX_KUNDE]
    text = (text or "").strip()[:MAX_TEXT]
    if kunde and f["kunde"]:
        teile.append(("Customer" if lg == "en" else "Kunde") + ": " + kunde)
    if text and f["text"]:
        lbl = t.get("text_label") or ("Text" if lg == "en" else "Text")
        teile.append(lbl + ":\n" + text)
    ins = (anweisungen or "").strip()
    if ins:
        lbl = ("Personal instructions of the user (apply unless they contradict the "
               "principles above)" if lg == "en" else
               "Persoenliche Anweisungen des Benutzers (gelten, soweit sie den "
               "Grundsaetzen oben nicht widersprechen)")
        teile.append(lbl + ":\n" + ins[:4000])
    if f["id"] == "lead":
        if not _KENNUNG.match(kennung or ""):
            raise ValueError("Lead-Auftrag ohne gueltige Kennung")
        teile.append(_lead_format(lg, kennung))
    return "\n\n".join(teile)


def _text(v) -> str:
    if isinstance(v, str):
        return v.strip()[:_MAX_FELD]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)[:_MAX_FELD]
    return ""


def _liste(v) -> list[str]:
    if isinstance(v, str):
        v = [p for p in re.split(r"[,;\n]", v)]
    if not isinstance(v, (list, tuple)):
        return []
    out = []
    for x in v:
        s = _text(x)
        if s and s not in out:
            out.append(s)
        if len(out) >= _MAX_LISTE:
            break
    return out


_BETRAG = re.compile(r"^\s*(\d{1,3}(?:[.\s']\d{3})+|\d+)(?:,(\d+))?\s*(?:€|EUR|eur|Euro)?\s*$")


def _zahl(v):
    """Betrag als Zahl oder None. Nimmt auch "50.000 €" (deutsche Schreibweise)
    an – das Modell liefert den Wert mal als Zahl, mal als Text."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if v >= 0 else None
    if isinstance(v, str):
        m = _BETRAG.match(v)
        if m:
            ganz = re.sub(r"[.\s']", "", m.group(1))
            return float(ganz + "." + m.group(2)) if m.group(2) else int(ganz)
    return None


_DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normieren(roh: dict) -> dict:
    """Jedes Feld auf seine Art pruefen – ein Pflichtfeld wird am TYP geprueft,
    nicht an "nicht leer" (Register: Liste als Python-Text im Stand)."""
    out: dict = {}
    for name, art in LEAD_FELDER:
        v = roh.get(name)
        if art == "text":
            out[name] = _text(v)
        elif art == "liste":
            out[name] = _liste(v)
        elif art == "zahl":
            out[name] = _zahl(v)
        elif art == "datum":
            s = _text(v)
            out[name] = s if _DATUM.match(s) else ""
        elif art == "janein":
            out[name] = v if isinstance(v, bool) else None
        elif art == "art":
            s = _text(v).lower()
            out[name] = s if s in KONTAKTARTEN else ("sonstiges" if s else "")
    # Was das Modell als unsicher meldet, darf nur auf bekannte Felder zeigen.
    bekannt = {n for n, _ in LEAD_FELDER}
    out["unsicher"] = [u for u in out["unsicher"] if u in bekannt]
    return out


def lead_lesen(antwort: str, kennung: str) -> tuple[dict | None, str]:
    """Holt den Lead-Block dieses Laufs aus der Antwort.

    Rueckgabe ``(lead, rest)``: ``lead`` ist das normierte Feld-Dict oder
    ``None`` (kein Block, kaputtes JSON, kein Objekt, kein einziges Feld
    gefuellt); ``rest`` ist die Antwort OHNE jeden Block dieses Laufs.
    Gilt der LETZTE Block – davor kann das Modell das Format zitiert haben."""
    antwort = antwort or ""
    if not _KENNUNG.match(kennung or ""):
        return None, antwort.strip()
    k = re.escape(kennung)
    muster = re.compile(r"\[\[LEAD:%s\]\](.*?)\[\[/LEAD:%s\]\]" % (k, k), re.S)
    treffer = list(muster.finditer(antwort))
    rest = muster.sub("", antwort).strip()
    if not treffer:
        return None, rest
    roh = treffer[-1].group(1).strip()
    roh = re.sub(r"^```(?:json)?\s*|\s*```$", "", roh).strip()
    try:
        obj = json.loads(roh)
    except (ValueError, TypeError):
        return None, rest
    if not isinstance(obj, dict):
        return None, rest
    lead = _normieren(obj)
    if not any(lead[n] for n, art in LEAD_FELDER if art in ("text", "liste") and n != "unsicher"):
        return None, rest
    return lead, rest
