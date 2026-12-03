#!/usr/bin/env python3
"""Waechter: Leserechte je Wissensgruppe (2026-12-01).

Vorgabe des Betreibers: Wissensgruppen sind eine LESESCHRANKE. Je Gruppe
"lesen" bzw. "lesen + schreiben" fuer AD-Benutzer und AD-Gruppen, dazu
"alle Angemeldeten"; die globalen Wissenseditoren entfallen, nur
Administratoren vergeben Rechte und sehen alles; Ungruppiertes lesen nur
Administratoren; der Bestand wird einmalig uebernommen; die Agent-Shell sieht
keine Wissensordner mehr. Chat und Vorbelegung haengen an den Rechten.

Was hier AUSGEFUEHRT wird (eine Quelltext-Suche koennte "wer darf lesen?"
nicht beantworten):
  [1] backend/wissen_rechte.py gegen ein Wegwerf-Manifest
  [2] knowledge_groups.rechte_migrieren (Bestand, Dubletten, nur einmal)
  [3] main._wissen_rechte_umstellen (Reihenfolge: erst Manifest, dann Einstellungen)
  [4] main._kb_gruppen_sichtbar + _may_edit_knowledge (geschnitten, mit Attrappen)
  [5] sandbox.authorize_fs / may_list_entry (echtes Modul, Wissensort im Sandkasten)
  [6] tools.knowledge._leser_auswahl (geschnitten)
  [7] lauf_tmp.minimal_wurzel bindet keinen Wissensort (mit Positivkontrolle)
  [8] filesystem copy (echtes Werkzeug)
Als REGEL am Syntaxbaum (Verdrahtung, die nur ein Dienst mit Index ausfuehren
koennte):
  [9] rag_search: ``leser`` Pflicht + jeder Aufrufer reicht ihn durch;
      Nachfilter fail-closed; knowledge_search schneidet VOR der Suche
  [10] Lese-Endpunkte in main.py pruefen das Leserecht; Dispatch prueft beim
       Kopieren auch das Ziel

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import ast
import asyncio
import io
import os
import sys
import tempfile
import tokenize
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "lib"))
from quell_ausschnitt import segment  # noqa: E402
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True

OK = FAIL = 0


def pruefe(name: str, bedingung) -> None:
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  \033[32m✓\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {name}")


def abbruch(grund: str) -> None:
    print(f"\033[31mABBRUCH:\033[0m {grund}")
    sys.exit(2)


def ohne_worte(src: str) -> str:
    """Kommentare (tokenize) UND Docstrings (AST) durch Leerraum ersetzen –
    ein Waechter, der seine eigene Begruendung liest, prueft nichts."""
    zeilen = src.splitlines(keepends=True)
    raus = []          # (zeile0, spalte0, zeile1, spalte1), 1-basiert wie tokenize
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            raus.append((tok.start[0], tok.start[1], tok.end[0], tok.end[1]))
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            b = n.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
                    and isinstance(b[0].value.value, str):
                d = b[0]
                raus.append((d.lineno, d.col_offset, d.end_lineno, d.end_col_offset))
    zl = [list(z) for z in zeilen]
    for z0, s0, z1, s1 in raus:
        for z in range(z0, z1 + 1):
            a = s0 if z == z0 else 0
            e = s1 if z == z1 else len(zl[z - 1])
            for i in range(a, min(e, len(zl[z - 1]))):
                if zl[z - 1][i] != "\n":
                    zl[z - 1][i] = " "
    return "".join("".join(z) for z in zl)


def funktion(baum, name):
    for n in ast.walk(baum):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


def verweise(knoten, name) -> list:
    """Jede Nennung als Name/Attribut – auch als ARGUMENT, etwa
    ``asyncio.to_thread(_wissen_rechte.darf_pfad_lesen, …)``; ein Aufruf ist
    dort gar nicht zu sehen."""
    out = []
    for n in ast.walk(knoten):
        if (isinstance(n, ast.Attribute) and n.attr == name) or (isinstance(n, ast.Name) and n.id == name):
            out.append(n)
    return out


def aufrufe(knoten, name) -> list:
    out = []
    for n in ast.walk(knoten):
        if isinstance(n, ast.Call):
            f = n.func
            nm = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if nm == name:
                out.append(n)
    return out


# ── Sandkasten: Manifest in ein Wegwerf-Verzeichnis ──────────────────────────
TMP = Path(tempfile.mkdtemp(prefix="wissen_leserechte_"))
from backend import knowledge_groups as kg  # noqa: E402
from backend import wissen_rechte as wr  # noqa: E402

kg.MANIFEST_PATH = TMP / "knowledge" / ".groups.json"
kg.MANIFEST_PATH.parent.mkdir(parents=True)
if not str(kg.MANIFEST_PATH).startswith(str(TMP)):
    abbruch("Manifest zeigt nicht in den Sandkasten")

# Attrappen der main.py-Seite: Admin-Konten, memberOf-DNs, Gruppenvergleich
ADMINS = {"chefin"}
DNS = {"leser.gruppe": ["CN=Leser,OU=G,DC=firma,DC=local"],
       "schreiber.gruppe": ["CN=Schreiber,OU=G,DC=firma,DC=local"]}


def _norm(n):
    return (n or "").split("\\")[-1].split("@")[0].strip().lower()


wr.einrichten(ist_admin=lambda u: _norm(u) in ADMINS,
              gruppen_dns=lambda u: DNS.get(_norm(u), []),
              gruppe_passt=lambda dns, raw: any(
                  w.strip().lower() == d.lower() for w in raw.splitlines() if w.strip() for d in dns),
              norm=_norm)

# ── [1] Rechteregel ──────────────────────────────────────────────────────────
print("\033[1m[1] Rechteregel (wissen_rechte)\033[0m")
kg._save_unlocked({"groups": [
    {"id": "a", "name": "A", "editors_users": "Max.Mustermann", "readers_users": "lena.musterfrau"},
    {"id": "b", "name": "B", "readers_group": "CN=Leser,OU=G,DC=firma,DC=local",
     "editors_group": "CN=Schreiber,OU=G,DC=firma,DC=local"},
    {"id": "c", "name": "C", "readers_alle": True},
    {"id": "d", "name": "D"},
], "assignments": {
    "data/rag/x/a.md": ["a"], "data/rag/x/b.md": ["b"], "data/rag/x/c.md": ["c"],
    "data/rag/x/d.md": ["d"], "data/rag/x/ab.md": ["a", "b"],
    "mnt/rag/share_1/fremd.pdf": ["d"], "mnt/rag/share_1/offen.pdf": ["c"],
}, kg.RECHTE_STAND: kg.RECHTE_STAND_LESERECHTE})
pruefe("Positivkontrolle: Modul ist eingerichtet", wr.eingerichtet())
grp = {g["id"]: g for g in kg.load()["groups"]}
pruefe("Positivkontrolle: Sandkasten-Manifest geladen (4 Gruppen)", len(grp) == 4)

pruefe("Admin: rw in einer Gruppe OHNE jeden Eintrag", wr.recht_in_gruppe("chefin", grp["d"]) == wr.RW)
pruefe("Editor (Gross/Klein, Domaene) -> rw", wr.recht_in_gruppe("FIRMA\\max.mustermann", grp["a"]) == wr.RW)
pruefe("Editor per AD-Gruppe -> rw", wr.recht_in_gruppe("schreiber.gruppe", grp["b"]) == wr.RW)
pruefe("Leser per Konto -> r", wr.recht_in_gruppe("lena.musterfrau", grp["a"]) == wr.R)
pruefe("Leser per AD-Gruppe -> r", wr.recht_in_gruppe("leser.gruppe", grp["b"]) == wr.R)
pruefe("'alle Angemeldeten' -> r fuer ein beliebiges Konto", wr.recht_in_gruppe("irgendwer", grp["c"]) == wr.R)
pruefe("ohne Eintrag -> kein Recht", wr.recht_in_gruppe("irgendwer", grp["d"]) is None)
pruefe("leerer Benutzer -> kein Recht, auch bei 'alle'", wr.recht_in_gruppe("", grp["c"]) is None)
pruefe("readers_alle nur bei True (Zeichenkette 'ja' gibt nichts frei)",
       wr.recht_in_gruppe("irgendwer", {**grp["d"], "readers_alle": "ja"}) is None)

pruefe("lesbare_gruppen(Admin) = ALLES (None)", wr.lesbare_gruppen("chefin") is None)
pruefe("lesbare_gruppen(Leser) = {a, c}", wr.lesbare_gruppen("lena.musterfrau") == {"a", "c"})
pruefe("schreibbare_gruppen(Leser) leer", wr.schreibbare_gruppen("lena.musterfrau") == set())
pruefe("schreibbare_gruppen(Editor A) = {a}", wr.schreibbare_gruppen("max.mustermann") == {"a"})

pruefe("Auswahl: Admin bekommt 'kein Filter' unveraendert", wr.wirksame_auswahl(None, None) is None)
pruefe("Auswahl: Admin darf 'ungrouped' waehlen", wr.wirksame_auswahl(None, ["ungrouped"]) == ["ungrouped"])
pruefe("Auswahl: Nicht-Admin ohne Filter -> nie None, sondern seine Gruppen",
       wr.wirksame_auswahl({"a", "c"}, None) == ["a", "c"])
pruefe("Auswahl: fremde Gruppe und 'ungrouped' fallen heraus",
       wr.wirksame_auswahl({"a", "c"}, ["a", "d", "ungrouped"]) == ["a"])
pruefe("Auswahl: ohne Leserecht bleibt die leere Liste (nicht None!)",
       wr.wirksame_auswahl(set(), None) == [])

pruefe("Datei: Leser liest Datei seiner Gruppe", wr.darf_pfad_lesen("lena.musterfrau", "data/rag/x/a.md"))
pruefe("Datei: Leser liest fremde Gruppe NICHT", not wr.darf_pfad_lesen("lena.musterfrau", "data/rag/x/d.md"))
pruefe("Datei: Mehrfachzuordnung genuegt eine lesbare Gruppe",
       wr.darf_pfad_lesen("leser.gruppe", "data/rag/x/ab.md"))
pruefe("Datei: ungruppiert liest ein Nicht-Admin NICHT",
       not wr.darf_pfad_lesen("lena.musterfrau", "data/rag/x/ohne.md"))
pruefe("Datei: ungruppiert liest der Admin", wr.darf_pfad_lesen("chefin", "data/rag/x/ohne.md"))
pruefe("Datei: absoluter Freigabe-Pfad wird wie der Manifest-Schluessel erkannt",
       wr.darf_pfad_lesen("irgendwer", "/mnt/rag/share_1/offen.pdf")
       and not wr.darf_pfad_lesen("irgendwer", "/mnt/rag/share_1/fremd.pdf"))
pruefe("Datei: absoluter Pfad unter dem Projekt wird relativ",
       wr.darf_pfad_lesen("lena.musterfrau", str(kg.PROJECT_ROOT / "data/rag/x/a.md")))
pruefe("Pfadliste: nur lesbare bleiben, Reihenfolge gleich",
       wr.pfade_filtern("lena.musterfrau", ["data/rag/x/d.md", "data/rag/x/c.md", "data/rag/x/a.md"])
       == ["data/rag/x/c.md", "data/rag/x/a.md"])
pruefe("Positivkontrolle: filter_paths_by_groups([]) hiesse 'alles' (deshalb die Schranke)",
       kg.filter_paths_by_groups(["data/rag/x/d.md"], []) == ["data/rag/x/d.md"])
pruefe("Pfadliste: LEERE Lesemenge ergibt nichts",
       wr.pfade_filtern("wer", ["data/rag/x/d.md", "data/rag/x/c.md"], set()) == [])

# Cache folgt dem Manifest
kg.set_assignment("data/rag/x/d.md", ["c"])
pruefe("Cache: nach einer Zuordnungsaenderung gilt sofort der neue Stand",
       wr.darf_pfad_lesen("irgendwer", "data/rag/x/d.md"))
_st1 = kg.MANIFEST_PATH.stat()
kg.set_assignment("data/rag/x/d.md", ["d"])        # gleich gross ("c" -> "d")
# Den ungluecklichen Fall HERSTELLEN statt auf ihn zu hoffen: gleiche mtime
# und gleiche Groesse wie die Fassung im Cache – nur die Inode unterscheidet.
os.utime(kg.MANIFEST_PATH, ns=(_st1.st_atime_ns, _st1.st_mtime_ns))
_st2 = kg.MANIFEST_PATH.stat()
pruefe("Positivkontrolle: mtime und Groesse wirklich gleich",
       (_st2.st_mtime_ns, _st2.st_size) == (_st1.st_mtime_ns, _st1.st_size))
pruefe("Cache: und zurueck (auch bei gleicher mtime und Groesse)",
       not wr.darf_pfad_lesen("irgendwer", "data/rag/x/d.md"))

# Fail-closed ohne Einrichtung / bei Fehlern
_gesichert = (wr._ist_admin, wr._gruppen_dns, wr._gruppe_passt, wr._norm)
wr._ist_admin = None
pruefe("ohne Einrichtung ist niemand Admin", not wr.ist_admin("chefin"))
wr._ist_admin = lambda u: (_ for _ in ()).throw(RuntimeError("kaputt"))
pruefe("werfende Admin-Pruefung -> kein Admin", not wr.ist_admin("chefin"))
wr._ist_admin, wr._gruppen_dns, wr._gruppe_passt, wr._norm = _gesichert
_lade = kg.load
kg.load = lambda: (_ for _ in ()).throw(RuntimeError("Manifest kaputt"))
pruefe("unlesbares Manifest -> leere Menge, nicht ALLES", wr.lesbare_gruppen("lena.musterfrau") == set())
kg.load = _lade

# ── [2] Umstieg ─────────────────────────────────────────────────────────────
print("\033[1m[2] Einmaliger Umstieg (knowledge_groups.rechte_migrieren)\033[0m")
kg._save_unlocked({"groups": [
    {"id": "alt1", "name": "Alt1", "editors_users": "ina.da, MAX.MUSTERMANN"},
    {"id": "alt2", "name": "Alt2", "editors_group": "CN=X,DC=beispiel"},
], "assignments": {}})
pruefe("Positivkontrolle: vor dem Umstieg kein Stand", not kg.rechte_umgestellt())
jetzt = kg.rechte_migrieren("max.mustermann, neu.global", "CN=Global,DC=beispiel\ncn=x,dc=beispiel")
g2 = {g["id"]: g for g in kg.load()["groups"]}
pruefe("Umstieg meldet 'jetzt umgestellt'", jetzt is True)
pruefe("Bestandsgruppen lesen alle Angemeldeten", all(g.get("readers_alle") is True for g in g2.values()))
pruefe("globale Editoren in JEDE Gruppe als rw (Konten)",
       "neu.global" in g2["alt1"]["editors_users"] and "neu.global" in g2["alt2"]["editors_users"])
pruefe("keine Dublette (Gross/Klein) bei Konten",
       g2["alt1"]["editors_users"].lower().count("max.mustermann") == 1)
pruefe("globale AD-Gruppen zeilenweise, ohne Dublette",
       g2["alt2"]["editors_group"].splitlines() == ["CN=X,DC=beispiel", "CN=Global,DC=beispiel"])
pruefe("Stand gesetzt", kg.rechte_umgestellt())
kg.update_group("alt1", readers_alle=False)
zweit = kg.rechte_migrieren("noch.einer", "")
g3 = {g["id"]: g for g in kg.load()["groups"]}
pruefe("zweiter Aufruf tut nichts (eingeschraenkte Gruppe bleibt eingeschraenkt)",
       zweit is False and g3["alt1"].get("readers_alle") is False
       and "noch.einer" not in g3["alt1"]["editors_users"])
neu = kg.create_group("Neu nach Umstieg")
pruefe("eine NEUE Gruppe liest niemand ausser den Berechtigten",
       neu.get("readers_alle") is False and wr.recht_in_gruppe("irgendwer", neu) is None)
liste = {g["id"]: g for g in kg.list_groups()["groups"]}
pruefe("list_groups liefert die Leserfelder", all(
    k in liste["alt2"] for k in ("readers_users", "readers_group", "readers_alle")))

# ── main.py schneiden ───────────────────────────────────────────────────────
MAIN_SRC = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
MAIN = ast.parse(MAIN_SRC)
MAIN_NACKT = ohne_worte(MAIN_SRC)
if "_wissen_rechte_umstellen" in MAIN_NACKT and "def _wissen_rechte_umstellen" not in MAIN_NACKT:
    abbruch("Kommentar-Filter hat Code entfernt")


def schneiden(name, ns):
    f = funktion(MAIN, name)
    if f is None:
        return None
    code = segment(MAIN_SRC, f)
    exec(compile(code, f"main.py:{name}", "exec"), ns)
    return ns[name]


# ── [3] Umstellen beim Start ────────────────────────────────────────────────
print("\033[1m[3] Umstellen beim Start (main._wissen_rechte_umstellen)\033[0m")
kg._save_unlocked({"groups": [{"id": "g", "name": "G"}], "assignments": {}})
protokoll = []


class _Cfg:
    werte = {"ad_knowledge_editors": "a.b", "ad_knowledge_editors_group": ""}

    def get_setting(self, k, d=None):
        return self.werte.get(k, d)

    def save_setting(self, k, v):
        protokoll.append(("setting", k, v, kg.rechte_umgestellt()))
        self.werte[k] = v


_echt_migr = kg.rechte_migrieren


def _migr(*a, **k):
    protokoll.append(("migrieren",))
    return _echt_migr(*a, **k)


ns3 = {"config": _Cfg(), "_knowledge_editor_cache": {}}
kg_mod = types.ModuleType("backend.knowledge_groups")
kg_mod.__dict__.update(kg.__dict__)
kg_mod.rechte_migrieren = _migr
_vorher = sys.modules.get("backend.knowledge_groups")
sys.modules["backend.knowledge_groups"] = kg_mod
import backend as _backend_pkg  # noqa: E402
_backend_pkg.knowledge_groups = kg_mod
umstellen = schneiden("_wissen_rechte_umstellen", ns3)
if umstellen is None:
    abbruch("_wissen_rechte_umstellen fehlt in main.py")
bericht = umstellen()
sys.modules["backend.knowledge_groups"] = _vorher
_backend_pkg.knowledge_groups = _vorher
pruefe("Positivkontrolle: es wurde migriert", ("migrieren",) in protokoll)
geleert = [e for e in protokoll if e[0] == "setting"]
pruefe("globale Editoren-Einstellungen werden geleert", ns3["config"].werte["ad_knowledge_editors"] == "")
pruefe("geleert wird ERST NACHDEM der Stand im Manifest steht",
       bool(geleert) and all(e[3] for e in geleert)
       and protokoll.index(("migrieren",)) < protokoll.index(geleert[0]))
pruefe("der globale Editor steht danach als rw in der Gruppe",
       "a.b" in (kg.get_group("g") or {}).get("editors_users", ""))
pruefe("Bericht nennt die Umstellung", "umgestellt" in (bericht or ""))
f_start = funktion(MAIN, "startup_wissen_rechte")
pruefe("als Startup-Hook registriert", f_start is not None and any(
    isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "on_event"
    and d.args and getattr(d.args[0], "value", "") == "startup" for d in f_start.decorator_list))

# ── [4] Gruppenliste + "global = Admin" ─────────────────────────────────────
print("\033[1m[4] Gruppenliste fuer /chat und Admin-Regel (main.py)\033[0m")
kg._save_unlocked({"groups": [
    {"id": "a", "name": "A", "readers_users": "lena.musterfrau", "editors_users": "x.y"},
    {"id": "d", "name": "D"},
], "assignments": {}, kg.RECHTE_STAND: 2})
ns4 = {"_wissen_rechte": wr, "_may_edit_knowledge": lambda u: wr.ist_admin(u)}
sichtbar = schneiden("_kb_gruppen_sichtbar", ns4)
if sichtbar is None:
    abbruch("_kb_gruppen_sichtbar fehlt in main.py")
daten = {"groups": kg.list_groups()["groups"], "ungrouped_count": 7}
fuer_leser = sichtbar("lena.musterfrau", daten)
fuer_admin = sichtbar("chefin", daten)
pruefe("Admin sieht beide Gruppen (auch D ohne jeden Eintrag)",
       [g["id"] for g in fuer_admin["groups"]] == ["a", "d"])
pruefe("Leser sieht NUR seine lesbare Gruppe (Vorbelegung im Chat)",
       [g["id"] for g in fuer_leser["groups"]] == ["a"])
_l0 = (fuer_leser["groups"] or [{}])[0]          # nie [0] auf eine leere Liste (Register)
_a0 = (fuer_admin["groups"] or [{}])[0]
pruefe("Recht steht an der Gruppe", _l0.get("recht") == "r" and _a0.get("recht") == "rw")
pruefe("Ungruppiert: Leser bekommt keine Zahl und kein Recht",
       fuer_leser["ungrouped_count"] is None and fuer_leser["darf_ungruppiert"] is False)
pruefe("Ungruppiert: Admin behaelt beides",
       fuer_admin["ungrouped_count"] == 7 and fuer_admin["darf_ungruppiert"] is True)
ns4b = {"_wissen_rechte": types.SimpleNamespace(
    rechte_je_gruppe=lambda u: (_ for _ in ()).throw(RuntimeError("x"))),
    "_may_edit_knowledge": lambda u: True}
kaputt = schneiden("_kb_gruppen_sichtbar", ns4b)("chefin", daten)
pruefe("fail-closed: Fehler -> keine Gruppe, kein Ungruppiert", kaputt["groups"] == []
       and kaputt["darf_ungruppiert"] is False)

ns4c = {"_user_is_admin": lambda u: u == "chefin", "config": _Cfg()}
ns4c["config"].werte = {"ad_knowledge_editors": "lena.musterfrau"}
darf = schneiden("_may_edit_knowledge", ns4c)
pruefe("'global' heisst Admin: Admin ja", darf("chefin") is True)
pruefe("'global' heisst Admin: ein Eintrag in der alten Einstellung gibt NICHTS mehr",
       darf("lena.musterfrau") is False)

# Berechtigungsfelder: nur Admin – leer/False aus einem abgestreiften Formular ist kein Versuch
ns4d = {"_may_edit_knowledge": lambda u: u == "chefin",
        "_KB_EDITOR_FIELDS": ("editors_users", "editors_group", "readers_users",
                              "readers_group", "readers_alle"),
        "HTTPException": type("HTTPException", (Exception,), {
            "__init__": lambda self, status_code=0, detail="": setattr(self, "status_code", status_code)})}
sys.modules["backend.knowledge_groups"] = kg
schranke = schneiden("_kb_editorfelder_schranke", ns4d)
kg._save_unlocked({"groups": [{"id": "a", "name": "A", "readers_users": "lena.musterfrau"}],
                   "assignments": {}, kg.RECHTE_STAND: 2})
pruefe("Positivkontrolle: Admin darf Leser setzen",
       schranke("chefin", "a", {"readers_users": "neu"}).get("readers_users") == "neu")
try:
    schranke("x.y", "a", {"readers_alle": True})
    erg = "kein 403"
except Exception as e:  # noqa: BLE001
    erg = getattr(e, "status_code", 0)
pruefe("Nicht-Admin: 'alle lesen' setzen -> 403", erg == 403)
try:
    schranke("x.y", "a", {"readers_users": "ich.selbst"})
    erg = "kein 403"
except Exception as e:  # noqa: BLE001
    erg = getattr(e, "status_code", 0)
pruefe("Nicht-Admin: Leser eintragen -> 403", erg == 403)
rest = schranke("x.y", "a", {"name": "Neu", "readers_users": "", "readers_alle": False})
pruefe("Nicht-Admin: leere Felder (abgestreiftes Formular) still uebergangen",
       rest == {"name": "Neu"})

# ── [4c] Admin im Wissen erst NACH dem Zahnrad (main._wissen_admin) ────────
print("\033[1m[4c] Admin im Wissen nur mit erhoehter Sitzung (main._wissen_admin)\033[0m")
import contextvars  # noqa: E402

_kx = contextvars.ContextVar("kx", default=None)
_hk = contextvars.ContextVar("hk", default=None)
_ERHOEHT = {"k-erhoeht"}
ns4c2 = {"_sitzung_kontext": _kx, "_sitzung_herkunft": _hk, "_norm_login": _norm,
         "_sitzung": types.SimpleNamespace(erhoeht_kennung=lambda k: k in _ERHOEHT),
         "_user_is_admin": lambda u: _norm(u) in ADMINS}
wadm = schneiden("_wissen_admin", ns4c2)
if wadm is None:
    abbruch("_wissen_admin fehlt in main.py")


def _mit(kx, hk, user="chefin"):
    a, b = _kx.set(kx), _hk.set(hk)
    try:
        return wadm(user)
    finally:
        _kx.reset(a)
        _hk.reset(b)


pruefe("Positivkontrolle: erhoehte Sitzung eines Admin-Kontos -> Admin",
       _mit(("chefin", True, False), ("chefin", 1, "k-erhoeht")) is True)
pruefe("OHNE Sitzungskontext (Cron, Short Tracks …) -> KEIN Admin", _mit(None, None) is False)
pruefe("gewoehnliche Sitzung (nicht am Zahnrad) -> kein Admin",
       _mit(("chefin", False, False), ("chefin", 1, "k-normal")) is False)
pruefe("Kontext sagt 'frei', die Sitzung ist aber NICHT (mehr) erhoeht -> kein Admin",
       _mit(("chefin", True, False), ("chefin", 1, "k-normal")) is False)
pruefe("App-/SSO-Sitzung -> nie Admin",
       _mit(("chefin", True, True), ("chefin", 1, "k-erhoeht")) is False)
pruefe("Kontext eines ANDEREN Kontos zaehlt nicht",
       _mit(("andere", True, False), ("andere", 1, "k-erhoeht")) is False)
pruefe("erhoehte Sitzung, aber Konto ist kein Admin -> kein Admin",
       _mit(("lena.musterfrau", True, False), ("lena.musterfrau", 1, "k-erhoeht"),
            user="lena.musterfrau") is False)
ns4c2["_sitzung"] = types.SimpleNamespace(
    erhoeht_kennung=lambda k: (_ for _ in ()).throw(RuntimeError("kaputt")))
pruefe("Fehler bei der Pruefung -> kein Admin (fail-closed)",
       _mit(("chefin", True, False), ("chefin", 1, "k-erhoeht")) is False)
_ein = [c for c in aufrufe(MAIN, "einrichten")
        if any(k.arg == "ist_admin" for k in c.keywords)]
pruefe("das Rechtemodul fragt _wissen_admin (nicht _user_is_admin)",
       len(_ein) == 1 and any(k.arg == "ist_admin" and "_wissen_admin(" in ast.unparse(k.value)
                              for k in _ein[0].keywords))
f_sicht = funktion(MAIN, "_kb_gruppen_sichtbar")
pruefe("Gruppenliste entscheidet 'ungruppiert' mit derselben Admin-Frage",
       f_sicht is not None and bool(verweise(f_sicht, "ist_admin"))
       and not verweise(f_sicht, "_may_edit_knowledge"))

# ── [5] Dateiwerkzeug ───────────────────────────────────────────────────────
print("\033[1m[5] Dateiwerkzeug des Agenten (sandbox.authorize_fs)\033[0m")
from backend import sandbox as sbx  # noqa: E402

WISSEN = TMP / "wissen"
(WISSEN / "ordner").mkdir(parents=True)
for n in ("frei.md", "fremd.md", "ohne.md"):
    (WISSEN / n).write_text("Inhalt " + n, encoding="utf-8")
frei_key = kg._rel(str((WISSEN / "frei.md").resolve()))
kg._save_unlocked({"groups": [{"id": "a", "name": "A", "readers_users": "lena.musterfrau"},
                              {"id": "d", "name": "D"}],
                   "assignments": {frei_key: ["a"],
                                   kg._rel(str((WISSEN / "fremd.md").resolve())): ["d"]},
                   kg.RECHTE_STAND: 2})
sbx.WISSEN_ROOTS = [WISSEN.resolve()]
pruefe("Positivkontrolle: Sandkasten liegt in den Lese-Wurzeln",
       sbx._under(WISSEN.resolve(), sbx.READ_ROOTS))
ok1, _ = sbx.authorize_fs("read", str(WISSEN / "frei.md"), username="lena.musterfrau")
ok2, why2 = sbx.authorize_fs("read", str(WISSEN / "fremd.md"), username="lena.musterfrau")
ok3, _ = sbx.authorize_fs("read", str(WISSEN / "ohne.md"), username="lena.musterfrau")
ok4, _ = sbx.authorize_fs("read", str(WISSEN / "fremd.md"), username="chefin")
ok5, _ = sbx.authorize_fs("list", str(WISSEN), username="lena.musterfrau")
pruefe("lesbare Wissensdatei: frei", ok1)
pruefe("fremde Gruppe: gesperrt, mit Grund", not ok2 and "Wissensgruppe" in why2)
pruefe("ungruppierte Datei: gesperrt", not ok3)
pruefe("Admin: frei", ok4)
pruefe("Verzeichnis bleibt auflistbar", ok5)
sichtbar_l = [n for n in ("frei.md", "fremd.md", "ohne.md", "ordner")
              if sbx.may_list_entry(WISSEN, n, username="lena.musterfrau")]
pruefe("Auflistung zeigt nur lesbare Dateien (und Ordner)", sichtbar_l == ["frei.md", "ordner"])
pruefe("Auflistung ausserhalb der Wissensorte unberuehrt",
       sbx.may_list_entry(TMP, "fremd.md", username="lena.musterfrau"))

# ── [6] knowledge_search: Schnitt der Auswahl ──────────────────────────────
print("\033[1m[6] knowledge_search: Auswahl auf Leserechte (tools/knowledge.py)\033[0m")
KN_SRC = (ROOT / "backend" / "tools" / "knowledge.py").read_text(encoding="utf-8")
KN = ast.parse(KN_SRC)
f_la = funktion(KN, "_leser_auswahl")
if f_la is None:
    abbruch("_leser_auswahl fehlt in tools/knowledge.py")
ns6 = {}
exec(compile(segment(KN_SRC, f_la), "knowledge.py:_leser_auswahl", "exec"), ns6)
kg._save_unlocked({"groups": [{"id": "a", "name": "A", "readers_users": "lena.musterfrau"},
                              {"id": "d", "name": "D"}], "assignments": {}, kg.RECHTE_STAND: 2})
tok = sbx.set_tool_user("lena.musterfrau")
try:
    a1 = ns6["_leser_auswahl"](None)
    a2 = ns6["_leser_auswahl"](["d", "ungrouped"])
    a3 = ns6["_leser_auswahl"](["a", "d"])
finally:
    sbx.reset_tool_user(tok)
tok = sbx.set_tool_user("niemand")
try:
    a4 = ns6["_leser_auswahl"](None)
finally:
    sbx.reset_tool_user(tok)
a5 = ns6["_leser_auswahl"](None)          # Systemlauf: tool_user leer, kein Benutzer
a6 = ns6["_leser_auswahl"](None, "lena.musterfrau")   # privilegiert (tool_user leer), MIT Benutzer
pruefe("ohne Filter -> nur lesbare Gruppen", a1 == (["a"], False))
pruefe("fremde Gruppe + ungruppiert gewaehlt -> nichts, mit 'kein Recht'", a2 == ([], True))
pruefe("gemischte Auswahl -> nur der lesbare Teil", a3 == (["a"], False))
pruefe("Konto ohne Freigabe -> nichts", a4 == ([], True))
pruefe("Systemlauf (kein Benutzer) -> unveraendert", a5 == (None, False))
pruefe("privilegierter Lauf MIT Benutzer (lokaler Admin ohne Zahnrad) wird geschnitten",
       a6 == (["a"], False))

# ── [7] Shell-Wurzel ────────────────────────────────────────────────────────
print("\033[1m[7] Shell sieht keine Wissensordner (lauf_tmp.minimal_wurzel)\033[0m")
from backend import lauf_tmp as lt  # noqa: E402

pruefe("WISSEN_ORTE ist leer", tuple(lt.WISSEN_ORTE) == ())
teile = lt.minimal_wurzel()
gebunden = [teile[i + 1] for i, t in enumerate(teile[:-1]) if t in ("--ro-bind", "--bind")]
pruefe("kein data/rag, /mnt/rag, /mnt/jarvis-kb, data/knowledge eingebunden", not any(
    ("/data/rag" in g or g.startswith("/mnt/rag") or g.startswith("/mnt/jarvis-kb")
     or "/data/knowledge" in g) for g in gebunden))
_orte = lt.WISSEN_ORTE
lt.WISSEN_ORTE = (str(WISSEN),)
pruefe("Positivkontrolle: ein Wissensort WUERDE erscheinen", str(WISSEN) in lt.minimal_wurzel())
lt.WISSEN_ORTE = _orte

# Die Shell-Wurzel baut der BROKER aus seiner eigenen Kopie von lauf_tmp.py –
# ein Update, das nur lauf_tmp.py aendert, muss ihn neu starten (sonst bleiben
# die Wissensorte dort eingebunden, Fall 82669d49). Ausgefuehrt, nicht gelesen.
UPD_SRC = (ROOT / "backend" / "update_manager.py").read_text(encoding="utf-8")
UPD = ast.parse(UPD_SRC)
# Seit 2026-12-01 leitet _broker_module die Broker-Module aus den Importen ab
# (eigener Waechter: tests/test_broker_module.py); hier nur die Frage dieses
# Umbaus: erreicht eine lauf_tmp-Aenderung den Broker?
_UPD_NAMEN = {"_BROKER_PFADE", "_broker_module", "_broker_ausloeser", "_broker_betroffen"}
_teile = [n for n in UPD.body if (isinstance(n, ast.Assign) and any(
    getattr(t, "id", "") in _UPD_NAMEN for t in n.targets))
    or (isinstance(n, ast.FunctionDef) and n.name in _UPD_NAMEN)]
if len(_teile) != len(_UPD_NAMEN):
    abbruch("Broker-Entscheidung nicht vollstaendig in update_manager.py gefunden")
_diff = {"aus": ""}
ns7 = {"_git": lambda *a, **k: (0, _diff["aus"], ""), "Path": Path, "PROJECT_ROOT": ROOT,
       "print": lambda *a, **k: None}
exec(compile(ast.Module(body=_teile, type_ignores=[]), "update_manager.py", "exec"), ns7)


def _betroffen(dateien):
    _diff["aus"] = "\n".join(dateien) + "\n"
    return ns7["_broker_betroffen"]("abc123")


pruefe("Positivkontrolle: eine reine CSS-Aenderung startet den Broker NICHT",
       _betroffen(["frontend/css/theme.css"]) is False)
pruefe("Positivkontrolle: backend/broker/* startet ihn", _betroffen(["backend/broker/ops.py"]) is True)
pruefe("ein Update, das nur lauf_tmp.py aendert, startet den Broker neu",
       _betroffen(["backend/lauf_tmp.py"]) is True)

# ── [8] filesystem copy ─────────────────────────────────────────────────────
print("\033[1m[8] filesystem copy (Arbeitskopie fuer die Shell)\033[0m")
from backend.tools.filesystem import FileSystemTool  # noqa: E402

ziel = TMP / "arbeit" / "kopie.md"
erg = asyncio.run(FileSystemTool().execute(action="copy", path=str(WISSEN / "frei.md"),
                                           target=str(ziel)))
pruefe("Kopie liegt am Ziel mit gleichem Inhalt",
       ziel.is_file() and ziel.read_text(encoding="utf-8") == "Inhalt frei.md")
pruefe("Rueckmeldung nennt das Ziel", str(ziel) in erg)
ohne = asyncio.run(FileSystemTool().execute(action="copy", path=str(WISSEN / "frei.md")))
pruefe("ohne 'target' wird nichts kopiert", "target" in ohne and "❌" in ohne)
FileSystemTool.KOPIE_MAX_BYTES, _deckel = 5, FileSystemTool.KOPIE_MAX_BYTES
gross = asyncio.run(FileSystemTool().execute(action="copy", path=str(WISSEN / "frei.md"),
                                             target=str(TMP / "arbeit" / "gross.md")))
FileSystemTool.KOPIE_MAX_BYTES = _deckel
pruefe("Groessendeckel greift", "❌" in gross and not (TMP / "arbeit" / "gross.md").exists())

# ── [9] Suche: Regeln am Syntaxbaum ─────────────────────────────────────────
print("\033[1m[9] Wissenssuche (Regeln am Syntaxbaum)\033[0m")
f_rag = funktion(KN, "rag_search")
kwo = [a.arg for a in f_rag.args.kwonlyargs] if f_rag else []
pruefe("rag_search: 'leser' ist Schluesselwort-Pflicht OHNE Vorgabe",
       f_rag is not None and "leser" in kwo
       and f_rag.args.kw_defaults[kwo.index("leser")] is None)
schnitt = aufrufe(f_rag, "wirksame_auswahl") if f_rag else []
suche = aufrufe(f_rag, "_vector_search") + aufrufe(f_rag, "_search") if f_rag else []
pruefe("rag_search: Auswahl wird VOR jeder Suche geschnitten",
       bool(schnitt) and bool(suche) and min(c.lineno for c in schnitt) < min(c.lineno for c in suche))

nachfilter_ok = True
gezaehlt = []
for fn_name in ("rag_search", "execute"):
    for fnode in [n for n in ast.walk(KN) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name == fn_name]:
        for t in ast.walk(fnode):
            # Nur der NACHFILTER: der try-Block, der ``results`` neu setzt. Die
            # Vorbereitung der erlaubten Pfade (except -> allow_paths = None)
            # faellt bewusst auf diesen Nachfilter zurueck.
            setzt_results = isinstance(t, ast.Try) and any(
                isinstance(s, ast.Assign) and any(getattr(z, "id", "") == "results" for z in s.targets)
                for s in ast.walk(ast.Module(body=t.body, type_ignores=[])))
            if setzt_results and aufrufe(t, "filter_paths_by_groups") and t.handlers:
                gezaehlt.append(fn_name)
                for h in t.handlers:
                    setzt_leer = any(isinstance(s, ast.Assign) and isinstance(s.value, ast.List)
                                     and not s.value.elts
                                     and any(getattr(z, "id", "") == "results" for z in s.targets)
                                     for s in h.body)
                    if not setzt_leer:
                        nachfilter_ok = False
pruefe("Positivkontrolle: beide Nachfilter gefunden", sorted(set(gezaehlt)) == ["execute", "rag_search"])
pruefe("Nachfilter beider Suchwege ist fail-closed (except -> results = [])", nachfilter_ok)

kt = next((n for n in ast.walk(KN) if isinstance(n, ast.ClassDef) and n.name == "KnowledgeTool"), None)
kt_exec = funktion(kt, "execute") if kt else None
la_calls = aufrufe(kt_exec, "_leser_auswahl") if kt_exec else []
such_calls = (aufrufe(kt_exec, "_vector_search") + aufrufe(kt_exec, "_search")) if kt_exec else []
pruefe("knowledge_search: _leser_auswahl wird VOR der Suche gerufen",
       bool(la_calls) and bool(such_calls) and min(c.lineno for c in la_calls) < min(c.lineno for c in such_calls))

ohne_leser = []
for pfad in list((ROOT / "backend").rglob("*.py")) + list((ROOT / "skills").rglob("*.py")):
    try:
        baum = ast.parse(pfad.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        continue
    for c in aufrufe(baum, "rag_search"):
        if not any(k.arg == "leser" for k in c.keywords):
            ohne_leser.append(f"{pfad.relative_to(ROOT)}:{c.lineno}")
alle_rag = sum(len(aufrufe(ast.parse(p.read_text(encoding="utf-8")), "rag_search"))
               for p in (ROOT / "backend").rglob("*.py") if "rag_search(" in p.read_text(encoding="utf-8"))
pruefe("Positivkontrolle: es gibt rag_search-Aufrufer", alle_rag >= 2)
pruefe("jeder rag_search-Aufruf reicht 'leser' durch" + (f" – fehlt: {ohne_leser}" if ohne_leser else ""),
       not ohne_leser)

# ── [10] main.py / agent.py: Verdrahtung ───────────────────────────────────
print("\033[1m[10] Endpunkte und Dispatch (Regeln am Syntaxbaum)\033[0m")


def endpunkt(pfad, methode="get"):
    for n in MAIN.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == methode \
                        and d.args and getattr(d.args[0], "value", None) == pfad:
                    return n
    return None


def abhaengigkeit(fn):
    for d in fn.args.defaults + fn.args.kw_defaults:
        if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends" and d.args:
            return ast.unparse(d.args[0])
    return ""


for pfad in ("/api/knowledge/file_read", "/api/knowledge/file_raw"):
    fn = endpunkt(pfad)
    dl = verweise(fn, "darf_pfad_lesen") if fn else []
    lesen = [c for c in (aufrufe(fn, "read_text") + aufrufe(fn, "FileResponse"))] if fn else []
    pruefe(f"{pfad}: Leserecht wird VOR dem Ausliefern geprueft",
           bool(dl) and bool(lesen) and min(c.lineno for c in dl) < min(c.lineno for c in lesen))
fn = endpunkt("/api/knowledge/content_search")
pruefe("content_search filtert die Trefferpfade", bool(fn and verweise(fn, "pfade_filtern")))
fn = endpunkt("/api/knowledge/groups")
pruefe("Gruppenliste geht durch _kb_gruppen_sichtbar", bool(fn and verweise(fn, "_kb_gruppen_sichtbar")))
fn = endpunkt("/api/knowledge/groups/ungrouped")
pruefe("Liste der ungruppierten Dateien nur fuer Admins",
       fn is not None and abhaengigkeit(fn) == "require_knowledge_editor")
fn = endpunkt("/api/knowledge/assignments")
pruefe("Zuordnungs-Karte wird auf Leserecht geschnitten",
       bool(fn and (verweise(fn, "darf_pfad_lesen") and verweise(fn, "_wissen_lesbar"))))
fn = endpunkt("/api/knowledge/files")
f_dj = funktion(MAIN, "_kb_dateien_je_ordner")
pruefe("Dateiliste filtert nach Leserecht",
       bool(fn and verweise(fn, "_kb_dateien_je_ordner")) and bool(f_dj and verweise(f_dj, "pfade_filtern")))
fn = endpunkt("/api/wissen/pending/{doc_id}/similar")
pruefe("Aehnlichkeitspruefung zeigt nur lesbare Chunks", bool(fn and verweise(fn, "pfade_filtern")))
fn = endpunkt("/api/muster/gruppen")
f_mg = funktion(MAIN, "_muster_lesbare_gruppen")
pruefe("Mustererkennung bietet nur lesbare Gruppen an",
       bool(fn and verweise(fn, "_muster_lesbare_gruppen")) and bool(f_mg and verweise(f_mg, "_wissen_lesbar")))
pruefe("AD-Einstellungen: globale Editoren nicht mehr speicherbar",
       '"ad_knowledge_editors" in body' not in MAIN_NACKT
       and 'save_setting("ad_knowledge_editors", body' not in MAIN_NACKT)

AG_SRC = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")
AG_NACKT = ohne_worte(AG_SRC)
pruefe("Dispatch: knowledge_search bekommt den Benutzer des Laufs (_kb_leser)",
       "exec_args['_kb_leser'] = getattr(self, '_current_username', '')" in AG_NACKT)
pruefe("knowledge_search reicht _kb_leser an den Schnitt weiter",
       bool(la_calls) and any(len(c.args) >= 2 and "_kb_leser" in ast.unparse(c.args[1]) for c in la_calls))
pruefe("Dispatch: copy prueft zusaetzlich das ZIEL als Schreibziel",
       'authorize_fs("write", str(exec_args.get("target", ""))' in AG_NACKT)
f_um = funktion(ast.parse(AG_SRC), "_lauf_pfade_umleiten")
pruefe("Dispatch: das Ziel von copy wird auf das Lauf-Verzeichnis uebersetzt",
       f_um is not None and "target" in ast.unparse(f_um))

print(f"\nErgebnis: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
