#!/usr/bin/env python3
"""Waechter Befund Q2 (2026-12-15): Python laeuft in root-Skripten nur isoliert.

Bei ``python3 -c``, ``-`` und ``-m`` steht das Arbeitsverzeichnis vorn in
``sys.path``. Der Broker-Start wechselte nach ``/opt/jarvis`` (gehoert dem
Dienstbenutzer) und rief dort ``python3 -c 'import json…'`` – eine ``json.py``
im Projektbaum lief damit beim naechsten Broker-Start als root.

Geprueft wird:
  A  der Zerleger (Positivkontrollen an synthetischen Skripten – ohne sie waere
     jede Regel unten trivial wahr),
  B  REGEL ueber ``start_jarvis_root.sh``, ``deploy/security/*.sh`` und
     ``deploy/sandbox_python.sh``: jeder Python-Aufruf als BEFEHL (nicht als
     Text in echo, nicht im Kommentar) traegt ``-I`` als erstes Argument; auch
     in erzeugten Shell-Skripten (Heredoc mit ``#!/bin/sh``),
  C  ``start_jarvis_root.sh`` wechselt nie in ``$JARVIS_DIR``, der erste ``cd``
     geht nach ``/``,
  D  WIRKUNG des Modulstarts ``code_py`` aus ``start_jarvis_root.sh``: eine
     praeparierte ``json.py`` im Arbeitsverzeichnis wird NICHT geladen, das
     Modul laeuft trotzdem aus dem Broker-Code (Positivkontrolle: ohne -I wird
     sie geladen).

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ok = fehler = 0


def pruef(name, bedingung, detail=""):
    global ok, fehler
    if bedingung:
        ok += 1
        print(f"  OK   {name}")
    else:
        fehler += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


# ── Zerleger ────────────────────────────────────────────────────────────────
# Kein Bash-Parser im Projekt (bashlex fehlt) – dieser kennt genau das, was die
# Skripte benutzen: Anfuehrungszeichen, $( ), <( ), ${ }, $(( )), Heredocs,
# Umleitungen, Kommentare, Arrays. Ergebnis: Liste einfacher Befehle (Woerter),
# Befehlsersetzungen und Heredoc-Shellskripte rekursiv mit eingesammelt.

class Zerleger:
    TRENNER = set(";&|\n")

    def __init__(self, text):
        self.t = text
        self.i = 0
        self.befehle = []
        self.heredocs_offen = []   # (marke, strip_tabs)
        self.heredoc_rumpfe = []

    def ende(self):
        return self.i >= len(self.t)

    def zerlegen(self, bis_klammer=False):
        """Liest Befehle bis Dateiende bzw. bis zur schliessenden Klammer."""
        woerter = []
        tiefe = 0
        while not self.ende():
            c = self.t[self.i]
            if c == "\n":
                self._abschliessen(woerter)
                woerter = []
                self.i += 1
                self._heredocs_lesen()
                continue
            if c in " \t":
                self.i += 1
                continue
            if c == "\\" and self.t[self.i + 1:self.i + 2] == "\n":
                self.i += 2
                continue
            if c == "#":
                while not self.ende() and self.t[self.i] != "\n":
                    self.i += 1
                continue
            if c == "(":
                tiefe += 1
                self._abschliessen(woerter)
                woerter = []
                self.i += 1
                continue
            if c == ")":
                if bis_klammer and tiefe == 0:
                    self._abschliessen(woerter)
                    self.i += 1
                    return
                tiefe = max(0, tiefe - 1)
                self._abschliessen(woerter)
                woerter = []
                self.i += 1
                continue
            if c in self.TRENNER:
                self._abschliessen(woerter)
                woerter = []
                self.i += 1
                continue
            if c in "<>" or (c.isdigit() and re.match(r"\d+[<>]", self.t[self.i:])):
                self._umleitung()
                continue
            woerter.append(self._wort())
        self._abschliessen(woerter)

    def _abschliessen(self, woerter):
        if woerter:
            self.befehle.append(list(woerter))

    def _umleitung(self):
        m = re.match(r"\d*(<<<|<<-|<<|>>|<>|>&|<&|&>|>\||<|>)", self.t[self.i:])
        op = m.group(1)
        self.i += m.end()
        if op in (">&", "<&") and re.match(r"[0-9-]", self.t[self.i:self.i + 1]):
            while not self.ende() and self.t[self.i] in "0123456789-":
                self.i += 1
            return
        while not self.ende() and self.t[self.i] in " \t":
            self.i += 1
        start = self.i
        ziel = self._wort()
        if op in ("<<", "<<-"):
            # Ungequotete Marke: im Rumpf gelten \$, \` und \\ als Escapes –
            # das erzeugte Skript ist der Text NACH dem Aufloesen.
            gequotet = any(c in self.t[start:self.i] for c in "'\"\\")
            self.heredocs_offen.append((ziel, op == "<<-", gequotet))

    def _heredocs_lesen(self):
        while self.heredocs_offen:
            marke, tabs, gequotet = self.heredocs_offen.pop(0)
            rumpf = []
            while not self.ende():
                j = self.t.find("\n", self.i)
                zeile = self.t[self.i:] if j < 0 else self.t[self.i:j]
                self.i = len(self.t) if j < 0 else j + 1
                if (zeile.lstrip("\t") if tabs else zeile) == marke:
                    break
                rumpf.append(zeile)
            text = "\n".join(rumpf)
            if not gequotet:
                text = re.sub(r"\\([$`\\])", r"\1", text.replace("\\\n", ""))
            self.heredoc_rumpfe.append(text)

    def _ersetzung(self):
        """Nach `$(`, `<(` oder `>(`: Inhalt rekursiv als Befehle lesen."""
        self.zerlegen(bis_klammer=True)

    def _bis(self, auf, zu):
        """Ueberspringt bis zur passenden Klammer (fuer ${ } und $(( )))."""
        tiefe = 1
        while not self.ende() and tiefe:
            c = self.t[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "'" and auf == "{":
                j = self.t.find("'", self.i + 1)
                self.i = len(self.t) if j < 0 else j + 1
                continue
            if c == auf:
                tiefe += 1
            elif c == zu:
                tiefe -= 1
            self.i += 1

    def _wort(self):
        teile = []
        while not self.ende():
            c = self.t[self.i]
            if c in " \t\n;&|)" or (c == "(" and not teile):
                break
            if c in "<>" and self.t[self.i + 1:self.i + 2] == "(":
                self.i += 2
                self._ersetzung()
                teile.append("<ERSETZUNG>")
                continue
            if c in "<>":
                break
            if c == "(" and teile and "".join(teile).endswith("="):
                self.i += 1
                self._bis("(", ")")
                teile.append("(…)")
                continue
            if c == "(":
                break
            if c == "\\":
                teile.append(self.t[self.i + 1:self.i + 2])
                self.i += 2
                continue
            if c == "'":
                j = self.t.find("'", self.i + 1)
                if j < 0:
                    raise ValueError(f"offenes ' ab Zeichen {self.i}")
                teile.append(self.t[self.i + 1:j])
                self.i = j + 1
                continue
            if c == '"':
                self.i += 1
                teile.append(self._doppelt())
                continue
            if c == "$":
                teile.append(self._dollar())
                continue
            teile.append(c)
            self.i += 1
        return "".join(teile)

    def _dollar(self):
        if self.t.startswith("$((", self.i):
            j = self.t.find("))", self.i + 3)
            self.i = len(self.t) if j < 0 else j + 2
            return "<ARITH>"
        if self.t.startswith("$(", self.i):
            self.i += 2
            self._ersetzung()
            return "<ERSETZUNG>"
        if self.t.startswith("${", self.i):
            start = self.i
            self.i += 2
            self._bis("{", "}")
            return self.t[start:self.i]
        m = re.match(r"\$(\w+|[@*#?$!0-9-])", self.t[self.i:])
        if m:
            self.i += m.end()
            return m.group(0)
        self.i += 1
        return "$"

    def _doppelt(self):
        teile = []
        while not self.ende():
            c = self.t[self.i]
            if c == '"':
                self.i += 1
                return "".join(teile)
            if c == "\\":
                teile.append(self.t[self.i + 1:self.i + 2])
                self.i += 2
                continue
            if c == "$":
                teile.append(self._dollar())
                continue
            if c == "`":
                raise ValueError("Backticks nicht unterstuetzt")
            teile.append(c)
            self.i += 1
        raise ValueError('offenes "')


def befehle_aus(text, mit_heredoc_shell=True):
    z = Zerleger(text)
    z.zerlegen()
    if z.heredocs_offen:
        raise ValueError(f"Heredoc ohne Ende: {z.heredocs_offen}")
    erg = list(z.befehle)
    if mit_heredoc_shell:
        for rumpf in z.heredoc_rumpfe:
            if re.match(r"#!\s*/(usr/)?bin/(env\s+)?(ba)?sh\b", rumpf):
                erg += befehle_aus(rumpf)
    return erg


SCHLUESSELWOERTER = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}",
                     "exec", "time", "command", "nohup"}
PY_NAME = re.compile(r"^(?:/usr(?:/local)?/bin/)?python3(?:\.\d+)?$")


# X="$(command -v python3)" – die Ersetzung zerlegt der Zerleger als eigenen
# Befehl, die Zuweisung selbst traegt nur "<ERSETZUNG>"; deshalb am Text.
PY_SUCHE = re.compile(r"\b(\w+)=[\"']?\$\(\s*(?:command\s+-v|which|type\s+-P)\s+python3\b")


def py_variablen(befehle, text=""):
    """Variablen, denen ein Python-Interpreter zugewiesen wird (X=python3, X=/usr/bin/python3,
    X=$(command -v python3))."""
    namen = set(PY_SUCHE.findall(text))
    for b in befehle:
        for w in b:
            m = re.match(r"^(\w+)=(.*)$", w)
            if m and PY_NAME.match(m.group(2)):
                namen.add(m.group(1))
    return namen


def ist_python(wort, variablen):
    if PY_NAME.match(wort):
        return True
    m = re.match(r"^\$\{?(\w+)(?::?-([^}]*))?\}?$", wort)
    if m and (m.group(1) in variablen or (m.group(2) and PY_NAME.match(m.group(2)))):
        return True
    return False


def befehlskopf(b):
    """Entfernt Schluesselwoerter, Zuweisungen und Huellen (env, timeout, runuser)."""
    i = 0
    while i < len(b):
        w = b[i]
        if w in SCHLUESSELWOERTER or re.match(r"^\w+=", w):
            i += 1
            continue
        if w == "env":
            i += 1
            while i < len(b) and (b[i].startswith("-") or re.match(r"^\w+=", b[i])):
                i += 1
            continue
        if w == "timeout":
            i += 1
            while i < len(b) and b[i].startswith("-"):
                i += 1
            i += 1
            continue
        if w in ("runuser", "sudo", "setpriv", "nice"):
            j = b.index("--", i) if "--" in b[i:] else None
            if j is None:
                return []
            i = j + 1
            continue
        break
    return b[i:]


def python_aufrufe(befehle, text=""):
    variablen = py_variablen(befehle, text)
    erg = []
    for b in befehle:
        kopf = befehlskopf(b)
        if kopf and ist_python(kopf[0], variablen):
            erg.append(kopf)
    return erg


def isoliert(aufruf):
    return len(aufruf) > 1 and aufruf[1] == "-I"


# ── A: Positivkontrollen des Zerlegers ──────────────────────────────────────
print("A  Zerleger (synthetisch)")
PROBE = r'''#!/bin/bash
# python3 -c 'im Kommentar'
X="$(cd "$NEU" && env -i A=1 "$PY" -c 'import a' "$NEU" 2>&1 | tail -3)"
PY=/usr/bin/python3
Q="$(command -v python3 || true)"
"$Q" -c 'ueber command -v'
while read -r z; do :; done < <(python3 -c '
import sys
')
if python3 -I -c 'x'; then echo "python3 -c nur Text"; fi
exec "${TLS_PY:-python3}" -m modul
timeout 20 /usr/bin/python3 -I mod >> "$voll" 2>&1
runuser -u nobody -- "$PY" -c "import x"
cat > /tmp/x <<'EOF'
python3 -c 'heredoc-rumpf, kein befehl'
EOF
cat > /tmp/y <<EOF
#!/bin/sh
exec $PY -m erzeugt "\$@"
EOF
ARR=( "python3 -c" eins )
echo $(( 1 + 2 )) ${X:-python3 -c}
'''
try:
    p_bef = befehle_aus(PROBE)
except ValueError as e:
    abbruch(f"Zerleger wirft an der Probe: {e}")
p_auf = python_aufrufe(p_bef, PROBE)
texte = [" ".join(a[:3]) for a in p_auf]
erwartet = ["$PY -c import a", "python3 -c \nimport sys\n", "python3 -I -c",
            "${TLS_PY:-python3} -m modul", "/usr/bin/python3 -I mod", "$PY -c import x",
            "$PY -m erzeugt", "$Q -c ueber command -v"]
pruef("Probe: genau die acht Befehls-Aufrufe gefunden", sorted(texte) == sorted(erwartet),
      f"gefunden {texte}")
pruef("Probe: Kommentar, echo-Text, Heredoc-Rumpf, Array, ${…} zaehlen nicht",
      not any("Kommentar" in t or "nur Text" in t or "heredoc" in t for t in texte))
pruef("Probe: Regel erkennt die sechs ohne -I",
      sum(1 for a in p_auf if not isoliert(a)) == 6,
      f"{[' '.join(a[:2]) for a in p_auf if not isoliert(a)]}")
if fehler:
    abbruch("Zerleger misst nicht, was er soll – Regeln unten waeren nicht deutbar")

# ── B: Regel ueber die root-Skripte ────────────────────────────────────────
print("B  jeder Python-Aufruf in root-Skripten mit -I")
DATEIEN = [ROOT / "start_jarvis_root.sh", ROOT / "deploy/sandbox_python.sh"] \
    + sorted((ROOT / "deploy/security").glob("*.sh"))
if len(DATEIEN) < 3 or not all(p.is_file() for p in DATEIEN):
    abbruch("Skripte nicht gefunden")
gesamt = 0
for p in DATEIEN:
    try:
        bef = befehle_aus(p.read_text())
    except ValueError as e:
        abbruch(f"{p.relative_to(ROOT)} nicht zerlegbar: {e}")
    auf = python_aufrufe(bef, p.read_text())
    gesamt += len(auf)
    ohne = [" ".join(a[:3])[:90] for a in auf if not isoliert(a)]
    if auf:
        pruef(f"{p.relative_to(ROOT)}: {len(auf)} Aufrufe, alle mit -I", not ohne, f"ohne -I: {ohne}")
# Positivkontrolle gegen eine stumme Regel: in den Dateien, die laut Befund
# Python aufrufen, muss der Zerleger auch Aufrufe finden.
for name in ("start_jarvis_root.sh", "deploy/security/broker_installieren.sh",
             "deploy/security/firewall.sh", "deploy/security/deploy_key_einrichten.sh",
             "deploy/sandbox_python.sh"):
    t = (ROOT / name).read_text()
    n = len(python_aufrufe(befehle_aus(t), t))
    pruef(f"Positivkontrolle: Aufrufe in {name} gefunden", n > 0, "0 – Zerleger blind?")

# ── C: kein Wechsel in den Projektbaum ─────────────────────────────────────
print("C  start_jarvis_root.sh wechselt nicht in $JARVIS_DIR")
start_bef = befehle_aus((ROOT / "start_jarvis_root.sh").read_text())
cds = [befehlskopf(b) for b in start_bef if befehlskopf(b)[:1] == ["cd"]]
pruef("es gibt cd-Befehle (Positivkontrolle)", len(cds) > 0)
pruef("kein cd nach $JARVIS_DIR", not [c for c in cds if len(c) > 1 and "JARVIS_DIR" in c[1]],
      f"{[c for c in cds if len(c) > 1 and 'JARVIS_DIR' in c[1]]}")
# Der erste cd auf oberster Ebene (nicht in $( )) – CODE_DIR=$(cd …) zaehlt nicht.
z = Zerleger((ROOT / "start_jarvis_root.sh").read_text())
z.zerlegen()
erste_cd = next((b for b in z.befehle if b[:1] == ["cd"] and "<ERSETZUNG>" not in b
                 and not b[1:2] == ['$(dirname "${BASH_SOURCE[0]}")']
                 and b[1:2] != ["<ERSETZUNG>"]), None)
pruef("erster cd geht nach /", erste_cd is not None and erste_cd[1:2] == ["/"], f"{erste_cd}")

# ── D: Wirkung von code_py ─────────────────────────────────────────────────
print("D  Wirkung: code_py laedt keine json.py aus dem Arbeitsverzeichnis")
text = (ROOT / "start_jarvis_root.sh").read_text()
m = re.search(r"^CODE_PY_START='.*?'\ncode_py\(\) \{.*?\n\}\n", text, re.S | re.M)
# Fehlt der Helfer, ist das ein Befund (das Startskript startet Module dann
# anders), kein "konnte nicht laufen".
pruef("Helfer CODE_PY_START/code_py vorhanden", m is not None)
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    projekt, code = tmp / "projekt", tmp / "code"
    (code / "backend").mkdir(parents=True)
    projekt.mkdir()
    marke = tmp / "FALLE_GELADEN"
    (projekt / "json.py").write_text(f"open({str(marke)!r}, 'w').write('x')\n")
    (projekt / "backend").mkdir()
    (projekt / "backend/__init__.py").write_text(f"open({str(marke)!r}, 'w').write('b')\n")
    (code / "backend/__init__.py").write_text("")
    (code / "backend/probe.py").write_text(
        "import json, sys\nprint('NAME', __name__)\nprint('ARGV', json.dumps(sys.argv[1:]))\n"
        "print('JSON', json.__file__)\n")
    umg = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(projekt)}

    # Positivkontrolle: ohne -I greift die Falle wirklich
    subprocess.run(["/usr/bin/python3", "-c", "import json"], cwd=projekt, env=umg,
                   capture_output=True, timeout=30)
    falle_echt = marke.exists()
    pruef("Positivkontrolle: python3 -c ohne -I laedt json.py aus dem Arbeitsverzeichnis", falle_echt)
    if not falle_echt:
        abbruch("Falle laesst sich nicht herstellen – Wirkungsprobe nicht deutbar")
    marke.unlink()

    if m is None:
        print(f"\n{ok} OK, {fehler} FAIL")
        sys.exit(1)
    skript = f'CODE_DIR={str(code)!r}\n{m.group(0)}code_py backend.probe eins "zwei drei"\n'
    r = subprocess.run(["bash", "-c", skript], cwd=projekt, env=umg,
                       capture_output=True, text=True, timeout=30)
    aus = r.stdout
    pruef("code_py laeuft (rc 0)", r.returncode == 0, r.stderr[-300:])
    pruef("Modul aus dem Broker-Code als __main__", "NAME __main__" in aus, aus)
    pruef("Argumente kommen an", 'ARGV ["eins", "zwei drei"]' in aus, aus)
    pruef("json aus der Standardbibliothek", "JSON " in aus and str(projekt) not in aus, aus)
    pruef("Falle im Arbeitsverzeichnis/PYTHONPATH nicht geladen", not marke.exists())

print(f"\n{ok} OK, {fehler} FAIL")
sys.exit(1 if fehler else 0)
