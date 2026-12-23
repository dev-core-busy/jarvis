"""Wem gehoert der Lauf auf einem geteilten Agenten? – Stopp nur fuer eigene.

SAP, VEMAS und E-Mail haben je EINEN Agenten mit einer Sperre fuer alle
Benutzer. ``JarvisAgent.stop()`` wirkt bei headless-Laeufen auf ALLE Laeufe des
Agenten; ``stop(user)`` hilft nicht, denn headless-Laeufe stehen dort nicht
unter dem Benutzernamen. Bis 2026-12-22 brach deshalb jeder Stopp-Endpunkt den
Lauf ab, der gerade lief – auch den eines anderen Benutzers.

Hier meldet sich jeder Lauf VOR dem Warten auf die Sperre an. ``stoppen`` merkt
den Abbruch an allen Laeufen des Benutzers vor und haelt den Agenten nur an,
wenn der gerade laufende ihm gehoert. Wer ``lauf()`` benutzt, prueft als Erstes
``lauf.stopp``: ein wartender Lauf startet dann gar nicht.

Wer die Sperre direkt nimmt (Support-Quelle in main.py), ist nicht angemeldet
und wird von keinem Stopp getroffen.
"""
from __future__ import annotations

import asyncio
import contextlib

from backend.benutzername import norm_login


class Lauf:
    def __init__(self, wer: str):
        self.wer, self.stopp, self.aktiv = wer, False, False


class LaufSperre:
    def __init__(self, sperre: asyncio.Lock):
        self.sperre = sperre
        self.laeufe: list[Lauf] = []

    @contextlib.asynccontextmanager
    async def lauf(self, user: str):
        """Haelt die Sperre fuer einen Lauf dieses Benutzers."""
        lauf = Lauf(norm_login(user))
        self.laeufe.append(lauf)
        try:
            async with self.sperre:
                lauf.aktiv = True
                yield lauf
        finally:
            self.laeufe.remove(lauf)

    @contextlib.contextmanager
    def durchgang(self, user: str):
        """Klammer um MEHRERE Laeufe hintereinander (Mail-Regel: je Nachricht einer).

        Haelt die Sperre nicht, meldet nur an: ein Stopp trifft sonst allein den
        gerade laufenden Lauf, und der Durchgang beginnt mit dem naechsten. Wer
        das benutzt, prueft ``stopp`` vor jedem weiteren Lauf."""
        klammer = Lauf(norm_login(user))
        self.laeufe.append(klammer)
        try:
            yield klammer
        finally:
            self.laeufe.remove(klammer)

    def stoppen(self, user: str, agent) -> bool:
        """Eigene Laeufe abbrechen, laufende wie wartende. True = es gab welche."""
        wer = norm_login(user)
        eigene = [x for x in self.laeufe if wer and x.wer == wer]
        for x in eigene:
            x.stopp = True
        if agent is not None and any(x.aktiv for x in eigene):
            agent.stop()
        return bool(eigene)
