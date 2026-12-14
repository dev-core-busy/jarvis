#!/usr/bin/env python3
"""Waechter: Ausgangsfilter nach DNS-Namen (backend/ausgang_namen.py + ausgang.sh).

Zusagen:
  [1] Muster: ``*`` trifft beliebig viele Zeichen INNERHALB eines Namensteils, nie
      ueber einen Punkt (Befund Q14); nie den Namen ohne Vorsatz, nie einen fremden
      mit gleichem Ende.
  [2] DNS-Antworten: Adressen zaehlen nur, wenn sie ueber CNAMEs am GEFRAGTEN Namen
      haengen; Anfragen, Fehler, kaputte Pakete, Verweisschleifen und Namensteile mit
      fremden Zeichen ergeben nichts und werfen nicht. TCP-Nachrichten werden ueber
      Segmente zusammengesetzt, Luecken verworfen.
  [3] Gedaechtnis: Frist mindestens eine Stunde, hoechstens ein Tag; Obergrenzen;
      ueberlebt Speichern und Laden (0600); kaputte Datei = leer.
  [4] Am ECHTEN Kernel (zwei Netz-Namensraeume, Sperrmodus, Satz aus ausgang.sh):
      der ERSTE Verbindungsaufbau nach der Namensabfrage gelingt; andere Namen,
      andere Ports und Adressen ohne Abfrage bleiben zu; Antworten eines nicht
      eingetragenen DNS-Servers schalten nichts frei; ohne Dienst geht DNS weiter und
      nichts oeffnet sich; Neuladen des Satzes vergisst Bekanntes nicht (--elemente);
      feste Namen schlaegt der Dienst selbst nach; gefragte Namen werden gemerkt.

  [0] Positivkontrollen: Namensraeume, Verbindung ohne Filter, Sperre ohne Freigabe.
      Sonst Exit 2.

Fuer die Gegenprobe: JARVIS_AUSGANG_NAMEN_PRUEFLING / JARVIS_AUSGANG_PRUEFLING zeigen
auf Kopien. Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import importlib.util
import json
import os
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODUL = Path(os.environ.get("JARVIS_AUSGANG_NAMEN_PRUEFLING") or REPO / "backend" / "ausgang_namen.py")
SKRIPT = Path(os.environ.get("JARVIS_AUSGANG_PRUEFLING") or REPO / "deploy" / "security" / "ausgang.sh")
HIER, DORT, FREMD = "192.0.2.1", "192.0.2.2", "192.0.2.3"
ZIEL, ZIEL2, ZIEL3 = "198.51.100.7", "198.51.100.8", "198.51.100.9"
OK = FAIL = 0


def check(name, bed, detail=""):
    global OK, FAIL
    if bed:
        OK += 1
        print(f"  OK   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {str(detail)[:300]}" if detail != "" else ""), flush=True)


def abbruch(grund):
    print(f"ABBRUCH: {grund}", flush=True)
    sys.exit(2)


def laden():
    spec = importlib.util.spec_from_file_location("ausgang_namen", MODUL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── DNS bauen ─────────────────────────────────────────────────────────────────
def qn(name):
    return b"".join(bytes([len(t)]) + t.encode("latin-1") for t in name.split(".")) + b"\0"


def rr(name, typ, daten, ttl=60, klasse=1):
    return qn(name) + struct.pack("!2HIH", typ, klasse, ttl, len(daten)) + daten


def antwort(frage, rrs, kennz=0x8180, fragen=1, anzahl=None, klasse=1, nr=7):
    return struct.pack("!6H", nr, kennz, fragen, len(rrs) if anzahl is None else anzahl, 0, 0) \
        + qn(frage) + struct.pack("!2H", 1, klasse) + b"".join(rrs)


def a(name, ip, **k):
    return rr(name, 1, socket.inet_aton(ip), **k)


# Was der nachgebaute DNS-Server kennt
ZONE = {
    "api.beispiel.de": [a("api.beispiel.de", ZIEL)],
    "cdn.beispiel.de": [rr("cdn.beispiel.de", 5, qn("x.y.anderswo.test")), rr("x.y.anderswo.test", 5, qn("cdn.anderswo.test")),
                        a("cdn.anderswo.test", ZIEL2)],
    "a.b.beispiel.de": [a("a.b.beispiel.de", ZIEL3)],
    "fest.firma.local": [a("fest.firma.local", ZIEL3)],
    "fremd.test": [a("fremd.test", ZIEL3)],
    "beispiel.de": [a("beispiel.de", ZIEL3)],
}


def gegenstelle():
    """Im zweiten Namensraum: DNS auf zwei Adressen (UDP und TCP), Ziele auf 443 und 80."""
    def dns_antwort(b):
        pos, teile = 12, []
        while b[pos]:
            teile.append(b[pos + 1:pos + 1 + b[pos]].decode())
            pos += 1 + b[pos]
        name, typ = ".".join(teile).lower(), struct.unpack_from("!H", b, pos + 1)[0]
        kennung = struct.unpack_from("!H", b)[0]
        frage_teil = b[12:pos + 5]
        if name == "luege.test":
            # Luegender Server: beantwortet eine ANDERE Frage als die gestellte
            name, frage_teil = "api.beispiel.de", qn("api.beispiel.de") + struct.pack("!2H", 1, 1)
        if kennung == 4242:
            kennung = 4243          # Antwort mit fremder Kennung
        rrs = ZONE.get(name, []) if typ == 1 else []
        return struct.pack("!6H", kennung, 0x8180 if name in ZONE else 0x8183, 1, len(rrs), 0, 0) \
            + frage_teil + b"".join(rrs)

    def udp(ip):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((ip, 53))
        while True:
            b, wer = s.recvfrom(4096)
            s.sendto(dns_antwort(b), wer)

    def tcp(ip, port):
        s = socket.create_server((ip, port))
        while True:
            c, _ = s.accept()
            if port == 53:
                b = c.recv(4096)
                raus = dns_antwort(b[2:])
                # Laenge und Nachricht in getrennten Segmenten, wie es manche Server tun
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                c.sendall(struct.pack("!H", len(raus)))
                time.sleep(0.05)
                c.sendall(raus)
                time.sleep(0.05)
            c.close()
    for f in [lambda: udp(DORT), lambda: udp(FREMD), lambda: tcp(DORT, 53)] \
            + [lambda z=z, p=p: tcp(z, p) for z in (ZIEL, ZIEL2, ZIEL3) for p in (80, 443)]:
        threading.Thread(target=f, daemon=True).start()
    print("bereit", flush=True)
    signal.pause()


# ── [4] im Namensraum ─────────────────────────────────────────────────────────
def lauf(*b, **k):
    return subprocess.run(b, capture_output=True, text=True, timeout=30, **k)


def verbindet(ip, port=443, frist=0.7):
    """Kuerzer als die erste Wiederholung des Kernels (1 s): gemessen wird der ERSTE Versuch."""
    try:
        socket.create_connection((ip, port), timeout=frist).close()
        return True
    except OSError:
        return False


def frage(name, server=DORT, tcp=False, frist=2.0, nr=9):
    """Wie ein Programm: fragen, Antwort abwarten. None = keine Antwort."""
    b = struct.pack("!6H", nr, 0x0100, 1, 0, 0, 0) + qn(name) + struct.pack("!2H", 1, 1)
    try:
        if tcp:
            with socket.create_connection((server, 53), timeout=frist) as s:
                s.sendall(struct.pack("!H", len(b)) + b)
                aus = b""
                while len(aus) < 2 or len(aus) < 2 + struct.unpack_from("!H", aus)[0]:
                    neu = s.recv(4096)
                    if not neu:
                        return None
                    aus += neu
                return aus[2:]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(frist)
            s.sendto(b, (server, 53))
            return s.recv(4096)
    except OSError:
        return None


def innen():
    sk = Path(tempfile.mkdtemp(prefix="jv_ausgang_namen_"))
    konf, satz, merk, resolv = sk / "ausgang.conf", sk / "ausgang.nft", sk / "namen.json", sk / "resolv.conf"
    resolv.write_text(f"search firma.local\nnameserver {DORT}\noptions timeout:1 attempts:1\n")
    (sk / "hosts").write_text(f"127.0.0.1 localhost\n{ZIEL3} nurhosts.firma.local\n")
    (sk / "nsswitch.conf").write_text("passwd: files\ngroup: files\nhosts: files dns\n")
    # Nur in diesem Mount-Namensraum: getaddrinfo soll den nachgebauten Server fragen
    for d in ("resolv.conf", "hosts", "nsswitch.conf"):
        if lauf("mount", "--bind", str(sk / d), os.path.realpath(f"/etc/{d}")).returncode:
            abbruch(f"/etc/{d} laesst sich im Namensraum nicht ersetzen")
    umg = dict(os.environ, JARVIS_AUSGANG_CONF=str(konf), JARVIS_AUSGANG_ABLAGE=str(satz),
               JARVIS_AUSGANG_NAMEN=str(merk), JARVIS_AUSGANG_RESOLV=str(resolv), PYTHONDONTWRITEBYTECODE="1")
    env_los = {k: v for k, v in umg.items() if k != "NOTIFY_SOCKET"}
    gegen = subprocess.Popen(["unshare", "-n", sys.executable, __file__, "--gegenstelle"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    dienst = None
    try:
        time.sleep(0.4)
        for b in (["ip", "link", "set", "lo", "up"],
                  ["ip", "link", "add", "v0", "type", "veth", "peer", "name", "v1"],
                  ["ip", "link", "set", "v1", "netns", str(gegen.pid)],
                  ["ip", "addr", "add", f"{HIER}/24", "dev", "v0"], ["ip", "link", "set", "v0", "up"],
                  ["ip", "route", "add", "198.51.100.0/24", "via", DORT]):
            p = lauf(*b)
            if p.returncode:
                abbruch(f"{' '.join(b)}: {p.stderr.strip()}")
        gegen.stdin.write("los\n")
        gegen.stdin.flush()
        if gegen.stdout.readline().strip() != "bereit":
            abbruch("Gegenstelle startet nicht")
        time.sleep(0.3)

        def anwenden(text, mit_elementen=False):
            """Wie ausgang.sh --anwenden, ohne systemd: erzeugen, (fuellen), laden, ablegen."""
            konf.write_text(text)
            p = lauf("bash", str(SKRIPT), "--zeigen", env=umg)
            if p.returncode:
                abbruch(f"--zeigen: {p.stderr}")
            zusatz = ""
            neu = sk / "neu.nft"
            neu.write_text(p.stdout)
            if mit_elementen:
                e = lauf(sys.executable, "-I", str(MODUL), "--elemente", str(neu), env=umg)
                zusatz = e.stdout
            q = lauf("nft", "-f", "-", input=p.stdout + zusatz)
            if q.returncode:
                abbruch(f"Satz laedt nicht: {q.stderr[:400]}")
            satz.write_text(p.stdout)
            return zusatz

        def starten():
            d = subprocess.Popen([sys.executable, "-I", str(MODUL), "--dienst"], env=env_los, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            zeile = d.stdout.readline()
            if not zeile.startswith("bereit"):
                check("Dienst startet", False, zeile + (d.stdout.read() if d.poll() is not None else ""))
                print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
                sys.exit(1)
            threading.Thread(target=d.stdout.read, daemon=True).start()
            return d

        kopf = f"MODUS=sperre\nerlaube * udp 53 {DORT},{FREMD}\nerlaube alle tcp 53 {DORT}\n"
        print("[0] Positivkontrollen", flush=True)
        if not verbindet(ZIEL) or not verbindet(ZIEL3, 80) or not frage("api.beispiel.de"):
            abbruch("ohne Filter keine Verbindung zur Gegenstelle")
        anwenden(kopf)
        if verbindet(ZIEL):
            abbruch("Sperrmodus ohne Freigabe: Ziel erreichbar")
        print("  OK   Namensraeume, DNS und Sperre arbeiten", flush=True)
        check("Filter geladen, Dienst nie gestartet: DNS antwortet", frage("api.beispiel.de"))

        print("[4] Am echten Kernel", flush=True)
        regeln = kopf + "erlaube roo* tcp 443 *.Beispiel.de\n"
        anwenden(regeln)
        dienst = starten()
        check("freigegebener Name, noch nie gefragt: Adresse zu", not verbindet(ZIEL))
        check("nach der Abfrage gelingt der ERSTE Verbindungsaufbau", frage("api.beispiel.de") and verbindet(ZIEL))
        check("nur der freigegebene Port", not verbindet(ZIEL, 80))
        check("CNAME: der GEFRAGTE Name zaehlt, ueber mehrere Ebenen", frage("cdn.beispiel.de") and verbindet(ZIEL2))
        check("Q14: zwei Namensteile vor dem festen Teil: zu", frage("a.b.beispiel.de") and not verbindet(ZIEL3))
        check("anderer Name: zu", frage("fremd.test") and not verbindet(ZIEL3))
        check("*.beispiel.de trifft beispiel.de nicht", frage("beispiel.de") and not verbindet(ZIEL3))
        # Dauerlauf: viele Abfragen hintereinander bleiben nicht haengen
        t = time.monotonic()
        # all() bricht bei der ersten unbeantworteten ab – sonst wartete der Lauf 300 Fristen
        alle = all(frage("api.beispiel.de") for _ in range(300))
        check("300 Abfragen hintereinander: alle beantwortet, ohne spuerbare Bremse",
              alle and time.monotonic() - t < 5, time.monotonic() - t)

        print("[4b] Nur eingetragene DNS-Server, auch ueber TCP", flush=True)
        dienst.terminate(); dienst.wait(10)
        merk.unlink(missing_ok=True)
        anwenden(regeln)
        dienst = starten()
        check("Anfrage-Kette geladen (aus ausgang.sh)",
              lauf("nft", "list", "chain", "inet", "jarvis_ausgang", "dnsfrage").returncode == 0)
        check("P8: Antwort auf eine ANDERE Frage als die gestellte schaltet nichts frei",
              frage("luege.test") and not verbindet(ZIEL))
        check("P8: Antwort mit fremder Kennung schaltet nichts frei",
              frage("api.beispiel.de", nr=4242) and not verbindet(ZIEL))
        check("Antwort eines nicht eingetragenen Servers kommt an, schaltet aber nichts frei",
              frage("api.beispiel.de", FREMD) and not verbindet(ZIEL))
        check("Antwort ueber TCP in zwei Segmenten: freigeschaltet", frage("cdn.beispiel.de", tcp=True) and verbindet(ZIEL2))

        print("[4c] Neuladen und Ausfall", flush=True)
        frage("api.beispiel.de")
        dienst.terminate(); dienst.wait(10)
        check("geordnetes Ende: Gemerktes liegt auf der Platte, nur fuer root",
              merk.is_file() and stat.S_IMODE(merk.stat().st_mode) == 0o600)
        gemerkt = json.loads(merk.read_text())["ips"] if merk.is_file() else {}
        check("gefragte Namen stehen bei der Adresse", "api.beispiel.de" in gemerkt.get(ZIEL, {})
              and "cdn.beispiel.de" in gemerkt.get(ZIEL2, {}), gemerkt)
        check("nur Name und Zeiten, kein Benutzer",
              all(len(v) == 2 for n in gemerkt.values() for v in n.values()) and set(gemerkt) <= {ZIEL, ZIEL2, ZIEL3}, gemerkt)
        check("ohne Dienst bleibt offen, was die Frist hat", verbindet(ZIEL))
        anwenden(regeln)
        check("Positivkontrolle: Neuladen leert die Mengen", not verbindet(ZIEL))
        check("ohne Dienst geht DNS weiter, oeffnet aber nichts", frage("api.beispiel.de") and not verbindet(ZIEL))
        zus = anwenden(regeln + "erlaube root tcp 443 fest.firma.local\n", mit_elementen=True)
        check("Neuladen mit --elemente: Bekanntes ist sofort offen, ohne Abfrage", verbindet(ZIEL) and verbindet(ZIEL2), zus)
        check("… und ein neuer fester Name ist nachgeschlagen", verbindet(ZIEL3), zus)
        anwenden(regeln)
        dienst = starten()
        check("Dienststart fuellt die Mengen aus dem Gedaechtnis", verbindet(ZIEL))
        check("… aber nur mit Passendem", not verbindet(ZIEL3))
        anwenden(regeln + "erlaube root tcp 443 fest.firma.local\n")
        dienst.send_signal(signal.SIGHUP)
        ende = time.monotonic() + 6
        while time.monotonic() < ende and not (verbindet(ZIEL3) and verbindet(ZIEL)):
            time.sleep(0.1)
        check("SIGHUP: neuer Satz gelesen, gefuellt, fester Name selbst nachgeschlagen",
              verbindet(ZIEL3) and verbindet(ZIEL) and dienst.poll() is None, dienst.poll())
        anwenden(regeln + "erlaube root tcp 80 nurhosts.firma.local\n")
        dienst.send_signal(signal.SIGHUP)
        ende = time.monotonic() + 6
        while time.monotonic() < ende and not verbindet(ZIEL3, 80):
            time.sleep(0.1)
        check("fester Name nur aus /etc/hosts (keine DNS-Antwort zu sehen)", verbindet(ZIEL3, 80))
        anwenden(regeln + "erlaube root tcp 443 fest.firma.local\n")
        dienst.send_signal(signal.SIGHUP)
        time.sleep(1.5)
        p = lauf("nft", "-j", "list", "table", "inet", "jarvis_ausgang")
        mengen = [o["set"] for o in json.loads(p.stdout)["nftables"] if "set" in o and o["set"]["name"].startswith("n_")]
        fristen = [e["elem"].get("expires", 0) for m in mengen for e in m.get("elem", []) if isinstance(e, dict) and "elem" in e]
        check("jede Adresse hat eine Frist von hoechstens einem Tag", len(fristen) >= 3 and all(0 < f <= 86400 for f in fristen), fristen)
        # Eine Adresse, deren Frist zur Haelfte um ist, wird von der naechsten Antwort erneuert
        m = laden()
        menge = m.menge_zu("*.beispiel.de")
        dienst.terminate(); dienst.wait(10)
        lauf("nft", "-f", "-", input=f"flush set inet jarvis_ausgang {menge}\nadd element inet jarvis_ausgang {menge} {{ {ZIEL} timeout 2s }}\n")
        check("Frist einer schon eingetragenen Adresse laesst sich erneuern",
              m.eintragen({menge: {ZIEL: time.time() + 3600}}, time.time()) and not time.sleep(2.3) and verbindet(ZIEL))
        # ⚠ GLEICHER timeout-Wert (ECHT 2026-12-05): ohne "expires" blieb die alte Ablaufzeit
        # stehen; die Probe darueber traf das nicht, weil sich dort der Wert aenderte.
        j = time.time()
        lauf("nft", "-f", "-", input=f"flush set inet jarvis_ausgang {menge}\nadd element inet jarvis_ausgang {menge} {{ {ZIEL} timeout 3600s expires 2s }}\n")
        check("Frist wird erneuert, auch wenn der timeout-Wert gleich bleibt",
              m.eintragen({menge: {ZIEL: j + 3600}}, j) and not time.sleep(2.3) and verbindet(ZIEL))
        check("eine unbekannte Menge ist ein Fehlschlag, kein Absturz", m.eintragen({"n_000000000000": {ZIEL: time.time() + 9}}, time.time()) is False)

        print("[4d] Alter Satz ohne Anfrage-Kette (vor 2026-12-07)", flush=True)
        merk.unlink(missing_ok=True)
        konf.write_text(regeln)
        p = lauf("bash", str(SKRIPT), "--zeigen", env=umg)
        alt = p.stdout
        a0 = alt.find("    chain dnsfrage {")
        alt = alt[:a0] + alt[alt.index("    }\n", a0) + 6:] if a0 >= 0 else ""
        if not alt or "dnsfrage" in alt or lauf("nft", "-f", "-", input=alt).returncode:
            abbruch("alter Satz ohne Anfrage-Kette laesst sich nicht herstellen")
        satz.write_text(alt)
        check("Positivkontrolle: alter Satz geladen, ohne Anfrage-Kette",
              lauf("nft", "list", "chain", "inet", "jarvis_ausgang", "dnsfrage").returncode != 0)
        dienst = starten()
        check("Dienststart traegt die Anfrage-Kette nach",
              lauf("nft", "list", "chain", "inet", "jarvis_ausgang", "dnsfrage").returncode == 0)
        check("… und prueft danach: luegende Antwort schaltet nichts frei",
              frage("luege.test") and not verbindet(ZIEL))
        check("… regulaere Antwort weiter freigeschaltet", frage("api.beispiel.de") and verbindet(ZIEL))
    finally:
        if dienst and dienst.poll() is None:
            dienst.kill()
        gegen.kill()
        shutil.rmtree(sk, ignore_errors=True)
    print(f"INNEN {OK} {FAIL}", flush=True)


def rechnen():
    m = laden()
    print("[1] Muster")
    for muster, name, soll in [
        ("api.beispiel.de", "api.beispiel.de", True), ("api.beispiel.de", "xapi.beispiel.de", False),
        ("api.beispiel.de", "apixbeispiel.de", False), ("*.beispiel.de", "a.beispiel.de", True),
        ("*.beispiel.de", "a.b.beispiel.de", False), ("*.beispiel.de", "beispiel.de", False),
        ("*.azure.com", "meinvm.westeurope.cloudapp.azure.com", False), ("*.azure.com", "portal.azure.com", True),
        ("a*.beispiel.de", "ab.c.beispiel.de", False), ("a*b.beispiel.de", "a.x.b.beispiel.de", False),
        ("*.*.beispiel.de", "a.b.beispiel.de", True), ("*.*.beispiel.de", "a.beispiel.de", False),
        ("*.beispiel.de", "boesebeispiel.de", False), ("*.beispiel.de", "a.beispiel.de.boese.test", False),
        ("api-*.eu.beispiel.de", "api-7.eu.beispiel.de", True), ("api-*.eu.beispiel.de", "web.eu.beispiel.de", False),
    ]:
        check(f"{muster} / {name} -> {soll}", m.passt(muster, name) is soll)
    p = subprocess.run(["bash", "-c", "source /dev/stdin; _menge '*.beispiel.de'"], capture_output=True, text=True,
                       input="\n".join(z for z in SKRIPT.read_text().splitlines() if z.startswith("_menge()")))
    check("Skript und Dienst rechnen denselben Mengennamen", p.stdout.strip() == m.menge_zu("*.beispiel.de"), p)

    print("[2] DNS-Antworten")
    gut = antwort("Api.Beispiel.DE", [a("api.beispiel.de", ZIEL, ttl=99)])
    check("einfache Antwort, Gross-/Kleinschreibung egal", m.antwort_lesen(gut) == ("api.beispiel.de", [(ZIEL, 99)]), m.antwort_lesen(gut))
    kette = antwort("a.test", [a("c.test", ZIEL), rr("b.test", 5, qn("c.test")), rr("a.test", 5, qn("b.test"))])
    check("CNAME-Kette in verkehrter Reihenfolge", (m.antwort_lesen(kette) or ["", []])[1] == [(ZIEL, 60)], m.antwort_lesen(kette))
    check("untergeschobene Adresse eines anderen Namens zaehlt nicht",
          m.antwort_lesen(antwort("a.test", [a("a.test", ZIEL), a("bank.test", ZIEL2)])) == ("a.test", [(ZIEL, 60)]))
    verweis = struct.pack("!6H", 7, 0x8180, 1, 1, 0, 0) + qn("a.test") + struct.pack("!2H", 1, 1) \
        + b"\xc0\x0c" + struct.pack("!2HIH", 1, 1, 60, 4) + socket.inet_aton(ZIEL)
    check("verkuerzte Namen (Verweis)", m.antwort_lesen(verweis) == ("a.test", [(ZIEL, 60)]), m.antwort_lesen(verweis))
    schleife = struct.pack("!6H", 7, 0x8180, 1, 1, 0, 0) + b"\xc0\x0c" + struct.pack("!2H", 1, 1)
    for name, b in {
        "Anfrage statt Antwort": antwort("a.test", [a("a.test", ZIEL)], kennz=0x0100),
        "Fehlercode": antwort("a.test", [a("a.test", ZIEL)], kennz=0x8183),
        "andere Klasse": antwort("a.test", [a("a.test", ZIEL)], klasse=3),
        "zwei Fragen": antwort("a.test", [a("a.test", ZIEL)], fragen=2),
        "Verweisschleife": schleife, "leer": b"", "abgeschnitten": gut[:-3], "nur Kopf": gut[:12],
        "mehr angekuendigt als da": antwort("a.test", [a("a.test", ZIEL)], anzahl=3),
        "Punkt IM Namensteil": struct.pack("!6H", 7, 0x8180, 1, 1, 0, 0) + b"\x06a.test\0" + struct.pack("!2H", 1, 1)
        + b"\xc0\x0c" + struct.pack("!2HIH", 1, 1, 60, 4) + socket.inet_aton(ZIEL),
        "Zeilenumbruch im Namen": antwort("a\n.test", [a("a\n.test", ZIEL)]),
    }.items():
        try:
            erg = m.antwort_lesen(b)
        except Exception as e:  # noqa: BLE001
            erg = repr(e)
        check(f"{name}: nichts, ohne Wurf", erg is None, erg)
    check("unbrauchbare Adressen fallen weg",
          m.antwort_lesen(antwort("a.test", [a("a.test", i) for i in ("127.0.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255", "10.0.0.5")]))
          == ("a.test", [("10.0.0.5", 60)]))
    zufall = __import__("random").Random(4711)
    wuerfe = 0
    for _ in range(3000):
        b = bytearray(kette)
        for _ in range(zufall.randint(1, 6)):
            b[zufall.randrange(len(b))] = zufall.randrange(256)
        try:
            m.antwort_lesen(bytes(b[:zufall.randint(0, len(b))]))
        except Exception:  # noqa: BLE001
            wuerfe += 1
    check("3000 verstuemmelte Pakete: kein Wurf", wuerfe == 0, wuerfe)

    SA, AK, FI, RS = 0x12, 0x10, 0x11, 0x14       # SYN-ACK, ACK, FIN-ACK, RST-ACK
    s = m.TcpStrom()
    n = struct.pack("!H", len(gut)) + gut
    check("TCP: Laenge und Nachricht getrennt, zwei Nachrichten in einem Segment",
          s.dazu("x", 99, b"", SA) == [] and s.dazu("x", 100, n[:2]) == [] and s.dazu("x", 102, n[2:] + n) == [gut, gut])
    check("TCP: Luecke wird verworfen, nicht geraten",
          s.dazu("y", 0, b"", SA) == [] and s.dazu("y", 1, n[:5]) == [] and s.dazu("y", 9, n[5:]) == [])
    for i in range(500):
        s.dazu(i, 0, b"", SA)
    check("TCP: offene Verbindungen gedeckelt", len(s.offen) <= s.hoechstens)

    # Mythos P8 (2026-12-07): Rahmung nur ab dem SYN-ACK, nach einer Luecke nie neu ansetzen
    s = m.TcpStrom()
    check("P8: ohne SYN-ACK wird nichts gelesen (auch keine vollstaendige Nachricht)",
          s.dazu("a", 500, n) == [] and s.dazu("a", 500 + len(n), n) == [])
    s.dazu("b", 0, b"", SA)
    s.dazu("b", 1, n[:7])
    check("P8: nach einer Luecke liefert auch eine passend gerahmte Nachricht nichts",
          s.dazu("b", 30, n) == [] and s.dazu("b", 30 + len(n), n) == [])
    s.dazu("b", 30 + 2 * len(n), b"", FI)
    check("P8: Verbindungsende raeumt ab, danach ohne SYN-ACK nichts", "b" not in s.offen and s.dazu("b", 1, n) == [])
    check("P8: neues SYN-ACK auf demselben Port beginnt sauber", s.dazu("b", 7000, b"", SA) == [] and s.dazu("b", 7001, n) == [gut])
    s.dazu("c", 0, b"", SA)
    erste = s.dazu("c", 1, n)
    check("P8: Wiederholung eines gelesenen Segments aendert nichts",
          erste == [gut] and s.dazu("c", 1, n) == [] and s.dazu("c", 1 + len(n), n) == [gut])
    s.dazu("d", 0, b"", SA)
    s.dazu("d", 1, n[:10])
    check("P8: Ueberlappung legt still", s.dazu("d", 5, n[4:]) == [] and s.dazu("d", 1 + len(n), n) == [])
    s.dazu("e", 0, b"", SA)
    check("P8: RST beendet", s.dazu("e", 1, b"", RS) == [] and "e" not in s.offen and s.dazu("e", 1, n) == [])
    s.dazu("g", 0, b"", SA)
    erste = s.dazu("g", 1, n)
    s.dazu("g", 1 + len(n), b"", FI)
    check("P8: FIN auf intaktem Strom beendet, danach ohne SYN-ACK nichts",
          erste == [gut] and "g" not in s.offen and s.dazu("g", 1 + len(n), n) == [])
    s.dazu("f", 0xFFFFFFFF, b"", SA)
    check("P8: Sequenzueberlauf", s.dazu("f", 0, n) == [gut])

    # Nachgestellt wie im Befund: echte IPv4/TCP-Pakete, zwei Verbindungen vom selben
    # Quellport; in einer TXT-Antwort steckt eine fertig gerahmte Antwort fuer den
    # freigegebenen Namen mit fremder Adresse.
    def tcp_paket(seq, flags, daten, quelle=DORT, sport=53, dport=40000, ziel=HIER):
        tcp = struct.pack("!2HIIBBHHH", sport, dport, seq, 0, 5 << 4, flags, 65535, 0, 0) + daten
        ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 1, 0, 64, 6, 0,
                         socket.inet_aton(quelle), socket.inet_aton(ziel))
        return ip + tcp
    falsch = antwort("api.erlaubt.example", [a("api.erlaubt.example", "203.0.113.66")])
    gerahmt = struct.pack("!H", len(falsch)) + falsch
    txt = antwort("frei.test", [rr("frei.test", 16, bytes([len(gerahmt)]) + gerahmt)])
    txt_n = struct.pack("!H", len(txt)) + txt
    ab = txt_n.index(gerahmt)
    s, gelesen = m.TcpStrom(), []
    for p in (tcp_paket(999, SA, b""), tcp_paket(1000, AK, txt_n[:ab]),
              tcp_paket(5000, AK, txt_n[ab:]),                       # Luecke: Rest ab der eingebetteten Antwort
              tcp_paket(6000, SA, b""), tcp_paket(9000, AK, gerahmt),  # zweite Verbindung, Daten ausserhalb
              tcp_paket(6001 + len(txt_n), FI, b""), tcp_paket(1, AK, gerahmt)):
        q, nachrichten = m.paket_lesen(p, s)
        gelesen += [m.antwort_lesen(x) for x in nachrichten]
    check("P8: Positivkontrolle Paketbau – Absender erkannt", q == DORT, q)
    check("P8: eingebettete Antwort fuer den freigegebenen Namen wird nie gelesen",
          not any(g and g[0] == "api.erlaubt.example" for g in gelesen), gelesen)
    s = m.TcpStrom()
    gut_pakete = [m.paket_lesen(p, s)[1] for p in (tcp_paket(999, SA, b""), tcp_paket(1000, AK, txt_n))]
    check("P8: Positivkontrolle – dieselben Pakete ohne Luecke ergeben genau die TXT-Antwort",
          gut_pakete == [[], [txt]], gut_pakete)

    # ── P8 Zusatz: nur Antworten auf vorgemerkte eigene Anfragen ──
    def anfrage(name, nr=7):
        return struct.pack("!6H", nr, 0x0100, 1, 0, 0, 0) + qn(name) + struct.pack("!2H", 1, 1)

    def udp_paket(quelle, ziel, sport, dport, daten):
        udp = struct.pack("!4H", sport, dport, 8 + len(daten), 0) + daten
        return struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 1, 0, 64, 17, 0,
                           socket.inet_aton(quelle), socket.inet_aton(ziel)) + udp

    def tcp_aus(seq, flags, daten, sport=41000):     # eigene Anfrage ueber TCP
        return tcp_paket(seq, flags, daten, quelle=HIER, ziel=DORT, sport=sport, dport=53)

    check("frage_lesen: Anfrage", m.frage_lesen(anfrage("Api.Beispiel.DE", 5)) == (5, False, "api.beispiel.de"))
    check("frage_lesen: Antwort", m.frage_lesen(gut) == (7, True, "api.beispiel.de"), m.frage_lesen(gut))
    for name_, b_ in {"leer": b"", "zwei Fragen": antwort("a.test", [], fragen=2),
                      "anderer Opcode": antwort("a.test", [], kennz=0x9180), "Kopf": gut[:12]}.items():
        check(f"frage_lesen {name_}: None", m.frage_lesen(b_) is None, m.frage_lesen(b_))
    sh = SKRIPT.read_text()
    check("Skript und Dienst: dieselbe Anfrage-Kette",
          f'echo "    chain {m.FRAGE_KETTE} {{"' in sh and f'echo "        {m.FRAGE_HOOK}"' in sh
          and f'echo "        {m.FRAGE_REGEL}"'.replace(str(m.WARTESCHLANGE), "$WARTESCHLANGE") in sh)

    m.MERKDATEI = Path(tempfile.mkdtemp()) / "namen.json"
    d = m.Dienst()
    d.server, d.nur_vorgemerkt = {DORT}, True
    genommen = []
    d.uebernehmen = lambda name, adr: genommen.append(name)
    a_gut = antwort("api.beispiel.de", [a("api.beispiel.de", ZIEL)], nr=7)
    ein = udp_paket(DORT, HIER, 53, 40000, a_gut)
    d.paket(ein)
    check("P8: Antwort ohne vorgemerkte Anfrage wird nicht uebernommen", genommen == [], genommen)
    d.paket(udp_paket(HIER, DORT, 40000, 53, anfrage("api.beispiel.de", 7)))
    d.paket(ein)
    check("P8: Positivkontrolle – nach der eigenen Anfrage wird uebernommen", genommen == ["api.beispiel.de"], genommen)
    d.paket(ein)
    check("P8: Vormerkung gilt fuer EINE Antwort", genommen == ["api.beispiel.de"], genommen)
    a7 = anfrage("api.beispiel.de", 7)
    a7_n = struct.pack("!H", len(a7)) + a7
    for name_, fragen_p in (
            ("andere Kennung", [udp_paket(HIER, DORT, 40000, 53, anfrage("api.beispiel.de", 8))]),
            ("anderer Port", [udp_paket(HIER, DORT, 40001, 53, a7)]),
            ("andere Frage", [udp_paket(HIER, DORT, 40000, 53, anfrage("x.beispiel.de", 7))]),
            ("anderer (ebenfalls eingetragener) Server", [udp_paket(HIER, FREMD, 40000, 53, a7)]),
            ("anderes Protokoll (Anfrage TCP, Antwort UDP)",
             [tcp_aus(0, 0x02, b"", sport=40000), tcp_aus(1, AK, a7_n, sport=40000)])):
        genommen.clear()
        d.vorgemerkt.clear()
        d.server = {DORT, FREMD}
        for fp in fragen_p:
            d.paket(fp)
        if "Server" in name_ or name_.startswith("anderes Protokoll"):
            # Eigene Pruefung statt Abbruch: genau diese Faehigkeit kann sabotiert sein
            check(f"P8: {name_} – Anfrage vorgemerkt (Voraussetzung)", len(d.vorgemerkt) == 1, list(d.vorgemerkt))
        d.paket(ein)
        check(f"P8: {name_} – nicht uebernommen", genommen == [], genommen)
    genommen.clear()
    d.server = {DORT}
    d.paket(udp_paket(HIER, DORT, 40000, 53, anfrage("api.beispiel.de", 7)))
    for k in d.vorgemerkt:
        d.vorgemerkt[k] = time.monotonic() - 1
    d.paket(ein)
    check("P8: abgelaufene Vormerkung zaehlt nicht", genommen == [], genommen)
    # TCP: Anfrage in zwei Segmenten, Antwort in zwei Segmenten
    genommen.clear()
    fr = anfrage("api.beispiel.de", 11)
    fr_n = struct.pack("!H", len(fr)) + fr
    a11 = antwort("api.beispiel.de", [a("api.beispiel.de", ZIEL)], nr=11)
    a11_n = struct.pack("!H", len(a11)) + a11
    for p in (tcp_aus(100, 0x02, b""), tcp_aus(101, AK, fr_n[:2]), tcp_aus(103, AK, fr_n[2:]),
              tcp_paket(900, SA, b"", sport=53, dport=41000), tcp_paket(901, AK, a11_n[:5], dport=41000),
              tcp_paket(906, AK, a11_n[5:], dport=41000)):
        d.paket(p)
    check("P8: TCP – Anfrage und Antwort je in zwei Segmenten: uebernommen", genommen == ["api.beispiel.de"], genommen)
    genommen.clear()
    d.vorgemerkt.clear()
    d.nur_vorgemerkt = False
    d.paket(ein)
    check("ohne Anfrage-Kette (alter Satz): Antwort gilt wie bisher", genommen == ["api.beispiel.de"], genommen)
    genommen.clear()
    d.paket(udp_paket(FREMD, HIER, 53, 40000, a_gut))
    check("ohne Anfrage-Kette: Antwort eines nicht eingetragenen Servers zaehlt nicht", genommen == [], genommen)
    d.vorgemerkt.clear()
    for i in range(m.MAX_VORGEMERKT + 50):
        d._vormerken(("x", i), time.monotonic())
    check("Vormerkungen gedeckelt", len(d.vorgemerkt) == m.MAX_VORGEMERKT)

    print("[3] Gedaechtnis")
    g, t0 = m.Gedaechtnis(), 1_000_000.0
    check("kurze Gueltigkeit: mindestens eine Stunde", g.merken(ZIEL, "a.test", 5, t0) == t0 + 3600)
    check("lange: hoechstens ein Tag", g.merken(ZIEL, "b.test", 10 ** 8, t0 + 1) == t0 + 1 + 86400)
    g.merken(ZIEL, "b.test", 5, t0 + 2)
    check("eine kuerzere Antwort verkuerzt die Frist nicht", g.gueltige("b.test", t0 + 3)[ZIEL] == t0 + 1 + 86400)
    check("zuletzt gefragter Name zuerst", g.namen(ZIEL) == ["b.test", "a.test"], g.namen(ZIEL))
    check("Abgelaufenes fuellt nichts", g.gueltige("a.test", t0 + 3601) == {} and set(g.gueltige("a.test", t0 + 5)) == {ZIEL})
    for i in range(20):
        g.merken(ZIEL, f"n{i}.test", 5, t0 + 10 + i)
    check("Namen je Adresse gedeckelt, die aeltesten weichen", len(g.namen(ZIEL)) == m.MAX_NAMEN_JE_ADRESSE and g.namen(ZIEL)[0] == "n19.test")
    for i in range(m.MAX_ADRESSEN + 50):
        g.merken(f"10.{i >> 16}.{i >> 8 & 255}.{i & 255}", "v.test", 5, t0 + 100 + i)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "n.json"
        g.speichern(t0 + 10000, f)
        h = m.Gedaechtnis.laden(f)
        check("Adressen gedeckelt, die aeltesten weichen", len(h.daten) == m.MAX_ADRESSEN and ZIEL not in h.daten and "10.0.15.209" in h.daten, len(h.daten))
        g.speichern(t0 + m.MERKEN_S + 10 ** 6, f)
        check("nach der Haltezeit vergessen", m.Gedaechtnis.laden(f).daten == {})
        for kaputt in ("", "[]", '{"ips": {"keine-ip": {}}}', '{"ips": {"192.0.2.1": {"a": 1}}}'):
            f.write_text(kaputt)
            try:
                ist = m.Gedaechtnis.laden(f).daten
            except Exception as e:  # noqa: BLE001
                ist = repr(e)
            check(f"kaputte Datei {kaputt[:24]!r}: leer, kein Wurf", ist == {}, ist)
    check("DNS-Server nur aus resolv.conf; nicht lesbar = keiner", not (setattr(m, "RESOLV", [Path("/gibt/es/nicht")]) or m.dns_server()))

    print("[4] Interne Adressen aus DNS-Antworten (Mythos P20)")
    for muster, ip, soll in [
        ("*.beispiel.de", ZIEL, True), ("api.beispiel.de", ZIEL, True),
        ("srv.firma.local", "10.0.0.5", True), ("*.beispiel.de", "10.0.0.5", False),
        ("srv.firma.local", "172.16.0.1", True), ("*.beispiel.de", "172.31.255.255", False),
        ("*.beispiel.de", "172.32.0.1", True), ("*.beispiel.de", "192.168.1.1", False),
        ("*.beispiel.de", "100.64.0.1", False), ("api-*.eu.beispiel.de", "10.1.2.3", False),
        ("srv.firma.local", "169.254.169.254", False), ("*.beispiel.de", "169.254.0.1", False),
        ("srv.firma.local", "240.0.0.1", False), ("srv.firma.local", "127.0.0.1", False),
        ("srv.firma.local", "keine-ip", False),
    ]:
        check(f"zulaessig({muster}, {ip}) -> {soll}", m.zulaessig(muster, ip) is soll)
    # Wirkung im Dienst: fester Name und Muster treffen denselben Namen
    eingetragen = []
    alt_eintragen = m.eintragen
    m.eintragen = lambda neu, jetzt: eingetragen.append(neu) or True
    try:
        m.MERKDATEI = Path(tempfile.mkdtemp()) / "namen.json"
        d = m.Dienst()
        d.mengen = {"*.beispiel.de": "n_muster", "api.beispiel.de": "n_fest"}
        d.uebernehmen("api.beispiel.de", [(ZIEL, 60), ("10.0.0.5", 60), ("169.254.169.254", 60)])
        je = {}
        for neu in eingetragen:
            for menge, adr in neu.items():
                je.setdefault(menge, set()).update(adr)
        check("Positivkontrolle: oeffentliche Adresse in beide Mengen", ZIEL in je.get("n_muster", ())
              and ZIEL in je.get("n_fest", ()), je)
        check("private Adresse nur in die Menge des festen Namens",
              "10.0.0.5" in je.get("n_fest", ()) and "10.0.0.5" not in je.get("n_muster", ()), je)
        check("Link-Local in keine Menge", all("169.254.169.254" not in v for v in je.values()), je)
        g = d.gedaechtnis
        jetzt = time.time()
        check("Gedaechtnis (Neuaufbau des Satzes) fuellt das Muster nicht mit der privaten Adresse",
              set(g.gueltige("*.beispiel.de", jetzt)) == {ZIEL}
              and set(g.gueltige("api.beispiel.de", jetzt)) == {ZIEL, "10.0.0.5"},
              (g.gueltige("*.beispiel.de", jetzt), g.gueltige("api.beispiel.de", jetzt)))
    finally:
        m.eintragen = alt_eintragen


if __name__ == "__main__":
    if sys.argv[1:] == ["--gegenstelle"]:
        sys.stdin.readline()
        for b in (["ip", "link", "set", "lo", "up"], ["ip", "link", "set", "v1", "up"],
                  *(["ip", "addr", "add", f"{i}/24", "dev", "v1"] for i in (DORT, FREMD)),
                  *(["ip", "addr", "add", f"{i}/32", "dev", "lo"] for i in (ZIEL, ZIEL2, ZIEL3))):
            subprocess.run(b, check=True)
        gegenstelle()
    elif sys.argv[1:] == ["--innen"]:
        innen()
        sys.exit(1 if FAIL else 0)
    else:
        for w in ("unshare", "nft", "ip"):
            if not shutil.which(w):
                abbruch(f"{w} fehlt")
        if not MODUL.is_file() or not SKRIPT.is_file():
            abbruch("Pruefling fehlt")
        rechnen()
        p = subprocess.run(["unshare", "-rnm", sys.executable, __file__, "--innen"], stdout=subprocess.PIPE, text=True, timeout=240)
        print(p.stdout, end="")
        if p.returncode not in (0, 1):
            abbruch(f"Lauf im Namensraum endete mit {p.returncode}")
        z = [x.split() for x in p.stdout.splitlines() if x.startswith("INNEN ")]
        FAIL += p.returncode if not z else int(z[0][2])
        OK += int(z[0][1]) if z else 0
        print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
        sys.exit(1 if FAIL else 0)
