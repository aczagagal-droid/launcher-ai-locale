# Local AI Launcher

[Italiano](README.md) · **English**

A Windows launcher that runs large language models on your own PC with
[llama.cpp](https://github.com/ggml-org/llama.cpp), with no command line, and opens an assistant
with voice, documents, web search and Python code review. Everything runs locally.

![The launcher: analog meters for GPUs, CPU and RAM, model list and context knob](immagini/launcher.png)

*Model list and meter readings are sample data.*

**Note:** the program's interface is in Italian. The labels in brackets below are given in
Italian, as they appear on screen, with their meaning in English.

## Features
- Finds your `.gguf` models automatically (LM Studio folders included) and starts them in one click.
- Profiles for small and large models, multi-GPU split, adjustable context size.
- Guitar-amp look with live analog meters for GPU memory, CPU load and system RAM.
- Downloads models from Hugging Face, gated ones included (your token is never saved).
- Browser assistant with speech recognition (Whisper) and spoken answers (Kokoro, offline).
- Custom voices cloned from an audio sample (optional).
- Web search and file creation, both off by default and confined to a working folder.
- Python code checking and fixing. Code is **never** executed.
- Saved conversations that you can reopen and export to Markdown.
- Novel studio: writes novels chapter by chapter, reads them aloud and exports them to Word.

## Requirements
- Windows 10 or 11.
- Python 3.10 or newer.
- The Windows binaries of llama.cpp (*Releases* section of `ggml-org/llama.cpp`), the CUDA build
  if you have an NVIDIA card.
- For custom voices: an NVIDIA card and a few GB of disk space.

## Installation
Download the zip from the [Releases](../../releases) page, or clone the repository, then run:
```
python -m pip install -U -r requirements.txt
```
Unzip llama.cpp into a folder, for example `C:\llama.cpp`.

## Usage
1. Double-click `Launcher.exe` or `avvia_launcher.bat` (or run `python launcher.py`).
2. On first start, point to `llama-server.exe` with «Sfoglia…» (Browse).
3. Pick a model from the list. `.gguf` files are searched in `C:\Users\<name>\.lmstudio\models`;
   use «Aggiungi cartella…» (Add folder) or «Aggiungi file .gguf…» (Add .gguf file) for others.
   Then press **Carica modello** (Load model).
4. When «✅ Pronto» (Ready) appears, the assistant opens in your browser. To switch model, pick
   another one and press «Carica modello» again.
5. Closing the launcher stops the model and the assistant.

Settings are stored in `launcher_config.json`, created on first start.

### Launcher.exe
`Launcher.exe` is a tiny starter with an icon that opens the launcher without a console window.
It must sit in the same folder as `launcher.py`. It is not digitally signed, so Windows may show
"Windows protected your PC": click "More info", then "Run anyway". You can also rebuild it from
source with `exe\compila_exe.bat`, which uses the C# compiler that ships with Windows.

### If you have several Python versions
The dependencies must be installed in the same Python that starts the launcher. If the novel studio
does not open, or voices, Whisper or web search are missing, the launcher is usually running on a
different Python.
- **With `Launcher.exe`**: next to the exe, create a file named `launcher_python.txt` containing only
  the path to `pythonw.exe`, for example `C:\Program Files\Python310\pythonw.exe`.
- **With `avvia_launcher.bat`**: the first `python` in PATH is used. To see which one, type
  `where python` in the Command Prompt.

## Settings
- **Contesto** (context): higher uses more memory. 16384 is a good starting point.
- **Layer su GPU** (GPU layers): `auto` or 99 = everything on the GPUs.
- **Ripartizione GPU** (GPU split): with two cards, `2,1` puts 2/3 of the model on the first and
  1/3 on the second. Leave empty with a single card.
- **Whisper**: speech recognition model. `small` is a good compromise, `large-v3` is more accurate
  but heavier.

## Web and files (optional)
The assistant's right column has two boxes, off by default:
- **Permetti ricerche su internet** (allow web search): the model can search the web and read pages.
- **Permetti di creare e salvare file** (allow creating files): the model can save text files in
  the `workspace` folder.

These need models that support tool calling, such as Qwen3, Llama 3.1+ or recent Mistral models.

**Safeguards:** files stay inside `workspace`, nothing can be deleted or moved, executable files
cannot be created, an existing file is not overwritten unless you explicitly ask, and web pages
cannot point to your local network. Small models can still be swayed by text on web pages: keep
web search off when you don't need it.

## Python code
Open **💻 Codice Python**, upload your files and write for example «correggi codice/mio_agente.py»
("fix codice/mio_agente.py"). The assistant reads the file, checks it (syntax, undefined names,
unused imports), explains the changes and saves the fixed version under a new name, leaving the
original untouched. Code is never executed: test it yourself in a virtual environment.

## Conversations
Each conversation is saved to `conversazioni/` as a `.json` file. From the assistant you can reopen,
rename, delete (they go to the `conversazioni/_cestino/` bin) or export them to Markdown.
Conversations are stored unencrypted on your PC: for sensitive data use the temporary chat.

## Novel studio
In the launcher press **📖 Studio romanzi** with a model already loaded. A page opens on port 7861
for writing novels chapter by chapter.
- **New novel**: title, genre, number of chapters, plot and characters (one per line), then
  «Crea il romanzo» (Create the novel). It writes the outline, prologue and chapters one after
  another, and the text appears in the preview as it is written.
- **Autosave** after every step in `romanzi/<title>.json`. **Ferma** (Stop) halts at the end of the
  current chapter and **Continua** (Continue) resumes from there, even after a restart.
- **Words per chapter**: 5000 by default (0 = free length). Chapters are written in parts of about
  1200 words. A context of 16384 or more is recommended.
- **Memory**: to write chapter N the model receives summaries of the previous chapters and the end
  of the last one, so the context does not fill up. The novel's memory is a SQLite database in
  `romanzi/`.
- **Listen**: reads the chosen section aloud with the assistant's voices, in 2-3 minute parts that
  are prepared while you listen.
- **Finishing**: synopsis, rewriting the ending and export to Word (.docx).
- **Disable reasoning** (on by default): with "thinking" models it stops the answer from being used
  up by reasoning. If chapters come out truncated, raise the maximum response length and the context.

The instructions given to the model are in Italian, so novels are written in Italian.

## Voices
- **Standard voice**: Kokoro, an offline neural voice with two Italian voices (Sara and Nicola).
  On first use it downloads about 350 MB into the `voci` folder; meanwhile the Windows voice is used.
- **Custom voices**: run `installa_voci.bat` once; it creates the `venv_voce` environment with
  PyTorch and Qwen3-TTS. Then press **Avvia motore voci** (Start voice engine) in the launcher. In
  the assistant open **🎤 Voce personalizzata** (Custom voice), upload 10–30 seconds of clean
  speech, transcribe it, correct the text and save.

**Only use your own voice or the voice of people who have given their consent.**

The model and the voice must fit in video memory together: with two cards, put the model on one
and the voice on the other (fields «GPU del modello» and «GPU della voce», numbered as in
`nvidia-smi`).

## Extra tools
The launcher also opens two helper pages for writing video prompts for ComfyUI and MiniMax
(`comfyui_ollama.html`, `minimax-h3-director-compiler1.html`).

## License
MIT, see [LICENSE](LICENSE).
