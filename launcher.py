"""Launcher grafico (tkinter): scegli il modello GGUF, avvia llama-server e l'assistente.

Uso:  python launcher.py
"""
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
import urllib.error
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import clone
import gguf_meta
import gpu_utils
import hf_download

BASE = Path(__file__).resolve().parent
CONFIG_FILE = BASE / "launcher_config.json"
APP_PORT = 7860
NOVEL_PORT = 7861
COMPILER_PORT = 7862
N43_PORT = 7863  # N43 (agente) – diverso dall'assistente (7860)
N43_DIR_DEFAULT = str(BASE.parent / "N43")  # N43 è facoltativo: la cartella si sceglie nelle impostazioni avanzate
COMPILER_FILE = "minimax-h3-director-compiler1.html"
PROMPT_VIDEO_FILE = "comfyui_ollama.html"  # pagina «Prompt video in italiano» per ComfyUI
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULTS = {
    "llama_path": "",
    "model_dirs": [str(Path.home() / ".lmstudio" / "models")],
    "extra_models": [],
    "last_model": "",
    "ctx": "16384",
    "ngl": "99",
    "split": "2,1",
    "port": "8080",
    "whisper": "small",
    "auto_open": False,
    "llm_gpu": "",
    "voice_model": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
    "voice_gpu": "",
    "extra": "",
    "profile": "Automatico",
    "profiles": {},  # profili modificati dall'utente (si sommano a quelli predefiniti)
    "dl_dir": "",  # cartella dove si salvano i modelli scaricati da Hugging Face
    "claude_dir": "",  # cartella di lavoro di Claude Code
    "claude_model": "coder",  # nome del modello passato a Claude Code (con un solo modello caricato basta qualunque nome)
}

# Profili: un clic e si compilano tutte le impostazioni.
AUTO = "Automatico"
MANUAL = "Manuale"
SMALL = "Modello fino a 20 GB"
BIG = "Modello grande (oltre 20 GB, usa anche la RAM)"
VECCHI_NOMI = {"Modello piccolo (tutto in GPU)": SMALL, "Modello grande 70B (GPU + RAM)": BIG}
DEV = "Sviluppo 30B (tutto in GPU)"
MOE = "MoE grande 80B (GPU + RAM)"
BIG_GB = 20.0  # in «Automatico», oltre questa dimensione si usa il profilo grande
PROFILE_KEYS = ("ctx", "ngl", "split", "llm_gpu", "extra", "whisper", "voice_gpu")
BUILTIN_PROFILES = {
    SMALL: {
        "ctx": "16384", "ngl": "auto", "split": "", "llm_gpu": "",
        "extra": "", "whisper": "large-v3", "voice_gpu": "1",
    },
    BIG: {
        "ctx": "8192", "ngl": "auto", "split": "", "llm_gpu": "",
        "extra": "-t 16 -ctk q8_0 -ctv q8_0", "whisper": "small", "voice_gpu": "cpu",
    },
    # Per sviluppare con Claude Code: contesto ampio, modello (es. Qwen3-Coder 30B-A3B) tutto in VRAM.
    DEV: {
        "ctx": "65536", "ngl": "99", "split": "2,1", "llm_gpu": "",
        "extra": "-t 16 -fa on -ctk q8_0 -ctv q8_0 --alias coder",
        "whisper": "small", "voice_gpu": "cpu",
    },
    # MoE più grandi della VRAM (es. Qwen3-Coder-Next 80B): gli esperti restano in RAM.
    # Regola --n-cpu-moe: più alto = meno VRAM usata, più basso = più veloce.
    MOE: {
        "ctx": "65536", "ngl": "99", "split": "2,1", "llm_gpu": "",
        "extra": "-t 16 -fa on -ctk q8_0 -ctv q8_0 --n-cpu-moe 20 --alias coder",
        "whisper": "small", "voice_gpu": "cpu",
    },
}


def all_profiles(cfg: dict) -> dict:
    """Profili predefiniti + quelli salvati dall'utente (che hanno la precedenza)."""
    merged = {k: dict(v) for k, v in BUILTIN_PROFILES.items()}
    for name, values in (cfg.get("profiles") or {}).items():
        if name in (AUTO, MANUAL) or not isinstance(values, dict):
            continue
        merged[name] = {
            **merged.get(name, {}),
            **{k: str(v) for k, v in values.items() if k in PROFILE_KEYS},
        }
    return merged


# ------------------------------------------------------------------- utilità
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    # profili salvati con i nomi delle versioni precedenti
    profili = cfg.get("profiles") or {}
    for vecchio, nuovo in VECCHI_NOMI.items():
        if vecchio in profili and nuovo not in profili:
            profili[nuovo] = profili.pop(vecchio)
    cfg["profiles"] = profili
    cfg["profile"] = VECCHI_NOMI.get(cfg.get("profile"), cfg.get("profile"))
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def find_server(path_str: str):
    """Trova llama-server.exe a partire da un file, una cartella o dal PATH."""
    exe_name = "llama-server.exe" if os.name == "nt" else "llama-server"
    candidates = []
    if path_str:
        p = Path(path_str)
        if p.is_file():
            return p
        if p.is_dir():
            candidates.append(p / exe_name)
            try:
                candidates += list(p.rglob(exe_name))[:3]
            except Exception:
                pass
    candidates += [BASE / exe_name, Path("C:/llama.cpp") / exe_name]
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which("llama-server")
    return Path(found) if found else None


_SHARD = re.compile(r"-(\d+)-of-\d+\.gguf$", re.I)


def is_loadable(path: Path) -> bool:
    """Esclude i file mmproj (visione) e i pezzi successivi al primo dei GGUF divisi."""
    name = path.name.lower()
    if "mmproj" in name:
        return False
    m = _SHARD.search(name)
    return not (m and int(m.group(1)) != 1)


_PRECISIONE = re.compile(r"[-_.](bf16|f16|f32|fp16|fp32|q8_0|q4_k_m|q\d\w*)$", re.I)


def find_mmproj(model: Path):
    """
    Cerca il file della vista (mmproj) adatto al modello, nella stessa cartella.
    Lo abbina solo se il nome corrisponde al modello (es. mmproj-gemma-4-26B-A4B-it-BF16.gguf
    per gemma-4-26B-A4B-it-Q4_K_M.gguf); un mmproj senza nome del modello (es. mmproj-F16.gguf)
    viene usato solo se nella cartella c'e' un unico modello, per non abbinare file di altri modelli.
    """
    try:
        candidati = [p for p in model.parent.glob("*.gguf") if "mmproj" in p.name.lower()]
    except Exception:
        return None
    if not candidati:
        return None
    nome_modello = model.name.lower()
    adatti = []
    for p in candidati:
        base = re.sub(r"^mmproj[-_.]?", "", p.stem.lower())
        base = re.sub(r"[-_.]?mmproj$", "", base)
        base = _PRECISIONE.sub("", base)
        if re.fullmatch(r"(bf16|f16|f32|fp16|fp32|q8_0)?", base):
            base = ""  # solo la precisione (mmproj-F32.gguf): nome generico
        if base and base not in ("model",) and nome_modello.startswith(base):
            adatti.append(p)
        elif not base or base == "model":  # nome generico (mmproj-F16, mmproj-model-bf16…)
            modelli = [x for x in model.parent.glob("*.gguf") if is_loadable(x)]
            if len(modelli) == 1:
                adatti.append(p)
    # controllo di sicurezza: per Gemma e Qwen la vista deve avere la stessa dimensione del modello
    emb = gguf_meta.dimensione_testo(model)
    adatti = [p for p in adatti if _vista_compatibile(p, emb)]
    if not adatti:
        return None
    # a parita' preferisco la versione a 16 bit (piu' leggera della f32, qualita' equivalente)
    adatti.sort(key=lambda p: (0 if re.search(r"bf16|f16", p.name, re.I) else 1, p.stat().st_size))
    return adatti[0]


def _vista_compatibile(mmproj: Path, emb) -> bool:
    info = gguf_meta.info_vista(mmproj)
    if not emb or not info["proiezione"] or not re.match(r"gemma|qwen", info["tipo"] or ""):
        return True  # non verificabile: mi fido del nome/cartella
    return info["proiezione"] == emb


# ---- riconoscimento dei modelli (uncensored, vista, componenti che non sono chat)
UNCENSORED = re.compile(r"uncensor|abliterat|ablit|heretic|obliterat|dolphin|venice|unfilter|nsfw", re.I)
NON_CHAT_ARCH = {"", "bert", "nomic-bert", "jina-bert-v2", "mbart", "t5", "t5encoder", "dflash", "inkling2_loop"}
NON_CHAT_NOME = re.compile(r"text[-_]?encoder|imatrix|lora|embed|[-_]e5[-_]|^multilingual-e5", re.I)


def famiglia(testo: str) -> str:
    """Famiglia del modello dal nome: «gemma4-26b-a4b», «qwen3.8-27b», «gemma4-e4b»…"""
    s = re.sub(r"[\s_]+", "-", testo.lower())
    s = re.sub(r"^mmproj[-.]", "", s)
    s = re.sub(r"([a-z])-(\d)", r"\1\2", s)  # gemma-4 → gemma4
    m = re.match(r"(.*?(?:^|[-.])e?\d+(?:\.\d+)?b(?:-a\d+(?:\.\d+)?b)?)(?=$|[-.])", s)
    return m.group(1) if m else ""


def indice_viste(cartelle) -> list:
    """Tutti i file della vista presenti nelle cartelle dei modelli."""
    viste, visti = [], set()
    for d in cartelle:
        try:
            for p in Path(d).rglob("*.gguf"):
                if "mmproj" in p.name.lower() and str(p) not in visti:
                    visti.add(str(p))
                    info = gguf_meta.info_vista(p)
                    viste.append({"path": p, "famiglia": famiglia(p.stem), "proiezione": info["proiezione"]})
        except Exception:
            continue
    return viste


def trova_vista(model: Path, indice: list):
    """(file mmproj, spiegazione) oppure (None, ""). Prima la stessa cartella, poi un modello «gemello»
    (es. le versioni uncensored/heretic usano la vista del modello originale)."""
    p = find_mmproj(model)
    if p:
        return p, "dalla stessa cartella"
    meta = gguf_meta.metadati(model)
    fam = famiglia(model.stem) or famiglia(str(meta.get("general.base_model.0.name", "")))
    if not fam:
        return None, ""
    emb = gguf_meta.dimensione_testo(model)
    adatti = [v for v in indice if v["famiglia"] == fam and v["path"].parent != model.parent
              and (not emb or not v["proiezione"] or v["proiezione"] == emb)]
    if not adatti:
        return None, ""
    qat = "qat" in model.name.lower()
    adatti.sort(key=lambda v: (("qat" in v["path"].name.lower()) != qat,
                               0 if re.search(r"bf16|f16", v["path"].name, re.I) else 1))
    scelto = adatti[0]["path"]
    return scelto, f"presa dal modello originale ({scelto.parent.name})"


def descrivi_modello(model: Path, indice: list) -> dict:
    meta = gguf_meta.metadati(model)
    arch = str(meta.get("general.architecture", ""))
    chat = arch not in NON_CHAT_ARCH and not NON_CHAT_NOME.search(model.name)
    vista, motivo = trova_vista(model, indice) if chat else (None, "")
    return {
        "arch": arch, "chat": chat, "uncensored": bool(UNCENSORED.search(str(model))),
        "template": "tokenizer.chat_template" in meta, "vista": vista, "vista_motivo": motivo,
        "gb": total_size_gb(model),
    }


def template_di_riserva(model: Path, arch: str) -> str:
    """Formato della chat da usare se il modello non ha il suo (senza, llama-server risponde male)."""
    if arch.startswith("gemma"):
        return "gemma"
    if arch == "llama" and "llava" in model.name.lower():
        return "vicuna"
    if arch == "llama":
        return "llama3"
    return "chatml"


def scan_models(dirs, extra) -> list:
    found = {}
    for d in dirs:
        try:
            for p in Path(d).rglob("*.gguf"):
                if is_loadable(p):
                    found[str(p)] = p
        except Exception:
            continue
    for e in extra:
        p = Path(e)
        if p.is_file():
            found[str(p)] = p
    return sorted(found.values(), key=lambda p: p.name.lower())


def total_size_gb(path: Path) -> float:
    """Somma le dimensioni anche dei pezzi di un GGUF diviso."""
    try:
        m = _SHARD.search(path.name)
        if m:
            prefix = path.name[: m.start()]
            return sum(
                f.stat().st_size for f in path.parent.glob(prefix + "-*-of-*.gguf")
            ) / 1e9
        return path.stat().st_size / 1e9
    except Exception:
        return 0.0


def find_voice_python():
    """Python dell'ambiente delle voci (creato da installa_voci.bat), se esiste."""
    for p in (BASE / "venv_voce" / "Scripts" / "python.exe", BASE / "venv_voce" / "bin" / "python"):
        if p.is_file():
            return p
    return None


def gpu_env(gpu: str) -> dict:
    """Limita le schede visibili a un programma. I numeri sono quelli di nvidia-smi."""
    gpu = gpu.strip()
    if not gpu:
        return {}
    return {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": gpu}


def voice_command(py, model: str, gpu: str, port: int):
    """Comando e variabili d'ambiente per avviare il motore delle voci."""
    cpu = gpu.strip().lower() == "cpu"
    cmd = [
        str(py), str(BASE / "clone_server.py"), "--model", model, "--port", str(port),
        "--voices-dir", str(clone.VOICES_DIR), "--device", "cpu" if cpu else "cuda:0",
    ]
    env = {"PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if not cpu:
        env.update(gpu_env(gpu))
    return cmd, env


def sentence(error) -> str:
    """Messaggio d'errore come frase: maiuscola iniziale e punto finale."""
    s = str(error).strip()
    return (s[:1].upper() + s[1:]).rstrip(".") + "."


def transcribe_sample(path: str, model_name: str) -> str:
    """Trascrive i primi 30 secondi del campione (gli stessi che verranno salvati)."""
    from faster_whisper import WhisperModel

    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        clone.to_wav(path, Path(tmp))
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(tmp, language="it", vad_filter=True)
        return " ".join(seg.text.strip() for seg in segments).strip()
    finally:
        Path(tmp).unlink(missing_ok=True)


# ---- helper per il server HTTP del Prompt Compiler (con proxy llama-server) ----
_OLLAMA_PREFIX = "/ollama-api/"

def _make_compiler_handler(directory: Path, ollama_url="http://127.0.0.1:8080"):
    """Handler HTTP che:
    - serve i file statici dalla cartella del launcher
    - fa da proxy verso llama-server per i path che iniziano con /ollama-api/
      (es. /ollama-api/v1/models  →  http://127.0.0.1:8080/v1/models)
    Così l'HTML non fa mai fetch cross-origin e il CORS non è mai un problema.
    ollama_url può essere un testo o una funzione che restituisce l'indirizzo
    aggiornato (così se cambi porta del modello il ponte la segue).
    """

    class _Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def log_message(self, fmt, *args):
            pass  # silenzioso

        def _cors_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors_headers()
            self.end_headers()

        def _proxy(self):
            # Rimuove il prefisso /ollama-api e costruisce l'URL reale
            tail = self.path[len(_OLLAMA_PREFIX) - 1:]  # mantiene la / iniziale
            base = ollama_url() if callable(ollama_url) else ollama_url
            target = base.rstrip("/") + tail
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else None
            # HEAD non è supportato da Ollama → usiamo GET
            method = "GET" if self.command == "HEAD" else self.command
            req = urllib.request.Request(
                target,
                data=body,
                method=method,
                headers={k: v for k, v in self.headers.items()
                         if k.lower() not in ("host", "content-length")},
            )
            try:
                with urllib.request.urlopen(req, timeout=900) as resp:  # storyboard lunghi / modelli lenti
                    data = resp.read()
                    self.send_response(resp.status)
                    for k, v in resp.headers.items():
                        if k.lower() in ("content-type", "content-length"):
                            self.send_header(k, v)
                    self._cors_headers()
                    self.end_headers()
                    self.wfile.write(data)
            except urllib.error.HTTPError as e:
                data = e.read()
                self.send_response(e.code)
                self._cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                msg = str(e).encode()
                self.send_response(502)
                self._cors_headers()
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(msg)

        def do_HEAD(self):
            if self.path.startswith(_OLLAMA_PREFIX):
                self._proxy()
            else:
                super().do_HEAD()

        def do_GET(self):
            if self.path.startswith(_OLLAMA_PREFIX):
                self._proxy()
            else:
                super().do_GET()

        def do_POST(self):
            if self.path.startswith(_OLLAMA_PREFIX):
                self._proxy()
            else:
                self.send_error(405)

    return _Handler


# ----------------------------------------------------------------- interfaccia
COL = {
    "sfondo": "#eef1f7", "carta": "#ffffff", "testata": "#1e293b", "testata2": "#94a3b8",
    "accento": "#2563eb", "accento_scuro": "#1d4ed8", "rosso": "#dc2626", "rosso_scuro": "#b91c1c",
    "verde": "#16a34a", "testo": "#0f172a", "grigio": "#64748b", "bordo": "#d8dee9", "arancio": "#b45309",
}
GPU_MODI = {  # chiave: testo mostrato
    "piccola": "Piccola, se il modello ci sta",
    "solo_piccola": "Solo la piccola (+ RAM)",
    "tutte": "Tutte (massima velocità)",
}
# righe informative del registro dettagliato di llama.cpp (-lv 4) che non servono all'utente
RUMORE_LLAMA = re.compile(r"common_params_fit_impl: (id=|memory for test|set ngl|start filling|filling |"
                          r"getting device)|llama_model_loader: - |print_info: |common_memory_breakdown|"
                          r"graph_reserve|llama_context: +n_")
FILTRI = ("Modelli di chat", "Con la vista 👁", "Uncensored 🔓", "Tutti i file")


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Launcher modelli locali")
        self.geometry("1240x860")
        self.minsize(980, 640)
        self.configure(bg=COL["sfondo"])

        self.cfg = load_config()
        self.cfg.setdefault("vista_modelli", {})
        self.server = None
        self.webapp = None
        self.novel = None
        self.n43 = None
        self.compiler_httpd: ThreadingHTTPServer | None = None
        self.bridge_url = f"http://127.0.0.1:{self.cfg.get('port') or '8080'}"
        self.llama_tail: list[str] = []
        self.ready = False
        self.model_name = ""
        self.log_q: queue.Queue = queue.Queue()
        self.ui_q: queue.Queue = queue.Queue()  # funzioni da eseguire nel thread della finestra
        self.models: list[Path] = []
        self.info: dict[str, dict] = {}  # percorso → descrizione (architettura, vista, uncensored…)
        self.viste: list = []

        self.v_llama = tk.StringVar(value=self.cfg["llama_path"])
        self.v_ctx = tk.StringVar(value=self.cfg["ctx"])
        self.v_ngl = tk.StringVar(value=self.cfg["ngl"])
        self.v_split = tk.StringVar(value=self.cfg["split"])
        self.v_port = tk.StringVar(value=self.cfg["port"])
        self.v_whisper = tk.StringVar(value=self.cfg["whisper"])
        self.v_auto = tk.BooleanVar(value=self.cfg["auto_open"])
        self.v_status = tk.StringVar(value="Nessun modello caricato")
        self.v_llmgpu = tk.StringVar(value=self.cfg["llm_gpu"])
        self.v_vmodel = tk.StringVar(value=self.cfg["voice_model"])
        self.v_vgpu = tk.StringVar(value=self.cfg["voice_gpu"])
        self.v_vstatus = tk.StringVar(value="Motore voci spento")
        self.v_extra = tk.StringVar(value=self.cfg["extra"])
        self.v_profile = tk.StringVar(value=self.cfg["profile"])
        self.v_profinfo = tk.StringVar(value="")
        self.auto_target = ""  # profilo scelto da «Automatico» per il modello selezionato
        self.v_cdir = tk.StringVar(value=self.cfg["claude_dir"])
        self.v_n43dir = tk.StringVar(value=self.cfg.get("n43_dir") or N43_DIR_DEFAULT)
        self.v_n43status = tk.StringVar(value="Spento")
        self.v_cmode = tk.StringVar(value=self.cfg.get("claude_modo") or "locale")
        self.gpus = gpu_utils.gpu_memory()  # [(indice, nome, usata, totale)]
        modo = self.cfg.get("gpu_modo") if self.cfg.get("gpu_modo") in GPU_MODI else "piccola"
        self.v_gpumodo = tk.StringVar(value=GPU_MODI[modo])
        self.prova_piccola = None   # comando per ricaricare su tutte le schede se il modello non ci sta
        self.dove_gira = ""
        self.v_gpuinfo = tk.StringVar()
        self.update_gpu_info()
        self.n43_mode = ""
        self.v_search = tk.StringVar()
        self.v_filter = tk.StringVar(value=self.cfg.get("filtro") if self.cfg.get("filtro") in FILTRI else FILTRI[0])
        self.v_sel_name = tk.StringVar(value="Seleziona un modello dall'elenco")
        self.v_sel_info = tk.StringVar(value="")
        self.v_sel_vista = tk.StringVar(value="")
        self.v_vista_scelta = tk.StringVar(value="")
        self.v_gpu = tk.StringVar(value="")
        self.voice = None
        self.vista_attiva = False

        self.setup_style()
        self.build_ui()
        self.refresh_models()
        if self.v_profile.get() not in self.profile_names():
            self.v_profile.set(AUTO)
        self.after(100, self.pump_log)
        self.after(1000, self.check_status)
        self.after(500, self.update_gpu)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---- stile
    def setup_style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        f = ("Segoe UI", 10)
        st.configure(".", font=f, background=COL["sfondo"], foreground=COL["testo"])
        st.configure("TFrame", background=COL["sfondo"])
        st.configure("Card.TFrame", background=COL["carta"], relief="solid", borderwidth=1)
        st.configure("Card.TLabel", background=COL["carta"])
        st.configure("CardMuted.TLabel", background=COL["carta"], foreground=COL["grigio"])
        st.configure("CardTitle.TLabel", background=COL["carta"], font=("Segoe UI Semibold", 12))
        st.configure("Big.TLabel", background=COL["carta"], font=("Segoe UI Semibold", 13))
        st.configure("Muted.TLabel", foreground=COL["grigio"])
        st.configure("Card.TCheckbutton", background=COL["carta"])
        st.configure("Card.TRadiobutton", background=COL["carta"])
        st.configure("TLabelframe", background=COL["sfondo"])
        st.configure("TLabelframe.Label", background=COL["sfondo"], font=("Segoe UI Semibold", 10))
        st.configure("TButton", padding=(10, 5))
        st.configure("Accent.TButton", background=COL["accento"], foreground="white",
                     font=("Segoe UI Semibold", 11), padding=(14, 8), borderwidth=0)
        st.map("Accent.TButton", background=[("active", COL["accento_scuro"]), ("disabled", "#93c5fd")])
        st.configure("Stop.TButton", background=COL["rosso"], foreground="white",
                     font=("Segoe UI Semibold", 11), padding=(14, 8), borderwidth=0)
        st.map("Stop.TButton", background=[("active", COL["rosso_scuro"])])
        st.configure("TNotebook", background=COL["sfondo"], borderwidth=0)
        st.configure("TNotebook.Tab", padding=(16, 7), font=("Segoe UI Semibold", 10))
        st.map("TNotebook.Tab", background=[("selected", COL["carta"])])
        st.configure("Treeview", rowheight=26, font=("Segoe UI", 10), fieldbackground=COL["carta"])
        st.configure("Treeview.Heading", font=("Segoe UI Semibold", 10), padding=(6, 4))
        st.map("Treeview", background=[("selected", COL["accento"])], foreground=[("selected", "white")])
        st.configure("Gpu.Horizontal.TProgressbar", troughcolor="#334155", background="#38bdf8", borderwidth=0)

    def card(self, parent, title: str = "", subtitle: str = "", wrap: int = 480):
        """Riquadro bianco con titolo; restituisce (riquadro, corpo)."""
        outer = ttk.Frame(parent, style="Card.TFrame", padding=14)
        if title:
            ttk.Label(outer, text=title, style="CardTitle.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(outer, text=subtitle, style="CardMuted.TLabel", wraplength=wrap, justify="left").pack(
                anchor="w", pady=(2, 8))
        body = ttk.Frame(outer, style="Card.TFrame", padding=0)
        body.configure(relief="flat", borderwidth=0)
        body.pack(fill="both", expand=True)
        return outer, body

    # ---- costruzione finestra
    def build_ui(self):
        # testata: titolo, stato del modello, memoria delle schede video
        head = tk.Frame(self, bg=COL["testata"], padx=16, pady=10)
        head.pack(fill="x")
        tk.Label(head, text="🦙  Launcher modelli locali", bg=COL["testata"], fg="white",
                 font=("Segoe UI Semibold", 15)).pack(side="left")
        self.gpu_box = tk.Frame(head, bg=COL["testata"])
        self.gpu_box.pack(side="right")
        self.gpu_bars = []
        stato = tk.Frame(self, bg=COL["carta"], padx=16, pady=8, highlightthickness=1,
                         highlightbackground=COL["bordo"])
        stato.pack(fill="x")
        self.lbl_status = tk.Label(stato, textvariable=self.v_status, bg=COL["carta"], fg=COL["testo"],
                                   font=("Segoe UI Semibold", 11), anchor="w")
        self.lbl_status.pack(side="left", fill="x", expand=True)
        ttk.Button(stato, text="■  Ferma modello", command=self.stop_server).pack(side="right", padx=(6, 0))
        ttk.Button(stato, text="🧹  Libera GPU", command=self.free_gpu).pack(side="right", padx=(6, 0))
        ttk.Button(stato, text="🤖  Apri N43", command=self.open_n43).pack(side="right", padx=(6, 0))

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(10, 12))
        self.tab_models = ttk.Frame(self.nb, padding=10)
        self.tab_apps = ttk.Frame(self.nb, padding=10)
        self.tab_voice = ttk.Frame(self.nb, padding=10)
        self.tab_adv = ttk.Frame(self.nb, padding=10)
        self.tab_log = ttk.Frame(self.nb, padding=10)
        self.nb.add(self.tab_models, text="🚀  Modelli")
        self.nb.add(self.tab_apps, text="🧰  Programmi")
        self.nb.add(self.tab_voice, text="🎤  Voce")
        self.nb.add(self.tab_adv, text="⚙️  Impostazioni avanzate")
        self.nb.add(self.tab_log, text="📜  Registro")
        self.build_tab_models()
        self.build_tab_apps()
        self.build_tab_voice()
        self.build_tab_adv()
        self.build_tab_log()

    def build_tab_models(self):
        t = self.tab_models
        t.columnconfigure(0, weight=1)
        t.rowconfigure(0, weight=1)

        # elenco dei modelli
        left, body = self.card(t, "1 · Scegli il modello")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        ttk.Label(body, text="🔎", style="Card.TLabel").grid(row=0, column=0, padx=(0, 4), pady=(4, 8))
        e = ttk.Entry(body, textvariable=self.v_search)
        e.grid(row=0, column=1, sticky="ew", pady=(4, 8))
        self.v_search.trace_add("write", lambda *_: self.refresh_tree())
        cb = ttk.Combobox(body, textvariable=self.v_filter, values=FILTRI, state="readonly", width=17)
        cb.grid(row=0, column=2, padx=(8, 0), pady=(4, 8))
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_filter())

        tf = ttk.Frame(body, style="Card.TFrame")
        tf.configure(borderwidth=0)
        tf.grid(row=1, column=0, columnspan=3, sticky="nsew")
        tf.columnconfigure(0, weight=1)
        tf.rowconfigure(0, weight=1)
        cols = ("nome", "tipo", "vista", "dim")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="browse")
        for c, txt, w, anc in (("nome", "Modello", 420, "w"), ("tipo", "Tipo", 110, "w"),
                               ("vista", "Vista", 60, "center"), ("dim", "Dimensione", 90, "e")):
            self.tree.heading(c, text=txt, anchor=anc)
            self.tree.column(c, width=w, anchor=anc, stretch=(c == "nome"))
        self.tree.tag_configure("uncensored", foreground=COL["arancio"])
        self.tree.tag_configure("componente", foreground="#9ca3af")
        self.tree.tag_configure("pari", background="#f8fafc")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.start_model())

        bar = ttk.Frame(body, style="Card.TFrame")
        bar.configure(borderwidth=0)
        bar.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Button(bar, text="📁 Aggiungi cartella", command=self.add_dir).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="📄 Aggiungi file", command=self.add_file).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="🔄 Aggiorna", command=self.refresh_models).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="⬇ Scarica da Hugging Face", command=self.open_hf_download).pack(side="left")
        ttk.Label(body, text="Doppio clic su un modello per avviarlo.  🔓 = uncensored   👁 = legge foto e PDF scansionati",
                  style="CardMuted.TLabel").grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))

        # pannello del modello selezionato
        right, rb = self.card(t, "2 · Avvia")
        right.grid(row=0, column=1, sticky="nsew")
        rb.columnconfigure(1, weight=1, minsize=250)
        ttk.Label(rb, textvariable=self.v_sel_name, style="Big.TLabel", wraplength=330, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(4, 2))
        ttk.Label(rb, textvariable=self.v_sel_info, style="CardMuted.TLabel", wraplength=330, justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))

        ttk.Label(rb, text="Vista (foto)", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        self.cb_vista = ttk.Combobox(rb, textvariable=self.v_vista_scelta, state="readonly", width=24)
        self.cb_vista.grid(row=2, column=1, sticky="ew", pady=4)
        self.cb_vista.bind("<<ComboboxSelected>>", lambda e: self.on_vista_scelta())
        ttk.Label(rb, textvariable=self.v_sel_vista, style="CardMuted.TLabel", wraplength=330, justify="left").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(0, 8))

        ttk.Label(rb, text="Contesto (token)", style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Combobox(rb, textvariable=self.v_ctx, width=10,
                     values=("4096", "8192", "16384", "32768", "65536", "131072")).grid(
            row=4, column=1, sticky="ew", pady=4)
        if len(self.gpus) > 1:
            ttk.Label(rb, text="Schede video", style="Card.TLabel").grid(row=5, column=0, sticky="w", pady=4)
            cbg = ttk.Combobox(rb, textvariable=self.v_gpumodo, state="readonly", values=list(GPU_MODI.values()))
            cbg.grid(row=5, column=1, sticky="ew", pady=4)
            cbg.bind("<<ComboboxSelected>>", lambda e: self.save_gpu_mode())
            ttk.Label(rb, textvariable=self.v_gpuinfo, style="CardMuted.TLabel", wraplength=330,
                      justify="left").grid(row=6, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(rb, text="Profilo", style="Card.TLabel").grid(row=50, column=0, sticky="w", pady=4)
        self.cb_profile = ttk.Combobox(rb, textvariable=self.v_profile, state="readonly",
                                       values=self.profile_names())
        self.cb_profile.grid(row=50, column=1, sticky="ew", pady=4)
        self.cb_profile.bind("<<ComboboxSelected>>", lambda e: self.apply_profile())
        ttk.Label(rb, textvariable=self.v_profinfo, style="CardMuted.TLabel", wraplength=330, justify="left").grid(
            row=51, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(rb, text="Più contesto = documenti più lunghi, ma più memoria e più lentezza.\n"
                           "Con «Layer su GPU = auto» llama.cpp usa la RAM se la scheda non basta.",
                  style="CardMuted.TLabel", wraplength=330, justify="left").grid(
            row=52, column=0, columnspan=2, sticky="w", pady=(0, 12))

        ttk.Button(rb, text="▶   Avvia modello", style="Accent.TButton", command=self.start_model).grid(
            row=53, column=0, columnspan=2, sticky="ew", pady=(4, 6))
        ttk.Button(rb, text="■   Ferma modello", style="Stop.TButton", command=self.stop_server).grid(
            row=54, column=0, columnspan=2, sticky="ew")
        ttk.Checkbutton(rb, text="Apri l'assistente quando il modello è pronto", variable=self.v_auto,
                        command=self.save_auto_open, style="Card.TCheckbutton").grid(
            row=55, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def build_tab_apps(self):
        t = self.tab_apps
        for c in range(2):
            t.columnconfigure(c, weight=1, uniform="app")
        apps = [
            ("🤖  N43 – agente", "Chat con il modello: legge PDF, Word, foto; crea manuali in PDF e Word; "
             "🌍 traduce in oltre 25 lingue; con ComfyUI 🎨 crea e 🖌️ modifica foto, 🎬 fa video e "
             "🎵 musica; cerca sul web.", "Apri N43", self.open_n43, "n43"),
            ("🌐  Assistente", "L'assistente vocale con trascrizione Whisper e voci personalizzate.",
             "Apri assistente", self.open_app, None),
            ("📖  Studio romanzi", "Scrivi e organizza romanzi capitolo per capitolo.",
             "Apri studio romanzi", self.open_novel, None),
            ("🎬  Prompt Compiler", "Costruisce prompt e storyboard per i video.",
             "Apri Prompt Compiler", self.open_compiler, None),
            ("🎞️  Prompt video", "Prompt video in italiano per ComfyUI.",
             "Apri Prompt video", self.open_prompt_video, None),
        ]
        if not (BASE / "romanzo.py").is_file():  # lo Studio romanzi è un modulo a parte, non sempre presente
            apps = [a for a in apps if a[3] != self.open_novel]
        for i, (title, desc, btn, cmd, extra) in enumerate(apps):
            box, body = self.card(t, title, desc)
            box.grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
            row = ttk.Frame(body, style="Card.TFrame")
            row.configure(borderwidth=0)
            row.pack(fill="x")
            ttk.Button(row, text=btn, style="Accent.TButton", command=cmd).pack(side="left")
            if extra == "n43":
                ttk.Label(row, textvariable=self.v_n43status, style="CardMuted.TLabel").pack(side="left", padx=10)

        # Claude Code
        box, body = self.card(t, "💻  Claude Code", "Lavora su un progetto nella cartella scelta.")
        box.grid(row=2, column=1, sticky="nsew", padx=6, pady=6)
        body.columnconfigure(0, weight=1)
        ttk.Entry(body, textvariable=self.v_cdir).grid(row=0, column=0, sticky="ew")
        ttk.Button(body, text="Sfoglia…", command=self.pick_claude_dir).grid(row=0, column=1, padx=(6, 0))
        modi = (
            ("locale", "Tutto locale – Claude Code con il modello locale (gratis, senza internet)"),
            ("ibrido", "Ibrido – cervello: modello locale (N43) · mani: Claude vero (usa il tuo account)"),
        )
        for i, (val, txt) in enumerate(modi):
            ttk.Radiobutton(body, text=txt, value=val, variable=self.v_cmode, style="Card.TRadiobutton",
                            command=self.save_claude_mode).grid(row=1 + i, column=0, columnspan=2, sticky="w",
                                                                pady=(6 if i == 0 else 0, 0))
        ttk.Button(body, text="Apri", style="Accent.TButton", command=self.open_claude_mode).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(t, text="Tutti i programmi usano il modello avviato nella scheda «Modelli»: avvialo prima.",
                  style="Muted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", padx=6, pady=(8, 0))

    def build_tab_voice(self):
        box, b = self.card(self.tab_voice, "🎤  Voce personalizzata (motore Qwen3-TTS)",
                           "Il motore delle voci serve all'assistente per parlare con una voce clonata.")
        box.pack(fill="x", anchor="n")
        ttk.Label(b, text="Modello", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Combobox(b, textvariable=self.v_vmodel, width=34,
                     values=("Qwen/Qwen3-TTS-12Hz-0.6B-Base", "Qwen/Qwen3-TTS-12Hz-1.7B-Base")).grid(
            row=0, column=1, sticky="w", padx=8)
        ttk.Label(b, text="Scheda video (numero di nvidia-smi, oppure cpu)", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", pady=4)
        ttk.Entry(b, textvariable=self.v_vgpu, width=8).grid(row=1, column=1, sticky="w", padx=8)
        bar = ttk.Frame(b, style="Card.TFrame")
        bar.configure(borderwidth=0)
        bar.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Button(bar, text="▶  Avvia motore voci", style="Accent.TButton", command=self.start_voice).pack(
            side="left", padx=(0, 6))
        ttk.Button(bar, text="■  Ferma", command=self.stop_voice).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="➕  Aggiungi voce…", command=self.add_voice).pack(side="left", padx=(0, 12))
        ttk.Label(bar, textvariable=self.v_vstatus, style="Card.TLabel",
                  font=("Segoe UI Semibold", 10)).pack(side="left")

    def build_tab_adv(self):
        t = self.tab_adv
        t.columnconfigure(0, weight=1)
        box, b = self.card(t, "llama.cpp", "Il programma che fa girare i modelli.")
        box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        b.columnconfigure(0, weight=1)
        ttk.Entry(b, textvariable=self.v_llama).grid(row=0, column=0, sticky="ew")
        ttk.Button(b, text="Sfoglia…", command=self.pick_llama).grid(row=0, column=1, padx=(6, 0))

        box, b = self.card(t, "Memoria e prestazioni",
                           "Lascia «auto» se non sai cosa scegliere: llama.cpp mette sulla scheda video tutto "
                           "quello che ci sta e il resto in RAM. Le modifiche valgono dal prossimo avvio.", wrap=950)
        b.columnconfigure(1, weight=1)
        box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        campi = [
            ("Layer su GPU (auto, 99 = tutti, 0 = solo CPU)", ttk.Combobox(
                b, textvariable=self.v_ngl, width=10, values=("auto", "99", "48", "32", "0"))),
            ("Ripartizione tra le schede (es. 2,1 – vuoto = automatica; ignorata con «auto»)",
             ttk.Entry(b, textvariable=self.v_split, width=12)),
            ("Schede usate dal modello (es. 0 oppure 0,1 – vuoto = tutte)", ttk.Entry(b, textvariable=self.v_llmgpu, width=12)),
            ("Porta del server", ttk.Entry(b, textvariable=self.v_port, width=12)),
            ("Whisper (riconoscimento voce dell'assistente)", ttk.Combobox(
                b, textvariable=self.v_whisper, width=10, state="readonly",
                values=("tiny", "base", "small", "medium", "large-v3"))),
        ]
        for i, (lbl, w) in enumerate(campi):
            ttk.Label(b, text=lbl, style="Card.TLabel").grid(row=i, column=0, sticky="w", pady=3)
            w.grid(row=i, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(b, text="Argomenti extra per llama-server (es. -t 16 -ctk q8_0 -ctv q8_0)",
                  style="Card.TLabel").grid(row=len(campi), column=0, sticky="w", pady=3)
        ttk.Entry(b, textvariable=self.v_extra).grid(row=len(campi), column=1, sticky="ew", padx=8, pady=3)
        ttk.Button(b, text="💾  Salva nel profilo", command=self.save_profile).grid(
            row=len(campi) + 1, column=0, sticky="w", pady=(10, 0))

        box, b = self.card(t, "N43", "Cartella del progetto N43 (deve contenere interfaccia.py e la cartella venv).")
        box.grid(row=2, column=0, sticky="ew")
        b.columnconfigure(0, weight=1)
        ttk.Entry(b, textvariable=self.v_n43dir).grid(row=0, column=0, sticky="ew")
        ttk.Button(b, text="Sfoglia…", command=self.pick_n43_dir).grid(row=0, column=1, padx=(6, 0))

    def build_tab_log(self):
        t = self.tab_log
        t.columnconfigure(0, weight=1)
        t.rowconfigure(0, weight=1)
        self.log = ScrolledText(t, state="disabled", font=("Consolas", 9), wrap="none",
                                bg="#0f172a", fg="#e2e8f0", insertbackground="white", relief="flat")
        self.log.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Frame(t)
        bar.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(bar, text="Copia registro", command=self.copy_log).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Svuota", command=self.clear_log).pack(side="left")

    def copy_log(self):
        self.clipboard_clear()
        self.clipboard_append(self.log.get("1.0", "end"))

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def save_gpu_mode(self):
        self.cfg["gpu_modo"] = self.gpu_mode()
        save_config(self.cfg)
        self.update_gpu_info()

    def update_gpu_info(self):
        if len(self.gpus) < 2:
            return
        piccola = min(self.gpus, key=lambda g: g[3])
        grande = max(self.gpus, key=lambda g: g[3])
        p = f"{piccola[3] / 1024:.0f} GB"
        g = f"{grande[3] / 1024:.0f} GB"
        self.v_gpuinfo.set({
            "piccola": f"Il modello va sulla {p} se ci sta: la {g} resta libera per ComfyUI. "
                       "Se non ci sta usa tutte e due.",
            "solo_piccola": f"Il modello usa solo la {p} (e la RAM se non basta, più lento): "
                            f"la {g} resta sempre libera.",
            "tutte": "Il modello usa tutte e due le schede: più veloce, ma ComfyUI avrà meno memoria.",
        }[self.gpu_mode()])

    def gpu_mode(self) -> str:
        testo = self.v_gpumodo.get()
        return next((k for k, v in GPU_MODI.items() if v == testo), "piccola")

    def scheda_piccola(self):
        """(indice, nome) della scheda con meno memoria, se ce ne sono almeno due."""
        if len(self.gpus) < 2:
            return None
        i, nome, _, tot = min(self.gpus, key=lambda g: g[3])
        return i, f"{nome.replace('NVIDIA GeForce ', '')} ({tot / 1024:.0f} GB)"

    def save_auto_open(self):
        self.cfg["auto_open"] = self.v_auto.get()
        save_config(self.cfg)

    # ---- modelli
    def refresh_models(self):
        self.models = scan_models(self.cfg["model_dirs"], self.cfg["extra_models"])
        self.refresh_tree()
        if not self.models:
            self.write_log("Nessun modello .gguf trovato: usa «Aggiungi cartella…» o «Aggiungi file…».\n")
        # la lettura dei file (architettura, vista) richiede qualche secondo: la faccio in background
        cartelle = list(self.cfg["model_dirs"]) + [str(Path(e).parent) for e in self.cfg["extra_models"]]
        modelli = list(self.models)

        def work():
            viste = indice_viste(cartelle)
            info = {}
            for p in modelli:
                try:
                    info[str(p)] = descrivi_modello(p, viste)
                except Exception:
                    continue
            self.ui_q.put(lambda: self._models_described(viste, info))

        threading.Thread(target=work, daemon=True).start()

    def _models_described(self, viste, info):
        self.viste, self.info = viste, info
        self.refresh_tree()
        self.update_selected_panel()

    def on_filter(self):
        self.cfg["filtro"] = self.v_filter.get()
        save_config(self.cfg)
        self.refresh_tree()

    def refresh_tree(self):
        q = self.v_search.get().strip().lower()
        filtro = self.v_filter.get()
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        n = 0
        for p in self.models:
            d = self.info.get(str(p))
            if q and q not in str(p).lower():
                continue
            if d and filtro == FILTRI[0] and not d["chat"]:
                continue
            if filtro == FILTRI[1] and not (d and self.vista_per(p)[0]):
                continue
            if filtro == FILTRI[2] and not (d and d["uncensored"]):
                continue
            if d is None:
                tipo, vista = "…", "…"
            else:
                tipo = "⚙ componente" if not d["chat"] else ("🔓 uncensored" if d["uncensored"] else "chat")
                vista = "👁" if self.vista_per(p)[0] else ""
            tags = ["pari"] if n % 2 else []
            if d and not d["chat"]:
                tags.append("componente")
            elif d and d["uncensored"]:
                tags.append("uncensored")
            self.tree.insert("", "end", iid=str(p), tags=tags,
                             values=(p.name, tipo, vista, f"{total_size_gb(p):.1f} GB"))
            n += 1
        target = keep[0] if keep else self.cfg.get("last_model", "")
        if target and self.tree.exists(target):
            self.tree.selection_set(target)
            self.tree.see(target)

    def vista_per(self, model: Path):
        """(file mmproj o None, spiegazione) tenendo conto della scelta fatta per questo modello."""
        scelta = self.cfg.get("vista_modelli", {}).get(str(model), "")
        if scelta == "nessuna":
            return None, "disattivata per questo modello"
        if scelta and Path(scelta).is_file():
            return Path(scelta), "scelta da te"
        d = self.info.get(str(model))
        if d is not None:
            return d["vista"], d["vista_motivo"]
        try:
            return trova_vista(model, self.viste)
        except Exception:
            return None, ""

    def update_selected_panel(self):
        sel = self.tree.selection()
        if not sel:
            return
        p = Path(sel[0])
        d = self.info.get(sel[0])
        self.v_sel_name.set(p.stem)
        parti = [f"{total_size_gb(p):.1f} GB"]
        if d:
            if d["arch"]:
                parti.append(d["arch"])
            if d["uncensored"]:
                parti.append("🔓 uncensored")
            if not d["chat"]:
                parti.append("⚙ componente (non è un modello di chat)")
        parti.append(p.parent.name)
        self.v_sel_info.set("  ·  ".join(parti))
        vista, motivo = self.vista_per(p)
        auto, _ = (d["vista"], d["vista_motivo"]) if d else (None, "")
        voci = [f"Automatica ({'sì' if auto else 'nessuna trovata'})", "Disattivata", "Scegli un file…"]
        self.cb_vista.configure(values=voci)
        scelta = self.cfg.get("vista_modelli", {}).get(sel[0], "")
        if scelta == "nessuna":
            self.v_vista_scelta.set(voci[1])
        elif scelta:
            self.v_vista_scelta.set(Path(scelta).name)
        else:
            self.v_vista_scelta.set(voci[0])
        if vista:
            self.v_sel_vista.set(f"👁 {vista.name} – {motivo}")
        elif d and not d["chat"]:
            self.v_sel_vista.set("")
        else:
            self.v_sel_vista.set("Senza vista: legge testi, Word e PDF con testo, ma non foto e scansioni.")

    def on_vista_scelta(self):
        sel = self.tree.selection()
        if not sel:
            return
        v = self.v_vista_scelta.get()
        scelte = self.cfg.setdefault("vista_modelli", {})
        if v.startswith("Automatica"):
            scelte.pop(sel[0], None)
        elif v == "Disattivata":
            scelte[sel[0]] = "nessuna"
        elif v == "Scegli un file…":
            f = filedialog.askopenfilename(title="File della vista (mmproj)", initialdir=str(Path(sel[0]).parent),
                                           filetypes=[("Vista GGUF", "*mmproj*.gguf"), ("GGUF", "*.gguf")])
            if f:
                scelte[sel[0]] = f
        save_config(self.cfg)
        self.update_selected_panel()
        self.refresh_tree()

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if sel:
            self.cfg["last_model"] = sel[0]
            save_config(self.cfg)
            if self.v_profile.get() == AUTO:  # cambia modello → il profilo si adegua da solo
                self.apply_profile()
            self.update_selected_panel()


    # ---- profili
    def profile_names(self) -> list:
        return [AUTO, MANUAL] + list(all_profiles(self.cfg))

    def profile_vars(self) -> dict:
        return {
            "ctx": self.v_ctx, "ngl": self.v_ngl, "split": self.v_split,
            "llm_gpu": self.v_llmgpu, "extra": self.v_extra,
            "whisper": self.v_whisper, "voice_gpu": self.v_vgpu,
        }

    def apply_profile(self):
        name = self.v_profile.get()
        self.cfg["profile"] = name
        self.auto_target = ""
        if name == MANUAL:
            self.v_profinfo.set("Manuale: le impostazioni restano quelle che scrivi tu.")
            save_config(self.cfg)
            return
        target = name
        if name == AUTO:
            sel = self.tree.selection()
            if not sel:
                self.v_profinfo.set("Automatico: sceglierà il profilo quando selezioni un modello.")
                save_config(self.cfg)
                return
            gb = total_size_gb(Path(sel[0]))
            target = BIG if gb > BIG_GB else SMALL
            self.auto_target = target
            self.v_profinfo.set(f"Automatico: modello da {gb:.0f} GB → profilo «{target}».")
        else:
            self.v_profinfo.set(f"Profilo «{name}» applicato.")
        values = all_profiles(self.cfg).get(target, {})
        variables = self.profile_vars()
        for key, value in values.items():
            if key in variables:
                variables[key].set(value)
        save_config(self.cfg)

    def save_profile(self):
        name = self.v_profile.get()
        if name == AUTO:
            name = self.auto_target
        if not name or name == MANUAL:
            messagebox.showinfo(
                "Profilo",
                "Scegli prima un profilo (non «Manuale»), modifica i campi e poi premi "
                "«Salva nel profilo».",
            )
            return
        self.cfg.setdefault("profiles", {})[name] = {
            k: v.get().strip() for k, v in self.profile_vars().items()
        }
        save_config(self.cfg)
        self.v_profinfo.set(f"Impostazioni salvate nel profilo «{name}».")

    def add_dir(self):
        d = filedialog.askdirectory(title="Cartella con i modelli .gguf")
        if d and d not in self.cfg["model_dirs"]:
            self.cfg["model_dirs"].append(d)
            save_config(self.cfg)
            self.refresh_models()

    def add_file(self):
        f = filedialog.askopenfilename(title="Scegli un modello", filetypes=[("Modelli GGUF", "*.gguf")])
        if f and f not in self.cfg["extra_models"]:
            self.cfg["extra_models"].append(f)
            self.cfg["last_model"] = f
            save_config(self.cfg)
            self.refresh_models()

    def pick_llama(self):
        f = filedialog.askopenfilename(
            title="Seleziona llama-server.exe",
            filetypes=[("llama-server", "llama-server*"), ("Tutti i file", "*.*")],
        )
        if f:
            self.v_llama.set(f)

    # ---- server
    def server_running(self) -> bool:
        return self.server is not None and self.server.poll() is None

    def start_model(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Modello", "Seleziona prima un modello dall'elenco.")
            return
        exe = find_server(self.v_llama.get().strip())
        if not exe:
            messagebox.showerror(
                "llama.cpp", "Non trovo llama-server.exe.\nIndica il percorso con «Sfoglia…»."
            )
            return
        try:
            ctx = int(self.v_ctx.get())
            ngl = self.v_ngl.get().strip().lower() or "auto"
            if ngl != "auto":
                ngl = int(ngl)
            port = int(self.v_port.get())
        except ValueError:
            messagebox.showerror("Impostazioni", "Contesto e porta devono essere numeri; i layer GPU un numero o «auto».")
            return
        split = self.v_split.get().strip()
        if split and not re.fullmatch(r"\d+(\.\d+)?(,\d+(\.\d+)?)*", split):
            messagebox.showerror("Impostazioni", "La ripartizione GPU va scritta come 2,1 (oppure vuota).")
            return

        llm_gpu = self.v_llmgpu.get().strip()
        if llm_gpu and not re.fullmatch(r"\d+(,\d+)*", llm_gpu):
            messagebox.showerror("Impostazioni", "Le GPU del modello vanno scritte come 0 oppure 0,1 (o lasciate vuote).")
            return

        extra = self.v_extra.get().strip()
        try:
            extra_args = shlex.split(extra, posix=(os.name != "nt"))
            # su Windows shlex lascia le virgolette attorno ai percorsi: le tolgo
            extra_args = [a[1:-1] if len(a) > 1 and a[0] == a[-1] == '"' else a for a in extra_args]
        except ValueError as e:
            messagebox.showerror("Impostazioni", f"Argomenti extra non validi: {e}")
            return

        self.bridge_url = f"http://127.0.0.1:{port}"  # il ponte dei Prompt segue la porta scelta
        self.stop_server(quiet=True)
        if not self.close_strays():
            return
        model = sel[0]
        # Quali schede usa il modello: se non sono indicate a mano (Impostazioni avanzate) decide il modo scelto.
        gpu_scelta, self.prova_piccola, self.dove_gira = llm_gpu, None, ""
        piccola = self.scheda_piccola()
        modo = self.gpu_mode()
        prova = False
        if not llm_gpu and piccola and modo in ("piccola", "solo_piccola"):
            gpu_scelta = str(piccola[0])
            self.dove_gira = piccola[1]
            prova = modo == "piccola" and ngl == "auto"
            if prova:
                self.write_log(f"[launcher] provo il modello sulla {piccola[1]}: se non ci sta uso tutte le schede\n")
            else:
                self.write_log(f"[launcher] modello solo sulla {piccola[1]} (il resto, se serve, in RAM)\n")
        elif not llm_gpu and len(self.gpus) > 1:
            self.dove_gira = "tutte le schede"
        base = [str(exe), "-m", model, "-c", str(ctx), "-ngl", str(ngl),
                "--jinja", "--host", "127.0.0.1", "--port", str(port)]
        split_args = []
        # Con «auto» llama.cpp misura la memoria libera e decide da solo quanti layer mettere su ogni
        # scheda e quanti lasciare in RAM: una ripartizione scritta a mano glielo impedirebbe.
        if ngl == "auto":
            if split:
                self.write_log("[launcher] layer GPU = auto: ignoro la ripartizione GPU, la calcola llama.cpp\n")
        elif split and (not llm_gpu or "," in llm_gpu):
            split_args = ["--tensor-split", split]
        cmd = []
        # Vista automatica: se accanto al modello c'e' il suo file mmproj lo carico, cosi' il modello
        # puo' leggere foto e scansioni (usato anche da N43). La parte visiva resta sulla CPU
        # (--no-mmproj-offload) per non togliere memoria video al modello.
        # Per disattivarla scrivere --no-mmproj negli argomenti extra.
        self.vista_attiva = any(a in ("--mmproj", "-mm") for a in extra_args)
        if not any(a in ("--mmproj", "-mm", "--no-mmproj", "--no-mmproj-auto") for a in extra_args):
            mmproj, motivo = self.vista_per(Path(model))
            self.vista_attiva = bool(mmproj)
            if mmproj:
                cmd += ["--mmproj", str(mmproj), "--no-mmproj-offload"]
                self.write_log(f"[launcher] vista attiva: {mmproj.name} – {motivo} (sulla CPU)\n")
        # modelli senza il formato della chat incorporato: ne do uno adatto all'architettura
        d = self.info.get(model) or {}
        if d.get("chat") and not d.get("template") and "--chat-template" not in extra_args:
            tmpl = template_di_riserva(Path(model), d.get("arch", ""))
            cmd += ["--chat-template", tmpl]
            self.write_log(f"[launcher] il modello non ha il formato della chat: uso «{tmpl}»\n")
        cmd += extra_args
        una_scheda = bool(gpu_scelta) and "," not in gpu_scelta  # con una sola scheda non serve ripartire
        cmd_finale = base + ([] if una_scheda else split_args) + cmd
        if prova:
            # col registro dettagliato llama.cpp dice subito se il modello sta nella memoria libera della scheda
            self.prova_piccola = {"cmd": base + split_args + cmd, "cwd": str(exe.parent)}
            cmd_finale = cmd_finale + ["-lv", "4"]
        if not self.launch_server(cmd_finale, str(exe.parent), gpu_scelta):
            return

        self.ready = False
        self.model_name = Path(model).name
        self.v_status.set(f"⏳ Caricamento di {self.model_name}… (i modelli grandi richiedono fino a un minuto)")
        self.lbl_status.configure(fg=COL["testo"])
        self.cfg.update(
            llama_path=self.v_llama.get().strip(), ctx=str(ctx), ngl=str(ngl), split=split,
            port=str(port), whisper=self.v_whisper.get(), auto_open=self.v_auto.get(),
            last_model=model, llm_gpu=llm_gpu, extra=extra, profile=self.v_profile.get(),
        )
        save_config(self.cfg)

    def launch_server(self, cmd, cwd, gpu) -> bool:
        self.write_log("\n$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n")
        self.write_log("[launcher] " + gpu_utils.gpu_summary() + "\n")
        self.llama_tail = []
        try:
            self.server = subprocess.Popen(
                cmd, cwd=cwd, env={**os.environ, **gpu_env(gpu)},
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        except Exception as e:
            self.server = None
            messagebox.showerror("llama.cpp", f"Impossibile avviare il server:\n{e}")
            return False
        threading.Thread(target=self.read_output, args=(self.server, "[llama] "), daemon=True).start()
        return True

    def reload_on_all_gpus(self, proc, prova):
        """Il modello non sta sulla scheda piccola: lo ricarico su tutte le schede."""
        if proc is not self.server:
            return  # nel frattempo l'utente ha fermato o cambiato modello
        self.write_log("[launcher] il modello non sta nella scheda piccola: lo carico su tutte le schede\n")
        self.server = None  # così il controllo di stato non lo considera un errore
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        time.sleep(1)
        self.dove_gira = "tutte le schede"
        self.launch_server(prova["cmd"], prova["cwd"], "")

    def close_strays(self) -> bool:
        """Chiude i llama-server rimasti accesi (occupano memoria e porta). False = l'utente annulla."""
        pids = gpu_utils.stray_servers()
        if not pids:
            return True
        ans = messagebox.askyesnocancel(
            "Server già acceso",
            f"Trovato un llama-server già in esecuzione (processo {', '.join(map(str, pids))}): occupa la "
            "memoria della scheda video e può far fallire il caricamento.\n\nLo chiudo?\n\n"
            "Sì = chiudi e continua · No = continua senza chiudere · Annulla = non caricare",
        )
        if ans is None:
            return False
        if ans:
            gpu_utils.kill_pids(pids)
            self.write_log(f"[launcher] chiuso llama-server (processo {', '.join(map(str, pids))})\n")
            time.sleep(1.5)  # il tempo che i driver liberino la memoria
        return True

    def free_gpu(self):
        """Ferma i server llama e il motore voci e mostra quanta memoria resta occupata."""
        if not messagebox.askyesno(
            "Libera GPU",
            "Fermo il modello, il motore voci e ogni llama-server rimasto acceso per liberare la memoria "
            "delle schede video.\nContinuare?",
        ):
            return
        self.stop_server(quiet=True)
        self.stop_voice(quiet=True)
        gpu_utils.kill_pids(gpu_utils.stray_servers())
        self.v_status.set("Nessun modello caricato")
        self.v_vstatus.set("Motore voci spento")
        time.sleep(2)
        summary = gpu_utils.gpu_summary()
        self.write_log("[launcher] GPU liberata. " + summary + "\n")
        busy = any(u > 2048 for _, _, u, _ in gpu_utils.gpu_memory())
        if busy:
            messagebox.showinfo(
                "Libera GPU",
                summary + "\n\nLa memoria in uso è ancora alta: la occupa un altro programma, ad esempio LM "
                "Studio (esegui «Eject» del modello o chiudilo), il browser con molte schede o un altro Python.",
            )
        else:
            messagebox.showinfo("Libera GPU", summary + "\n\n✅ Memoria libera: ora puoi caricare il modello.")

    def stop_server(self, quiet: bool = False):
        if self.server_running():
            self.server.terminate()
            try:
                self.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.server.kill()
        self.server = None
        self.ready = False
        if not quiet:
            self.v_status.set("Nessun modello caricato")
            self.lbl_status.configure(fg=COL["testo"])
            self.write_log("[launcher] modello fermato\n")

    # ---- motore delle voci personalizzate
    def start_voice(self):
        py = find_voice_python()
        if not py:
            messagebox.showinfo(
                "Voci personalizzate",
                "Prima crea l'ambiente delle voci: esegui «installa_voci.bat» (una volta sola), "
                "poi riprova.",
            )
            return
        gpu = self.v_vgpu.get().strip()
        if gpu and gpu.lower() != "cpu" and not re.fullmatch(r"\d+", gpu):
            messagebox.showerror(
                "Impostazioni", "La GPU della voce è un numero (come in nvidia-smi) oppure «cpu»."
            )
            return
        self.stop_voice(quiet=True)
        port = urlparse(clone.SERVICE_URL).port or 8765
        cmd, extra = voice_command(py, self.v_vmodel.get().strip(), gpu, port)
        self.write_log("\n$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n")
        try:
            self.voice = subprocess.Popen(
                cmd, cwd=str(BASE), env={**os.environ, **extra},
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        except Exception as e:
            self.voice = None
            messagebox.showerror("Voci personalizzate", f"Impossibile avviare il motore voci:\n{e}")
            return
        threading.Thread(target=self.read_output, args=(self.voice, "[voce] "), daemon=True).start()
        self.v_vstatus.set("⏳ Caricamento del motore voci…")
        self.cfg.update(voice_model=self.v_vmodel.get().strip(), voice_gpu=gpu)
        save_config(self.cfg)

    def stop_voice(self, quiet: bool = False):
        if self.voice is not None and self.voice.poll() is None:
            self.voice.terminate()
            try:
                self.voice.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.voice.kill()
        self.voice = None
        if not quiet:
            self.v_vstatus.set("Motore voci spento")
            self.write_log("[launcher] motore voci fermato\n")

    def add_voice(self):
        """Finestra per creare una nuova voce personalizzata da un campione audio."""
        win = tk.Toplevel(self)
        win.title("Aggiungi una voce")
        win.geometry("600x440")
        win.minsize(520, 400)
        win.transient(self)
        v_file, v_name, v_msg = tk.StringVar(), tk.StringVar(), tk.StringVar()

        box = ttk.Frame(win, padding=12)
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(5, weight=1)

        def pick():
            f = filedialog.askopenfilename(
                parent=win, title="Campione audio",
                filetypes=[("Audio", "*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac"), ("Tutti i file", "*.*")],
            )
            if f:
                v_file.set(f)
                if not v_name.get().strip():
                    v_name.set(Path(f).stem[:40])

        ttk.Label(box, text="Campione audio: 10–30 secondi di parlato pulito, senza musica né rumori").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Entry(box, textvariable=v_file).grid(row=1, column=0, sticky="ew", pady=(4, 8))
        ttk.Button(box, text="Sfoglia…", command=pick).grid(row=1, column=1, padx=(6, 0), pady=(4, 8))
        ttk.Label(box, text="Nome della voce").grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Entry(box, textvariable=v_name).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 8))
        ttk.Label(box, text="Cosa dice il campione (migliora molto la somiglianza)").grid(
            row=4, column=0, columnspan=2, sticky="w"
        )
        txt = tk.Text(box, height=6, wrap="word")
        txt.grid(row=5, column=0, columnspan=2, sticky="nsew", pady=(4, 8))

        def transcribe():
            path = v_file.get().strip()
            if not path or not Path(path).is_file():
                v_msg.set("⚠️ Scegli prima il file audio.")
                return
            model = self.v_whisper.get() or "small"
            b_tr.state(["disabled"])
            v_msg.set(f"⏳ Trascrivo con Whisper «{model}» (la prima volta può scaricare il modello)…")
            result = {}

            def work():
                try:
                    result["text"] = transcribe_sample(path, model)
                except ValueError as e:
                    result["error"] = sentence(e)
                except ImportError:
                    result["error"] = "Manca faster-whisper in questo ambiente Python."
                except Exception as e:
                    result["error"] = str(e)

            threading.Thread(target=work, daemon=True).start()

            def poll():
                if not win.winfo_exists():
                    return
                if not result:
                    win.after(300, poll)
                    return
                b_tr.state(["!disabled"])
                if "error" in result:
                    v_msg.set("⚠️ " + result["error"])
                else:
                    txt.delete("1.0", "end")
                    txt.insert("1.0", result["text"])
                    v_msg.set("✅ Trascritto: controlla il testo e correggilo se serve.")

            poll()

        def save():
            name = v_name.get().strip()
            if name and (clone.VOICES_DIR / clone.slugify(name)).exists():
                if not messagebox.askyesno(
                    "Voce già presente", f"Esiste già una voce chiamata «{name}»: la sostituisco?", parent=win
                ):
                    return
            try:
                _, seconds, has_text = clone.save_voice(name, v_file.get().strip(), txt.get("1.0", "end"))
            except ValueError as e:
                v_msg.set("⚠️ " + sentence(e))
                return
            except OSError as e:
                v_msg.set(f"⚠️ Non riesco a salvare la voce: {e}")
                return
            msg = f"✅ Voce «{name}» salvata ({seconds:.0f} secondi)."
            if not has_text:
                msg += " Senza la trascrizione la somiglianza sarà minore."
            msg += " Nell'assistente la trovi nel menù «Voce» (🎤) dopo aver ricaricato la pagina o riavviato l'app."
            if clone.service_status() == "spento":
                msg += " Il motore voci è spento: avvialo per usarla."
            v_msg.set(msg)
            self.write_log(f"[launcher] voce «{name}» salvata in {clone.VOICES_DIR}\n")

        bar = ttk.Frame(box)
        bar.grid(row=6, column=0, columnspan=2, sticky="w")
        b_tr = ttk.Button(bar, text="Trascrivi automaticamente", command=transcribe)
        b_tr.pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Salva voce", command=save).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Chiudi", command=win.destroy).pack(side="left")
        ttk.Label(box, textvariable=v_msg, wraplength=540, justify="left").grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        ttk.Label(
            box, text="Usa solo voci tue o di persone che ti hanno dato il consenso.", foreground="#666"
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))

    # ---- download dei modelli da Hugging Face
    def open_hf_download(self):
        """Finestra: incolli il link del modello, scegli il file GGUF e lo scarichi nella cartella dei modelli."""
        win = tk.Toplevel(self)
        win.title("Scarica modello da Hugging Face")
        win.geometry("780x600")
        win.minsize(680, 520)
        win.transient(self)

        default_dir = self.cfg.get("dl_dir") or (
            self.cfg["model_dirs"][0] if self.cfg["model_dirs"] else str(Path.home() / ".lmstudio" / "models")
        )
        v_src = tk.StringVar()
        v_tok = tk.StringVar(value=os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN") or "")
        v_dir = tk.StringVar(value=default_dir)
        v_msg = tk.StringVar(value="Incolla il link della pagina del modello e premi «Cerca file».")
        v_prog = tk.DoubleVar(value=0.0)
        entries: list = []
        st = {"repo": "", "hint": "", "cancel": threading.Event(), "q": queue.Queue()}

        box = ttk.Frame(win, padding=12)
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(6, weight=1)

        ttk.Label(
            box, text="Link del modello GGUF su Hugging Face (es. https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF)"
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        e_src = ttk.Entry(box, textvariable=v_src)
        e_src.grid(row=1, column=0, sticky="ew", pady=(4, 8))
        b_find = ttk.Button(box, text="Cerca file")
        b_find.grid(row=1, column=1, padx=(6, 0), pady=(4, 8))
        ttk.Label(
            box, text="Token Hugging Face (solo per i modelli ad accesso riservato; non viene salvato)"
        ).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Entry(box, textvariable=v_tok, show="•").grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 8))
        ttk.Label(box, text="Salva i modelli in questa cartella (si crea una sottocartella proprietario/modello)").grid(
            row=4, column=0, columnspan=2, sticky="w"
        )
        ttk.Entry(box, textvariable=v_dir).grid(row=5, column=0, sticky="ew", pady=(4, 8))

        def pick_dir():
            d = filedialog.askdirectory(parent=win, title="Cartella dei modelli")
            if d:
                v_dir.set(d)

        ttk.Button(box, text="Sfoglia…", command=pick_dir).grid(row=5, column=1, padx=(6, 0), pady=(4, 8))

        tf = ttk.Frame(box)
        tf.grid(row=6, column=0, columnspan=2, sticky="nsew")
        tf.columnconfigure(0, weight=1)
        tf.rowconfigure(0, weight=1)
        tree = ttk.Treeview(tf, columns=("file", "dim"), show="headings", selectmode="browse", height=8)
        tree.heading("file", text="File GGUF")
        tree.heading("dim", text="Dimensione")
        tree.column("file", width=520)
        tree.column("dim", width=100, anchor="e")
        sb = ttk.Scrollbar(tf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        ttk.Progressbar(box, variable=v_prog, maximum=100).grid(
            row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0)
        )
        ttk.Label(box, textvariable=v_msg, wraplength=720, justify="left").grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(6, 6)
        )
        bar = ttk.Frame(box)
        bar.grid(row=9, column=0, columnspan=2, sticky="w")
        b_get = ttk.Button(bar, text="⬇  Scarica")
        b_get.pack(side="left", padx=(0, 6))
        b_stop = ttk.Button(bar, text="■  Ferma download")
        b_stop.pack(side="left", padx=(0, 6))
        b_stop.state(["disabled"])

        def close():
            st["cancel"].set()
            win.destroy()

        ttk.Button(bar, text="Chiudi", command=close).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", close)

        def set_busy(busy: bool):
            for w in (b_find, b_get):
                w.state(["disabled"] if busy else ["!disabled"])
            b_stop.state(["!disabled"] if busy else ["disabled"])

        def find():
            parsed = hf_download.parse_input(v_src.get())
            if not parsed:
                v_msg.set(
                    "⚠️ Link non riconosciuto. Incolla l'indirizzo della pagina del modello, "
                    "ad esempio https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF"
                )
                return
            repo, hint = parsed
            st["repo"], st["hint"] = repo, hint
            tree.delete(*tree.get_children())
            entries.clear()
            v_prog.set(0)
            set_busy(True)
            v_msg.set(f"⏳ Cerco i file GGUF di {repo}…")
            token = v_tok.get().strip()

            def work():
                try:
                    st["q"].put(("list", hf_download.group_files(hf_download.list_files(repo, token))))
                except Exception as e:
                    st["q"].put(("err", str(e)))

            threading.Thread(target=work, daemon=True).start()

        def get():
            sel = tree.selection()
            if not sel:
                v_msg.set("⚠️ Seleziona prima un file dall'elenco.")
                return
            entry = entries[int(sel[0])]
            root_txt = v_dir.get().strip()
            if not root_txt:
                v_msg.set("⚠️ Scegli la cartella dove salvare i modelli.")
                return
            repo = st["repo"]
            root = Path(root_txt)
            dest_dir = root.joinpath(*repo.split("/"))
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                v_msg.set(f"⚠️ Non riesco a creare la cartella: {e}")
                return
            needed = entry["size"] - hf_download.already_downloaded(dest_dir, entry)
            free = hf_download.free_space(dest_dir)
            if needed + 0.5e9 > free:
                v_msg.set(
                    f"⚠️ Spazio insufficiente: servono {hf_download.fmt_size(needed)} "
                    f"e ne restano {hf_download.fmt_size(free)} nel disco di {root}."
                )
                return
            # ricorda la cartella e fa in modo che l'elenco dei modelli la scansioni
            self.cfg["dl_dir"] = root_txt
            known = [Path(d) for d in self.cfg["model_dirs"]]
            if not any(root == k or k in root.parents for k in known):
                self.cfg["model_dirs"].append(root_txt)
            save_config(self.cfg)

            token = v_tok.get().strip()
            st["cancel"].clear()
            v_prog.set(0)
            set_busy(True)
            v_msg.set(f"⏳ Avvio il download di {entry['name']}…")

            def work():
                try:
                    paths = hf_download.download_entry(
                        repo, entry, dest_dir, token, st["cancel"],
                        lambda d, t, s: st["q"].put(("prog", d, t, s)),
                    )
                    st["q"].put(("done", str(paths[0])))
                except hf_download.Cancelled:
                    st["q"].put(("cancel",))
                except Exception as e:
                    st["q"].put(("err", str(e)))

            threading.Thread(target=work, daemon=True).start()

        def poll():
            if not win.winfo_exists():
                return
            try:
                while True:
                    item = st["q"].get_nowait()
                    kind = item[0]
                    if kind == "list":
                        entries[:] = item[1]
                        set_busy(False)
                        if not entries:
                            v_msg.set(
                                "⚠️ In questo modello non ci sono file .gguf. Cerca la versione GGUF "
                                "(di solito su unsloth, bartowski o lmstudio-community)."
                            )
                            continue
                        for i, e in enumerate(entries):
                            tree.insert("", "end", iid=str(i), values=(e["label"], hf_download.fmt_size(e["size"])))
                        hint = st["hint"].lower()
                        pick = next((i for i, e in enumerate(entries) if hint and hint in e["name"].lower()), None)
                        if pick is not None:
                            tree.selection_set(str(pick))
                            tree.see(str(pick))
                        v_msg.set(
                            f"✅ Trovati {len(entries)} file. Scegli la quantizzazione e premi «Scarica» "
                            "(Q4_K_M è un buon compromesso fra qualità e peso)."
                        )
                    elif kind == "prog":
                        _, d, t, s = item
                        v_prog.set(100.0 * d / t if t else 0.0)
                        eta = f" · mancano circa {hf_download.fmt_time((t - d) / s)}" if s > 0 and t > d else ""
                        v_msg.set(
                            f"⬇ {hf_download.fmt_size(d)} / {hf_download.fmt_size(t)} · "
                            f"{hf_download.fmt_size(s)}/s{eta}"
                        )
                    elif kind == "done":
                        set_busy(False)
                        v_prog.set(100)
                        path = item[1]
                        v_msg.set(f"✅ Scaricato: {Path(path).name}. Lo trovi nell'elenco dei modelli del launcher.")
                        self.write_log(f"[launcher] scaricato {path}\n")
                        self.refresh_models()
                        if self.tree.exists(path):
                            self.tree.selection_set(path)
                            self.tree.see(path)
                    elif kind == "cancel":
                        set_busy(False)
                        v_msg.set(
                            "Download interrotto. Quello che è già scaricato resta: premendo «Scarica» "
                            "di nuovo riparte da lì."
                        )
                    elif kind == "err":
                        set_busy(False)
                        v_msg.set("⚠️ " + item[1])
            except queue.Empty:
                pass
            win.after(200, poll)

        b_find.configure(command=find)
        b_get.configure(command=get)
        b_stop.configure(command=st["cancel"].set)
        e_src.bind("<Return>", lambda e: find())
        e_src.focus_set()
        poll()

    # ---- Claude Code collegato al modello locale
    def pick_claude_dir(self):
        d = filedialog.askdirectory(title="Cartella di lavoro per Claude Code")
        if d:
            self.v_cdir.set(d)
            self.cfg["claude_dir"] = d
            save_config(self.cfg)

    def open_claude(self):
        """Apre una finestra di terminale con Claude Code collegato al llama-server locale."""
        folder = self.v_cdir.get().strip()
        if not folder or not Path(folder).is_dir():
            self.pick_claude_dir()
            folder = self.v_cdir.get().strip()
            if not folder or not Path(folder).is_dir():
                return
        self.cfg["claude_dir"] = folder
        save_config(self.cfg)

        if not self.ready and not messagebox.askyesno(
            "Claude Code",
            "Il modello non risulta ancora pronto (guarda lo stato accanto ai pulsanti).\n"
            "Apro lo stesso Claude Code?",
        ):
            return

        port = self.v_port.get().strip() or "8080"
        model = self.cfg.get("claude_model") or "coder"
        env = {
            **os.environ,
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
            "ANTHROPIC_AUTH_TOKEN": "llamacpp",
            "ANTHROPIC_API_KEY": "",
        }
        cmd = ["cmd", "/k", "claude", "--model", model] if os.name == "nt" else ["claude", "--model", model]
        try:
            subprocess.Popen(
                cmd, cwd=folder, env=env,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
        except Exception as e:
            messagebox.showerror("Claude Code", f"Impossibile aprire Claude Code:\n{e}")
            return
        self.write_log(f"[launcher] Claude Code aperto in {folder} (modello locale su porta {port})\n")

    # ---- app web
    def open_app(self):
        if self.webapp is not None and self.webapp.poll() is None:
            webbrowser.open(f"http://127.0.0.1:{APP_PORT}/?__theme=dark")
            return
        env = {
            **os.environ,
            "LLM_URL": f"http://127.0.0.1:{self.v_port.get().strip() or '8080'}/v1",
            "WHISPER_MODEL": self.v_whisper.get(),
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            self.webapp = subprocess.Popen(
                [sys.executable, str(BASE / "app.py")], cwd=str(BASE), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        except Exception as e:
            messagebox.showerror("Assistente", f"Impossibile avviare app.py:\n{e}")
            return
        threading.Thread(target=self.read_output, args=(self.webapp, "[app] "), daemon=True).start()
        self.write_log("[launcher] avvio dell'assistente, si aprirà il browser…\n")

    def open_compiler(self):
        self.open_page(COMPILER_FILE, "Prompt Compiler")

    def open_prompt_video(self):
        self.open_page(PROMPT_VIDEO_FILE, "Prompt video")

    def open_page(self, filename: str, title: str):
        """Avvia (se serve) il mini server HTTP con il ponte verso llama-server e apre la pagina."""
        if not (BASE / filename).is_file():
            messagebox.showerror(
                title,
                f"File non trovato: {filename}\n"
                "Assicurati che sia nella stessa cartella del launcher.",
            )
            return

        url = f"http://127.0.0.1:{COMPILER_PORT}/{filename}"

        # Se il server è già acceso, apri soltanto il browser
        if self.compiler_httpd is not None:
            webbrowser.open(url)
            return

        # Avvia il server HTTP nella cartella BASE (serve tutti i file lì)
        try:
            handler = _make_compiler_handler(BASE, lambda: self.bridge_url)
            self.compiler_httpd = ThreadingHTTPServer(("127.0.0.1", COMPILER_PORT), handler)
        except OSError as e:
            messagebox.showerror(title, f"Impossibile avviare il server HTTP:\n{e}")
            return

        t = threading.Thread(target=self.compiler_httpd.serve_forever, daemon=True)
        t.start()
        self.write_log(f"[compiler] server avviato su http://127.0.0.1:{COMPILER_PORT}/\n")
        webbrowser.open(url)

    def open_novel(self):
        if self.novel is not None and self.novel.poll() is None:
            webbrowser.open(f"http://127.0.0.1:{NOVEL_PORT}/?__theme=dark")
            return
        env = {
            **os.environ,
            "LLM_URL": f"http://127.0.0.1:{self.v_port.get().strip() or '8080'}/v1",
            "ROMANZO_PORT": str(NOVEL_PORT),
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            self.novel = subprocess.Popen(
                [sys.executable, str(BASE / "romanzo.py")], cwd=str(BASE), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        except Exception as e:
            messagebox.showerror("Studio romanzi", f"Impossibile avviare romanzo.py:\n{e}")
            return
        threading.Thread(target=self.read_output, args=(self.novel, "[romanzi] "), daemon=True).start()
        self.write_log("[launcher] avvio dello studio romanzi, si aprirà il browser…\n")

    # ---- N43 (agente con documenti, foto e manuali)
    def pick_n43_dir(self):
        d = filedialog.askdirectory(title="Cartella di N43")
        if d:
            self.v_n43dir.set(d)
            self.cfg["n43_dir"] = d
            save_config(self.cfg)

    def n43_url(self) -> str:
        return f"http://127.0.0.1:{N43_PORT}/"

    def n43_online(self) -> bool:
        try:
            with urllib.request.urlopen(self.n43_url(), timeout=0.5) as r:
                return r.status == 200
        except Exception:
            return False

    def save_claude_mode(self):
        self.cfg["claude_modo"] = self.v_cmode.get()
        save_config(self.cfg)

    def open_claude_mode(self):
        self.save_claude_mode()
        if self.v_cmode.get() != "ibrido":
            self.open_claude()
            return
        folder = self.v_cdir.get().strip()
        if not folder or not Path(folder).is_dir():
            self.pick_claude_dir()
            folder = self.v_cdir.get().strip()
            if not folder or not Path(folder).is_dir():
                return
        self.cfg["claude_dir"] = folder
        save_config(self.cfg)
        if not shutil.which("claude"):
            messagebox.showerror("Ibrido", "Claude Code non è installato (comando «claude» non trovato).")
            return
        self.open_n43(mani="claude", progetto=folder)

    def chiudi_n43(self):
        """Chiude N43 con tutti i suoi processi (il python del venv ne avvia un secondo che tiene la porta)."""
        if self.n43 is None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self.n43.pid), "/T", "/F"],
                           capture_output=True, creationflags=NO_WINDOW)
        else:
            self.n43.terminate()
        try:
            self.n43.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.n43.kill()
        self.n43 = None
        for _ in range(20):   # aspetto che la porta si liberi
            if not self.n43_online():
                break
            time.sleep(0.5)

    def open_n43(self, mani: str = "", progetto: str = ""):
        modo = f"claude|{progetto}" if mani == "claude" else ""
        attivo = self.n43 is not None and self.n43.poll() is None
        if attivo and (not mani or self.n43_mode == modo):
            # già aperto nella stessa modalità: chiedo se riavviarlo (per caricare le modifiche ai file)
            risposta = messagebox.askyesnocancel(
                "N43", "N43 è già aperto.\n\nLo riavvio per caricare le modifiche?\n"
                       "(la conversazione in corso si chiude; il modello resta caricato)\n\n"
                       "Sì = riavvia · No = apri solo il browser · Annulla = niente")
            if risposta is None:
                return
            if not risposta:
                webbrowser.open(self.n43_url())
                return
            self.write_log("[launcher] riavvio di N43 per caricare le modifiche\n")
            self.chiudi_n43()
            attivo = False
        if attivo:  # N43 è aperto in un'altra modalità: lo riavvio
            if not messagebox.askyesno(
                "N43", "N43 è già aperto in un'altra modalità. Lo riavvio in modalità ibrida?\n"
                       "(la conversazione in corso si chiude)"):
                return
            self.chiudi_n43()
        elif self.n43_online():
            messagebox.showinfo(
                "N43", "N43 è già aperto (avviato fuori dal launcher): chiudilo e riprova, oppure usalo così.")
            webbrowser.open(self.n43_url())
            return
        folder = Path(self.v_n43dir.get().strip() or N43_DIR_DEFAULT)
        py = folder / "venv" / "Scripts" / "python.exe"
        script = folder / "interfaccia.py"
        if not script.is_file() or not py.is_file():
            messagebox.showerror(
                "N43", f"Non trovo N43 in:\n{folder}\n\nServono interfaccia.py e la cartella venv.\n"
                       "Indica la cartella giusta in «Impostazioni avanzate».")
            return
        self.cfg["n43_dir"] = str(folder)
        save_config(self.cfg)
        if not self.ready and not messagebox.askyesno(
            "N43", "Il modello non è ancora pronto: N43 si apre lo stesso ma risponderà solo dopo che "
                   "avrai avviato un modello.\n\nApro N43?"):
            return
        port = self.v_port.get().strip() or "8080"
        env = {
            **os.environ,
            "N43_LLAMA_URL": f"http://127.0.0.1:{port}/v1",
            "N43_PORTA": str(N43_PORT),
            "N43_MANI": mani,
            "N43_PROGETTO": progetto,
            "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
        }
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        try:
            self.n43 = subprocess.Popen(
                [str(py), str(script)], cwd=str(folder), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        except Exception as e:
            self.n43 = None
            messagebox.showerror("N43", f"Impossibile avviare N43:\n{e}")
            return
        threading.Thread(target=self.read_output, args=(self.n43, "[n43] "), daemon=True).start()
        self.n43_mode = modo
        self.v_n43status.set("⏳ Avvio…" + (" (ibrido)" if mani else ""))
        self.write_log(f"[launcher] avvio di N43 su {self.n43_url()} (modello sulla porta {port}), "
                       "si aprirà il browser…\n")

    # ---- memoria delle schede video nella testata
    def update_gpu(self):
        def work():
            rows = gpu_utils.gpu_memory()
            self.ui_q.put(lambda: self._show_gpu(rows))

        threading.Thread(target=work, daemon=True).start()
        self.after(3000, self.update_gpu)

    def _show_gpu(self, rows):
        if len(self.gpu_bars) != len(rows):
            for w in self.gpu_box.winfo_children():
                w.destroy()
            self.gpu_bars = []
            for i, name, _, _ in rows:
                f = tk.Frame(self.gpu_box, bg=COL["testata"])
                f.pack(side="left", padx=(14, 0))
                lbl = tk.Label(f, bg=COL["testata"], fg=COL["testata2"], font=("Segoe UI", 9), anchor="w")
                lbl.pack(fill="x")
                bar = ttk.Progressbar(f, style="Gpu.Horizontal.TProgressbar", length=170, maximum=100)
                bar.pack()
                self.gpu_bars.append((lbl, bar))
        for (lbl, bar), (i, name, used, total) in zip(self.gpu_bars, rows):
            short = name.replace("NVIDIA GeForce ", "")
            lbl.configure(text=f"GPU {i} · {short} · {used / 1024:.1f}/{total / 1024:.0f} GB")
            bar["value"] = 100.0 * used / total if total else 0

    # ---- log e stato
    def read_output(self, proc, prefix):
        try:
            for line in proc.stdout:
                if prefix == "[llama] ":
                    prova = self.prova_piccola
                    if prova is not None and proc is self.server:
                        if "cannot meet free memory target" in line:
                            self.prova_piccola = None
                            self.ui_q.put(lambda p=proc, pr=prova: self.reload_on_all_gpus(p, pr))
                        elif "no changes needed" in line:
                            self.prova_piccola = None  # ci sta: resta sulla scheda piccola
                    if " I " in line[:20] and RUMORE_LLAMA.search(line):
                        continue
                    self.llama_tail = (self.llama_tail + [line])[-60:]
                self.log_q.put(prefix + line)
        except Exception:
            pass

    def write_log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        if int(self.log.index("end-1c").split(".")[0]) > 3000:
            self.log.delete("1.0", "1000.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def pump_log(self):
        chunks = []
        try:
            while True:
                chunks.append(self.log_q.get_nowait())
        except queue.Empty:
            pass
        if chunks:
            self.write_log("".join(chunks))
        try:
            while True:
                self.ui_q.get_nowait()()
        except queue.Empty:
            pass
        except Exception as e:  # un errore nell'aggiornamento non deve fermare il registro
            self.write_log(f"[launcher] errore interfaccia: {e}\n")
        self.after(150, self.pump_log)

    def check_status(self):
        if self.server is not None:
            code = self.server.poll()
            if code is not None:
                self.v_status.set(f"⚠️ Il modello si è fermato (codice {code}) – guarda la scheda «Registro»")
                self.lbl_status.configure(fg=COL["rosso"])
                self.nb.select(self.tab_log)
                hint = gpu_utils.crash_hint(self.llama_tail)
                if hint:
                    self.write_log("[launcher] " + hint + "\n")
                    messagebox.showwarning("Il modello non si è caricato", hint)
                self.server = None
                self.ready = False
            elif not self.ready and self.health_ok():
                self.ready = True
                vista = " · 👁 vista attiva" if self.vista_attiva else ""
                dove = f" · 🎮 {self.dove_gira}" if self.dove_gira else ""
                self.v_status.set(f"✅ Pronto: {self.model_name}{vista}{dove}")
                self.lbl_status.configure(fg=COL["verde"])
                app_off = self.webapp is None or self.webapp.poll() is not None
                if self.v_auto.get() and app_off:
                    self.open_app()
        if self.n43 is not None:
            code = self.n43.poll()
            if code is not None:
                self.v_n43status.set(f"⚠️ Si è chiuso (codice {code}) – guarda il registro")
                self.n43 = None
            elif self.v_n43status.get().startswith("⏳") and self.n43_online():
                ibrido = " · 🧠 locale + 🖐️ Claude" if self.n43_mode else ""
                self.v_n43status.set(f"✅ Aperto su {self.n43_url()}{ibrido}")
        if self.voice is not None:
            code = self.voice.poll()
            if code is not None:
                self.v_vstatus.set(f"⚠️ Il motore voci si è fermato (codice {code}) – guarda il registro")
                self.voice = None
            else:
                state = clone.service_status()
                self.v_vstatus.set(
                    "✅ Motore voci pronto" if state == "pronto" else "⏳ Caricamento del motore voci…"
                )
        self.after(1000, self.check_status)

    def health_ok(self) -> bool:
        port = self.v_port.get().strip() or "8080"
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.4) as r:
                return r.status == 200
        except Exception:
            return False  # durante il caricamento il server risponde 503

    def on_close(self):
        self.stop_server(quiet=True)
        self.stop_voice(quiet=True)
        if self.webapp is not None and self.webapp.poll() is None:
            self.webapp.terminate()
        if self.novel is not None and self.novel.poll() is None:
            self.novel.terminate()
        if self.n43 is not None and self.n43.poll() is None:
            self.chiudi_n43()
        if self.compiler_httpd is not None:
            self.compiler_httpd.shutdown()
        self.destroy()


ICON_FILE = BASE / "launcher.ico"
LOCK_PORT = 7899  # porta usata solo per capire se il launcher è già aperto


def gia_aperto():
    """True se un altro launcher è già in esecuzione (tiene occupata LOCK_PORT)."""
    import socket
    global _lock_socket
    _lock_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _lock_socket.bind(("127.0.0.1", LOCK_PORT))
        _lock_socket.listen(1)
        return False
    except OSError:
        return True


if __name__ == "__main__":
    # Avviato da Launcher.exe (pythonw, senza console): gli errori finiscono in un file leggibile
    if sys.stdout is None or sys.stderr is None:
        _log = open(BASE / "launcher_errori.log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = _log
    if gia_aperto():
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo("Launcher modelli locali", "Il launcher è già aperto: lo trovi nella barra delle applicazioni.")
        r.destroy()
        sys.exit(0)
    app = Launcher()
    if ICON_FILE.is_file():
        try:
            app.iconbitmap(default=str(ICON_FILE))
        except tk.TclError:
            pass
    app.mainloop()
