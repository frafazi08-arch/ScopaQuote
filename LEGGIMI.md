# ScopaQuote

Confronta le quote **bet365** con quelle **Sisal** su tiri, tiri in porta e falli dei giocatori, e mette in cima i casi in cui bet365 paga di più.
Competizioni: Serie A, Coppa Italia, Champions League, Europa League, Premier League, LaLiga.
Sito: https://frafazi08-arch.github.io/ScopaQuote/

## Password del sito
Il segreto `SITE_PASSWORD` (Settings → Secrets and variables → Actions) protegge il sito: senza password i dati sono cifrati e illeggibili, anche per chi ha il link. Per cambiarla modifica il segreto: vale dal controllo successivo (entro 30 minuti). Lo storico e gli avvisi non si perdono.

## Avvisi su Telegram
- 🔥 **Nuove occasioni**: quando bet365 paga almeno **2,5 volte** Sisal (con Sisal fino a 8). Soglie in `config.json`: `avviso_rapporto_min`, `avviso_sisal_max`.
- 📉 **Correzioni**: quando bet365 abbassa una quota che ti era stata segnalata (−30% o allineata a Sisal).
- Segreti GitHub: `TELEGRAM_TOKEN` (il token del bot da @BotFather) e, facoltativo, `TELEGRAM_CHAT_ID`. Basta scrivere /start al bot: il programma trova la chat da solo.

## Come funziona
- Il programma gira **ogni 30 minuti** su GitHub.
- **Sisal** (OddsPapi, piano gratuito): riletto circa ogni 1-2 ore di giorno, distribuendo le richieste sul mese (max 230). Una richiesta copre 5 competizioni; la Coppa Italia si aggiunge nei giorni in cui gioca.
- **bet365** (Apify, $5 gratuiti per ciclo di 30 giorni): ogni partita viene letta appena Sisal pubblica tiri e falli, poi riletta ogni 1,5-3 ore se ha occasioni (per beccare le correzioni), più di rado se no. La spesa segue il credito reale di Apify e si ferma prima dei $5. La Coppa Italia non è nell'elenco di Apify: il programma la trova cercando i nomi delle squadre.
- Segreti su GitHub (Settings → Secrets and variables → Actions): `ODDSPAPI_KEY` e `APIFY_TOKEN`.

## Schede
- **bet365 sopra Sisal**: le scommesse in cui bet365 paga più di Sisal, filtrabili per competizione, partita, mercato e soglia minima.
- **Controlla a mano**: scrivi una quota vista su un'app e il sito ti dice di quanto è sopra o sotto Sisal.
- **Partite**: le partite dei prossimi 3 giorni e quando è stato letto bet365.

Prima di giocare controlla sempre sull'app che il mercato sia identico.

---
18+ · Il gioco può causare dipendenza. I bookmaker possono limitare i conti di chi vince con costanza.
