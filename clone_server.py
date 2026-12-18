"""Motore delle voci personalizzate: Qwen3-TTS (modello Base) come servizio locale.

Gira nel suo ambiente virtuale (venv_voce), separato dall'app, perché richiede PyTorch.
Ascolta solo su 127.0.0.1 e rifiuta le richieste che arrivano da pagine web.

Uso:  python clone_server.py --voices-dir voci/personalizzate
"""
import argparse
import io
import json
import re
import threading
import traceback
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

MAX_BODY = 200_000
MAX_TEXT = 1500
CHUNK_CHARS = 250          # lunghezza massima di ogni pezzo sintetizzato
PAUSE_SECONDS = 0.2

state = {"model": None, "ready": False, "error": ""}
prompt_cache: dict = {}
gen_lock = threading.Lock()
ARGS = None


# ----------------------------------------------------------------------- testo
def split_text(text: str, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Divide il testo in pezzi di frasi intere, lunghi al massimo max_chars."""
    text = re.sub(r"\s+", " ", text).strip()
    pieces = []
    for sent in re.split(r"(?<=[.!?…])\s+", text):
        sent = sent.strip()
        while len(sent) > max_chars:
            cut = max(sent.rfind(", ", 0, max_chars), sent.rfind("; ", 0, max_chars),
                      sent.rfind(" ", 0, max_chars))
            cut = max_chars if cut <= 0 else cut + 1
            pieces.append(sent[:cut].strip())
            sent = sent[cut:].lstrip(" ,;")
        if sent:
            pieces.append(sent)
    packed, buf = [], ""
    for p in pieces:  # riunisce frasi brevi: meno chiamate e intonazione più naturale
        if buf and len(buf) + 1 + len(p) <= max_chars:
            buf += " " + p
        else:
            if buf:
                packed.append(buf)
            buf = p
    if buf:
        packed.append(buf)
    return packed


# ---------------------------------------------------------------------- modello
def load_model() -> None:
    try:
        import torch
        from qwen_tts import Qwen3TTSModel

        kwargs = {"dtype": getattr(torch, ARGS.dtype)}
        if ARGS.device != "cpu":
            kwargs["device_map"] = ARGS.device
        print(f"Carico {ARGS.model} su {ARGS.device} (la prima volta scarica il modello)…", flush=True)
        state["model"] = Qwen3TTSModel.from_pretrained(ARGS.model, **kwargs)
        state["ready"] = True
        print("Motore voci pronto.", flush=True)
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"
        print("ERRORE nel caricamento del motore voci:", state["error"], flush=True)


def resolve_ref(path: str) -> Path:
    """Il campione deve stare dentro la cartella delle voci."""
    root = Path(ARGS.voices_dir).resolve()
    ref = Path(path).resolve()
    if ref != root and root not in ref.parents:
        raise ValueError("campione fuori dalla cartella delle voci")
    if not ref.is_file():
        raise ValueError("campione non trovato")
    return ref


def get_prompt(ref: Path, ref_text: str):
    """Prepara (una volta sola) i dati della voce: con la trascrizione la somiglianza è migliore."""
    key = (str(ref), ref.stat().st_mtime_ns, ref_text)
    if key not in prompt_cache:
        if len(prompt_cache) > 8:
            prompt_cache.clear()
        prompt_cache[key] = state["model"].create_voice_clone_prompt(
            ref_audio=str(ref),
            ref_text=ref_text or None,
            x_vector_only_mode=not ref_text,
        )
    return prompt_cache[key]


def synthesize(text: str, language: str, ref_audio: str, ref_text: str) -> bytes:
    ref = resolve_ref(ref_audio)
    chunks = split_text(text)
    if not chunks:
        raise ValueError("testo vuoto")
    parts, sr = [], 24000
    with gen_lock:  # una sintesi alla volta sulla GPU
        prompt = get_prompt(ref, ref_text.strip())
        for chunk in chunks:
            wavs, sr = state["model"].generate_voice_clone(
                text=chunk, language=language, voice_clone_prompt=prompt,
                max_new_tokens=ARGS.max_new_tokens,
            )
            w = wavs[0]
            if hasattr(w, "detach"):
                w = w.detach().cpu().numpy()
            w = np.asarray(w, dtype=np.float32).reshape(-1)
            parts += [w, np.zeros(int(sr * PAUSE_SECONDS), dtype=np.float32)]
    pcm = (np.clip(np.concatenate(parts), -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(int(sr))
        f.writeframes(pcm.tobytes())
    return buf.getvalue()


# -------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "VociLocali/1.0"

    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _allowed(self) -> bool:
        """Rifiuta le richieste di pagine web (Origin) e di host diversi da quello locale."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if self.headers.get("Origin") or host not in ("127.0.0.1", "localhost"):
            self._json(403, {"error": "richiesta non consentita"})
            return False
        return True

    def do_GET(self):
        if not self._allowed():
            return
        if self.path == "/health":
            self._json(200, {"ready": state["ready"], "model": ARGS.model, "error": state["error"]})
        else:
            self._json(404, {"error": "non trovato"})

    def do_POST(self):
        if not self._allowed():
            return
        if self.path != "/synthesize":
            return self._json(404, {"error": "non trovato"})
        if not state["ready"]:
            return self._json(503, {"error": state["error"] or "il modello si sta ancora caricando"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return self._json(413, {"error": "richiesta troppo grande"})
            body = json.loads(self.rfile.read(length))
            audio = synthesize(
                text=str(body.get("text", "")).strip()[:MAX_TEXT],
                language=str(body.get("language") or "Italian"),
                ref_audio=str(body.get("ref_audio", "")),
                ref_text=str(body.get("ref_text") or ""),
            )
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        self._send(200, audio, "audio/wav")


def main() -> None:
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--device", default="cuda:0", help="cuda:0 oppure cpu")
    ap.add_argument("--dtype", default=None, choices=["bfloat16", "float16", "float32"])
    ap.add_argument("--voices-dir", required=True)
    ap.add_argument("--max-new-tokens", type=int, default=1200)
    ARGS = ap.parse_args()
    if ARGS.dtype is None:
        ARGS.dtype = "float32" if ARGS.device == "cpu" else "bfloat16"
    threading.Thread(target=load_model, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", ARGS.port), Handler)
    print(f"Motore voci in ascolto su 127.0.0.1:{ARGS.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
