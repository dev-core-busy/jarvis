#!/usr/bin/env python3
"""Gegenprobe zu tests/test_oidc_anmeldung.py: beisst der Waechter?

Jede Probe dreht EINE Schutzstelle zurueck (Ersetzung ganzer Zeilen), laesst
den Waechter laufen und erwartet mindestens einen FAIL (Exit 1). Vorher
gruener Basislauf, danach Byte-Gleichheit aller Dateien per md5. Ohne
Bytecode. Ein Rueckstand aus einem abgebrochenen Lauf wird beim Start aus der
Sicherung zurueckgelegt.

Exit 0 = alle Proben beissen, 1 = mindestens eine nicht, 2 = konnte nicht laufen.
"""
from __future__ import annotations

# Schreibschutz (2026-11-18): dieser Harness ueberschreibt keine fremde Arbeit –
# Regeln und Vorfall in tests/lib/schreibschutz.py.
import sys as _sys, pathlib as _pathlib  # noqa: E401
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parent / "lib"))
import schreibschutz  # noqa: E402
schreibschutz.aktivieren(__file__)


import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAECHTER = ROOT / "tests" / "test_oidc_anmeldung.py"
MOD = "backend/oidc_anmeldung.py"
MAIN = "backend/main.py"
SAP = "backend/sap_accounts.py"
SBX = "backend/sandbox.py"
VEM = "backend/vemas_accounts.py"
FERTIG = "frontend/addin/idp-fertig.html"
SICHERUNG = Path.home() / ".gegen_oidc_sicherung"
# Ablage nach geordnetem Ende abraeumen (tests/lib/gegen_ablage.py) - VOR jedem
# atexit.register dieses Skripts, damit es als Letztes laeuft (atexit: LIFO).
import gegen_ablage  # noqa: E402
gegen_ablage.abraeumen_bei_ende(SICHERUNG)

PROBEN = [
    ("alg none/HS erlaubt", MOD,
     'ALGORITHMEN = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512")\n',
     'ALGORITHMEN = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "none", "HS256")\n'),
    ("Signatur nicht geprueft", MOD,
     "    if not gueltig:\n        raise OidcFehler(\"Die Signatur des id_token ist ungueltig.\")\n",
     "    if False:\n        raise OidcFehler(\"Die Signatur des id_token ist ungueltig.\")\n"),
    ("iss nicht geprueft", MOD,
     '    if not issuer_gleich(rumpf.get("iss"), issuer):\n',
     '    if False:\n'),
    ("Rechnername wieder Zeichen fuer Zeichen", MOD,
     "    return (x.hostname == y.hostname and x_port == y_port and x.path == y.path\n",
     "    return (x.netloc == y.netloc and x_port == y_port and x.path == y.path\n"),
    ("Pfad ohne Schreibweise verglichen", MOD,
     "    return (x.hostname == y.hostname and x_port == y_port and x.path == y.path\n",
     "    return (x.hostname == y.hostname and x_port == y_port and x.path.lower() == y.path.lower()\n"),
    ("Port ignoriert", MOD,
     "    return (x.hostname == y.hostname and x_port == y_port and x.path == y.path\n",
     "    return (x.hostname == y.hostname and x.path == y.path\n"),
    ("Abfrage ignoriert", MOD,
     "            and x.query == y.query and x.fragment == y.fragment)\n",
     "            and x.fragment == y.fragment)\n"),
    ("Anmeldedaten in der Adresse erlaubt", MOD,
     '    if "@" in x.netloc or "@" in y.netloc or not x.hostname:\n',
     '    if not x.hostname:\n'),
    ("http als Aussteller erlaubt", MOD,
     '    if x.scheme != "https" or y.scheme != "https":\n',
     '    if False:\n'),
    ("aud nicht geprueft", MOD,
     "    if not client_id or client_id not in empfaenger:\n",
     "    if not client_id:\n"),
    ("azp bei Mehrfach-aud nicht geprueft", MOD,
     '    if len(empfaenger) > 1 and rumpf.get("azp") != client_id:\n',
     '    if False:\n'),
    ("exp nicht geprueft", MOD,
     "    if t > exp + UHR_TOLERANZ_S:\n",
     "    if False:\n"),
    ("nonce nicht geprueft", MOD,
     '    if not nonce or not secrets.compare_digest(str(rumpf.get("nonce") or ""), nonce):\n',
     '    if False:\n'),
    ("fremde Domaene im Namen erlaubt", MOD,
     '        if "@" in name or dom.strip().lower() not in erlaubte_domaenen:\n',
     '        if "@" in name:\n'),
    ("Ablage nicht einmalig", MOD,
     "            ein = self._d.pop(str(schluessel or \"\"), None)\n",
     "            ein = self._d.get(str(schluessel or \"\"), None)\n"),
    ("Code-Tausch folgt Weiterleitungen", MOD,
     "        with httpx.Client(verify=ctx, timeout=HTTP_FRIST_S, follow_redirects=False) as c:\n            resp = c.post(url, data=daten, headers=kopf)\n",
     "        with httpx.Client(verify=ctx, timeout=HTTP_FRIST_S, follow_redirects=True) as c:\n            resp = c.post(url, data=daten, headers=kopf)\n"),
    ("Browser-Bindung im Callback fehlt", MAIN,
     "    if not _oidc.bindung_passt(_bindung_cookie, vorgang.get(\"bindung\", \"\")):\n",
     "    if False and _oidc.bindung_passt(_bindung_cookie, vorgang.get(\"bindung\", \"\")):\n"),
    ("lokales Konto ueber IdP erlaubt", MAIN,
     "    if konto in {_norm_login(u) for u in ALLOWED_USERS}:\n",
     "    if konto in ALLOWED_USERS and False:\n"),
    ("Freigabe 'fehler' gilt als ja", MAIN,
     '    if freigabe == "fehler":\n        return _z(request, "pruefung", konto, "Freigabe nicht pruefbar")\n'
     '    if freigabe != "ja":\n',
     '    if freigabe == "fehler":\n        pass\n'
     '    if freigabe not in ("ja", "fehler"):\n'),
    ("Schein nicht verbraucht", MAIN,
     "    if _oidc.SCHEINE.nehmen(schein_id) is None:\n",
     "    if _oidc.SCHEINE.lesen(schein_id) is None:\n"),
    # Die MFA des IdP zaehlt nie als zweiter Faktor (Schalter und Nachweis seit
    # 2026-11-20 entfernt); "mit 2FA" nur nach dem EIGENEN Code (seit
    # 2026-11-29) – die Sabotage stellt ein Token "mit 2FA" ohne Code aus.
    ("IdP-Sitzung wieder 'mit 2FA'", MAIN,
     "    token = generate_token(konto, mit_2fa=_mit_2fa, per_idp=True)\n    _anmelde_schutz.erfolg(konto)\n",
     "    token = generate_token(konto, mit_2fa=True, per_idp=True)\n    _anmelde_schutz.erfolg(konto)\n"),
    # Zahnrad (2026-11-20): die IdP-Anmeldung fragt keinen Code mehr ab; die
    # Sitzung beginnt ohne Admin-Rechte, das Zahnrad wird angeboten.
    ("IdP-Sitzung startet mit Admin-Rechten", MAIN,
     "    _sitzung_kontext.set((konto, False, False))\n    daten = {",
     "    _sitzung_kontext.set((konto, True, False))\n    daten = {"),
    ("Admin bekommt nach der IdP-Anmeldung die Admin-Anzeige", MAIN,
     '    daten = {"success": True, "token": token, "username": konto,\n'
     '             "must_change_password": False, "is_admin": False,\n',
     '    daten = {"success": True, "token": token, "username": konto,\n'
     '             "must_change_password": False, "is_admin": _is_admin_user(konto),\n'),
    ("IdP-Antwort bietet kein Zahnrad an", MAIN,
     '             "admin_konto": _konto_ist_admin(konto)}\n',
     '             "admin_konto": False}\n'),
    ("AD-Modus: Vorgabe wieder zusaetzlich", MAIN,
     '_OIDC_AD_MODI = ("fallback", "zusaetzlich")\n',
     '_OIDC_AD_MODI = ("zusaetzlich", "fallback")\n'),
    ("AD-Modus: unbekannter Wert uebernommen", MAIN,
     "    return v if v in _OIDC_AD_MODI else _OIDC_AD_MODI[0]\n",
     "    return v or _OIDC_AD_MODI[0]\n"),
    ("AD-Modus ungeprueft gespeichert", MAIN,
     '        if body["oidc_ad_modus"] not in _OIDC_AD_MODI:\n',
     '        if False:\n'),
    ("Status nennt Modus auch bei ausgeschaltetem IdP", MAIN,
     '        return JSONResponse({"aktiv": False})\n    antwort = {"aktiv": True, "ad_modus": _oidc_ad_modus()}\n',
     '        return JSONResponse({"aktiv": False, "ad_modus": _oidc_ad_modus()})\n    antwort = {"aktiv": True, "ad_modus": _oidc_ad_modus()}\n'),
    ("Status ohne Modus", MAIN,
     '    antwort = {"aktiv": True, "ad_modus": _oidc_ad_modus()}\n',
     '    antwort = {"aktiv": True}\n'),
    # ── Ein Servername fuer die Anmeldemaske (2026-11-19) ──
    ("Status nennt den Ursprung nicht", MAIN,
     '    if ursprung:\n        antwort["ursprung"] = ursprung\n',
     '    if False:\n        antwort["ursprung"] = ursprung\n'),
    ("Status meldet eine abgeleitete Adresse", MAIN,
     '    ursprung = _oidc_ursprung_adresse(cfg.get("redirect_uri", ""))\n',
     '    ursprung = _oidc_ursprung_adresse(cfg.get("redirect_uri", "") or "https://intern.beispiel/cb")\n'),
    ("Ursprung mit Standardport (passt nie zu location.origin)", MAIN,
     '    teil = "" if port == {"https": 443, "http": 80}[schema] else f":{port}"\n',
     '    teil = f":{port}"\n'),
    ("Vorgabe: IdP-Anmeldung an", MAIN,
     '    if not _oidc_schalter("oidc_aktiv"):\n        return None\n',
     '    if not _oidc_schalter("oidc_aktiv", True):\n        return None\n'),
    # ── Zugangsdaten aus dem IdP (2026-11-18) ──
    ("userinfo: sub nicht verglichen", MOD,
     '    if str(d.get("sub") or "") != sub:\n',
     '    if False:\n'),
    ("Zugangs-Claim mit Zeilenumbruch erlaubt", MOD,
     '                and "\\n" not in wert and "\\r" not in wert):\n',
     '                ):\n'),
    ("Zugangs-Claim ohne Laengengrenze", MOD,
     "        if (isinstance(wert, str) and wert.strip() and len(wert) <= MAX_ZUGANG_LAENGE\n",
     "        if (isinstance(wert, str) and wert.strip()\n"),
    ("userinfo auch bei Claims im id_token", MAIN,
     "    if not zug and access_token:\n",
     "    if access_token:\n"),
    ("Claim-WERTE im Protokoll", MAIN,
     '              % ", ".join(sorted(str(k)[:40] for k in claims)[:40]), flush=True)\n',
     '              % ", ".join(sorted(str(v)[:40] for v in claims.values())[:40]), flush=True)\n'),
    ("Zugangsdaten auch bei gesperrtem Account", MAIN,
     "    else:\n        # Zugangsdaten aus dem IdP: erst jetzt, wo die Anmeldung entschieden\n",
     "    if True:\n        # Zugangsdaten aus dem IdP: erst jetzt, wo die Anmeldung entschieden\n"),
    ("nicht faellige Systeme angemeldet", MAIN,
     "        offen = await asyncio.to_thread(_zugang_anmeldungen, konto)\n",
     "        offen = [{'system': s, 'art': 'token' if s in ('jira', 'confluence') else 'kennwort',"
     " 'feld': 'password'} for s in zugaenge]\n"),
    ("SAP-Claim wird nie genutzt", MAIN,
     '        kennwort("sap", sap_accounts,\n',
     '        kennwort("sap-aus", sap_accounts,\n'),
    ("gleiches Kennwort trotzdem neu geschrieben", MAIN,
     '            if not ziel.get("unveraendert"):\n',
     '            if True:\n'),
    ("Freigabe SAP/VEMAS nicht geprueft", MAIN,
     "            if not darf():\n                return None\n            ziel =",
     "            if False:\n                return None\n            ziel ="),
    ("SAP: ausgesetzter Zugang bekommt Kennwort", SAP,
     '    if k.get("ausgesetzt"):\n        return {"grund": "Zugang ausgesetzt"}\n    ct = (k.get("connection_type") or "").strip().lower()\n    if ct == "hana":\n        if not hana_erlaubt(skill_config()):\n            return {"grund": "HANA gesperrt"}\n',
     '    ct = (k.get("connection_type") or "").strip().lower()\n    if ct == "hana":\n        if not hana_erlaubt(skill_config()):\n            return {"grund": "HANA gesperrt"}\n'),
    ("SAP: Kennwort fuellt Bearer-Token", SAP,
     '        if (k.get("auth_kind") or "").strip().lower() == "bearer":\n            return {"grund": "Bearer-Anmeldung"}\n',
     ''),
    ("SAP: ohne Benutzername", SAP,
     '    if not str(benutzer or "").strip():\n        return {"grund": "kein Benutzername"}\n    if not _vollstaendig(k):\n',
     '    if not _vollstaendig(k):\n'),
    ("SAP: Server-Freigabe ignoriert", SAP,
     '    if not all(host_ok(h) for h in _hosts_im_zugang(k)):\n        return {"grund": "Server nicht freigegeben"}\n    unveraendert = False\n',
     '    unveraendert = False\n'),
    ("SAP: Kachel-Anmeldung als unveraendert", SAP,
     '    if not kachel_pflicht() and (k.get(feld + "_enc") or "").strip():\n',
     '    if (k.get(feld + "_enc") or "").strip():\n'),
    ("VEMAS: Kennwort fuellt Token", VEM,
     '    if (k.get("auth_kind") or "").strip().lower() not in ("basic", "login"):\n        return {"grund": "keine Kennwort-Anmeldung"}\n',
     ''),
    # Abmelden ohne IdP-Abmeldeseite, Ende mit dem Browser (2026-11-27)
    ("Start: nie prompt=login", MAIN,
     '    prompt = "login" if request.cookies.get(_OIDC_COOKIE_ABGEMELDET) else ""\n',
     '    prompt = ""\n'),
    ("Start: immer prompt=login", MAIN,
     '    prompt = "login" if request.cookies.get(_OIDC_COOKIE_ABGEMELDET) else ""\n',
     '    prompt = "login"\n'),
    ("Start: alte Regel (prompt=login ohne IdP-Merkmal)", MAIN,
     '    prompt = "login" if request.cookies.get(_OIDC_COOKIE_ABGEMELDET) else ""\n',
     '    prompt = "" if request.cookies.get(_OIDC_COOKIE_SITZUNG) else "login"\n'),
    ("logout setzt keine Abmelde-Marke", MAIN,
     '    _oidc_cookie(resp, _OIDC_COOKIE_ABGEMELDET, "1", _OIDC_ABGEMELDET_S)\n',
     ''),
    ("Abmelde-Marke nur nach IdP-Anmeldung", MAIN,
     '        _oidc_cookie_weg(resp, _OIDC_COOKIE_SITZUNG)\n    _oidc_cookie(resp, _OIDC_COOKIE_ABGEMELDET, "1", _OIDC_ABGEMELDET_S)\n',
     '        _oidc_cookie_weg(resp, _OIDC_COOKIE_SITZUNG)\n        _oidc_cookie(resp, _OIDC_COOKIE_ABGEMELDET, "1", _OIDC_ABGEMELDET_S)\n'),
    ("Abmelde-Marke als Sitzungs-Cookie", MAIN,
     '    _oidc_cookie(resp, _OIDC_COOKIE_ABGEMELDET, "1", _OIDC_ABGEMELDET_S)\n',
     '    _oidc_cookie(resp, _OIDC_COOKIE_ABGEMELDET, "1", None)\n'),
    ("Einloesen laesst die Abmelde-Marke stehen", MAIN,
     '        _oidc_cookie_weg(resp, _OIDC_COOKIE_ABGEMELDET)\n',
     '        pass\n'),
    ("IdP-Sitzung ueberlebt den Browser", MAIN,
     "    resp = _sitzung_antwort(request, daten, bis_browserende=True)\n",
     "    resp = _sitzung_antwort(request, daten)\n"),
    ("Merkmal mit Laufzeit statt Sitzungs-Cookie", MAIN,
     "    _oidc_cookie(resp, _OIDC_COOKIE_SITZUNG, kennung, None)\n",
     "    _oidc_cookie(resp, _OIDC_COOKIE_SITZUNG, kennung, 86400)\n"),
    ("logout laesst das Merkmal stehen", MAIN,
     "        _oidc_cookie_weg(resp, _OIDC_COOKIE_SITZUNG)\n",
     "        pass\n"),
    ("id_token wieder im Schein", MAIN,
     '    schein = _oidc.SCHEINE.neu({"konto": konto, "zugaenge": zugaenge,\n',
     '    schein = _oidc.SCHEINE.neu({"konto": konto, "zugaenge": zugaenge, "id_token": id_token,\n'),
    ("logout leitet wieder zum IdP", MAIN,
     '    resp = JSONResponse({"ok": True})\n    kennung = request.cookies.get(_OIDC_COOKIE_SITZUNG)\n',
     '    resp = JSONResponse({"ok": True, "idp_abmeldung": "https://idp.beispiel.de/logout"})\n    kennung = request.cookies.get(_OIDC_COOKIE_SITZUNG)\n'),
    ("logout fragt den IdP", MAIN,
     '        _oidc.IDP_SITZUNGEN.nehmen(kennung)\n',
     '        _oidc.IDP_SITZUNGEN.nehmen(kennung)\n        _oidc.discovery(_oidc_konfig()["issuer"], None)\n'),
    ("Merkmal-Eintrag bleibt liegen", MAIN,
     '        _oidc.IDP_SITZUNGEN.nehmen(kennung)\n',
     '        _oidc.IDP_SITZUNGEN.lesen(kennung)\n'),
    ("prompt ignoriert", MOD,
     '    if prompt:\n        werte["prompt"] = prompt\n',
     '    pass\n'),
    ("VEMAS: ausgesetzter Zugang bekommt Kennwort", VEM,
     '    if k.get("ausgesetzt"):\n        return {"grund": "Zugang ausgesetzt"}\n    if (k.get("auth_kind") or "").strip().lower() not in ("basic", "login"):\n',
     '    if (k.get("auth_kind") or "").strip().lower() not in ("basic", "login"):\n'),
    # ── App-Anmeldung aus den Clients (2026-11-27) ──
    ("App: PKCE passt immer", MOD,
     '    return secrets.compare_digest(ist, str(challenge))\n',
     '    return True\n'),
    ("App: Browser-Rueckkehr jede https-Adresse", MOD,
     '        for m in _RUECK_BROWSER:\n            t = m.match(rueck)\n',
     '        if rueck.startswith("https://"):\n            return rueck\n        for m in _RUECK_BROWSER:\n            t = m.match(rueck)\n'),
    ("App: Loopback ohne Portgrenze", MOD,
     '        if not m or not 1024 <= int(m.group(1)) <= 65535:\n',
     '        if not m:\n'),
    ("App: Office nimmt mitgeschickte Adresse", MOD,
     '        if rueck or not ursprung:\n            return ""\n',
     '        if rueck:\n            return rueck\n        if not ursprung:\n            return ""\n'),
    ("App: localhost als Loopback", MOD,
     '_RUECK_LOOPBACK = re.compile(r"^http://(?:127\\.0\\.0\\.1|\\[::1\\]):',
     '_RUECK_LOOPBACK = re.compile(r"^http://(?:127\\.0\\.0\\.1|localhost|\\[::1\\]):'),
    ("App: Einloesen ohne PKCE", MAIN,
     '    if not _oidc.pkce_passt(verifier, eintrag.get("challenge", "")):\n',
     '    if False:\n'),
    ("App: falscher verifier verbraucht nichts", MAIN,
     '        _oidc.APP_CODES.nehmen(code)\n        print(f"[AUTH] IdP-App-Anmeldung abgewiesen',
     '        print(f"[AUTH] IdP-App-Anmeldung abgewiesen'),
    ("App: Sitzung mit Admin-Rechten", MAIN,
     '    token = generate_token(konto, ohne_admin=True, nur_ai_maus=nur_maus)\n',
     '    token = generate_token(konto, nur_ai_maus=nur_maus)\n'),
    ("App: AI-Maus ohne Pfadgrenze", MAIN,
     '    nur_maus = art == "ai-maus"\n',
     '    nur_maus = False\n'),
    ("App: Code mehrfach einloesbar", MAIN,
     '    if _oidc.APP_CODES.nehmen(code) is None:\n',
     '    if _oidc.APP_CODES.lesen(code) is None:\n'),
    ("App: Callback stellt Schein statt Code aus", MAIN,
     '    if _app:\n        app_daten = ',
     '    if False:\n        app_daten = '),
    ("App: Fehler im Callback gehen ins Portal", MAIN,
     '        return _oidc_zurueck(*args, app=_app, **kwargs)\n',
     '        return _oidc_zurueck(*args, **kwargs)\n'),
    ("App: ungueltige Angaben beim Start ignoriert", MAIN,
     '    if app_grund:\n        return _oidc_zurueck(request, "konfiguration"',
     '    if False:\n        return _oidc_zurueck(request, "konfiguration"'),
    ("App: Ursprung ohne Signaturpruefung", MAIN,
     '    if u and sig and hmac.compare_digest(sig, _oidc_ursprung_sig(u)) \\\n',
     '    if u \\\n'),
    ("App: Umleitung verliert die App-Angaben", MAIN,
     '    werte = [(k, v) for k, v in request.query_params.items()\n             if k not in ("umgeleitet", "ursprung", "usig")]\n',
     '    werte = []\n'),
    # ── Befund Mythos 5.2 N1 (2026-11-30): Office-Ursprung nie aus dem Host-Kopf ──
    ("N1: Office-Ursprung aus dem Host-Kopf", MAIN,
     '    return _oidc_ursprung_adresse(_addin_mod.sso_basis(request, _host_pruefung.eigene_adresse))\n',
     '    return _oidc_ursprung_adresse(str(request.base_url))\n'),
    ("N1: signierter Ursprung ohne Namenspruefung", MAIN,
     '            and _oidc_office_ursprung_zulaessig(u):\n',
     '            and _oidc_ursprung_adresse(u) == u:\n'),
    ("N1-Nachtrag: Office-Ursprung ueber die allgemeine Host-Liste", MAIN,
     '    return _oidc_ursprung_adresse(_addin_mod.sso_basis(request, _host_pruefung.eigene_adresse))\n',
     '    return _oidc_ursprung_adresse(_addin_mod.sso_basis(request, _host_pruefung.erlaubt))\n'),
    ("N1-Nachtrag: mitgereichter Ursprung ueber die allgemeine Host-Liste", MAIN,
     '        erlaubt = bool(_host_pruefung.eigene_adresse(urlsplit(ursprung).netloc))\n',
     '        erlaubt = bool(_host_pruefung.erlaubt(urlsplit(ursprung).netloc))\n'),
    ("N1-Nachtrag: cors_origins als eigene Adresse", "backend/host_pruefung.py",
     'EIGENE_URL_SCHLUESSEL = ("addin_base_url", "oidc_redirect_uri")\n',
     'EIGENE_URL_SCHLUESSEL = ("cors_origins", "addin_base_url", "oidc_redirect_uri")\n'),
    ("N1-Nachtrag: jeder Port gilt als eigener", "backend/host_pruefung.py",
     "    if port is not None and port not in eigene_ports():\n        return False\n", ""),
    ("N1: alte Signaturen gelten weiter", MAIN,
     '("oidc-ursprung-v2:" + ursprung)',
     '("oidc-ursprung:" + ursprung)'),
    # ── Befund Mythos 5.2 P18 (2026-12-07): nur die eigene Seite, nicht nur dieselbe Site ──
    ("P18: same-site gilt als eigen", MAIN,
     '        return sfs.strip().lower() == "same-origin"\n',
     '        return sfs.strip().lower() in ("same-origin", "same-site")\n'),
    ("P18: Bestaetigen ohne Ursprungspruefung", MAIN,
     '    from backend import oidc_anmeldung as _oidc\n    if not _oidc_nur_eigene_seite(request):\n        return _oidc_fremde_seite_antwort()\n',
     '    from backend import oidc_anmeldung as _oidc\n'),
    ("P18: Abfrage ohne Ursprungspruefung", MAIN,
     '    einer eigenen Seite (P18)."""\n    if not _oidc_nur_eigene_seite(request):\n        return _oidc_fremde_seite_antwort()\n',
     '    einer eigenen Seite (P18)."""\n'),
    ("P18: ohne Sec-Fetch-Site jeder Origin", MAIN,
     '    return bool(herkunft and host) and herkunft == f"{request.url.scheme}://{host}"\n',
     '    return True\n'),
    ("P18: Origin nur als Endung verglichen", MAIN,
     '    return bool(herkunft and host) and herkunft == f"{request.url.scheme}://{host}"\n',
     '    return bool(herkunft and host) and herkunft.endswith(host)\n'),
    # ── Befund Mythos 5.2 N5 (2026-11-30): Bestaetigung, feste Erweiterungskennungen ──
    ("N5: Code ohne Bestaetigung", MAIN,
     '        if _app["art"] in _oidc.APP_ARTEN_MIT_BESTAETIGUNG:\n',
     '        if False:\n'),
    ("N5: jeder Rumpf gilt als Zustimmung", MAIN,
     '    ja = isinstance(body, dict) and body.get("bestaetigt") is True\n',
     '    ja = isinstance(body, dict) and bool(body.get("bestaetigt", True))\n'),
    ("N5: Bestaetigung mehrfach verwendbar", MAIN,
     '    return _oidc.APP_FREIGABEN.nehmen(k) if nehmen else _oidc.APP_FREIGABEN.lesen(k)\n',
     '    return _oidc.APP_FREIGABEN.lesen(k)\n'),
    ("N5: Bestaetigung trotz abgeschalteter IdP-Anmeldung", MAIN,
     '    # Ohne Cookie ist k leer – die Ablage kennt "" nie, das genuegt als Schranke.\n    if _oidc_konfig() is None:\n',
     '    if False:\n'),
    ("N5: Auskunft verraet den ganzen Vorgang", MAIN,
     '    return JSONResponse({"success": True, "art": eintrag.get("art", ""),\n                         "konto": eintrag.get("konto", "")},\n',
     '    return JSONResponse(dict(eintrag, success=True),\n'),
    ("N5: Code traegt Rueckkehr und zustand mit", MAIN,
     '        code = _oidc.APP_CODES.neu({k: eintrag.get(k) for k in\n',
     '        code = _oidc.APP_CODES.neu(dict(eintrag) or {k: eintrag.get(k) for k in\n'),
    ("N5: Ablehnung nicht protokolliert", MAIN,
     '                                      ergebnis="abgebrochen", weg="oidc",\n',
     '                                      ergebnis="erfolg", weg="oidc",\n'),
    ("N5: jede Erweiterungskennung gilt", MOD,
     '            if t and t.group(1) in BROWSER_KENNUNGEN:\n',
     '            if t:\n'),
    ("N5: Browser ohne Bestaetigung", MOD,
     'APP_ARTEN_MIT_BESTAETIGUNG = ("browser", "ai-maus")\n',
     'APP_ARTEN_MIT_BESTAETIGUNG = ("ai-maus",)\n'),
    ("App: Vorgang ohne App-Angaben", MAIN,
     '"client_id": cfg["client_id"], "app": app_daten},',
     '"client_id": cfg["client_id"]},'),
    ("App: Rueckkehr ohne zustand", MAIN,
     '                                              "zustand": app.get("zustand", "")})\n',
     '                                              })\n'),
    ("App: Fertigseite gibt Referer weiter", FERTIG,
     '    <meta name="referrer" content="no-referrer">\n',
     ''),
    # ── Befund Mythos 5.2 (2026-11-29), Punkte 4, 5, 6 ──
    ("4: email ohne email_verified angenommen", MOD,
     '    if claim == "email" and claims.get("email_verified") is not True:\n',
     '    if False:\n'),
    ("4: email_verified als Text 'true' genuegt", MOD,
     '    if claim == "email" and claims.get("email_verified") is not True:\n',
     '    if claim == "email" and not claims.get("email_verified"):\n'),
    ("4: Callback prueft die Bindung nicht", MAIN,
     '    if urteil not in ("ok", "neu"):\n        _sicherheits_log.ereignis("oidc_bindung", benutzer=konto, ip=ip,\n                                  ergebnis="abgewiesen", grund=urteil)\n        return _z(',
     '    if False:\n        _sicherheits_log.ereignis("oidc_bindung", benutzer=konto, ip=ip,\n                                  ergebnis="abgewiesen", grund=urteil)\n        return _z('),
    ("4: Callback schreibt die Bindung schon fest", MAIN,
     '        urteil = await asyncio.to_thread(_oidc.bindung_pruefen, konto, cfg["issuer"], anker)\n',
     '        urteil = await asyncio.to_thread(_oidc.bindung_festschreiben, konto, cfg["issuer"], anker)\n'),
    ("4: Einloesen schreibt die Bindung nicht fest", MAIN,
     '    _abgelehnt = await _oidc_bindung_festschreiben(konto, schein, ip)\n    if _abgelehnt is not None:\n        _oidc_cookie_weg(',
     '    _abgelehnt = None\n    if _abgelehnt is not None:\n        _oidc_cookie_weg('),
    ("4: App-Einloesen ohne Bindung", MAIN,
     '    _abgelehnt = await _oidc_bindung_festschreiben(konto, eintrag, ip)\n',
     '    _abgelehnt = None\n'),
    ("4: Schein ohne Anker gilt", MAIN,
     '    if not anker or not issuer:\n        return abgelaufen\n',
     '    if not anker or not issuer:\n        return None\n'),
    ("4: festschreiben ueberschreibt fremde Bindung", MOD,
     '        if urteil not in ("ok", "neu"):\n            return urteil\n        jetzt',
     '        if False:\n            return urteil\n        jetzt'),
    ("4: Rueckrichtung (sub an anderem Konto) fehlt", MOD,
     '            return "anderes_konto"\n',
     '            pass\n'),
    ("4: beschaedigte Bindungsdatei = keine Bindungen", MOD,
     '        raise OidcFehler("Bindungen nicht lesbar (%s)." % type(e).__name__, "pruefung") from e\n',
     '        return {}\n'),
    ("4: Bindungsdatei nicht in der Sandbox gesperrt", SBX,
     '    "data/oidc_bindungen.json",\n',
     ''),
    ("5: Einloesen ohne 2FA-Code", MAIN,
     '    _mit_2fa = False\n    if _oidc_braucht_2fa(konto):\n',
     '    _mit_2fa = False\n    if False:\n'),
    ("5: falscher Code zaehlt nicht", MAIN,
     '            if _zaehlt:\n                _record_login_attempt(ip, konto)\n                rest = _oidc.SCHEINE.fehlversuch(',
     '            if False:\n                _record_login_attempt(ip, konto)\n                rest = _oidc.SCHEINE.fehlversuch('),
    ("5: App mit 2FA-Konto bekommt Code", MAIN,
     '        if _zf:\n',
     '        if False:\n'),
    ("5: Admins doch nach Code gefragt", MAIN,
     '    if _konto_ist_admin(konto):\n        return False\n    st = _get_user_auth_state(konto)\n',
     '    st = _get_user_auth_state(konto)\n'),
    ("5: Sitzung nach dem Code ohne Merkmal 'mit 2FA'", MAIN,
     '    token = generate_token(konto, mit_2fa=_mit_2fa, per_idp=True)\n    _anmelde_schutz.erfolg(konto)\n',
     '    token = generate_token(konto, mit_2fa=False, per_idp=True)\n    _anmelde_schutz.erfolg(konto)\n'),
    ("6: kein Kontingent je Gruppe", MOD,
     '            while sum(1 for g in self._gruppe.values() if g == gruppe) >= self.max_gruppe:\n',
     '            while False:\n'),
    ("6: volle Ablage verdraengt global den Aeltesten", MOD,
     '            self._weg(self._aeltester(groesste))\n',
     '            self._weg(self._aeltester(None))\n'),
    ("6: Start ohne Gruppe", MAIN,
     '                                "client_id": cfg["client_id"], "app": app_daten},\n                                gruppe=ip)\n',
     '                                "client_id": cfg["client_id"], "app": app_daten})\n'),
    ("Maschinenkonto ($) wieder zugeordnet", MOD,
     '    if konto.endswith("$"):\n',
     '    if False:\n'),
    ("Zeichensatz nimmt wieder $ an", MOD,
     '_KONTO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\\Z", re.ASCII)\n',
     '_KONTO_RE = re.compile(r"^[A-Za-z0-9._$-]{1,64}\\Z", re.ASCII)\n'),
    # Befund Mythos 5.2, N10: nur ASCII
    ("N10: Zeichensatz wieder Unicode", MOD,
     '_KONTO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\\Z", re.ASCII)\n',
     '_KONTO_RE = re.compile(r"^[\\w.-]{1,64}\\Z", re.UNICODE)\n'),
    ("N10: wieder $ statt \\Z", MOD,
     '_KONTO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\\Z", re.ASCII)\n',
     '_KONTO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$", re.ASCII)\n'),
    # Befund Mythos 5.2, N10: Erstbindung gegen das AD
    ("N10b: Callback ohne AD-Abgleich", MAIN,
     '    if cfg["ad_claim"] and urteil == "neu":\n',
     '    if False:\n'),
    ("N10b: falsches Merkmal angenommen", MAIN,
     '        if merkmale is None or not _oidc.ad_merkmal_passt(',
     '        if merkmale is None and not _oidc.ad_merkmal_passt('),
    ("N10b: AD-Fehler gilt als nicht gefunden", MAIN,
     '            return _z(request, "pruefung", konto,\n'
     '                      "AD-Merkmal nicht abfragbar (%s)" % type(e).__name__)\n',
     '            merkmale = None\n'),
    ("N10b: fehlender Claim ohne eigenen Grund", MAIN,
     '        if claims.get(cfg["ad_claim"]) in (None, ""):\n',
     '        if False:\n'),
    ("N10b: Einloesen bindet ohne Vermerk", MAIN,
     '    neu_erlaubt = not _oidc_ad_claim() or eintrag.get("ad_geprueft") is True\n',
     '    neu_erlaubt = True\n'),
    ("N10b: Claim-Name ungeprueft gespeichert", MAIN,
     '    if neu.get("oidc_ad_claim") and not _oidc.AD_CLAIM_RE.match(neu["oidc_ad_claim"]):\n',
     '    if False:\n'),
    ("N10b: festschreiben ignoriert neu_erlaubt", MOD,
     '        if urteil == "neu" and not neu_erlaubt:\n',
     '        if False:\n'),
    ("N10b: GUID in falscher Byte-Folge", MOD,
     '            return "guid", str(uuid.UUID(bytes_le=b))\n',
     '            return "guid", str(uuid.UUID(bytes=b))\n'),
    ("N10b: unlesbarer Claim passt", MOD,
     '    if not art:\n        return False\n    # GUID- und SID-Text',
     '    if not art:\n        return True\n    # GUID- und SID-Text'),
    ("N10b: Base64url nicht erkannt", MOD,
     '    w = w.replace("-", "+").replace("_", "/")\n',
     ''),
]
DATEIEN = sorted({p[1] for p in PROBEN})


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def lauf() -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(WAECHTER)], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=300)
    zeile = next((z for z in reversed(r.stdout.splitlines()) if z.startswith("Ergebnis")), "")
    return r.returncode, zeile


def zurueck() -> None:
    if not SICHERUNG.exists():
        return
    for rel in DATEIEN:
        quelle = SICHERUNG / rel
        if quelle.exists():
            shutil.copy2(quelle, ROOT / rel)
    shutil.rmtree(SICHERUNG)


def main() -> int:
    if {p[1] for p in PROBEN} - set(DATEIEN):
        print("ABBRUCH: Dateiliste unvollstaendig.")
        return 2
    zurueck()  # Rueckstand eines abgebrochenen Laufs
    for name, rel, alt, neu in PROBEN:
        n = (ROOT / rel).read_text(encoding="utf-8").count(alt)
        if n != 1:
            print("ABBRUCH: Anker %dx gefunden – %s" % (n, name))
            return 2
    code, zeile = lauf()
    if code != 0:
        print("ABBRUCH: Basislauf nicht gruen (%s, Exit %d)" % (zeile, code))
        return 2
    print("Basislauf gruen: " + zeile)
    vorher = {rel: md5(ROOT / rel) for rel in DATEIEN}
    SICHERUNG.mkdir(mode=0o700)
    for rel in DATEIEN:
        (SICHERUNG / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, SICHERUNG / rel)
    stumm = []
    try:
        for name, rel, alt, neu in PROBEN:
            pfad = ROOT / rel
            original = pfad.read_text(encoding="utf-8")
            pfad.write_text(original.replace(alt, neu), encoding="utf-8")
            try:
                code, zeile = lauf()
            finally:
                pfad.write_text(original, encoding="utf-8")
            biss = code == 1
            print("%s  %-48s %s (Exit %d)" % ("BEISST" if biss else "STUMM ", name, zeile, code))
            if not biss:
                stumm.append(name)
    finally:
        zurueck()
    nachher = {rel: md5(ROOT / rel) for rel in DATEIEN}
    if nachher != vorher:
        print("FEHLER: Dateien nach der Gegenprobe nicht byte-gleich!")
        return 2
    print("\nDateien byte-gleich wiederhergestellt.")
    print("Bilanz: %d von %d Proben beissen" % (len(PROBEN) - len(stumm), len(PROBEN)))
    return 0 if not stumm else 1


if __name__ == "__main__":
    sys.exit(main())
