"""Lettura ad alta voce di testi lunghi (capitoli), a parti, con le stesse voci della chat:
Kokoro (Sara, Nicola), voci personalizzate (Qwen3-TTS) e voce di Windows."""
import os
import re
import subprocess
import tempfile
import threading
import urllib.request
import uuid
import wave
from pathlib import Path

import numpy as np

import clone

BASE = Path(__file__).resolve().parent
KOKORO_DIR = Path(os.getenv("KOKORO_DIR", str(BASE / "voci")))
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
SPEED = float(os.getenv("TTS_SPEED", "1.0"))
CLONE_MAX_CHARS = int(os.getenv("CLONE_MAX_CHARS", "500"))
PART_CHARS = int(os.getenv("LETTORE_PART_CHARS", "2500"))  # circa 2-3 minuti di audio per parte

VOICES = [("Sara (donna)", "if_sara"), ("Nicola (uomo)", "im_nicola"), ("Voce di Windows (base)", "windows")]

_kokoro = None
_lock = threading.Lock()

_PS = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'it*' } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
$s.SetOutputToWaveFile($env:TTS_OUT)
$s.Speak($env:TTS_TEXT)
$s.Dispose()
"""


def voice_choices():
    return VOICES + clone.voice_choices()


def prepare(text: str) -> str:
    """Testo pulito per la lettura: niente markdown, note di sistema o righe vuote multiple."""
    text = re.sub(r"\*\(Nota:.*?\)\*", "", text or "", flags=re.S)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def sentences(text: str) -> list[str]:
    out = []
    for para in re.split(r"\n\s*\n", text):
        for s in re.split(r"(?<=[.!?…»])\s+", para.replace("\n", " ")):
            if s.strip():
                out.append(s.strip())
    return out


def split_parts(text: str, size: int = PART_CHARS) -> list[str]:
    """Divide il testo in parti di circa `size` caratteri, spezzando solo tra una frase e l'altra."""
    parts, cur = [], ""
    for s in sentences(prepare(text)):
        while len(s) > size:  # frase enorme: la taglio
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(s[:size])
            s = s[size:]
        if cur and len(cur) + len(s) + 1 > size:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {s}".strip()
    if cur:
        parts.append(cur)
    return parts


# ------------------------------------------------------------------ motori
def _download(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)


def load_kokoro():
    """Scarica (la prima volta) e carica Kokoro. Restituisce il modello o None."""
    global _kokoro
    with _lock:
        if _kokoro is not None:
            return _kokoro
        try:
            from kokoro_onnx import Kokoro

            KOKORO_DIR.mkdir(parents=True, exist_ok=True)
            for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
                if not (KOKORO_DIR / name).exists():
                    print(f"Scarico {name} (solo la prima volta)…", flush=True)
                    _download(KOKORO_URL + name, KOKORO_DIR / name)
            _kokoro = Kokoro(str(KOKORO_DIR / "kokoro-v1.0.onnx"), str(KOKORO_DIR / "voices-v1.0.bin"))
        except Exception as e:  # noqa: BLE001
            print("Voce neurale non disponibile:", e, flush=True)
    return _kokoro


def _write_wav(path: str, pcm: np.ndarray, rate: int) -> str:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype(np.int16).tobytes())
    return path


def _join_wavs(files: list[str], out: str) -> str:
    """Unisce file wav con gli stessi parametri, con una pausa breve tra l'uno e l'altro."""
    params, frames = None, []
    for f in files:
        with wave.open(f, "rb") as w:
            p = w.getparams()
            if params is None:
                params = p
            elif (p.nchannels, p.sampwidth, p.framerate) != (params.nchannels, params.sampwidth, params.framerate):
                raise RuntimeError("i pezzi audio hanno formati diversi")
            frames.append(w.readframes(w.getnframes()))
            frames.append(b"\x00" * (int(p.framerate * 0.15) * p.sampwidth * p.nchannels))
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(frames))
    return out


def _group(text: str, limit: int) -> list[str]:
    groups, cur = [], ""
    for s in sentences(text):
        for piece in ([s] if len(s) <= limit else [s[i:i + limit] for i in range(0, len(s), limit)]):
            if cur and len(cur) + len(piece) + 1 > limit:
                groups.append(cur)
                cur = ""
            cur = f"{cur} {piece}".strip()
    if cur:
        groups.append(cur)
    return groups


def synth_part(text: str, voice: str, out: str, should_stop=None) -> str:
    """Legge una parte e scrive il file wav `out`. Solleva RuntimeError se non riesce."""
    if voice.startswith("clone:"):
        files = []
        for g in _group(text, CLONE_MAX_CHARS):
            if should_stop and should_stop():
                raise RuntimeError("fermato")
            files.append(clone.synthesize(g, voice[6:]))
        return _join_wavs(files, out)
    if voice != "windows":
        k = load_kokoro()
        if k is None:
            raise RuntimeError("la voce neurale (Kokoro) non è disponibile (manca il download o il pacchetto kokoro-onnx): scegli «Voce di Windows» nel menu Voce, oppure apri prima l'assistente una volta per scaricarla")
        chunks, rate = [], 24000
        for s in sentences(text):
            if should_stop and should_stop():
                raise RuntimeError("fermato")
            samples, rate = k.create(s[:500], voice=voice, speed=SPEED, lang="it")
            chunks += [samples, np.zeros(int(rate * 0.15), dtype=np.float32)]
        pcm = (np.clip(np.concatenate(chunks), -1, 1) * 32767) if chunks else np.zeros(1)
        return _write_wav(out, pcm, rate)
    files = []
    for g in _group(text, 2500):
        if should_stop and should_stop():
            raise RuntimeError("fermato")
        f = os.path.join(tempfile.gettempdir(), f"tts_{uuid.uuid4().hex}.wav")
        subprocess.run(["powershell", "-NoProfile", "-Command", _PS], check=True, capture_output=True,
                       env={**os.environ, "TTS_OUT": f, "TTS_TEXT": g})
        files.append(f)
    return _join_wavs(files, out)
