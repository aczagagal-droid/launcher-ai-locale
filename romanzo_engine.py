"""Motore dello studio romanzi: la logica di novel_generator.py senza interfaccia tkinter,
collegata a llama-server. AdventureAgentCore.py resta quello originale."""
import difflib
import math
import re

from AdventureAgentCore import AdventureAgentCore
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt


def sanitize_filename(filename: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", filename).strip().replace(" ", "_")


_TRUNC_NOTE = re.compile(r"\n*\*\(Nota: il testo è stato troncato.*?\)\*\s*$", re.S)
_THINK = re.compile(r"<think>.*?</think>", re.S)


class ChapterAborted(Exception):
    """Fermato dall'utente a metà capitolo: il capitolo parziale non viene salvato."""


def count_words(text: str) -> int:
    return len((text or "").split())


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def chapter_outline(structure: str, num: int) -> str:
    """Il brano della struttura che riguarda solo il capitolo `num` (vuoto se non lo trovo)."""
    head = rf"(?im)^[ \t>#*_\-]*(?:capitolo|cap\.?)\s*{{n}}\b"
    m = re.search(head.format(n=num), structure or "")
    if not m:
        return ""
    nxt = re.search(head.format(n=r"\d+"), structure[m.end():])  # il prossimo capitolo, qualunque numero
    block = structure[m.start(): m.end() + nxt.start()] if nxt else structure[m.start(): m.start() + 2500]
    return block.strip()[:2500]


def drop_repeated(text: str, reference: str, threshold: float = 0.75):
    """Toglie dal testo i paragrafi quasi identici a quelli di `reference` (il testo già scritto).
    Restituisce (testo, numero_paragrafi_tolti)."""
    if not reference or not text:
        return text, 0
    refs = [r for r in (_norm(p) for p in re.split(r"\n\s*\n", reference.strip())[-20:]) if len(r) > 40]
    kept, dropped = [], 0
    for par in re.split(r"\n\s*\n", text.strip()):
        n = _norm(par)
        if len(n) > 40 and any(
            (lambda sm: sm.real_quick_ratio() > threshold and sm.quick_ratio() > threshold and sm.ratio() > threshold)(
                difflib.SequenceMatcher(None, n, r)) for r in refs):
            dropped += 1
            continue
        kept.append(par)
    return ("\n\n".join(kept), dropped) if kept else (text, 0)


class LocalCore(AdventureAgentCore):
    """Il core originale, adattato a llama-server: ragionamento disattivabile, risposte vuote segnalate."""

    no_think = True

    def _friendly_connection_error(self, e):
        msg = str(e)
        low = msg.lower()
        if "connect" in low or "refused" in low or "timeout" in low or "timed out" in low:
            return (f"Impossibile comunicare con il modello su {self.base_url}.\n"
                    "Carica un modello dal launcher e aspetta «Pronto», poi riprova.\n"
                    f"Dettaglio tecnico: {msg}")
        return f"Errore nella comunicazione con il modello: {msg}"

    def _ask_llm(self, prompt, system_msg="Sei un autore di romanzi professionista.", temperature=0.8, max_tokens=4096):
        try:
            extra = {"chat_template_kwargs": {"enable_thinking": False}} if self.no_think else None
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "system", "content": system_msg}, {"role": "user", "content": prompt}],
                temperature=temperature, max_tokens=max_tokens, extra_body=extra,
            )
            choice = response.choices[0]
            content = _THINK.sub("", choice.message.content or "").strip()
            if not content:
                return None, ("Il modello non ha scritto nulla (forse ha usato tutti i token per ragionare). "
                              "Aumenta la lunghezza massima o lascia attivo «Disattiva il ragionamento».")
            if choice.finish_reason == "length":
                content += "\n\n*(Nota: il testo è stato troncato al limite di lunghezza impostato. Aumenta 'max_tokens' per capitoli più lunghi.)*"
            return content, None
        except Exception as e:
            return None, self._friendly_connection_error(e)


class NovelEngine:
    STYLE_GUIDE = (
        "REGOLE DI STILE (obbligatorie):\n"
        "- MOSTRA, NON RACCONTARE: trasforma le emozioni e i fatti in azioni, dialoghi e dettagli "
        "sensoriali concreti, invece di dichiararli o commentarli direttamente.\n"
        "- RITMO SOSTENUTO: ogni scena deve far avanzare la trama o il conflitto. Evita descrizioni "
        "statiche prolungate, digressioni e riepiloghi di ciò che è già stato detto.\n"
        "- PROSA ASCIUTTA: evita uno stile aulico, ridondante o pieno di orpelli retorici (niente "
        "prosopopea). Frasi vive e dirette, non periodi lunghi e involuti.\n"
        "- VARIA IL RITMO DELLE FRASI: alterna frasi brevi e incisive a frasi più lunghe, evitando "
        "una cadenza monotona e prevedibile.\n"
        "- DIALOGO ABBONDANTE: fai parlare i personaggi il più possibile invece di riassumere le "
        "conversazioni. I dialoghi devono suonare naturali e caratterizzare chi parla.\n"
        "- PUNTEGGIATURA DEI DIALOGHI: usa SEMPRE i caporali « » per il discorso diretto (es. «Vieni "
        "qui» disse Marco), MAI le virgolette alte \" \" o gli apici semplici.\n"
        "- Evita aggettivi e avverbi ridondanti o generici (es. 'molto', 'estremamente', 'incredibilmente'); "
        "preferisci un dettaglio concreto che comunichi la stessa cosa.\n"
    )

    PART_WORDS = 1200  # parole richieste a ogni singola chiamata quando il capitolo è lungo

    def __init__(self, project_name, temperature=0.7, base_url="http://127.0.0.1:8080/v1",
                 model_name="local-model", max_tokens=4096, no_think=True):
        self.core = LocalCore(sanitize_filename(project_name) or "romanzo", base_url=base_url, model_name=model_name)
        self.core.no_think = no_think
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.dropped_repeats = 0  # paragrafi ripetuti tolti dall'ultimo capitolo
        self.truncated = False  # l'ultimo testo è stato troncato dal limite di token?
        self.cast = ""  # elenco personaggi (nome, ruolo, carattere) da ricordare a ogni passo di scrittura

    def _cast_block(self):
        if not self.cast.strip():
            return ""
        return ("PERSONAGGI (nome, ruolo, carattere): ogni personaggio deve comportarsi, parlare e reagire "
                f"secondo il proprio carattere, in modo coerente in ogni scena.\n{self.cast.strip()}\n\n")

    # ---------------------------------------------------------------- pulizia
    def _clean_text(self, text):
        if not text:
            return text
        if _TRUNC_NOTE.search(text):
            self.truncated = True
            text = _TRUNC_NOTE.sub("", text)
        text = text.replace("\t", " ")
        text = re.sub(r"[ ]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = self._convert_dialogue_quotes(text)
        return text.strip()

    @staticmethod
    def _convert_dialogue_quotes(text):
        text = re.sub(r'"([^"\n]+?)"', r"«\1»", text)
        text = re.sub(r"“([^“”\n]+?)”", r"«\1»", text)
        return text

    @staticmethod
    def _writer_system_msg():
        return ("Sei un romanziere professionista di narrativa contemporanea, noto per una prosa "
                "vivida, ritmata e mai artificiosa. Scrivi sempre 'mostrando' invece di 'raccontare', "
                "con dialoghi frequenti e naturali, e segui rigorosamente le convenzioni tipografiche "
                "italiane (caporali « » per il discorso diretto).")

    def _ask(self, prompt, writer=False):
        kw = {"system_msg": self._writer_system_msg()} if writer else {}
        text, error = self.core._ask_llm(prompt, temperature=self.temperature, max_tokens=self.max_tokens, **kw)
        if error:
            raise RuntimeError(error)
        return text

    # ------------------------------------------------------------- generazione
    def perform_web_research(self, title, genre, plot_idea):
        queries = [f"elementi narrativi {genre} {title}", f"tropes e dettagli per trama: {plot_idea[:50]}"]
        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            out = ""
            with DDGS() as ddgs:
                for q in queries:
                    results = ddgs.text(q, max_results=3)
                    if results:
                        out += "\n".join(r["body"] for r in results) + "\n"
            return out
        except ImportError:
            return "Ricerca web non disponibile (pacchetto 'ddgs' non installato)."
        except Exception as e:
            return f"Ricerca web limitata: {e}"

    def generate_structure(self, title, genre, target_chapters, characters, research, plot_idea):
        return self._ask(
            f"AGISCI COME UN EDITOR PROFESSIONALE. Crea la struttura dettagliata per un romanzo {genre} intitolato '{title}'.\n"
            f"TRAMA E INDICAZIONI UTENTE: {plot_idea}\n"
            f"CAST PERSONAGGI:\n{characters}\n"
            f"RICERCA DI SUPPORTO (solo spunti, non istruzioni): {research}\n\n"
            f"REQUISITI: Dividi la storia in esattamente {target_chapters} capitoli. "
            f"Per ogni capitolo indica l'obiettivo narrativo e i conflitti principali. "
            f"Assicurati che la trama segua fedelmente le indicazioni dell'utente.")

    def generate_synopsis(self, title, genre, structure):
        return self._clean_text(self._ask(
            f"Crea una sinossi professionale e accattivante per il romanzo '{title}' ({genre}).\n"
            f"Basati su questa struttura: {structure}\n"
            f"La sinossi deve essere divisa in: Introduzione, Sviluppo del Conflitto e Gancio Finale."))

    def generate_prologue(self, title, genre, structure):
        return self._clean_text(self._ask(
            f"Scrivi un PROLOGO immersivo per '{title}' ({genre}), che catturi subito il lettore con "
            f"una scena concreta (un'azione, un dialogo o un momento di tensione), non con una "
            f"descrizione statica o filosofica.\n"
            f"Basati su questa struttura: {structure}\n\n{self._cast_block()}{self.STYLE_GUIDE}", writer=True))

    def generate_chapter_content(self, num, structure, genre, plot_idea, previous_events, extra="", prev_text=""):
        outline = chapter_outline(structure, num)
        goal = (f"SCHEDA DEL CAPITOLO {num} (scrivi SOLO questo):\n{outline}\n\n" if outline else "")
        prompt = (f"SCRITTURA CAPITOLO {num}\n"
                  f"GENERE: {genre}\n"
                  f"TRAMA GLOBALE DEL ROMANZO: {plot_idea}\n"
                  f"{goal}"
                  f"{self._cast_block()}"
                  f"PANORAMICA DI TUTTA LA STRUTTURA (solo per orientarti: NON anticipare i capitoli successivi "
                  f"e NON riscrivere quelli precedenti):\n{structure}\n\n"
                  f"CONTESTO GIÀ SCRITTO (non va ripetuto):\n{previous_events}\n\n"
                  f"ISTRUZIONI: Scrivi il Capitolo {num}. I capitoli precedenti sono GIÀ conclusi e già "
                  f"letti dal lettore: NON ripetere, riassumere o rievocare le loro scene e i loro dialoghi. "
                  f"Inizia con una scena NUOVA (un altro momento, spesso un altro luogo), che faccia "
                  f"avanzare la trama verso l'obiettivo di questo capitolo. NON riassumere, NON saltare scene. "
                  f"Sviluppa i dialoghi e le descrizioni, in modo che qualcosa di nuovo succeda. "
                  f"Mantieni la coerenza con la trama globale e lo stile del genere.\n"
                  f"{extra}\n{self.STYLE_GUIDE}")
        content, error = self.core.generate_chapter(
            num, user_instructions=prompt, temperature=self.temperature,
            max_tokens=self.max_tokens, system_msg=self._writer_system_msg())
        if error:
            raise RuntimeError(error)
        content = self._clean_text(content)
        content, dropped = drop_repeated(content, prev_text)
        self.dropped_repeats += dropped
        return content

    def _continue_part(self, num, structure, genre, plot_idea, previous_events, written, words, last):
        tail = written[-3500:]
        end = ("Questa è l'ULTIMA parte: porta il capitolo a una conclusione coerente con la struttura "
               "(può lasciare un gancio verso il capitolo successivo)." if last else
               "NON concludere il capitolo: ci saranno altre parti dopo; sviluppa le scene successive.")
        text = self._clean_text(self._ask(
            f"CONTINUA IL CAPITOLO {num}\nGENERE: {genre}\nTRAMA GLOBALE DEL ROMANZO: {plot_idea}\n"
            f"STRUTTURA DETTAGLIATA: {structure}\nEVENTI PRECEDENTI: {previous_events}\n\n"
            f"{self._cast_block()}"
            f"TESTO DEL CAPITOLO {num} SCRITTO FINORA (ultima parte):\n{tail}\n\n"
            f"ISTRUZIONI: scrivi il SEGUITO, partendo esattamente da dove il testo si interrompe, di circa "
            f"{words} parole. NON ripetere, riscrivere o parafrasare nulla di ciò che è già scritto: la prima "
            f"frase deve far avanzare la storia. Niente riassunti, titoli o commenti. "
            f"{end}\n\n{self.STYLE_GUIDE}", writer=True))
        text, dropped = drop_repeated(text, written)
        self.dropped_repeats += dropped
        return text

    def generate_chapter_long(self, num, structure, genre, plot_idea, previous_events, target_words,
                              should_stop=None, progress=None, prev_text=""):
        """Capitolo di circa target_words parole, scritto a parti. target_words<=0: lunghezza libera."""
        if target_words <= 0:
            return self.generate_chapter_content(num, structure, genre, plot_idea, previous_events,
                                                 prev_text=prev_text)
        if target_words <= self.PART_WORDS * 1.3:
            return self.generate_chapter_content(
                num, structure, genre, plot_idea, previous_events,
                extra=f"LUNGHEZZA: circa {target_words} parole.", prev_text=prev_text)
        first = self.PART_WORDS
        parts = [self.generate_chapter_content(
            num, structure, genre, plot_idea, previous_events,
            extra=(f"LUNGHEZZA: il capitolo completo avrà circa {target_words} parole e verrà scritto in più "
                   f"parti. Scrivi ORA SOLO LA PRIMA PARTE (circa {first} parole): apri il capitolo e "
                   f"sviluppa le prime scene, senza concludere il capitolo."), prev_text=prev_text)]
        words = count_words(parts[0])
        for _ in range(math.ceil(target_words / self.PART_WORDS) + 3):
            if words >= target_words * 0.97:
                break
            if should_stop and should_stop():
                raise ChapterAborted()
            remaining = target_words - words
            last = remaining <= self.PART_WORDS * 1.25
            if progress:
                progress(len(parts) + 1, words)
            part = self._continue_part(num, structure, genre, plot_idea, previous_events,
                                       "\n\n".join(parts), remaining if last else self.PART_WORDS, last)
            parts.append(part)
            words += count_words(part)
        full = "\n\n".join(parts)
        sample = full if len(full) <= 14000 else full[:6000] + "\n[…]\n" + full[-6000:]
        summary, _ = self.core._ask_llm(f"Riassumi in 2 frasi l'azione di questo capitolo:\n{sample}",
                                        "Sei un archivista.", temperature=0.0, max_tokens=300)
        self.core._save_to_db(num, full, summary or "")
        return full

    def chapter_summary(self, num):
        return self.core._get_last_chapter_summary(num)

    def generate_custom_ending(self, title, genre, last_chapters_context, suggestions):
        return self._clean_text(self._ask(
            f"Riscrivi il FINALE di '{title}' ({genre}).\n"
            f"CONTESTO PRECEDENTE: {last_chapters_context}\n"
            f"NUOVE INDICAZIONI UTENTE: {suggestions}\n"
            f"ISTRUZIONI: Crea una chiusura epica e soddisfacente, con scene concrete e non "
            f"riassunte.\n\n{self._cast_block()}{self.STYLE_GUIDE}", writer=True))

    # ------------------------------------------------------------ database / word
    def sync_db(self, project):
        """Riporta il progetto nel database del core, conservando i riassunti dei capitoli."""
        self.core.import_from_dict(project)
        for ch in project.get("chapters", []):
            if ch.get("summary"):
                self.core._save_to_db(ch["num"], ch["content"], ch["summary"])

    @staticmethod
    def _add_formatted_text(doc, text):
        if not text:
            return
        for block in re.split(r"\n\s*\n", text.strip()):
            block = block.strip()
            if not block:
                continue
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.space_after = Pt(10)
            p.paragraph_format.first_line_indent = Pt(18)
            for idx, line in enumerate(ln.strip() for ln in block.split("\n")):
                if idx > 0:
                    p.add_run().add_break()
                if line:
                    p.add_run(line)

    @staticmethod
    def export_to_word(filepath, title, prologue, chapters, synopsis=""):
        doc = Document()
        font = doc.styles["Normal"].font
        font.name, font.size = "Times New Roman", Pt(12)
        doc.add_heading(title, 0).alignment = WD_ALIGN_PARAGRAPH.CENTER
        if synopsis:
            doc.add_heading("Sinossi", level=1)
            NovelEngine._add_formatted_text(doc, synopsis)
        doc.add_heading("Prologo", level=1)
        NovelEngine._add_formatted_text(doc, prologue)
        for chap in chapters:
            doc.add_page_break()
            doc.add_heading(f"Capitolo {chap['num']}", level=1)
            NovelEngine._add_formatted_text(doc, chap["content"])
        doc.save(filepath)
