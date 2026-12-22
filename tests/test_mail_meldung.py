#!/usr/bin/env python3
"""Waechter fuer den E-Mail-Versand (backend/mail_meldung.py und seine Anschluesse).

Alles laeuft in einem Sandkasten (JARVIS_MAIL_WURZEL); Befehle (sendmail,
postconf, systemctl …) gehen an eine Attrappe von ``mail_meldung._lauf`` mit
der ECHTEN Signatur, die jeden Aufruf festhaelt.

Die Zusagen:
  1. Eingaben: Adressen, Relay und Quellen werden geprueft, Unbekanntes abgewiesen.
  2. Speichern und Einrichten OHNE Freigabe-Code (Betreiberentscheid
     2026-11-24), Absender/Name/Betreff einzeilig geprueft, Audit mit Werten.
     Gemessen ueber den ECHTEN Broker-Weg (meta.behandeln).
  3. Postfix: lauscht nicht nach aussen (loopback-only, SMTP-Eingang aus),
     nur root darf abgeben, Relay wie eingestellt.
  4. root-Weiterleitung folgt der Quelle "system"; fremde root-Zeilen werden
     markiert auskommentiert, das Ergebnis ist stabil (zweimal = gleich).
  5. Senden: ausgeschaltete Quelle / kein Empfaenger -> nichts; Drosselung je
     Stunde, Zurueckgehaltenes wird in der naechsten Mail genannt.
  6. Sicherheitsmeldungen tragen nur die festen Felder, einzeilig – nie Inhalte.
  7. AIDE erklaert nur den byteweise selbst geschriebenen Stand.
  8. Anschluesse: Ueberwachung und AIDE-Abgleich rufen das Modul; security_guard,
     main.py und sicherheit_mail geben nur Metadaten weiter.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import ast
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OK = FAIL = 0


def pruefe(bed, text):
    global OK, FAIL
    if bed:
        OK += 1
        print("  OK   " + text)
    else:
        FAIL += 1
        print("  FAIL " + text)


def abbruch(text):
    print("ABBRUCH: " + text)
    sys.exit(2)


TMP = Path(tempfile.mkdtemp(prefix="mail_meldung_"))
W = TMP / "w"
os.environ["JARVIS_MAIL_WURZEL"] = str(W)
os.environ["JARVIS_BROKER_CONF"] = "/etc/jarvis/broker.conf"
sys.path.insert(0, str(REPO))
try:
    from backend import mail_meldung as mm
finally:
    pass

if not str(mm._p(mm.BROKER_CONF)).startswith(str(TMP)):
    abbruch("broker.conf liegt nicht im Sandkasten: %s" % mm._p(mm.BROKER_CONF))

AUFRUFE = []


class Erg:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def lauf_attrappe(befehl, timeout=60, eingabe=None, umgebung=None):
    AUFRUFE.append({"befehl": list(befehl), "eingabe": eingabe})
    if befehl[0] == "hostname":
        return Erg(0, "probe.beispiel.de\n")
    if befehl[:2] == ["postconf", "-M"]:
        return Erg(0, "smtp inet n - y - - smtpd\n")
    return Erg(0, "")


mm._lauf = lauf_attrappe


def konf_setzen(text):
    p = mm._p(mm.BROKER_CONF)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def postfix_da():
    for f in (mm.POSTFIX, mm.SENDMAIL):
        mm._p(f).parent.mkdir(parents=True, exist_ok=True)
        mm._p(f).write_text("", encoding="utf-8")


def gesendet():
    return [a for a in AUFRUFE if a["befehl"][0] == mm.SENDMAIL]


try:
    # ── 0. Positivkontrolle ──────────────────────────────────────────────────
    print("[0] Positivkontrolle")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_RELAY=relay.beispiel.de\n")
    postfix_da()
    AUFRUFE.clear()
    e = mm.senden("ueberwachung", "B13 ALARM: Probe", "Zeile 1")
    if not (e.get("gesendet") and len(gesendet()) == 1):
        # Zwei Ursachen trennen: "ausgeschaltet ohne MAIL_AKTIV" ist ein BEFUND
        # (Bestandsinstallationen verloeren ihre Meldungen), kein kaputter Messaufbau.
        if e.get("code") == "versand_aus":
            pruefe(False, "Grundfall: ohne MAIL_AKTIV muss der Versand AN sein (Bestand unveraendert)")
            print("\nERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
            shutil.rmtree(TMP, ignore_errors=True)
            sys.exit(1)
        abbruch("Grundfall sendet nicht: %s" % e)
    pruefe(True, "Grundfall: eine Meldung geht an sendmail")
    m = gesendet()[0]
    pruefe(m["befehl"][-1] == "a@beispiel.de" and "--" in m["befehl"],
           "Empfaenger hinter '--' (keine Option aus einer Adresse)")
    pruefe("Subject: [Jarvis probe] B13 ALARM: Probe" in m["eingabe"], "Betreff traegt Servername und Text")
    pruefe("Auto-Submitted: auto-generated" in m["eingabe"], "als automatische Nachricht gekennzeichnet")
    pruefe(mm.konf()["quellen"] == list(mm.QUELLEN), "ohne MAIL_QUELLEN sind alle Quellen an")

    # ── 1. Eingaben ──────────────────────────────────────────────────────────
    print("[1] Eingaben")
    pruefe(mm.empfaenger_pruefen("a@b.de, c@d.de;a@b.de")[0] == ["a@b.de", "c@d.de"],
           "Liste mit Komma/Semikolon, Doppelte entfernt")
    pruefe(mm.empfaenger_pruefen("a@b.de -oQ/tmp")[1] != "", "Option als Adresse abgewiesen")
    pruefe(mm.empfaenger_pruefen("x@localhost")[1] != "", "Adresse ohne Domaene abgewiesen")
    pruefe(mm.empfaenger_pruefen(",".join("a%d@b.de" % i for i in range(11)))[1] != "",
           "mehr als %d Empfaenger abgewiesen" % mm.EMPFAENGER_MAX)
    pruefe(mm.absender_pruefen("meldung@server") == ("meldung@server", ""),
           "Absender ohne Punkt im Domaenenteil erlaubt (Exchange nimmt name@server an)")
    pruefe(mm.absender_pruefen("a@b@c")[1] != "" and mm.absender_pruefen("a b@c")[1] != "",
           "Absender mit zweitem @ oder Leerzeichen abgewiesen")
    pruefe("gültige" in mm.absender_pruefen("kein-at")[1], "Meldung mit echten Umlauten (Oberflaechentext)")
    pruefe(mm.relay_pruefen("mail.firma.local")[0] == "mail.firma.local:25", "Relay ohne Port -> :25")
    pruefe(mm.relay_pruefen("[mail.firma.local]:587")[0] == "mail.firma.local:587", "Relay [host]:port")
    # ohne Leerzeichen: sonst scheitert es schon am ersten Muster, und die
    # Zeichenpruefung des Namens bliebe ungemessen (Gegenprobe 2026-11-24)
    pruefe(mm.relay_pruefen("mail;rm")[1] != "", "Relay mit Fremdzeichen abgewiesen")
    pruefe(mm.relay_pruefen("-oX")[1] != "", "Relay mit fuehrendem Bindestrich abgewiesen")
    pruefe(mm.relay_pruefen("host:70000")[1] != "", "Port ausserhalb abgewiesen")
    pruefe(mm.quellen_pruefen(["aide", "unbekannt"])[1] != "", "unbekannte Quelle abgewiesen")
    pruefe(mm.quellen_pruefen(["system", "aide"])[0] == ["aide", "system"], "Quellen in fester Reihenfolge")

    # ── 2. Speichern ueber den echten Broker-Weg – OHNE Freigabe-Code ────────
    # Betreiberentscheid 2026-11-24: Administratoren sind mit 2FA angemeldet.
    print("[2] Speichern (meta.behandeln), ohne Freigabe-Code")
    from backend.broker import freigabe, meta, policy
    CODES = []
    freigabe.pruefen = lambda code, *a, **k: (CODES.append(code) or False, "nachweis_fehlt")
    AUDIT = []
    policy.audit = lambda *a, **k: AUDIT.append((a, k))
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_RELAY=relay.beispiel.de:25\nMAIL_QUELLEN=aide,system\n")
    r = meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "b@beispiel.de",
                                              "relay": "anders.beispiel.de", "quellen": ["aide"],
                                              "absender": "meldung@beispiel.de", "absender_name": "Alarm {server}",
                                              "betreff": "[DP {server}]", "by": "admin"})
    k = mm.konf()
    pruefe(r.get("ok") and k["empfaenger"] == ["b@beispiel.de"] and k["relay"] == "anders.beispiel.de:25"
           and k["quellen"] == ["aide"], "Empfaenger, Relay, Quelle aus: ohne Code gespeichert")
    pruefe(not CODES, "der Freigabe-Code wird nicht einmal geprueft")
    pruefe(k["absender"] == "meldung@beispiel.de" and k["absender_name"] == "Alarm {server}"
           and k["betreff"] == "[DP {server}]", "Absender, Name und Betreff gespeichert")
    pruefe(any("b@beispiel.de" in str(kw.get("info", "")) for _, kw in AUDIT), "Aenderung steht mit Werten im Audit")
    r = meta.behandeln("broker.mailversand", {"aktion": "einrichten"})
    pruefe(r.get("ok") and not CODES, "Einrichten ohne Code")
    os.chmod(mm._p(mm.BROKER_CONF), 0o644)
    meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "b@beispiel.de",
                                          "relay": "relay.beispiel.de", "quellen": ["aide", "system"]})
    pruefe(mm._p(mm.BROKER_CONF).stat().st_mode & 0o777 == 0o644, "broker.conf behaelt ihre Rechte")
    pruefe(mm.konf()["absender"] == "" and mm.konf()["betreff"] == "", "leere Felder = zurueck auf die Vorgabe")
    # Abgewiesen wird mit der KENNUNG der Eingabepruefung – nicht erst durch die
    # zweite Schranke beim Schreiben (konf_zeile_pruefen wirft; ohne Kennung sieht
    # die Oberflaeche nur "Fehlgeschlagen", und ein Wurf darf den Waechter nicht beenden).
    for feld, wert, text, code in (("empfaenger", "x y", "ungueltige Adresse", "empfaenger_ungueltig"),
                                   ("absender", "kein-at", "ungueltiger Absender", "absender_ungueltig"),
                                   ("absender", "a@b.de -oQ/tmp", "Absender mit Option", "absender_ungueltig"),
                                   ("absender_name", "Name\nBcc: x@y.de", "Name mit Zeilenumbruch", "steuerzeichen"),
                                   ("betreff", "B\rX-Kopf: 1", "Betreff mit Steuerzeichen", "steuerzeichen"),
                                   ("betreff", "x" * 81, "Betreff zu lang", "zu_lang")):
        args = {"aktion": "speichern", "empfaenger": "b@beispiel.de", "relay": "", "quellen": []}
        args[feld] = wert
        vorher = mm._p(mm.BROKER_CONF).read_text()
        try:
            r = meta.behandeln("broker.mailversand", args)
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "wurf": repr(e)[:80]}
        pruefe(not r.get("ok") and r.get("code") == code and mm._p(mm.BROKER_CONF).read_text() == vorher,
               "%s abgewiesen (%s), broker.conf unveraendert%s" % (text, code, " – WURF " + r["wurf"] if "wurf" in r else ""))

    # ── 3. Postfix-Konfiguration ─────────────────────────────────────────────
    print("[3] Postfix")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_RELAY=relay.beispiel.de:25\n")
    AUFRUFE.clear()
    e = mm.anwenden()
    pruefe(e.get("ok"), "anwenden laeuft durch: %s" % e.get("meldung"))
    cf = mm._p(mm.MAIN_CF).read_text()
    zeilen = {z.split("=", 1)[0].strip(): z.split("=", 1)[1].strip() for z in cf.splitlines()
              if "=" in z and not z.startswith("#")}
    pruefe(zeilen.get("inet_interfaces") == "loopback-only", "inet_interfaces = loopback-only")
    pruefe(zeilen.get("authorized_submit_users") == "root", "nur root darf abgeben")
    pruefe(zeilen.get("relayhost") == "[relay.beispiel.de]:25", "relayhost aus broker.conf")
    pruefe("." in zeilen.get("myhostname", ""), "myhostname voll qualifiziert")
    pruefe(any(a["befehl"][:2] == ["postconf", "-M#"] and a["befehl"][2] == "smtp/inet" for a in AUFRUFE),
           "SMTP-Eingang wird abgeschaltet (postconf -M# smtp/inet)")
    pruefe(mm._p(mm.AIDE_DROPIN).read_text().count("MAILCMD=true") == 1,
           "Debians AIDE-Tagesbericht stillgelegt (Drop-in)")
    # Serverueberwachung (ProtectSystem=strict) muss Mails abgeben koennen –
    # DEV 2026-11-26: "maildrop: Read-only file system", keine Mail, Lauf haengt.
    ue_quelle = (REPO / "backend" / "ueberwachung.py").read_text(encoding="utf-8")
    ue_unit = next((k.value.value for k in ast.parse(ue_quelle).body
                    if isinstance(k, ast.Assign) and any(getattr(t, "id", "") == "UNIT" for t in k.targets)
                    and isinstance(k.value, ast.Constant)), None)
    haertung = (REPO / "deploy" / "security" / "system_haertung.sh").read_text(encoding="utf-8")
    ue_block = haertung.split('UEBERW_SERVICE="', 1)[-1].split('"\n', 1)[0] if 'UEBERW_SERVICE="' in haertung else ""
    pruefe("ProtectSystem=strict" in ue_block,
           "Positivkontrolle: die Unit der Ueberwachung laeuft mit ProtectSystem=strict (der Grund fuer das Drop-in)")
    pruefe(ue_unit is not None and mm.UEBERW_DROPIN.startswith("/etc/systemd/system/%s.d/" % ue_unit),
           "Drop-in liegt im Verzeichnis GENAU der Unit (ueberwachung.UNIT): %s / %s" % (ue_unit, mm.UEBERW_DROPIN))
    # Bestandsserver ohne das Drop-in (Stand vor 2026-11-26): anwenden legt es an
    mm._p(mm.UEBERW_DROPIN).unlink(missing_ok=True)
    AUFRUFE.clear()
    e = mm.anwenden()
    pruefe(e.get("ok") and "Serverueberwachung darf Mails abgeben" in (e.get("schritte") or []),
           "fehlendes Drop-in: anwenden legt es an und nennt den Schritt")
    try:
        dropin = mm._p(mm.UEBERW_DROPIN).read_text()
    except OSError:
        dropin = ""
    rw = [w for z in dropin.splitlines() if z.startswith("ReadWritePaths=") for w in z.split("=", 1)[1].split()]
    pruefe("[Service]" in dropin and ("-" + mm.MAILDROP) in rw and ("-" + mm.ZUSTAND_DIR) in rw,
           "Ueberwachung darf in maildrop und den Mail-Zustand schreiben (ReadWritePaths, '-' = optional): %s" % rw)
    pruefe(mm.MAILDROP == "/var/spool/postfix/maildrop", "maildrop ist Debians Postfix-Warteschlange")
    pruefe(any(a["befehl"][:2] == ["systemctl", "daemon-reload"] for a in AUFRUFE),
           "neues Drop-in: systemd liest es neu ein (daemon-reload)")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_RELAY=\n")
    AUFRUFE.clear()
    mm.anwenden()
    pruefe("relayhost = \n" in mm._p(mm.MAIN_CF).read_text(), "leerer Relay = direkte Zustellung")
    pruefe(not any(a["befehl"][:2] == ["systemctl", "daemon-reload"] for a in AUFRUFE),
           "unveraenderte Drop-ins: kein daemon-reload")

    # ── 4. root-Weiterleitung ────────────────────────────────────────────────
    print("[4] root-Weiterleitung")
    k_an = {"empfaenger": ["a@beispiel.de", "b@beispiel.de"], "relay": "", "quellen": list(mm.QUELLEN)}
    k_aus = dict(k_an, quellen=["aide"])
    alt_txt = "# Kopf\npostmaster: root\nroot: alter@beispiel.de\n"
    a1 = mm.aliases(alt_txt, k_an)
    pruefe("root: a@beispiel.de, b@beispiel.de" in a1, "Quelle system an: root an die Empfaenger")
    pruefe(mm._AUSKOMMENTIERT + "root: alter@beispiel.de" in a1, "fremde root-Zeile markiert auskommentiert")
    pruefe(sum(1 for z in a1.splitlines() if z.startswith("root:")) == 1, "genau eine wirksame root-Zeile")
    pruefe(mm.aliases(a1, k_an) == a1, "stabil: zweimal angewandt = gleich")
    a2 = mm.aliases(a1, k_aus)
    pruefe("root: /dev/null" in a2 and "a@beispiel.de" not in a2.split(mm._MARKE_AN)[1],
           "Quelle system aus: root ins Leere")
    pruefe(a2.count("postmaster: root") == 1, "postmaster nicht verdoppelt")

    # ── 5. Senden und Drosselung ─────────────────────────────────────────────
    print("[5] Senden")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_ABSENDER=meldung@beispiel.de\n"
                "MAIL_ABSENDER_NAME=Alarm {server}\nMAIL_BETREFF=[DP {server}]\n")
    AUFRUFE.clear()
    mm.senden("aide", "Probe", "t")
    g = gesendet()[0] if gesendet() else {"befehl": [], "eingabe": ""}
    paare = list(zip(g["befehl"], g["befehl"][1:]))
    pruefe(("-f", "meldung@beispiel.de") in paare, "Umschlag-Absender (-f) aus der Einstellung")
    pruefe("From: Alarm probe <meldung@beispiel.de>" in g["eingabe"], "From mit Name, {server} ersetzt")
    pruefe("Subject: [DP probe] Probe" in g["eingabe"], "Betreff-Anfang aus der Einstellung, {server} ersetzt")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_QUELLEN=aide\n")
    AUFRUFE.clear()
    e = mm.senden("ueberwachung", "x", "y")
    pruefe(not e.get("gesendet") and not gesendet(), "ausgeschaltete Quelle: nichts verschickt")
    konf_setzen("MAIL_QUELLEN=aide\n")
    e = mm.senden("aide", "x", "y")
    pruefe(not e.get("gesendet") and not gesendet(), "ohne Empfaenger: nichts verschickt")
    e = mm.senden("unbekannt", "x", "y")
    pruefe(not e.get("ok") and not gesendet(), "unbekannte Quelle abgewiesen")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\n")
    mm._p(mm.ZUSTAND).unlink(missing_ok=True)
    grenze = mm.GRENZE_JE_STUNDE["sicherheit"]
    ergebnisse = [mm.senden("sicherheit", "S%d" % i, "t") for i in range(grenze + 3)]
    pruefe(len(gesendet()) == grenze, "Drosselung: %d von %d verschickt (Grenze %d)"
           % (len(gesendet()), grenze + 3, grenze))
    pruefe(all(r.get("gedrosselt") for r in ergebnisse[grenze:]), "darueber als gedrosselt gemeldet")
    z = json.loads(mm._p(mm.ZUSTAND).read_text())
    z["drossel"]["sicherheit"]["start"] -= 3601
    mm._p(mm.ZUSTAND).write_text(json.dumps(z))
    AUFRUFE.clear()
    mm.senden("sicherheit", "neu", "t")
    pruefe(gesendet() and "3 weitere Meldung(en)" in gesendet()[0]["eingabe"],
           "naechste Stunde: Zurueckgehaltenes wird genannt")
    AUFRUFE.clear()
    mm._p(mm.POSTFIX).unlink()
    e = mm.senden("aide", "x", "y")
    pruefe(not e.get("ok") and not gesendet(), "ohne Postfix: Fehler statt stiller Erfolg")
    postfix_da()

    # ── 5c. Schalter "E-Mail-Versand einschalten" (2026-11-29) ─────────────
    print("[5c] Schalter E-Mail-Versand")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\n")
    mm._p(mm.ZUSTAND).unlink(missing_ok=True)
    pruefe(mm.konf()["aktiv"] is True, "ohne MAIL_AKTIV ist der Versand AN (Bestand unveraendert)")
    AUFRUFE.clear()
    e = mm.senden("aide", "an", "t")
    pruefe(e.get("gesendet") and len(gesendet()) == 1, "Positivkontrolle: eingeschaltet geht die Meldung hinaus")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_AKTIV=0\n")
    AUFRUFE.clear()
    ergebnisse = [mm.senden(q, "aus", "t") for q in ("ueberwachung", "aide", "sicherheit")]
    e2 = mm.sicherheit({"art": "spruehangriff", "anzahl": "3"})
    pruefe(not gesendet() and all(r.get("code") == "versand_aus" and r.get("gesendet") is False
                                  for r in ergebnisse + [e2]),
           "ausgeschaltet: keine Meldung jeder Art, Kennung versand_aus")
    e = mm.test()
    pruefe(e.get("gesendet") and len(gesendet()) == 1, "ausgeschaltet: die Testnachricht geht trotzdem (Admin-Handlung)")
    k_aus = dict(mm.konf(), quellen=list(mm.QUELLEN))
    pruefe("root: /dev/null" in mm.aliases("", k_aus), "ausgeschaltet: Systemmeldungen (root) ins Leere, auch mit Quelle system")
    pruefe(mm.status().get("versand_an") is False, "Status meldet versand_an = False")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_AKTIV=1\nMAIL_QUELLEN=system,aide\n")
    pruefe(mm.konf()["aktiv"] is True and "root: a@beispiel.de" in mm.aliases("", mm.konf()),
           "MAIL_AKTIV=1: an, root an die Empfaenger")
    AUFRUFE.clear()
    r = mm.aktiv_setzen(False)
    al = mm._p(mm.ALIASES).read_text() if mm._p(mm.ALIASES).exists() else ""
    pruefe(r.get("ok") and r.get("code") == "versand_aus" and "MAIL_AKTIV=0" in mm._p(mm.BROKER_CONF).read_text(),
           "aktiv_setzen(False) speichert MAIL_AKTIV=0")
    pruefe("root: /dev/null" in al, "aktiv_setzen(False) wendet an: der Alias leitet root ins Leere")
    pruefe("MAIL_EMPFAENGER=a@beispiel.de" in mm._p(mm.BROKER_CONF).read_text()
           and sorted(mm.konf()["quellen"]) == ["aide", "system"], "Empfaenger und Meldungsarten bleiben gespeichert")
    r = mm.aktiv_setzen(True)
    al = mm._p(mm.ALIASES).read_text() if mm._p(mm.ALIASES).exists() else ""
    pruefe(r.get("ok") and r.get("code") == "versand_an" and mm.konf()["aktiv"] is True
           and "root: a@beispiel.de" in al, "aktiv_setzen(True): wieder an, root wieder an die Empfaenger")
    # Broker-Op: nur ein echtes True schaltet ein (am Syntaxbaum von meta.py)
    meta_baum = ast.parse((REPO / "backend" / "broker" / "meta.py").read_text(encoding="utf-8"))
    aufrufe = [n for n in ast.walk(meta_baum) if isinstance(n, ast.Call)
               and getattr(n.func, "attr", "") == "aktiv_setzen"]
    pruefe(len(aufrufe) == 1 and isinstance(aufrufe[0].args[0], ast.Compare) if aufrufe and aufrufe[0].args else False,
           "meta.py ruft aktiv_setzen genau einmal, mit einem Vergleich als Argument")
    pruefe(bool(aufrufe) and bool(aufrufe[0].args) and ast.unparse(aufrufe[0].args[0]) == "args.get('an') is True",
           "… und zwar args.get('an') is True (ein 'ja' oder 1 schaltet nicht ein)")
    # Grundzustand fuer die folgenden Abschnitte (alle Quellen, Versand an)
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\n")

    # ── 6. Sicherheitsmeldungen ──────────────────────────────────────────────
    print("[6] Sicherheitsmeldungen")
    mm._p(mm.ZUSTAND).unlink(missing_ok=True)
    AUFRUFE.clear()
    e = mm.sicherheit({"art": "konto_gesperrt_angriff", "benutzer": "probe\nBcc: x@y.de",
                       "kanal": "web", "muster": "heuristic/persona", "snippet": "GEHEIMER PROMPT",
                       "detail": "rm -rf /", "task": "AUFTRAGSTEXT"})
    pruefe(e.get("gesendet"), "Sicherheitsmeldung verschickt")
    txt = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("GEHEIMER PROMPT" not in txt and "rm -rf" not in txt and "AUFTRAGSTEXT" not in txt,
           "keine Inhalte (snippet/detail/task) in der Mail")
    pruefe("\nBcc:" not in txt, "Feldwerte einzeilig – kein eingeschleuster Kopf")
    pruefe("heuristic/persona" in txt and "Kanal:" in txt, "Metadaten stehen drin")
    pruefe(not mm.sicherheit({"art": "frei_erfunden"}).get("ok"), "unbekannte Art abgewiesen")

    # ── 6b. Herkunft: nur der Dienst darf melden (Befund DEV 2026-11-27) ─────
    # test_bsi_m3 lief als Dienstbenutzer auf DEV und schickte ueber den echten
    # Broker zwei Mails "Konto gesperrt" fuer Testkonten. Gemessen ueber
    # meta.behandeln mit nachgebauten /proc/<pid>/cgroup-Dateien.
    print("[6b] Herkunft der Sicherheitsmeldung")
    PROC = TMP / "proc"
    meta.PROC = PROC

    def cgroup(pid, text):
        (PROC / str(pid)).mkdir(parents=True, exist_ok=True)
        (PROC / str(pid) / "cgroup").write_text(text, encoding="utf-8")

    cgroup(101, "0::/system.slice/jarvis.service\n")
    cgroup(102, "0::/user.slice/user-0.slice/session-172.scope\n")
    cgroup(103, "0::/system.slice/run-u4711.service\n")           # deploy/als_dienst.sh
    cgroup(104, "0::/system.slice/nicht-jarvis.service\n")        # Suffix ist keine Identitaet
    cgroup(105, "0::/system.slice/jarvis-sandbox-ab12.scope\n")
    cgroup(106, "12:pids:/system.slice/jarvis.service\n1:name=systemd:/system.slice/jarvis.service\n")
    # Befund Mythos 5.2, N8: "systemctl --user" des Dienstbenutzers – gleicher Name
    cgroup(107, "0::/user.slice/user-1001.slice/user@1001.service/app.slice/jarvis.service\n")
    ARGS = {"art": "konto_gesperrt_anmeldung", "benutzer": "bert", "ip": "203.0.113.5"}

    def melden_von(peer):
        mm._p(mm.ZUSTAND).unlink(missing_ok=True)
        AUFRUFE.clear()
        AUDIT.clear()
        return meta.behandeln("broker.mail_melden", dict(ARGS), peer=peer)

    r = melden_von("uid=1001(jarvis) pid=101")
    if not (r.get("gesendet") and len(gesendet()) == 1):
        abbruch("Positivkontrolle: Meldung aus dem Dienst geht nicht hinaus: %s" % r)
    pruefe(True, "aus jarvis.service: Meldung geht hinaus (Positivkontrolle)")
    pruefe(not AUDIT, "angenommene Meldung ohne Audit (Ereignis steht im Sicherheitsprotokoll)")
    for peer, text in (("uid=1001(jarvis) pid=102", "aus einer SSH-/runuser-Sitzung (der Vorfall)"),
                       ("uid=1001(jarvis) pid=103", "aus systemd-run (als_dienst.sh)"),
                       ("uid=1001(jarvis) pid=104", "aus 'nicht-jarvis.service'"),
                       ("uid=1001(jarvis) pid=105", "aus einem Sandbox-Scope"),
                       ("uid=1001(jarvis) pid=107", "aus einer Benutzer-Einheit 'jarvis.service'"),
                       ("uid=1001(jarvis) pid=999", "ohne lesbare cgroup"),
                       ("unbekannt", "ohne PID")):
        r = melden_von(peer)
        pruefe(not r.get("ok") and not r.get("gesendet") and not gesendet(),
               "%s: abgewiesen, nichts an sendmail" % text)
        pruefe(any(a[1] == "broker.mail_melden" and a[3] == "abgewiesen" and "peer" in kw
                   and kw["peer"] == peer for a, kw in AUDIT),
               "%s: Abweisung steht mit Aufrufer im Audit" % text)
    r = melden_von("uid=1001(jarvis) pid=106")
    pruefe(r.get("gesendet") and len(gesendet()) == 1, "cgroup v1 (mehrere Zeilen) mit jarvis.service angenommen")
    # root-Ausweichweg (broker_client._local_dispatch): der eigene Prozess fragt
    cgroup(os.getpid(), "0::/system.slice/jarvis.service\n")
    r = melden_von("lokal uid=0")
    pruefe(r.get("gesendet") and len(gesendet()) == 1, "root-Ausweichweg im Dienst: angenommen")
    cgroup(os.getpid(), "0::/user.slice/user-0.slice/session-9.scope\n")
    r = melden_von("lokal uid=0")
    pruefe(not r.get("gesendet") and not gesendet(), "root-Ausweichweg ausserhalb des Dienstes: abgewiesen")
    z = json.loads(mm._p(mm.ZUSTAND).read_text()) if mm._p(mm.ZUSTAND).exists() else {}
    pruefe(not (z.get("drossel") or {}).get("sicherheit"),
           "Abweisung zaehlt nicht in die Drossel (verdraengt keine echte Meldung)")

    # ── 7. AIDE-Erklaerung ───────────────────────────────────────────────────
    print("[7] AIDE")
    pruefe(mm.erklaert(mm.MAIN_CF), "selbst geschriebene main.cf ist erklaert")
    mm._p(mm.MAIN_CF).write_text(mm._p(mm.MAIN_CF).read_text() + "relayhost = [boese]\n")
    pruefe(not mm.erklaert(mm.MAIN_CF), "nachtraeglich geaenderte main.cf NICHT erklaert")
    pruefe(not mm.erklaert("/etc/passwd"), "fremde Datei nicht erklaert")

    # ── 8. Anschluesse ───────────────────────────────────────────────────────
    print("[8] Anschluesse")
    from backend import ueberwachung
    gerufen = []
    mm_orig = mm.senden
    mm.senden = lambda q, b, t: gerufen.append((q, b, t)) or {"ok": True}
    ueberwachung.mail_melden([("warnung", "B13 WARNUNG: a"), ("alarm", "B13 ALARM: b")])
    pruefe(gerufen and gerufen[0][0] == "ueberwachung" and gerufen[0][1].startswith("B13 ALARM: b"),
           "Ueberwachung: eine Mail, Betreff nach der hoechsten Stufe")
    gerufen.clear()
    ueberwachung.mail_melden([])
    pruefe(not gerufen, "Ueberwachung ohne Aenderung: keine Mail")
    # lauf() AUSGEFUEHRT mit Attrappen: die Meldungen der Auswertung muessen in
    # mail_melden ankommen. Bis 2026-11-30 nur per AST "ruft mail_melden" – seit
    # N4 gibt es zwei Aufrufe (normal + Sperrfall), und der zweite hielt die
    # Pruefung gruen, wenn der normale fehlte (Gegenprobe blieb stumm).
    import contextlib
    _ue_alt = {n: getattr(ueberwachung, n) for n in
               ("konf_laden", "_gesperrt", "_lesen_roh", "sammeln", "auswerten",
                "schreiben", "melden", "mail_melden")}
    _ue_mail = []
    _ue_meld = [("alarm", "B13 ALARM probe: lauf")]
    _ue_zust = {"stufe": "alarm", "befunde": []}
    _ue_wurf = ""
    try:
        ueberwachung.konf_laden = lambda *a, **k: {}
        ueberwachung._gesperrt = lambda *a, **k: contextlib.nullcontext()
        ueberwachung._lesen_roh = lambda pfad: {"vorher": 1}
        ueberwachung.sammeln = lambda konf, vorher: {}
        ueberwachung.auswerten = lambda eing, vorher, konf, jetzt: (dict(_ue_zust), list(_ue_meld))
        ueberwachung.schreiben = lambda *a, **k: None
        ueberwachung.melden = lambda m: None
        ueberwachung.mail_melden = lambda *a, **k: _ue_mail.append(a)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ueberwachung.lauf(Path("/nicht/da/zustand.json"))
    except Exception as e:  # noqa: BLE001 – ein Wurf ist ein FAIL, kein Abbruch
        _ue_wurf = "%s: %s" % (type(e).__name__, e)
    finally:
        for _n, _f in _ue_alt.items():
            setattr(ueberwachung, _n, _f)
    pruefe(not _ue_wurf and len(_ue_mail) == 1 and _ue_mail[0][0] == _ue_meld
           and _ue_mail[0][1:] == (_ue_zust, {"vorher": 1}),
           "ueberwachung.lauf (ausgefuehrt) mailt die Meldungen der Auswertung mit Zustand/vorher"
           + ("" if (len(_ue_mail) == 1 and not _ue_wurf)
              else " – %s gerufen: %r" % (_ue_wurf, _ue_mail))[:200])
    mm.senden = mm_orig

    from backend import aide_abgleich as aa
    t = aa.mail_text({"zustand": "offen", "offen_anzahl": 2, "bericht": {"summe": {"geaendert": 5}},
                      "offen": [{"art": "geaendert", "pfad": "/etc/x", "warum": "Inhalt weicht ab"}]})
    pruefe(t and "2 nicht erklärte" in t[0] and "/etc/x" in t[1], "AIDE offen: Betreff und Pfadliste")
    pruefe(aa.mail_text({"zustand": "uebernommen"}) is None and aa.mail_text({"zustand": "unveraendert"}) is None,
           "AIDE sauber: keine Mail")
    pruefe(aa.mail_text({"zustand": "fehler", "grund": "kaputt"})[0].startswith("AIDE-Abgleich fehlgeschlagen"),
           "AIDE Fehler: Mail")
    np_fn = next((f for f in ast.walk(ast.parse((REPO / "backend/aide_abgleich.py").read_text()))
                  if isinstance(f, ast.FunctionDef) and f.name == "nach_pruefung"), None)
    pruefe(np_fn is not None and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "mail_melden"
                                     for c in ast.walk(np_fn)), "aide_abgleich.nach_pruefung ruft mail_melden")

    from backend import sicherheit_mail as sm
    from backend import broker_client
    abgabe = []
    broker_client.call_sync = lambda op, args=None, **k: abgabe.append((op, args)) or {"ok": True}
    sm._aufruf({"art": "spruehangriff"})
    pruefe(abgabe and abgabe[0][0] == "broker.mail_melden", "Dienst gibt ueber den Broker ab")
    abgabe.clear()
    sm._aufruf_orig = sm._aufruf
    sm_args = []
    import threading
    alt_thread = threading.Thread

    class SofortThread:
        def __init__(self, target=None, args=(), **k):
            self.t, self.a = target, args

        def start(self):
            sm_args.append(self.a[0])

    sm.threading.Thread = SofortThread
    sm.melden("konto_gesperrt_angriff", benutzer="u", snippet="INHALT", task="AUFTRAG")
    sm.threading.Thread = alt_thread
    pruefe(sm_args and set(sm_args[0]) <= {"art"} | set(sm.FELDER) and "INHALT" not in json.dumps(sm_args),
           "sicherheit_mail reicht nur feste Felder weiter")
    pruefe(not sm.melden("frei_erfunden"), "sicherheit_mail: unbekannte Art -> nichts")
    pruefe(set(sm.ARTEN) == set(mm.SICHERHEIT_ARTEN), "Dienst und Broker kennen dieselben Arten")

    sg = ast.parse((REPO / "backend/security_guard.py").read_text())
    def ruft_mail(fname, art):
        f = next((x for x in ast.walk(sg) if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and x.name == fname), None)
        return f is not None and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_mail"
                                     and c.args and getattr(c.args[0], "value", None) == art
                                     for c in ast.walk(f))
    pruefe(ruft_mail("_record", "konto_gesperrt_angriff"), "security_guard._record meldet neue Sperre")
    pruefe(ruft_mail("record_violation", "konto_gesperrt_verstoss"), "record_violation meldet Auto-Sperre")
    pruefe(ruft_mail("inspect", "angriff_protokolliert"), "inspect meldet hartes Muster ohne Sperre")
    for fname in ("_record", "record_violation", "inspect"):
        f = next(x for x in ast.walk(sg) if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == fname)
        kw = {k.arg for c in ast.walk(f) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_mail"
              for k in c.keywords}
        pruefe(kw and kw <= set(sm.FELDER), "%s: nur Metadaten-Felder (%s)" % (fname, ", ".join(sorted(kw))))
    hm = (REPO / "backend/main.py").read_text()
    pruefe('_mail_sicherheit("konto_gesperrt_anmeldung"' in hm and '_mail_sicherheit("spruehangriff"' in hm,
           "main.py meldet Kontosperre und Spruehangriff")
    # ── 10. Sprache der Mails = Oberflaechensprache (gemeldet 2026-11-24) ───
    print("[10] Sprache")
    alle = mm._texte_laden()
    pruefe(all(len(alle.get(sp_, {})) >= 40 for sp_ in ("de", "en", "fr", "nl")),
           "Positivkontrolle: Texte aus i18n.js/i18n_fr.js/i18n_nl.js gelesen (%s)" % {k_: len(v) for k_, v in alle.items()})
    # REGEL am Syntaxbaum: jeder Schluessel, den Mailmodul, Ueberwachung und
    # AIDE-Abgleich benutzen, steht in ALLEN vier Sprachen (fehlt einer, faellt
    # die Mail still auf Deutsch zurueck – genau der gemeldete Zustand).
    benutzt = set()
    for datei in ("backend/mail_meldung.py", "backend/ueberwachung.py", "backend/aide_abgleich.py"):
        for c in ast.walk(ast.parse((REPO / datei).read_text())):
            if isinstance(c, ast.Call) and c.args and isinstance(c.args[0], ast.Constant) \
                    and isinstance(c.args[0].value, str) and c.args[0].value.startswith("mvm."):
                benutzt.add(c.args[0].value)
            if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value.startswith("mvm.") \
                    and not c.value.endswith(("_", ".s_", ".f_")):
                benutzt.add(c.value)
    # zusammengesetzte Schluessel: Praefix + bekannte Endungen
    benutzt |= {"mvm.s_" + a_ for a_ in mm.SICHERHEIT_ARTEN} | {"mvm.f_" + f_ for f_ in
                ("benutzer", "kanal", "muster", "ip", "anzahl")} | {"mvm.ue_" + s_ for s_ in
                ("alarm", "warnung", "behoben")} | {"mvm.aide_art_" + a_ for a_ in ("neu", "entfernt", "geaendert")}
    benutzt = {b_ for b_ in benutzt if not b_.endswith("_")}
    fehlt = sorted("%s:%s" % (sp_, k_) for k_ in benutzt for sp_ in ("de", "en", "fr", "nl") if k_ not in alle.get(sp_, {}))
    pruefe(len(benutzt) >= 30 and not fehlt, "jeder benutzte Mailtext steht in DE, EN, FR und NL (%d)%s"
           % (len(benutzt), (" – fehlt: " + ", ".join(fehlt[:8])) if fehlt else ""))
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_SPRACHE=en\nMAIL_MARKE=Fabrikam\n")
    mm._p(mm.ZUSTAND).unlink(missing_ok=True)
    AUFRUFE.clear()
    mm.test()
    t_en = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("Subject: [Jarvis probe] Test message" in t_en and "This test message confirms" in t_en
           and "This message is sent automatically" in t_en,
           "Testmail englisch (Betreff, Text, Fusszeile)")
    kopf_en = t_en.split("\n\n", 1)[1] if "\n\n" in t_en else ""
    pruefe(all(z in kopf_en for z in ("Server: ", "Time: ", "Type: Test message")) and "Zeit:" not in kopf_en
           and "Art:" not in kopf_en, "Kopfzeilen der Mail englisch (Server, Time, Type)")
    AUFRUFE.clear()
    mm.sicherheit({"art": "spruehangriff", "ip": "192.0.2.1"})
    t_en = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("Password spraying" in t_en and "Source address: 192.0.2.1" in t_en, "Sicherheitsmail englisch")
    zu = {"befunde": [{"id": "zert", "art": "zert_ablauf", "stufe": "warnung", "text": "DEUTSCH",
                       "werte": {"tage": 5, "ablauf": 1796000000}}]}
    AUFRUFE.clear()
    ueberwachung.mail_melden([("warnung", "B13 WARNUNG zert: DEUTSCH")], zu, {})
    t_en = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("WARNING: The server certificate expires" in t_en and "DEUTSCH" not in t_en,
           "Ueberwachung englisch aus Art und Werten, nicht der Journaltext")
    AUFRUFE.clear()
    ueberwachung.mail_melden([("behoben", "B13 BEHOBEN zert: DEUTSCH")], {"befunde": []}, zu)
    t_en = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("RESOLVED: The server certificate" in t_en, "behobener Befund aus dem Vorzustand uebersetzt")
    t_aide = aa.mail_text({"zustand": "offen", "offen_anzahl": 1, "bericht": {"summe": {"neu": 1}},
                           "offen": [{"art": "neu", "pfad": "/etc/x", "warum": "w"}]})
    pruefe(t_aide and t_aide[0] == "AIDE: 1 unexplained change(s)" and "[added] /etc/x" in t_aide[1]
           and "signed Fabrikam release" in t_aide[1], "AIDE-Mail englisch, {marke} aus der Einstellung")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_SPRACHE=fr\n")
    AUFRUFE.clear()
    mm.test()
    pruefe(gesendet() and "Message de test" in gesendet()[0]["eingabe"], "Testmail franzoesisch")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_SPRACHE=xx\n")
    pruefe(mm.konf()["sprache"] == "de", "unbekannte Sprache -> Deutsch")
    r = meta.behandeln("broker.mailversand", {"aktion": "sprache", "sprache": "en", "marke": "Fabrikam"})
    pruefe(r.get("ok") and mm.konf()["sprache"] == "en" and mm.konf()["empfaenger"] == ["a@beispiel.de"],
           "Aktion 'sprache' setzt nur die Sprache, Empfaenger bleibt")
    r = meta.behandeln("broker.mailversand", {"aktion": "sprache", "sprache": "xx"})
    pruefe(not r.get("ok") and mm.konf()["sprache"] == "en", "unbekannte Sprache abgewiesen")
    r = meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "a@beispiel.de",
                                              "relay": "", "quellen": ["aide"], "sprache": "fr"})
    pruefe(r.get("ok") and mm.konf()["sprache"] == "fr", "Speichern uebernimmt die Sprache")
    r = meta.behandeln("broker.mailversand", {"aktion": "sprache", "sprache": "nl"})
    pruefe(r.get("ok") and mm.konf()["sprache"] == "nl", "Niederlaendisch wird als Mailsprache angenommen")
    pruefe(mm.text("mvm.ue_warnung", "x", "nl") == alle["nl"].get("mvm.ue_warnung") != alle["en"].get("mvm.ue_warnung"),
           "Mailtext in NL kommt aus i18n_nl.js (nicht der englische Rueckfall)")
    # Dienstnamen mit MARKE statt "jarvis-...service" (Meldung 2026-11-28)
    pruefe(all(alle[sp].get("ue.unit_jarvis_ausgang") for sp in ("de", "en", "fr", "nl")),
           "Positivkontrolle: Dienstnamen ue.unit_* in allen vier Sprachen geladen")
    for sp in ("de", "en", "fr", "nl"):
        t1 = mm.befund_text({"art": "dienst_aus", "werte": {"unit": "jarvis-ausgang.service", "zustand": "inactive"}}, sp, "Fabrikam")
        t2 = mm.befund_text({"art": "dienst_aus", "werte": {"unit": "jarvis.service", "zustand": "failed"}}, sp, "Fabrikam")
        pruefe("jarvis" not in (t1 + t2).lower() and alle[sp]["ue.unit_jarvis_ausgang"] in t1 and "Fabrikam" in t2,
               "Dienst-Befund %s nennt Namen/Marke, nie 'jarvis': %s | %s" % (sp, t1, t2))
    t3 = mm.befund_text({"art": "units_failed", "werte": {"units": ["jarvis-neu.service", "ssh.service"]}}, "de", "Fabrikam")
    pruefe("Fabrikam-neu.service" in t3 and "ssh.service" in t3 and "jarvis" not in t3,
           "unbekannte eigene Unit: Marke statt 'jarvis', fremde Unit unveraendert (%s)" % t3)
    bi = (REPO / "deploy/security/broker_installieren.sh").read_text()
    pruefe('I18N_DATEIEN="frontend/js/i18n.js frontend/js/i18n_fr.js frontend/js/i18n_nl.js"' in bi and "$I18N_DATEIEN 2>/dev/null" in bi,
           "Broker-Kopie enthaelt die Uebersetzungen (root liest nicht die Datei des Dienstes)")
    pruefe(mm.I18N_JS.parent.parent.parent == REPO / "backend" / ".." or
           mm.I18N_JS == (REPO / "frontend/js/i18n.js").resolve(),
           "das Modul liest i18n.js NEBEN sich (Broker-Kopie), keinen festen /opt-Pfad")

    # ── 11. Rueckmeldungen: Kennung statt fester deutscher Satz ─────────────
    # Gemeldet 2026-11-24: bei FR stand "Échec : Keine gültige Absenderadresse".
    print("[11] Rueckmeldungen mit Kennung")
    import re as _re
    mm_baum = ast.parse((REPO / "backend/mail_meldung.py").read_text())
    meta_src = (REPO / "backend/broker/meta.py").read_text()
    blk = meta_src[meta_src.find('if op == "broker.mailversand":'):meta_src.find('if op == "broker.mail_melden":')]
    pruefe(len(blk) > 500, "Positivkontrolle: Block broker.mailversand in meta.py gefunden")
    def roh_meldungen(baum, ausser=()):
        """dict-Literale mit Schluessel "meldung" ausserhalb der erlaubten Funktionen."""
        fund = []
        for f in ast.walk(baum):
            if isinstance(f, ast.FunctionDef) and f.name in ausser:
                continue
            if isinstance(f, ast.FunctionDef):
                for n in ast.walk(f):
                    if isinstance(n, ast.Dict) and any(isinstance(k_, ast.Constant) and k_.value == "meldung"
                                                       for k_ in n.keys):
                        fund.append("%s:%d" % (f.name, n.lineno))
        return sorted(set(fund))
    roh = roh_meldungen(mm_baum, ausser=("antwort",))
    pruefe(not roh, "mail_meldung.py: jede Rueckmeldung ueber antwort()/Meldung (mit Kennung)%s"
           % (" – roh: " + ", ".join(roh) if roh else ""))
    roh_meta = [z for z in blk.splitlines() if _re.search(r'\{\s*"ok"[^}]*"meldung"', z)]
    pruefe(not roh_meta, "meta.py broker.mailversand: keine Rueckmeldung als fester Satz%s"
           % (" – " + roh_meta[0].strip() if roh_meta else ""))
    meta_if = [n for n in ast.walk(ast.parse(meta_src)) if isinstance(n, ast.If)
               and ast.unparse(n.test) == "op == 'broker.mailversand'"]
    pruefe(len(meta_if) == 1, "Positivkontrolle: Zweig broker.mailversand im Syntaxbaum von meta.py")
    codes = set()
    for baum in [mm_baum] + meta_if:
        for c in ast.walk(baum):
            if isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", "")) == "Meldung" \
                    and c.args and isinstance(c.args[0], ast.Constant):
                codes.add(c.args[0].value)
    i18n = (REPO / "frontend/js/i18n.js").read_text()
    fr = (REPO / "frontend/js/i18n_fr.js").read_text()
    nl = (REPO / "frontend/js/i18n_nl.js").read_text()
    fehlt = sorted(c_ for c_ in codes if i18n.count("'mv.m_%s':" % c_) != 2 or ('"mv.m_%s":' % c_) not in fr
                   or ('"mv.m_%s":' % c_) not in nl)
    pruefe(len(codes) >= 25 and not fehlt, "jede Kennung (%d) steht als mv.m_<code> in DE, EN, FR und NL%s"
           % (len(codes), (" – fehlt: " + ", ".join(fehlt)) if fehlt else ""))
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\n")
    r = meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "a@beispiel.de",
                                              "relay": "", "quellen": [], "absender": "kein absender"})
    pruefe(not r.get("ok") and r.get("code") == "absender_ungueltig" and r.get("werte", {}).get("wert") == "kein absender",
           "ungueltiger Absender: Kennung absender_ungueltig mit Wert – %s" % r.get("code"))
    r = meta.behandeln("broker.mailversand", {"aktion": "speichern", "empfaenger": "a@beispiel.de",
                                              "relay": "", "quellen": [], "betreff": "x\ny"})
    pruefe(r.get("code") == "steuerzeichen" and r.get("werte", {}).get("feld") == "betreff",
           "Steuerzeichen: Kennung mit Feldkennung (uebersetzbar) – %s" % r.get("code"))
    r = meta.behandeln("broker.mailversand", {"aktion": "gibtsnicht"})
    pruefe(r.get("code") == "aktion_unbekannt", "unbekannte Aktion mit Kennung – %s" % r.get("code"))
    konf_setzen("MAIL_QUELLEN=aide\n")
    pruefe(mm.test().get("code") == "kein_empfaenger", "Test ohne Empfaenger: Kennung kein_empfaenger")
    # main.py: Werte der Sicherheitsmeldungen sind Kennungen, keine deutschen Saetze
    hm_baum = ast.parse((REPO / "backend/main.py").read_text())
    werte_main = [(k_.arg, k_.value) for c in ast.walk(hm_baum) if isinstance(c, ast.Call)
                  and getattr(c.func, "id", "") == "_mail_sicherheit" for k_ in c.keywords]
    kanaele = [v.value for a_, v in werte_main if a_ == "kanal" and isinstance(v, ast.Constant)]
    pruefe(werte_main and kanaele and all(_re.match(r"^[a-z_]+$", k_) for k_ in kanaele),
           "main.py: kanal ist eine Kennung (%s)" % kanaele)
    pruefe(not any(isinstance(v, (ast.BinOp, ast.JoinedStr)) for _, v in werte_main),
           "main.py: kein zusammengesetzter Text in den Feldern (frueher '%s Konten')")
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_SPRACHE=fr\n")
    mm._p(mm.ZUSTAND).unlink(missing_ok=True)
    AUFRUFE.clear()
    mm.sicherheit({"art": "spruehangriff", "kanal": "anmeldung", "konten": "7"})
    t_fr = gesendet()[0]["eingabe"] if gesendet() else ""
    pruefe("Canal: Connexion" in t_fr and "Comptes concern" in t_fr and "Anmeldung" not in t_fr,
           "Sicherheitsmail FR: Kanal und Konten uebersetzt")

    # ── 12. Letzte Mail an die bisherigen Empfaenger (2026-12-22) ────────────
    # Ausschalten/Umleiten bleibt ohne Code, aber die BISHERIGEN Empfaenger
    # erfahren es ueber den BISHERIGEN Weg, BEVOR die Aenderung wirkt.
    print("[12] Letzte Mail an die bisherigen Empfaenger")
    SCHNAPPSCHUSS = []      # broker.conf im Augenblick jedes sendmail-/postqueue-Aufrufs
    QUEUE = {"zeilen": ""}  # Antwort von postqueue -j
    SENDMAIL_RC = {"rc": 0}

    def lauf_abschied(befehl, timeout=60, eingabe=None, umgebung=None):
        if befehl[0] in (mm.SENDMAIL, "postqueue"):
            SCHNAPPSCHUSS.append((befehl[0], mm._p(mm.BROKER_CONF).read_text(encoding="utf-8")))
        if befehl[0] == mm.SENDMAIL:
            AUFRUFE.append({"befehl": list(befehl), "eingabe": eingabe})
            return Erg(SENDMAIL_RC["rc"], "", "" if SENDMAIL_RC["rc"] == 0 else "relay kaputt")
        if befehl[:2] == ["postqueue", "-j"]:
            return Erg(0, QUEUE["zeilen"])
        return lauf_attrappe(befehl, timeout, eingabe, umgebung)

    mm._lauf = lauf_abschied
    mm.WARTE_RELAY_S = 0

    def koerper(eingabe):
        """Inhalt der Mail DEKODIERT (Umlaute kommen als quoted-printable/base64)."""
        import email
        import email.policy
        try:
            return email.message_from_string(eingabe or "", policy=email.policy.default).get_content()
        except Exception:  # noqa: BLE001
            return ""
    GRUND = ("MAIL_EMPFAENGER=a@beispiel.de,c@beispiel.de\nMAIL_RELAY=relay.beispiel.de:25\n"
             "MAIL_QUELLEN=ueberwachung,aide,sicherheit,system\nMAIL_AKTIV=1\n")

    def neu_start():
        konf_setzen(GRUND)
        mm._p(mm.ZUSTAND).unlink(missing_ok=True)
        AUFRUFE.clear()
        SCHNAPPSCHUSS.clear()
        AUDIT.clear()
        QUEUE["zeilen"] = ""
        SENDMAIL_RC["rc"] = 0

    def speichern(**w):
        args = {"aktion": "speichern", "empfaenger": "a@beispiel.de,c@beispiel.de",
                "relay": "relay.beispiel.de:25", "quellen": list(mm.QUELLEN), "by": "admin"}
        args.update(w)
        return meta.behandeln("broker.mailversand", args, peer="pid=4711 einheit=jarvis.service")

    # Positivkontrolle: das Zeitverhalten der Attrappe sieht den Stand VOR dem Schreiben
    neu_start()
    r = meta.behandeln("broker.mailversand", {"aktion": "aktiv", "an": False, "by": "admin"},
                       peer="pid=4711 einheit=jarvis.service")
    if not (r.get("ok") and "MAIL_AKTIV=0" in mm._p(mm.BROKER_CONF).read_text()):
        abbruch("Ausschalten ueber den Broker-Weg wirkt im Sandkasten nicht: %s" % r)
    pruefe(len(gesendet()) == 1, "Ausschalten: genau eine Mitteilung geht an sendmail")
    m = gesendet()[0] if gesendet() else {"befehl": [], "eingabe": ""}
    pruefe(m["befehl"][-2:] == ["a@beispiel.de", "c@beispiel.de"] and "--" in m["befehl"],
           "Ausschalten: Mitteilung an ALLE bisherigen Empfaenger (hinter '--')")
    pruefe(any(b == mm.SENDMAIL and "MAIL_AKTIV=1" in k for b, k in SCHNAPPSCHUSS),
           "Ausschalten: die Mitteilung geht hinaus, BEVOR MAIL_AKTIV=0 in broker.conf steht")
    pruefe("Versand ausgeschaltet" in koerper(m["eingabe"]) and "admin" in koerper(m["eingabe"]),
           "Ausschalten: Mitteilung nennt die Aenderung und den angegebenen Namen")
    pruefe("einheit=jarvis.service" in koerper(m["eingabe"]), "Ausschalten: Mitteilung nennt den Aufrufer (Herkunft vom Broker)")
    pruefe("X-Jarvis-Quelle: aenderung" in m["eingabe"], "Mitteilung als eigene Art gekennzeichnet")
    pruefe(isinstance(r.get("abschied"), dict) and r["abschied"].get("ok") is True
           and r["abschied"].get("code") == "abschied_gesendet", "Antwort traegt das Ergebnis der Mitteilung")
    pruefe(any("abschied_gesendet" in str(kw.get("detail", "")) for _, kw in AUDIT),
           "Audit nennt das Ergebnis der Mitteilung")

    # Einschalten und Speichern ohne Aenderung: keine Mitteilung
    AUFRUFE.clear()
    r = meta.behandeln("broker.mailversand", {"aktion": "aktiv", "an": True, "by": "admin"})
    pruefe(r.get("ok") and not gesendet() and "abschied" not in r, "Einschalten: keine Mitteilung")
    neu_start()
    r = speichern()
    pruefe(r.get("ok") and not gesendet() and "abschied" not in r, "Speichern ohne Aenderung: keine Mitteilung")
    r = speichern(absender="meldung@beispiel.de", betreff="[X]", empfaenger="C@beispiel.de, a@beispiel.de")
    pruefe(r.get("ok") and not gesendet(),
           "Absender/Betreff/Reihenfolge und Gross-/Kleinschreibung der Empfaenger: keine Mitteilung")

    # Empfaenger umleiten
    neu_start()
    r = speichern(empfaenger="angreifer@beispiel.de")
    m = gesendet()[0] if gesendet() else {"befehl": [], "eingabe": ""}
    pruefe(len(gesendet()) == 1 and m["befehl"][-2:] == ["a@beispiel.de", "c@beispiel.de"]
           and "angreifer@beispiel.de" not in m["befehl"], "Umleiten: Mitteilung an die BISHERIGEN, nicht die neuen")
    pruefe("angreifer@beispiel.de" in koerper(m["eingabe"]) and "a@beispiel.de, c@beispiel.de" in koerper(m["eingabe"]),
           "Umleiten: Mitteilung nennt alt und neu")
    pruefe(any(b == mm.SENDMAIL and "MAIL_EMPFAENGER=a@beispiel.de,c@beispiel.de" in k for b, k in SCHNAPPSCHUSS),
           "Umleiten: Mitteilung geht hinaus, BEVOR die neuen Empfaenger gespeichert sind")
    pruefe(r.get("ok") and mm.konf()["empfaenger"] == ["angreifer@beispiel.de"], "Umleiten: Aenderung wirkt danach")

    # Alle Empfaenger entfernen
    neu_start()
    r = speichern(empfaenger="")
    pruefe(len(gesendet()) == 1 and r.get("ok") and mm.konf()["empfaenger"] == [],
           "Empfaenger leeren: Mitteilung, dann gespeichert")

    # Meldungsart abwaehlen
    neu_start()
    r = speichern(quellen=["ueberwachung", "system"])
    m = gesendet()[0] if gesendet() else {"befehl": [], "eingabe": ""}
    pruefe(len(gesendet()) == 1 and "Integritätsprüfung (AIDE)" in koerper(m["eingabe"])
           and "Sicherheitsverletzung" in koerper(m["eingabe"]), "Meldungsart abwaehlen: Mitteilung nennt die abgewaehlten Arten")
    # Die Mitteilung haengt NICHT an den Quellen: auch ohne aide/sicherheit geht sie
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\nMAIL_QUELLEN=system\n")
    AUFRUFE.clear()
    speichern(empfaenger="a@beispiel.de", quellen=[])
    pruefe(len(gesendet()) == 1, "Mitteilung geht auch, wenn nur noch eine Art an war (eigene Art, keine Quelle)")

    # Relay wechseln: warten, bis die Mitteilung die Warteschlange verlassen hat
    neu_start()
    r = speichern(relay="boese.beispiel.de")
    pruefe(any(b == "postqueue" and "MAIL_RELAY=relay.beispiel.de:25" in k for b, k in SCHNAPPSCHUSS),
           "Relay-Wechsel: Warteschlange wird VOR dem Schreiben des neuen Relays geprueft")
    pruefe(r.get("ok") and r.get("abschied", {}).get("zugestellt") is True and r["abschied"].get("ok") is True,
           "Relay-Wechsel: Mitteilung hat die Warteschlange verlassen -> zugestellt")
    pruefe("boese.beispiel.de:25" in koerper(gesendet()[0]["eingabe"] if gesendet() else ""),
           "Relay-Wechsel: Mitteilung nennt das neue Relay")
    neu_start()
    QUEUE["zeilen"] = json.dumps({"queue_id": "ABC", "sender": "jarvis@probe.beispiel.de",
                                  "arrival_time": int(__import__("time").time()) + 1,
                                  "recipients": [{"address": "a@beispiel.de"}, {"address": "c@beispiel.de"}]}) + "\n"
    r = speichern(relay="boese.beispiel.de")
    pruefe(r.get("ok") and r.get("abschied", {}).get("code") == "abschied_wartet"
           and r["abschied"].get("ok") is False and mm.konf()["relay"] == "boese.beispiel.de:25",
           "Relay-Wechsel, Mitteilung haengt noch: Aenderung wirkt, Antwort meldet abschied_wartet")
    neu_start()
    QUEUE["zeilen"] = json.dumps({"queue_id": "ALT", "sender": "jarvis@probe.beispiel.de", "arrival_time": 1000,
                                  "recipients": [{"address": "a@beispiel.de"}, {"address": "c@beispiel.de"}]}) + "\n"
    r = speichern(relay="boese.beispiel.de")
    pruefe(r.get("abschied", {}).get("zugestellt") is True, "Relay-Wechsel: eine AELTERE Nachricht in der Warteschlange zaehlt nicht")

    # Mitteilung scheitert: Aenderung wirkt trotzdem (sonst nie reparierbar), Antwort sagt es
    neu_start()
    SENDMAIL_RC["rc"] = 75
    r = speichern(empfaenger="b@beispiel.de")
    pruefe(r.get("ok") and mm.konf()["empfaenger"] == ["b@beispiel.de"]
           and r.get("abschied", {}).get("code") == "abschied_fehler" and r["abschied"].get("ok") is False,
           "Mitteilung scheitert: Aenderung wirkt, Antwort meldet abschied_fehler")
    pruefe(any("abschied_fehler" in str(kw.get("detail", "")) for _, kw in AUDIT), "… und das Audit auch")

    # Wer bisher nichts bekam, wird nicht benachrichtigt
    for text, grund in (("Versand schon aus", GRUND.replace("MAIL_AKTIV=1", "MAIL_AKTIV=0")),
                        ("kein Empfaenger", "MAIL_EMPFAENGER=\n")):
        konf_setzen(grund)
        AUFRUFE.clear()
        r = speichern(empfaenger="b@beispiel.de")
        pruefe(r.get("ok") and not gesendet(), "%s: keine Mitteilung" % text)

    # Drosselung: darueber wird ABGEWIESEN, nicht still durchgelassen
    neu_start()
    for i in range(mm.GRENZE_AENDERUNG):
        speichern(empfaenger="x%d@beispiel.de" % i)
        konf_setzen(GRUND)
    n_vorher = len(gesendet())
    vorher = mm._p(mm.BROKER_CONF).read_text()
    r = meta.behandeln("broker.mailversand", {"aktion": "aktiv", "an": False, "by": "admin"})
    pruefe(n_vorher == mm.GRENZE_AENDERUNG, "Drosselung: bis zur Grenze geht je Aenderung eine Mitteilung")
    pruefe(not r.get("ok") and r.get("code") == "aenderung_gedrosselt"
           and mm._p(mm.BROKER_CONF).read_text() == vorher and len(gesendet()) == n_vorher,
           "Drosselung: darueber Ausschalten ABGEWIESEN, broker.conf unveraendert")
    r = speichern(empfaenger="angreifer@beispiel.de")
    pruefe(not r.get("ok") and mm._p(mm.BROKER_CONF).read_text() == vorher,
           "Drosselung: darueber auch Umleiten abgewiesen")
    pruefe(any(a[3] == "abgewiesen" for a, _ in AUDIT if len(a) > 3), "Drosselung: Abweisung im Audit")

    # Oberflaeche und Endpunkt reichen das Ergebnis durch
    mainsrc = (REPO / "backend" / "main.py").read_text(encoding="utf-8")
    ep = mainsrc.split("async def broker_mailversand(request", 1)
    ep = ep[1].split("\n@app.", 1)[0] if len(ep) == 2 else ""
    pruefe('"abschied": res.get("abschied")' in ep, "Endpunkt reicht das Ergebnis der Mitteilung durch")
    i18n = (REPO / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
    fehlt = [k for k in ("mvm.aenderung_betreff", "mvm.aenderung_text", "mvm.aenderung_aus", "mvm.aenderung_empfaenger",
                         "mvm.aenderung_relay", "mvm.aenderung_quellen", "mvm.aenderung_hinweis", "mvm.q_aenderung",
                         "mv.m_aenderung_gedrosselt", "mv.abschied_ok", "mv.abschied_fehler", "mv.abschied_wartet")
             if i18n.count("'%s'" % k) != 2]
    pruefe(not fehlt, "Texte in DE und EN (%s)" % (", ".join(fehlt) or "alle da"))
    mm._lauf = lauf_attrappe
    konf_setzen("MAIL_EMPFAENGER=a@beispiel.de\n")

    # ── 9. Ausrollen auf andere Server ohne Handarbeit ───────────────────────
    print("[9] Automatik")
    start = (REPO / "start_jarvis_root.sh").read_text()
    m6j = start.split("# 6j. E-Mail-Versand sicherstellen", 1)
    block = m6j[1].split("\n# 6", 1)[0] if len(m6j) == 2 else ""
    pruefe(bool(block), "start_jarvis_root.sh hat den Schritt 6j")
    pruefe('MAIL_PROG="$CODE_DIR/backend/mail_meldung.py"' in block,
           "6j ruft das Modul aus der root-eigenen Kopie ($CODE_DIR), nicht aus /opt/jarvis")
    pruefe("MAIL_AKTION=--anwenden; else MAIL_AKTION=--einrichten" in block,
           "6j: vorhanden -> anwenden, fehlt -> einrichten")
    pruefe(block.rstrip().endswith(") &\nfi"), "6j laeuft im Hintergrund (haelt den Broker-Start nicht auf)")
    pruefe("JARVIS_MAILVERSAND_AUTO" in block, "6j abschaltbar")
    um = ast.parse((REPO / "backend/update_manager.py").read_text())
    pf = next((n.value for n in ast.walk(um) if isinstance(n, ast.Assign)
               and any(getattr(t, "id", "") == "_BROKER_PFADE" for t in n.targets)), None)
    werte = {e.value for e in getattr(pf, "elts", []) if isinstance(e, ast.Constant)}
    fehlt = {"backend/mail_meldung.py", "backend/ueberwachung.py", "backend/aide_abgleich.py",
             "start_jarvis_root.sh", "backend/broker/", "frontend/js/i18n.js", "frontend/js/i18n_fr.js",
             "frontend/js/i18n_nl.js"} - werte
    pruefe(not fehlt, "Update startet den Broker bei Aenderung der root-Module neu (%s)" % (", ".join(sorted(fehlt)) or "alle da"))
    # Installer-Wechsel (0c): sonst kaemen neue mitkopierte Dateien (i18n)
    # erst beim UEBERNAECHSTEN Broker-Neustart an – auf DEV nachgestellt.
    m0c = start.split("# 0c. Installer-Wechsel nachholen", 1)
    b0c = m0c[1].split("\n# 0b.", 1)[0] if len(m0c) == 2 else ""
    pruefe(bool(b0c) and start.index("# 0c.") < start.index("# 0b."), "Startschritt 0c steht vor dem Rest des Starts")
    pruefe('[ "${JARVIS_BROKER_NACHINSTALL:-0}" != "1" ]' in b0c and "export JARVIS_BROKER_NACHINSTALL=1" in b0c,
           "0c laeuft hoechstens einmal (Schleifensperre)")
    pruefe('bash "$BROKER_INSTALL_DIR/$INSTALLER_REL"' in b0c and '.get("installer","")' in b0c,
           "0c vergleicht den Vermerk im STAND mit dem Installer DER KOPIE und ruft diesen")
    pruefe('"installer": installer' in bi and 'd["installer"] = sha' in bi,
           "Installer vermerkt sich im STAND – auch wenn der Inhalt gleich bleibt")
    mm.main.__doc__  # noqa: B018
    pruefe("--einrichten" in mm.__doc__ and "--anwenden" in mm.__doc__, "Kommandozeile kennt --einrichten/--anwenden")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\nERGEBNIS: %d OK, %d FAIL" % (OK, FAIL))
sys.exit(1 if FAIL else 0)
