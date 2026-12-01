# ScopaQuote

Confronta le quote **bet365** con quelle **Sisal** su tiri, tiri in porta e falli dei giocatori, e mette in cima i casi in cui bet365 paga di più.
Competizioni: Serie A, Coppa Italia, Champions League, Europa League, Premier League, LaLiga.
Sito: https://frafazi08-arch.github.io/ScopaQuote/

## Come funziona
- **Sisal** (OddsPapi, piano gratuito): letto a ogni aggiornamento, alle 7, 10, 13, 16, 19 e 22. Una sola richiesta per le 5 competizioni principali; la Coppa Italia si aggiunge solo nei giorni in cui gioca. Il programma tiene una riserva e si ferma da solo a 240 richieste al mese.
- **bet365** (Apify, $5 gratuiti al mese): letto quando mancano meno di 24 ore alla partita, e di nuovo nelle ultime 3 ore se il credito del mese lo permette. Si ferma da solo a $4,50. La Coppa Italia non è nell'elenco di Apify: il programma la trova cercando i nomi delle squadre.
- Segreti su GitHub (Settings → Secrets and variables → Actions): `ODDSPAPI_KEY` e `APIFY_TOKEN`.

## Schede
- **bet365 sopra Sisal**: le scommesse in cui bet365 paga più di Sisal, filtrabili per competizione, partita, mercato e soglia minima.
- **Controlla a mano**: scrivi una quota vista su un'app e il sito ti dice di quanto è sopra o sotto Sisal.
- **Partite**: le partite dei prossimi 3 giorni e quando è stato letto bet365.

Prima di giocare controlla sempre sull'app che il mercato sia identico.

---
18+ · Il gioco può causare dipendenza. I bookmaker possono limitare i conti di chi vince con costanza.
