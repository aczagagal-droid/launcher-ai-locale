# Launcher AI locale

**Italiano** · [English](README.en.md)

Un launcher per Windows che avvia modelli linguistici sul tuo PC con
[llama.cpp](https://github.com/ggml-org/llama.cpp), senza usare la riga di comando, e apre un
assistente con voce, documenti, ricerca web e controllo del codice Python. Tutto gira in locale.

![Il launcher: strumenti analogici per schede video, CPU e RAM, elenco dei modelli e manopola del contesto](immagini/launcher.png)

*Elenco dei modelli e valori degli strumenti sono di esempio.*

> **English:** a Windows GUI launcher for local LLMs (llama.cpp `llama-server`). It finds your
> `.gguf` models, handles GPU/RAM profiles, downloads models from Hugging Face and opens a local
> assistant with speech recognition (Whisper), offline neural voices (Kokoro), optional voice
> cloning (Qwen3-TTS), sandboxed web search and file tools. The interface is in Italian.
> Full English instructions: [README.en.md](README.en.md).

## Cosa fa
- Trova da solo i modelli `.gguf` (anche quelli di LM Studio) e li avvia con un clic.
- Profili per modelli piccoli e grandi, ripartizione tra più GPU, contesto regolabile.
- Grafica da amplificatore: strumenti analogici per la memoria delle schede video, il carico della CPU e la
  RAM, aggiornati in tempo reale.
- Scarica i modelli da Hugging Face, anche quelli ad accesso riservato (il token non viene salvato).
- Assistente nel browser con riconoscimento vocale (Whisper) e risposta a voce (Kokoro, offline).
- Voci personalizzate clonate da un campione audio (facoltativo).
- Ricerca su internet e creazione di file, entrambe spente all'inizio e chiuse dentro una cartella
  di lavoro.
- Controllo e correzione di codice Python. Il codice non viene **mai** eseguito.
- Conversazioni salvate, riapribili ed esportabili in Markdown.
- Studio romanzi: scrive romanzi capitolo per capitolo, li legge ad alta voce e li esporta in Word.

## Requisiti
- Windows 10 o 11.
- Python 3.10 o superiore.
- I binari Windows di llama.cpp (sezione *Releases* di `ggml-org/llama.cpp`), versione CUDA se
  hai una scheda NVIDIA.
- Per le voci personalizzate: una scheda NVIDIA e alcuni GB di spazio.

## Installazione
```
python -m pip install -U -r requirements.txt
```
Poi decomprimi llama.cpp in una cartella, ad esempio `C:\llama.cpp`.

## Uso
1. Doppio clic su `avvia_launcher.bat` (oppure `python launcher.py`).
2. Alla prima apertura indica il percorso di `llama-server.exe` con «Sfoglia…».
3. Scegli il modello dall'elenco. Vengono cercati i `.gguf` in `C:\Users\<nome>\.lmstudio\models`,
   e con «Aggiungi cartella…» o «Aggiungi file .gguf…» ne aggiungi altri. Poi premi
   **Carica modello**.
4. Quando compare «✅ Pronto» si apre l'assistente nel browser. Per cambiare modello scegline un
   altro e premi di nuovo «Carica modello».
5. Chiudendo il launcher si fermano modello e assistente.

Le impostazioni vengono ricordate in `launcher_config.json`, creato al primo avvio.

### Avvio senza console (facoltativo)
`exe\compila_exe.bat` crea `Launcher.exe`, un piccolo avviatore con icona che apre il launcher
senza la finestra nera. Usa il compilatore C# già presente in Windows.

### Se hai più versioni di Python
Le dipendenze vanno installate nello stesso Python che avvia il launcher. Se lo Studio romanzi non si
apre, o mancano le voci, Whisper o la ricerca web, di solito il launcher sta usando un altro Python.
- **Con `Launcher.exe`**: crea accanto all'exe un file `launcher_python.txt` con dentro solo il
  percorso di `pythonw.exe`, per esempio `C:\Program Files\Python310\pythonw.exe`.
- **Con `avvia_launcher.bat`**: viene usato il primo `python` del PATH. Per vedere quale, scrivi
  `where python` nel Prompt dei comandi.

## Impostazioni
- **Contesto**: più è alto, più memoria usa. 16384 è un buon punto di partenza.
- **Layer su GPU**: `auto` o 99 = tutto sulle GPU.
- **Ripartizione GPU**: con due schede, `2,1` dà 2/3 del modello alla prima e 1/3 alla seconda.
  Con una sola scheda lascia il campo vuoto.
- **Whisper**: modello per il riconoscimento vocale. `small` è un buon compromesso, `large-v3` è
  più preciso ma più pesante.

## Internet e file (facoltativi)
Nella colonna a destra dell'assistente ci sono due caselle, spente all'inizio:
- **Permetti ricerche su internet**: il modello può cercare sul web e leggere le pagine.
- **Permetti di creare e salvare file**: il modello può salvare file di testo nella cartella
  `workspace`.

Servono modelli che supportano le chiamate di strumenti (tool calling), per esempio Qwen3,
Llama 3.1+ o Mistral recenti.

**Protezioni:** i file restano dentro `workspace`, non si può cancellare né spostare nulla, non si
possono creare file eseguibili, un file esistente non viene sostituito senza richiesta esplicita e
le pagine web non possono puntare alla rete locale. I modelli piccoli possono comunque farsi
influenzare dal testo delle pagine: tieni spenta la ricerca web quando non ti serve.

## Codice Python
Apri **💻 Codice Python**, carica i tuoi file e scrivi per esempio «correggi codice/mio_agente.py».
L'assistente legge il file, lo controlla (sintassi, nomi non definiti, import inutilizzati), spiega
le modifiche e salva la versione corretta con un nome nuovo, senza toccare l'originale.
Il codice non viene mai eseguito: provalo tu in un ambiente virtuale.

## Conversazioni
Ogni conversazione viene salvata in `conversazioni/` come file `.json`. Dall'assistente puoi
riaprirle, rinominarle, eliminarle (vanno nel cestino `conversazioni/_cestino/`) o esportarle in
Markdown. Le conversazioni sono in chiaro sul PC: per dati riservati usa la chat temporanea.

## Studio romanzi
Nel launcher premi **📖 Studio romanzi**, con il modello già caricato. Si apre una pagina sulla
porta 7861 per scrivere romanzi capitolo per capitolo.
- **Nuovo romanzo**: titolo, genere, numero di capitoli, trama e personaggi (uno per riga), poi
  «Crea il romanzo». Scrive struttura, prologo e capitoli uno dopo l'altro, e il testo compare
  nell'anteprima mentre viene scritto.
- **Salvataggio automatico** dopo ogni passo in `romanzi/<titolo>.json`. **Ferma** interrompe alla
  fine del capitolo in corso e **Continua** riprende da lì, anche dopo aver chiuso tutto.
- **Parole per capitolo**: 5000 di default (0 = lunghezza libera). Il capitolo viene scritto a parti
  da circa 1200 parole. Conviene un contesto di 16384 o più nel launcher.
- **Memoria**: per scrivere il capitolo N al modello arrivano i riassunti dei capitoli precedenti e
  la fine dell'ultimo, così il contesto non si riempie. La memoria del romanzo sta in un database
  SQLite in `romanzi/`.
- **Ascolta**: legge ad alta voce la sezione scelta con le voci dell'assistente, a parti di 2-3
  minuti che si preparano mentre ascolti.
- **Rifiniture**: sinossi, riscrittura del finale ed esportazione in Word (.docx).
- **Disattiva il ragionamento** (acceso di default): con i modelli «thinking» evita che la risposta
  si esaurisca nel ragionamento. Se i capitoli escono troncati, alza «Lunghezza massima per
  risposta» e il contesto.

## Voci
- **Voce standard**: Kokoro, voce neurale offline con due voci italiane (Sara e Nicola). La prima
  volta scarica circa 350 MB nella cartella `voci`. Nel frattempo usa la voce di Windows.
- **Voci personalizzate**: esegui una volta `installa_voci.bat`, che crea l'ambiente `venv_voce`
  con PyTorch e Qwen3-TTS. Poi nel launcher premi **Avvia motore voci**. Nell'assistente apri
  **🎤 Voce personalizzata**, carica 10–30 secondi di parlato pulito, trascrivi, correggi il testo
  e salva.

**Usa solo la tua voce o quella di persone che ti hanno dato il consenso.**

Il modello e la voce devono entrare insieme nella memoria video: con due schede conviene mettere
il modello su una e la voce sull'altra (campi «GPU del modello» e «GPU della voce», numerati come
in `nvidia-smi`).

## Strumenti extra
Il launcher apre anche due pagine di aiuto per scrivere prompt video per ComfyUI e MiniMax
(`comfyui_ollama.html`, `minimax-h3-director-compiler1.html`).

## Licenza
MIT, vedi [LICENSE](LICENSE).
