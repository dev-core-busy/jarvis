#!/usr/bin/env python3
"""Live auf DEV: Befund N3 – kein Upload-Rumpf vor der Anmeldung.

Gemessen am laufenden Dienst, auf Socket-Ebene: ein gueltiger Multipart-Rumpf
von ``GROSS`` Byte wird stueckweise gesendet; nach jedem Stueck wird geprueft,
ob die Antwort schon da ist. Gezaehlt wird, wie viele Byte der Server bis zur
Antwort angenommen hat.

  1. ohne Nachweis an zwei Upload-Routen (require_local_auth, Bereichs-Route
     ueber require_auth): 401, BEVOR ein nennenswerter Teil gesendet ist;
  2. Konto ohne Admin-Erhoehung an der Admin-Route: 403 der Admin-Schranke,
     ebenfalls vorab;
  3. GEGENRICHTUNG: mit gueltiger Sitzung an der Bereichs-Route kommt der
     Rumpf vollstaendig an (die Antwort ist die der Route, nicht der
     Vorabpruefung).
  4. Rumpf-Grenze (Teil 2) an der Issue-Anhang-Route (feste Grenze): mit
     Sitzung angekuendigt zu gross -> 413 vorab; OHNE Laengenangabe
     (chunked) -> 413 knapp hinter der Grenze; darunter antwortet die Route.

⚠ Aendert nichts: die Bereichs-Route zielt auf eine Analyse, die es nicht gibt.

Aufruf auf DEV (Tokens brauchen den Hauptschluessel):
  bash /opt/jarvis/deploy/als_dienst.sh venv/bin/python \\
      tests/live_zugang_rumpf_vorab_dev.py <konto-mit-anmeldeberechtigung>
"""
import json
import select
import socket
import ssl
import sys
import time

sys.path.insert(0, "/opt/jarvis")
HOST, PORT = "127.0.0.1", 443
_KTX = ssl._create_unverified_context()
_ok = _fail = 0


def check(text, bedingung, info=""):
    global _ok, _fail
    if bedingung:
        _ok += 1
        print("  OK   %s" % text)
    else:
        _fail += 1
        print("  FAIL %s%s" % (text, ("  [%s]" % (info,)) if info else ""))


from backend import main as M                                      # noqa: E402

if len(sys.argv) < 2:
    print("ABBRUCH – Aufruf: … live_zugang_rumpf_vorab_dev.py <konto>")
    sys.exit(2)
KONTO = sys.argv[1]
TOKEN = M.generate_token(M._display_name(KONTO))

GRENZE = "n3grenze"
STUECK = 256 * 1024
ADMIN_ROUTE = "/api/info_files"                                    # require_local_auth
BEREICH_ROUTE = "/api/muster/analysen/gibtsnicht/quellen/gibtsnicht/dateien"


def senden(pfad, feld, nutz, token=None, chunked=False):
    """(Status, Rumpf der Antwort, angenommene Byte, Gesamtbyte)."""
    kopf_teil = ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"a.bin\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n" % (GRENZE, feld)).encode()
    fuss = ("\r\n--%s--\r\n" % GRENZE).encode()
    gesamt = len(kopf_teil) + nutz + len(fuss)
    kopf = ["POST %s HTTP/1.1" % pfad, "Host: 127.0.0.1",
            "Content-Type: multipart/form-data; boundary=%s" % GRENZE,
            ("Transfer-Encoding: chunked" if chunked else "Content-Length: %d" % gesamt),
            "Connection: close"]
    if token:
        kopf.append("Authorization: Bearer %s" % token)
    roh = socket.create_connection((HOST, PORT), timeout=30)
    s = _KTX.wrap_socket(roh, server_hostname=HOST)
    s.sendall(("\r\n".join(kopf) + "\r\n\r\n").encode())
    gesendet = 0
    teile = [kopf_teil]
    rest = nutz
    antwort = b""
    try:
        while True:
            if not teile:
                if rest > 0:
                    n = min(STUECK, rest)
                    teile.append(b"\0" * n)
                    rest -= n
                elif fuss is not None:
                    teile.append(fuss)
                    fuss = None
                else:
                    if chunked:
                        s.sendall(b"0\r\n\r\n")
                    break
            t = teile.pop(0)
            s.sendall((b"%x\r\n" % len(t)) + t + b"\r\n" if chunked else t)
            gesendet += len(t)
            # Antwort schon da? ⚠ "lesbar" allein heisst bei TLS 1.3 nichts: die
            # Session-Tickets nach dem Handshake machen den Socket lesbar, ohne
            # dass Anwendungsdaten da sind (erster Lauf 2026-11-30: Senden brach
            # nach dem ersten Stueck ab). Nur ein echtes recv() zaehlt.
            r, _, _ = select.select([s], [], [], 0)
            if r or s.pending():
                s.setblocking(False)
                try:
                    d = s.recv(65536)
                except (ssl.SSLWantReadError, BlockingIOError):
                    d = None
                finally:
                    s.setblocking(True)
                if d:
                    antwort += d
                    break
                if d == b"":
                    break
    except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
        pass
    s.settimeout(30)
    try:
        while True:
            d = s.recv(65536)
            if not d:
                break
            antwort += d
            if b"\r\n\r\n" in antwort:
                k, _, rumpf = antwort.partition(b"\r\n\r\n")
                laenge = [z for z in k.split(b"\r\n") if z.lower().startswith(b"content-length:")]
                if laenge and len(rumpf) >= int(laenge[0].split(b":")[1]):
                    break
    except (socket.timeout, ConnectionResetError, ssl.SSLError):
        pass
    s.close()
    zeile = antwort.split(b"\r\n", 1)[0].split(b" ")
    status = int(zeile[1]) if len(zeile) > 1 and zeile[1].isdigit() else None
    rumpf = antwort.partition(b"\r\n\r\n")[2]
    return status, rumpf, gesendet, gesamt


GROSS = 200 * 1024 * 1024

print("\n[0] Positivkontrolle: Dienst erreichbar, Token gilt")
st, rumpf, _, _ = senden(BEREICH_ROUTE, "files", 1024, token=TOKEN)
if st is None:
    print("ABBRUCH – keine Antwort vom Dienst")
    sys.exit(2)
if st == 401:
    print("ABBRUCH – das ausgestellte Token gilt im Dienst nicht (als_dienst.sh benutzt?)")
    sys.exit(2)
print("  (Bereichs-Route mit Token: %s %s)" % (st, rumpf[:120]))

print("\n[1] ohne Nachweis")
for pfad, feld in ((ADMIN_ROUTE, "file"), (BEREICH_ROUTE, "files")):
    t0 = time.monotonic()
    st, rumpf, gesendet, gesamt = senden(pfad, feld, GROSS)
    dauer = time.monotonic() - t0
    check("%s: 401" % pfad, st == 401, (st, rumpf[:120]))
    check("%s: Antwort nach %.1f MB von %.0f MB (%.2f s) – Rumpf nicht abgewartet"
          % (pfad, gesendet / 1e6, gesamt / 1e6, dauer), gesendet < gesamt // 10,
          (gesendet, gesamt))

print("\n[2] Konto ohne Admin-Erhoehung an der Admin-Route")
st, rumpf, gesendet, gesamt = senden(ADMIN_ROUTE, "file", GROSS, token=TOKEN)
check("403 der Admin-Schranke", st == 403, (st, rumpf[:160]))
check("... nach %.1f MB von %.0f MB – vorab" % (gesendet / 1e6, gesamt / 1e6),
      gesendet < gesamt // 10, (gesendet, gesamt))

print("\n[3] Gegenrichtung: gueltige Sitzung an der Bereichs-Route")
NUTZ = 8 * 1024 * 1024
st, rumpf, gesendet, gesamt = senden(BEREICH_ROUTE, "files", NUTZ, token=TOKEN)
try:
    detail = str(json.loads(rumpf or b"{}").get("detail", "") or json.loads(rumpf or b"{}").get("error", ""))
except Exception:  # noqa: BLE001
    detail = rumpf[:120].decode("utf-8", "replace")
check("Rumpf vollstaendig gesendet (%d von %d Byte)" % (gesendet, gesamt), gesendet == gesamt,
      (gesendet, gesamt))
check("Antwort kommt von der Route, nicht von der Vorabpruefung (%s: %s)" % (st, detail[:80]),
      st is not None and st != 401 and detail not in ("Nicht authentifiziert", "ACCOUNT_BLOCKED",
                                                      "NOT_AUTHORIZED"), (st, detail))

print("\n[4] Rumpf-Grenze an der Issue-Anhang-Route (feste Grenze)")
from backend import issues as _iss                                 # noqa: E402
from backend import rumpf_grenze as _rg                            # noqa: E402
ISSUE_ROUTE = "/api/issues/gibtsnicht/attachments"
GRENZE_ISSUE = _iss.MAX_ATTACHMENT_SIZE + _rg.aufschlag()
st, rumpf, gesendet, gesamt = senden(ISSUE_ROUTE, "file", 100 * 1024 * 1024, token=TOKEN)
check("angekuendigt 100 MB (Grenze %.1f MB): 413" % (GRENZE_ISSUE / 1e6), st == 413, (st, rumpf[:160]))
check("... nach %.1f MB – vorab" % (gesendet / 1e6), gesendet < GRENZE_ISSUE // 2, (gesendet, gesamt))
st, rumpf, gesendet, gesamt = senden(ISSUE_ROUTE, "file", 100 * 1024 * 1024, token=TOKEN, chunked=True)
check("chunked ohne Laengenangabe: 413", st == 413, (st, rumpf[:160]))
check("... Abbruch nach %.1f MB, nicht nach 100 MB" % (gesendet / 1e6),
      gesendet < GRENZE_ISSUE + 16 * 1024 * 1024, (gesendet, gesamt))
st, rumpf, gesendet, gesamt = senden(ISSUE_ROUTE, "file", 1024 * 1024, token=TOKEN)
check("1 MB unter der Grenze: Rumpf vollstaendig, Antwort von der Route (%s %s)"
      % (st, rumpf[:80]), gesendet == gesamt and st not in (None, 401, 413, 507), (st, rumpf[:160]))

print("\nBilanz: %d OK, %d FAIL" % (_ok, _fail))
sys.exit(1 if _fail else 0)
