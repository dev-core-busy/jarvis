"""Selbsttest eines neuen Programmstands, BEVOR er den laufenden ersetzt.

WARUM (Haertungsliste Punkt 118, 2026-12-04): ein Update tauschte die Dateien und
startete den Dienst neu. Ob der neue Stand ueberhaupt startet, zeigte erst der
Neustart – ein halb gestagter Commit (eine Datei fehlt, ein Name ist umgezogen)
haette ECHT stillgelegt. Auf master gibt es dafuer keine Schranke: die CI laeuft
erst NACH dem Push.

Geprueft wird der geholte Stand aus dem Git-Speicher, der Arbeitsbaum bleibt
unberuehrt. Deshalb braucht ein Fehlschlag keinen Rueckweg: es ist nichts passiert.

  1. jede Python-Datei laesst sich uebersetzen
  2. was aus ``backend`` importiert wird, gibt es – Modul und Name, auch in
     Funktionen (dieses Programm importiert dort das meiste; auf DEV rutschte ein
     verschwundenes Modul durch, solange nur die Modulebene zaehlte)
  3. ``modul.name`` auf ein so importiertes Modul gibt es ebenfalls
  4. die mitgelieferten JSON-Dateien des Backends und der Skills sind lesbar

NICHTS WIRD AUSGEFUEHRT. Ein echter Probestart verbietet sich: ``backend.config``
schreibt beim Import die Einstellungen zurueck, und unter Code-Schutz liefe er als
root. Fremde Pakete (pip) prueft der Start selbst (``abhaengigkeiten``).

⚠ ES ZAEHLT NUR, WAS NEU KAPUTT IST (``neue_maengel``): beim ersten Lauf fanden sich
im laufenden Programm fuenf alte Aufrufe ins Leere, alle hinter ``except Exception``.
Eine Regel "muss fehlerfrei sein" haette damit jedes Update auf jedem Server gesperrt.

⚠ IM ZWEIFEL GRUEN, aus demselben Grund: ein Import unter ``except ImportError`` und
ein mit ``hasattr`` geprueftes Feld sind freiwillig, ein Modul mit dynamischen Namen
gilt als vollstaendig, und ein Name, der in der Datei noch etwas anderes heissen kann
(Parameter, zweite Zuweisung), wird nicht verfolgt.

Nur Standardbibliothek: laeuft auch in der root-eigenen Broker-Kopie.
"""
from __future__ import annotations

import ast
import io
import json
import re
import tarfile
import warnings

ORTE = ("backend", "skills", "deploy", "run_jarvis.py")
MAX_MELDUNGEN = 8


def aus_archiv(daten: bytes) -> dict[str, bytes]:
    """``git archive`` (tar) -> ``{pfad: inhalt}``; nur .py und .json."""
    with tarfile.open(fileobj=io.BytesIO(daten)) as t:
        return {m.name: t.extractfile(m).read() for m in t
                if m.isfile() and m.name.endswith((".py", ".json"))}


def _modul(pfad: str) -> str:
    teile = pfad[:-3].split("/")
    return ".".join(teile[:-1] if teile[-1] == "__init__" else teile)


def _namen(baum: ast.Module) -> set[str] | None:
    """Namen, die das Modul auf oberster Ebene bindet. ``None`` = nicht entscheidbar."""
    namen: set[str] = set()
    stapel: list[ast.AST] = list(baum.body)
    while stapel:
        k = stapel.pop()
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            namen.add(k.name)
            if k.name == "__getattr__":
                return None
            # ``global X`` in einer Funktion kann X erst anlegen.
            namen.update(n for g in ast.walk(k) if isinstance(g, ast.Global) for n in g.names)
            continue
        if isinstance(k, (ast.Import, ast.ImportFrom)):
            for a in k.names:
                if a.name == "*":
                    return None
                namen.add(a.asname or a.name.split(".")[0])
            continue
        if isinstance(k, ast.Name):
            if isinstance(k.ctx, ast.Store):
                namen.add(k.id)
            elif k.id in ("globals", "vars", "locals", "exec", "setattr"):
                return None
        elif isinstance(k, ast.ExceptHandler) and k.name:
            namen.add(k.name)
        elif isinstance(k, (ast.MatchAs, ast.MatchStar)) and k.name:
            namen.add(k.name)
        stapel.extend(ast.iter_child_nodes(k))
    return namen


def _freiwillig(k: ast.Try) -> bool:
    """Faengt der Block ausdruecklich einen fehlenden Import ab?"""
    return any(n.id in ("ImportError", "ModuleNotFoundError") for h in k.handlers if h.type
               for n in ast.walk(h.type) if isinstance(n, ast.Name))


def _importe(pfad: str, baum: ast.Module):
    """``(zeile, modul, name|None, gebunden_als)`` aller Importe der Datei."""
    paket = _modul(pfad).split(".")
    if not pfad.endswith("/__init__.py"):
        paket = paket[:-1]
    stapel: list[ast.AST] = [baum]
    while stapel:
        k = stapel.pop()
        if isinstance(k, ast.Try) and _freiwillig(k):
            stapel.extend([*k.handlers, *k.orelse, *k.finalbody])
            continue
        if isinstance(k, ast.Import):
            for a in k.names:
                yield k.lineno, a.name, None, a.asname or ""
        elif isinstance(k, ast.ImportFrom):
            modul = k.module or ""
            if k.level:
                modul = ".".join(paket[:len(paket) - k.level + 1] + ([modul] if modul else []))
            for a in k.names:
                yield k.lineno, modul, a.name, a.asname or a.name
        stapel.extend(ast.iter_child_nodes(k))


def _zugriffe(baum: ast.Module, alias: dict[str, str]):
    """``(zeile, modul, name)`` je Zugriff ``alias.name`` – nur fuer Namen, die in der
    ganzen Datei nichts anderes bedeuten koennen."""
    anders: set[str] = set()
    for k in ast.walk(baum):
        if isinstance(k, ast.Name) and not isinstance(k.ctx, ast.Load):
            anders.add(k.id)
        elif isinstance(k, ast.arg):
            anders.add(k.arg)
        elif isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)) and k.name:
            anders.add(k.name)
    # ``hasattr(modul, "name")``: das Feld ist ausdruecklich freiwillig.
    frei = {a.value for k in ast.walk(baum) if isinstance(k, ast.Call) and isinstance(k.func, ast.Name)
            and k.func.id == "hasattr" for a in k.args[1:2] if isinstance(a, ast.Constant)}
    for k in ast.walk(baum):
        if isinstance(k, ast.Attribute) and isinstance(k.ctx, ast.Load) and isinstance(k.value, ast.Name) \
                and k.value.id in alias and k.value.id not in anders \
                and k.attr not in frei and not k.attr.startswith("__"):
            yield k.lineno, alias[k.value.id], k.attr


def pruefen(dateien: dict[str, bytes]) -> list[str]:
    """Maengel des Stands, leer = in Ordnung."""
    fehler: list[str] = []
    baeume: dict[str, ast.Module] = {}
    for pfad in sorted(dateien):
        inhalt = dateien[pfad]
        if pfad.endswith(".json"):
            if pfad.startswith("backend/") or pfad.endswith("/skill.json"):
                try:
                    json.loads(inhalt.decode("utf-8"))
                except ValueError as e:
                    fehler.append(f"{pfad}: kein gültiges JSON ({e})")
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                baum = ast.parse(inhalt, pfad)
                compile(baum, pfad, "exec", dont_inherit=True)
            baeume[pfad] = baum
        except (SyntaxError, ValueError, RecursionError) as e:
            fehler.append(f"{pfad}, Zeile {getattr(e, 'lineno', None) or '?'}: {getattr(e, 'msg', None) or e}")

    module = {_modul(p): p for p in dateien if p.endswith(".py")}
    # Paket ohne __init__.py (Namensraum-Paket): der Ordner allein genuegt.
    ordner = {m.rsplit(".", i)[0] for m in module for i in range(1, m.count(".") + 1)}
    gebunden: dict[str, set[str] | None] = {}

    def kennt(modul: str, name: str) -> bool:
        if f"{modul}.{name}" in module or f"{modul}.{name}" in ordner:
            return True
        ziel = module.get(modul)
        if ziel is not None and ziel not in baeume:
            return True                           # schon als Syntaxfehler gemeldet
        if modul not in gebunden:
            gebunden[modul] = _namen(baeume[ziel]) if ziel else set()
        return gebunden[modul] is None or name in gebunden[modul]

    for pfad, baum in baeume.items():
        alias: dict[str, str] = {}
        fremd: set[str] = set()
        for zeile, modul, name, als in _importe(pfad, baum):
            if modul.split(".")[0] != "backend":
                fremd.add(als or modul.split(".")[0])
                continue
            if modul not in module and modul not in ordner:
                fehler.append(f"{pfad}, Zeile {zeile}: das Modul {modul} fehlt")
                continue
            if name == "*" or (name is None and not als):
                continue
            if name is not None and not kennt(modul, name):
                fehler.append(f"{pfad}, Zeile {zeile}: {modul} kennt {name} nicht")
                continue
            ziel = modul if name is None else f"{modul}.{name}"
            if ziel in module and alias.get(als, ziel) == ziel:
                alias[als] = ziel
            else:
                fremd.add(als)
        for zeile, modul, name in _zugriffe(baum, {a: m for a, m in alias.items() if a not in fremd}):
            if not kennt(modul, name):
                fehler.append(f"{pfad}, Zeile {zeile}: {modul} kennt {name} nicht")
    return fehler


def _kern(meldung: str) -> str:
    """Meldung ohne Zeilennummer: sie verschiebt sich mit jeder Aenderung darueber."""
    return re.sub(r", Zeile \S+:", ":", meldung)


def neue_maengel(neu: dict[str, bytes], alt) -> list[str]:
    """Maengel von ``neu``, die der laufende Stand nicht schon hat. ``alt`` ist eine
    Funktion (liefert dessen Dateien) – gebraucht wird sie nur, wenn es Maengel gibt."""
    fehler = pruefen(neu)
    if not fehler:
        return []
    bekannt = {_kern(m) for m in pruefen(alt())}
    return [m for m in fehler if _kern(m) not in bekannt]
