"""Utilità per la memoria delle schede video: stato (nvidia-smi) e server llama rimasti accesi."""
import os
import re
import subprocess

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OOM = re.compile(r"out of memory|cudamalloc failed|failed to allocate|unable to allocate|cuda error|"
                 r"cannot allocate|insufficient memory", re.I)
BIND = re.compile(r"couldn't bind|address already in use|bind.*fail", re.I)


def _run(cmd, timeout=8):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW, errors="replace").stdout


def gpu_memory():
    """[(indice, nome, usata_MB, totale_MB)] oppure [] se nvidia-smi non risponde."""
    try:
        out = _run(["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total",
                    "--format=csv,noheader,nounits"])
        rows = []
        for line in out.strip().splitlines():
            i, name, used, total = [x.strip() for x in line.split(",")]
            rows.append((i, name, int(used), int(total)))
        return rows
    except Exception:  # noqa: BLE001
        return []


def pc_load():
    """(carico del processore in %, RAM usata in MB, RAM totale in MB) oppure None se manca psutil."""
    try:
        import psutil
        ram = psutil.virtual_memory()
        # misura su mezzo secondo: senza intervallo psutil dà 0, perché ogni lettura avviene in un thread nuovo
        return psutil.cpu_percent(0.5), (ram.total - ram.available) / 1048576, ram.total / 1048576
    except Exception:  # noqa: BLE001
        return None


def gpu_summary():
    rows = gpu_memory()
    if not rows:
        return "memoria GPU non leggibile (nvidia-smi non risponde)"
    return "; ".join(f"GPU {i} {n}: {u / 1024:.1f} di {t / 1024:.1f} GB in uso" for i, n, u, t in rows)


def stray_servers(exclude_pid=None):
    """PID dei llama-server.exe in esecuzione (Windows), escluso quello del launcher."""
    if os.name != "nt":
        return []
    try:
        out = _run(["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/FO", "CSV", "/NH"])
    except Exception:  # noqa: BLE001
        return []
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.strip().split('","')]
        if len(parts) > 1 and parts[0].lower() == "llama-server.exe" and parts[1].isdigit():
            if int(parts[1]) != exclude_pid:
                pids.append(int(parts[1]))
    return pids


def kill_pids(pids):
    for pid in pids:
        try:
            _run(["taskkill", "/PID", str(pid), "/F", "/T"])
        except Exception:  # noqa: BLE001
            pass


def crash_hint(tail_lines):
    """Spiega in italiano perché il server si è fermato, guardando le ultime righe del suo registro."""
    text = "\n".join(tail_lines)
    if OOM.search(text):
        return ("Memoria della scheda video insufficiente. Prova: «🧹 Libera GPU», chiudere LM Studio o altri "
                "programmi che usano la GPU, abbassare il Contesto (8192) o scegliere un modello più piccolo.")
    if BIND.search(text):
        return "La porta è già occupata (probabilmente un altro llama-server): premi «🧹 Libera GPU»."
    return ""
