#!/usr/bin/env python3
"""Loesungsarchiv: Jira-Bereiche samt Bestand in andere Konfigurationen umziehen.

Anlass (Betreiber 2026-12-10): seit es mehrere Konfigurationen gibt, sollen die
bisher in EINER Konfiguration gesammelten Bereiche in eigene umziehen – mit ihren
Auswertungen, ohne ein Ticket neu durchs Modell zu schicken.

    python3 -I deploy/loesungsarchiv_umziehen.py --von team-a \\
        --bereich PRJC=team-c --bereich PRJB=team-b \\
        [--werte-uebernehmen] [--einschalten] [--anwenden]

Ohne ``--anwenden`` ist es ein TROCKENLAUF: er zaehlt nur, was wohin ginge.
Konfigurationen werden ueber Kennung oder Namen angegeben.

WAS WOHIN GEHT
* ``verarbeitet`` (Ticket -> Eintrag) nach dem Bereich des Ticketschluessels.
* Ein Eintrag nur aus Tickets eines umziehenden Bereichs zieht GANZ um –
  Kennung, Zaehler und veroeffentlichte Datei (``rag_datei``) gehen mit.
* Ein GEMISCHTER Eintrag (Tickets aus mehreren Bereichen) wird AUFGETEILT
  (Betreiberentscheid 2026-12-10): jede Konfiguration bekommt ihn mit IHREN
  Tickets, Text und Loesung bleiben, der Zaehler zaehlt nur die eigenen. Die
  veroeffentlichte Datei bleibt bei dem Teil, der in der Quelle bleibt; bleibt
  dort nichts, beim groessten Teil – sonst gehoerte sie niemandem mehr.
* Die Eintragskennung bleibt in jedem Teil dieselbe (Kennungen gelten je
  Konfiguration) – ein Teil laesst sich so ueber alle Konfigurationen verfolgen.
* ``vektoren.npz`` wird in jedes Ziel KOPIERT: der Vorrat ist nach Texthash
  geschluesselt und an das Modell gebunden, das erste Speichern im Ziel
  beschneidet ihn auf die eigenen Eintraege. Sonst kodierte der erste Lauf
  zehntausende Eintraege neu.

⚠ HIER WIRD NICHTS VEROEFFENTLICHT UND KEIN AUFTRAG ANGELEGT. Die Dateien in den
Wissensordnern zieht die Schranke des NAECHSTEN Laufs der jeweiligen
Konfiguration nach (sie entfernt die alte Datei, wenn der Pfad wechselt, und
stoesst den EINEN Indizierweg an). Ein Indexlauf aus diesem Prozess ginge am
FAISS-Index im Speicher des Dienstes vorbei, und der Cron-Bestand gehoert dem
Dienst – ein zweites Objekt hier wuerde ihn ueberschreiben (Register). Den
Zeitplan einer eingeschalteten Konfiguration legt ihr "Speichern" in der
Oberflaeche an.

⚠ NUR STANDARDBIBLIOTHEK + ``backend.loesungsarchiv`` (das selbst nichts aus
``backend`` laedt). ``backend.config`` wuerde beim Import die Live-settings.json
zurueckschreiben; ``einstellungen_pruefen`` zieht die Wissensgruppen nach –
deshalb werden die Einstellungen hier roh geaendert, nur in den genannten Feldern.

⚠ NICHT WAEHREND EINES LAUFS: geschrieben wird nur unter der Dateisperre JEDER
beteiligten Konfiguration (``_sperre_nehmen``, gilt ueber Prozessgrenzen).
Vorher werden Stand und Einstellungen aller Beteiligten gesichert
(``*.vor-umzug-<zeit>.json`` in deren Ordnern). Ziele muessen LEER sein –
zusammenfuehren mit vorhandenem Bestand ist bewusst nicht vorgesehen.

Exit: 0 fertig · 2 konnte nicht laufen · 3 ein Lauf ist aktiv (nichts geschrieben).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(os.environ.get("JARVIS_DIR", Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from backend import loesungsarchiv as la  # noqa: E402


class UmzugFehler(Exception):
    """Vorbedingung verletzt – es wurde nichts geschrieben."""


def _bereich(key) -> str:
    return str(key or "").split("-")[0]


def konfig_finden(angabe: str) -> str:
    """Kennung zu Kennung oder Namen (ohne Gross/Klein); ``UmzugFehler`` sonst."""
    a = str(angabe or "").strip()
    treffer = []
    for kid in la.konfig_ids():
        with la.konfig(kid):
            name = la.einstellungen()["name"]
        if a == kid or (name and a.casefold() == name.casefold()):
            treffer.append(kid)
    if len(treffer) != 1:
        raise UmzugFehler(f"Konfiguration {a!r} nicht eindeutig gefunden ({len(treffer)} Treffer).")
    return treffer[0]


def aufteilen(stand: dict, zuordnung: dict[str, str]) -> dict:
    """Reine Rechnung, aendert ``stand`` nicht. ``zuordnung``: Bereich -> Ziel.

    Rueckgabe: {quelle: {verarbeitet, eintraege}, ziele: {kid: {...}},
    geaendert: [eid] (in der Quelle verkleinert), weg: [eid] (aus der Quelle
    ganz entfernt), zahlen: {...}}."""
    quelle = {"verarbeitet": {}, "eintraege": {}}
    ziele = {z: {"verarbeitet": {}, "eintraege": {}} for z in set(zuordnung.values())}
    geaendert, weg = [], []
    z = Counter()
    for key, v in stand.get("verarbeitet", {}).items():
        ziel = zuordnung.get(_bereich(key))
        (ziele[ziel] if ziel else quelle)["verarbeitet"][key] = copy.deepcopy(v)
    for eid, e in stand.get("eintraege", {}).items():
        tickets = e.get("tickets") or []
        teile: dict[str, list] = defaultdict(list)
        rest = []
        for t in tickets:
            ziel = zuordnung.get(_bereich(t.get("key")))
            (teile[ziel] if ziel else rest).append(t)
        if int(e.get("zaehler") or 0) != len(tickets):
            z["zaehler_abweichend"] += 1
        if not teile:
            quelle["eintraege"][eid] = copy.deepcopy(e)
            continue
        ganz = not rest and len(teile) == 1
        # Wer die veroeffentlichte Datei weiterfuehrt: die Quelle, solange dort
        # etwas bleibt; sonst der groesste Teil (bei Gleichstand der erste Bereich).
        traeger = None if rest else max(teile, key=lambda k: len(teile[k]))
        for ziel, tt in teile.items():
            neu = copy.deepcopy(e)
            neu["tickets"] = copy.deepcopy(tt)
            if not ganz:
                neu["zaehler"] = len(tt)
            if ziel != traeger:
                neu["rag_datei"] = ""
            ziele[ziel]["eintraege"][eid] = neu
            z["ziel_" + ("ganz" if ganz else "teil")] += 1
            if neu.get("rag_datei"):
                z["ziel_veroeffentlicht"] += 1
        if rest:
            alt = copy.deepcopy(e)
            alt["tickets"] = copy.deepcopy(rest)
            alt["zaehler"] = len(rest)
            quelle["eintraege"][eid] = alt
            geaendert.append(eid)
            z["quelle_verkleinert"] += 1
        else:
            weg.append(eid)
            z["gemischt_ganz_umgezogen" if len(teile) > 1 else "quelle_entfernt"] += 1
    return {"quelle": quelle, "ziele": ziele, "geaendert": geaendert, "weg": weg, "zahlen": dict(z)}


def _tickets(eintraege: dict) -> Counter:
    return Counter(t.get("key") for e in eintraege.values() for t in e.get("tickets") or [])


def erhalten(vorher: dict, plan: dict) -> list[str]:
    """Erhaltungspruefung: jeder Ticketverweis und jedes verarbeitete Ticket
    steht danach GENAU einmal irgendwo. Rueckgabe: Liste der Verstoesse."""
    teile = [plan["quelle"], *plan["ziele"].values()]
    fehler = []
    v_nach = Counter(k for t in teile for k in t["verarbeitet"])
    # Counter ueber die SCHLUESSEL: Counter(dict) naehme die Werte als Anzahl.
    if v_nach != Counter(list(vorher.get("verarbeitet", {}))):
        fehler.append("verarbeitete Tickets nicht erhalten")
    t_nach = Counter()
    for t in teile:
        t_nach += _tickets(t["eintraege"])
    if t_nach != _tickets(vorher.get("eintraege", {})):
        fehler.append("Ticketverweise nicht erhalten")
    return fehler


def _sichern(ort: Path, name: str, stempel: str) -> str:
    q = ort / name
    if not q.is_file():
        return ""
    ziel = q.with_name(f"{q.stem}.vor-umzug-{stempel}{q.suffix}")
    shutil.copy2(q, ziel)
    return str(ziel)


def _kopieren(quelle: Path, ziel: Path) -> None:
    tmp = ziel.with_name(ziel.name + ".tmp")
    shutil.copy2(quelle, tmp)
    os.replace(tmp, ziel)


def umziehen(von: str, zuordnung_angabe: dict[str, str], werte_uebernehmen: bool = False,
             einschalten: bool = False, anwenden: bool = False) -> dict:
    """Siehe Modulkopf. Wirft ``UmzugFehler`` / ``la.LaufAktiv`` (nichts geschrieben)."""
    quelle = konfig_finden(von)
    zuordnung = {}
    for b, z in zuordnung_angabe.items():
        b = str(b).strip().upper()
        if not la._BEREICH_RE.match(b):
            raise UmzugFehler(f"Ungültiger Bereich {b!r}.")
        zuordnung[b] = konfig_finden(z)
    if quelle in zuordnung.values():
        raise UmzugFehler("Quelle und Ziel sind dieselbe Konfiguration.")
    ziele = sorted(set(zuordnung.values()))
    beteiligt = [quelle, *ziele]

    sperren: list[tuple[str, int]] = []
    try:
        for kid in beteiligt:
            with la.konfig(kid):
                try:
                    fd = la._sperre_nehmen()
                except OSError as e:
                    raise UmzugFehler(f"Sperrdatei nicht nutzbar: {e}") from e
            if fd is None:
                raise la.LaufAktiv(f"Für {kid} läuft gerade ein Lauf – es wurde nichts geschrieben.")
            sperren.append((kid, fd))

        with la.konfig(quelle):
            q_st = la._json_lesen(la._ort() / "einstellungen.json", {})
            stand = la._stand_laden()
        fehlt = [b for b in zuordnung if b not in (q_st.get("bereiche") or [])]
        if fehlt:
            raise UmzugFehler(f"Bereich {', '.join(fehlt)} gehört nicht zur Quelle.")
        z_st = {}
        for z in ziele:
            with la.konfig(z):
                z_st[z] = la._json_lesen(la._ort() / "einstellungen.json", {})
                s = la._stand_laden()
                entw = la._ort() / "entwuerfe"
                if s["verarbeitet"] or s["eintraege"] or (entw.is_dir() and any(entw.iterdir())):
                    raise UmzugFehler(f"Ziel {z} hat schon einen Bestand – zusammenführen ist nicht vorgesehen.")
            fremd = [b for b in (z_st[z].get("bereiche") or [])
                     if zuordnung.get(b) != z]
            if fremd:
                raise UmzugFehler(f"Ziel {z} hat schon eigene Bereiche ({', '.join(fremd)}).")

        plan = aufteilen(stand, zuordnung)
        verstoesse = erhalten(stand, plan)
        if verstoesse:
            raise UmzugFehler("Erhaltungsprüfung: " + "; ".join(verstoesse))
        bericht = {
            "quelle": quelle, "zuordnung": zuordnung, "anwenden": anwenden, **plan["zahlen"],
            "vorher": {"verarbeitet": len(stand["verarbeitet"]), "eintraege": len(stand["eintraege"])},
            "quelle_nachher": {k: len(v) for k, v in plan["quelle"].items()},
            "ziele": {z: {k: len(v) for k, v in plan["ziele"][z].items()} for z in ziele},
            "sicherungen": [],
        }
        if not anwenden:
            return bericht

        stempel = time.strftime("%Y%m%d-%H%M%S")
        for kid in beteiligt:
            with la.konfig(kid):
                for name in ("stand.json", "einstellungen.json"):
                    s = _sichern(la._ort(), name, stempel)
                    if s:
                        bericht["sicherungen"].append(s)

        # Erst die ZIELE vollstaendig, dann die Quelle: bricht es dazwischen ab,
        # steht alles noch in der Quelle (doppelt, nicht verloren); die
        # Sicherungen stellen den Ausgangszustand her.
        q_ort = la._ort(quelle)
        for z in ziele:
            with la.konfig(z):
                la._ordner_anlegen()
                for eid, e in plan["ziele"][z]["eintraege"].items():
                    la._entwurf_schreiben(eid, e)
                if (q_ort / la.VEKTOR_DATEI).is_file():
                    _kopieren(q_ort / la.VEKTOR_DATEI, la._ort() / la.VEKTOR_DATEI)
                la._stand_speichern({"version": stand.get("version", 1), **plan["ziele"][z],
                                     "bereiche": [b for b, zz in zuordnung.items() if zz == z]})
        with la.konfig(quelle):
            for eid in plan["geaendert"]:
                la._entwurf_schreiben(eid, plan["quelle"]["eintraege"][eid])
            neu = {k: v for k, v in stand.items() if k not in ("verarbeitet", "eintraege")}
            neu.update(plan["quelle"])
            neu["bereiche"] = [b for b in (neu.get("bereiche") or q_st.get("bereiche") or [])
                               if b not in zuordnung]
            la._stand_speichern(neu)
            for eid in plan["weg"]:
                try:
                    la._entwurf_pfad(eid).unlink()
                except FileNotFoundError:
                    pass
            # Einstellungen roh, nur die genannten Felder (siehe Modulkopf).
            q_st["bereiche"] = [b for b in q_st.get("bereiche") or [] if b not in zuordnung]
            la._json_schreiben(la._ort() / "einstellungen.json", q_st)
        for z in ziele:
            st = z_st[z]
            st["bereiche"] = list(dict.fromkeys([*(st.get("bereiche") or []),
                                                 *(b for b, zz in zuordnung.items() if zz == z)]))
            if werte_uebernehmen:
                for feld in ("start", "schwelle"):
                    if feld in q_st:
                        st[feld] = q_st[feld]
            if einschalten:
                # Dieselbe Bedingung wie ``einstellungen_pruefen`` fuer "aktiv".
                if st.get("bereiche") and st.get("start") and st.get("gruppen"):
                    st["aktiv"] = True
                else:
                    bericht.setdefault("nicht_eingeschaltet", []).append(z)
            with la.konfig(z):
                la._json_schreiben(la._ort() / "einstellungen.json", st)

        # Nachmessen an der PLATTE, nicht am Plan.
        teile = []
        for kid in beteiligt:
            with la.konfig(kid):
                s = la._stand_laden()
                teile.append({"verarbeitet": s["verarbeitet"], "eintraege": s["eintraege"]})
                fehlen = [eid for eid in s["eintraege"] if not la._entwurf_pfad(eid).is_file()]
                if fehlen:
                    bericht.setdefault("entwuerfe_fehlen", {})[kid] = len(fehlen)
        probe = {"quelle": teile[0], "ziele": dict(zip(ziele, teile[1:]))}
        bericht["nachgemessen"] = erhalten(stand, probe) or "erhalten"
        return bericht
    finally:
        for _, fd in sperren:
            la._sperre_frei(fd)


def main() -> int:
    arg = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    arg.add_argument("--von", required=True, help="Quell-Konfiguration (Kennung oder Name)")
    arg.add_argument("--bereich", action="append", default=[], metavar="BEREICH=ZIEL",
                     help="Bereich und Ziel-Konfiguration (Kennung oder Name), mehrfach")
    arg.add_argument("--werte-uebernehmen", action="store_true",
                     help="Startdatum und Schwellwert der Quelle in die Ziele uebernehmen")
    arg.add_argument("--einschalten", action="store_true", help="Ziele einschalten")
    arg.add_argument("--anwenden", action="store_true", help="wirklich schreiben (sonst nur zaehlen)")
    a = arg.parse_args()
    zuordnung = {}
    for b in a.bereich:
        if "=" not in b:
            print(f"ABBRUCH: --bereich erwartet BEREICH=ZIEL, nicht {b!r}")
            return 2
        k, v = b.split("=", 1)
        zuordnung[k] = v
    if not zuordnung:
        print("ABBRUCH: kein --bereich angegeben")
        return 2
    try:
        erg = umziehen(a.von, zuordnung, a.werte_uebernehmen, a.einschalten, a.anwenden)
    except la.LaufAktiv as e:
        print(f"ABBRUCH: {e}")
        return 3
    except (UmzugFehler, la.ArchivFehler) as e:
        print(f"ABBRUCH: {e}")
        return 2
    print(json.dumps(erg, indent=1, ensure_ascii=False))
    if not a.anwenden:
        print("Trockenlauf: nichts geschrieben. Zum Schreiben: --anwenden")
    elif erg.get("nachgemessen") != "erhalten":
        print("⚠ NACHMESSUNG ABWEICHEND – Sicherungen siehe oben")
        return 1
    else:
        print("Die Wissensordner und der Index folgen im nächsten Lauf jeder Konfiguration.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
