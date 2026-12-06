# SirJoe Downloader 2.2

Scarica **video completi** o **solo audio** da YouTube (singoli video, **playlist intere**, **canali interi**)
e da tutti i siti supportati da yt-dlp (Facebook, Instagram, TikTok, X, Vimeo, Twitch, SoundCloud...).
Per Windows (la versione Mac Intel si compila solo su richiesta).

## Novità 2.2
- **Cerca karaoke** (pulsante 🎤): cerca da solo i video karaoke su YouTube, **italiani**, **stranieri** o **tutti**,
  per canzone o cantante (o i più popolari se lasci vuoto). Scarta in automatico i video che non sono karaoke
  e le raccolte lunghe. Scegli i risultati (tutti o uno per uno) e inviali **direttamente al download**,
  come video karaoke con il testo o come base mp3. Finiscono in una cartella "Karaoke - ...".
- **Catalogazione automatica** ("Cataloga in cartelle"): una cartella per ogni link, oppure **per artista**,
  **per genere** o **per genere e poi artista**. L'artista viene dal titolo del video o dal canale,
  il genere dal catalogo musicale gratuito di iTunes. I karaoke finiscono nella cartella "Karaoke", divisi allo stesso modo.
- **Niente doppioni**: un solo elenco dei già scaricati per tutta la cartella di destinazione.
  Un video già scaricato in qualsiasi sottocartella non viene riscaricato; nell'elenco dei brani
  compare senza spunta con il segno "=", e la ricerca karaoke nasconde quelli già scaricati o già in coda.

## Novità 2.1
- **Coda fino a 10 link**: incollali anche tutti insieme, vengono analizzati e scaricati in automatico uno dopo l'altro.
- Per ogni link (playlist, canale o video) scegli i **brani da scaricare**.
- **Una cartella separata per ogni link** nella cartella di destinazione.
- **FERMA** interrompe subito, anche durante l'analisi; con SCARICA LA CODA si riprende.
- **Svuota coda**, **Togli i completati** e **Dimentica i già scaricati**.

## Come si usa
1. Incolla uno o più link (video, playlist o canale) e premi **Aggiungi alla coda**.
2. Ogni link viene analizzato da solo: clicca sulla riga per vedere i brani e togli la spunta a quelli che non vuoi.
   Clic sul ✓ della coda per escludere un intero link.
3. Scegli il formato: **Video completo**, **Solo audio** (mp3, m4a, opus, wav) o Solo video.
4. Premi **SCARICA LA CODA**. Con **FERMA** puoi interrompere.

Opzioni: cartella separata per ogni link, numerazione dei file,
"salta i video già scaricati" (utile per aggiornare un canale scaricando solo i nuovi video).

## Compilare
La versione Windows (.exe) viene creata da GitHub Actions (per il Mac: avvio manuale con l'opzione "Compila anche la versione per Mac"):
crea un tag `vX.Y.Z` e invialo (`git tag v2.0.0 && git push --tags`), oppure avvia il workflow a mano dalla scheda Actions. Ogni mese si ricompila da solo con yt-dlp aggiornato.
La Release viene pubblicata in automatico e restano solo le ultime 2.
