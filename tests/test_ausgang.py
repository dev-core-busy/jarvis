#!/usr/bin/env python3
"""Waechter: Ausgangsfilter fuer den ganzen Host (Haertung D1, deploy/security/ausgang.sh).

Zusagen:
  - Der Satz aus ``--zeigen`` LAEDT (nft im Wegwerf-Namensraum, unshare -rn) und
    wird an der JSON-Liste gemessen, nicht am Text.
  - Kette ``out`` am Hook output; MODUS=protokoll (auch wenn MODUS fehlt) ->
    policy accept, MODUS=sperre -> policy drop.
  - Reihenfolge: loopback, dann bestehende Verbindungen, dann Pakete ohne
    gueltige Verbindung (ct state invalid: gezaehlt, ohne Protokollzeile, je
    Modus durchgelassen bzw. verworfen), dann die Freigaben und Blockaden,
    dann die Nachzuegler (TCP ohne SYN, das conntrack fuer neu haelt: gezaehlt,
    ohne Protokollzeile, Urteil = policy – seit 2026-12-11), dann IGMP-Meldungen
    des Kernels (ip daddr 224.0.0.0/4 + l4proto igmp: gezaehlt, ohne
    Protokollzeile, Urteil = policy – seit 2026-12-13), die Log-Regel ZULETZT
    (gedrosselt, mit uid, Praefix je Modus). Kein accept hinter der Log-Regel.
  - Jede Benutzer-Freigabe ist an genau die uid des Benutzers gebunden; eine
    "alle"-Freigabe an keine uid, aber an ein Ziel.
  - Blockaden (``blockiere``, seit 2026-12-06): verwerfen in BEIDEN Modi, gezaehlt
    und OHNE Protokollzeile, stehen HINTER allen Freigaben (auch wenn sie in der
    Datei davor stehen) und VOR der Log-Regel; Benutzer- und Namensbindung wie bei
    einer Freigabe, "alle" mit "*" wird auch hier abgewiesen.
  - Ungueltige Konfigurationen (unbekannter Benutzer, kaputter Port/Ziel,
    "alle" mit "*", falscher MODUS, icmp mit Port, fehlende Datei) brechen mit
    Fehler ab und geben KEINEN Satz aus.

  [0] Positivkontrollen: nft im Namensraum nimmt einen guten Satz an, lehnt einen
      kaputten ab, und ``--zeigen`` liefert ueberhaupt einen Satz. Sonst Exit 2.

Fuer die Gegenprobe: JARVIS_AUSGANG_PRUEFLING zeigt auf eine Kopie.
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKRIPT = Path(os.environ.get("JARVIS_AUSGANG_PRUEFLING") or REPO / "deploy" / "security" / "ausgang.sh")
TABELLE = "jarvis_ausgang"
OK = FAIL = 0


def check(name, bedingung, detail=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  \033[32m✓\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31m✗\033[0m {name}" + (f" – {detail}" if detail else ""))


def abbruch(grund):
    print(f"ABBRUCH: {grund}")
    sys.exit(2)


def zeigen(konf_text):
    """``ausgang.sh --zeigen`` mit einer Wegwerf-Konfiguration: (rc, stdout, stderr)."""
    with tempfile.TemporaryDirectory() as d:
        konf = Path(d) / "ausgang.conf"
        if konf_text is not None:
            konf.write_text(konf_text)
        env = dict(os.environ, JARVIS_AUSGANG_CONF=str(konf))
        p = subprocess.run(["bash", str(SKRIPT), "--zeigen"], capture_output=True, text=True,
                           timeout=30, env=env)
        return p.returncode, p.stdout, p.stderr


def laden_json(text):
    """Satz im Namensraum laden und als JSON listen: (rc, liste oder Meldung)."""
    with tempfile.NamedTemporaryFile("w", suffix=".nft", delete=False) as f:
        f.write(text)
    try:
        p = subprocess.run(["unshare", "-rn", "sh", "-c",
                            'nft -f "$1" && nft -j list table inet "$2"', "sh", f.name, TABELLE],
                           capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return p.returncode, (p.stderr or p.stdout).strip()[:300]
        return 0, json.loads(p.stdout)["nftables"]
    finally:
        os.unlink(f.name)


def kette_und_regeln(liste):
    kette = next((o["chain"] for o in liste if "chain" in o and o["chain"].get("name") == "out"), None)
    regeln = [o["rule"] for o in liste if "rule" in o and o["rule"].get("chain") == "out"]
    return kette, regeln


def hat(regel, schluessel):
    """Kommt ein Ausdruck mit diesem Schluessel in der Regel vor (accept, log, limit ...)?"""
    return any(schluessel in ausdruck for ausdruck in regel.get("expr", []))


def skuids(regel):
    """Alle uid-Bedingungen der Regel (meta skuid == N)."""
    werte = []
    for ausdruck in regel.get("expr", []):
        m = ausdruck.get("match")
        if m and m.get("left") == {"meta": {"key": "skuid"}}:
            werte.append((m.get("op"), m.get("right")))
    return werte


def hat_ziel(regel):
    for ausdruck in regel.get("expr", []):
        m = ausdruck.get("match")
        if m and m.get("left") == {"payload": {"protocol": "ip", "field": "daddr"}}:
            return True
    return False


def ist_lo(regel):
    return any(a.get("match", {}).get("left") == {"meta": {"key": "oifname"}}
               and a["match"].get("right") == "lo" for a in regel.get("expr", [])) and hat(regel, "accept")


def ist_bestehend(regel):
    for a in regel.get("expr", []):
        m = a.get("match")
        if m and m.get("left") == {"ct": {"key": "state"}}:
            r = m.get("right")
            r = set(r if isinstance(r, list) else [r])
            return r == {"established", "related"} and hat(regel, "accept")
    return False


def ist_ungueltig(regel):
    """Trifft die Regel GENAU ct state invalid – und nichts weiter?"""
    treffer = [a["match"] for a in regel.get("expr", []) if "match" in a]
    if len(treffer) != 1 or treffer[0].get("left") != {"ct": {"key": "state"}}:
        return False
    r = treffer[0].get("right")
    return set(r if isinstance(r, list) else [r]) == {"invalid"}


def ist_nachzuegler(regel):
    """Trifft die Regel GENAU ct state new UND tcp flags ohne syn – und nichts weiter?"""
    treffer = [a["match"] for a in regel.get("expr", []) if "match" in a]
    zustand = [m for m in treffer if m.get("left") == {"ct": {"key": "state"}}]
    flags = [m for m in treffer if m.get("left") == {"payload": {"protocol": "tcp", "field": "flags"}}]
    if len(treffer) != 2 or len(zustand) != 1 or len(flags) != 1:
        return False
    r = zustand[0].get("right")
    return set(r if isinstance(r, list) else [r]) == {"new"} and flags[0].get("op") == "!" and flags[0].get("right") == "syn"


def ist_igmp(regel):
    """Trifft die Regel GENAU ip daddr 224.0.0.0/4 UND l4proto igmp – und nichts weiter?"""
    treffer = [a["match"] for a in regel.get("expr", []) if "match" in a]
    ziel = [m for m in treffer if m.get("left") == {"payload": {"protocol": "ip", "field": "daddr"}}]
    proto = [m for m in treffer if m.get("left") == {"meta": {"key": "l4proto"}}]
    if len(treffer) != 2 or len(ziel) != 1 or len(proto) != 1:
        return False
    return (ziel[0].get("op") == "==" and ziel[0].get("right") == {"prefix": {"addr": "224.0.0.0", "len": 4}}
            and proto[0].get("op") == "==" and proto[0].get("right") == "igmp")


# Lokale Benutzer, die es auf jedem Debian gibt – der Waechter darf nicht von
# Server-Konten abhaengen.
NOBODY = pwd.getpwnam("nobody").pw_uid
GUT = (
    "MODUS={modus}\n"
    "erlaube alle udp 53 192.0.2.53,192.0.2.54\n"
    "erlaube alle tcp 445 192.0.2.45\n"
    "erlaube root tcp 22,443 *\n"
    "erlaube nobody icmp - 192.0.2.0/24\n"
    "erlaube nobody tcp 8000-8100 198.51.100.7\n"
    "erlaube 4321 udp - 198.51.100.8\n"
)

print("[0] Positivkontrollen")
if not shutil.which("unshare") or not shutil.which("nft"):
    abbruch("unshare oder nft fehlt")
rc, _ = laden_json("table inet jarvis_ausgang {\n chain out {\n  type filter hook output priority 0; policy accept;\n }\n}\n")
if rc != 0:
    abbruch(f"nft im Namensraum nimmt einen guten Satz nicht an: {_}")
rc, _ = laden_json("table inet jarvis_ausgang {\n chain out {\n  kaputt\n }\n}\n")
if rc == 0:
    abbruch("nft im Namensraum nimmt einen kaputten Satz an – die Messung waere wertlos")
if not SKRIPT.is_file():
    abbruch(f"Pruefling fehlt: {SKRIPT}")
rc, satz, err = zeigen(GUT.format(modus="protokoll"))
if rc != 0 or "table inet" not in satz:
    abbruch(f"--zeigen liefert keinen Satz (rc={rc}): {err.strip()[:200]}")
print("  ✓ Messwerkzeug arbeitet")

print("[1] Protokollmodus: Satz laedt, Kette und Reihenfolge")
rc, liste = laden_json(satz)
check("Satz laedt im Namensraum", rc == 0, str(liste))
if rc == 0:
    kette, regeln = kette_und_regeln(liste)
    check("Kette out am Hook output", bool(kette) and kette.get("hook") == "output", str(kette))
    check("protokoll -> policy accept", bool(kette) and kette.get("policy") == "accept", str(kette))
    check("erste Regel: loopback accept", bool(regeln) and ist_lo(regeln[0]))
    check("zweite Regel: established,related accept", len(regeln) > 1 and ist_bestehend(regeln[1]))
    letzte = regeln[-1] if regeln else {}
    log = next((a["log"] for a in letzte.get("expr", []) if "log" in a), None)
    check("letzte Regel protokolliert", log is not None, str(letzte)[:200])
    check("Log-Regel gedrosselt", hat(letzte, "limit"))
    check("Log-Regel nennt die uid (flags skuid)",
          bool(log) and "skuid" in (log.get("flags") if isinstance(log.get("flags"), list) else [log.get("flags")]),
          str(log))
    check("Praefix im Protokollmodus nft-aus-frei", bool(log) and log.get("prefix") == "nft-aus-frei: ", str(log))
    check("Log-Regel verwirft/erlaubt selbst nichts", not hat(letzte, "accept") and not hat(letzte, "drop"))
    ung = regeln[2] if len(regeln) > 2 else {}
    check("dritte Regel: ct state invalid, gezaehlt, im Protokollmodus durchgelassen, ohne Log",
          ist_ungueltig(ung) and hat(ung, "counter") and hat(ung, "accept") and not hat(ung, "log"), str(ung)[:200])
    nach = regeln[-3] if len(regeln) > 2 else {}
    check("drittletzte Regel: Nachzuegler (neu, ohne SYN), gezaehlt, im Protokollmodus durchgelassen, ohne Log",
          ist_nachzuegler(nach) and hat(nach, "counter") and hat(nach, "accept") and not hat(nach, "log")
          and not nach.get("comment"), str(nach)[:200])
    igmp = regeln[-2] if len(regeln) > 1 else {}
    check("vorletzte Regel: IGMP an Multicast, gezaehlt, im Protokollmodus durchgelassen, ohne Log, ohne Kommentar",
          ist_igmp(igmp) and hat(igmp, "counter") and hat(igmp, "accept") and not hat(igmp, "log")
          and not igmp.get("comment"), str(igmp)[:200])
    freigaben = regeln[3:-3]
    check("alle sechs Freigaben stehen zwischen Anfang und Log-Regel", len(freigaben) == 6, str(len(freigaben)))
    check("jede Freigabe endet mit accept", all(hat(r, "accept") for r in freigaben))
    erwartet = [None, None, 0, NOBODY, NOBODY, 4321]
    for r, uid in zip(freigaben, erwartet):
        name = r.get("comment", "?")
        if uid is None:
            check(f"'{name}': an keine uid gebunden, aber an ein Ziel", skuids(r) == [] and hat_ziel(r), str(r)[:200])
        else:
            check(f"'{name}': genau an uid {uid} gebunden", skuids(r) == [("==", uid)], str(skuids(r)))

print("[1b] udp/tcp: beide Protokolle in einer Freigabe")


def treffer_von(regel, links):
    """Rechte Seite der Bedingung mit dieser linken Seite (None = keine)."""
    for x in regel.get("expr", []):
        m = x.get("match")
        if m and m.get("left") == links:
            return m.get("right")
    return None


def menge(wert):
    """nft-JSON-Wert als Menge: {"set": [...]} oder Einzelwert; Bereiche als Tupel."""
    roh = wert.get("set") if isinstance(wert, dict) and "set" in wert else [wert]
    return {tuple(w["range"]) if isinstance(w, dict) and "range" in w else w for w in roh}


L4 = {"meta": {"key": "l4proto"}}
TH = {"payload": {"protocol": "th", "field": "dport"}}
TCP_DPORT = {"payload": {"protocol": "tcp", "field": "dport"}}
rc, satz, err = zeigen("erlaube root udp/tcp 53,853,8000-8100 192.0.2.53\n"
                       "erlaube root tcp/udp - 192.0.2.54\n"
                       "erlaube root tcp 443 192.0.2.55\n")
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
check("Satz mit udp/tcp laedt", rc2 == 0, str(liste))
if rc2 == 0:
    fr = kette_und_regeln(liste)[1][3:-3]
    check("drei Freigaben, je eine Regel", len(fr) == 3, str(len(fr)))
    if len(fr) == 3:
        mit, ohne, nur_tcp = fr
        check("udp/tcp mit Ports: Protokoll tcp UND udp",
              treffer_von(mit, L4) is not None and menge(treffer_von(mit, L4)) == {"tcp", "udp"}, str(mit)[:300])
        check("… Ports gelten fuer beide (th dport), Bereich bleibt Bereich",
              treffer_von(mit, TH) is not None and menge(treffer_von(mit, TH)) == {53, 853, (8000, 8100)}, str(mit)[:300])
        check("tcp/udp ohne Ports: dasselbe Protokollpaar, KEINE Portbedingung",
              treffer_von(ohne, L4) is not None and menge(treffer_von(ohne, L4)) == {"tcp", "udp"}
              and treffer_von(ohne, TH) is None and hat(ohne, "accept"), str(ohne)[:300])
        check("Gegenkontrolle: tcp allein bleibt tcp dport (ohne udp)",
              treffer_von(nur_tcp, TCP_DPORT) is not None and treffer_von(nur_tcp, L4) in (None, "tcp"), str(nur_tcp)[:300])
for text in ("erlaube root udp/tcp 70000 *\n", "erlaube root udp/icmp - *\n", "erlaube root udp/tcp/icmp - *\n"):
    rc, satz, err = zeigen(text)
    check(f"'{text.strip()}': Fehler, kein Satz", rc != 0 and "table" not in satz, f"rc={rc}")

print("[1c] Blockaden: verworfen, gezaehlt, ohne Protokoll, hinter den Freigaben")


def ist_blockade(regel):
    return hat(regel, "drop") and hat(regel, "counter") and not hat(regel, "accept") and not hat(regel, "log")


# Blockaden stehen in der Datei ZUERST und dazwischen – im Satz muessen sie trotzdem
# hinter allen Freigaben stehen
BLOCK = ("MODUS={modus}\n"
         "blockiere nobody tcp 443,8080 198.51.100.9,*.beispiel.de\n"
         "erlaube root tcp 22 *\n"
         "blockiere alle udp/tcp - 203.0.113.0/24\n"
         "erlaube alle udp 53 192.0.2.53\n")
for modus, policy in (("protokoll", "accept"), ("sperre", "drop")):
    rc, satz, err = zeigen(BLOCK.format(modus=modus))
    rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
    check(f"{modus}: Satz mit Blockaden laedt", rc2 == 0, str(liste)[:300])
    if rc2 != 0:
        continue
    kette, regeln = kette_und_regeln(liste)
    check(f"{modus}: policy {policy} unveraendert", kette.get("policy") == policy, str(kette))
    mitte = regeln[3:-3]
    art = ["frei" if hat(r, "accept") else ("block" if ist_blockade(r) else "?") for r in mitte]
    check(f"{modus}: 2 Freigaben, dann 3 Blockaden (Adresse, Name, Netz) – Reihenfolge der Datei zaehlt nicht",
          art == ["frei", "frei", "block", "block", "block"], art)
    check(f"{modus}: die Log-Regel bleibt die letzte",
          bool(regeln) and any("log" in a for a in regeln[-1].get("expr", [])), str(regeln[-1:])[:200])
    if art == ["frei", "frei", "block", "block", "block"]:
        b1, b2, b3 = mitte[2:]
        check(f"{modus}: Blockade an die uid gebunden, mit Ziel und Ports",
              skuids(b1) == [("==", NOBODY)] and hat_ziel(b1)
              and menge(treffer_von(b1, TCP_DPORT) or 0) == {443, 8080}, str(b1)[:300])
        je_name = dict(__import__("re").findall(r'set (n_\w+) \{.*comment "([^"]+)"', satz))
        ziel_b2 = treffer_von(b2, {"payload": {"protocol": "ip", "field": "daddr"}})
        check(f"{modus}: Name einer Blockade bekommt seine Menge, gleiche Bindung",
              isinstance(ziel_b2, str) and je_name.get(ziel_b2.lstrip("@")) == "*.beispiel.de"
              and skuids(b2) == [("==", NOBODY)], (ziel_b2, je_name))
        check(f"{modus}: 'alle'-Blockade ohne uid, mit Ziel, beide Protokolle",
              skuids(b3) == [] and hat_ziel(b3) and menge(treffer_von(b3, L4) or "") == {"tcp", "udp"}, str(b3)[:300])
rc, satz, err = zeigen("blockiere root tcp 443 198.51.100.9\n")
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
check("nur Blockaden, keine Freigabe: Satz laedt, genau eine Blockade",
      rc2 == 0 and [ist_blockade(r) for r in kette_und_regeln(liste)[1][3:-3]] == [True], str(liste)[:300])
for text in ("blockiere alle tcp 443 *\n", "blockiere * udp - *\n", "blockiere root tcp 70000 198.51.100.9\n",
             "blockiere gibtsnicht_d1 tcp 443 198.51.100.9\n", "blockiere root tcp 443\n", "blockiere root icmp 8 192.0.2.1\n"):
    rc, satz, err = zeigen("erlaube alle udp 53 192.0.2.53\n" + text)
    check(f"'{text.strip()}': Fehler, kein Satz", rc != 0 and "table" not in satz, f"rc={rc}")

print("[2] Sperrmodus und Vorgabe")
rc, satz, err = zeigen(GUT.format(modus="sperre"))
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
if rc2 == 0:
    kette, regeln = kette_und_regeln(liste)
    log = next((a["log"] for a in regeln[-1].get("expr", []) if "log" in a), None) if regeln else None
    check("sperre -> policy drop", kette.get("policy") == "drop", str(kette))
    ung = regeln[2] if len(regeln) > 2 else {}
    check("ct state invalid im Sperrmodus verworfen, gezaehlt, ohne Log",
          ist_ungueltig(ung) and hat(ung, "counter") and hat(ung, "drop") and not hat(ung, "log"), str(ung)[:200])
    nach = regeln[-3] if len(regeln) > 2 else {}
    check("Nachzuegler im Sperrmodus verworfen, gezaehlt, ohne Log",
          ist_nachzuegler(nach) and hat(nach, "counter") and hat(nach, "drop") and not hat(nach, "log"), str(nach)[:200])
    igmp = regeln[-2] if len(regeln) > 1 else {}
    check("IGMP im Sperrmodus verworfen, gezaehlt, ohne Log, ohne Kommentar",
          ist_igmp(igmp) and hat(igmp, "counter") and hat(igmp, "drop") and not hat(igmp, "log")
          and not igmp.get("comment"), str(igmp)[:200])
    check("Praefix im Sperrmodus nft-aus-drop", bool(log) and log.get("prefix") == "nft-aus-drop: ", str(log))
else:
    check("Sperrsatz laedt", False, str(liste))
rc, satz, err = zeigen(GUT.replace("MODUS={modus}\n", ""))
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
check("ohne MODUS gilt protokoll (policy accept)",
      rc2 == 0 and kette_und_regeln(liste)[0].get("policy") == "accept", str(liste)[:200])

print("[3] Ungueltige Konfiguration bricht ab, ohne Satz")
FAELLE = {
    "unbekannter Benutzer": "erlaube gibtsnicht_d1 tcp 443 *\n",
    "Port ausserhalb": "erlaube root tcp 70000 *\n",
    "Port kein Wert": "erlaube root tcp abc *\n",
    "Bereich verkehrt": "erlaube root tcp 9000-8000 *\n",
    "Ziel kaputt": "erlaube root tcp 443 192.0.2.300\n",
    "Ziel IPv6": "erlaube root tcp 443 2001:db8::1\n",
    "Name ohne Punkt": "erlaube root tcp 443 server\n",
    "Name mit fremdem Zeichen": "erlaube root tcp 443 a$b.beispiel.de\n",
    "Name mit Anfuehrungszeichen": 'erlaube root tcp 443 a".beispiel.de\n',
    "Name mit Umlaut": "erlaube root tcp 443 müller.beispiel.de\n",
    "Name mit leerem Teil": "erlaube root tcp 443 a..beispiel.de\n",
    "Name zu lang": "erlaube root tcp 443 " + "a." * 60 + "beispiel.de\n",
    "Namensteil zu lang": "erlaube root tcp 443 " + "a" * 64 + ".beispiel.de\n",
    "Muster ueber eine ganze Endung": "erlaube root tcp 443 *.de\n",
    # Seit P20 faengt "*beispiel.de" auch die Public-Suffix-Pruefung (fester Teil "de") –
    # ".local" steht nicht in der Liste, hier traegt allein die Regel "letzte zwei Teile fest"
    "Muster, das fremde Namen trifft": "erlaube root tcp 443 *firma.local\n",
    "Muster am Ende": "erlaube root tcp 443 api.*\n",
    "Adresse mit *": "erlaube root tcp 443 192.0.2.*\n",
    "Adresse unvollstaendig": "erlaube root tcp 443 192.0.2\n",
    "Komma am Ende": "erlaube root tcp 443 192.0.2.1,\n",
    "leeres Ziel zwischen Kommas": "erlaube root tcp 443 192.0.2.1,,a.beispiel.de\n",
    "Benutzermuster ohne Treffer": "erlaube gibtsnicht_d1* tcp 443 *\n",
    "Benutzermuster mit fremdem Zeichen": "erlaube [a-z]* tcp 443 *\n",
    "* mit *": "erlaube * tcp 443 *\n",
    "Maske zu gross": "erlaube root tcp 443 192.0.2.0/33\n",
    "alle mit *": "erlaube alle tcp 443 *\n",
    "alle mit 0.0.0.0/0 (Befund Q14)": "erlaube alle tcp 443 0.0.0.0/0\n",
    "alle mit zwei /1 (Befund Q14)": "erlaube alle tcp 443 0.0.0.0/1,128.0.0.0/1\n",
    "alle mit /7 hinter einer Adresse (Befund Q14)": "erlaube alle tcp 443 192.0.2.1,10.0.0.0/7\n",
    # Befund Review N2: fuehrende Null am Praefix lief am Textvergleich der Grenze vorbei
    # (nft liest /00 als /0) – abgewiesen fuer "alle" UND fuer ein Konto
    "alle mit /00 (N2)": "erlaube alle tcp 443 0.0.0.0/00\n",
    "alle mit /07 (N2)": "erlaube alle tcp 443 10.0.0.0/07\n",
    "alle mit /7 VOR einer Adresse (N2)": "erlaube alle tcp 443 10.0.0.0/7,192.0.2.1\n",
    "alle mit /07 hinter einer Adresse (N2)": "erlaube alle tcp 443 192.0.2.1,10.0.0.0/07\n",
    "Konto mit /00 (N2)": "erlaube root tcp 443 0.0.0.0/00\n",
    "Konto mit /08 (N2, bash oktal)": "erlaube root tcp 443 10.0.0.0/08\n",
    "Konto mit /008 (N2)": "erlaube root tcp 443 10.0.0.0/008\n",
    "Konto mit /-1 (N2)": "erlaube root tcp 443 10.0.0.0/-1\n",
    "Konto mit '/ 8' (N2)": "erlaube root tcp 443 10.0.0.0/ 8\n",
    "Konto mit leerem Praefix (N2)": "erlaube root tcp 443 10.0.0.0/\n",
    "Oktett mit fuehrender Null (N2, nft liest oktal)": "erlaube root tcp 443 010.0.0.1\n",
    "Oktett 08 (N2, bash oktal)": "erlaube root tcp 443 192.0.2.08\n",
    "falscher MODUS": "MODUS=offen\nerlaube root tcp 443 *\n",
    "icmp mit Port": "erlaube root icmp 8 192.0.2.1\n",
    "Protokoll unbekannt": "erlaube root sctp 443 *\n",
    "Feld zu viel": "erlaube root tcp 443 * extra\n",
    "Feld fehlt": "erlaube root tcp 443\n",
    "falsches Schluesselwort": "verbiete root tcp 443 *\n",
}
for name, text in FAELLE.items():
    rc, satz, err = zeigen("erlaube alle udp 53 192.0.2.53\n" + text)
    check(f"{name}: Fehler, kein Satz", rc != 0 and "table" not in satz, f"rc={rc} satz={satz[:80]!r}")
# Befund Q14: die Grenze liegt bei /8 – ein /8 fuer alle bleibt erlaubt, ein /0 fuer EIN Konto auch
for text in ("erlaube alle tcp 443 10.0.0.0/8\n", "erlaube alle tcp 443 10.0.0.0/16\n", "erlaube root tcp 443 0.0.0.0/0\n",
             "erlaube alle tcp 443 192.0.2.0/32\n", "erlaube root tcp 443 10.0.0.0/7\n", "erlaube alle tcp 443 0.0.0.0\n",
             "erlaube alle tcp 443 192.0.2.10/31\n"):
    rc, satz, err = zeigen(text)
    check(f"Positivkontrolle Q14: {text.strip()!r} angenommen", rc == 0 and "table" in satz, f"rc={rc} {err[-200:]}")
_, _, err = zeigen("erlaube alle tcp 443 0.0.0.0/0\n")
check("Q14: der Grund nennt die Grenze /8", "kuerzer als /8" in err, err)
for z in ("10.0.0.0/08", "08.0.0.1", "0.0.0.0/00"):
    _, _, err = zeigen(f"erlaube root tcp 443 {z}\n")
    check(f"N2: '{z}' ohne bash-Rechenfehler, Grund nennt das Ziel", "value too great" not in err and z in err, err)
for text, sagt in (("server", "unvollstaendig"), ("*.de", "letzten beiden"), ("192.0.2.300", "Ziel ungueltig"), ("192.0.2", "Ziel ungueltig")):
    _, _, err = zeigen(f"erlaube root tcp 443 {text}\n")
    check(f"'{text}': der Grund sagt, was fehlt ({sagt})", sagt in err, err)
# Mythos P20: Muster unter einer oeffentlichen Endung (Public-Suffix-Liste)
PSL = Path(os.environ.get("JARVIS_AUSGANG_PSL", "/usr/share/publicsuffix/public_suffix_list.dat"))
if not PSL.is_file():
    abbruch(f"Public-Suffix-Liste fehlt ({PSL}) – Paket publicsuffix")
for muster in ("*.co.uk", "*.github.io", "*.s3.amazonaws.com", "x*.github.io", "x*y.github.io", "a.*.github.io",
               "*.eu-west-1.compute.amazonaws.com"):
    rc, satz, err = zeigen(f"erlaube root tcp 443 {muster}\n")
    check(f"'{muster}' unter oeffentlicher Endung abgewiesen", rc != 0 and "table" not in satz
          and "kann jeder Namen anlegen" in err, f"rc={rc} {err[-200:]}")
for muster in ("*.beispiel.de", "*.konto.github.io", "*.www.ck", "a*b.konto.github.io"):
    rc, satz, err = zeigen(f"erlaube root tcp 443 {muster}\n")
    check(f"'{muster}' (eigener Name vor der Endung bzw. Ausnahmeregel) angenommen",
          rc == 0 and "table" in satz, f"rc={rc} {err[-200:]}")
with tempfile.TemporaryDirectory() as d:
    konf = Path(d) / "ausgang.conf"
    konf.write_text("erlaube root tcp 443 *.beispiel.de\n")
    env = dict(os.environ, JARVIS_AUSGANG_CONF=str(konf), JARVIS_AUSGANG_PSL=str(Path(d) / "fehlt.dat"))
    p_ = subprocess.run(["bash", str(SKRIPT), "--zeigen"], capture_output=True, text=True, timeout=30, env=env)
    check("ohne Public-Suffix-Liste: Muster mit * abgewiesen (fail-closed)",
          p_.returncode != 0 and "table" not in p_.stdout and "publicsuffix" in p_.stderr, p_.stderr[-200:])
    konf.write_text("erlaube root tcp 443 api.beispiel.de\n")
    p_ = subprocess.run(["bash", str(SKRIPT), "--zeigen"], capture_output=True, text=True, timeout=30, env=env)
    check("ohne Public-Suffix-Liste: fester Name weiter angenommen", p_.returncode == 0, p_.stderr[-200:])
rc, satz, err = zeigen(None)
check("fehlende Datei: Fehler, kein Satz", rc != 0 and "table" not in satz, f"rc={rc}")

print("[3b] DNS-Namen und Benutzermuster")
rc, satz, err = zeigen("MODUS=sperre\n"
                       "erlaube root tcp 443 Api.Beispiel.de.,192.0.2.7,*.beispiel.de\n"
                       "erlaube nobody tcp 443 *.beispiel.de\n"
                       "erlaube * tcp 80 *.beispiel.de\n"
                       "erlaube root icmp - srv.firma.local\n")
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
check("Satz mit Namen laedt", rc2 == 0, str(liste))
if rc2 == 0:
    mengen = {o["set"]["name"]: o["set"] for o in liste if "set" in o}
    je_name = dict(__import__("re").findall(r'set (n_\w+) \{.*comment "([^"]+)"', satz))
    check("je Name EINE Menge, klein geschrieben, ohne Punkt am Ende, mehrfach genannt = einmal",
          sorted(je_name.values()) == ["*.beispiel.de", "api.beispiel.de", "srv.firma.local"] and set(je_name) == set(mengen) and satz.count("    set n_") == 3, je_name)
    check("Mengen sind leer und vergessen nach Frist",
          all(not m.get("elem") and "timeout" in m.get("flags", []) and m["type"] == "ipv4_addr" for m in mengen.values()), mengen)
    nach = {v: k for k, v in je_name.items()}
    regeln = kette_und_regeln(liste)[1][3:-3]

    def menge_von(regel):
        for x in regel.get("expr", []):
            m = x.get("match", {})
            if m.get("left") == {"payload": {"protocol": "ip", "field": "daddr"}} and isinstance(m.get("right"), str):
                return m["right"].lstrip("@")
        return None
    ist = [(skuids(r), je_name.get(menge_von(r), menge_von(r))) for r in regeln]
    soll = [([("==", 0)], "192.0.2.7"), ([("==", 0)], "api.beispiel.de"), ([("==", 0)], "*.beispiel.de"),
            ([("==", NOBODY)], "*.beispiel.de"), ([], "*.beispiel.de"), ([("==", 0)], "srv.firma.local")]
    check("je Name eine Regel mit derselben Benutzerbindung; '*' als Benutzer = alle", ist == soll, ist)
    check("jede dieser Regeln nennt ein Ziel und endet mit accept", all(hat_ziel(r) and hat(r, "accept") for r in regeln))
dns = [o["rule"] for o in liste if "rule" in o and o["rule"].get("chain") == "dns"] if rc2 == 0 else []
kdns = next((o["chain"] for o in liste if "chain" in o and o["chain"].get("name") == "dns"), {}) if rc2 == 0 else {}
check("DNS-Antworten: eigene Kette am Hook input, verwirft nichts", kdns.get("hook") == "input" and kdns.get("policy") == "accept", kdns)
q = [a["queue"] for r in dns for a in r.get("expr", []) if "queue" in a]
check("… an die Warteschlange des Dienstes, mit bypass (ohne Dienst geht DNS weiter)",
      len(q) == 1 and q[0].get("num") == 4711 and "bypass" in str(q[0].get("flags")), q)
check("… nur Antworten auf eigene Anfragen", "ct direction reply" in satz)
fr = [o["rule"] for o in liste if "rule" in o and o["rule"].get("chain") == "dnsfrage"] if rc2 == 0 else []
kfr = next((o["chain"] for o in liste if "chain" in o and o["chain"].get("name") == "dnsfrage"), {}) if rc2 == 0 else {}
qf = [a["queue"] for r in fr for a in r.get("expr", []) if "queue" in a]
check("DNS-Anfragen (Mythos P8): Kette am Hook output, verwirft nichts, mit bypass",
      kfr.get("hook") == "output" and kfr.get("policy") == "accept" and len(qf) == 1
      and qf[0].get("num") == 4711 and "bypass" in str(qf[0].get("flags")), (kfr, qf))

konten = {p.pw_name: p.pw_uid for p in pwd.getpwall()}
rc, satz, err = zeigen("erlaube sys* tcp 443 192.0.2.1\nerlaube roo* tcp 443 192.0.2.1\n")
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
erwartet = sorted({u for n, u in konten.items() if n.startswith("sys")})
if len(erwartet) < 2:
    abbruch("hier gibt es keine zwei Konten sys* – das Muster waere nicht messbar")
if rc2 == 0:
    regeln = kette_und_regeln(liste)[1][3:-3]
    uids = [sorted(w["set"]) if isinstance(w, dict) else [w] for r in regeln for _, w in skuids(r)]
    check("Benutzermuster: genau die passenden Konten", uids == [erwartet, [0]], (uids, erwartet))
else:
    check("Benutzermuster laedt", False, str(liste))

print("[4] Vorlage im Repo erzeugt einen Satz (Konten werden durch lokale ersetzt)")
vorlage = (REPO / "deploy" / "security" / "ausgang.conf.beispiel").read_text()
lokal = "\n".join(
    " ".join(["erlaube", "nobody"] + z.split()[2:]) if z.split()[:1] == ["erlaube"] and z.split()[1] not in ("alle", "root") else z
    for z in vorlage.splitlines())
rc, satz, err = zeigen(lokal)
rc2, liste = laden_json(satz) if rc == 0 else (rc, err)
check("Vorlage laedt", rc2 == 0, str(liste)[:200])
check("Vorlage steht auf protokoll", rc2 == 0 and kette_und_regeln(liste)[0].get("policy") == "accept")

print("[5] Zweimal laden ersetzt, statt anzuhaengen")
rc, satz, err = zeigen(GUT.format(modus="protokoll"))
with tempfile.NamedTemporaryFile("w", suffix=".nft", delete=False) as f:
    f.write(satz)
try:
    p = subprocess.run(["unshare", "-rn", "sh", "-c",
                        'nft -f "$1" && nft -f "$1" && nft -j list table inet "$2"', "sh", f.name, TABELLE],
                       capture_output=True, text=True, timeout=30)
finally:
    os.unlink(f.name)
if p.returncode == 0:
    _, regeln = kette_und_regeln(json.loads(p.stdout)["nftables"])
    check("nach zwei Laeufen 12 Regeln (3 + 6 Freigaben + Nachzuegler + IGMP + Log), nicht 24", len(regeln) == 12, str(len(regeln)))
else:
    check("zweiter Lauf laedt", False, (p.stderr or p.stdout)[:200])

print(f"\n{OK} ok, {FAIL} Befund(e)")
sys.exit(1 if FAIL else 0)
