#!/usr/bin/env python3
"""Waechter: deploy/loesungsarchiv_umziehen.py – Bereiche samt Bestand umziehen.

GEMESSEN WIRD DIE WIRKUNG im Sandkasten: das ECHTE ``backend.loesungsarchiv``
(Ablage auf ein Wegwerf-Verzeichnis umgebogen) und das ECHTE Werkzeug. Der
Bestand der Quelle enthaelt jede Form, die der Umzug unterscheidet: Eintrag
ganz in einem umziehenden Bereich (veroeffentlicht), Eintrag ganz in einem
bleibenden, gemischter Eintrag mit bleibendem Rest (veroeffentlicht), gemischter
Eintrag OHNE bleibenden Rest ueber zwei Ziele (veroeffentlicht), Ticket ohne
Loesung (nur ``verarbeitet``).

Zusagen (Betreiberentscheid 2026-12-10):
  * Trockenlauf schreibt NICHTS (Byte-Vergleich aller Dateien).
  * Gemischte Eintraege werden aufgeteilt, Zaehler je Teil = eigene Tickets.
  * Jedes verarbeitete Ticket und jeder Ticketverweis steht danach genau einmal.
  * Die veroeffentlichte Datei hat genau EINEN Traeger.
  * Entwuerfe, Vektoren, Einstellungen (Bereiche, Start, Schwelle, Ein) folgen;
    Wissensgruppen der Ziele bleiben unberuehrt; Sicherungen liegen vorher da.
  * Abbruchfaelle (Ziel nicht leer, fremder Bereich, Sperre belegt) schreiben nichts.

Lauf:  python3 tests/test_loesungsarchiv_umzug.py   (Exit 0 gruen, 1 rot, 2 nicht pruefbar)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
OK = FAIL = 0


def check(desc, cond, info=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  \033[32m✓\033[0m {desc}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {desc}" + (f" – {info}" if info != "" else ""))


def section(t):
    print(f"\n\033[1m{t}\033[0m")


SAND = Path(tempfile.mkdtemp(prefix="larch-umzug-"))
import backend.loesungsarchiv as la  # noqa: E402
la._wurzel = lambda: SAND / "loesungsarchiv"  # type: ignore[assignment]
_spec = importlib.util.spec_from_file_location("umzug", ROOT / "deploy" / "loesungsarchiv_umziehen.py")
um = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(um)

section("0. Sandkasten")
if not str(la._wurzel()).startswith(tempfile.gettempdir()) or "backend.config" in sys.modules:
    print("ABBRUCH: Ablage zeigt nicht in den Sandkasten oder backend.config geladen (Exit 2)")
    sys.exit(2)
check("Positivkontrolle: Ablage im Sandkasten, kein backend.config geladen", True)

Q, Z1, Z2 = "standard", "aaaa0001", "bbbb0002"


def schreiben(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def ticket(k):
    return {"key": k, "link": f"https://jira.beispiel.de/browse/{k}", "geloest": "2026-10-01"}


def eintrag(titel, keys, rag=""):
    return {"titel": titel, "problem": "P " + titel, "loesung": "1. L " + titel, "schlagworte": ["x"],
            "zaehler": len(keys), "tickets": [ticket(k) for k in keys], "angelegt": 1.0,
            "aktualisiert": 2.0, "rag_datei": rag, "datenschutz": la.DATENSCHUTZ_STAND}


def aufbauen():
    if (SAND / "loesungsarchiv").exists():
        shutil.rmtree(SAND / "loesungsarchiv")
    w = SAND / "loesungsarchiv"
    schreiben(w / "einstellungen.json", {"name": "team-a", "aktiv": True, "bereiche": ["PRJB", "PRJC", "PRJA"],
                                         "start": "2016-01-01", "schwelle": 3, "je_lauf": 300,
                                         "cron": "30 2 * * *", "gruppen": ["alt"], "angelegt": 1.0})
    for kid, name, gr in ((Z1, "team-c", "g-c"), (Z2, "team-b", "g-b")):
        schreiben(w / "konfig" / kid / "einstellungen.json",
                  {"name": name, "aktiv": False, "bereiche": [], "start": "", "schwelle": 10, "je_lauf": 300,
                   "cron": "30 2 * * *", "gruppen": [gr], "angelegt": 2.0 if kid == Z1 else 3.0})
    eintraege = {
        "a00000000001": eintrag("nur C", ["PRJC-1", "PRJC-2"], rag="data/rag/alt/loesungsarchiv/PRJC/a1.md"),
        "a00000000002": eintrag("nur A", ["PRJA-1", "PRJA-2", "PRJA-3"], rag="data/rag/alt/x/a2.md"),
        "a00000000003": eintrag("A und C", ["PRJA-4", "PRJC-3", "PRJC-4"], rag="data/rag/alt/x/a3.md"),
        "a00000000004": eintrag("C und B", ["PRJB-1", "PRJC-5", "PRJB-2"], rag="data/rag/alt/x/a4.md"),
        "a00000000005": eintrag("nur B", ["PRJB-3"]),
    }
    verarbeitet = {}
    for eid, e in eintraege.items():
        for t in e["tickets"]:
            verarbeitet[t["key"]] = {"eintrag": eid, "wann": 5.0, "updated": "2026-10-02T10:00:00.000+0200"}
    verarbeitet["PRJC-9"] = {"eintrag": "", "wann": 5.0, "updated": ""}       # ohne Loesung
    verarbeitet["PRJA-9"] = {"eintrag": "", "wann": 5.0, "updated": ""}
    schreiben(w / "stand.json", {"version": 1, "verarbeitet": verarbeitet, "eintraege": eintraege,
                                 "bereiche": ["PRJB", "PRJC", "PRJA"], "letzter_lauf": {"wann": 9.0, "ok": True}})
    (w / "entwuerfe").mkdir(parents=True)
    with la.konfig(Q):
        for eid, e in eintraege.items():
            la._entwurf_schreiben(eid, e)
    (w / "vektoren.npz").write_bytes(b"VEKTORDATEI")
    return eintraege, verarbeitet


def abdruck() -> dict:
    return {str(p.relative_to(SAND)): hashlib.md5(p.read_bytes()).hexdigest()
            for p in sorted(SAND.rglob("*")) if p.is_file() and p.name != "lauf.sperre"}


ZU = {"PRJC": "team-c", "prjb": "team-b"}

# Ablauf in EINER Funktion: wirft eine Sabotage mitten darin, zaehlt das als FAIL
# mit Grund statt als Absturz ohne Bilanzzeile (Register).
def _ablauf():
    global E0, V0

    # ════════════════════════════════════════════════════════════════════════════
    section("1. Trockenlauf")
    E0, V0 = aufbauen()
    vor = abdruck()
    tr = um.umziehen("TEAM-A", ZU, True, True, anwenden=False)
    check("⚠ Trockenlauf schreibt nichts (Byte-Vergleich)", abdruck() == vor)
    check("Namen ohne Gross/Klein aufgeloest", tr["quelle"] == Q and tr["zuordnung"] == {"PRJC": Z1, "PRJB": Z2},
          tr.get("zuordnung"))
    check("Trockenlauf zaehlt je Ziel", tr["ziele"] == {Z1: {"verarbeitet": 6, "eintraege": 3},
                                                         Z2: {"verarbeitet": 3, "eintraege": 2}}, tr["ziele"])
    check("…und was in der Quelle bleibt", tr["quelle_nachher"] == {"verarbeitet": 5, "eintraege": 2},
          tr["quelle_nachher"])

    # ════════════════════════════════════════════════════════════════════════════
    section("2. Anwenden")
    er = um.umziehen("team-a", ZU, True, True, anwenden=True)
    check("Nachmessung an der Platte: erhalten", er.get("nachgemessen") == "erhalten", er.get("nachgemessen"))
    check("keine fehlenden Entwuerfe", not er.get("entwuerfe_fehlen"), er.get("entwuerfe_fehlen"))


    def st(kid):
        with la.konfig(kid):
            return la._stand_laden(), la._json_lesen(la._ort() / "einstellungen.json", {})


    sq, eq = st(Q)
    s1, e1 = st(Z1)
    s2, e2 = st(Z2)
    alle = [sq, s1, s2]
    v_alle = [k for s in alle for k in s["verarbeitet"]]
    check("⚠ jedes verarbeitete Ticket genau einmal", sorted(v_alle) == sorted(V0), len(v_alle))
    check("verarbeitet nach Bereich verteilt",
          {k.split("-")[0] for k in s1["verarbeitet"]} == {"PRJC"} and {k.split("-")[0] for k in s2["verarbeitet"]} == {"PRJB"}
          and {k.split("-")[0] for k in sq["verarbeitet"]} == {"PRJA"})
    check("Ticket ohne Loesung zieht mit um", s1["verarbeitet"].get("PRJC-9") == V0["PRJC-9"])
    refs = sorted(t["key"] for s in alle for e in s["eintraege"].values() for t in e["tickets"])
    check("⚠ jeder Ticketverweis genau einmal",
          refs == sorted(t["key"] for e in E0.values() for t in e["tickets"]), refs)
    check("Eintrag ganz in CIS zieht GANZ um (Zaehler, Datei bleiben)",
          s1["eintraege"].get("a00000000001", {}).get("zaehler") == 2
          and s1["eintraege"]["a00000000001"]["rag_datei"] == E0["a00000000001"]["rag_datei"]
          and "a00000000001" not in sq["eintraege"])
    check("bleibender Eintrag unveraendert in der Quelle", sq["eintraege"].get("a00000000002") == E0["a00000000002"])
    e3q, e3z = sq["eintraege"].get("a00000000003", {}), s1["eintraege"].get("a00000000003", {})
    check("⚠ gemischt mit Rest: aufgeteilt, Zaehler je Teil",
          [t["key"] for t in e3q.get("tickets", [])] == ["PRJA-4"] and e3q.get("zaehler") == 1
          and [t["key"] for t in e3z.get("tickets", [])] == ["PRJC-3", "PRJC-4"] and e3z.get("zaehler") == 2, (e3q, e3z))
    check("⚠ gemischt mit Rest: die Datei bleibt bei der Quelle, das Ziel veroeffentlicht neu",
          e3q.get("rag_datei") == E0["a00000000003"]["rag_datei"] and e3z.get("rag_datei") == "")
    check("Text und Loesung bleiben in beiden Teilen",
          e3q.get("loesung") == e3z.get("loesung") == E0["a00000000003"]["loesung"])
    e4a, e4b = s1["eintraege"].get("a00000000004", {}), s2["eintraege"].get("a00000000004", {})
    check("gemischt ohne Rest: auf beide Ziele verteilt, aus der Quelle weg",
          [t["key"] for t in e4a.get("tickets", [])] == ["PRJC-5"] and e4b.get("zaehler") == 2
          and "a00000000004" not in sq["eintraege"])
    check("⚠ gemischt ohne Rest: genau EIN Traeger der Datei (der groessere Teil)",
          e4b.get("rag_datei") == E0["a00000000004"]["rag_datei"] and e4a.get("rag_datei") == "", (e4a, e4b))
    for kid, s in ((Q, sq), (Z1, s1), (Z2, s2)):
        with la.konfig(kid):
            da = {p.stem for p in (la._ort() / "entwuerfe").glob("*.md")}
        check(f"Entwuerfe in {kid} genau fuer die eigenen Eintraege", da == set(s["eintraege"]), (sorted(da), sorted(s["eintraege"])))
    with la.konfig(Z1):
        t3 = la._entwurf_pfad("a00000000003").read_text(encoding="utf-8")
    check("Entwurf im Ziel nennt nur seine Tickets", "PRJC-3" in t3 and "PRJA-4" not in t3 and "Vorkommen: 2" in t3)
    check("Vektoren in jedes Ziel kopiert, Quelle behaelt sie",
          all((la._ort(k) / "vektoren.npz").read_bytes() == b"VEKTORDATEI" for k in (Q, Z1, Z2)))
    check("Quelle: Bereiche ohne die umgezogenen, Rest unveraendert",
          eq["bereiche"] == ["PRJA"] and eq["gruppen"] == ["alt"] and eq["aktiv"] is True and eq["schwelle"] == 3)
    check("⚠ Ziele: Bereich, Start und Schwelle uebernommen, eingeschaltet",
          e1["bereiche"] == ["PRJC"] and e2["bereiche"] == ["PRJB"] and e1["start"] == e2["start"] == "2016-01-01"
          and e1["schwelle"] == e2["schwelle"] == 3 and e1["aktiv"] is e2["aktiv"] is True, (e1, e2))
    check("⚠ Wissensgruppen der Ziele unberuehrt", e1["gruppen"] == ["g-c"] and e2["gruppen"] == ["g-b"])
    check("Namen und Anlegezeit bleiben (Reihenfolge)", e1["name"] == "team-c" and la.konfig_ids() == [Q, Z1, Z2])
    check("letzter Lauf bleibt bei der Quelle", sq.get("letzter_lauf") == {"wann": 9.0, "ok": True} and "letzter_lauf" not in s1)
    check("Stand der Quelle nennt nur noch ihre Bereiche", sq.get("bereiche") == ["PRJA"], sq.get("bereiche"))
    check("Sicherungen von Stand und Einstellungen vorher angelegt",
          len(er["sicherungen"]) == 4 and all(Path(p).is_file() for p in er["sicherungen"])
          and json.loads(Path(next(p for p in er["sicherungen"] if "stand.vor-umzug" in p)).read_text())["eintraege"] == E0,
          er["sicherungen"])
    with la.konfig(Z1):
        check("das Ergebnis liest der Archivcode normal (Einstellungen der Konfiguration)",
              la.einstellungen()["bereiche"] == ["PRJC"] and la.einstellungen()["aktiv"] is True)

    # ════════════════════════════════════════════════════════════════════════════
    section("3. Abbruchfaelle schreiben nichts")
    vor = abdruck()
    try:
        um.umziehen("team-a", {"PRJA": "team-c"}, anwenden=True)
        e = None
    except um.UmzugFehler as x:
        e = x
    check("⚠ Ziel mit Bestand: Abbruch mit Grund", e is not None and "Bestand" in str(e), e)
    check("…und nichts geschrieben", abdruck() == vor)

    aufbauen()
    vor = abdruck()
    for name, zu in (("Bereich gehoert nicht zur Quelle", {"PRJX": "team-c"}),
                     ("unbekanntes Ziel", {"PRJC": "gibt-es-nicht"}),
                     ("Ziel = Quelle", {"PRJC": "team-a"})):
        try:
            um.umziehen("team-a", zu, anwenden=True)
            e = None
        except um.UmzugFehler as x:
            e = x
        check(f"{name}: Abbruch", e is not None, e)
    check("…und nichts geschrieben", abdruck() == vor)

    # Ziel hat schon einen fremden Bereich
    _p = la._ort(Z2) / "einstellungen.json"
    _d = json.loads(_p.read_text())
    _d["bereiche"] = ["PRJZ"]
    _p.write_text(json.dumps(_d))
    vor = abdruck()
    try:
        um.umziehen("team-a", ZU, anwenden=True)
        e = None
    except um.UmzugFehler as x:
        e = x
    check("Ziel mit eigenem fremden Bereich: Abbruch", e is not None and "PRJZ" in str(e), e)
    check("…und nichts geschrieben", abdruck() == vor)

    aufbauen()
    vor = abdruck()
    with la.konfig(Z2):
        fd = la._sperre_nehmen()
    try:
        um.umziehen("team-a", ZU, anwenden=True)
        e = None
    except la.LaufAktiv as x:
        e = x
    finally:
        la._sperre_frei(fd)
    check("⚠ Sperre eines Ziels belegt (Lauf aktiv): Abbruch", isinstance(e, la.LaufAktiv), e)
    check("…und nichts geschrieben", abdruck() == vor)
    with la.konfig(Q):
        fd = la._sperre_nehmen()
    check("Positivkontrolle: alle Sperren nach dem Abbruch wieder frei", fd is not None)
    la._sperre_frei(fd)

    # ════════════════════════════════════════════════════════════════════════════
    section("4. Kommandozeile")
    import subprocess  # noqa: E402
    r = subprocess.run([sys.executable, "-I", str(ROOT / "deploy" / "loesungsarchiv_umziehen.py"), "--von", "x"],
                       capture_output=True, text=True)
    check("ohne --bereich: Exit 2 mit Grund", r.returncode == 2 and "kein --bereich" in r.stdout, (r.returncode, r.stdout))
    r = subprocess.run([sys.executable, "-I", str(ROOT / "deploy" / "loesungsarchiv_umziehen.py"),
                        "--von", "x", "--bereich", "PRJC"], capture_output=True, text=True)
    check("--bereich ohne Ziel: Exit 2", r.returncode == 2 and "BEREICH=ZIEL" in r.stdout, (r.returncode, r.stdout))

    # ════════════════════════════════════════════════════════════════════════════
    section("5. Einschalten nur, wenn vollstaendig; Erhaltungspruefung selbst")
    aufbauen()
    _p = la._ort(Z2) / "einstellungen.json"
    _d = json.loads(_p.read_text())
    _d["gruppen"] = []
    _p.write_text(json.dumps(_d))
    er5 = um.umziehen("team-a", ZU, True, True, anwenden=True)
    with la.konfig(Z2):
        a5 = la._json_lesen(la._ort() / "einstellungen.json", {})
    check("⚠ Ziel ohne Wissensgruppe wird NICHT eingeschaltet (und so benannt)",
          a5.get("aktiv") is False and er5.get("nicht_eingeschaltet") == [Z2], (a5.get("aktiv"), er5.get("nicht_eingeschaltet")))
    _st = {"verarbeitet": {"A-1": {}, "A-2": {}}, "eintraege": {"e": {"tickets": [{"key": "A-1"}]}}}
    _gut = {"quelle": {"verarbeitet": {"A-1": {}}, "eintraege": {}},
            "ziele": {"z": {"verarbeitet": {"A-2": {}}, "eintraege": {"e": {"tickets": [{"key": "A-1"}]}}}}}
    check("Positivkontrolle: Erhaltungspruefung laesst einen richtigen Plan durch", um.erhalten(_st, _gut) == [])
    _v = {"quelle": {"verarbeitet": {"A-1": {}}, "eintraege": {}},
          "ziele": {"z": {"verarbeitet": {}, "eintraege": {"e": {"tickets": [{"key": "A-1"}]}}}}}
    check("⚠ Erhaltungspruefung: verlorenes verarbeitetes Ticket erkannt", any("verarbeitet" in x for x in um.erhalten(_st, _v)))
    _t = {"quelle": {"verarbeitet": {"A-1": {}}, "eintraege": {"e": {"tickets": [{"key": "A-1"}]}}},
          "ziele": {"z": {"verarbeitet": {"A-2": {}}, "eintraege": {"e": {"tickets": [{"key": "A-1"}]}}}}}
    check("⚠ Erhaltungspruefung: doppelter Ticketverweis erkannt", any("Ticketverweise" in x for x in um.erhalten(_st, _t)))



try:
    _ablauf()
except Exception as _x:  # noqa: BLE001
    check("Ablauf ohne Wurf", False, f"{type(_x).__name__}: {_x}")

shutil.rmtree(SAND, ignore_errors=True)
print(f"\n\033[1mErgebnis: {OK}/{OK + FAIL}\033[0m")
sys.exit(0 if FAIL == 0 else 1)
