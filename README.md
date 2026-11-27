<p align="center"><img src="assets/logo.png" alt="Opus logo" width="180"></p>

# Opus

**Opus** è un’app gratuita e locale per creare clip dai video lunghi e pubblicarle sui social, senza abbonamenti.

> Realizzata da **OBS** · OBS design

## Perché Opus

L’obiettivo è semplice: dare a tutti — soprattutto a chi non può permettersi servizi a pagamento come Opus.ai — uno strumento per fare clipping in modo accessibile, locale e pubblico.

## Funzionalità

- **Upload video** e generazione clip automatica
- **Formati output**: 9:16, 1:1, 4:5, 16:9
- **Coda lavori** con stato e percentuale
- **Progetti**: cronologia, anteprima, apertura/eliminazione
- **Preferiti**: salva le clip migliori
- **Hook**: selezione segmento hook ed esportazione (anche da Preferiti)
- **Export**: download clip e ZIP
- **100% locale**: backend Flask + FFmpeg, dati sul tuo PC

## Requisiti

- Windows (testato con `avvia.bat`)
- Python 3.11+ consigliato
- **FFmpeg** nel `PATH`
- Dipendenze Python in `requirements.txt`

## Avvio rapido (Windows)

1. Clona o scarica il repository.
2. Esegui `avvia.bat`.
   - Al primo avvio crea `.venv` e installa le dipendenze.
3. Apri `http://127.0.0.1:8765`.

### Avvio manuale

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe server.py
```

## Screenshot

<!-- Aggiungi qui screenshot/GIF dell'app -->
| Home / Progetti | Risultati | Hook |
|---|---|---|
| _screenshot_ | _screenshot_ | _screenshot_ |

## Struttura progetto

```text
.
├─ assets/           # logo, icone e risorse statiche
├─ core.py           # logica clipping/rendering/export
├─ server.py         # backend Flask + API + coda lavori
├─ index.html        # frontend UI (vanilla HTML/CSS/JS)
├─ avvia.bat         # launcher Windows
├─ requirements.txt  # dipendenze Python
└─ LICENSE
```

## Dati locali (non versionati)

Generati in locale ed esclusi da git:

- `lavoro/` — input/output e file temporanei dei job
- `preferiti/` — clip salvate
- `storico.json` — cronologia progetti
- `.cache/` — cache modelli (es. Whisper)

## Note

- App pensata per uso **locale** (`127.0.0.1`): non esporla pubblicamente su Internet.
- La prima esecuzione può scaricare modelli necessari (es. Whisper) se non presenti in cache.

## Sviluppo

- Test smoke E2E: pytest -q
- Guida contributi: [CONTRIBUTING.md](./CONTRIBUTING.md)
- Sicurezza: [SECURITY.md](./SECURITY.md)

## Licenza

Distribuita con licenza [MIT](./LICENSE).  
Realizzata da **OBS**.
