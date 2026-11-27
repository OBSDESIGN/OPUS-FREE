# Clipper Locale

Applicazione desktop locale per generare clip verticali/orizzontali da video lunghi, con interfaccia web servita in locale.

> Designed by Omar Ben Sabyh

## Funzionalità

- **Upload video** e creazione clip automatiche
- **Formati output**: 9:16, 1:1, 4:5, 16:9
- **Coda lavori** con stato e percentuale
- **Progetti**: cronologia lavori, anteprima, apertura/eliminazione
- **Preferiti**: salvataggio clip preferite
- **Hook**: anteprima/segmento hook esportabile (anche da Preferiti)
- **Export**: download clip e ZIP
- Elaborazione **100% locale** (backend Flask + FFmpeg)

## Requisiti

- Windows (testato con `avvia.bat`)
- Python 3.11+ consigliato
- **FFmpeg** disponibile nel `PATH`
- Dipendenze Python: vedi `requirements.txt`

## Avvio rapido (Windows)

1. Clona o scarica il repository.
2. Doppio clic su `avvia.bat`.
   - Al primo avvio crea `.venv` e installa le dipendenze.
3. L’app si apre su `http://127.0.0.1:8765`.

### Avvio manuale

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe server.py
```

## Struttura progetto

```text
.
├─ assets/           # logo, icone e risorse statiche
├─ core.py           # logica clipping/rendering/export
├─ server.py         # backend Flask + API + coda lavori
├─ index.html        # frontend UI (vanilla HTML/CSS/JS)
├─ avvia.bat         # launcher Windows
├─ requirements.txt  # dipendenze Python
└─ LEGGIMI.txt
```

## Dati locali (non versionati)

Queste cartelle/file vengono generati in locale e sono esclusi da git:

- `lavoro/` — input/output e file temporanei dei job
- `preferiti/` — clip salvate nei preferiti
- `storico.json` — cronologia progetti
- `.cache/` — cache modelli (es. Whisper)

## Note

- L’app è pensata per uso **locale** (`127.0.0.1`), non per esposizione pubblica su Internet.
- Per performance migliori nel rendering, il progetto usa encoder hardware se disponibili (fallback a `libx264`).

## Licenza

Aggiungi un file `LICENSE` con la licenza che preferisci (es. MIT) prima della pubblicazione pubblica.
