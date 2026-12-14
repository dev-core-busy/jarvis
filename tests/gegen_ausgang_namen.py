#!/usr/bin/env python3
"""Gegenprobe zu test_ausgang_namen.py: beisst der Waechter?

Jede Verfaelschung trifft eine KOPIE von backend/ausgang_namen.py oder
deploy/security/ausgang.sh; der Waechter laeuft gegen die Kopie
(JARVIS_AUSGANG_NAMEN_PRUEFLING / JARVIS_AUSGANG_PRUEFLING) und muss mit Exit 1 rot
werden. Die Repo-Dateien werden nie angefasst. Vorher muss der Basislauf gruen sein.
Exit 0 = jede Verfaelschung erkannt, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
# Schreibschutz: kein Zurueckschreiben ueber fremde Aenderungen (Pflicht fuer
# jeden Harness). Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAMEN = REPO / "backend" / "ausgang_namen.py"
SKRIPT = REPO / "deploy" / "security" / "ausgang.sh"
WAECHTER = REPO / "tests" / "test_ausgang_namen.py"
VARIABLE = {NAMEN: "JARVIS_AUSGANG_NAMEN_PRUEFLING", SKRIPT: "JARVIS_AUSGANG_PRUEFLING"}

# (Datei, Name, alt, neu)
VERFAELSCHUNGEN = [
    (NAMEN, "Punkt im Muster beliebig", 're.escape(t) for t in muster', 't for t in muster'),
    (NAMEN, "Muster ohne Ende", 're.fullmatch("[^.]*".join', 're.match("[^.]*".join'),
    (NAMEN, "Q14: * laeuft ueber Punkte", 're.fullmatch("[^.]*".join', 're.fullmatch(".*".join'),
    (NAMEN, "fremde Adressen zaehlen mit", 'if name in kette and brauchbar(ip)', 'if brauchbar(ip)'),
    (NAMEN, "CNAME-Kette wird nicht verfolgt", '    for _ in verweise:\n        kette |=', '    for _ in []:\n        kette |='),
    (NAMEN, "unbrauchbare Adressen", 'if name in kette and brauchbar(ip)', 'if name in kette'),
    (NAMEN, "Anfragen zaehlen als Antwort", 'if not kennz & 0x8000 or kennz & 0x780F', 'if kennz & 0x780F'),
    (NAMEN, "Fehlerantworten zaehlen", 'kennz & 0x780F', 'kennz & 0x7800'),
    (NAMEN, "fremde Zeichen im Namen", 'or not _TEIL.match(teil) ', ''),
    (NAMEN, "Verweisschleife haengt nicht, wirft aber falsch", 'raise ValueError("Verweisschleife")', 'raise RuntimeError("Verweisschleife")'),
    (NAMEN, "kaputtes Paket wirft", '    except (ValueError, IndexError, struct.error):\n        return None\n    kette', '    except ValueError:\n        return None\n    kette'),
    # Mythos P8 (2026-12-07): Rahmung nur ab SYN-ACK, nach Luecke still bis FIN/RST
    (NAMEN, "TCP: Luecke wird uebersprungen statt verworfen",
     '                self.offen.pop(schluessel, None)        # Luecke/Ueberlappung: nie neu ansetzen\n                return []\n',
     '                self._setzen(schluessel, ((seq + len(daten)) & 0xFFFFFFFF, b""))\n'),
    (NAMEN, "TCP: ohne SYN-ACK neu ansetzen",
     '        if schluessel not in self.offen:\n            return []                       # Anfang nicht gesehen: nie raten\n',
     '        if schluessel not in self.offen:\n            self._setzen(schluessel, (seq, b""))\n'),
    (NAMEN, "TCP: FIN raeumt nicht ab", '        if flags & _FIN:\n            self.offen.pop(schluessel, None)\n', ''),
    (NAMEN, "TCP: RST raeumt nicht ab", '        if flags & _RST:\n            self.offen.pop(schluessel, None)\n            return []\n', ''),
    (NAMEN, "TCP: Wiederholung legt still",
     '            elif ((naechste - seq - len(daten)) & 0xFFFFFFFF) < 0x80000000:', '            elif False:'),
    (NAMEN, "TCP: Flags nicht aus dem Paket", '        flags = p[kopf + 13]\n', '        flags = 0x10\n'),
    # Mythos P20: interne Adressen aus DNS-Antworten
    (NAMEN, "Link-Local zugelassen", '    if not brauchbar(ip) or any(a in n for n in NIE):', '    if not brauchbar(ip):'),
    (NAMEN, "privat auch fuer Muster", '    return "*" not in muster or not any(a in n for n in NUR_FEST)', '    return True'),
    (NAMEN, "privat auch fuer feste Namen gesperrt", '    return "*" not in muster or not any(a in n for n in NUR_FEST)',
     '    return not any(a in n for n in NUR_FEST)'),
    (NAMEN, "Dienst traegt ohne Pruefung ein", '                    if not zulaessig(muster, ip):\n                        continue\n', ''),
    (NAMEN, "Neuaufbau ohne Pruefung", ' and passt(muster, name) and zulaessig(muster, ip):', ' and passt(muster, name):'),
    (NAMEN, "Carrier-NAT fehlt", '    "100.64.0.0/10",', ''),
    # Zusatz P8: nur Antworten auf vorgemerkte eigene Anfragen
    (NAMEN, "Antwort ohne Vormerkung uebernommen",
     "                if not f or not self._einloesen((proto, quelle, nach, f[0], f[2]), jetzt):", "                if False:"),
    (NAMEN, "Vormerkung nicht verbraucht", "        bis = self.vorgemerkt.pop(schluessel, 0)", "        bis = self.vorgemerkt.get(schluessel, 0)"),
    (NAMEN, "Frist der Vormerkung ignoriert", "        return bis > jetzt\n", "        return bis > 0\n"),
    (NAMEN, "Kennung nicht verglichen", "    return (kennung, bool(kennz & 0x8000), name) if name else None",
     "    return (0, bool(kennz & 0x8000), name) if name else None"),
    (NAMEN, "Frage nicht verglichen", "    return (kennung, bool(kennz & 0x8000), name) if name else None",
     '    return (kennung, bool(kennz & 0x8000), "x") if name else None'),
    (NAMEN, "Port nicht verglichen", "        bis = self.vorgemerkt.pop(schluessel, 0)",
     "        bis = next((self.vorgemerkt.pop(k) for k in list(self.vorgemerkt)"
     " if k[:2] + k[3:] == schluessel[:2] + schluessel[3:]), 0)"),
    (NAMEN, "Protokoll nicht verglichen", "        bis = self.vorgemerkt.pop(schluessel, 0)",
     "        bis = next((self.vorgemerkt.pop(k) for k in list(self.vorgemerkt) if k[1:] == schluessel[1:]), 0)"),
    (NAMEN, "Server nicht verglichen", "        bis = self.vorgemerkt.pop(schluessel, 0)",
     "        bis = next((self.vorgemerkt.pop(k) for k in list(self.vorgemerkt)"
     " if k[:1] + k[2:] == schluessel[:1] + schluessel[2:]), 0)"),
    (NAMEN, "Vormerkung nie eingeschaltet", "            self.nur_vorgemerkt = bool(self.anfragen)", "            self.nur_vorgemerkt = False"),
    (NAMEN, "alter Satz: Kette nicht nachgetragen",
     '    r = nft("list", "table", "inet", TABELLE)\n    if r is None or r.returncode:\n        return ""\n', '    return ""\n'),
    (NAMEN, "TCP-Anfragen nie zusammengesetzt", "        self.strom_fragen = TcpStrom(anfang=_SYN)", "        self.strom_fragen = TcpStrom()"),
    (NAMEN, "Vormerkungen ungedeckelt", "        while len(self.vorgemerkt) > MAX_VORGEMERKT:", "        while False:"),
    (SKRIPT, "Skript ohne Anfrage-Kette",
     '    echo "        meta l4proto { tcp, udp } th dport 53 ct direction original queue flags bypass to $WARTESCHLANGE"\n', ''),
    (NAMEN, "TCP: Strom beginnt beim SYN-ACK ohne +1",
     '                self._setzen(schluessel, ((seq + 1) & 0xFFFFFFFF, b""))', '                self._setzen(schluessel, (seq, b""))'),
    (NAMEN, "TCP: unbegrenzt offen", 'while len(self.offen) > self.hoechstens:', 'while False:'),
    (NAMEN, "jeder DNS-Server darf freischalten", '        if von != 53 or quelle not in self.server:\n', '        if von != 53:\n'),
    (NAMEN, "Antwort geht VOR dem Eintragen durch", '                    try:\n                        self.paket(roh)\n', '                    try:\n                        schlange.durchlassen(kennung); time.sleep(0.05); self.paket(roh)\n'),
    (NAMEN, "Antwort bleibt liegen", '                        schlange.durchlassen(kennung)\n', '                        pass\n'),
    (NAMEN, "keine Mindestfrist", 'max(FRIST_MIN_S, min(ttl, FRIST_MAX_S))', 'min(ttl, FRIST_MAX_S)'),
    (NAMEN, "keine Hoechstfrist", 'max(FRIST_MIN_S, min(ttl, FRIST_MAX_S))', 'max(FRIST_MIN_S, ttl)'),
    (NAMEN, "Frist wird verkuerzt", 'max(bis, namen.get(name, [0, 0])[1])', 'bis'),
    (NAMEN, "Abgelaufenes fuellt", 'if bis > jetzt + 1 and passt', 'if passt'),
    (NAMEN, "Namen je Adresse ungedeckelt", 'if len(namen) > MAX_NAMEN_JE_ADRESSE:', 'if False:'),
    (NAMEN, "Adressen ungedeckelt", 'key=alter)[-MAX_ADRESSEN:]', 'key=alter)'),
    (NAMEN, "nie vergessen", 'if alter(ip) > jetzt - MERKEN_S', 'if True'),
    (NAMEN, "Merkdatei fuer alle lesbar", 'os.O_TRUNC, 0o600)', 'os.O_TRUNC, 0o644)'),
    (NAMEN, "kaputte Merkdatei wirft", '        except (OSError, ValueError, KeyError, TypeError, AttributeError):\n            return cls()', '        except OSError:\n            return cls()'),
    (NAMEN, "Adressen ohne Frist", 'f"{ip} timeout {t}s expires {t}s"', 'f"{ip}"'),
    (NAMEN, "gleicher timeout erneuert nicht (ECHT 2026-12-05)", 'f"{ip} timeout {t}s expires {t}s"', 'f"{ip} timeout {t}s"'),
    (NAMEN, "Dienststart laesst die Mengen leer", 'if adressen and eintragen({menge: adressen}, jetzt):', 'if False:'),
    (NAMEN, "SIGHUP wirkungslos", '                self.satz_lesen()\n                wecken.set()\n', ''),
    (NAMEN, "feste Namen nicht nachgeschlagen (Dienst)", 'erg = aufloesen(feste, 40)', 'erg = {}'),
    (NAMEN, "Namen aus /etc/hosts fehlen", '            for name, ips in erg.items():\n                self.uebernehmen', '            for name, ips in []:\n                self.uebernehmen'),
    (NAMEN, "feste Namen nicht nachgeschlagen (Laden)", '    for name, ips in aufloesen([m for m in mengen if "*" not in m], 6).items():', '    for name, ips in []:'),
    (NAMEN, "geordnetes Ende vergisst", '        with self.sperre:\n            self.gedaechtnis.speichern(time.time())\n\n\ndef', '\n\ndef'),
    (NAMEN, "gescheitertes Eintragen gilt als gelungen", '[:300]}", file=sys.stderr, flush=True)\n            return False\n    return True', '[:300]}", file=sys.stderr, flush=True)\n    return True'),
    (SKRIPT, "anderer Mengenname als im Dienst", 'sha256sum | cut -c1-12', 'sha256sum | cut -c2-13'),
    (SKRIPT, "DNS-Antworten gehen am Dienst vorbei", 'sport 53 ct direction reply queue flags bypass to $WARTESCHLANGE"',
     'sport 53 ct direction reply queue flags bypass to 4712"'),
    (SKRIPT, "ohne Dienst kein DNS", 'sport 53 ct direction reply queue flags bypass to', 'sport 53 ct direction reply queue to'),
    (SKRIPT, "Anfragen ohne bypass: ohne Dienst kein DNS", 'dport 53 ct direction original queue flags bypass to',
     'dport 53 ct direction original queue to'),
]


def lauf(env_extra):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env_extra)
    p = subprocess.run([sys.executable, str(WAECHTER)], capture_output=True, text=True, timeout=600, env=env)
    return p.returncode, p.stdout


def main():
    for f in (NAMEN, SKRIPT, WAECHTER):
        if not f.is_file():
            print(f"ABBRUCH: {f} fehlt")
            return 2
    rc, aus = lauf({})
    if rc != 0:
        print(f"ABBRUCH: Basislauf nicht gruen (rc={rc})\n{aus[-800:]}")
        return 2
    print("Basislauf gruen.", flush=True)
    nicht = 0
    with tempfile.TemporaryDirectory() as d:
        for datei, name, alt, neu in VERFAELSCHUNGEN:
            text = datei.read_text()
            if text.count(alt) != 1:
                print(f"  ABBRUCH: Stelle fuer '{name}' nicht eindeutig ({text.count(alt)}x)")
                return 2
            kopie = Path(d) / datei.name
            kopie.write_text(text.replace(alt, neu))
            rc, aus = lauf({VARIABLE[datei]: str(kopie)})
            if rc == 1 and "ERGEBNIS" in aus:
                print(f"  ✓ {name}: erkannt ({aus.count('  FAIL ')} FAIL)", flush=True)
            else:
                nicht += 1
                print(f"  ✗ {name}: NICHT erkannt (rc={rc})", flush=True)
    print(f"\n{len(VERFAELSCHUNGEN) - nicht}/{len(VERFAELSCHUNGEN)} erkannt")
    return 1 if nicht else 0


if __name__ == "__main__":
    sys.exit(main())
