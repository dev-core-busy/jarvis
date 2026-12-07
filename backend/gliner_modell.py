"""GLiNER-Modell fuer den Anonymisierer: feste Revision, Pruefsumme je Datei, offline geladen.

ANLASS (Mythos P17, 2026-12-07): der Hilfsprozess rief ``GLiNER.from_pretrained(<Name>)`` –
geladen wurde, was der Hub unter diesem Namen gerade fuehrt, ohne Revision und ohne
Pruefsumme, dazu Tokenizer und Konfiguration des Basismodells (``microsoft/mdeberta-v3-base``)
aus dem Netz. ``pytorch_model.bin`` ist ein Pickle; wer das Archiv oder den Weg dorthin
kontrolliert, bestimmt, was der Hilfsprozess laedt.

JETZT (wie bei den Piper-Stimmen, ``sprachausgabe.py``):
  * Der KATALOG ist fest: Revision (Commit) und Groesse + sha256 je Datei. Ein Modellname,
    der nicht darin steht, wird nicht geladen.
  * Der DIENST legt die Dateien in ``data/anonym/gliner/<kennung>/`` ab – aus dem
    Hugging-Face-Cache, wenn die Datei dort schon liegt und die Pruefsumme passt, sonst per
    GET auf die feste Revision. Was nicht passt, wird verworfen.
  * Der Ordner ist so gebaut, dass GLiNER NICHTS mehr nachladen muss: der Tokenizer des
    Basismodells liegt daneben (GLiNER nimmt ihn, sobald ``tokenizer_config.json`` im
    Modellordner steht), und in ``gliner_config.json`` zeigt ``model_name`` auf diesen Ordner
    (dort liegt die ``config.json`` des Basismodells). Das ist die EINZIGE Aenderung an einer
    geprueften Datei; das Original bleibt als ``gliner_config.orig.json`` daneben.
  * Der Hilfsprozess laeuft mit ``HF_HUB_OFFLINE=1`` und nimmt nur einen Ordner unter
    ``WURZEL`` an (``anonym_helfer.gliner``).

Die Pruefsummen sind gegen eine zweite Quelle geprueft: LFS-sha256 laut Hub-API, die
kleinen Dateien per Git-Blob-Kennung gegen den HF-Cache auf DEV.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent / "data" / "anonym" / "gliner"
ARCHIV = "https://huggingface.co"
FERTIG = ".fertig"

# Modellname (wie in der Skill-Einstellung) -> Herkunft. "basis": Dateien des Encoders, die
# GLiNER sonst unter ``model_name`` aus dem Netz holte.
KATALOG: dict[str, dict] = {
    "urchade/gliner_multi_pii-v1": {
        "kennung": "gliner_multi_pii-v1-1fcf13e85f4e",
        "repo": "urchade/gliner_multi_pii-v1",
        "revision": "1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d",
        "dateien": {
            "gliner_config.json": (478, "2088bee85f50849dea2ab4cf411ab5cf3aaaf7c8a45c23412035978b2bc02801"),
            "pytorch_model.bin": (1155900362, "3003753fba99e40645cf088c7367a2c6211fc174897dc64f1f9c147c29d18d2d"),
        },
        "basis": {
            "repo": "microsoft/mdeberta-v3-base",
            "revision": "a0484667b22365f84929a935b5e50a51f71f159d",
            "dateien": {
                "config.json": (579, "bcffcd343dc5efa5ef2d5a58d2b405eed108f01cc45b48d0a907b333ec41801f"),
                "spm.model": (4305025, "13c8d666d62a7bc4ac8f040aab68e942c861f93303156cc28f5c7e885d86d6e3"),
                "tokenizer_config.json": (52, "3f3978e0c036f2c2588cac34a6047cbb0af0b0dc1814254e291028529805496d"),
            },
        },
    },
}
VORGABE = "urchade/gliner_multi_pii-v1"

_sperre = threading.Lock()
_laeuft: set[str] = set()
_fehler: dict[str, str] = {}


def eintrag(name: str) -> dict | None:
    return KATALOG.get(str(name or "").strip() or VORGABE)


def ordner(name: str) -> Path | None:
    e = eintrag(name)
    return WURZEL / e["kennung"] if e else None


def _alle(e: dict):
    """(Repo, Revision, Dateiname, Groesse, sha256) ueber Modell und Basis."""
    for quelle in (e, e["basis"]):
        for datei, (groesse, sha) in quelle["dateien"].items():
            yield quelle["repo"], quelle["revision"], datei, groesse, sha


def bereit(name: str) -> Path | None:
    """Ordner, wenn das Modell vollstaendig und unveraendert abgelegt ist – sonst None.

    Geprueft werden Marke und Groessen (billig, bei jedem Auftrag); die Pruefsumme
    rechnet das Ablegen. Eine geaenderte Groesse heisst: neu ablegen."""
    e, o = eintrag(name), ordner(name)
    if not e or not (o / FERTIG).is_file():
        return None
    for _repo, _rev, datei, groesse, _sha in _alle(e):
        p = o / datei
        if datei == "gliner_config.json":
            p = o / "gliner_config.orig.json"
        try:
            if p.is_symlink() or p.stat().st_size != groesse:
                return None
        except OSError:
            return None
    return o


def zustand(name: str) -> dict:
    """Fuer Einstellungen und Fehlergrund: bekannt / bereit / laeuft / fehler."""
    e = eintrag(name)
    if not e:
        return {"bekannt": False, "bereit": False, "laeuft": False,
                "fehler": "Dieses Modell steht nicht im geprüften Katalog"}
    k = e["kennung"]
    with _sperre:
        return {"bekannt": True, "bereit": bereit(name) is not None, "laeuft": k in _laeuft,
                "fehler": _fehler.get(k, "")}


def _cache_datei(repo: str, rev: str, datei: str) -> Path | None:
    """Datei im Hugging-Face-Cache des Dienstes (frueherer Ladeweg), falls vorhanden."""
    basis = os.environ.get("HF_HUB_CACHE") or os.path.join(
        os.environ.get("HF_HOME") or os.path.expanduser("~/.cache/huggingface"), "hub")
    p = Path(basis) / ("models--" + repo.replace("/", "--")) / "snapshots" / rev / datei
    return p if p.is_file() else None


def _kopieren(von: Path, ziel: Path, groesse: int, sha: str) -> None:
    """Aus dem Cache uebernehmen – nur bei passender Groesse und Pruefsumme."""
    teil = ziel.with_name(ziel.name + ".teil")
    h = hashlib.sha256()
    try:
        with open(von, "rb") as q, open(teil, "wb") as z:
            while True:
                stueck = q.read(1 << 20)
                if not stueck:
                    break
                h.update(stueck)
                z.write(stueck)
        if teil.stat().st_size != groesse or h.hexdigest() != sha:
            raise ValueError("Pruefsumme passt nicht")
        os.replace(teil, ziel)
    finally:
        try:
            teil.unlink()
        except FileNotFoundError:
            pass


def ablegen(name: str) -> Path:
    """Modell vollstaendig und geprueft ablegen (blockierend). Wirft bei jedem Fehler."""
    e = eintrag(name)
    if not e:
        raise ValueError("Modell nicht im Katalog")
    from backend.sprachausgabe import _hole  # noqa: PLC0415 – dieselbe gepruefte Ladefunktion
    o = WURZEL / e["kennung"]
    o.mkdir(parents=True, exist_ok=True)
    try:
        (o / FERTIG).unlink()
    except FileNotFoundError:
        pass
    for repo, rev, datei, groesse, sha in _alle(e):
        ziel = o / ("gliner_config.orig.json" if datei == "gliner_config.json" else datei)
        cache = _cache_datei(repo, rev, datei)
        try:
            if cache is None:
                raise FileNotFoundError
            _kopieren(cache, ziel, groesse, sha)
        except (OSError, ValueError):
            _hole(f"{ARCHIV}/{repo}/resolve/{rev}/{datei}", ziel, groesse, sha)
    # Die eine Abweichung: der Encoder kommt aus diesem Ordner, nicht aus dem Netz
    cfg = json.loads((o / "gliner_config.orig.json").read_text(encoding="utf-8"))
    cfg["model_name"] = str(o)
    tmp = o / "gliner_config.json.teil"
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.replace(tmp, o / "gliner_config.json")
    (o / FERTIG).write_text(e["revision"] + "\n", encoding="utf-8")
    return o


def laden_starten(name: str) -> bool:
    """Ablegen im Hintergrund anstossen (einmal je Modell). True, wenn es jetzt laeuft."""
    e = eintrag(name)
    if not e or bereit(name):
        return False
    k = e["kennung"]
    with _sperre:
        if k in _laeuft:
            return True
        _laeuft.add(k)
        _fehler.pop(k, None)

    def _lauf() -> None:
        try:
            ablegen(name)
            print(f"[Anonymisierer] GLiNER-Modell {k} geprueft abgelegt", flush=True)
        except Exception as ex:  # noqa: BLE001
            with _sperre:
                _fehler[k] = f"{type(ex).__name__}: {str(ex)[:200]}"
            print(f"[Anonymisierer] GLiNER-Modell {k} nicht abgelegt: {_fehler[k]}", flush=True)
        finally:
            with _sperre:
                _laeuft.discard(k)

    threading.Thread(target=_lauf, name="gliner-modell", daemon=True).start()
    return True


def gueltiger_ordner(pfad: str) -> bool:
    """Darf der Hilfsprozess diesen Ordner laden? Nur eine Katalog-Kennung direkt unter WURZEL."""
    p = Path(str(pfad or ""))
    kennungen = {e["kennung"] for e in KATALOG.values()}
    return (p.is_absolute() and p.parent == WURZEL and p.name in kennungen
            and re.fullmatch(r"[A-Za-z0-9._-]+", p.name) is not None and (p / FERTIG).is_file())
