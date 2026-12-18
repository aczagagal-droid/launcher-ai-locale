"""Strumenti GitHub per l'assistente: cerca progetti e li scarica nella cartella di lavoro.

I file vengono solo salvati (mai eseguiti) in codice/github/<autore>__<progetto>/.
"""
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

import tools

API = "https://api.github.com"
MAX_ZIP_BYTES = 30_000_000
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 200
MAX_TOTAL_BYTES = 10_000_000
EXTENSIONS = {
    ".py", ".json", ".csv", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".txt", ".md", ".js", ".ts", ".html", ".css", ".sql", ".sh",
}
KEEP_NAMES = {"license", "licence", "copying", "readme"}  # anche senza estensione
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
NAMES = ("github_search", "github_download")


def _schema(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }}


def schemas(web_on: bool, files_on: bool) -> list:
    out = []
    if web_on:
        out.append(_schema(
            "github_search", "Cerca progetti pubblici su GitHub.",
            {"query": {"type": "string", "description": "Parole chiave, meglio in inglese"}},
            ["query"],
        ))
    if web_on and files_on:
        out.append(_schema(
            "github_download",
            "Scarica i file di testo di un progetto GitHub in codice/github/.",
            {"repo": {"type": "string", "description": "autore/progetto oppure indirizzo GitHub"},
             "folder": {"type": "string", "description": "Facoltativo: solo questa sottocartella"}},
            ["repo"],
        ))
    return out


def label(name: str) -> str:
    return "🔎 Cerco su GitHub" if name == "github_search" else "⬇️ Scarico da GitHub"


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "assistente-locale", "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"risposta troppo grande (oltre {limit // 1_000_000} MB)")
    return data


def search(query: str) -> str:
    params = urllib.parse.urlencode({"q": query, "per_page": 5})
    items = json.loads(_get(f"{API}/search/repositories?{params}", 2_000_000)).get("items", [])
    if not items:
        return "Nessun progetto trovato: prova con parole diverse, in inglese."
    lines = []
    for i in items:
        lic = (i.get("license") or {}).get("spdx_id") or "nessuna licenza indicata"
        lines.append(
            f"- {i['full_name']} (★{i.get('stargazers_count', 0)}, {lic}): "
            f"{(i.get('description') or '')[:150]}"
        )
    return "\n".join(lines)


def parse_repo(text: str) -> str:
    s = re.sub(r"^(https?://)?(www\.)?github\.com/", "", text.strip())
    parts = [p for p in s.split("/") if p]
    if len(parts) < 2:
        raise ValueError("indica il progetto come autore/progetto")
    owner, name = parts[0], parts[1].removesuffix(".git")
    for p in (owner, name):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", p) or p.strip(".") == "":
            raise ValueError("nome del progetto non valido")
    return f"{owner}/{name}"


def _safe_parts(parts) -> bool:
    """Rifiuta percorsi che uscirebbero dalla cartella o non validi su Windows."""
    return all(
        p not in ("", ".", "..")
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', p)
        and not p.endswith((" ", "."))
        and p.split(".")[0].lower() not in RESERVED
        for p in parts
    )


def extract(data: bytes, dest: Path, folder: str = "") -> tuple[list[str], int]:
    """Estrae i file di testo dello zip in dest. Restituisce (salvati, quanti saltati)."""
    saved, skipped, total = [], 0, 0
    wanted = PurePosixPath(folder.strip("/")).parts if folder.strip("/") else ()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        # prima i file vicini alla radice: se si arriva al limite restano i più importanti
        for info in sorted(z.infolist(), key=lambda i: (i.filename.count("/"), i.filename)):
            if info.is_dir():
                continue
            parts = tuple(info.filename.split("/")[1:])  # via la cartella radice dello zip
            if not parts or parts[:len(wanted)] != wanted:
                continue
            p = PurePosixPath(parts[-1])
            is_link = (info.external_attr >> 16) & 0o170000 == 0o120000
            useful = p.suffix.lower() in EXTENSIONS or p.stem.lower() in KEEP_NAMES
            if (is_link or not useful or not _safe_parts(parts)
                    or info.file_size > MAX_FILE_BYTES or len(saved) >= MAX_FILES
                    or total + info.file_size > MAX_TOTAL_BYTES):
                skipped += 1
                continue
            target = dest.joinpath(*parts)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                content = z.read(info)
                target.write_bytes(content)
            except OSError:  # es. percorso troppo lungo su Windows
                skipped += 1
                continue
            total += len(content)
            saved.append("/".join(parts))
    return saved, skipped


def download(repo: str, folder: str = "") -> str:
    repo = parse_repo(repo)
    data = _get(f"{API}/repos/{repo}/zipball", MAX_ZIP_BYTES)
    base = tools.WORKSPACE / "codice" / "github"
    name = repo.replace("/", "__")
    dest, n = base / name, 2
    while dest.exists():  # non sovrascrivo mai una copia già scaricata (o modificata)
        dest, n = base / f"{name}_{n}", n + 1
    saved, skipped = extract(data, dest, folder)
    if not saved:
        return "Nessun file di testo da salvare (controlla il nome della sottocartella)."
    root = f"codice/github/{dest.name}"
    shown = "\n".join(f"{root}/{f}" for f in saved[:60])
    more = f"\n…e altri {len(saved) - 60} file" if len(saved) > 60 else ""
    return (f"Scaricati {len(saved)} file in {root} ({skipped} saltati). "
            f"Leggili con read_file usando questi percorsi:\n{shown}{more}")


def run_tool(name: str, args: str, web_on: bool, files_on: bool) -> str:
    if not web_on or (name == "github_download" and not files_on):
        return "Errore: attiva le ricerche su internet e il salvataggio dei file."
    try:
        a = json.loads(args or "{}")
        if name == "github_search":
            return search(str(a["query"]))
        return download(str(a["repo"]), str(a.get("folder") or ""))
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            return "Errore: limite di richieste di GitHub raggiunto, riprova più tardi."
        if e.code == 404:
            return "Errore: progetto non trovato (o privato)."
        return f"Errore di GitHub: {e.code}"
    except Exception as e:
        return f"Errore: {e}"
