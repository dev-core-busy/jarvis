#!/usr/bin/env python3
"""Waechter: Die Beschreibungen der Root-Freigaben erscheinen in der Oberflaechensprache.

GEMELDET 2026-11-26: bei FR stand die Liste "Root-Freigaben" deutsch. Der Broker
(eigener Prozess, root) legt je Op einen DEUTSCHEN Satz in der Policy ab;
``GET /api/broker/ops`` uebersetzt ihn ueber ``backend/server_texte.json``
(``sprache.satz_uebersetzen``, Vorlagen mit {w1} fuer Dienst, Pfad, Benutzer).

Zusagen:
  1. JEDE Op im Register (``ops._REGISTRY``) liefert mit Probewerten einen Satz,
     der in EN, FR und NL uebersetzt wird – fuer jede Verzweigung ihrer
     Beschreibung (cve_beheben: vier Faelle, shell_root: kurz und gekuerzt,
     systemctl: mit und ohne Einheit). Die Werte stehen danach im uebersetzten
     Satz (sie werden eingesetzt, nicht verschluckt).
  2. Altbestand: Saetze entfallener oder umbenannter Ops, die auf DEV in der
     Policy stehen (gemessen 2026-11-28), werden ebenfalls uebersetzt.
  3. Verdrahtung (Regel am Syntaxbaum von main.py): ``broker_ops_list`` fuehrt
     jede ``description`` durch ``sprache.satz_uebersetzen`` mit der Sprache der
     Anfrage und gibt die so bearbeitete Liste zurueck.

Eine neue Op ohne Eintrag in server_texte.json macht diesen Waechter rot.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OK = FAIL = 0


def check(text, bed, info=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {text}")
    else:
        FAIL += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


def abbruch(grund):
    print(f"NICHT PRUEFBAR: {grund}")
    sys.exit(2)


# Policy und Audit in einen Sandkasten – der Import liest sie nicht, aber ein
# Fehlgriff darf nie /etc/jarvis treffen.
_SK = tempfile.mkdtemp(prefix="test_broker_op_texte_")
os.environ["JARVIS_BROKER_POLICY"] = os.path.join(_SK, "policy.json")
os.environ["JARVIS_BROKER_AUDIT"] = os.path.join(_SK, "audit.jsonl")
try:
    from backend.broker import ops
    from backend import sprache
except Exception as e:  # noqa: BLE001
    abbruch(f"Module nicht ladbar: {e}")

REG = ops._REGISTRY
if len(REG) < 30:
    abbruch(f"Positivkontrolle: nur {len(REG)} Ops im Register")
if sprache.satz_uebersetzen("Netzwerk-Freigabe aushaengen: /mnt/x", "fr") is None and \
        not any(e.get("de", "").startswith("Netzwerk-Freigabe") for e in sprache.texte()):
    abbruch("Positivkontrolle: server_texte.json nicht lesbar")


class Args(dict):
    """Probewerte: jedes nicht vorgegebene Feld bekommt einen erkennbaren Wert."""
    def get(self, k, d=None):
        if k in self:
            return dict.get(self, k)
        return f"PROBE_{k}"


def faelle(name):
    if name == "cve_beheben":
        return [Args(pakete=["a", "b"], nur_sicherheit=ns, index=ix)
                for ns in (True, False) for ix in (False, True)]
    if name == "shell_root":
        return [Args(command="ls PROBE_kurz"),
                Args(command="echo " + "PROBE_lang" * (ops.SHELL_ROOT_ANZEIGE_MAX // 5))]
    if name == "systemctl":
        return [Args(action="restart", unit="PROBE.service"), Args(action="daemon-reload", unit="")]
    return [Args()]


print("1. Jede Op des Registers wird uebersetzt")
fehlt, verschluckt, n = [], [], 0
for name, eintrag in sorted(REG.items()):
    beschr = eintrag[2]
    for a in faelle(name):
        try:
            de = beschr(a)
        except Exception as e:  # noqa: BLE001
            fehlt.append(f"{name}: Beschreibung wirft {e}")
            continue
        n += 1
        for sp in ("en", "fr", "nl"):
            aus = sprache.satz_uebersetzen(de, sp)
            if not aus:
                fehlt.append(f"{name}/{sp}: {de[:70]}")
                continue
            # eingesetzte Werte muessen im uebersetzten Satz stehen
            for wort in [w for w in de.split() if "PROBE" in w]:
                kern = wort.strip("'():,;")
                if kern and kern[:40] not in aus:
                    verschluckt.append(f"{name}/{sp}: {kern[:30]}")
check(f"Positivkontrolle: {n} Beschreibungen aus {len(REG)} Ops erzeugt", n >= len(REG))
check("jede Beschreibung hat EN, FR und NL in server_texte.json", not fehlt,
      " | ".join(fehlt[:6]) + (f" … (+{len(fehlt) - 6})" if len(fehlt) > 6 else ""))
check("eingesetzte Werte (Dienst, Pfad, Benutzer) stehen im uebersetzten Satz", not verschluckt,
      " | ".join(sorted(set(verschluckt))[:6]))
probe = sprache.satz_uebersetzen("Dienststeuerung: systemctl restart jarvis.service", "fr")
check("Beispiel FR: Dienststeuerung", probe == "Contrôle de service : systemctl restart jarvis.service", str(probe))
check("DE bleibt unveraendert (keine Uebersetzung ins Deutsche)",
      sprache.satz_uebersetzen("Dienststeuerung: systemctl restart x", "de") is None)

print("\n2. Altbestand entfallener/umbenannter Ops")
ALT = [
    "AI-Mouse-Anwendung bauen (.NET-SDK bereitstellen und uebersetzen)",
    "Arbeitsverzeichnis eines Agent-Laufs entfernen (privates /tmp)",
    "Shell-Befehl als unprivilegierter Sandbox-User 'jarvis_sandbox' ausfuehren",
    "OS-Sandbox deaktivieren",
]
for s in ALT:
    check("FR: " + s[:60], bool(sprache.satz_uebersetzen(s, "fr")))

print("\n3. Verdrahtung in main.py")
baum = ast.parse((ROOT / "backend" / "main.py").read_text(encoding="utf-8"))
fn = next((k for k in ast.walk(baum) if isinstance(k, ast.AsyncFunctionDef) and k.name == "broker_ops_list"), None)
if fn is None:
    abbruch("broker_ops_list nicht gefunden")
rufe = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]
ueb = [c for c in rufe if isinstance(c.func, ast.Attribute) and c.func.attr == "satz_uebersetzen"]
check("satz_uebersetzen wird gerufen", bool(ueb))
def _ist_description(x):
    """``e["description"]`` oder ``e.get("description")``."""
    if isinstance(x, ast.Subscript):
        return getattr(x.slice, "value", None) == "description"
    return (isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "get" and x.args
            and getattr(x.args[0], "value", None) == "description")


arg_desc = any(c.args and _ist_description(c.args[0]) for c in ueb)
check("…mit der description des Eintrags", arg_desc)
sprache_aus_anfrage = any(isinstance(c.func, ast.Attribute) and c.func.attr == "aktuell" for c in rufe)
check("…in der Sprache der Anfrage (sprache.aktuell())", sprache_aus_anfrage)
zugewiesen = any(isinstance(z, ast.Assign) and any(
    isinstance(t, ast.Subscript) and getattr(t.slice, "value", None) == "description" for t in z.targets)
    for z in ast.walk(fn))
check("…und schreibt das Ergebnis zurueck in den Eintrag", zugewiesen)
antwort_ops = any(isinstance(d, ast.Dict) and any(
    isinstance(k, ast.Constant) and k.value == "ops" and isinstance(v, ast.Name) and v.id == "ops"
    for k, v in zip(d.keys, d.values)) for d in ast.walk(fn))
check("die Antwort traegt die bearbeitete Liste (ops), nicht die rohe", antwort_ops)

print(f"\nERGEBNIS: {OK}/{OK + FAIL}")
sys.exit(0 if FAIL == 0 else 1)
