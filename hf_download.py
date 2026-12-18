"""Ricerca e scarico di modelli GGUF da Hugging Face (solo libreria standard).

Usato da launcher.py: elenca i file .gguf di un modello, li scarica con ripresa
dei download interrotti e non manda mai il token fuori da Hugging Face.
"""
from __future__ import annotations

import errno
import http.client
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HF_BASE = "https://huggingface.co"
USER_AGENT = "launcher-llama/1.0"
CHUNK = 1024 * 1024
MAX_RETRY = 5

_SHARD = re.compile(r"^(.*)-(\d+)-of-(\d+)\.gguf$", re.I)
_NAME = r"[\w.\-]+"
_URL = re.compile(
    rf"^(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/({_NAME})/({_NAME})(?::({_NAME}))?"
    rf"(?:/(?:blob|resolve|tree)/[^/]+/?(.*))?$",
    re.I,
)
_PLAIN = re.compile(rf"^({_NAME})/({_NAME})(?::({_NAME}))?$")


class DownloadError(Exception):
    """Errore da mostrare all'utente così com'è."""


class Cancelled(Exception):
    """Download interrotto dall'utente."""


class _Incomplete(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# ------------------------------------------------------------------ utilità
def fmt_size(n) -> str:
    n = float(n)
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= div:
            return f"{n / div:.1f} {unit}"
    return f"{int(n)} B"


def fmt_time(sec) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min"
    return f"{sec // 3600} h {sec % 3600 // 60} min"


def parse_input(text: str):
    """Da un link o da «proprietario/nome» ricava (repo, suggerimento) oppure None.

    Il suggerimento è il file indicato nel link o la quantizzazione dopo i due punti
    (hf.co/proprietario/nome:Q4_K_M) e serve a preselezionare il file giusto.
    """
    t = (text or "").strip().strip("\"'")
    t = re.split(r"[?#]", t, maxsplit=1)[0].rstrip("/")
    m = _URL.match(t)
    if m:
        owner, repo, quant, path = m.groups()
        return f"{owner}/{repo}", urllib.parse.unquote(path or quant or "")
    m = _PLAIN.match(t)
    if m:
        owner, repo, quant = m.groups()
        return f"{owner}/{repo}", quant or ""
    return None


def _http_message(code: int) -> str:
    return {
        401: "Serve un token Hugging Face (oppure il token non è valido) per questo modello.",
        403: "Accesso negato: apri la pagina del modello su Hugging Face, accetta le condizioni "
             "d'uso e inserisci un tuo token.",
        404: "Modello o file non trovato: controlla il link.",
        429: "Troppe richieste a Hugging Face: riprova fra qualche minuto.",
    }.get(code, f"Hugging Face ha risposto con errore {code}.")


def _open(url: str, token: str = "", timeout: float = 30, extra: dict | None = None):
    """Apre l'URL seguendo i reindirizzamenti a mano.

    Il token viene mandato solo al sito di partenza: i file veri stanno su un CDN che
    rifiuta le richieste con un'intestazione Authorization che non si aspetta.
    """
    headers = {"User-Agent": USER_AGENT}
    if extra:
        headers.update(extra)
    origin = urllib.parse.urlsplit(url).netloc
    opener = urllib.request.build_opener(_NoRedirect)
    for _ in range(6):
        h = dict(headers)
        if token and urllib.parse.urlsplit(url).netloc == origin:
            h["Authorization"] = "Bearer " + token
        try:
            return opener.open(urllib.request.Request(url, headers=h), timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                e.close()
                continue
            raise
    raise DownloadError("Troppi reindirizzamenti da Hugging Face.")


# ------------------------------------------------------------------ elenco
def list_files(repo: str, token: str = "", base: str | None = None) -> list:
    """File .gguf del modello: lista di {"path", "size"}."""
    base = base or HF_BASE
    url = f"{base}/api/models/{urllib.parse.quote(repo)}/tree/main?recursive=true"
    out = []
    while url:
        try:
            with _open(url, token) as r:
                data = json.loads(r.read().decode("utf-8"))
                link = r.headers.get("Link", "")
        except urllib.error.HTTPError as e:
            raise DownloadError(_http_message(e.code)) from e
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise DownloadError(f"Impossibile contattare Hugging Face: {e}") from e
        except ValueError as e:
            raise DownloadError("Risposta non valida da Hugging Face.") from e
        for item in data:
            path = item.get("path", "")
            if item.get("type") == "file" and path.lower().endswith(".gguf"):
                size = (item.get("lfs") or {}).get("size") or item.get("size") or 0
                out.append({"path": path, "size": int(size)})
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = urllib.parse.urljoin(url, m.group(1)) if m else None
    return out


def group_files(files: list) -> list:
    """Raggruppa i GGUF divisi in parti (-00001-of-00003) in una sola voce."""
    shards: dict = {}
    entries = []
    for f in files:
        m = _SHARD.match(f["path"])
        if m:
            shards.setdefault((m.group(1), int(m.group(3))), []).append(f)
        else:
            entries.append({"name": f["path"], "parts": [f]})
    for parts in shards.values():
        parts.sort(key=lambda f: f["path"])
        entries.append({"name": parts[0]["path"], "parts": parts})
    for e in entries:
        e["size"] = sum(p["size"] for p in e["parts"])
        label = e["name"]
        if len(e["parts"]) > 1:
            label += f"  ({len(e['parts'])} parti)"
        if "mmproj" in e["name"].lower():
            label += "  (visione: non serve per programmare)"
        e["label"] = label
    entries.sort(key=lambda e: e["name"].lower())
    return entries


def already_downloaded(dest_dir, entry) -> int:
    """Byte già presenti sul disco (file completi o parziali) per questa voce."""
    total = 0
    for p in entry["parts"]:
        final = Path(dest_dir) / p["path"]
        part = final.with_name(final.name + ".part")
        if final.is_file() and final.stat().st_size == p["size"]:
            total += p["size"]
        elif part.is_file():
            total += min(part.stat().st_size, p["size"])
    return total


def free_space(path) -> int:
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return shutil.disk_usage(p).free


# ------------------------------------------------------------------ scarico
def download_file(repo, path, dest, expected, token, cancel: threading.Event, on_bytes, base=None):
    """Scarica un file riprendendo da dove era arrivato. on_bytes(delta, nuovi)."""
    base = base or HF_BASE
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if expected and dest.is_file() and dest.stat().st_size == expected:
        on_bytes(expected, False)
        return dest
    part = dest.with_name(dest.name + ".part")
    url = f"{base}/{urllib.parse.quote(repo)}/resolve/main/{urllib.parse.quote(path)}"
    reported = 0
    attempts = 0
    while True:
        offset = part.stat().st_size if part.exists() else 0
        if expected and offset > expected:
            part.unlink()
            offset = 0
        on_bytes(offset - reported, False)
        reported = offset
        if expected and offset == expected:
            break
        err = ""
        try:
            headers = {"Range": f"bytes={offset}-"} if offset else None
            with _open(url, token, extra=headers) as r:
                if offset and r.status != 206:  # il server ha ignorato Range: si riparte da zero
                    offset = 0
                    on_bytes(-reported, False)
                    reported = 0
                with open(part, "ab" if offset else "wb") as f:
                    while True:
                        if cancel.is_set():
                            raise Cancelled()
                        chunk = r.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        offset += len(chunk)
                        reported += len(chunk)
                        on_bytes(len(chunk), True)
            if expected and offset != expected:
                raise _Incomplete("file incompleto")
        except urllib.error.HTTPError as e:
            if e.code == 416 and part.exists():
                part.unlink()  # intervallo non valido: si riparte da zero
                err = "intervallo non valido"
            else:
                raise DownloadError(_http_message(e.code)) from e
        except (_Incomplete, urllib.error.URLError, http.client.HTTPException, OSError) as e:
            if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                raise DownloadError("Spazio su disco esaurito.") from e
            err = str(e)
        else:
            break
        attempts += 1
        if attempts > MAX_RETRY:
            raise DownloadError(
                f"Download interrotto dalla rete ({err}). Premi di nuovo «Scarica»: riparte da dove era arrivato."
            )
        if cancel.wait(min(2 * attempts, 8)):
            raise Cancelled()
    os.replace(part, dest)
    return dest


def download_entry(repo, entry, dest_dir, token, cancel, progress, base=None) -> list:
    """Scarica tutte le parti di una voce. progress(scaricati, totale, byte_al_secondo)."""
    total = entry["size"]
    st = {"done": 0, "fresh": 0, "t": time.monotonic(), "f": 0, "speed": 0.0, "sent": 0.0}

    def on_bytes(delta, fresh):
        st["done"] += delta
        if fresh:
            st["fresh"] += delta
        now = time.monotonic()
        if now - st["sent"] >= 0.4:
            dt = now - st["t"]
            if dt > 0:
                inst = (st["fresh"] - st["f"]) / dt
                st["speed"] = inst if not st["speed"] else 0.6 * st["speed"] + 0.4 * inst
            st["t"], st["f"], st["sent"] = now, st["fresh"], now
            progress(st["done"], total, st["speed"])

    paths = []
    for p in entry["parts"]:
        paths.append(
            download_file(repo, p["path"], Path(dest_dir) / p["path"], p["size"], token, cancel, on_bytes, base)
        )
    progress(total or st["done"], total or st["done"], 0.0)
    return paths
