#!/usr/bin/env python3
"""Live-Probe DEV: Zaehler je Freigabe und KI-Analyse des Ausgangsfilters.

Was sie misst (echter Broker, echtes ``ausgang.sh``, echtes internes Modell):
  [0] Status lesbar, Filter geladen.
  [1] Zaehler: fehlen sie (Satz von vor 2026-12-09), wird der UNVERAENDERTE Text
      einmal mit Einmal-Code angewandt. Danach traegt der Status eine Nutzung je
      Zeile, und die Konfiguration ist Byte fuer Byte dieselbe. Steht am Zahnrad
      eine Warnung des Ausgangsfilters, wird NICHT angewandt (das Anwenden setzte
      sie zurueck – ein Zustand, den die Probe nicht wiederherstellen kann): Exit 2.
  [2] ``ausgang_ki.analyse`` ZWEIMAL (eine Modellantwort ist erst nach Wiederholung
      eine Messung): Modell hat geantwortet, jeder Vorschlag traegt ein Risiko,
      gueltige Vorschlaege sind vom Skript geprueft, die Konfiguration ist danach
      unveraendert (die Analyse speichert nie).

Aufruf (root, auf DEV):
    python3 tests/live_mit_brokercode.py tests/live_ausgang_ki_dev.py
Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
"""
import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "lib"))
OK = FAIL = 0


def check(name, bedingung, detail=""):
    global OK, FAIL
    if bedingung:
        OK += 1
        print(f"  OK   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" – {detail}" if detail else ""), flush=True)


def abbruch(grund):
    print(f"ABBRUCH: {grund}", flush=True)
    sys.exit(2)


def md5(t):
    return hashlib.md5(str(t or "").encode()).hexdigest()


async def main():
    from backend import broker_client, ausgang_ki
    import zweifaktor_code

    print("[0] Status")
    st = await broker_client.call("broker.ausgang_status", {"stunden": 24}, user="live-probe", timeout=120)
    if not st.get("ok") or not st.get("konfiguration"):
        abbruch(f"kein Status/keine Konfiguration: {str(st)[:200]}")
    if st.get("geladen") is not True:
        abbruch("Filter auf DEV nicht geladen – nichts zu zaehlen")
    vorher = md5(st.get("text"))
    print(f"  OK   Filter geladen, {len(st.get('freigaben') or [])} Freigaben, Konfiguration {vorher[:8]}")

    print("[1] Zaehler je Freigabe")
    if st.get("zaehler_zur_konf") and st.get("nutzung"):
        print("  OK   Zaehler schon vorhanden – nichts anzuwenden")
    else:
        from backend import ueberwachung
        try:
            z = ueberwachung.lesen()
        except Exception as e:  # noqa: BLE001
            abbruch(f"Zustand der Ueberwachung nicht lesbar ({e}) – ob eine Warnung steht, ist unbekannt")
        if any(b in json.dumps(z, ensure_ascii=False) for b in ueberwachung.AUSGANG_BEFUNDE):
            abbruch("am Zahnrad steht eine Warnung des Ausgangsfilters – Anwenden setzte sie zurueck")
        code = zweifaktor_code.code_quelle(zweifaktor_code.MARKE_IM_BROKER)()
        r = await broker_client.call("broker.ausgang", {"aktion": "speichern", "by": "live-probe",
                                                         "text": st["text"], "nachweis": code},
                                     user="live-probe", timeout=180)
        check("unveraenderter Text angewandt", bool(r.get("ok")), str(r)[:300])
        st = await broker_client.call("broker.ausgang_status", {"stunden": 24}, user="live-probe", timeout=120)
    check("Konfiguration Byte fuer Byte unveraendert", md5(st.get("text")) == vorher)
    check("Zaehler gehoeren zum geladenen Text", st.get("zaehler_zur_konf") is True, str(st.get("zaehler_zur_konf")))
    zeilen = {f["zeile"] for f in (st.get("freigaben") or []) + (st.get("blockaden") or [])}
    gezaehlt = {int(k) for k in (st.get("nutzung") or {})}
    check("jede Freigabe/Blockade hat einen Zaehler", zeilen and zeilen <= gezaehlt, f"ohne: {sorted(zeilen - gezaehlt)}")
    print(f"  ..   Nutzung: {json.dumps({k: v['verbindungen'] for k, v in sorted((st.get('nutzung') or {}).items(), key=lambda x: int(x[0]))})}")

    print("[2] KI-Analyse mit echtem Modell (zweimal)")
    for lauf in (1, 2):
        t0 = time.time()
        erg = await ausgang_ki.analyse("live-probe", "de")
        dauer = time.time() - t0
        check(f"Lauf {lauf}: Analyse ok, Modell hat geantwortet ({dauer:.0f} s)",
              erg.get("ok") and not erg.get("ki_fehler") and dauer > 1,
              f"{erg.get('fehler') or erg.get('ki_fehler')} {erg.get('ki_detail', '')}")
        vs = erg.get("vorschlaege") or []
        check(f"Lauf {lauf}: jeder Vorschlag mit Risiko", all(v.get("risiko") in ausgang_ki.RISIKEN for v in vs))
        if any(v.get("gueltig") for v in vs):
            check(f"Lauf {lauf}: Gesamttext vom Skript beurteilt", erg.get("neu_gueltig") in (True, False))
        print(f"  ..   Modell: {erg.get('modell')}; Befunde: {len(erg.get('befunde') or [])}; "
              f"Vorschlaege: {sum(1 for v in vs if v.get('gueltig'))} gueltig / {len(vs)}; neu_gueltig={erg.get('neu_gueltig')}")
        print(f"  ..   Bewertung: {erg.get('bewertung', '')[:400]}")
        for v in vs:
            print(f"  ..     {v['aktion']:<11} z{v.get('zeile') or '-':<3} {v.get('risiko'):<7} "
                  f"{'ok ' if v.get('gueltig') else 'X ' + str(v.get('fehler'))} {v.get('alt') or ''} -> {v.get('neu') or ''}"
                  f" | {v.get('grund', '')[:120]}")
        for b in erg.get("befunde") or []:
            print(f"  ..     Befund z{b.get('zeile') or '-'} {b['art']} {b.get('wert', '')}")
    st2 = await broker_client.call("broker.ausgang_status", {"stunden": 24}, user="live-probe", timeout=120)
    check("Analyse hat nichts gespeichert", md5(st2.get("text")) == vorher)


asyncio.run(main())
print(f"\nERGEBNIS: {OK} OK, {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
