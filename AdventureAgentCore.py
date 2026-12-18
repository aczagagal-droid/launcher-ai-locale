import sqlite3
import os
import warnings
from openai import OpenAI

# Nasconde gli avvisi di duckduckgo_search per mantenere pulita la console
warnings.filterwarnings("ignore", category=RuntimeWarning, module='duckduckgo_search')

class AdventureAgentCore:
    """Core Engine per l'assistente alla scrittura di romanzi. Gestisce la memoria persistente tramite SQLite e l'interazione con LLM locali."""

    AVAILABLE_GENRES = [
        "Fantasy", "Avventura", "Drammatico", "Horror",
        "Mistero", "Romantico", "Comico", "Fantascienza",
        "Thriller", "Giallo", "Poliziesco", "Erotico"
    ]

    def __init__(self, project_name, base_url="http://localhost:1234/v1", model_name="local-model"):
        self.project_name = project_name
        # Ogni progetto ha il suo file DB fisico per isolamento totale dei dati
        self.db_path = f"{project_name}_memory.db"
        # Configurazione client per LM Studio / Local LLM.
        # base_url e model_name sono configurabili: LM Studio (nelle versioni
        # recenti con caricamento "just-in-time") richiede spesso l'ID esatto
        # del modello caricato, non un nome generico come "local-model".
        # Timeout alto perché la generazione di capitoli lunghi su hardware
        # locale può richiedere diversi minuti.
        self.base_url = base_url
        self.model_name = model_name
        self.client = OpenAI(base_url=base_url, api_key="lm-studio", timeout=600.0)
        self._setup_database()

    def test_connection(self):
        """Verifica che LM Studio sia raggiungibile e quale modello risulta caricato.
        Ritorna (True, [lista_modelli]) oppure (False, messaggio_errore)."""
        try:
            models = self.client.models.list()
            model_ids = [m.id for m in models.data]
            if not model_ids:
                return False, ("LM Studio risponde ma nessun modello risulta caricato.\n"
                                "Apri LM Studio, carica un modello e riprova.")
            return True, model_ids
        except Exception as e:
            return False, self._friendly_connection_error(e)

    def _friendly_connection_error(self, e):
        """Trasforma le eccezioni di rete/OpenAI in un messaggio comprensibile in italiano."""
        msg = str(e)
        lower = msg.lower()
        if "connect" in lower or "refused" in lower or "timeout" in lower or "timed out" in lower:
            return (f"Impossibile comunicare con LM Studio su {self.base_url}.\n\n"
                     "Controlla che:\n"
                     "1) LM Studio sia aperto\n"
                     "2) nella tab 'Local Server' il server sia avviato ('Start Server')\n"
                     "3) un modello sia caricato in memoria\n"
                     "4) l'indirizzo/porta siano corretti (di default http://localhost:1234/v1)\n\n"
                     f"Dettaglio tecnico: {msg}")
        if "model" in lower and ("not found" in lower or "does not exist" in lower or "404" in lower):
            return (f"LM Studio non riconosce il modello '{self.model_name}'.\n"
                     "Nelle versioni recenti di LM Studio va indicato l'ID esatto del modello caricato "
                     "(visibile nella tab 'Local Server'), non un nome generico.\n"
                     "Aggiorna il campo 'Nome Modello' nelle impostazioni con quell'ID.\n\n"
                     f"Dettaglio tecnico: {msg}")
        return f"Errore nella comunicazione con LM Studio: {msg}"

    def _setup_database(self):
        """Inizializza l'architettura del database se non ancora esistente."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # 1. Tabella Capitoli: Contenuto e riassunti per la continuità narrativa
        cursor.execute('''CREATE TABLE IF NOT EXISTS chapters
                          (id INTEGER PRIMARY KEY AUTOINCREMENT,
                           project_name TEXT,
                           chapter_num INTEGER,
                           content TEXT,
                           summary TEXT,
                           UNIQUE(project_name, chapter_num))''')

        # 2. Tabella Conoscenza: Lore, personaggi e fatti del mondo (World Building)
        cursor.execute('''CREATE TABLE IF NOT EXISTS knowledge
                          (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, summary TEXT)''')

        # 3. Tabella Impostazioni: Configurazione generale (es. Genere)
        cursor.execute('''CREATE TABLE IF NOT EXISTS settings
                          (project_name TEXT PRIMARY KEY, genre TEXT)''')

        # 4. Tabella Metadati: Titolo, Scaletta e Prologo
        cursor.execute('''CREATE TABLE IF NOT EXISTS project_data
                          (project_name TEXT PRIMARY KEY,
                           title TEXT,
                           structure TEXT,
                           prologue TEXT)''')

        conn.commit()
        conn.close()

    # ==========================================================================
    # BRIDGE DI COMPATIBILITÀ (Sincronizzazione GUI JSON <-> Database SQLite)
    # ==========================================================================

    def import_from_dict(self, data):
        """Importa i dati da un dizionario (proveniente da file JSON della GUI) e li scrive nel database SQLite per renderli disponibili al Core."""
        try:
            # Sincronizza Metadati
            self.save_project_metadata(
                data.get('title', self.project_name),
                data.get('structure', ''),
                data.get('prologue', '')
            )

            # Sincronizza Genere
            if 'genre' in data:
                self._save_genre(data['genre'])

            # Sincronizza Capitoli
            if 'chapters' in data and isinstance(data['chapters'], list):
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()
                for ch in data['chapters']:
                    # Gestiamo sia formati lista di dict che liste semplici.
                    # Accettiamo sia 'num' (usato dalla GUI) sia 'chapter' (retrocompatibilità)
                    # per evitare che i capitoli vengano scartati silenziosamente.
                    num = ch.get('num', ch.get('chapter')) if isinstance(ch, dict) else 0
                    content = ch.get('content') if isinstance(ch, dict) else ch
                    if num:
                        cursor.execute('''INSERT OR REPLACE INTO chapters
                                         (project_name, chapter_num, content, summary)
                                         VALUES (?, ?, ?, ?)''',
                                      (self.project_name, num, content, "Importato da JSON"))
                conn.commit()
                conn.close()
            return True, "Sincronizzazione completata."
        except Exception as e:
            return False, f"Errore durante l'importazione: {str(e)}"

    def export_to_dict(self):
        """Estrae tutti i dati dal database SQLite e li restituisce come dizionario. Utile per permettere alla GUI di salvare un file .json completo."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # Recupero Metadati
        cursor.execute("SELECT title, structure, prologue FROM project_data WHERE project_name = ?", (self.project_name,))
        meta = cursor.fetchone()

        # Recupero Capitoli
        cursor.execute('SELECT chapter_num, content FROM chapters WHERE project_name = ? ORDER BY chapter_num ASC', (self.project_name,))
        # Chiave 'num' per restare coerenti con il formato usato dalla GUI
        chapters = [{"num": r[0], "content": r[1]} for r in cursor.fetchall()]

        # Recupero Genere
        cursor.execute("SELECT genre FROM settings WHERE project_name = ?", (self.project_name,))
        genre_res = cursor.fetchone()

        conn.close()

        return {
            "title": meta[0] if meta else self.project_name,
            "structure": meta[1] if meta else "",
            "prologue": meta[2] if meta else "",
            "genre": genre_res[0] if genre_res else "Generico",
            "chapters": chapters
        }

    # ==========================================================================
    # GESTIONE METADATI E STRUTTURA
    # ==========================================================================

    def save_project_metadata(self, title, structure, prologue):
        """Salva i dati strutturali del romanzo nel DB."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''INSERT OR REPLACE INTO project_data
                          (project_name, title, structure, prologue)
                          VALUES (?, ?, ?, ?)''',
                       (self.project_name, title, structure, prologue))
        conn.commit()
        conn.close()

    def get_saved_structure(self):
        """Recupera la scaletta salvata."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT structure FROM project_data WHERE project_name = ?", (self.project_name,))
        result = cursor.fetchone()
        conn.close()
        return result[0] if result else None

    def get_saved_prologue(self):
        """Recupera il prologo salvato."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT prologue FROM project_data WHERE project_name = ?", (self.project_name,))
        result = cursor.fetchone()
        conn.close()
        return result[0] if result else None

    def get_last_completed_chapter(self):
        """Ritorna il numero dell'ultimo capitolo effettivamente scritto."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT MAX(chapter_num) FROM chapters WHERE project_name = ?', (self.project_name,))
        result = cursor.fetchone()
        conn.close()
        return result[0] if result and result[0] else 0

    def get_last_chapters_text(self, num=2):
        """Recupera il testo degli ultimi N capitoli per dare contesto al finale."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT content FROM chapters WHERE project_name = ? ORDER BY chapter_num DESC LIMIT ?',
                       (self.project_name, num))
        rows = cursor.fetchall()
        conn.close()
        return "\n\n".join([r[0] for r in reversed(rows)])

    def get_full_novel_text(self):
        """Estrae tutto il romanzo (prologo + capitoli) per generare la sinossi."""
        prologue = self.get_saved_prologue() or ""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT content FROM chapters WHERE project_name = ? ORDER BY chapter_num ASC',
                       (self.project_name,))
        rows = cursor.fetchall()
        conn.close()
        full_text = f"PROLOGO:\n{prologue}\n\n" + "\n\n".join([r[0] for r in rows])
        return full_text

    # ==========================================================================
    # LOGICA DI GENERAZIONE E LLM
    # ==========================================================================

    def list_projects(self):
        """Ritorna la lista di tutti i progetti disponibili basandosi sui file .db."""
        projects = []
        for file in os.listdir("."):
            if file.endswith("_memory.db"):
                projects.append(file.replace("_memory.db", ""))
        return projects

    def _ask_llm(self, prompt, system_msg="Sei un autore di romanzi professionista.", temperature=0.8, max_tokens=4096):
        """Metodo interno per comunicare con l'LLM tramite API OpenAI-compatible.
        max_tokens è esplicito: senza specificarlo molti backend locali (LM Studio incluso)
        troncano la risposta dopo poche centinaia di token, producendo capitoli troppo corti."""
        try:
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": prompt}
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = response.choices[0].message.content
            finish_reason = response.choices[0].finish_reason
            if finish_reason == "length":
                content += "\n\n*(Nota: il testo è stato troncato al limite di lunghezza impostato. Aumenta 'max_tokens' per capitoli più lunghi.)*"
            return content, None
        except Exception as e:
            return None, self._friendly_connection_error(e)

    def chat(self, msg, genre=None, temperature=0.8):
        """Chat interattiva con aggiornamento automatico della memoria del mondo."""
        if genre and genre != "Seleziona...":
            self._save_genre(genre)

        response, error = self._ask_llm(msg, temperature=temperature)
        if error: return None, error

        # Estrazione automatica di fatti per la memoria (World Building)
        save_prompt = (
            f"Analizza questo scambio:\nUtente: {msg}\nAutore: {response}\n\n"
            f"Estrai elementi della trama o personaggi nel formato 'Argomento: Dettaglio'. "
            f"Se non ci sono dati nuovi, rispondi solo con 'NULLA'."
        )
        knowledge_update, _ = self._ask_llm(save_prompt, "Sei un archivista preciso.", temperature=0.0)

        if knowledge_update and "NULLA" not in knowledge_update.upper():
            self._save_knowledge(knowledge_update)
            response += "\n\n*(Sistema: Memoria aggiornata)*"

        return response, None

    def generate_chapter(self, num, user_instructions=None, temperature=0.8, max_tokens=4096,
                          system_msg="Sei un autore di romanzi professionista."):
        """Genera un capitolo basandosi su scaletta, memoria e capitolo precedente."""
        try:
            prev_summary = self._get_last_chapter_summary(num - 1)
            knowledge = self._get_all_knowledge()
            genre = self._get_genre()
            extra = f"\nISTRUZIONI SPECIALI: {user_instructions}\n" if user_instructions else ""
            
            prompt = (
                f"Scrivi il capitolo {num} di un romanzo {genre}.\n{extra}\n"
                f"Continuità: Il capitolo precedente finiva così: {prev_summary}\n"
                f"Dati del mondo:\n{knowledge}\n\n"
                f"Inizia subito la narrazione senza commenti."
            )

            content, error = self._ask_llm(prompt, system_msg=system_msg, temperature=temperature, max_tokens=max_tokens)
            if error: return None, error

            # Generazione automatica del riassunto per il prossimo capitolo (Temp 0.0 per precisione)
            summary_prompt = f"Riassumi in 2 frasi l'azione di questo capitolo:\n{content}"
            summary, _ = self._ask_llm(summary_prompt, "Sei un archivista.", temperature=0.0, max_tokens=300)

            self._save_to_db(num, content, summary)
            return content, None
        except Exception as e:
            return None, str(e)

    # ==========================================================================
    # METODI DI SUPPORTO DATABASE (PRIVATE)
    # ==========================================================================

    def _save_knowledge(self, text):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        for line in text.strip().split('\n'):
            if ':' in line:
                parts = line.split(':', 1)
                topic, summary = parts[0].strip(), parts[1].strip()
                cursor.execute("INSERT OR REPLACE INTO knowledge (topic, summary) VALUES (?, ?)", (topic, summary))
        conn.commit()
        conn.close()

    def _save_genre(self, genre):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("INSERT OR REPLACE INTO settings (project_name, genre) VALUES (?, ?)", (self.project_name, genre))
        conn.commit()
        conn.close()

    def _get_genre(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT genre FROM settings WHERE project_name = ?", (self.project_name,))
        result = cursor.fetchone()
        conn.close()
        return result[0] if result else "Generico"

    def _save_to_db(self, num, content, summary):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('INSERT OR REPLACE INTO chapters (project_name, chapter_num, content, summary) VALUES (?, ?, ?, ?)',
                       (self.project_name, num, content, summary))
        conn.commit()
        conn.close()

    def _get_all_knowledge(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT topic, summary FROM knowledge")
        rows = cursor.fetchall()
        conn.close()
        return "\n".join([f"- {r[0]}: {r[1]}" for r in rows]) if rows else "Nessun dato."

    def _get_last_chapter_summary(self, chapter_num):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT summary FROM chapters WHERE project_name = ? AND chapter_num = ?', (self.project_name, chapter_num))
        result = cursor.fetchone()
        conn.close()
        return result[0] if result else "Inizio della storia."

    def research_and_learn(self, topic):
        """Ricerca esterna via DuckDuckGo per arricchire la conoscenza del progetto."""
        try:
            from duckduckgo_search import DDGS
            results = list(DDGS().text(topic, max_results=3))
            if not results: return False, "Nessun risultato."
            context = "\n".join([f"{r['title']}: {r['body']}" for r in results])
            prompt = f"Estrai fatti in formato 'Argomento: Dettaglio' da:\n{context}"
            summary, _ = self._ask_llm(prompt, "Sei un ricercatore.", temperature=0.0)
            if summary and "NULLA" not in summary.upper():
                self._save_knowledge(summary)
                return True, f"Appreso: {topic}"
            return True, "Nessun dato rilevante."
        except Exception as e:
            return False, str(e)






