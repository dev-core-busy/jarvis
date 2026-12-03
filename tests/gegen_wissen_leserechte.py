#!/usr/bin/env python3
"""Gegenproben zu tests/test_wissen_leserechte.py (Leserechte je Wissensgruppe).

Jede Probe dreht GENAU EINE Zusage zurueck und misst, ob der Waechter das
meldet. Eine Probe, die nicht beisst, ist ein Testmangel – kein Beweis.

Regeln aus dem Register als CODE: jede angefasste Datei steht in der
Sicherung (sonst Exit 2), eine Laufmarke nimmt den Rueckstand eines
abgeschossenen Laufs beim naechsten Start zurueck, ein gruener Basislauf ist
Bedingung. NICHT unter ``timeout`` starten – SIGTERM ohne finally liesse eine
Sabotage im Arbeitsbaum liegen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import atexit
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ABL = Path.home() / ".gegen-wissen-leserechte"
MARKE = ABL / "LAUF"
# Ablage nach geordnetem Ende abraeumen (tests/lib/gegen_ablage.py) - VOR jedem
# atexit.register dieses Skripts, damit es als Letztes laeuft (atexit: LIFO).
import gegen_ablage  # noqa: E402
gegen_ablage.abraeumen_bei_ende(ABL, marke=MARKE)

WR = "backend/wissen_rechte.py"
KG = "backend/knowledge_groups.py"
MAIN = "backend/main.py"
SBX = "backend/sandbox.py"
KN = "backend/tools/knowledge.py"
LT = "backend/lauf_tmp.py"
AG = "backend/agent.py"
FS = "backend/tools/filesystem.py"
UPDM = "backend/update_manager.py"
DATEIEN = [WR, KG, MAIN, SBX, KN, LT, AG, FS, UPDM]

PY = str(ROOT / "venv" / "bin" / "python") if (ROOT / "venv" / "bin" / "python").exists() else sys.executable
W = [PY, str(ROOT / "tests" / "test_wissen_leserechte.py")]
UMG = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def sichern() -> None:
    ABL.mkdir(parents=True, exist_ok=True)
    for rel in DATEIEN:
        shutil.copy2(ROOT / rel, ABL / rel.replace("/", "__"))
    MARKE.write_text("laeuft\n", encoding="utf-8")


def zurueck() -> None:
    for rel in DATEIEN:
        q = ABL / rel.replace("/", "__")
        if q.is_file():
            shutil.copy2(q, ROOT / rel)


def aufraeumen() -> None:
    zurueck()
    if MARKE.exists():
        MARKE.unlink()


if MARKE.exists():
    print("⚠ Rueckstand eines frueheren Laufs gefunden – wird zurueckgenommen.")
    zurueck()
    MARKE.unlink()


def lauf(cmd) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=300, env=UMG)
    return p.returncode, p.stdout + p.stderr


def bewerte(cmd) -> tuple[bool, str]:
    rc, aus = lauf(cmd)
    bilanz = [z for z in aus.splitlines() if "Ergebnis:" in z]
    if not bilanz:
        # Ein Abbruch ohne Bilanz ist KEIN Biss – er waere von "nicht gelaufen"
        # nicht zu unterscheiden (Register).
        return False, f"ABGEBROCHEN ohne Bilanz (rc={rc})"
    fails = sum(1 for z in aus.splitlines() if "✗" in z)
    return (rc == 1 and fails > 0), f"{bilanz[-1].strip()}"


PROBEN = [
    # (Name, Datei, alt, neu)
    ("Admin hat nicht mehr automatisch rw", WR,
     "    if admin:\n        return RW\n    plain = _n(user)",
     "    plain = _n(user)"),
    ("'alle Angemeldeten' greift bei jedem wahren Wert", WR,
     'if gruppe.get("readers_alle") is True:', 'if gruppe.get("readers_alle"):'),
    ("Nicht-Admin ohne Filter bekommt 'kein Filter' (= alles)", WR,
     "    if gewaehlt is None:\n        return sorted(erlaubt)",
     "    if gewaehlt is None:\n        return None"),
    ("Auswahl wird nicht auf lesbare Gruppen geschnitten", WR,
     'return [g for g in gewaehlt if isinstance(g, str) and g in erlaubt]',
     'return [g for g in gewaehlt if isinstance(g, str)]'),
    ("Ungruppiertes fuer jeden lesbar", WR,
     "return bool(gids) and bool(set(gids) & set(lesbar))",
     "return (not gids) or bool(set(gids) & set(lesbar))"),
    ("Fehler beim Ermitteln gibt ALLES frei (fail-open)", WR,
     "        print(f\"[wissen_rechte] Leserechte fuer {user!r} nicht ermittelbar: {e}\", flush=True)\n        return set()",
     "        print(f\"[wissen_rechte] Leserechte fuer {user!r} nicht ermittelbar: {e}\", flush=True)\n        return ALLES"),
    ("leere Lesemenge filtert nicht (filter_paths_by_groups([]) = alles)", WR,
     "    if not lesbar:\n        return []\n    try:\n        from backend import knowledge_groups as kg\n        return kg.filter_paths_by_groups",
     "    try:\n        from backend import knowledge_groups as kg\n        return kg.filter_paths_by_groups"),
    ("Cache ohne Inode (nur mtime + Groesse)", WR,
     "schluessel = (str(kg.MANIFEST_PATH), st.st_ino, st.st_mtime_ns, st.st_size)",
     "schluessel = (str(kg.MANIFEST_PATH), st.st_mtime_ns, st.st_size)"),
    ("Umstieg laeuft bei jedem Start erneut", KG,
     "        if data.get(RECHTE_STAND, 0) >= RECHTE_STAND_LESERECHTE:\n            return False\n        for g",
     "        for g"),
    ("neue Gruppe liest jeder", KG,
     '"order": order,\n                 "readers_alle": False}',
     '"order": order,\n                 "readers_alle": True}'),
    ("globale Editoren duerfen wieder alles", MAIN,
     "    return _user_is_admin(user)\n\n\ndef _may_use_profile",
     "    return _user_is_admin(user) or user in str(config.get_setting(\"ad_knowledge_editors\", \"\"))\n\n\ndef _may_use_profile"),
    ("Einstellungen werden VOR dem Manifest geleert", MAIN,
     "    jetzt = kg.rechte_migrieren(konten, gruppen)\n    if konten or gruppen:\n        if not kg.rechte_umgestellt():\n            return \"Manifest nicht umgestellt – globale Editoren bleiben eingetragen\"\n        config.save_setting(\"ad_knowledge_editors\", \"\")\n        config.save_setting(\"ad_knowledge_editors_group\", \"\")\n",
     "    if konten or gruppen:\n        config.save_setting(\"ad_knowledge_editors\", \"\")\n        config.save_setting(\"ad_knowledge_editors_group\", \"\")\n    jetzt = kg.rechte_migrieren(konten, gruppen)\n    if konten or gruppen:\n"),
    ("Gruppenliste nicht nach Leserecht geschnitten", MAIN,
     '        if isinstance(g, dict) and g.get("id") in rechte:\n            gruppen.append({**g, "recht": rechte[g["id"]]})',
     '        if isinstance(g, dict):\n            gruppen.append({**g, "recht": rechte.get(g["id"], "r")})'),
    ("Ungruppiert-Zahl bleibt fuer Nicht-Admins", MAIN,
     '    if not admin:\n        out["ungrouped_count"] = None\n',
     ''),
    ("Nicht-Admin darf Berechtigungsfelder setzen", MAIN,
     '        if neu is None or neu == "" or neu is False:\n            continue\n        if str(neu).strip()',
     '        if True:\n            continue\n        if str(neu).strip()'),
    ("file_read prueft das Leserecht nicht", MAIN,
     "    if not _liegt_unter(resolved, LEARNED_DIR) and not await asyncio.to_thread(\n"
     "            _wissen_rechte.darf_pfad_lesen, user, str(resolved)):\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    if not resolved.is_file():\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    try:\n        content = resolved.read_text",
     "    if not resolved.is_file():\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    try:\n        content = resolved.read_text"),
    ("file_raw prueft das Leserecht nicht", MAIN,
     "    if not _liegt_unter(resolved, LEARNED_DIR) and not await asyncio.to_thread(\n"
     "            _wissen_rechte.darf_pfad_lesen, user, str(resolved)):\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    if not resolved.is_file():\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    # inline fuer",
     "    if not resolved.is_file():\n"
     "        return JSONResponse({\"error\": \"Datei nicht gefunden\"}, status_code=404)\n"
     "    # inline fuer"),
    ("Inhaltssuche ungefiltert", MAIN,
     "        files = await asyncio.to_thread(_wissen_rechte.pfade_filtern, user, files)\n", ""),
    ("Liste der ungruppierten Dateien fuer jeden", MAIN,
     "async def knowledge_groups_ungrouped(user: str = Depends(require_knowledge_editor)):",
     "async def knowledge_groups_ungrouped(user: str = Depends(require_auth)):"),
    ("Support-Suche ohne Leser", MAIN,
     'groups=kb_groups or None, leser=user)', 'groups=kb_groups or None)'),
    ("Dateiwerkzeug liest fremde Wissensdateien", SBX,
     "    if _under(rp, WISSEN_ROOTS) and not rp.is_dir() and not wissen_datei_lesbar(rp, benutzer):",
     "    if False:"),
    ("Auflistung zeigt fremde Wissensdateien", SBX,
     "        return wissen_datei_lesbar(ziel, user)\n    return True",
     "        return True\n    return True"),
    ("knowledge_search schneidet nicht (Akteur ignoriert)", KN,
     '    akteur = (leser or "").strip() or _sbx.tool_user()\n    if not akteur:',
     '    akteur = (leser or "").strip() or _sbx.tool_user()\n    if True:'),
    ("knowledge_search ruft den Schnitt nicht mehr", KN,
     '        kb_groups, _kein_recht = _leser_auswahl(kb_groups, str(kwargs.get("_kb_leser") or ""))\n',
     "        _kein_recht = False\n"),
    ("rag_search schneidet nicht", KN,
     "    groups = _wr.wirksame_auswahl(_wr.lesbare_gruppen(leser), groups)\n", ""),
    ("rag_search-Nachfilter fail-open", KN,
     "            print(f\"[knowledge] Gruppen-Nachfilter fehlgeschlagen – keine Treffer: {e}\",\n                  flush=True)\n            results = []",
     "            print(f\"[knowledge] Gruppen-Nachfilter fehlgeschlagen – keine Treffer: {e}\",\n                  flush=True)\n            results = results[:max_results]"),
    ("Shell bindet die Wissensorte wieder ein", LT,
     "WISSEN_ORTE: tuple = ()",
     'WISSEN_ORTE: tuple = ("/mnt/rag", str(PROJECT_ROOT / "data" / "rag"))'),
    ("Kopieren prueft das Ziel nicht", AG,
     '                    if _ok and str(args.get("action", "")).lower() == "copy":\n'
     '                        _ok, _why = _sbx.authorize_fs("write", str(exec_args.get("target", "")),\n'
     '                                                      username=_fs_akteur)\n',
     ""),
    ("Kopierziel wird nicht ins Lauf-Verzeichnis uebersetzt", AG,
     '                for feld in ("path", "target"):', '                for feld in ("path",):'),
    ("Wissen-Admin ohne Erhoehung an der Kennung (Abruf-Schluessel genuegt)", MAIN,
     "        if not kx[1] or not _sitzung.erhoeht_kennung(hk[2]):",
     "        if not kx[1]:"),
    ("Wissen-Admin ohne Sitzungskontext = Konto (Cron sieht alles)", MAIN,
     "        if not u or kx is None or hk is None or kx[0] != u or hk[0] != u:\n            return False",
     "        if kx is None or hk is None:\n            return bool(_user_is_admin(user))\n        if not u or kx[0] != u or hk[0] != u:\n            return False"),
    ("Rechtemodul fragt wieder _user_is_admin", MAIN,
     "    ist_admin=lambda u: _wissen_admin(u),", "    ist_admin=lambda u: _user_is_admin(u),"),
    ("Gruppenliste entscheidet Ungruppiert per _may_edit_knowledge", MAIN,
     "        admin = _wissen_rechte.ist_admin(user)", "        admin = _may_edit_knowledge(user)"),
    ("Dispatch reicht den Benutzer nicht an die Suche", AG,
     "                exec_args['_kb_leser'] = getattr(self, '_current_username', '') or ''\n", ""),
    ("Schnitt ignoriert den Benutzer (privilegiert = alles)", KN,
     '    akteur = (leser or "").strip() or _sbx.tool_user()', "    akteur = _sbx.tool_user()"),
    ("lauf_tmp.py loest keinen Broker-Neustart aus (Ableitung ignoriert)", UPDM,
     "        return _BROKER_PFADE + tuple(sorted(_broker_module()))",
     "        return _BROKER_PFADE"),
    ("copy ohne Groessendeckel", FS,
     "                if p.stat().st_size > self.KOPIE_MAX_BYTES:",
     "                if False:"),
]

# ── Regel: jede angefasste Datei ist gesichert ──────────────────────────────
fehlt = {rel for _, rel, *_ in PROBEN} - set(DATEIEN)
if fehlt:
    print(f"\033[31mABBRUCH:\033[0m nicht gesicherte Dateien in den Proben: {sorted(fehlt)}")
    sys.exit(2)

sichern()
atexit.register(aufraeumen)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

print("\033[1mBasislauf\033[0m")
rc, aus = lauf(W)
bil = [z for z in aus.splitlines() if "Ergebnis:" in z]
print(f"  test_wissen_leserechte: {bil[-1].strip() if bil else 'KEINE BILANZ'}")
if rc != 0 or not bil:
    print("\033[31mABBRUCH:\033[0m Basis nicht gruen – Gegenproben waeren nicht deutbar")
    sys.exit(2)

print(f"\n\033[1m{len(PROBEN)} Gegenproben\033[0m")
beissen, stumm = 0, []
for name, rel, alt, neu in PROBEN:
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    if s.count(alt) != 1:
        print(f"  \033[33m⚠\033[0m {name}: SABOTAGE TRIFFT NICHT ({s.count(alt)}x) – Probe unbrauchbar")
        stumm.append(name + " (trifft nicht)")
        continue
    p.write_text(s.replace(alt, neu, 1), encoding="utf-8")
    try:
        gemeldet, info = bewerte(W)
    finally:
        zurueck()
    if gemeldet:
        beissen += 1
        print(f"  \033[32m✓\033[0m {name} → {info}")
    else:
        stumm.append(name)
        print(f"  \033[31m✗\033[0m {name} → BEISST NICHT ({info})")

abweichend = [rel for rel in DATEIEN
              if (ROOT / rel).read_bytes() != (ABL / rel.replace("/", "__")).read_bytes()]
print(f"\n\033[1mErgebnis: {beissen}/{len(PROBEN)} Proben beissen\033[0m")
print(f"Arbeitsbaum wiederhergestellt: {'ja' if not abweichend else 'NEIN – ' + str(abweichend)}")
if stumm:
    print("Stumm: " + "; ".join(stumm))
sys.exit(1 if (stumm or abweichend) else 0)
