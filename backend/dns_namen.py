"""Namen zu IP-Adressen (PTR, wie ``nslookup <ip>``) – nur fuer die ANZEIGE.

Genutzt von beiden Tabellen des Ausgangsfilters (Freigaben, ohne Freigabe). Der Name ist
eine ANGABE dessen, dem die Adresse gehoert: nie eine Freigabe oder Pruefung darauf
stuetzen.

dnspython statt ``socket.gethostbyaddr``: dessen Aufruf laesst sich nicht abbrechen
und hielte bei stummem DNS-Server je Adresse einen Thread fest.

Ergebnis je Adresse: Name, ``""`` = es gibt keinen (vorwaerts bestaetigten) Eintrag,
``None`` = liess sich nicht abfragen. Die letzten beiden sind verschieden: nur "kein Eintrag" wird gemerkt.
"""

from __future__ import annotations

import asyncio
import ipaddress
import time

MAX_ADRESSEN = 200      # wie backend/broker/ausgang.py MAX_TREFFER
_GLEICHZEITIG = 20
_JE_ADRESSE_S = 4.0     # reicht fuer einen Wechsel zum zweiten DNS-Server
_GESAMT_S = 10.0
_GUELTIG_S = 3600
_MAX_GEMERKT = 2000
_MAX_NAMEN = 5        # PTR-Ziele je Adresse, die vorwaerts nachgeschlagen werden

_gemerkt: dict[str, tuple[float, str]] = {}


def _gueltige(adressen) -> list[str]:
    """Verschiedene, gueltige IP-Adressen in der gelieferten Schreibweise."""
    aus: dict[str, None] = {}
    for a in adressen if isinstance(adressen, list) else []:
        if len(aus) >= MAX_ADRESSEN:
            break
        if not isinstance(a, str):
            continue
        try:
            ipaddress.ip_address(a)
        except ValueError:
            continue
        aus[a] = None
    return list(aus)


async def _bestaetigt(aufloeser, name: str, ip: str) -> bool | None:
    """Zeigt ``name`` vorwaerts (A bzw. AAAA) auf ``ip``? None = nicht abfragbar."""
    import dns.resolver
    gesucht = ipaddress.ip_address(ip)
    try:
        antwort = await aufloeser.resolve(name, "A" if gesucht.version == 4 else "AAAA",
                                          lifetime=_JE_ADRESSE_S)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return False
    except Exception:  # noqa: BLE001 – Zeitablauf, SERVFAIL, kein Netz
        return None
    for r in antwort:
        try:
            if ipaddress.ip_address(str(getattr(r, "address", ""))) == gesucht:
                return True
        except ValueError:
            continue
    return False


async def _abfragen(aufloeser, sperre: asyncio.Semaphore, ip: str) -> str | None:
    """Namen, deren Rueckwaertseintrag UND Vorwaertseintrag zusammenpassen.

    Mythos P20 (2026-12-07): den PTR-Eintrag schreibt, wem die Adresse gehoert – eine
    eigene Adresse mit dem Namen eines bekannten Dienstes stand in der Liste als
    ``ip = <bekannter Dienst>``. Ein Name zaehlt nur, wenn er vorwaerts auf dieselbe
    Adresse zeigt (FCrDNS); den Vorwaertseintrag schreibt der Inhaber des NAMENS."""
    import dns.resolver
    async with sperre:
        try:
            antwort = await aufloeser.resolve_address(ip, lifetime=_JE_ADRESSE_S)
            ziele = sorted({str(r.target).rstrip(".") for r in antwort})[:_MAX_NAMEN]
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return ""
        except Exception:  # noqa: BLE001 – Zeitablauf, SERVFAIL, kein Netz
            return None
        urteile = [await _bestaetigt(aufloeser, z, ip) for z in ziele]
    gut = [z for z, u in zip(ziele, urteile) if u is True]
    if gut:
        return ", ".join(gut)[:500]
    return None if None in urteile else ""


async def namen(adressen) -> dict[str, str | None]:
    """{Adresse: Name | "" | None}; kehrt nach spaetestens ``_GESAMT_S`` zurueck."""
    ips = _gueltige(adressen)
    jetzt = time.monotonic()
    erg: dict[str, str | None] = dict.fromkeys(ips)
    offen = []
    for ip in ips:
        c = _gemerkt.get(ip)
        if c and jetzt - c[0] < _GUELTIG_S:
            erg[ip] = c[1]
        else:
            offen.append(ip)
    if not offen:
        return erg
    try:
        import dns.asyncresolver
        aufloeser = dns.asyncresolver.Resolver()
    except Exception:  # noqa: BLE001 – ohne DNS-Server in resolv.conf: "nicht abfragbar"
        return erg
    sperre = asyncio.Semaphore(_GLEICHZEITIG)
    auftraege = {ip: asyncio.create_task(_abfragen(aufloeser, sperre, ip)) for ip in offen}
    try:
        await asyncio.wait(auftraege.values(), timeout=_GESAMT_S)
    finally:
        for a in auftraege.values():
            a.cancel()      # bei fertigen Auftraegen ohne Wirkung
    if len(_gemerkt) + len(offen) > _MAX_GEMERKT:
        _gemerkt.clear()
    for ip, a in auftraege.items():
        if a.done() and not a.cancelled():
            erg[ip] = a.result()
            if erg[ip] is not None:
                _gemerkt[ip] = (jetzt, erg[ip])
    return erg
