# Security Policy

## Supported scope

Opus è progettato per uso **locale** su macchina dell’utente (`127.0.0.1`). Non è pensato per essere esposto pubblicamente su Internet.

## Reporting a vulnerability

Se trovi una vulnerabilità:

1. **Non aprire una issue pubblica** con dettagli exploit.
2. Contatta il maintainer in privato (GitHub Security Advisory o contatto del repository owner).
3. Includi: descrizione, impatto, passi di riproduzione, versione/commit, e mitigazione suggerita se disponibile.

## Best practices

- Non esporre il server Flask su `0.0.0.0` o Internet.
- Mantieni aggiornati FFmpeg e dipendenze Python.
- Non caricare file non fidati da fonti sconosciute senza consapevolezza del rischio.
- Usa la versione più recente della release.
