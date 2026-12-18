"""Studio romanzi: pagina web locale che scrive romanzi con il modello di llama-server.

Usa AdventureAgentCore.py (memoria in SQLite) e romanzo_engine.py. I progetti sono salvati da soli
dopo ogni passo in romanzi/<titolo>.json, quindi si può chiudere e riprendere.
"""
import json
import os
import re
import shutil
import tempfile
import threading
import traceback
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

import gradio as gr

BASE = Path(__file__).resolve().parent
DIR = Path(os.getenv("ROMANZI_DIR", str(BASE / "romanzi")))
DIR.mkdir(parents=True, exist_ok=True)
os.chdir(DIR)  # AdventureAgentCore crea i suoi database <titolo>_memory.db nella cartella corrente

import lettore  # noqa: E402
from AdventureAgentCore import AdventureAgentCore  # noqa: E402
from romanzo_engine import ChapterAborted, NovelEngine, count_words, sanitize_filename  # noqa: E402

LLM_URL = os.getenv("LLM_URL", "http://127.0.0.1:8080/v1")
PORT = int(os.getenv("ROMANZO_PORT", "7861"))
MAX_PER_SEX = 7
_ID = re.compile(r"^[\w\-]{1,80}$")


# ------------------------------------------------------------------ stato del lavoro
class Job:
    """Un solo lavoro alla volta: la generazione gira in un thread e la pagina lo osserva."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.stop = False
        self.status = "Pronto."
        self.step_start = time.time()
        self.log: list[str] = []
        self.project: dict | None = None
        self.pid: str | None = None  # nome del file del progetto (senza .json)
        self.pending_error: str | None = None  # da mostrare come avviso a comparsa
        self.version = 0  # cresce a ogni modifica del progetto, per aggiornare l'anteprima

    def say(self, text):
        self.log.append(f"{datetime.now():%H:%M:%S}  {text}")
        self.log = self.log[-400:]

    def step(self, text):
        self.status, self.step_start = text, time.time()
        self.say(text)


J = Job()


def _path(pid):
    if not _ID.match(pid or ""):
        raise ValueError("progetto non valido")
    return DIR / f"{pid}.json"


def save_project():
    if J.project and J.pid:
        tmp = _path(J.pid).with_suffix(".tmp")
        tmp.write_text(json.dumps(J.project, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_path(J.pid))
    J.version += 1


def saved_projects():
    out = []
    for p in DIR.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append((f"{d.get('title', p.stem)} · {len(d.get('chapters', []))}/{d.get('target_chapters', '?')} cap.", p.stem, p.stat().st_mtime))
        except (OSError, ValueError):
            continue
    return [(a, b) for a, b, _ in sorted(out, key=lambda x: x[2], reverse=True)]


def unique_pid(title):
    base = sanitize_filename(title) or "romanzo"
    base = re.sub(r"[^\w\-]", "", base)[:60] or "romanzo"
    pid, n = base, 2
    while _path(pid).exists():
        pid, n = f"{base}_{n}", n + 1
    return pid


def cast_text(males, females):
    return ("PERSONAGGI MASCHILI:\n" + "".join(f"- {x}\n" for x in males) +
            "\nPERSONAGGI FEMMINILI:\n" + "".join(f"- {x}\n" for x in females))


def make_engine(settings, title, males=(), females=()):
    engine = NovelEngine(title, temperature=settings["temp"], base_url=LLM_URL,
                         max_tokens=settings["max_tokens"], no_think=settings["no_think"])
    if males or females:
        engine.cast = cast_text(males, females)  # nome, ruolo e carattere, ricordati a ogni passo di scrittura
    return engine


# ------------------------------------------------------------------ lavori (in thread)
def build_recap(project, n):
    """Riassunti dei capitoli già scritti + la coda dell'ultimo: il testo intero esaurirebbe il contesto."""
    lines = []
    for ch in project["chapters"]:
        if ch["num"] < n:
            s = ch.get("summary") or ""
            if not s or s == "Importato da JSON":
                s = ch["content"][:300]
            lines.append(f"Capitolo {ch['num']}: {s}")
    prev = [c for c in project["chapters"] if c["num"] == n - 1]
    if prev:
        lines.append("\nULTIMA SCENA DEL CAPITOLO PRECEDENTE (solo per la continuità: è GIÀ stata scritta, "
                     "NON ripeterla):\n" + prev[0]["content"][-700:])
    return "\n".join(lines) or "Inizio della storia."


def write_chapters(engine, start):
    p = J.project
    target = p["target_chapters"]
    for n in range(start, target + 1):
        if J.stop:
            J.say("⏹ Fermato. Premi «Continua» per riprendere dal capitolo successivo.")
            return
        J.step(f"✍️ Scrivo il capitolo {n} di {target}")
        engine.truncated = False
        engine.dropped_repeats = 0
        prev = [c for c in p["chapters"] if c["num"] == n - 1]
        prev_text = prev[0]["content"] if prev else ""
        words = p.get("words_per_chapter", 0)
        try:
            content = engine.generate_chapter_long(
                n, p["structure"], p["genre"], p["plot_idea"], build_recap(p, n), words,
                should_stop=lambda: J.stop, prev_text=prev_text,
                progress=lambda part, w, n=n: J.step(f"✍️ Capitolo {n} di {target}: parte {part} ({w} parole finora)"))
        except ChapterAborted:
            J.say(f"⏹ Fermato a metà del capitolo {n}: il capitolo parziale non è stato salvato. "
                  "«Continua» lo riscriverà da capo.")
            return
        p["chapters"] = [c for c in p["chapters"] if c["num"] != n] + [
            {"num": n, "content": content, "summary": engine.chapter_summary(n)}]
        p["chapters"].sort(key=lambda c: c["num"])
        if engine.dropped_repeats:
            J.say(f"ℹ️ Capitolo {n}: tolti {engine.dropped_repeats} paragrafi ripetuti dal capitolo precedente.")
        if engine.truncated:
            J.say(f"⚠️ Il capitolo {n} è stato troncato dal limite di token: aumenta «Lunghezza massima».")
        save_project()
    J.status = f"✅ Romanzo completato: {target} capitoli."
    J.say("✅ Romanzo completato.")


def job_new(title, genre, target, plot, males, females, research, words, settings):
    engine = make_engine(settings, title, males, females)
    characters = ("Ogni personaggio è indicato come: nome, ruolo, carattere. Il carattere deve emergere "
                  "in modo coerente nei dialoghi, nelle reazioni e nelle scelte di ogni scena.\n\n"
                  + cast_text(males, females))
    research_text = ""
    if research:
        J.step("🔎 Cerco spunti su internet")
        research_text = engine.perform_web_research(title, genre, plot)
    J.step("🧱 Costruisco la struttura dei capitoli")
    structure = engine.generate_structure(title, genre, target, characters, research_text, plot)
    if engine.truncated:
        J.say("⚠️ La struttura potrebbe essere troncata: alza «Lunghezza massima».")
    J.pid = unique_pid(title)
    J.project = {"title": title, "genre": genre, "plot_idea": plot, "structure": structure, "prologue": "",
                 "synopsis": "", "chapters": [], "target_chapters": target,
                 "males": males, "females": females, "words_per_chapter": words}
    save_project()
    J.step("📖 Scrivo il prologo")
    J.project["prologue"] = engine.generate_prologue(title, genre, structure)
    save_project()
    write_chapters(engine, 1)


def job_continue(words, settings):
    p = J.project
    p["words_per_chapter"] = words
    engine = make_engine(settings, p["title"], p.get("males", []), p.get("females", []))
    engine.sync_db(p)
    done = max([c["num"] for c in p["chapters"]], default=0)
    if not p.get("prologue"):
        J.step("📖 Scrivo il prologo")
        p["prologue"] = engine.generate_prologue(p["title"], p["genre"], p["structure"])
        save_project()
    write_chapters(engine, done + 1)


def job_synopsis(settings):
    p = J.project
    J.step("📝 Scrivo la sinossi")
    p["synopsis"] = make_engine(settings, p["title"]).generate_synopsis(p["title"], p["genre"], p["structure"])
    save_project()
    J.status = "✅ Sinossi pronta."
    J.say("✅ Sinossi pronta.")


def job_ending(suggestions, settings):
    p = J.project
    ch = p["chapters"]
    ctx = "\n\n".join(f"Capitolo {c['num']}: {c['content']}" for c in ch[-2:])
    J.step("✍️ Riscrivo il finale")
    ch[-1]["content"] = make_engine(settings, p["title"], p.get("males", []), p.get("females", [])).generate_custom_ending(p["title"], p["genre"], ctx, suggestions)
    save_project()
    J.status = "✅ Finale riscritto."
    J.say("✅ Finale riscritto.")


def run_job(fn, *args):
    def worker():
        J.stop = False
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001
            J.status = "⚠️ Errore: " + str(e).strip()[:400].replace("\n", " ")
            J.say(f"❌ {e}")
            J.pending_error = str(e).strip()[:600] or e.__class__.__name__
            detail = traceback.format_exc()
            print(f"[ERRORE] {detail}", flush=True)  # compare nel registro del launcher
            try:
                with open(DIR / "errori.log", "a", encoding="utf-8") as f:
                    f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{detail}\n")
            except OSError:
                pass
        finally:
            J.running = False
            J.version += 1

    with J.lock:
        if J.running:
            gr.Warning("Un lavoro è già in corso: aspetta che finisca o premi «Ferma».")
            return False
        J.running = True
    threading.Thread(target=worker, daemon=True).start()
    return True


# ------------------------------------------------------------------ interfaccia
def settings_of(temp, max_tokens, no_think):
    try:
        mt = max(256, int(max_tokens))
    except (TypeError, ValueError):
        mt = 4096
    return {"temp": float(temp), "max_tokens": mt, "no_think": bool(no_think)}


def words_of(value):
    try:
        w = int(value)
    except (TypeError, ValueError):
        return 0
    return 0 if w <= 0 else min(max(w, 300), 15000)


def lines_of(text):
    return [ln.strip().lstrip("-• ").strip() for ln in (text or "").splitlines() if ln.strip()][:MAX_PER_SEX]


def sections():
    p = J.project
    out = {}
    if p:
        if p.get("synopsis"):
            out["Sinossi"] = p["synopsis"]
        if p.get("prologue"):
            out["Prologo"] = p["prologue"]
        for c in p["chapters"]:
            out[f"Capitolo {c['num']}"] = c["content"]
    return out


def words_info():
    p = J.project
    if not p:
        return ""
    words = sum(count_words(c["content"]) for c in p["chapters"]) + count_words(p.get("prologue"))
    return f"{len(p['chapters'])}/{p.get('target_chapters', '?')} capitoli · circa {words:,} parole".replace(",", ".")


_model = {"t": 0.0, "text": ""}


def model_state():
    """Il server del modello risponde? Controllo breve, ripetuto al massimo ogni 4 secondi."""
    if time.time() - _model["t"] > 4:
        try:
            urllib.request.urlopen(LLM_URL.rstrip("/") + "/models", timeout=1.5).read()
            text = "🟢 Modello pronto"
        except urllib.error.HTTPError as e:
            text = "🟡 Il modello si sta ancora caricando…" if e.code == 503 else f"🔴 Il server risponde con errore {e.code}"
        except Exception:  # noqa: BLE001
            text = ("🔴 Il modello non è acceso: apri il launcher, premi «Carica modello» e aspetta «Pronto» "
                    f"({LLM_URL})")
        _model.update(t=time.time(), text=text)
    return _model["text"]


def status_text():
    if J.running:
        return f"⏳ {J.status} · {int(time.time() - J.step_start)} s"
    return f"{model_state()}\n\n{J.status}"


def view(selected=None, follow=True):
    """Menu e anteprima aggiornati: segue l'ultima sezione se richiesto."""
    sec = sections()
    labels = list(sec)
    chosen = (labels[-1] if follow and labels else selected) if selected not in labels or follow else selected
    if chosen not in labels:
        chosen = labels[-1] if labels else None
    return (gr.Dropdown(choices=labels, value=chosen), sec.get(chosen, "Il testo comparirà qui mentre il modello scrive."))


def tick(selected, follow, seen):
    if J.pending_error:
        msg, J.pending_error = J.pending_error, None
        gr.Warning(f"Errore: {msg}", duration=60)
    log = "\n".join(J.log[-120:])
    if J.version != seen:
        d, text = view(selected, follow and J.running)
        return status_text(), log, words_info(), d, text, J.version
    return status_text(), log, words_info(), gr.skip(), gr.skip(), seen


def show_section(label):
    return sections().get(label, "")


def start_new(title, genre, chapters, plot, males, females, research, words, temp, max_tokens, no_think):
    title = (title or "").strip()
    plot = (plot or "").strip()
    try:
        target = int(chapters)
        assert 1 <= target <= 200
    except (TypeError, ValueError, AssertionError):
        gr.Warning("Inserisci un numero di capitoli tra 1 e 200.")
        return
    if not title or not plot:
        gr.Warning("Servono almeno il titolo e la trama.")
        return
    J.log.clear()
    run_job(job_new, title, genre, target, plot, lines_of(males), lines_of(females), research,
            words_of(words), settings_of(temp, max_tokens, no_think))


def start_continue(words, temp, max_tokens, no_think):
    p = J.project
    if not p:
        gr.Warning("Carica o crea prima un progetto.")
    elif len(p["chapters"]) >= p.get("target_chapters", 0) and p.get("prologue"):
        gr.Info("Tutti i capitoli sono già scritti.")
    elif not p.get("structure"):
        gr.Warning("Questo progetto non ha una struttura: non posso continuarlo.")
    else:
        run_job(job_continue, words_of(words), settings_of(temp, max_tokens, no_think))


def start_synopsis(temp, max_tokens, no_think):
    if not J.project:
        gr.Warning("Carica o crea prima un progetto.")
    else:
        run_job(job_synopsis, settings_of(temp, max_tokens, no_think))


def start_ending(suggestions, temp, max_tokens, no_think):
    if not J.project or not J.project["chapters"]:
        gr.Warning("Serve un progetto con almeno un capitolo.")
    elif not (suggestions or "").strip():
        gr.Warning("Scrivi come vuoi che finisca la storia.")
    else:
        run_job(job_ending, suggestions.strip(), settings_of(temp, max_tokens, no_think))


def stop_job():
    if J.running:
        J.stop = True
        J.say("⏹ Richiesta di stop: mi fermo alla fine del passo in corso.")


def load_project(pid):
    if J.running:
        gr.Warning("Aspetta la fine del lavoro in corso.")
        return [gr.skip()] * 10
    try:
        p = json.loads(_path(pid).read_text(encoding="utf-8"))
        p.setdefault("chapters", [])
        p.setdefault("target_chapters", len(p["chapters"]))
    except (OSError, ValueError, TypeError) as e:
        gr.Warning(f"Non riesco ad aprire il progetto: {e}")
        return [gr.skip()] * 10
    J.project, J.pid = p, pid
    J.log.clear()
    J.status = f"📂 Aperto «{p.get('title', pid)}»."
    J.say(J.status)
    J.version += 1
    d, text = view(None, True)
    genres = AdventureAgentCore.AVAILABLE_GENRES
    return (p.get("title", ""), p.get("plot_idea", ""), p["genre"] if p.get("genre") in genres else genres[0],
            p["target_chapters"] or 10, p.get("words_per_chapter", 0), "\n".join(p.get("males", [])), "\n".join(p.get("females", [])), d, text, J.version)


def export_word():
    p = J.project
    if not p or not (p["chapters"] or p.get("prologue")):
        gr.Warning("Non c'è ancora nulla da esportare.")
        return gr.File(visible=False)
    out = Path(tempfile.mkdtemp()) / f"{sanitize_filename(p['title']) or 'romanzo'}.docx"
    NovelEngine.export_to_word(str(out), p["title"], p.get("prologue", ""), p["chapters"], p.get("synopsis", ""))
    return gr.File(value=str(out), visible=True)


def refresh_projects():
    return gr.Dropdown(choices=saved_projects())


# ------------------------------------------------------------------ lettura ad alta voce
class Reader:
    """Lettura a parti: la parte 1 parte appena è pronta, le altre arrivano mentre si ascolta."""

    def __init__(self):
        self.running = False
        self.stop = False
        self.parts: list[str] = []
        self.total = 0
        self.cursor = -1  # parte caricata nel player
        self.waiting = False  # il player aspetta la prossima parte
        self.error: str | None = None
        self.shown_error = True
        self.dir: str | None = None
        self.label = ""


RD = Reader()


def _read_worker(chunks, voice, folder):
    try:
        for i, text in enumerate(chunks):
            if RD.stop:
                break
            out = os.path.join(folder, f"parte_{i + 1:02d}.wav")
            lettore.synth_part(text, voice, out, should_stop=lambda: RD.stop)
            RD.parts.append(out)
    except Exception as e:  # noqa: BLE001
        if not RD.stop:
            RD.error, RD.shown_error = str(e).strip() or e.__class__.__name__, False
            print(f"[ERRORE lettura] {traceback.format_exc()}", flush=True)
    finally:
        RD.running = False


def start_read(label, voice):
    text = sections().get(label or "")
    if not text:
        gr.Warning("Scegli prima una sezione da leggere (menu «Sezione» qui sopra).")
        return
    if RD.running:
        gr.Warning("Sto già preparando una lettura: premi «Ferma lettura» per cambiarla.")
        return
    if voice == "windows" and os.name != "nt":
        gr.Warning("La voce di Windows c'è solo su Windows: scegli Sara o Nicola.")
        return
    chunks = lettore.split_parts(text)
    if not chunks:
        gr.Warning("Questa sezione non ha testo da leggere.")
        return
    if RD.dir:
        shutil.rmtree(RD.dir, ignore_errors=True)
    RD.dir = tempfile.mkdtemp(prefix="romanzo_audio_")
    RD.parts, RD.total, RD.cursor, RD.waiting, RD.error, RD.shown_error = [], len(chunks), -1, True, None, True
    RD.running, RD.stop, RD.label = True, False, label
    threading.Thread(target=_read_worker, args=(chunks, voice, RD.dir), daemon=True).start()


def stop_read():
    RD.stop = True
    RD.waiting = False


def reader_status():
    if RD.error:
        return f"⚠️ Lettura non riuscita: {RD.error}"
    if RD.running:
        return f"🔊 Preparo l'audio di «{RD.label}»: pronte {len(RD.parts)} parti su {RD.total}…"
    if RD.parts:
        return f"✅ «{RD.label}»: {len(RD.parts)} parti pronte (circa 2-3 minuti l'una)."
    return "Scegli una sezione e premi «Leggi»."


def _load_part(i):
    RD.cursor, RD.waiting = i, False
    return gr.Audio(value=RD.parts[i], autoplay=True), gr.Dropdown(value=f"Parte {i + 1}")


def rtick(part_value):
    if RD.error and not RD.shown_error:
        RD.shown_error = True
        gr.Warning(f"Lettura non riuscita: {RD.error}", duration=60)
    labels = [f"Parte {i + 1}" for i in range(len(RD.parts))]
    audio, drop = gr.skip(), gr.Dropdown(choices=labels, value=part_value if part_value in labels else None)
    if RD.waiting and len(RD.parts) > RD.cursor + 1:
        audio, drop = _load_part(RD.cursor + 1)
        drop = gr.Dropdown(choices=labels, value=f"Parte {RD.cursor + 1}")
    return reader_status(), drop, audio


def play_next():
    """Il player ha finito la parte: carica la successiva, o la aspetta se non è ancora pronta."""
    if RD.cursor + 1 < len(RD.parts):
        return _load_part(RD.cursor + 1)
    if RD.running or RD.cursor + 1 < RD.total:
        RD.waiting = not RD.stop
    return gr.skip(), gr.skip()


def pick_part(value):
    try:
        i = int(str(value).split()[-1]) - 1
    except (ValueError, IndexError):
        return gr.skip()
    if 0 <= i < len(RD.parts):
        RD.cursor, RD.waiting = i, False
        return gr.Audio(value=RD.parts[i], autoplay=True)
    return gr.skip()


DARK_JS = """() => {
  const u = new URL(window.location.href);
  if (u.searchParams.get('__theme') !== 'dark') {
    u.searchParams.set('__theme', 'dark');
    window.location.replace(u.toString());
    return;
  }
  document.body.classList.add('dark');
  document.documentElement.style.colorScheme = 'dark';
}"""

with gr.Blocks(title="Studio romanzi") as demo:
    gr.Markdown("# 📖 Studio romanzi\nScrive con il modello caricato dal launcher. Tutto resta sul tuo PC.")
    with gr.Row():
        with gr.Column(scale=4):
            with gr.Tabs():
                with gr.Tab("Nuovo romanzo"):
                    title = gr.Textbox(label="Titolo")
                    with gr.Row():
                        genre = gr.Dropdown(AdventureAgentCore.AVAILABLE_GENRES, value=AdventureAgentCore.AVAILABLE_GENRES[0], label="Genere")
                        chapters = gr.Number(value=10, precision=0, minimum=1, maximum=200, label="Numero capitoli")
                        words = gr.Number(value=5000, precision=0, minimum=0, maximum=15000,
                                          label="Parole per capitolo (circa; 0 = libero)")
                    plot = gr.Textbox(label="Trama e indicazioni", lines=6, placeholder="Di cosa parla la storia, come inizia, come finisce, tono…")
                    with gr.Row():
                        males = gr.Textbox(label="Personaggi maschili (uno per riga, max 7: nome, ruolo, carattere)", lines=4,
                                           placeholder="Marco, il detective, nervoso e testardo\nLuca, il barista, tranquillo e ironico")
                        females = gr.Textbox(label="Personaggi femminili (uno per riga, max 7: nome, ruolo, carattere)", lines=4,
                                             placeholder="Elena, la testimone, serafica e misteriosa\nGiulia, la sorella, impulsiva e generosa")
                    research = gr.Checkbox(label="Cerca spunti su internet prima di scrivere", value=False)
                    with gr.Row():
                        go = gr.Button("✨ Crea il romanzo", variant="primary")
                        cont = gr.Button("▶️ Continua")
                        stop = gr.Button("⏹ Ferma")
                with gr.Tab("Progetti salvati"):
                    proj_sel = gr.Dropdown(saved_projects(), label="Progetti (salvati da soli dopo ogni passo)", value=None)
                    gr.Markdown("Scegli un progetto per riaprirlo. Se è incompleto, premi **Continua** nella scheda «Nuovo romanzo».")
                with gr.Tab("Rifiniture"):
                    synopsis_btn = gr.Button("📝 Genera la sinossi")
                    ending_txt = gr.Textbox(label="Come vuoi che finisca la storia", lines=4)
                    ending_btn = gr.Button("✍️ Riscrivi il finale")
                    export_btn = gr.Button("⬇️ Esporta in Word (.docx)")
                    export_file = gr.File(label="File Word", visible=False)
        with gr.Column(scale=3):
            status = gr.Markdown(status_text())
            info = gr.Markdown("")
            temp = gr.Slider(0.1, 1.5, value=0.7, step=0.1, label="Temperatura (creatività)")
            max_tokens = gr.Number(value=4096, precision=0, minimum=256, label="Lunghezza massima per risposta (token)")
            no_think = gr.Checkbox(label="Disattiva il ragionamento (consigliato per scrivere)", value=True)
    with gr.Tabs():
        with gr.Tab("📖 Anteprima"):
            with gr.Row():
                sec_sel = gr.Dropdown([], label="Sezione", scale=3)
                follow = gr.Checkbox(label="Segui il testo mentre viene scritto", value=True, scale=1)
            with gr.Accordion("🔊 Ascolta (lettura ad alta voce)", open=True):
                with gr.Row():
                    read_voice = gr.Dropdown(lettore.voice_choices(), value="if_sara", label="Voce", scale=3)
                    read_btn = gr.Button("🔊 Leggi la sezione scelta", variant="primary", scale=2)
                    read_stop = gr.Button("⏹ Ferma lettura", scale=1)
                read_status = gr.Markdown("Scegli una sezione e premi «Leggi».")
                with gr.Row():
                    player = gr.Audio(label="Audio", interactive=False, autoplay=True, scale=4)
                    part_sel = gr.Dropdown([], label="Parte", scale=1)
            preview = gr.Textbox(label="Testo", lines=24, max_lines=40, interactive=False)
        with gr.Tab("📜 Registro"):
            log_box = gr.Textbox(label="Cosa sta facendo", lines=18, max_lines=18, interactive=False)

    seen = gr.State(-1)
    timer = gr.Timer(1.5)
    ui = [status, log_box, info, sec_sel, preview, seen]
    timer.tick(tick, [sec_sel, follow, seen], ui)
    sec_sel.input(show_section, sec_sel, preview)
    rtimer = gr.Timer(1.5)
    rtimer.tick(rtick, part_sel, [read_status, part_sel, player])
    read_btn.click(start_read, [sec_sel, read_voice], None)
    read_stop.click(stop_read, None, None)
    player.stop(play_next, None, [player, part_sel])
    part_sel.input(pick_part, part_sel, player)
    read_voice.focus(lambda: gr.Dropdown(choices=lettore.voice_choices()), None, read_voice)
    go.click(start_new, [title, genre, chapters, plot, males, females, research, words, temp, max_tokens, no_think], None)
    cont.click(start_continue, [words, temp, max_tokens, no_think], None)
    stop.click(stop_job, None, None)
    synopsis_btn.click(start_synopsis, [temp, max_tokens, no_think], None)
    ending_btn.click(start_ending, [ending_txt, temp, max_tokens, no_think], None)
    export_btn.click(export_word, None, export_file)
    proj_sel.input(load_project, proj_sel, [title, plot, genre, chapters, words, males, females, sec_sel, preview, seen])
    proj_sel.focus(refresh_projects, None, proj_sel)  # elenco aggiornato quando lo apri
    demo.load(refresh_projects, None, proj_sel)
    demo.load(None, None, None, js=DARK_JS)

def _port_busy(port):
    import socket
    with socket.socket() as sk:
        sk.settimeout(0.5)
        return sk.connect_ex(("127.0.0.1", port)) == 0


def _is_studio(port):
    try:
        return "Studio romanzi" in urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    port = PORT
    if _port_busy(port) and _is_studio(port):
        print(f"Lo studio romanzi è già aperto su http://127.0.0.1:{port}: lo apro nel browser.")
        webbrowser.open(f"http://127.0.0.1:{port}/?__theme=dark")
        raise SystemExit(0)
    while _port_busy(port) and port < PORT + 20:  # porta occupata da un altro programma
        port += 1
    threading.Timer(2.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}/?__theme=dark")).start()
    demo.launch(server_port=port, inbrowser=False)
