@echo off
cd /d "%~dp0"
echo.
echo Creo l'ambiente per le voci personalizzate (venv_voce).
echo Scarica PyTorch con CUDA e Qwen3-TTS: servono alcuni GB e qualche minuto.
echo.
python -m venv venv_voce || goto errore
venv_voce\Scripts\python.exe -m pip install -U pip || goto errore
venv_voce\Scripts\python.exe -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128 || goto errore
venv_voce\Scripts\python.exe -m pip install qwen-tts soundfile || goto errore
echo.
echo Fatto. Ora avvia il launcher e premi "Avvia motore voci".
echo (La prima volta il motore scarica anche il modello vocale.)
pause
exit /b 0

:errore
echo.
echo ERRORE: copia il messaggio qui sopra e mandamelo.
pause
exit /b 1
