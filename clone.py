"""Libreria delle voci personalizzate + client del motore di clonazione (clone_server.py).

Ogni voce è una cartella in voci/personalizzate/<id>/ con:
  campione.wav  il campione audio (mono, 24 kHz, al massimo 30 secondi)
  testo.txt     cosa dice il campione (migliora molto la somiglianza)
  info.json     nome e durata
"""
import json
import os
import re
import shutil
import tempfile
import unicodedata
import urllib.error
import urllib.request
import uuid
import wave
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
VOICES_DIR = Path(os.getenv("VOCI_DIR", str(BASE / "voci" / "personalizzate")))
SERVICE_URL = os.getenv("CLONE_URL", "http://127.0.0.1:8765")
SAMPLE_RATE = 24000
MAX_SECONDS = 30
MIN_SECONDS = 2
_ID = re.compile(r"^[a-z0-9-]{1,40}$")


# ------------------------------------------------------------------- audio
def _decode_av(src: str, max_samples: int):
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks, total = [], 0
    with av.open(str(src)) as container:
        for frame in container.decode(container.streams.audio[0]):
            out = resampler.resample(frame)
            out = out if isinstance(out, list) else ([] if out is None else [out])
            for f in out:
                arr = f.to_ndarray().reshape(-1)
                chunks.append(arr)
                total += arr.size
            if total >= max_samples:
                break
    return np.concatenate(chunks) if chunks else None


def _decode_soundfile(src: str):
    import numpy as np
    import soundfile as sf

    data, rate = sf.read(str(src), dtype="float32", always_2d=True)
    data = data.mean(axis=1)
    if rate != SAMPLE_RATE and len(data):
        n = int(len(data) * SAMPLE_RATE / rate)
        data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
    return (np.clip(data, -1, 1) * 32767).astype(np.int16)


def to_wav(src: str, dst: Path) -> float:
    """Converte qualsiasi audio in wav mono 24 kHz (primi 30 secondi). Restituisce i secondi."""
    max_samples = SAMPLE_RATE * MAX_SECONDS
    try:
        try:
            samples = _decode_av(src, max_samples)
        except ImportError:
            samples = _decode_soundfile(src)
    except Exception:
        raise ValueError("non riesco a leggere l'audio: usa un file wav, mp3, m4a, flac o ogg")
    if samples is None or samples.size == 0:
        raise ValueError("l'audio è vuoto")
    samples = samples[:max_samples]
    seconds = samples.size / SAMPLE_RATE
    if seconds < MIN_SECONDS:
        raise ValueError("il campione è troppo corto: servono almeno 3 secondi di voce (meglio 10–30)")
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(samples.tobytes())
    return seconds


# ----------------------------------------------------------------- libreria
def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40].strip("-")
    return s or "voce"


def voice_dir(voice_id: str) -> Path:
    if not _ID.match(voice_id or ""):
        raise ValueError("voce non valida")
    d = VOICES_DIR / voice_id
    if not (d / "campione.wav").is_file():
        raise ValueError("voce non trovata")
    return d


def list_voices() -> list[dict]:
    out = []
    if VOICES_DIR.is_dir():
        for d in VOICES_DIR.iterdir():
            if d.is_dir() and _ID.match(d.name) and (d / "campione.wav").is_file():
                name = d.name
                try:
                    name = json.loads((d / "info.json").read_text(encoding="utf-8")).get("name", name)
                except Exception:
                    pass
                out.append({"id": d.name, "name": name})
    return sorted(out, key=lambda v: v["name"].lower())


def voice_choices() -> list[tuple[str, str]]:
    """Voci per il menù: (etichetta, valore), con il prefisso «clone:» davanti all'id."""
    return [(f"🎤 {v['name']}", f"clone:{v['id']}") for v in list_voices()]


def save_voice(name: str, audio_path: str, transcript: str):
    """Salva (o aggiorna) una voce. Restituisce (id, secondi, ha_trascrizione)."""
    name = (name or "").strip()
    if not name:
        raise ValueError("scrivi un nome per la voce")
    if not audio_path:
        raise ValueError("carica o registra prima un campione audio")
    voice_id = slugify(name)
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.gettempdir()) / f"campione_{uuid.uuid4().hex}.wav"
    try:
        seconds = to_wav(audio_path, tmp)
        d = VOICES_DIR / voice_id
        d.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), str(d / "campione.wav"))
    finally:
        tmp.unlink(missing_ok=True)
    text = (transcript or "").strip()
    (d / "testo.txt").write_text(text, encoding="utf-8")
    (d / "info.json").write_text(
        json.dumps(
            {"name": name, "seconds": round(seconds, 1), "created": datetime.now().isoformat(timespec="seconds")},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    return voice_id, seconds, bool(text)


def delete_voice(voice_id: str) -> None:
    """Elimina una voce personalizzata (solo dalla cartella delle voci dell'app)."""
    d = voice_dir(voice_id)
    if d.resolve().parent != VOICES_DIR.resolve():
        raise ValueError("percorso non valido")
    shutil.rmtree(d)


# ------------------------------------------------------------------- motore
def service_status() -> str:
    """'spento', 'caricamento' oppure 'pronto'."""
    try:
        with urllib.request.urlopen(SERVICE_URL + "/health", timeout=0.6) as r:
            info = json.loads(r.read())
    except Exception:
        return "spento"
    return "pronto" if info.get("ready") else "caricamento"


def service_ready() -> bool:
    return service_status() == "pronto"


def synthesize(text: str, voice_id: str, language: str = "Italian") -> str:
    """Genera il parlato con la voce indicata. Restituisce il percorso di un file .wav."""
    d = voice_dir(voice_id)
    ref_text = ""
    if (d / "testo.txt").is_file():
        ref_text = (d / "testo.txt").read_text(encoding="utf-8").strip()
    payload = json.dumps(
        {"text": text, "language": language, "ref_audio": str(d / "campione.wav"), "ref_text": ref_text}
    ).encode("utf-8")
    req = urllib.request.Request(
        SERVICE_URL + "/synthesize", data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", "")
        except Exception:
            msg = ""
        raise RuntimeError(msg or f"errore {e.code} dal motore voci")
    except urllib.error.URLError:
        raise RuntimeError("il motore delle voci personalizzate è spento")
    out = Path(tempfile.gettempdir()) / f"clone_{uuid.uuid4().hex}.wav"
    out.write_bytes(data)
    return str(out)
