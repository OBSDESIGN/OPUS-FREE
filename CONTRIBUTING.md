# Contributing to Opus

Grazie per il contributo! Questo progetto punta a restare semplice, locale e accessibile.

## Setup sviluppo (Windows)

1. Clona il repo e entra nella cartella.
2. Crea ambiente virtuale:
   ```bat
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
   ```
3. Installa **FFmpeg** e assicurati che sia nel `PATH`.
4. Avvia l’app:
   ```bat
   .venv\Scripts\python.exe server.py
   ```

## Test

Esegui i test smoke E2E:

```bat
.venv\Scripts\python.exe -m pytest -q
```

## Linee guida

- Mantieni l’app **locale-first** (nessuna dipendenza cloud obbligatoria).
- Non committare dati personali/generati: `lavoro/`, `preferiti/`, `.cache/`, `storico.json`.
- Aggiungi test per bugfix e cambiamenti API.
- Valida input esterni (payload API, parametri path, file).
- Preferisci modifiche piccole e chiare.

## Pull Request

- Descrivi problema, soluzione e come hai testato.
- Aggiorna README/docs se cambia il comportamento.
- Assicurati che CI e test passino.
