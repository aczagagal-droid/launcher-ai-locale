"""Archivio delle conversazioni: un file JSON per conversazione, in conversazioni/.

Le conversazioni restano sul tuo PC, in chiaro. Eliminare una conversazione la sposta in
conversazioni/_cestino/ (non viene cancellata): per recuperarla basta rimetterla nella cartella.
"""
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DIR = Path(os.getenv("CONVERSAZIONI_DIR", str(BASE / "conversazioni")))
TRASH = DIR / "_cestino"
_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
MAX_TITLE = 60


# ------------------------------------------------------------------- utilità
def _path(cid: str) -> Path:
    if not _ID.match(cid or ""):
        raise ValueError("conversazione non valida")
    return DIR / f"{cid}.json"


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


def _text(content) -> str:
    """Il contenuto di un messaggio può essere testo o (in Gradio 6) una lista di parti."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return str(content.get("text", "")) if content.get("type", "text") == "text" else ""
    if isinstance(content, (list, tuple)):
        return " ".join(t for t in (_text(c) for c in content) if t).strip()
    return ""


def clean_messages(history) -> list[dict]:
    """Messaggi in forma semplice e salvabile: ruolo, testo e (per ragionamenti e strumenti) il titolo."""
    out = []
    for m in history or []:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        item = {"role": m["role"], "content": _text(m.get("content"))}
        meta = m.get("metadata")
        if isinstance(meta, dict) and meta.get("title"):
            item["metadata"] = {"title": str(meta["title"]), "status": "done"}
            if isinstance(meta.get("duration"), (int, float)):
                item["metadata"]["duration"] = float(meta["duration"])
        out.append(item)
    return out


def title_from(messages: list[dict]) -> str:
    for m in messages:
        if m["role"] == "user" and not m.get("metadata") and m["content"].strip():
            t = re.sub(r"\s+", " ", m["content"]).strip()
            return t if len(t) <= MAX_TITLE else t[: MAX_TITLE - 1].rstrip() + "…"
    return "Nuova conversazione"


def _write(path: Path, data: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)  # scrittura atomica: un'interruzione non lascia file a metà


# ------------------------------------------------------------------ archivio
def save(cid, history, title=None):
    """Salva (o aggiorna) la conversazione. Restituisce (id, titolo)."""
    messages = clean_messages(history)
    now = datetime.now().isoformat(timespec="seconds")
    created, saved_title = now, None
    if cid:
        try:
            old = json.loads(_path(cid).read_text(encoding="utf-8"))
            created, saved_title = old.get("created", now), old.get("title")
        except (OSError, ValueError):
            pass
    cid = cid or new_id()
    final = (title or saved_title or title_from(messages)).strip()[:MAX_TITLE] or "Nuova conversazione"
    _write(_path(cid), {"id": cid, "title": final, "created": created, "updated": now, "messages": messages})
    return cid, final


def load(cid: str) -> dict:
    data = json.loads(_path(cid).read_text(encoding="utf-8"))
    data["messages"] = clean_messages(data.get("messages"))
    return data


def get_title(cid) -> str:
    try:
        return load(cid)["title"]
    except Exception:
        return ""


def list_conversations() -> list[dict]:
    """Conversazioni salvate, dalla più recente. I file illeggibili vengono saltati."""
    out = []
    if DIR.is_dir():
        for p in DIR.glob("*.json"):
            if not _ID.match(p.stem):
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                out.append({"id": p.stem, "title": str(d.get("title") or "Senza titolo"),
                            "updated": str(d.get("updated", ""))})
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda c: c["updated"], reverse=True)


def rename(cid: str, title: str) -> str:
    title = re.sub(r"\s+", " ", title or "").strip()[:MAX_TITLE]
    if not title:
        raise ValueError("il titolo non può essere vuoto")
    data = load(cid)
    _write(_path(cid), {**data, "title": title})
    return title


def delete(cid: str) -> Path:
    """Sposta la conversazione nel cestino. Restituisce il nuovo percorso."""
    src = _path(cid)
    if not src.is_file():
        raise ValueError("conversazione non trovata")
    TRASH.mkdir(parents=True, exist_ok=True)
    dst = TRASH / src.name
    shutil.move(str(src), str(dst))
    return dst


def to_markdown(cid: str) -> str:
    d = load(cid)
    lines = [f"# {d['title']}", "", f"Conversazione del {d.get('created', '')[:16].replace('T', ' ')}", ""]
    for m in d["messages"]:
        meta = m.get("metadata")
        if meta:
            lines += [f"> **{meta['title']}**", ">", *(f"> {ln}" for ln in m["content"].splitlines()), ""]
        else:
            lines += [f"**{'Tu' if m['role'] == 'user' else 'Assistente'}**", "", m["content"], ""]
    return "\n".join(lines)


def export_markdown(cid: str) -> str:
    """Scrive la conversazione in un file .md temporaneo e ne restituisce il percorso."""
    d = load(cid)
    slug = re.sub(r"[^a-z0-9]+", "-", d["title"].lower()).strip("-")[:40] or "conversazione"
    out = Path(tempfile.gettempdir()) / f"{slug}.md"
    out.write_text(to_markdown(cid), encoding="utf-8")
    return str(out)
