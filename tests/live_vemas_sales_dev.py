#!/usr/bin/env python3
"""Live-Probe (DEV): Sales-Assistent im VEMAS-Bereich gegen den laufenden Dienst.

Misst ohne Modell (Vorgabe):
  - /vemas liefert den Container und bindet vemas_sales.js ein, das Skript wird
    ausgeliefert;
  - GET /api/vemas/sales/katalog: sechs Funktionen, Lead-Felder;
  - Abweisungen VOR jedem Lauf: unbekannte Funktion, fehlender Text, fehlender
    Kunde – jeweils 400 mit dem Grund, und in FR mit dem franzoesischen Satz.
Mit ``--modell`` zusaetzlich ein echter Lead-Lauf (internes Modell, Minuten),
DREIMAL – eine Modellantwort ist erst nach Wiederholung eine Messung.

Positivkontrolle: das Konto hat die VEMAS-Freigabe (/api/me), sonst Exit 2.
Schreibt nichts: weder Einstellungen noch Skill-Zustand werden angefasst.

    bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python tests/live_vemas_sales_dev.py <konto> [--modell]
"""
import json
import sys
import time
import urllib3

sys.path.insert(0, "/opt/jarvis")
import requests  # noqa: E402

urllib3.disable_warnings()
from backend import main as M  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
if not args:
    print("ABBRUCH: Konto als erstes Argument angeben")
    sys.exit(2)
BENUTZER, MODELL = args[0], "--modell" in sys.argv
BASIS = "https://127.0.0.1"
S = requests.Session()
S.verify = False
S.headers["Authorization"] = "Bearer " + M.generate_token(BENUTZER)
ok = fail = 0


def check(cond, name, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  OK   " + name)
    else:
        fail += 1
        print("  FAIL " + name + (" – " + str(detail)[:300] if detail else ""))


me = S.get(BASIS + "/api/me", timeout=20)
if me.status_code != 200 or not (me.json().get("permissions") or {}).get("vemas"):
    print(f"ABBRUCH: {BENUTZER} hat keine VEMAS-Freigabe (HTTP {me.status_code})")
    sys.exit(2)

print("\n1. Seite und Skript")
html = S.get(BASIS + "/vemas", timeout=20).text
check('id="vm-sect-sales"' in html and "/static/js/vemas_sales.js?v=" in html, "/vemas: Container + Skript")
js = S.get(BASIS + "/static/js/vemas_sales.js?v=1", timeout=20)
check(js.status_code == 200 and "LEAD_FELDER" in js.text, "vemas_sales.js wird ausgeliefert", js.status_code)

print("\n2. Katalog")
k = S.get(BASIS + "/api/vemas/sales/katalog?lang=de", timeout=20)
kj = k.json() if k.status_code == 200 else {}
check(len(kj.get("funktionen") or []) == 6, "sechs Funktionen", k.status_code)
check("kunde" in (kj.get("lead_felder") or []), "Lead-Felder im Katalog")

print("\n3. Abweisungen vor dem Lauf")
for body, satz in (({"funktion": "gibtsnicht"}, "Unbekannte Funktion des Sales-Assistenten."),
                   ({"funktion": "lead"}, "Bitte einen Text eingeben."),
                   ({"funktion": "white_space"}, "Bitte einen Kunden angeben."),
                   ({"funktion": "zusammenfassung"}, "Bitte einen Kunden oder einen Text angeben.")):
    t0 = time.time()
    r = S.post(BASIS + "/api/vemas/sales", json=body, timeout=30)
    check(r.status_code == 400 and (r.json() or {}).get("error") == satz and time.time() - t0 < 5,
          f"{body['funktion']}: 400 „{satz}“ ohne Lauf", f"{r.status_code} {r.text[:200]}")
r = S.post(BASIS + "/api/vemas/sales", json={"funktion": "lead"}, cookies={"jarvis_lang": "fr"}, timeout=30)
check(r.status_code == 400 and (r.json() or {}).get("error") == "Veuillez saisir un texte.",
      "FR: Grund auf Franzoesisch", r.text[:200])

if MODELL:
    print("\n4. Echter Lead-Lauf (internes Modell, dreimal)")
    notiz = ("Telefonat heute mit der Laborleitung von Contoso: Interesse an der digitalen "
             "Archivierung und an der Befundung, Budget etwa 50.000 Euro, Angebot bis Ende Januar.")
    for n in range(1, 4):
        t0 = time.time()
        r = S.post(BASIS + "/api/vemas/sales", json={"funktion": "lead", "text": notiz, "lang": "de"},
                   timeout=900)
        d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        dauer = time.time() - t0
        if d.get("configured") is False:
            # Ohne VEMAS-Anbindung gibt es keinen Lauf – "konnte nicht messen", kein Befund.
            print("ABBRUCH: VEMAS ist auf diesem Server nicht konfiguriert – Modelllauf nicht messbar")
            sys.exit(2)
        if d.get("kein_internes"):
            check(False, f"Lauf {n}: internes Modell verfuegbar", d.get("error"))
            break
        lead = d.get("lead") or {}
        check(r.status_code == 200 and d.get("ok"), f"Lauf {n}: Antwort ok ({dauer:.0f} s)", r.text[:300])
        check("[[LEAD" not in (d.get("answer") or ""), f"Lauf {n}: kein Lead-Block im Antworttext")
        print("       Lead:", json.dumps(lead, ensure_ascii=False)[:400] if lead else "—")
        check(bool(lead) and "contoso" in (lead.get("kunde") or "").lower(), f"Lauf {n}: Lead mit Kunde erkannt",
              (d.get("answer") or "")[:300])

print(f"\nERGEBNIS: {ok} OK, {fail} FAIL")
sys.exit(1 if fail else 0)
