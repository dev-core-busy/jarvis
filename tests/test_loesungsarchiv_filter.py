#!/usr/bin/env python3
"""Waechter: der Datenschutz-Filter des Loesungsarchivs (2026-12-02).

Zwei Richtungen, beide gleich wichtig: was WEG muss (Muss-treffen) und was
BLEIBEN muss (Muss-frei). Die Muss-frei-Faelle sind die Fehlalarme, die am
Bestand von ECHT gemessen wurden (Abrechnungsziffern, Versionsnummern, "PIN" in
"Mapping", Titel ohne Namen) – ohne sie zerstoert eine Lockerung die Loesungen,
und niemand merkt es. Alle Namen und Rechner sind erfunden.

Aufruf: python3 tests/test_loesungsarchiv_filter.py   (Exit 0 = gruen)
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import loesungsarchiv_filter as f  # noqa: E402

OK = FAIL = 0


def check(text, bedingung, info=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  ✓ {text}")
    else:
        FAIL += 1
        print(f"  ✗ {text}  [{info}]")


def treffer(art, text, weg, bleibt=()):
    neu, funde = f.saeubern(text)
    check(f"{art}: {text[:62]}", funde.get(art, 0) > 0 and not any(w in neu for w in weg)
          and all(b in neu for b in bleibt), f"{funde} {neu!r}")


def frei(text, namen=None):
    neu, funde = f.saeubern(text, namen)
    check(f"bleibt: {text[:66]}", neu == text and not funde, f"{funde} {neu!r}")


print("1. Personen")
treffer("person", "Rücksprache mit Frau Beispielmann halten.", ["Beispielmann"], ["Frau N. N. halten"])
treffer("person", "Rechte der Ärzte (Dr. Probst-Testfeld, Dr. Wolfgang Musterfeld) anpassen.",
        ["Probst", "Testfeld", "Wolfgang", "Musterfeld"], ["Dr. N. N., Dr. N. N.) anpassen"])
treffer("person", "LKZ (z.B. Dr. Testfeld/Probst) vorbelegt", ["Testfeld", "Probst"], [") vorbelegt"])
treffer("person", "durch Herrn Dr. med. R. Testfeld freigegeben", ["Testfeld", "R."], ["freigegeben"])
treffer("person", "Grad 'hinter Dr. zu Testfeld' anlegen", ["Testfeld"], ["anlegen"])
treffer("person", "Wechsel von Prof. Testfeld zu Prof. Probst", ["Testfeld", "Probst"])
treffer("person", "Dr. Testfeld Befund neu drucken", ["Testfeld"], ["Befund neu drucken"])
treffer("person", "Dr. Testfeld Patient neu anlegen", ["Testfeld"], ["Patient neu anlegen"])
treffer("person", "Termin Dr. Testfeld Herr Probst", ["Testfeld", "Probst"], ["Herr N. N."])
for t in ("Titel 'Prof. Dr.' und 'PD Dr.' werden vertauscht", "Darstellung 'Dr. med. W. Name' prüfen",
          "Dr. Nachname durch Dr. Vorname ersetzen", "z. B. 'Dr. Max Mustermann'",
          "Bei Frauen ab 35 Jahren", "Anrede Herr oder Frau wählen", "Frau N. N. und Dr. N. N."):
    frei(t)

print("2. Namen aus dem Ticket")
n = f.namen_aus(["Testfeld, Rosa", "Emil Probst (extern)", "Support", "", None, "Dr. Ida Koch", "Jira Automation 2"])
check("Anzeigenamen werden zerlegt, Sammelkonten nicht",
      n == [("Rosa", "Testfeld"), ("Emil", "Probst"), ("Ida", "Koch")], n)
neu, fu = f.saeubern("Rosa Testfeld hat es gelöst. Laut Testfeld, Rosa und Kollege Probst: mit Koch klären.", n)
check("voller Name in beiden Schreibweisen und Nachname hinter Bezugswort",
      fu.get("person") == 4 and not any(w in neu for w in ("Testfeld", "Probst", "Koch")), (fu, neu))
frei("Der Koch-Modus bleibt, Koch ist hier ein Programm.", n)
frei("Rosa Testfeld ohne bekannte Namen")

print("3. Einrichtungen")
treffer("einrichtung", "Störung bei LDT-Praxis Testfeld: Abholung", ["Testfeld"], ["LDT-Praxis N. N.: Abholung"])
treffer("einrichtung", "Schulung Praxis Probst/Testfeld", ["Probst", "Testfeld"])
treffer("einrichtung", "am Universitätsklinikum St. Testhausen", ["Testhausen"])
for t in ("Die Praxis Befunde per Post", "LDT Praxis Client neu starten", "Krankenhaus Kostenträger", "Die Praxis kann nicht abholen"):
    frei(t)

print("4. Kontaktdaten")
treffer("mail", "an rosa.testfeld@klinik-testhausen.de senden", ["@", "testfeld"], ["senden"])
treffer("telefon", "Rückruf unter +49 30 1234567 möglich", ["1234567"], ["möglich"])
treffer("telefon", "Mobil 0171 1234567", ["1234567"])
treffer("telefon", "Telefon: 030 / 123456-7", ["123456"], ["Telefon:"])
treffer("kundennummer", "siehe CRM-12345", ["12345"])
for t in ("Auftrag an auftrag@dienstleister.example.org", "Auftrag an auftrag@dienstleister-x.de senden",
          "max@beispiel.de eintragen", "Dienst tomcat@dc.service neu starten",
          "Ziffern 01763/01767 und 01700/01701", "Felder 0224/0227/0228",
          "TypeLib\\{00020905-0000-0000-C000-000000000046}", "Ticket 0171 prüfen"):
    frei(t)

print("5. Netz")
treffer("server", r"Pfad \\srv-testfeld\abrechnung verbinden", ["testfeld"], [r"\\SERVERNAME\abrechnung"])
treffer("server", r"Pfad: \xy-vm-fs77\Software\Patch", ["xy-vm"], [r"\\SERVERNAME\Software\Patch"])
treffer("server", r"Pfad: \fs01.testhausen.local\Daten", ["testhausen"], [r"\Daten"])
treffer("server", "Host app.testhausen.local fehlt im DNS", ["testhausen"])
treffer("ip", "Drucker (172.16.82.35) ansteuern", ["172.16"])
treffer("ip", "Server 10.20.30.40 ist nicht erreichbar", ["10.20"])
for t in (r"UNC-Pfad \\dc-server\Diktate", r"z. B. \\Servername\Freigabe", r"C:\Programme\Test-2\x", r"%TEMP%\Office-16\x",
          "Update auf 10.7.0.1", "von Version 5.0.0.0 auf 5.1.0.0", "Maske 255.255.255.0", "DNS 8.8.8.8 entfernen",
          "Netz 192.168.0.0/16 und 10.0.0.0/8", "Paket gekid-3.1.1.3.bzx", "Host 127.0.0.1"):
    frei(t)

print("6. Kennwörter")
treffer("kennwort", "Benutzer 'x', Passwort ist eine Struktur (z. B. Abc[Jahr]#{Zeichen}).", ["Abc["], ["Benutzer 'x'"])
treffer("kennwort", "Passwort: Sommer2026! eingeben", ["Sommer2026"], ["eingeben"])
treffer("kennwort", "Das Initialkennwort lautet 'test#1234'", ["test#1234"])
treffer("kennwort", "PIN: 123456", ["123456"])
treffer("kennwort", "password=Ab1@cd.org", ["Ab1", "cd.org"])
for t in ("Kürzel oder Passwort ist falsch", "Passwort: <Kennwort>", "gespeichertes Passwort ist ungesetzt",
          "Passwort auf /etc/x.cnf prüfen", "Mapping in der Konfiguration, z.B. !FMT-NAME.P", "Mapping ändern, z.B. !FMT-1.P",
          "sudo ohne Abfrage: NOPASSWD: ALL", "neues Kennwort für den Benutzer (z. B. 'win10')"):
    frei(t)

print("7. Eintrag und Stillstand")
e = {"titel": "Praxis Testfeld gestört", "problem": "Frau Probst meldet", "loesung": "1. Neustart",
     "schlagworte": ["LDT", "Praxis Testfeld"], "zaehler": 3}
fu = f.eintrag_saeubern(e)
check("Titel, Problem und Schlagworte bereinigt, Rest unberührt",
      "Testfeld" not in str(e) and "Probst" not in str(e) and e["loesung"] == "1. Neustart"
      and e["schlagworte"] == ["LDT"] and e["zaehler"] == 3 and fu == {"einrichtung": 2, "person": 1}, (fu, e))
vorher = repr(e)
check("ein zweiter Durchgang findet und ändert nichts", f.eintrag_saeubern(e) == {} and repr(e) == vorher, e)
alle = ("Prof. Testfeld zu Prof. Probst, Praxis Testfeld Auto-Exit, rosa@klinik-x.de, 172.16.1.2, "
        r"\\srv-x1\a, Passwort: Abc#1234, +49 30 1234567, CRM-12345, h.testhausen.local")
eins, _ = f.saeubern(alle)
check("jeder Ersatz ist selbst kein Treffer (sonst schriebe jeder Lauf alle Dateien neu)",
      f.saeubern(eins) == (eins, {}), f.saeubern(eins))
check("Leeres und Fremdtypen werfen nicht", f.saeubern(None) == ("", {}) and f.eintrag_saeubern({}) == {})

import time  # noqa: E402
# P4 (2026-12-07): ``_MAIL_RE`` und der Kennwort-Vorsatz liefen quadratisch
# (6.000 Zeichen "a-" = 0,5 s). Rechenzeit; quadratisch waeren es bei 80.000 Minuten.
for name, t in {"a-": "a-" * 40_000, "a.": "a." * 40_000, "Ab-": "Ab-" * 26_000,
                "1.": "1." * 40_000}.items():
    t0 = time.process_time()
    f.saeubern(t)
    d = time.process_time() - t0
    check(f"saeubern {name!r} x {len(t)}: {d:.2f} s", d < 2, f"{d:.2f}")


# Q14 (2026-12-15): die Titelkette in ``_PERSON_RE`` lief quadratisch (``Dr. `` x 10.000 = 28 s).
# Gemessen wird der FAKTOR bei vierfacher Laenge (linear ~4, quadratisch ~16), je Laenge das
# Minimum aus fuenf Laeufen – keine feste Sekundenzahl.
def _rechenzeit(text):
    beste = None
    for _ in range(5):
        t0 = time.process_time()
        f.saeubern(text)
        d = time.process_time() - t0
        beste = d if beste is None else min(beste, d)
    return max(beste, 1e-4)


for muster in ("Dr. ", "Herr Prof. "):
    kurz_, lang_ = _rechenzeit(muster * 1_500), _rechenzeit(muster * 6_000)
    check(f"Titelkette {muster!r}: vierfache Laenge kostet {lang_ / kurz_:.1f}-fach (hoechstens 8)",
          lang_ / kurz_ < 8, f"{kurz_:.3f} s -> {lang_:.3f} s")
treffer("person", "Bitte Herr Prof. Dr. med. Dr. h. c. PD Beispiel anrufen", ["Beispiel"])
treffer("person", "Bitte Dr. med. dent. rer. nat. h.c. Prof. PD Beispiel anrufen", ["Beispiel"])
# Sechs Titel ohne Stelle, an der der Ausdruck neu ansetzen kann (kein Prof./Dr./PD darin):
# nur diese Kette misst die Deckelung selbst
treffer("person", "Bitte Frau Dipl.-Ing. med. dent. rer. nat. h.c. Beispiel anrufen", ["Beispiel"])
treffer("mail", "Bitte an max.muster@klinik-x.de, danke", ["max.muster@klinik-x.de"])
treffer("kennwort", "Das Admin-Passwort: Abc#1234 gilt", ["Abc#1234"], ["Admin-Passwort"])


print("8. Anonymisierer-Platzhalter, Geheimnisse, Kennnummern (2026-12-09)")
_p, _f = f.saeubern("Kunde «PERSON_1» meldet «GEHEIMNIS_2» und «IBAN_1».")
check("Platzhalter -> neutrale Begriffe (EINWEG)",
      _p == "Kunde N. N. meldet (Kennwort entfernt) und (Kennnummer entfernt)."
      and _f == {"person": 1, "kennwort": 1, "kennnummer": 1}, (_p, _f))
_p, _f = f.saeubern("Kunde «PERSON_1».")
check("kein doppelter Punkt hinter N. N.", _p == "Kunde N. N.", _p)
_p, _ = f.saeubern("PERSON_3 hat EMAIL_1 geschrieben", locker=True)
check("direkt nach dem Modell auch ohne «»", _p == "N. N. hat (E-Mail-Adresse entfernt) geschrieben", _p)
frei("Konfig EMAIL_2 setzen")            # streng: ein nackter Name kann ein Feld sein
treffer("kennnummer", "Erstattung an DE89 3704 0044 0532 0130 00 veranlasst", ["0532 0130"], ["veranlasst"])
treffer("kennwort", "Token: ghp_abcdefghijklmnopqrstuvwxyz0123456789AB", ["ghp_abc"])
treffer("anschrift", "Lieferung an Musterstraße 12, 12345 Musterstadt", ["Musterstraße 12"])
treffer("geburtsdatum", "Patient geb. 01.02.1980 nicht gefunden", ["1980"])
for t in ("Abholpfad 2 prüfen", "Speicherweg 1 einstellen", "Kennwort: [Kennwort entfernt]",
          "Passwort: (Kennwort entfernt)", "token = os.environ"):
    frei(t)
_hinterlegt = "sommerwindabend"          # ohne Ziffer/Zeichen: die Muster allein ließen ihn stehen
def _geheim(text):
    i = text.find(_hinterlegt)
    return [(i, i + len(_hinterlegt), "hinterlegt")] if i >= 0 else []
_p, _f = f.saeubern(f"Anmelden mit {_hinterlegt} am Portal", geheim=_geheim)
check("⚠ hinterlegtes Kennwort (DLP) wird immer ersetzt",
      _hinterlegt not in _p and _f.get("kennwort") == 1 and "am Portal" in _p, (_p, _f))
check("Positivkontrolle: ohne DLP bleibt es (die Muster erkennen es nicht)",
      f.saeubern(f"Anmelden mit {_hinterlegt} am Portal")[0].count(_hinterlegt) == 1)
_p, _f = f.bereiche_ersetzen("Frau N. N. kam", [(5, 10, "PERSON")])
check("ein Treffer in einer eigenen Marke zählt nicht (sonst jeder Lauf 'bereinigt')",
      _p == "Frau N. N. kam" and _f == {}, (_p, _f))
_e8 = {"titel": "x", "problem": "«PERSON_1» ruft an", "loesung": "1. a", "schlagworte": ["«PERSON_1»", "LDT"]}
check("Eintrag: Schlagwort aus einem Platzhalter fällt weg",
      f.eintrag_saeubern(_e8) and _e8["schlagworte"] == ["LDT"] and _e8["problem"] == "N. N. ruft an", _e8)

print(f"\nErgebnis: {OK}/{OK + FAIL}")
sys.exit(1 if FAIL else 0)
