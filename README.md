# SirJoe Downloader 2.0

Scarica **video completi** o **solo audio** da YouTube (singoli video, **playlist intere**, **canali interi**)
e da tutti i siti supportati da yt-dlp (Facebook, Instagram, TikTok, X, Vimeo, Twitch, SoundCloud...).
Per Windows e Mac (Intel).

## Come si usa
1. Incolla il link (video, playlist o canale, es. `https://www.youtube.com/@nomecanale`).
2. Scegli **Solo questo video** oppure **Tutta la playlist / tutto il canale**.
   Per i canali YouTube scegli la sezione: Video, Shorts, Dirette o Tutto il canale.
3. Scegli il formato: **Video completo**, **Solo audio** (mp3, m4a, opus, wav) o Solo video.
4. *(Facoltativo)* Premi **Analizza link**: compare l'elenco dei video, togli la spunta a quelli che non vuoi.
5. Premi **SCARICA**. Con **FERMA** puoi interrompere.

Opzioni: sottocartella col nome della playlist/canale, numerazione dei file,
"salta i video già scaricati" (utile per aggiornare un canale scaricando solo i nuovi video).

## Compilare
Le versioni Windows (.exe) e Mac (.app) vengono create da GitHub Actions:
crea un tag `vX.Y.Z` e invialo (`git tag v2.0.0 && git push --tags`), oppure avvia il workflow a mano dalla scheda Actions. Ogni mese si ricompila da solo con yt-dlp aggiornato.
La Release viene pubblicata in automatico e restano solo le ultime 2.
