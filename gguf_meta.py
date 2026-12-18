"""Lettura veloce dei metadati di un file GGUF (solo l'intestazione, senza caricare i pesi).

Serve al launcher per capire l'architettura di un modello e abbinare il file della vista (mmproj)
giusto anche quando si trova in un'altra cartella (es. versioni uncensored dello stesso modello).
"""
import struct
from functools import lru_cache
from pathlib import Path

_SCALARI = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_STRING, _ARRAY = 8, 9


def _leggi(f, fmt):
    n = struct.calcsize(fmt)
    data = f.read(n)
    if len(data) != n:
        raise ValueError("file troncato")
    return struct.unpack(fmt, data)[0]


def _stringa(f):
    n = _leggi(f, "<Q")
    if n > 1 << 24:
        raise ValueError("stringa troppo lunga")
    return f.read(n).decode("utf-8", "replace")


def _valore(f, tipo):
    if tipo in _SCALARI:
        return _leggi(f, _SCALARI[tipo])
    if tipo == _STRING:
        return _stringa(f)
    if tipo == _ARRAY:
        sub = _leggi(f, "<I")
        n = _leggi(f, "<Q")
        if sub in _SCALARI:  # salto gli array numerici (es. il vocabolario): non servono
            f.seek(struct.calcsize(_SCALARI[sub]) * n, 1)
        elif sub == _STRING:
            for _ in range(n):
                f.seek(_leggi(f, "<Q"), 1)
        else:
            for _ in range(n):
                _valore(f, sub)
        return None
    raise ValueError(f"tipo GGUF sconosciuto {tipo}")


@lru_cache(maxsize=512)
def _meta_cache(path: str, mtime: float) -> dict:
    meta = {}
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            return meta
        _leggi(f, "<I")  # versione
        _leggi(f, "<Q")  # numero di tensori
        n_kv = _leggi(f, "<Q")
        for _ in range(n_kv):
            chiave = _stringa(f)
            valore = _valore(f, _leggi(f, "<I"))
            if valore is not None:
                meta[chiave] = valore
    return meta


def metadati(path) -> dict:
    """Metadati del GGUF ({} se il file non si legge)."""
    try:
        p = Path(path)
        return _meta_cache(str(p), p.stat().st_mtime)
    except Exception:
        return {}


def architettura(path) -> str:
    return str(metadati(path).get("general.architecture", ""))


def dimensione_testo(path):
    """Dimensione dei vettori del modello di testo (embedding_length), None se sconosciuta."""
    meta = metadati(path)
    arch = meta.get("general.architecture", "")
    return meta.get(f"{arch}.embedding_length")


def info_vista(path) -> dict:
    """Per un file mmproj: dimensione d'uscita del proiettore e tipo, per capire con quali modelli va."""
    meta = metadati(path)
    return {
        "proiezione": meta.get("clip.vision.projection_dim") or meta.get("clip.audio.projection_dim"),
        "tipo": meta.get("clip.projector_type") or meta.get("clip.vision.projector_type") or "",
        "nome": meta.get("general.name") or meta.get("general.basename") or "",
    }
