#!/usr/bin/env python3
"""Live auf DEV: Leserechte je Wissensgruppe am ECHTEN Dienst (2026-12-01).

Gemessen ueber HTTPS gegen den laufenden Dienst, mit einem Konto OHNE jede
Rolle (``LR_LESER``, Vorgabe ``pentest.niemand`` – der DEV-Testbenutzer ist
AD-Administrator und saehe alles, Register):

  A  Gruppenliste (= Vorbelegung im Chat): fremde Gruppe fehlt, freie da,
     kein "ungruppiert"
  B  Datei der GESPERRTEN Gruppe: file_read/file_raw 404, Inhaltssuche,
     Dateiliste und Zuordnungen ohne sie; Ungruppiert-Liste 403;
     Berechtigungsfelder setzen 403
  C  dieselbe Datei in einer FREIEN Gruppe: alles da (Positivkontrolle)
  D  Wissenssuche im Dienst (/api/support/query, rag ohne KI): ein indizierter
     Treffer verschwindet, sobald seiner Gruppe das Leserecht genommen wird
  E  die Agent-Shell sieht keinen Wissensordner (Broker-Weg, sandbox_lauf)

⚠ DIE PROBE AENDERT VORUEBERGEHEND DEN BESTAND: zwei Probegruppen und eine
Probedatei in einem Wissensordner; in D wird EINER Bestandsgruppe kurz das
Leserecht "alle" genommen. Das Manifest wird vorher ROH gesichert und am Ende
(atexit, auch bei Fehlern) byte-gleich zurueckgeschrieben; die Probedatei
wird geloescht. Beides wird am Ende nachgemessen.

Aufruf auf DEV (Token gelten nur mit Hauptschluessel, BSI M5):
  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_wissen_leserechte_dev.py
"""
import atexit
import json
import os
import secrets
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, "/opt/jarvis")
BASIS = "https://127.0.0.1"
_KTX = ssl._create_unverified_context()
_ok = _fail = 0


def check(text, bedingung, info=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print("  OK   %s" % text)
    else:
        _fail += 1
        print("  FAIL %s%s" % (text, ("  [%s]" % info) if info else ""))


def abbruch(grund):
    print("ABBRUCH: " + grund)
    sys.exit(2)


from backend import main as M                       # noqa: E402
from backend import knowledge_groups as kg          # noqa: E402

# Ein anmeldefaehiges Konto. Auf DEV stehen in der Anmeldeliste nur
# Administratoren – ein selbst ausgestelltes Token ist aber NICHT erhoeht
# (BSI M3: Admin-Rechte nur nach dem Zahnrad mit 2FA), in HTTP-Anfragen also
# ein gewoehnlicher Benutzer. Dass es so ist, misst die Vorbedingung unten.
LESER = os.environ.get("LR_LESER") or "pentest.niemand"
TOKEN = M.generate_token(LESER)

# ── Sicherung + Wiederherstellung (atexit, auch bei Fehlern) ────────────────
MANIFEST = Path(kg.MANIFEST_PATH)
VORHER = MANIFEST.read_bytes()
STAT = MANIFEST.stat()
ordner = [f for f in M._kb_current_folder_list() if str(f).startswith("data/rag/")]
if not ordner:
    abbruch("kein Wissensordner unter data/rag konfiguriert")
MARKE = "leserechteprobe" + secrets.token_hex(6)
PROBE = Path("/opt/jarvis") / ordner[0] / ("zz_%s.md" % MARKE)
REL = str(PROBE.relative_to("/opt/jarvis"))


def zurueck():
    try:
        if PROBE.exists():
            PROBE.unlink()
    finally:
        tmp = MANIFEST.with_name(MANIFEST.name + ".probe-zurueck")
        tmp.write_bytes(VORHER)
        os.chmod(tmp, STAT.st_mode & 0o777)
        os.replace(tmp, MANIFEST)


atexit.register(zurueck)


def ruf(pfad, methode="GET", rumpf=None, token=TOKEN):
    daten = None if rumpf is None else json.dumps(rumpf).encode()
    r = urllib.request.Request(BASIS + pfad, data=daten, method=methode)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if daten:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, context=_KTX, timeout=120) as a:
            roh = a.read()
            try:
                return a.status, json.loads(roh.decode() or "{}")
            except ValueError:
                return a.status, {"_roh": roh[:200]}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:                            # noqa: BLE001
            return e.code, {}
    except Exception as e:                           # noqa: BLE001
        return 0, {"_fehler": str(e)}


q = urllib.parse.quote
print("Leser: %s   Probedatei: %s" % (LESER, REL))
s0, d0 = ruf("/api/knowledge/groups")
if s0 != 200 or not d0.get("ok"):
    abbruch("Gruppenliste fuer den Leser nicht abrufbar (%s %s)" % (s0, d0))
if d0.get("darf_ungruppiert") is not False:
    abbruch("der Leser gilt in der Sitzung als Administrator (darf_ungruppiert=%r) – "
            "die Schranke waere fuer ihn gar nicht wirksam" % d0.get("darf_ungruppiert"))
print("Vorbedingung: Sitzung ohne Admin-Rechte (darf_ungruppiert=False), %d lesbare Gruppen"
      % len(d0.get("groups") or []))

# ── Aufbau ──────────────────────────────────────────────────────────────────
zu = kg.create_group("zz Probe gesperrt " + MARKE[-6:])
offen = kg.create_group("zz Probe offen " + MARKE[-6:])
kg.update_group(offen["id"], readers_alle=True)
PROBE.write_text("# Probe\n\nEindeutiges Wort: %s\n" % MARKE, encoding="utf-8")
kg.set_assignment(REL, [zu["id"]])

print("\nA. Gruppenliste (Vorbelegung im Chat)")
s, d = ruf("/api/knowledge/groups")
ids = {g.get("id"): g for g in d.get("groups") or []}
check("Positivkontrolle: freie Probegruppe ('alle Angemeldeten') steht drin, Recht r",
      offen["id"] in ids and ids[offen["id"]].get("recht") == "r", str(ids.get(offen["id"])))
check("gesperrte Probegruppe fehlt", zu["id"] not in ids)
check("kein 'ungruppiert' fuer den Leser",
      d.get("darf_ungruppiert") is False and d.get("ungrouped_count") is None,
      "%s / %s" % (d.get("darf_ungruppiert"), d.get("ungrouped_count")))
check("keine Berechtigungsfelder fuer den Leser",
      not any(k in g for g in ids.values() for k in ("editors_users", "readers_users", "readers_alle")))

print("\nB. Datei einer GESPERRTEN Gruppe")
s, d = ruf("/api/knowledge/file_read?path=" + q(REL))
check("file_read -> 404", s == 404, "%s %s" % (s, d))
s, d = ruf("/api/knowledge/file_raw?path=" + q(REL))
check("file_raw -> 404", s == 404, str(s))
s, d = ruf("/api/knowledge/content_search?q=" + q(MARKE))
check("Inhaltssuche findet sie nicht", s == 200 and REL not in (d.get("files") or []), "%s %s" % (s, d))
s, d = ruf("/api/knowledge/files")
alle = [f["path"] for o in (d if isinstance(d, list) else []) for f in o.get("files", [])]
check("Dateiliste ohne sie", s == 200 and REL not in alle, str(s))
s, d = ruf("/api/knowledge/assignments?path=" + q(REL))
check("Zuordnung der Datei -> 404", s == 404, str(s))
s, d = ruf("/api/knowledge/assignments")
check("Zuordnungs-Karte ohne sie", s == 200 and REL not in (d.get("assignments") or {}), str(s))
s, d = ruf("/api/knowledge/groups/ungrouped")
check("Liste der ungruppierten Dateien -> 403", s == 403, str(s))
s, d = ruf("/api/knowledge/groups/" + zu["id"], "PATCH", {"readers_alle": True})
check("Leserecht selbst setzen -> 403", s == 403, "%s %s" % (s, d))
check("… und es steht danach nicht im Manifest",
      (kg.get_group(zu["id"]) or {}).get("readers_alle") is False)

print("\nC. Dieselbe Datei in einer FREIEN Gruppe (Positivkontrolle)")
kg.set_assignment(REL, [offen["id"]])
s, d = ruf("/api/knowledge/file_read?path=" + q(REL))
check("file_read -> 200 mit Inhalt", s == 200 and MARKE in (d.get("content") or ""), str(s))
s, d = ruf("/api/knowledge/content_search?q=" + q(MARKE))
check("Inhaltssuche findet sie", s == 200 and REL in (d.get("files") or []), "%s %s" % (s, d))
s, d = ruf("/api/knowledge/files")
alle = [f["path"] for o in (d if isinstance(d, list) else []) for f in o.get("files", [])]
check("Dateiliste mit ihr", REL in alle)

print("\nD. Wissenssuche im Dienst (/api/support/query, ohne KI)")
if not M._skill_active("support_assistant"):
    print("  NICHT GEPRUEFT: Skill support_assistant ist auf DEV aus")
else:
    # Treffer-Kandidat: indizierte Datei mit GENAU EINER Gruppe, deren Leser
    # "alle Angemeldeten" sind. Gelesen wird die Index-Metadatei NUR (kein
    # zweiter Index im Speicher, nichts wird geschrieben).
    meta = json.loads(Path("/opt/jarvis/data/vector_store/faiss_meta.json").read_text(encoding="utf-8"))
    eintraege = meta if isinstance(meta, list) else (meta.get("meta") or meta.get("chunks") or [])
    zuord = kg.get_assignments_map()
    gruppen = {g["id"]: g for g in kg.load()["groups"]}
    kandidat = None
    for e in eintraege:
        pfad = (e.get("file_path") or e.get("file") or e.get("path")) if isinstance(e, dict) else None
        text = (e.get("text") or e.get("chunk") or "") if isinstance(e, dict) else ""
        gids = zuord.get(kg._rel(pfad or ""), [])
        if pfad and len(gids) == 1 and gruppen.get(gids[0], {}).get("readers_alle") is True \
                and len(text.split()) >= 40:
            kandidat = (kg._rel(pfad), gids[0], " ".join(text.split()[5:25]))
            break
    if not kandidat:
        print("  NICHT GEPRUEFT: kein geeigneter indizierter Treffer gefunden")
    else:
        rel_k, gid_k, frage = kandidat
        rumpf = {"text": frage, "rag": True, "ai": False, "confluence": False,
                 "jira_open": False, "jira_all": False}

        def docs():
            st, dd = ruf("/api/support/query", "POST", rumpf)
            return st, [b.get("doc") for b in (dd.get("blocks") or []) if b.get("source") == "WISSEN"]
        st, vorher = docs()
        print("  Kandidat: %s (Gruppe %s)" % (rel_k, gid_k))
        check("Positivkontrolle: mit Leserecht ist der Treffer da", st == 200 and rel_k in vorher,
              "%s %s" % (st, vorher[:5]))
        # Die Datei wandert in die gesperrte Probegruppe (statt einer
        # Bestandsgruppe das Recht zu nehmen – der Leser steht als ehemaliger
        # globaler Editor in JEDER Bestandsgruppe).
        kg.set_assignment(rel_k, [zu["id"]])
        st, nachher = docs()
        check("in einer nicht lesbaren Gruppe ist er weg", st == 200 and rel_k not in nachher,
              "%s %s" % (st, nachher[:5]))
        lesbar = {g.get("id") for g in (ruf("/api/knowledge/groups")[1].get("groups") or [])}
        zuord2 = kg.get_assignments_map()
        fremd = [p for p in nachher if not (set(zuord2.get(kg._rel(p), [])) & lesbar)]
        check("… und KEIN Treffer stammt aus einer nicht lesbaren Gruppe", not fremd, str(fremd[:3]))
        kg.set_assignment(rel_k, [gid_k])
        st, wieder = docs()
        check("zurueck in der Bestandsgruppe: wieder da", rel_k in wieder, str(wieder[:5]))

print("\nE. Agent-Shell (Broker-Weg, isolierter Lauf) sieht keinen Wissensordner")
try:
    import asyncio
    from backend import lauf_tmp as LT
    from backend.tools.shell import ShellTool
    check("WISSEN_ORTE im Dienst-Code leer", tuple(LT.WISSEN_ORTE) == ())
    with LT.lauf_scope(LESER, privilegiert=False) as lauf:
        if lauf is None:
            print("  NICHT GEPRUEFT: kein isolierter Lauf moeglich")
        else:
            aus = asyncio.run(ShellTool().execute(
                command="test -e /opt/jarvis/data/rag && echo RAG-DA || echo RAG-FEHLT; "
                        "test -e /mnt/rag && echo MNT-DA || echo MNT-FEHLT; echo ENDE",
                timeout=90, _sandbox_user="jarvis_sandbox", _broker_user=LESER,
                _broker_context="[live] Leserechte je Wissensgruppe"))
            print("    " + str(aus)[-200:].replace("\n", " | "))
            check("Positivkontrolle: der Befehl lief isoliert",
                  "ENDE" in str(aus) and LT.ausfuehrung_unwirksam() is False)
            check("data/rag im Lauf nicht vorhanden", "RAG-FEHLT" in str(aus))
            check("/mnt/rag im Lauf nicht vorhanden", "MNT-FEHLT" in str(aus))
except Exception as e:                               # noqa: BLE001
    print("  NICHT GEPRUEFT: Shell-Weg nicht ausfuehrbar (%s)" % e)

print("\nF. Administrator (Sitzung am Zahnrad erhoeht) sieht alles")
ADMIN_TOKEN = M.generate_token(LESER, admin_erhoeht=True)
kg.set_assignment(REL, [zu["id"]])
s, d = ruf("/api/knowledge/groups", token=ADMIN_TOKEN)
ids = {g.get("id") for g in d.get("groups") or []}
if d.get("darf_ungruppiert") is not True:
    # Gemessen 2026-12-01: der Dienst laedt den Sitzungsspeicher EINMAL je
    # Prozess (sitzung_token._geladen) – eine Erhoehung, die DIESER Prozess
    # eintraegt, sieht er nie. Eine echte Admin-Sitzung gibt es nur ueber das
    # Zahnrad mit 2FA-Code. Lokal gemessen in tests/test_wissen_leserechte.py.
    print("  NICHT GEPRUEFT (5): eine erhoehte Admin-Sitzung laesst sich von aussen nicht "
          "herstellen (Zahnrad + 2FA); lokal im Waechter gemessen")
    ids = None
if ids is not None:
  check("Admin sieht auch die gesperrte Probegruppe", zu["id"] in ids)
  check("Admin sieht die Berechtigungsfelder",
        any("readers_alle" in g for g in d.get("groups") or []))
  s, d = ruf("/api/knowledge/file_read?path=" + q(REL), token=ADMIN_TOKEN)
  check("Admin liest die Datei der gesperrten Gruppe", s == 200 and MARKE in (d.get("content") or ""), str(s))
  s, d = ruf("/api/knowledge/groups/ungrouped", token=ADMIN_TOKEN)
  check("Admin bekommt die Liste der ungruppierten Dateien", s == 200, str(s))

# ── Wiederherstellung nachmessen ────────────────────────────────────────────
zurueck()
atexit.unregister(zurueck)
print("\nWiederherstellung")
check("Manifest byte-gleich zum Vorzustand", MANIFEST.read_bytes() == VORHER)
check("Probedatei entfernt", not PROBE.exists())

print("\nErgebnis: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
