"""Mustererkennung: Befunde und Belege einer Analyse im Chat abfragen.

Die Werkzeuge sind duenn; die Logik liegt in ``backend.muster_*`` (Ablage,
Einlesen, Analyse) – der Skill-Loader laedt nur ``main.py`` als Datei,
Geschwistermodule waeren nicht importierbar.

SCHRANKE wie auf der Seite /muster (``main.muster_zugang``): Freigabe
(Sicherheit → Berechtigungen, Spalte „Mustererkennung") UND Besitz der Analyse
(Ersteller oder Administrator, ``muster_ablage.holen``). Der Auftraggeber kommt
aus der lauf-isolierten Bindung des Agenten (``agent._actor_cv``), nicht aus
einem Attribut des geteilten Agenten. Ohne Bindung: abgewiesen (fail-closed).

Angelegt und gestartet wird eine Analyse auf der Seite (Drop-Zonen); der Chat
liest Ergebnisse. Ein Lauf kostet Rechenzeit und einen Modellaufruf – ihn aus
dem Chat anzustossen, bliebe ein Weg ohne Sicht auf die Quellen.
"""
import asyncio

from backend.tools.base import BaseTool


def _zugang() -> dict:
    try:
        from backend.agent import _actor_cv  # noqa: PLC0415
        gebunden = _actor_cv.get()
    except Exception:  # noqa: BLE001
        gebunden = None
    user = (gebunden[0] if gebunden else "") or ""
    if not user:
        return {"darf": False, "user": "", "grund": "Dieser Lauf hat keinen angemeldeten Auftraggeber."}
    try:
        from backend import main as _m  # noqa: PLC0415
        z = dict(_m.muster_zugang(user))
    except Exception as e:  # noqa: BLE001
        return {"darf": False, "user": user, "grund": f"Berechtigung nicht bestimmbar ({e})."}
    z["user"] = user
    if not z.get("darf"):
        z["grund"] = ("Die Mustererkennung ist für dich nicht freigeschaltet (Einstellungen → "
                      "Sicherheit → Berechtigungen, Spalte „Mustererkennung“).")
    return z


def _abgewiesen(z: dict) -> str:
    return "Zugriff verweigert: " + (z.get("grund") or "kein Zugang.")


def _analyse_finden(z: dict, kennung: str):
    """Analyse ueber Kennung oder Namen (ohne Gross/Klein) – nur eigene bzw. als
    Admin alle. Rueckgabe (meta, fehlertext)."""
    from backend import muster_ablage as A  # noqa: PLC0415
    k = (kennung or "").strip()
    liste = A.liste(z["user"], bool(z.get("admin")))
    if not liste:
        return None, "Es gibt noch keine Analyse. Angelegt wird sie auf der Seite „Mustererkennung“ (Portal)."
    if not k:
        if len(liste) == 1:
            return liste[0], ""
        return None, "Bitte die Analyse nennen. Vorhanden: " + "; ".join(f"{m['name']} ({m['id']})" for m in liste[:20])
    for m in liste:
        if m["id"] == k or m["name"].lower() == k.lower():
            return m, ""
    teil = [m for m in liste if k.lower() in m["name"].lower()]
    if len(teil) == 1:
        return teil[0], ""
    return None, "Analyse nicht gefunden. Vorhanden: " + "; ".join(f"{m['name']} ({m['id']})" for m in liste[:20])


_HINWEIS = ("Hinweis: Die Befunde sind rechnerische Auffälligkeiten (Häufigkeit, zeitliche Folge, "
            "Ähnlichkeit). Eine zeitliche Folge belegt keine Ursache – nenne das, wenn du daraus "
            "Schlüsse ziehst, und verweise auf die Belege.")


class MusterAnalysenTool(BaseTool):
    @property
    def name(self):
        return "muster_analysen"

    @property
    def description(self):
        return ("Listet die Mustererkennungs-Analysen des Benutzers mit ihren Quellen (Name, Zahl der "
                "Dokumente, Wissensgruppen) und dem Stand des letzten Laufs.")

    def parameters_schema(self):
        return {"type": "OBJECT", "properties": {}}

    async def execute(self, **kwargs):
        from backend import muster_ablage as A  # noqa: PLC0415
        from backend import muster_analyse as M  # noqa: PLC0415
        z = await asyncio.to_thread(_zugang)
        if not z.get("darf"):
            return _abgewiesen(z)
        liste = await asyncio.to_thread(A.liste, z["user"], bool(z.get("admin")))
        if not liste:
            return "Es gibt noch keine Analyse. Angelegt wird sie auf der Seite „Mustererkennung“ (Portal)."
        z_ = []
        for m in liste[:30]:
            lauf = m.get("lauf") or {}
            stand = "läuft" if M.laeuft(m["id"]) else (lauf.get("phase") or "noch nie gelaufen")
            qs = "; ".join(f"{q['name']}: {q.get('dokumente', 0)} Dokumente"
                           + (f", {len(q['gruppen'])} Wissensgruppe(n)" if q.get("gruppen") else "")
                           for q in m.get("quellen") or [])
            z_.append(f"- {m['name']} (Kennung {m['id']}, Besitzer {m.get('besitzer')}): Stand {stand}. "
                      f"Quellen: {qs or 'keine'}")
        return "\n".join(z_)


class MusterBefundeTool(BaseTool):
    @property
    def name(self):
        return "muster_befunde"

    @property
    def description(self):
        return ("Zeigt die Befunde einer Mustererkennungs-Analyse: Hypothesen der KI-Deutung, zeitliche "
                "Häufungen nach einem Ereignis in einer anderen Quelle (z. B. Tickets nach einer "
                "Code-Änderung), Wellen in Themen-Clustern mit möglichen Auslösern, quellübergreifende "
                "Begriffe und Themen-Cluster – je mit Kennung (z1, w1, c3, q2) und Belegen.")

    def parameters_schema(self):
        return {"type": "OBJECT", "properties": {
            "analyse": {"type": "STRING", "description": "Name oder Kennung der Analyse (leer, wenn es nur eine gibt)."},
            "art": {"type": "STRING", "description": "Optional nur eine Art: zeit, welle, quer, cluster, deutung."},
        }}

    async def execute(self, analyse: str = "", art: str = "", **kwargs):
        from backend import muster_ablage as A  # noqa: PLC0415
        from backend import muster_analyse as M  # noqa: PLC0415
        if kwargs:
            return "Unbekannte Parameter: " + ", ".join(sorted(kwargs))
        z = await asyncio.to_thread(_zugang)
        if not z.get("darf"):
            return _abgewiesen(z)
        meta, fehler = await asyncio.to_thread(_analyse_finden, z, analyse)
        if not meta:
            return fehler
        e = await asyncio.to_thread(A.ergebnis_lesen, meta["id"])
        if not e:
            return f"Die Analyse „{meta['name']}“ hat noch kein Ergebnis – der Lauf wird auf der Seite gestartet."
        namen = {q["id"]: q["name"] for q in meta.get("quellen") or []}
        art = (art or "").strip().lower()
        bef = e.get("befunde") or {}
        if art in ("zeit", "welle", "quer", "cluster"):
            bef = {art: bef.get(art, [])}
        z_ = [f"Analyse „{meta['name']}“ (Kennung {meta['id']}), Stand des Laufs: "
              f"{e.get('einstellungen', {}).get('fenster_tage', '?')} Tage Vergleichsfenster.", _HINWEIS]
        for s in e.get("statistik") or []:
            z_.append(f"Quelle {s['name']}: {s['dokumente']} Dokumente, {s['datiert']} mit Datum"
                      + (f" ({s['von']} bis {s['bis']})" if s.get("von") else ""))
        if art in ("", "deutung"):
            for h in (e.get("deutung") or {}).get("hypothesen") or []:
                z_.append(f"HYPOTHESE ({h['sicherheit']}): {h['titel']} – {h['aussage']} "
                          f"[Befunde: {', '.join(h['befunde'])}] Prüfen: {h.get('pruefen', '')}")
        if art != "deutung":
            text = M.befunde_text(bef if art else e.get("befunde") or {}, namen, maximal=80)
            z_.append(text or "Keine Befunde dieser Art.")
        z_.append("Belege lassen sich mit muster_dokument im Volltext lesen (Quelle-Kennung + Dokument-Kennung).")
        return "\n".join(z_)


class MusterFrageTool(BaseTool):
    @property
    def name(self):
        return "muster_frage"

    @property
    def description(self):
        return ("Beantwortet eine Frage über eine Mustererkennungs-Analyse aus deren Graph: sucht die "
                "Begriffe der Frage im Begriffsindex aller Quellen und liefert passende Befunde und "
                "Dokumente (Titel, Datum, Auszug). Für Fragen wie „Welche Tickets hängen mit der "
                "Änderung an X zusammen?“ oder „Was steht in den Quellen zu Y?“.")

    def parameters_schema(self):
        return {"type": "OBJECT", "properties": {
            "frage": {"type": "STRING", "description": "Die Frage bzw. die Begriffe, um die es geht."},
            "analyse": {"type": "STRING", "description": "Name oder Kennung der Analyse (leer, wenn es nur eine gibt)."},
        }, "required": ["frage"]}

    async def execute(self, frage: str = "", analyse: str = "", **kwargs):
        from backend import muster_analyse as M  # noqa: PLC0415
        if kwargs:
            return "Unbekannte Parameter: " + ", ".join(sorted(kwargs))
        if not (frage or "").strip():
            return "Keine Frage angegeben."
        z = await asyncio.to_thread(_zugang)
        if not z.get("darf"):
            return _abgewiesen(z)
        meta, fehler = await asyncio.to_thread(_analyse_finden, z, analyse)
        if not meta:
            return fehler
        k = await asyncio.to_thread(M.frage_kontext, meta["id"], frage[:2000])
        if k.get("fehler"):
            return k["fehler"]
        namen = {q["id"]: q["name"] for q in meta.get("quellen") or []}
        if not k["begriffe"]:
            return ("Keiner der Begriffe der Frage kommt in den Quellen mehrfach vor. "
                    "Mit muster_befunde lassen sich alle Befunde ansehen.")
        z_ = [f"Analyse „{meta['name']}“ – gefundene Begriffe: {', '.join(k['begriffe'])}", _HINWEIS]
        if k["befunde"]:
            z_.append("Passende Befunde (Details mit muster_befunde): " + ", ".join(k["befunde"]))
        for d in k["dokumente"]:
            z_.append(f"[{namen.get(d['q'], d['q'])} · {d['q']}/{d['d']} · {d.get('datum') or 'ohne Datum'}] "
                      f"{d.get('titel')}: {(d.get('auszug') or '').strip()[:400]}")
        return "\n".join(z_)


# Ein Aufruf liefert ein FENSTER des Belegs. Bis 2026-12-02 schnitt das Werkzeug
# stumm bei 8.000 Zeichen ab und der Agent danach bei 5.000 – gemeldet wurde dann
# "5000 von 8000", auch wenn der Beleg 20.000 lang war, und einen Weg zum Rest gab
# es nicht. Das Fenster samt Kopf bleibt unter ``ergebnis_max``, damit der Agent
# nicht noch einmal kappt.
_FENSTER = 4500


def _zahl(wert) -> int:
    """``ab`` vom Modell: Zahl, Zahl als Text oder Unsinn (dann von vorn)."""
    try:
        return max(0, int(float(str(wert or 0).strip())))
    except (ValueError, OverflowError):
        return 0


class MusterDokumentTool(BaseTool):
    ergebnis_max = 6000

    @property
    def name(self):
        return "muster_dokument"

    @property
    def description(self):
        return ("Liest einen Beleg einer Mustererkennungs-Analyse (Quelle- und Dokument-Kennung aus einem "
                "Befund). Lange Belege kommen in Abschnitten; das Ergebnis nennt die Gesamtlänge und den "
                "Wert von 'ab' für den nächsten Abschnitt.")

    def parameters_schema(self):
        return {"type": "OBJECT", "properties": {
            "analyse": {"type": "STRING", "description": "Name oder Kennung der Analyse."},
            "quelle": {"type": "STRING", "description": "Kennung der Quelle (12 Zeichen)."},
            "dokument": {"type": "STRING", "description": "Kennung des Dokuments (z. B. d00042)."},
            "ab": {"type": "INTEGER", "description": "Optional: ab diesem Zeichen weiterlesen (Vorgabe 0)."},
        }, "required": ["quelle", "dokument"]}

    async def execute(self, analyse: str = "", quelle: str = "", dokument: str = "", ab=0, **kwargs):
        from backend import muster_analyse as M  # noqa: PLC0415
        if kwargs:
            return "Unbekannte Parameter: " + ", ".join(sorted(kwargs))
        z = await asyncio.to_thread(_zugang)
        if not z.get("darf"):
            return _abgewiesen(z)
        meta, fehler = await asyncio.to_thread(_analyse_finden, z, analyse)
        if not meta:
            return fehler
        if not any(q.get("id") == quelle for q in meta.get("quellen") or []):
            return "Unbekannte Quelle in dieser Analyse."
        d = await asyncio.to_thread(M.dokument_holen, meta["id"], quelle, dokument)
        if not d:
            return "Dokument nicht gefunden."
        text = d.get("text") or ""
        ab = _zahl(ab)
        if ab and ab >= len(text):
            return f"Der Beleg hat nur {len(text)} Zeichen – ab {ab} steht nichts mehr."
        bis = min(len(text), ab + _FENSTER)
        # VOR dem Inhalt: hinten schnitte eine Kappung den Hinweis weg.
        umfang = ""
        if ab or bis < len(text):
            umfang = f"Umfang: Zeichen {ab + 1} bis {bis} von {len(text)}"
            umfang += f" – weiter mit ab={bis}\n" if bis < len(text) else " (Ende des Belegs)\n"
        return (f"{str(d.get('titel'))[:300]}\n"
                f"Datum: {d.get('datum') or 'unbekannt'} ({str(d.get('datum_quelle') or '-')[:100]})\n"
                f"Herkunft: {str(d.get('herkunft'))[:400]}\n{umfang}\n{text[ab:bis]}")


def get_tools():
    return [MusterAnalysenTool(), MusterBefundeTool(), MusterFrageTool(), MusterDokumentTool()]
