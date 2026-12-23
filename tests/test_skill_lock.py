#!/usr/bin/env python3
"""Waechter: Skill-Locks (skills/<name>/requirements.lock) passen zu Manifest und Kern-Lock.

Hintergrund (BSI-Abgleich 2026-10-27): die Manifest-`dependencies` nennen nur
Versionen; die Kernpakete installiert die Lock mit `--require-hashes`. Eine
Skill-Lock schliesst diese Luecke – der Server installiert daraus nur Fehlendes
mit `--no-deps --require-hashes`. Das traegt nur, wenn die Datei stimmt:

  1. REGEL: ein Skill, dessen `dependencies` ALLE exakt festgelegt sind (`==`
     oder `name @ url`), hat eine Skill-Lock. Wer pinnt, will einen festen Stand
     – ohne Lock waere er nur halb fest (keine Pruefsummen, transitive frei).
     Fuer Skills mit offenen Grenzen (`>=`, ohne Version) gilt Regel 7.
  2. Jeder Eintrag traegt mindestens einen Hash – sonst lehnt pip mit
     `--require-hashes` die GANZE Datei ab, und zwar erst auf dem Server.
  3. Jede Manifest-Abhaengigkeit ist durch die Lock erfuellt; bei `name @ url`
     ist die Adresse dieselbe und der Hash der aus ihrem `#sha256=`.
  4. Jedes Paket, das auch in requirements.lock steht, hat DORT dieselbe
     Version – sonst wuerde eine Installation ein Kernpaket bewegen wollen.
  5. Kopf nennt den erzeugenden Befehl (`deploy/lock_erneuern.py --skill`).
  7. REGEL (2026-12-23, Haertungsliste 113): jede Manifest-Abhaengigkeit steht in der
     Kern-Lock oder in der Lock ihres Skills – was in keiner steht, laedt der Server
     OHNE Pruefsumme, ohne Ausnahme. Zwei Skill-Locks nennen
     fuer dasselbe Paket dieselbe Version (der Paketplan nimmt die erste), und pip
     selbst steht in der Kern-Lock.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (" – " + str(detail) if detail else ""))


def abbruch(grund):
    print("ABBRUCH (Exit 2): " + grund)
    sys.exit(2)


try:
    from packaging.requirements import Requirement
    from packaging.version import Version
    from backend import abhaengigkeiten as A
except Exception as e:  # noqa: BLE001
    abbruch(f"packaging/abhaengigkeiten nicht ladbar: {e}")


def norm(n):
    return re.sub(r"[-_.]+", "-", n).lower()


def versionen(text):
    return {norm(m.group(1)): m.group(2) for z in text.splitlines()
            if (m := re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)", z))}


def exakt(spec):
    try:
        r = Requirement(spec)
    except Exception:  # noqa: BLE001
        return False
    if r.url:
        return True
    ops = [s.operator for s in r.specifier]
    return ops == ["=="]


KERN = (ROOT / "requirements.lock").read_text(encoding="utf-8")
kern = versionen(KERN)
if len(kern) < 50:
    abbruch(f"requirements.lock zu klein gelesen ({len(kern)} Pakete) – Leser kaputt?")

skills = []
for mf in sorted((ROOT / "skills").glob("*/skill.json")):
    deps = json.loads(mf.read_text(encoding="utf-8")).get("dependencies") or []
    skills.append((mf.parent.name, deps))

print("\n── 1. Regel: exakt festgelegte Skills haben eine Lock")
pflicht = [s for s, d in skills if d and all(exakt(x) for x in d)]
check("Positivkontrolle: ai_mouse gilt als exakt festgelegt", "ai_mouse" in pflicht, pflicht)
check("Positivkontrolle: vision (>=) gilt NICHT als exakt", "vision" not in pflicht, pflicht)
for s in pflicht:
    check(f"{s}: skills/{s}/requirements.lock vorhanden",
          (ROOT / "skills" / s / "requirements.lock").is_file())

locks = sorted((ROOT / "skills").glob("*/requirements.lock"))
if not locks:
    abbruch("keine einzige Skill-Lock gefunden – Regel 2-5 waeren trivial wahr")

for lk in locks:
    s = lk.parent.name
    text = lk.read_text(encoding="utf-8")
    bl = A.lock_bloecke(text)
    ver = versionen(text)
    deps = dict(skills).get(s, [])
    print(f"\n── {s}: {len(bl)} Eintraege")
    check(f"{s}: Positivkontrolle – Eintraege gelesen", len(bl) >= len(deps) > 0, len(bl))
    ohne = [n for n, b in bl.items() if "--hash=sha256:" not in b]
    check(f"{s}: jeder Eintrag mit Hash", not ohne, ohne)
    for d in deps:
        r = Requirement(d)
        n = norm(r.name)
        if r.url:
            frag = re.search(r"#sha256=([0-9a-f]{64})", r.url)
            b = bl.get(n, "")
            check(f"{s}: {r.name} @ url – dieselbe Adresse und ihr Hash",
                  b.startswith(f"{r.name} @ {r.url}") and frag is not None
                  and f"--hash=sha256:{frag.group(1)}" in b, b[:160])
        else:
            v = ver.get(n)
            check(f"{s}: {d} erfuellt (Lock: {v})",
                  v is not None and r.specifier.contains(Version(v), prereleases=True), v)
    abw = sorted((n, v, kern[n]) for n, v in ver.items() if n in kern and kern[n] != v)
    check(f"{s}: Kernpakete in derselben Version wie requirements.lock", not abw, abw)
    check(f"{s}: Kopf nennt den Erzeuger",
          f"deploy/lock_erneuern.py --skill {s}" in text.split("\n", 1)[0], text[:120])

# ── 6. sentencepiece passt zu protobuf ─────────────────────────────────────
# ⚠ WARUM (ECHT 2026-12-03): GLiNER fiel bei JEDEM Aufruf aus. sentencepiece
# 0.2.3 bringt ein ``sentencepiece_model_pb2`` mit, das protobuf >= 7.36.1
# verlangt (``ValidateProtobufRuntimeVersion``); auf den Servern laeuft protobuf
# 6.33 (google-api-core u. a. verlangen < 7). transformers konnte den
# SentencePiece-Tokenizer von mdeberta nicht lesen, fiel auf tiktoken zurueck
# und warf "`tiktoken` is required". Zudem stand protobuf in KEINER Lock – eine
# Neuinstallation ohne google-Pakete haette es gar nicht gehabt.
# Regel: jede Lock mit sentencepiece fuehrt protobuf (selbst oder ueber die
# Kern-Lock), und die Gencode-Fassung der sentencepiece-Version passt dazu.
# Eine UNBEKANNTE sentencepiece-Version ist ein FAIL: ihr pb2 muss erst
# nachgemessen und hier eingetragen werden (``unzip -p <rad>
# sentencepiece/sentencepiece_model_pb2.py | head -20``).
SP_GENCODE = {
    "0.2.1": None,            # pb2 ohne Laufzeitpruefung (gemessen 2026-12-03)
    "0.2.2": None,            # dito
    "0.2.3": (7, 36, 1),      # "Protobuf Python Version: 7.36.1"
}


def _pb_passt(gencode, pb):
    """Regel von protobuf: Laufzeit nicht aelter als Gencode, gleiche Hauptversion."""
    if gencode is None:
        return Version(pb) >= Version("3.20")  # builder-Modul ab 3.20
    v = Version(pb)
    return v.major == gencode[0] and v.release[:3] >= gencode


print("\n── 6. sentencepiece passt zu protobuf")
# .get statt [..]: eine fehlende Fassung soll FAIL melden, nicht werfen.
check("Positivkontrolle: 0.2.3 verlangt protobuf 7.36.1 (6.33.6 passt nicht)",
      SP_GENCODE.get("0.2.3") is not None and not _pb_passt(SP_GENCODE.get("0.2.3"), "6.33.6")
      and _pb_passt(SP_GENCODE.get("0.2.3"), "7.36.1"))
check("Positivkontrolle: 0.2.2 mit protobuf 6.33.6 passt",
      "0.2.2" in SP_GENCODE and _pb_passt(SP_GENCODE.get("0.2.2"), "6.33.6"))
mit_sp = 0
for lk in [ROOT / "requirements.lock", *locks]:
    ver = versionen(lk.read_text(encoding="utf-8"))
    sp = ver.get("sentencepiece")
    if sp is None:
        continue
    mit_sp += 1
    name = lk.relative_to(ROOT)
    pb = ver.get("protobuf") or kern.get("protobuf")
    check(f"{name}: protobuf gefuehrt (neben sentencepiece {sp})", pb is not None, pb)
    check(f"{name}: sentencepiece {sp} nachgemessen (in SP_GENCODE)", sp in SP_GENCODE, sp)
    if pb is not None and sp in SP_GENCODE:
        check(f"{name}: sentencepiece {sp} laeuft mit protobuf {pb}",
              _pb_passt(SP_GENCODE[sp], pb), (SP_GENCODE[sp], pb))
check("Positivkontrolle: mindestens eine Lock fuehrt sentencepiece (anonymisierer)", mit_sp >= 1, mit_sp)

# ── 7. Nichts ohne Pruefsumme ───────────────────────────────────────────────
# Keine Ausnahmeliste: ein neuer Skill mit Paketen bekommt seine Lock per
# ``deploy/lock_erneuern.py --skill <name>``.


def ungelockt(deps, *locks_):
    """Abhaengigkeiten, die keine der Locks (Name -> irgendwas) fuehrt."""
    da = {n for lk_ in locks_ for n in lk_}
    return sorted(norm(Requirement(d).name) for d in deps if norm(Requirement(d).name) not in da)


def uneinig(je_skill, kern_):
    """Paket -> Fassungen, wo zwei Skill-Locks sich widersprechen (Kernpakete prueft Regel 4)."""
    alle = {}
    for ver_ in je_skill.values():
        for n, v in ver_.items():
            if n not in kern_:
                alle.setdefault(n, set()).add(v)
    return {n: sorted(v) for n, v in alle.items() if len(v) > 1}


print("\n── 7. Nichts ohne Pruefsumme")
check("Positivkontrolle: ein Paket in keiner Lock faellt auf",
      ungelockt(["Sonde_Paket>=1", "numpy"], {"numpy": "1"}) == ["sonde-paket"])
check("Positivkontrolle: zwei Fassungen desselben Pakets fallen auf",
      uneinig({"a": {"x": "1", "k": "1"}, "b": {"x": "2", "k": "2"}}, {"k": "1"}) == {"x": ["1", "2"]})
je_lock = {lk.parent.name: A.lock_bloecke(lk.read_text(encoding="utf-8")) for lk in locks}
frei = {s: u for s, d in skills if (u := ungelockt(d, kern, je_lock.get(s, {})))}
check("jede Skill-Abhaengigkeit steht in einer Lock", not frei, frei)
streit = uneinig({lk.parent.name: versionen(lk.read_text(encoding="utf-8")) for lk in locks}, kern)
check("Skill-Locks nennen fuer dasselbe Paket dieselbe Version", not streit, streit)
check("pip steht in der Kern-Lock", "pip" in kern)

print("\n" + "=" * 60)
print(f"Ergebnis: {OK} OK, {FAIL} FAIL")
print("=" * 60)
sys.exit(0 if FAIL == 0 else 1)
