"""Strumenti che il modello può usare: ricerca web, lettura di pagine, file nella cartella di lavoro.

Protezioni:
- i file si possono creare/leggere solo dentro la cartella di lavoro (WORKSPACE);
- nessuno strumento cancella, sposta o esegue file; i tipi eseguibili non si possono scrivere;
- la lettura di pagine web rifiuta indirizzi della rete locale (localhost, 192.168.x.x, ecc.).
"""
import ast
import ipaddress
import json
import os
import socket
from pathlib import Path
from urllib.parse import urljoin, urlparse

WORKSPACE = Path(os.getenv("WORKSPACE", str(Path(__file__).resolve().parent / "workspace")))
TOOL_MAX_CHARS = int(os.getenv("TOOL_MAX_CHARS", "8000"))   # risultato massimo restituito al modello
MAX_WRITE_BYTES = 1_000_000
MAX_DOWNLOAD_BYTES = 2_000_000
BLOCKED_EXT = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr", ".lnk",
    ".dll", ".com", ".jar", ".reg", ".hta", ".pif", ".cpl",
}


# ------------------------------------------------------------------ file
def safe_path(rel: str) -> Path:
    """Trasforma un percorso relativo in un percorso assoluto dentro la cartella di lavoro."""
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    root = WORKSPACE.resolve()
    rel = (rel or ".").strip().replace("\\", "/")
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise ValueError("percorso fuori dalla cartella di lavoro")
    return p


def _rel(p: Path) -> str:
    return p.relative_to(WORKSPACE.resolve()).as_posix() or "."


def list_files(path: str = ".") -> str:
    p = safe_path(path)
    if not p.exists():
        return "La cartella non esiste."
    if not p.is_dir():
        return "Non è una cartella."
    rows = []
    for item in sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:200]:
        rows.append(_rel(item) + "/" if item.is_dir() else f"{_rel(item)}  ({item.stat().st_size} byte)")
    return "\n".join(rows) or "(vuota)"


def find_existing(rel: str) -> Path:
    """Come safe_path, ma un nome semplice (es. «giurista.py») viene cercato anche in codice/ e agenti/."""
    name = (rel or "").strip().replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    p = safe_path(name)
    if p.exists() or not name or "/" in name:
        return p
    for sub in ("codice", "agenti"):
        alt = safe_path(f"{sub}/{name}")
        if alt.is_file():
            return alt
    return p


def not_found_message() -> str:
    """«File non trovato» con l'elenco dei file di codice che esistono davvero."""
    names = []
    for sub in ("codice", "agenti"):
        d = safe_path(sub)
        if d.is_dir():
            names += [f"{sub}/{x.name}" for x in sorted(d.iterdir()) if x.is_file()][:30]
    msg = "File non trovato."
    if names:
        msg += " File disponibili (usa questi percorsi esatti): " + ", ".join(names) + "."
    return msg


READ_CHUNK = max(1000, TOOL_MAX_CHARS - 300)   # caratteri restituiti per ogni lettura


def read_text_file(path: str, start: int = 0) -> str:
    """Legge un file a blocchi: se è lungo, indica da quale posizione continuare."""
    p = find_existing(path)
    if not p.is_file():
        return not_found_message()
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)
    elif suffix == ".docx":
        import docx

        text = "\n".join(par.text for par in docx.Document(str(p)).paragraphs)
    else:
        text = p.read_text(encoding="utf-8", errors="replace")
    try:
        start = max(0, int(start or 0))
    except (TypeError, ValueError):
        start = 0
    if not text:
        return "(file vuoto)"
    if start >= len(text):
        return "(fine del file)"
    chunk = text[start:start + READ_CHUNK]
    if start + READ_CHUNK < len(text):
        chunk += (
            f"\n[…continua: richiama read_file con start={start + READ_CHUNK} "
            f"(totale {len(text)} caratteri)]"
        )
    return chunk


def check_python(path: str) -> str:
    """Controlla un file .py senza eseguirlo: errori di sintassi e problemi comuni."""
    p = find_existing(path)
    if not p.is_file():
        return not_found_message()
    if p.suffix.lower() != ".py":
        return "Si possono controllare solo i file .py."
    src = p.read_text(encoding="utf-8", errors="replace")
    try:
        ast.parse(src, filename=p.name)
    except SyntaxError as e:
        line = (e.text or "").strip()
        return f"Errore di sintassi alla riga {e.lineno}: {e.msg}\n  {line}"
    out = ["Sintassi corretta."]
    try:
        import io

        from pyflakes import api, reporter

        buf, err = io.StringIO(), io.StringIO()
        api.check(src, p.name, reporter.Reporter(buf, err))
        warns = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        if warns:
            out.append("Avvisi (pyflakes):\n" + "\n".join(warns[:30]))
        else:
            out.append("Nessun avviso di pyflakes (nomi non definiti, import inutilizzati).")
    except ImportError:
        out.append("(pyflakes non installato: controllata solo la sintassi)")
    return "\n".join(out)


def write_file(path: str, content: str, overwrite: bool = False) -> str:
    p = safe_path(path)
    if p.suffix.lower() in BLOCKED_EXT:
        raise ValueError(f"il tipo di file «{p.suffix}» non può essere creato")
    if p.is_dir():
        raise ValueError("il percorso indicato è una cartella")
    content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2)
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError("contenuto troppo grande (massimo 1 MB)")
    if p.exists() and not overwrite:
        return (
            "Il file esiste già. Scegli un altro nome, oppure ripeti la richiesta "
            "con overwrite=true se vuoi sostituirlo."
        )
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Salvato: {_rel(p)} ({len(content)} caratteri)"


def create_folder(path: str) -> str:
    p = safe_path(path)
    if p.exists() and not p.is_dir():
        raise ValueError("esiste già un file con questo nome")
    p.mkdir(parents=True, exist_ok=True)
    return f"Cartella pronta: {_rel(p)}/"


# ------------------------------------------------------------------- web
def web_search(query: str, max_results: int = 5) -> str:
    from ddgs import DDGS

    n = max(1, min(int(max_results), 8))
    try:
        results = DDGS().text(query, region="it-it", max_results=n)
    except Exception as e:  # la libreria segnala "nessun risultato" come eccezione
        if "no results" in str(e).lower():
            return "Nessun risultato."
        raise
    if not results:
        return "Nessun risultato."
    return "\n\n".join(
        f"{i}. {r.get('title', '')}\n   {r.get('href', '')}\n   {r.get('body', '')}"
        for i, r in enumerate(results, 1)
    )


def _check_public(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("indirizzo non valido (serve http:// o https://)")
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except socket.gaierror:
        raise ValueError("sito non raggiungibile")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError("indirizzo non consentito (rete locale)")


def html_to_text(html: str) -> str:
    try:
        import trafilatura

        text = trafilatura.extract(html, include_comments=False, include_links=False)
        if text:
            return text
    except Exception:
        pass
    from html.parser import HTMLParser

    class _Text(HTMLParser):
        SKIP = {"script", "style", "noscript", "svg", "head", "template"}

        def __init__(self):
            super().__init__()
            self.parts, self.skip = [], 0

        def handle_starttag(self, tag, attrs):
            if tag in self.SKIP:
                self.skip += 1

        def handle_endtag(self, tag):
            if tag in self.SKIP and self.skip:
                self.skip -= 1
            if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
                self.parts.append("\n")

        def handle_data(self, data):
            if not self.skip and data.strip():
                self.parts.append(data.strip() + " ")

    parser = _Text()
    parser.feed(html)
    return "".join(parser.parts).strip()


def fetch_url(url: str) -> str:
    import httpx

    headers = {"User-Agent": "Mozilla/5.0 (compatible; AssistenteLocale/1.0)"}
    with httpx.Client(timeout=15, follow_redirects=False, headers=headers) as client:
        for _ in range(5):  # redirect seguiti a mano, controllando ogni indirizzo
            _check_public(url)
            with client.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                ctype = r.headers.get("content-type", "").lower()
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_DOWNLOAD_BYTES:
                        break
                encoding = r.encoding or "utf-8"
            break
        else:
            raise ValueError("troppi reindirizzamenti")
    text = body.decode(encoding, errors="replace")
    if "html" in ctype or not ctype:
        text = html_to_text(text)
    elif not (ctype.startswith("text/") or "json" in ctype or "xml" in ctype):
        raise ValueError(f"tipo di contenuto non supportato ({ctype})")
    return text.strip() or "(pagina vuota)"


# ----------------------------------------------------------- definizioni
def _fn(name: str, description: str, props: dict, required: list) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


_S = {"type": "string"}
WEB_SCHEMAS = [
    _fn("web_search", "Cerca sul web. Restituisce titolo, indirizzo e anteprima dei risultati.",
        {"query": {"type": "string", "description": "cosa cercare"},
         "max_results": {"type": "integer", "description": "da 1 a 8 (predefinito 5)"}},
        ["query"]),
    _fn("fetch_url", "Scarica una pagina web e restituisce il testo.",
        {"url": {"type": "string", "description": "indirizzo completo, con https://"}}, ["url"]),
]
FILE_SCHEMAS = [
    _fn("list_files", "Elenca file e cartelle nella cartella di lavoro.",
        {"path": {"type": "string", "description": "sottocartella (predefinito: la cartella di lavoro)"}}, []),
    _fn("read_file",
        "Legge un file di testo, codice, PDF o DOCX dalla cartella di lavoro. I file lunghi si "
        "leggono a blocchi: se il risultato dice «continua», richiama con il valore start indicato.",
        {"path": _S,
         "start": {"type": "integer", "description": "posizione da cui leggere (predefinito 0)"}},
        ["path"]),
    _fn("check_python",
        "Controlla un file .py della cartella di lavoro senza eseguirlo: errori di sintassi, "
        "nomi non definiti, import inutilizzati. Usalo dopo aver scritto o corretto del codice.",
        {"path": _S}, ["path"]),
    _fn("write_file",
        "Salva un file di testo nella cartella di lavoro. Le sottocartelle vengono create da sole.",
        {"path": {"type": "string", "description": "percorso relativo, ad esempio appunti/idee.md"},
         "content": {"type": "string", "description": "contenuto completo del file"},
         "overwrite": {"type": "boolean", "description": "true per sostituire un file esistente"}},
        ["path", "content"]),
    _fn("create_folder", "Crea una cartella (anche annidata) nella cartella di lavoro.",
        {"path": _S}, ["path"]),
]

TOOL_FUNCS = {
    "web_search": web_search, "fetch_url": fetch_url,
    "list_files": list_files, "read_file": read_text_file,
    "write_file": write_file, "create_folder": create_folder,
    "check_python": check_python,
}
WEB_TOOLS = {"web_search", "fetch_url"}
FILE_TOOLS = {"list_files", "read_file", "write_file", "create_folder", "check_python"}


def schemas(web_on: bool, files_on: bool) -> list:
    return (WEB_SCHEMAS if web_on else []) + (FILE_SCHEMAS if files_on else [])


def tool_label(name: str, raw_args: str) -> str:
    """Titolo breve mostrato nella chat per ogni strumento usato."""
    try:
        a = json.loads(raw_args or "{}")
    except Exception:
        a = {}
    if not isinstance(a, dict):
        a = {}
    return {
        "web_search": f"🔎 Cerco: {a.get('query', '')}",
        "fetch_url": f"🌐 Leggo: {a.get('url', '')}",
        "list_files": f"📂 Elenco: {a.get('path', '.')}",
        "read_file": f"📄 Leggo il file: {a.get('path', '')}",
        "write_file": f"💾 Salvo: {a.get('path', '')}",
        "create_folder": f"📁 Creo la cartella: {a.get('path', '')}",
        "check_python": f"🧪 Controllo il codice: {a.get('path', '')}",
    }.get(name, f"🔧 {name}")


def run_tool(name: str, raw_args: str, web_on: bool, files_on: bool) -> str:
    """Esegue uno strumento richiesto dal modello. Non solleva mai eccezioni."""
    try:
        args = json.loads(raw_args or "{}")
        if not isinstance(args, dict):
            raise ValueError
    except Exception:
        return "Errore: argomenti non validi (serve un oggetto JSON)."
    allowed = (web_on and name in WEB_TOOLS) or (files_on and name in FILE_TOOLS)
    if not allowed:
        return f"Errore: lo strumento «{name}» non è disponibile."
    try:
        result = str(TOOL_FUNCS[name](**args))
    except Exception as e:
        return f"Errore: {e}"
    if len(result) > TOOL_MAX_CHARS:
        result = result[:TOOL_MAX_CHARS] + "\n[…troncato]"
    return result
