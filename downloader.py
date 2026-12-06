# -*- coding: utf-8 -*-
"""
SirJoe Downloader 2.2
Scarica video o solo audio da YouTube (video singoli, playlist intere,
canali interi) e da tutti i siti supportati da yt-dlp
(Facebook, Instagram, TikTok, X, Vimeo, Dailymotion, Twitch, SoundCloud...).

Novita' 2.2:
- catalogazione automatica in cartelle per artista e/o genere
  (artista dal titolo o dal canale, genere dal catalogo musicale iTunes)
- ricerca automatica di video karaoke (italiani, stranieri o tutti), da
  selezionare tutti o uno per uno e inviare direttamente al download

Novita' 2.1:
- coda fino a 10 link, scaricati in automatico uno dopo l'altro
- per ogni link si scelgono i brani/video da scaricare
- una cartella separata per ogni link
- pulsante FERMA che interrompe subito (anche durante l'analisi)
- pulsanti per svuotare la coda e dimenticare i video gia' scaricati
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import yt_dlp
from yt_dlp.utils import DownloadCancelled

APP = 'SirJoe Downloader'
VERSION = '2.2'
IS_WIN = sys.platform.startswith('win')
IS_MAC = sys.platform == 'darwin'
SETTINGS_FILE = os.path.join(os.path.expanduser('~'), '.sirjoe_downloader.json')
ARCHIVE_NAME = 'sirjoe_gia_scaricati.txt'
MAX_CODA = 10

QUALITA_VIDEO = ['Migliore', '2160p (4K)', '1440p', '1080p', '720p', '480p', '360p']
FORMATI_AUDIO = ['mp3', 'm4a', 'opus', 'wav', 'originale']
QUALITA_AUDIO = ['128 kbps', '192 kbps', '256 kbps', '320 kbps']

SEZIONI_CANALE = {
    'Video': 'videos',
    'Shorts': 'shorts',
    'Dirette (live)': 'streams',
    'Tutto il canale (video + shorts + dirette)': '',
}
YT_CANALE_RE = re.compile(
    r'^(https?://(?:www\.|m\.)?youtube\.com/'
    r'(?:@[^/?#]+|channel/[^/?#]+|c/[^/?#]+|user/[^/?#]+))'
    r'(?:/([^/?#]*))?', re.I)
URL_RE = re.compile(r'https?://[^\s<>"\']+', re.I)

# Ricerca karaoke
KARAOKE_TIPI = {'italiani': 'Italiano', 'stranieri': 'Straniero'}
KARAOKE_PAROLE = re.compile(
    r'karaoke|\bbase\b|basi musicali|base musicale|instrumental|strumentale|'
    r'sing ?-?along|backing track|minus one', re.I)
KARAOKE_MAX_SEC = 15 * 60          # oltre: di solito sono raccolte


def query_karaoke(testo, tipo):
    """Le ricerche YouTube da fare per un tipo di karaoke."""
    t = (testo or '').strip()
    if tipo == 'italiani':
        if t:
            return [f'{t} karaoke italiano', f'{t} base karaoke con testo']
        return ['karaoke canzoni italiane', 'basi karaoke italiane con testo']
    if t:
        return [f'{t} karaoke version', f'{t} karaoke with lyrics']
    return ['karaoke songs english', 'best karaoke songs with lyrics']


STATI = {
    'nuovo': 'In attesa di analisi',
    'analisi': 'Analisi in corso...',
    'pronto': 'Pronto',
    'scarica': 'Download in corso...',
    'fatto': 'Completato',
    'interrotto': 'Interrotto',
    'errore': 'Errore',
    'vuoto': 'Nessun brano',
}


# ----------------------------------------------------------------------------
# Funzioni di supporto
# ----------------------------------------------------------------------------
def base_dir():
    return getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))


def trova_programma(nome):
    exe = nome + ('.exe' if IS_WIN else '')
    cartelle = [base_dir(), os.path.join(base_dir(), 'bin')]
    if IS_MAC:  # le app avviate dal Finder non vedono il PATH del Terminale
        cartelle += ['/usr/local/bin', '/opt/homebrew/bin']
    for d in cartelle:
        p = os.path.join(d, exe)
        if os.path.isfile(p):
            return p
    return shutil.which(nome)


FFMPEG = trova_programma('ffmpeg')
DENO = trova_programma('deno')


def opzioni_base():
    o = {'remote_components': ['ejs:github']}
    if DENO:
        o['js_runtimes'] = {'deno': {'path': DENO}, 'node': {}}
    else:
        o['js_runtimes'] = {'deno': {}, 'node': {}}
    if FFMPEG:
        o['ffmpeg_location'] = os.path.dirname(FFMPEG)
    return o


def estrai_link(testo):
    """Trova tutti i link in un testo (anche piu' righe), senza doppioni."""
    testo = (testo or '').strip()
    trovati = [m.group(0).rstrip(').,;') for m in URL_RE.finditer(testo)]
    if not trovati and testo and ' ' not in testo and '.' in testo:
        trovati = ['https://' + testo]          # es. youtu.be/xxxx senza https
    return list(dict.fromkeys(trovati))


def url_canale(url, sezione):
    m = YT_CANALE_RE.match(url.strip())
    if not m:
        return None
    tab = SEZIONI_CANALE.get(sezione, 'videos')
    return m.group(1) + ('/' + tab if tab else '')


def nome_cartella(testo):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '-', testo or 'Download')
    s = re.sub(r'\s+', ' ', s).strip(' .-')
    return (s or 'Download')[:100].replace('%', '%%')


# Catalogazione in cartelle
CATALOGHI = {
    'Una cartella per ogni link': 'link',
    'Per artista': 'artista',
    'Per genere': 'genere',
    'Per genere e poi artista': 'genere_artista',
}
ARTISTA_IGNOTO = 'Artista sconosciuto'
GENERE_IGNOTO = 'Altro'
_RUMORE_PAR = re.compile(
    r'\s*[\(\[\{][^\)\]\}]*?(official|ufficiale|video|audio|lyric|testo|karaoke|\bbase\b|'
    r'\bhd\b|\b4k\b|live|remaster|version|versione|instrumental|strumentale|clip|'
    r'visuali[sz]er|explicit|with lyrics|con testo|sing ?along)[^\)\]\}]*[\)\]\}]', re.I)
_RUMORE_PAROLE = re.compile(
    r'\b(karaoke( version)?|base musicale|base karaoke|official (music )?video|video ufficiale|'
    r'lyrics?|con testo|testo)\b', re.I)
_SEPARATORI = (' - ', ' – ', ' — ', ' | ', ' ~ ', ': ')
_cache_itunes = {}


def pulisci_titolo(t):
    t = _RUMORE_PAR.sub('', t or '')
    t = _RUMORE_PAROLE.sub('', t)
    t = re.sub(r'\s+', ' ', t)
    return t.strip(' -–—|~:')


def artista_e_brano(titolo, canale=''):
    """Ricava (artista, brano) dal titolo del video, altrimenti dal canale."""
    t = pulisci_titolo(titolo)
    for sep in _SEPARATORI:
        if sep in t:
            a, b = t.split(sep, 1)
            a, b = a.strip(' -'), pulisci_titolo(b)
            if a and b and len(a) <= 60:
                return a, b
    can = re.sub(r'(\s*-\s*Topic|VEVO|\s+Official|\s+Ufficiale)$', '', canale or '', flags=re.I).strip()
    if re.search(r'karaoke|basi|base musicale|sing king|lyrics', can, re.I):
        can = ''                                # canali karaoke: non sono l'artista
    return (can or None), t


def cerca_itunes(artista, brano, timeout=8):
    """Chiede al catalogo musicale iTunes (gratuito) artista e genere di un brano.
    Restituisce (artista, genere) oppure (None, None)."""
    termine = f'{artista or ""} {brano or ""}'.strip()
    if not termine:
        return None, None
    if termine.lower() in _cache_itunes:
        return _cache_itunes[termine.lower()]
    risultato = (None, None)
    try:
        url = 'https://itunes.apple.com/search?' + urllib.parse.urlencode(
            {'term': termine[:120], 'entity': 'song', 'limit': 8, 'country': 'IT'})
        contesto = None
        try:
            import certifi, ssl
            contesto = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
        req = urllib.request.Request(url, headers={'User-Agent': f'{APP}/{VERSION}'})
        with urllib.request.urlopen(req, timeout=timeout, context=contesto) as r:
            dati = json.loads(r.read().decode('utf-8', 'ignore'))
        brani = dati.get('results') or []
        norm = lambda x: re.sub(r'[^0-9a-z]', '', (x or '').lower())
        scelto = None
        if artista:
            a = norm(artista)
            scelto = next((x for x in brani if a and (a in norm(x.get('artistName'))
                                                      or norm(x.get('artistName')) in a)), None)
        if scelto is None and brani and not artista:
            scelto = brani[0]
        if scelto:
            risultato = (scelto.get('artistName'), scelto.get('primaryGenreName'))
        elif brani and brano:
            # artista non trovato ma la canzone si': teniamo solo il genere
            b = norm(brano)
            stesso = next((x for x in brani if b and b in norm(x.get('trackName'))), None)
            if stesso:
                risultato = (None, stesso.get('primaryGenreName'))
    except Exception:
        pass
    _cache_itunes[termine.lower()] = risultato
    return risultato


def cartelle_catalogo(modo, titolo, canale='', artista_yt=None, genere_yt=None):
    """Sottocartelle (lista) in cui catalogare un brano."""
    artista, brano = artista_e_brano(titolo, canale)
    artista = artista_yt or artista
    art_it, gen_it = cerca_itunes(artista, brano)
    artista = art_it or artista or ARTISTA_IGNOTO
    genere = gen_it or genere_yt or GENERE_IGNOTO
    if modo == 'artista':
        return [artista]
    if modo == 'genere':
        return [genere]
    return [genere, artista]


def chiave_video(e):
    """Chiave con cui yt-dlp ricorda un video gia' scaricato (es. 'youtube abc123')."""
    vid = e.get('id')
    ie = e.get('ie_key') or e.get('extractor_key')
    if not ie and vid and 'youtu' in (e.get('url') or e.get('webpage_url') or ''):
        ie = 'Youtube'
    return f'{ie.lower()} {vid}' if vid and ie else None


def archivi_in(base):
    """Tutti gli elenchi dei gia' scaricati nella cartella e nelle sue sottocartelle."""
    trovati = []
    try:
        for nome in [''] + sorted(os.listdir(base)):
            p = os.path.join(base, nome, ARCHIVE_NAME)
            if os.path.isfile(p):
                trovati.append(p)
    except OSError:
        pass
    return trovati


def gia_scaricati(base):
    """Insieme delle chiavi dei video gia' scaricati in tutta la cartella di destinazione."""
    chiavi = set()
    for a in archivi_in(base):
        try:
            with open(a, encoding='utf-8', errors='ignore') as fh:
                chiavi.update(r.strip() for r in fh if r.strip())
        except OSError:
            pass
    return chiavi


def unisci_archivi(base):
    """Riunisce in un solo elenco (nella cartella principale) quelli delle sottocartelle,
    cosi' un video gia' scaricato in qualsiasi cartella non viene riscaricato."""
    chiavi = gia_scaricati(base)
    if not chiavi:
        return
    principale = os.path.join(base, ARCHIVE_NAME)
    try:
        with open(principale, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(sorted(chiavi)) + '\n')
    except OSError:
        pass


def durata(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ''
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def formato_scelto(modo, qualita, formato_audio, kbps):
    h = re.match(r'(\d+)', qualita or '')
    hf = f'[height<={h.group(1)}]' if h else ''
    o = {}
    if modo == 'full':
        o['format'] = (f'bestvideo{hf}[ext=mp4]+bestaudio[ext=m4a]/'
                       f'bestvideo{hf}+bestaudio/best{hf}/best')
        o['merge_output_format'] = 'mp4'
    elif modo == 'video':
        o['format'] = f'bestvideo{hf}[ext=mp4]/bestvideo{hf}/best{hf}/best'
    else:
        o['format'] = 'bestaudio/best'
        if formato_audio != 'originale':
            o['postprocessors'] = [
                {'key': 'FFmpegExtractAudio',
                 'preferredcodec': formato_audio,
                 'preferredquality': re.sub(r'\D', '', kbps) or '192'},
                {'key': 'FFmpegMetadata'},
            ]
    return o


class QLogger:
    """Manda i messaggi di yt-dlp al registro; se e' stato premuto FERMA
    interrompe subito il lavoro (anche durante l'analisi di playlist lunghe)."""

    def __init__(self, q, stop=None):
        self.q = q
        self.stop = stop

    def _controlla(self):
        if self.stop is not None and self.stop.is_set():
            raise DownloadCancelled('Interrotto dall\'utente')

    def debug(self, m):
        self._controlla()
        if not m.startswith('[debug]'):
            self.q.put(('log', m))

    def info(self, m):
        self._controlla()
        self.q.put(('log', m))

    def warning(self, m):
        self.q.put(('log', 'Attenzione: ' + m))

    def error(self, m):
        self.q.put(('log', 'ERRORE: ' + m))


# ----------------------------------------------------------------------------
# Motore: analisi e download (non usa la finestra, comunica con una coda)
# ----------------------------------------------------------------------------
class Motore:
    def __init__(self, q, stop):
        self.q = q
        self.stop = stop
        self.prefisso = ''
        self.scaricato = False

    def controlla(self):
        if self.stop.is_set():
            raise DownloadCancelled('Interrotto dall\'utente')

    # ------------------------------------------------------------ analisi
    def analizza(self, link, tutto, limite):
        """Restituisce (titolo, elenco_video)."""
        o = opzioni_base()
        o.update({'extract_flat': 'in_playlist', 'skip_download': True,
                  'noplaylist': not tutto, 'ignoreerrors': True,
                  'logger': QLogger(self.q, self.stop), 'noprogress': True})
        if limite:
            o['playlistend'] = limite
        risultati, visti = [], set()
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(link, download=False)
            self.controlla()
            if not info:
                raise RuntimeError('Nessun video trovato a questo link.')
            titolo = info.get('title') or info.get('uploader') or info.get('id') or link
            self.raccogli(y, info, risultati, visti, 0, limite, link)
        for n, it in enumerate(risultati, 1):
            it['num'] = n
        return titolo, risultati

    def raccogli(self, y, info, out, visti, livello, limite, link):
        self.controlla()
        tipo = info.get('_type', 'video')
        if tipo in ('playlist', 'multi_video') and info.get('entries') is not None:
            for e in info['entries']:
                self.controlla()
                if limite and len(out) >= limite:
                    return
                if not e:
                    continue
                annidata = (e.get('_type') == 'playlist'
                            or (e.get('ie_key') == 'YoutubeTab' and livello < 2))
                if annidata:
                    sub = e if e.get('entries') is not None else y.extract_info(e.get('url'), download=False)
                    if sub:
                        self.raccogli(y, sub, out, visti, livello + 1, limite, link)
                    continue
                url = e.get('webpage_url') or e.get('url') or e.get('original_url')
                if not url or url in visti:
                    continue
                visti.add(url)
                out.append({'url': url, 'title': e.get('title') or url,
                            'duration': e.get('duration'), 'chiave': chiave_video(e),
                            'channel': e.get('channel') or e.get('uploader') or '',
                            'artist': e.get('artist') or e.get('creator')})
        else:
            url = info.get('webpage_url') or info.get('original_url') or link
            if url not in visti:
                visti.add(url)
                out.append({'url': url, 'title': info.get('title') or url,
                            'duration': info.get('duration'), 'chiave': chiave_video(info)})

    # ------------------------------------------------------------ karaoke
    def cerca_karaoke(self, testo, tipi, quanti, solo_karaoke=True, no_lunghi=True, escludi=None):
        """Cerca video karaoke su YouTube. tipi: lista di 'italiani'/'stranieri'.
        Restituisce un elenco di video (al massimo 'quanti' per tipo)."""
        o = opzioni_base()
        o.update({'extract_flat': True, 'skip_download': True, 'ignoreerrors': True,
                  'logger': QLogger(self.q, self.stop), 'noprogress': True})
        per_tipo = {}
        visti = set()
        escludi = escludi or set()
        self.esclusi = 0
        with yt_dlp.YoutubeDL(o) as y:
            for tipo in tipi:
                trovati = []
                for ricerca in query_karaoke(testo, tipo):
                    self.controlla()
                    self.q.put(('status', f'Cerco: {ricerca}...'))
                    info = y.extract_info(f'ytsearch{quanti * 2}:{ricerca}', download=False) or {}
                    for e in info.get('entries') or []:
                        if not e:
                            continue
                        url = e.get('url') or e.get('webpage_url')
                        if e.get('id') and not (url or '').startswith('http'):
                            url = 'https://www.youtube.com/watch?v=' + e['id']
                        titolo = e.get('title') or ''
                        dur = e.get('duration')
                        if not url or url in visti:
                            continue
                        if solo_karaoke and not KARAOKE_PAROLE.search(titolo):
                            continue
                        if no_lunghi and dur and dur > KARAOKE_MAX_SEC:
                            continue
                        chiave = chiave_video(e)
                        visti.add(url)
                        if url in escludi or (chiave and chiave in escludi):
                            self.esclusi += 1          # gia' scaricato o gia' in coda
                            continue
                        trovati.append({'url': url, 'title': titolo or url, 'duration': dur, 'chiave': chiave,
                                        'channel': e.get('channel') or e.get('uploader') or '',
                                        'tipo': KARAOKE_TIPI[tipo]})
                per_tipo[tipo] = trovati[:quanti]
        # con "tutti" alterna italiani e stranieri
        risultati = []
        liste = [per_tipo[t] for t in tipi]
        for i in range(max((len(x) for x in liste), default=0)):
            for x in liste:
                if i < len(x):
                    risultati.append(x[i])
        return risultati

    # ------------------------------------------------------------ download
    def hook(self, d):
        self.controlla()
        self.scaricato = True
        if d['status'] == 'downloading':
            tot = d.get('total_bytes') or d.get('total_bytes_estimate')
            s = self.prefisso
            if tot:
                pct = d.get('downloaded_bytes', 0) * 100 / tot
                self.q.put(('pct', pct))
                s += f'  {pct:.0f}%'
            sp = d.get('speed')
            if sp:
                s += f'  ({sp / 1048576:.1f} MB/s)'
            self.q.put(('status', s))
        elif d['status'] == 'finished':
            self.q.put(('pct', 100))
            self.q.put(('status', self.prefisso + '  elaborazione file...'))

    def pp_hook(self, d):
        self.controlla()

    def opzioni(self, cfg, cartella, nome):
        o = opzioni_base()
        o.update({
            'outtmpl': os.path.join(cartella, nome),
            'noplaylist': True,
            'logger': QLogger(self.q, self.stop),
            'progress_hooks': [self.hook],
            'postprocessor_hooks': [self.pp_hook],
            'noprogress': True,
            'windowsfilenames': True,
            'ignoreerrors': True,
            'retries': 5,
            'fragment_retries': 5,
            'concurrent_fragment_downloads': 4,
        })
        if cfg['salta']:   # un solo elenco dei gia' scaricati per tutta la destinazione
            o['download_archive'] = os.path.join(cfg['cartella'], ARCHIVE_NAME)
        o.update(cfg['formato'])
        return o

    def scarica(self, eid, titolo, brani, cfg, n_link, tot_link):
        """Scarica i brani scelti di un link. Restituisce (ok, errori, saltati, interrotto)."""
        modo = cfg.get('catalogo', 'link')
        base = cfg['cartella']
        if cfg.get('karaoke') and modo != 'link':
            base = os.path.join(base, 'Karaoke')       # i karaoke restano a parte
        cartella = base
        if modo == 'link' and cfg['separate']:
            cartella = os.path.join(base, nome_cartella(titolo))
        os.makedirs(cartella, exist_ok=True)
        gia = gia_scaricati(cfg['cartella']) if (cfg['salta'] and modo != 'link') else set()
        totale = len(brani)
        ok = errori = saltati = 0
        try:
            for pos, it in enumerate(brani, 1):
                self.controlla()
                idx = it['num'] - 1
                self.q.put(('riga', (eid, idx, '⏳')))
                nome = '%(title).150B [%(id)s].%(ext)s'
                dove = cartella
                if modo != 'link':
                    if not (it.get('chiave') and it['chiave'] in gia):   # gia' scaricato: niente ricerca
                        self.q.put(('status', f'Riconosco artista e genere: {it["title"][:60]}'))
                        sotto = cartelle_catalogo(modo, it['title'], it.get('channel', ''), it.get('artist'))
                        dove = os.path.join(base, *[nome_cartella(x) for x in sotto])
                        self.q.put(('log', f'  → cartella: {os.path.join(*sotto)}'))
                elif cfg['numera'] and totale > 1:
                    nome = f'{it["num"]:03d} - ' + nome
                self.prefisso = f'Link {n_link} di {tot_link} · brano {pos} di {totale}'
                self.scaricato = False
                self.q.put(('pct', 0))
                self.q.put(('status', self.prefisso))
                self.q.put(('log', f'[{pos}/{totale}] {it["title"]}'))
                try:
                    with yt_dlp.YoutubeDL(self.opzioni(cfg, dove, nome)) as y:
                        rc = y.download([it['url']])
                except DownloadCancelled:
                    self.q.put(('riga', (eid, idx, '')))
                    raise
                if rc:
                    errori += 1
                    simbolo = '✗'
                elif not self.scaricato:
                    saltati += 1
                    simbolo = '='
                else:
                    ok += 1
                    simbolo = '✔'
                self.q.put(('riga', (eid, idx, simbolo)))
        except DownloadCancelled:
            return ok, errori, saltati, True
        return ok, errori, saltati, False


# ----------------------------------------------------------------------------
# Finestra principale
# ----------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'{APP} {VERSION}')
        self.geometry('980x910')
        self.minsize(880, 700)
        self.q = queue.Queue()
        self.stop_flag = threading.Event()
        self.motore = Motore(self.q, self.stop_flag)
        self.busy = False
        self.modo_scarica = False
        self.btn_premuto = False
        self.cfg = None
        self.coda = []            # link in coda (dizionari)
        self.prossimo_id = 1
        self.corrente = None      # link mostrato nell'elenco brani

        cfg = self.carica_impostazioni()
        self.url = tk.StringVar()
        self.contenuto = tk.StringVar(value='all')
        self.sezione = tk.StringVar(value=cfg.get('sezione', 'Video'))
        self.limite = tk.StringVar(value='0')
        self.mode = tk.StringVar(value=cfg.get('mode', 'full'))
        self.quality = tk.StringVar(value=cfg.get('quality', 'Migliore'))
        self.aformat = tk.StringVar(value=cfg.get('aformat', 'mp3'))
        self.abitrate = tk.StringVar(value=cfg.get('abitrate', '192 kbps'))
        self.folder = tk.StringVar(value=cfg.get('folder') or os.path.join(os.path.expanduser('~'), 'Downloads'))
        self.separate = tk.BooleanVar(value=cfg.get('separate', True))
        self.numera = tk.BooleanVar(value=cfg.get('numera', True))
        self.salta = tk.BooleanVar(value=cfg.get('salta', True))
        cat = cfg.get('catalogo', 'Una cartella per ogni link')
        self.catalogo = tk.StringVar(value=cat if cat in CATALOGHI else 'Una cartella per ogni link')
        self.salta_attivo = self.salta.get()
        self.salta.trace_add('write', lambda *a: setattr(self, 'salta_attivo', self.salta.get()))

        self.dest = self.folder.get()
        self.folder.trace_add('write', lambda *a: setattr(self, 'dest', self.folder.get()))
        self.costruisci_finestra()
        self.mode.trace_add('write', lambda *a: self.aggiorna_stato_formati())
        self.aggiorna_stato_formati()
        self.protocol('WM_DELETE_WINDOW', self.chiudi)
        self.after(100, self.poll)
        if not FFMPEG:
            self.write('Attenzione: ffmpeg non trovato. Unione video+audio e '
                       'conversione in mp3 non funzioneranno.')

    # ================================================================ UI
    def costruisci_finestra(self):
        pad = {'padx': 8, 'pady': 3}
        f = ttk.Frame(self)
        f.pack(fill='both', expand=True, padx=8, pady=6)

        ttk.Label(f, text=f'Link (video, playlist o canale). Puoi incollarne fino a {MAX_CODA} insieme:'
                  ).pack(anchor='w', **pad)
        row = ttk.Frame(f)
        row.pack(fill='x', **pad)
        e = ttk.Entry(row, textvariable=self.url)
        e.pack(side='left', fill='x', expand=True)
        e.bind('<Return>', lambda ev: self.aggiungi())
        ttk.Button(row, text='Incolla', command=self.incolla).pack(side='left', padx=(6, 0))
        ttk.Button(row, text='Aggiungi alla coda', command=self.aggiungi).pack(side='left', padx=(6, 0))
        ttk.Button(row, text='🎤 Cerca karaoke...', command=self.apri_karaoke).pack(side='left', padx=(6, 0))

        # --- opzioni nuovi link + formato, affiancati
        two = ttk.Frame(f)
        two.pack(fill='x', **pad)
        two.columnconfigure(0, weight=1)
        two.columnconfigure(1, weight=1)

        box = ttk.LabelFrame(two, text='Per i prossimi link aggiunti')
        box.grid(row=0, column=0, sticky='nsew', padx=(0, 4))
        ttk.Radiobutton(box, text='Tutta la playlist / il canale (se c\'è)', variable=self.contenuto,
                        value='all').grid(row=0, column=0, columnspan=2, sticky='w', padx=6, pady=1)
        ttk.Radiobutton(box, text='Solo il video del link', variable=self.contenuto,
                        value='single').grid(row=1, column=0, columnspan=2, sticky='w', padx=6, pady=1)
        ttk.Label(box, text='Sezione canale YouTube:').grid(row=2, column=0, sticky='w', padx=6, pady=1)
        ttk.Combobox(box, textvariable=self.sezione, state='readonly', width=34,
                     values=list(SEZIONI_CANALE)).grid(row=2, column=1, sticky='w', padx=4, pady=1)
        ttk.Label(box, text='Massimo video (0 = tutti):').grid(row=3, column=0, sticky='w', padx=6, pady=(1, 5))
        ttk.Spinbox(box, from_=0, to=100000, increment=10, width=7,
                    textvariable=self.limite).grid(row=3, column=1, sticky='w', padx=4, pady=(1, 5))

        fbox = ttk.LabelFrame(two, text='Formato')
        fbox.grid(row=0, column=1, sticky='nsew', padx=(4, 0))
        rf = ttk.Frame(fbox)
        rf.grid(row=0, column=0, columnspan=2, sticky='w', padx=4)
        ttk.Radiobutton(rf, text='Video completo', variable=self.mode, value='full').pack(side='left', padx=2)
        ttk.Radiobutton(rf, text='Solo audio', variable=self.mode, value='audio').pack(side='left', padx=8)
        ttk.Radiobutton(rf, text='Solo video (muto)', variable=self.mode, value='video').pack(side='left', padx=2)
        ttk.Label(fbox, text='Qualità video:').grid(row=1, column=0, sticky='w', padx=6, pady=1)
        self.cb_qv = ttk.Combobox(fbox, textvariable=self.quality, state='readonly', width=11, values=QUALITA_VIDEO)
        self.cb_qv.grid(row=1, column=1, sticky='w', padx=4, pady=1)
        ttk.Label(fbox, text='Formato audio:').grid(row=2, column=0, sticky='w', padx=6, pady=1)
        self.cb_fa = ttk.Combobox(fbox, textvariable=self.aformat, state='readonly', width=11, values=FORMATI_AUDIO)
        self.cb_fa.grid(row=2, column=1, sticky='w', padx=4, pady=1)
        ttk.Label(fbox, text='Qualità audio:').grid(row=3, column=0, sticky='w', padx=6, pady=(1, 5))
        self.cb_qa = ttk.Combobox(fbox, textvariable=self.abitrate, state='readonly', width=11, values=QUALITA_AUDIO)
        self.cb_qa.grid(row=3, column=1, sticky='w', padx=4, pady=(1, 5))

        # --- coda dei link
        cbox = ttk.LabelFrame(f, text=f'Coda dei link (max {MAX_CODA}) – clic sul ✓ per includere/escludere, '
                                      'clic sulla riga per scegliere i brani')
        cbox.pack(fill='both', expand=True, **pad)
        cf = ttk.Frame(cbox)
        cf.pack(fill='both', expand=True, padx=6, pady=(4, 2))
        self.tcoda = ttk.Treeview(cf, columns=('ok', 'n', 'titolo', 'stato', 'brani'),
                                  show='headings', height=5, selectmode='browse')
        for col, txt, w, anc, st in (('ok', '✓', 34, 'center', False), ('n', 'N.', 34, 'e', False),
                                     ('titolo', 'Link / titolo', 520, 'w', True),
                                     ('stato', 'Stato', 200, 'w', False), ('brani', 'Brani', 80, 'e', False)):
            self.tcoda.heading(col, text=txt)
            self.tcoda.column(col, width=w, anchor=anc, stretch=st)
        csb = ttk.Scrollbar(cf, command=self.tcoda.yview)
        self.tcoda.configure(yscrollcommand=csb.set)
        self.tcoda.pack(side='left', fill='both', expand=True)
        csb.pack(side='right', fill='y')
        self.tcoda.bind('<Button-1>', self.clic_coda)
        cb = ttk.Frame(cbox)
        cb.pack(fill='x', padx=6, pady=(2, 5))
        ttk.Button(cb, text='Rimuovi link', command=self.rimuovi).pack(side='left')
        ttk.Button(cb, text='Togli i completati', command=self.togli_completati).pack(side='left', padx=6)
        ttk.Button(cb, text='Svuota coda', command=self.svuota_coda).pack(side='left')
        self.lbl_coda = ttk.Label(cb, text='Coda vuota.')
        self.lbl_coda.pack(side='left', padx=12)

        # --- brani del link selezionato
        bbox = ttk.LabelFrame(f, text='Brani del link selezionato – clic su una riga per spuntarla o toglierla')
        bbox.pack(fill='both', expand=True, **pad)
        tf = ttk.Frame(bbox)
        tf.pack(fill='both', expand=True, padx=6, pady=(4, 2))
        self.tree = ttk.Treeview(tf, columns=('ok', 'n', 'titolo', 'durata'),
                                 show='headings', height=7, selectmode='none')
        for col, txt, w, anc, st in (('ok', '✓', 34, 'center', False), ('n', 'N.', 50, 'e', False),
                                     ('titolo', 'Titolo', 640, 'w', True), ('durata', 'Durata', 70, 'e', False)):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor=anc, stretch=st)
        tsb = ttk.Scrollbar(tf, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        tsb.pack(side='right', fill='y')
        self.tree.bind('<Button-1>', self.clic_brano)
        rb = ttk.Frame(bbox)
        rb.pack(fill='x', padx=6, pady=(2, 5))
        ttk.Button(rb, text='Seleziona tutti', command=lambda: self.spunta_tutti(True)).pack(side='left')
        ttk.Button(rb, text='Deseleziona tutti', command=lambda: self.spunta_tutti(False)).pack(side='left', padx=6)
        self.lbl_brani = ttk.Label(rb, text='Clicca un link nella coda per vederne i brani.')
        self.lbl_brani.pack(side='left', padx=10)

        # --- opzioni e cartella
        ob = ttk.Frame(f)
        ob.pack(fill='x', **pad)
        ttk.Checkbutton(ob, text='Cartella separata per ogni link', variable=self.separate).pack(side='left')
        ttk.Checkbutton(ob, text='Numera i file', variable=self.numera).pack(side='left', padx=10)
        ttk.Checkbutton(ob, text='Salta i video già scaricati', variable=self.salta).pack(side='left')
        ttk.Button(ob, text='Dimentica i già scaricati', command=self.dimentica).pack(side='left', padx=10)

        cr = ttk.Frame(f)
        cr.pack(fill='x', **pad)
        ttk.Label(cr, text='Cataloga in cartelle:').pack(side='left')
        ttk.Combobox(cr, textvariable=self.catalogo, state='readonly', width=26,
                     values=list(CATALOGHI)).pack(side='left', padx=6)
        ttk.Label(cr, text='(artista e genere vengono riconosciuti in automatico)').pack(side='left')

        fr = ttk.Frame(f)
        fr.pack(fill='x', **pad)
        ttk.Label(fr, text='Cartella di destinazione:').pack(side='left')
        ttk.Entry(fr, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(fr, text='Sfoglia...', command=self.pick).pack(side='left')
        ttk.Button(fr, text='Apri', command=self.apri_cartella).pack(side='left', padx=(6, 0))

        bb = ttk.Frame(f)
        bb.pack(fill='x', **pad)
        self.btn = ttk.Button(bb, text='SCARICA LA CODA', command=self.scarica)
        self.btn.pack(side='left', fill='x', expand=True)
        self.btn_stop = ttk.Button(bb, text='FERMA', command=self.ferma, state='disabled')
        self.btn_stop.pack(side='left', padx=(6, 0))

        self.bar = ttk.Progressbar(f, maximum=100)
        self.bar.pack(fill='x', **pad)
        self.status = ttk.Label(f, text='Pronto')
        self.status.pack(anchor='w', **pad)

        lf = ttk.Frame(f)
        lf.pack(fill='both', **pad)
        self.log = tk.Text(lf, height=4, state='disabled', wrap='word')
        sb = ttk.Scrollbar(lf, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

    def aggiorna_stato_formati(self):
        audio = self.mode.get() == 'audio'
        self.cb_qv.configure(state='disabled' if audio else 'readonly')
        self.cb_fa.configure(state='readonly' if audio else 'disabled')
        self.cb_qa.configure(state='readonly' if audio else 'disabled')

    # ================================================================ utilità
    def write(self, t):
        self.log.configure(state='normal')
        self.log.insert('end', t + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def pick(self):
        d = filedialog.askdirectory(initialdir=self.folder.get())
        if d:
            self.folder.set(d)

    def apri_cartella(self):
        d = self.folder.get()
        try:
            os.makedirs(d, exist_ok=True)
            if IS_WIN:
                os.startfile(d)
            elif IS_MAC:
                subprocess.Popen(['open', d])
            else:
                subprocess.Popen(['xdg-open', d])
        except Exception:
            pass

    def limite_num(self):
        try:
            return max(0, int(self.limite.get()))
        except ValueError:
            return 0

    def trova(self, eid):
        for e in self.coda:
            if e['id'] == eid:
                return e
        return None

    def modificabile(self, e):
        return e['stato'] not in ('analisi', 'scarica')

    # ================================================================ coda
    def incolla(self):
        try:
            testo = self.clipboard_get()
        except tk.TclError:
            return
        if len(estrai_link(testo)) > 1:
            self.aggiungi(testo)          # piu' link: vanno subito in coda
        else:
            self.url.set(testo.strip())

    def aggiungi(self, testo=None):
        testo = self.url.get() if testo is None else testo
        links = estrai_link(testo)
        if not links:
            messagebox.showwarning(APP, 'Incolla prima un link.')
            return
        presenti = {e['url'] for e in self.coda}
        nuovi = [u for u in links if u not in presenti]
        posto = MAX_CODA - len(self.coda)
        if posto <= 0:
            messagebox.showwarning(APP, f'La coda è piena ({MAX_CODA} link). '
                                        'Togli i completati o svuota la coda.')
            return
        scartati = len(nuovi) - posto
        for u in nuovi[:posto]:
            c = url_canale(u, self.sezione.get())
            e = {'id': self.prossimo_id, 'url': u, 'link': c or u,
                 'tutto': True if c else self.contenuto.get() == 'all',
                 'limite': self.limite_num(), 'titolo': u, 'items': None,
                 'checked': set(), 'marks': {}, 'sel': True, 'stato': 'nuovo', 'esito': ''}
            self.prossimo_id += 1
            self.coda.append(e)
            self.tcoda.insert('', 'end', iid=str(e['id']))
            self.aggiorna_riga_coda(e)
        self.url.set('')
        if scartati > 0:
            messagebox.showinfo(APP, f'Coda piena: {scartati} link non sono stati aggiunti '
                                     f'(massimo {MAX_CODA}).')
        if len(nuovi) < len(links):
            self.write(f'{len(links) - len(nuovi)} link erano già in coda.')
        if self.coda and self.corrente is None:
            self.mostra_brani(self.coda[0]['id'])
        self.avvia_lavoro()               # analisi automatica

    def aggiungi_preparato(self, titolo, items, formato=None, karaoke=False):
        """Mette in coda un elenco di video gia' pronto (es. risultati karaoke)."""
        if len(self.coda) >= MAX_CODA:
            messagebox.showwarning(APP, f'La coda è piena ({MAX_CODA} link). '
                                        'Togli i completati o svuota la coda.')
            return False
        items = [dict(it, num=n) for n, it in enumerate(items, 1)]
        e = {'id': self.prossimo_id, 'url': f'karaoke:{self.prossimo_id}', 'link': None,
             'tutto': True, 'limite': 0, 'titolo': titolo, 'items': items,
             'checked': set(range(len(items))), 'marks': {}, 'sel': True,
             'stato': 'pronto', 'esito': '', 'formato': formato, 'karaoke': karaoke}
        self.prossimo_id += 1
        self.coda.append(e)
        self.tcoda.insert('', 'end', iid=str(e['id']))
        self.aggiorna_riga_coda(e)
        self.tcoda.selection_set(str(e['id']))
        self.mostra_brani(e['id'])
        self.write(f'In coda: "{titolo}" ({len(items)} video).')
        return True

    def apri_karaoke(self):
        if getattr(self, 'karaoke', None) is not None and self.karaoke.winfo_exists():
            self.karaoke.lift()
            self.karaoke.focus_force()
            return
        self.karaoke = FinestraKaraoke(self)

    def aggiorna_riga_coda(self, e):
        iid = str(e['id'])
        if not self.tcoda.exists(iid):
            return
        n = self.coda.index(e) + 1
        stato = STATI.get(e['stato'], e['stato'])
        if e['esito']:
            stato += ' – ' + e['esito']
        brani = ''
        if e['items'] is not None:
            brani = f'{len(e["checked"])}/{len(e["items"])}'
        self.tcoda.item(iid, values=('✓' if e['sel'] else '', n, e['titolo'], stato, brani))
        self.aggiorna_conta_coda()

    def aggiorna_conta_coda(self):
        if not self.coda:
            self.lbl_coda.config(text='Coda vuota.')
            return
        sel = sum(1 for e in self.coda if e['sel'])
        self.lbl_coda.config(text=f'{len(self.coda)} link in coda, {sel} da scaricare')

    def rinumera(self):
        for e in self.coda:
            self.aggiorna_riga_coda(e)

    def clic_coda(self, ev):
        iid = self.tcoda.identify_row(ev.y)
        if not iid:
            return 'break'
        e = self.trova(int(iid))
        if e is None:
            return 'break'
        self.tcoda.selection_set(iid)
        if self.tcoda.identify_column(ev.x) == '#1' and self.modificabile(e):
            e['sel'] = not e['sel']
            if e['sel'] and e['stato'] in ('fatto', 'vuoto') and e['items']:
                e['stato'], e['esito'], e['marks'] = 'pronto', '', {}
            self.aggiorna_riga_coda(e)
        self.mostra_brani(e['id'])
        return 'break'

    def rimuovi(self):
        sel = self.tcoda.selection()
        if not sel:
            messagebox.showinfo(APP, 'Clicca prima su un link della coda.')
            return
        e = self.trova(int(sel[0]))
        if e is None:
            return
        if not self.modificabile(e):
            messagebox.showwarning(APP, 'Questo link è in lavorazione: premi prima FERMA.')
            return
        self.togli([e])

    def togli(self, lista):
        for e in lista:
            self.coda.remove(e)
            if self.tcoda.exists(str(e['id'])):
                self.tcoda.delete(str(e['id']))
            if self.corrente == e['id']:
                self.corrente = None
        if self.corrente is None:
            self.mostra_brani(self.coda[0]['id'] if self.coda else None)
        self.rinumera()
        self.aggiorna_conta_coda()

    def togli_completati(self):
        self.togli([e for e in self.coda if e['stato'] in ('fatto', 'vuoto')])

    def svuota_coda(self):
        if not self.coda:
            return
        if self.busy:
            messagebox.showwarning(APP, 'Premi prima FERMA, poi svuota la coda.')
            return
        if messagebox.askyesno(APP, 'Vuoi togliere tutti i link dalla coda?'):
            self.togli(list(self.coda))
            self.write('Coda svuotata.')

    def archivi(self):
        return archivi_in(self.folder.get())

    def in_coda(self):
        """Indirizzi e chiavi dei video gia' messi in coda (per non avere doppioni)."""
        x = set()
        for e in self.coda:
            for it in e['items'] or []:
                x.add(it['url'])
                if it.get('chiave'):
                    x.add(it['chiave'])
        return x

    def dimentica(self):
        archivi = self.archivi()
        if not archivi:
            messagebox.showinfo(APP, 'Nella cartella di destinazione non c\'è nessun elenco '
                                     'di video già scaricati.')
            return
        if self.busy:
            messagebox.showwarning(APP, 'Premi prima FERMA.')
            return
        n = 0
        for a in archivi:
            with open(a, encoding='utf-8', errors='ignore') as fh:
                n += sum(1 for r in fh if r.strip())
        if messagebox.askyesno(APP, f'L\'app ricorda {n} video già scaricati nella cartella di '
                                    f'destinazione ({len(archivi)} elenchi) e non li riscarica.\n\n'
                                    'Vuoi cancellare questi elenchi? '
                                    '(I file scaricati NON vengono toccati.)'):
            try:
                for a in archivi:
                    os.remove(a)
                self.write(f'Elenco dei già scaricati cancellato ({n} video).')
            except OSError as ex:
                messagebox.showerror(APP, f'Impossibile cancellare l\'elenco:\n{ex}')

    # ================================================================ brani
    def mostra_brani(self, eid):
        self.corrente = eid
        self.tree.delete(*self.tree.get_children())
        e = self.trova(eid) if eid is not None else None
        if e is None:
            self.lbl_brani.config(text='Clicca un link nella coda per vederne i brani.')
            return
        if e['items'] is None:
            self.lbl_brani.config(text='Brani non ancora disponibili: analisi in attesa o in corso...')
            return
        for i, it in enumerate(e['items']):
            self.tree.insert('', 'end', iid=str(i),
                             values=(self.simbolo(e, i), it['num'], it['title'], durata(it.get('duration'))))
        self.aggiorna_conta_brani()

    def simbolo(self, e, i):
        if i in e['marks']:
            return e['marks'][i]
        return '✓' if i in e['checked'] else ''

    def aggiorna_conta_brani(self):
        e = self.trova(self.corrente) if self.corrente is not None else None
        if not e or e['items'] is None:
            return
        self.lbl_brani.config(text=f'{e["titolo"][:60]}: {len(e["items"])} brani, '
                                   f'{len(e["checked"])} selezionati')

    def clic_brano(self, ev):
        e = self.trova(self.corrente) if self.corrente is not None else None
        iid = self.tree.identify_row(ev.y)
        if not e or not iid or e['items'] is None:
            return 'break'
        if not self.modificabile(e):
            self.status.config(text='Questo link è in download: per cambiare i brani premi prima FERMA.')
            return 'break'
        i = int(iid)
        if i in e['checked']:
            e['checked'].discard(i)
        else:
            e['checked'].add(i)
        e['marks'].pop(i, None)
        if e['stato'] in ('fatto', 'vuoto'):
            e['stato'], e['esito'] = 'pronto', ''
            e['sel'] = bool(e['checked'])
        self.tree.set(iid, 'ok', self.simbolo(e, i))
        self.aggiorna_conta_brani()
        self.aggiorna_riga_coda(e)
        return 'break'

    def spunta_tutti(self, si):
        e = self.trova(self.corrente) if self.corrente is not None else None
        if not e or e['items'] is None or not self.modificabile(e):
            return
        e['checked'] = set(range(len(e['items']))) if si else set()
        e['marks'] = {}
        if e['stato'] in ('fatto', 'vuoto'):
            e['stato'], e['esito'] = 'pronto', ''
            e['sel'] = si
        for iid in self.tree.get_children():
            self.tree.set(iid, 'ok', '✓' if si else '')
        self.aggiorna_conta_brani()
        self.aggiorna_riga_coda(e)

    # ================================================================ lavoro
    def scarica(self):
        if self.url.get().strip():
            self.aggiungi()
        if not self.coda:
            messagebox.showwarning(APP, 'La coda è vuota: incolla prima uno o più link.')
            return
        da_fare = [e for e in self.coda if e['sel'] and e['stato'] in ('nuovo', 'analisi', 'pronto', 'interrotto')]
        if not da_fare:
            messagebox.showwarning(APP, 'Nessun link da scaricare: metti la spunta ✓ ai link nella coda.')
            return
        try:
            os.makedirs(self.folder.get(), exist_ok=True)
        except OSError as ex:
            messagebox.showerror(APP, f'Cartella non valida:\n{ex}')
            return
        self.salva_impostazioni()
        if self.salta.get():
            unisci_archivi(self.folder.get())
        self.cfg = {
            'cartella': self.folder.get(), 'separate': self.separate.get(),
            'numera': self.numera.get(), 'salta': self.salta.get(),
            'catalogo': CATALOGHI.get(self.catalogo.get(), 'link'),
            'formato': formato_scelto(self.mode.get(), self.quality.get(),
                                      self.aformat.get(), self.abitrate.get()),
        }
        self.modo_scarica = True
        self.btn_premuto = True
        self.btn.config(state='disabled')
        self.avvia_lavoro()

    def avvia_lavoro(self):
        if self.busy:
            return                      # il lavoro in corso prende anche i nuovi link
        self.busy = True
        self.stop_flag.clear()
        self.btn_stop.config(state='normal')
        if self.modo_scarica:
            self.btn.config(state='disabled')
        threading.Thread(target=self.lavora, daemon=True).start()

    def ferma(self):
        if self.busy:
            self.stop_flag.set()
            self.btn_stop.config(state='disabled')
            self.status.config(text='Interruzione in corso...')
            self.write('FERMA premuto: interrompo...')

    def prossimo(self, condizione):
        for e in list(self.coda):
            if condizione(e):
                return e
        return None

    def lavora(self):
        """Gira in un thread separato: analizza i link nuovi e, se richiesto,
        scarica uno dopo l'altro quelli spuntati (anche quelli aggiunti dopo)."""
        try:
            while not self.stop_flag.is_set():
                e = self.prossimo(lambda x: x['stato'] == 'nuovo')
                if e:
                    self.fai_analisi(e)
                    continue
                if not self.modo_scarica:
                    break
                e = self.prossimo(lambda x: x['sel'] and x['stato'] in ('pronto', 'interrotto'))
                if e:
                    self.fai_download(e)
                    continue
                break
        except Exception as ex:
            self.q.put(('log', 'ERRORE: ' + str(ex)))
        finally:
            self.q.put(('fine', None))

    def fai_analisi(self, e):
        e['stato'] = 'analisi'
        self.q.put(('entry', e['id']))
        self.q.put(('status', f'Analisi: {e["url"]}'))
        try:
            titolo, items = self.motore.analizza(e['link'], e['tutto'], e['limite'])
            gia = gia_scaricati(self.dest) if self.salta_attivo else set()
            presenti = {i for i, it in enumerate(items) if it.get('chiave') in gia}
            e['titolo'] = titolo
            e['checked'] = set(range(len(items))) - presenti
            e['marks'] = {i: '=' for i in presenti}
            e['items'] = items
            e['stato'] = 'pronto' if e['checked'] else ('vuoto' if not items else 'fatto')
            if items and not e['checked']:
                e['esito'], e['sel'] = 'tutti già scaricati', False
            msg = f'Analizzato "{titolo}": {len(items)} brani'
            if presenti:
                msg += f', di cui {len(presenti)} già scaricati (non spuntati, segno "=")'
            self.q.put(('log', msg + '.'))
        except DownloadCancelled:
            e['stato'] = 'nuovo'
        except Exception as ex:
            e['stato'] = 'errore'
            e['esito'] = str(ex)[:80]
            e['sel'] = False
            self.q.put(('log', f'ERRORE analisi {e["url"]}: {ex}'))
        self.q.put(('entry', e['id']))

    def fai_download(self, e):
        brani = [e['items'][i] for i in sorted(e['checked']) if i < len(e['items'])]
        if not brani:
            e['stato'], e['sel'] = 'vuoto', False
            self.q.put(('entry', e['id']))
            return
        da_fare = [x for x in self.coda if x['sel'] and x['stato'] in ('nuovo', 'pronto', 'interrotto')]
        n_link = sum(1 for x in self.coda if x.get('fatto_in_sessione')) + 1
        tot = n_link + len(da_fare) - 1
        e['stato'], e['esito'], e['marks'] = 'scarica', '', {}
        self.q.put(('entry', e['id']))
        self.q.put(('log', f'--- Link {n_link} di {tot}: {e["titolo"]} ({len(brani)} brani)'))
        cfg = dict(self.cfg)
        if e.get('formato'):                 # es. karaoke: formato scelto nella ricerca
            cfg['formato'] = e['formato']
        cfg['karaoke'] = bool(e.get('karaoke'))
        ok, err, salt, interrotto = self.motore.scarica(e['id'], e['titolo'], brani, cfg, n_link, tot)
        parti = [f'{ok} scaricati']
        if salt:
            parti.append(f'{salt} già presenti')
        if err:
            parti.append(f'{err} errori')
        e['esito'] = ', '.join(parti)
        if interrotto:
            e['stato'] = 'interrotto'
        else:
            e['stato'], e['sel'] = 'fatto', False
            e['fatto_in_sessione'] = True
        self.q.put(('log', f'"{e["titolo"]}": {e["esito"]}' + (' (interrotto)' if interrotto else '')))
        self.q.put(('entry', e['id']))

    # ================================================================ messaggi
    def poll(self):
        try:
            while True:
                k, v = self.q.get_nowait()
                if k == 'log':
                    self.write(re.sub(r'\x1b\[[0-9;]*m', '', v))
                elif k == 'pct':
                    self.bar['value'] = v
                elif k == 'status':
                    self.status.config(text=v)
                elif k == 'entry':
                    e = self.trova(v)
                    if e:
                        self.aggiorna_riga_coda(e)
                        if self.corrente == v:
                            self.mostra_brani(v)
                        elif self.corrente is None:
                            self.mostra_brani(v)
                elif k == 'riga':
                    eid, idx, sim = v
                    e = self.trova(eid)
                    if e is not None:
                        if sim:
                            e['marks'][idx] = sim
                        else:
                            e['marks'].pop(idx, None)
                        if self.corrente == eid and self.tree.exists(str(idx)):
                            self.tree.set(str(idx), 'ok', self.simbolo(e, idx))
                            self.tree.see(str(idx))
                elif k == 'fine':
                    self.fine_lavoro()
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def fine_lavoro(self):
        fermato = self.stop_flag.is_set()
        self.busy = False
        self.btn.config(state='normal')
        self.btn_stop.config(state='disabled')
        scaricava = self.modo_scarica
        self.modo_scarica = False
        for e in self.coda:
            e.pop('fatto_in_sessione', None)
            if e['stato'] in ('analisi', 'scarica'):      # sicurezza
                e['stato'] = 'nuovo' if e['items'] is None else 'interrotto'
            self.aggiorna_riga_coda(e)
        self.bar['value'] = 0
        if fermato:
            self.status.config(text='Fermato. Premi SCARICA LA CODA per riprendere.')
            self.write('Lavoro fermato.')
        elif scaricava:
            self.status.config(text='Coda completata.')
            self.write('Coda completata. Cartella: ' + (self.cfg or {}).get('cartella', ''))
        else:
            self.status.config(text='Analisi completata: scegli i brani e premi SCARICA LA CODA.')
        self.stop_flag.clear()
        # link aggiunti (o SCARICA premuto) proprio mentre il lavoro finiva: riparte
        if not fermato:
            dl = (scaricava or self.cfg is not None and self.btn_premuto) and any(
                e['sel'] and e['stato'] in ('nuovo', 'pronto', 'interrotto') for e in self.coda)
            if dl or any(e['stato'] == 'nuovo' for e in self.coda):
                self.modo_scarica = bool(dl)
                self.avvia_lavoro()
        self.btn_premuto = False

    # ================================================================ impostazioni
    def carica_impostazioni(self):
        try:
            with open(SETTINGS_FILE, encoding='utf-8') as fh:
                return json.load(fh)
        except Exception:
            return {}

    def salva_impostazioni(self):
        cfg = {k: getattr(self, k).get() for k in (
            'sezione', 'mode', 'quality', 'aformat', 'abitrate', 'folder',
            'separate', 'numera', 'salta', 'catalogo')}
        try:
            with open(SETTINGS_FILE, 'w', encoding='utf-8') as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def chiudi(self):
        if self.busy and not messagebox.askyesno(APP, 'C\'è un lavoro in corso. Vuoi chiudere lo stesso?'):
            return
        self.stop_flag.set()
        self.salva_impostazioni()
        self.destroy()


# ----------------------------------------------------------------------------
# Finestra "Cerca karaoke"
# ----------------------------------------------------------------------------
class FinestraKaraoke(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title(f'{APP} – Cerca karaoke')
        self.geometry('900x640')
        self.minsize(760, 520)
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.motore = Motore(self.q, self.stop)
        self.busy = False
        self.risultati = []
        self.checked = set()

        self.testo = tk.StringVar()
        self.tipo = tk.StringVar(value='italiani')
        self.quanti = tk.StringVar(value='30')
        self.solo_k = tk.BooleanVar(value=True)
        self.no_lunghi = tk.BooleanVar(value=True)
        self.nascondi = tk.BooleanVar(value=True)
        self.formato = tk.StringVar(value='video')
        self.subito = tk.BooleanVar(value=True)

        pad = {'padx': 8, 'pady': 3}
        f = ttk.Frame(self)
        f.pack(fill='both', expand=True, padx=8, pady=6)

        ttk.Label(f, text='Canzone o cantante (lascia vuoto per i karaoke più popolari):').pack(anchor='w', **pad)
        r = ttk.Frame(f)
        r.pack(fill='x', **pad)
        en = ttk.Entry(r, textvariable=self.testo)
        en.pack(side='left', fill='x', expand=True)
        en.bind('<Return>', lambda ev: self.cerca())
        en.focus_set()
        self.btn_cerca = ttk.Button(r, text='Cerca', command=self.cerca)
        self.btn_cerca.pack(side='left', padx=(6, 0))
        self.btn_ferma = ttk.Button(r, text='Ferma', command=self.ferma, state='disabled')
        self.btn_ferma.pack(side='left', padx=(6, 0))

        r2 = ttk.Frame(f)
        r2.pack(fill='x', **pad)
        ttk.Label(r2, text='Karaoke:').pack(side='left')
        for testo, val in (('Italiani', 'italiani'), ('Stranieri', 'stranieri'), ('Tutti', 'tutti')):
            ttk.Radiobutton(r2, text=testo, variable=self.tipo, value=val).pack(side='left', padx=6)
        ttk.Label(r2, text='Risultati per tipo:').pack(side='left', padx=(18, 4))
        ttk.Spinbox(r2, from_=5, to=100, increment=5, width=5, textvariable=self.quanti).pack(side='left')

        r3 = ttk.Frame(f)
        r3.pack(fill='x', **pad)
        ttk.Checkbutton(r3, text='Solo video karaoke / basi (scarta gli altri)',
                        variable=self.solo_k).pack(side='left')
        ttk.Checkbutton(r3, text='Escludi le raccolte lunghe (oltre 15 minuti)',
                        variable=self.no_lunghi).pack(side='left', padx=14)
        ttk.Checkbutton(r3, text='Nascondi quelli già scaricati o già in coda',
                        variable=self.nascondi).pack(side='left')

        lb = ttk.LabelFrame(f, text='Risultati – clic su una riga per spuntarla o toglierla')
        lb.pack(fill='both', expand=True, **pad)
        tf = ttk.Frame(lb)
        tf.pack(fill='both', expand=True, padx=6, pady=(4, 2))
        self.tree = ttk.Treeview(tf, columns=('ok', 'n', 'titolo', 'canale', 'durata', 'tipo'),
                                 show='headings', selectmode='none')
        for col, txt, w, anc, st in (('ok', '✓', 34, 'center', False), ('n', 'N.', 40, 'e', False),
                                     ('titolo', 'Titolo', 430, 'w', True), ('canale', 'Canale', 170, 'w', False),
                                     ('durata', 'Durata', 60, 'e', False), ('tipo', 'Tipo', 80, 'w', False)):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor=anc, stretch=st)
        sb = ttk.Scrollbar(tf, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.bind('<Button-1>', self.clic)
        rb = ttk.Frame(lb)
        rb.pack(fill='x', padx=6, pady=(2, 5))
        ttk.Button(rb, text='Seleziona tutti', command=lambda: self.tutti(True)).pack(side='left')
        ttk.Button(rb, text='Deseleziona tutti', command=lambda: self.tutti(False)).pack(side='left', padx=6)
        self.lbl = ttk.Label(rb, text='Scrivi una canzone o un cantante e premi Cerca.')
        self.lbl.pack(side='left', padx=10)

        r4 = ttk.Frame(f)
        r4.pack(fill='x', **pad)
        ttk.Label(r4, text='Scarica come:').pack(side='left')
        ttk.Radiobutton(r4, text='Video karaoke (con il testo a schermo)', variable=self.formato,
                        value='video').pack(side='left', padx=6)
        ttk.Radiobutton(r4, text='Solo audio (base mp3)', variable=self.formato,
                        value='audio').pack(side='left', padx=6)
        ttk.Checkbutton(r4, text='Avvia subito il download', variable=self.subito).pack(side='left', padx=14)

        r5 = ttk.Frame(f)
        r5.pack(fill='x', **pad)
        self.btn_invia = ttk.Button(r5, text='INVIA I SELEZIONATI AL DOWNLOAD', command=self.invia, state='disabled')
        self.btn_invia.pack(side='left', fill='x', expand=True)
        ttk.Button(r5, text='Chiudi', command=self.chiudi).pack(side='left', padx=(6, 0))
        self.status = ttk.Label(f, text='')
        self.status.pack(anchor='w', **pad)

        self.protocol('WM_DELETE_WINDOW', self.chiudi)
        self.after(100, self.poll)

    # ------------------------------------------------------------ ricerca
    def cerca(self):
        if self.busy:
            return
        try:
            quanti = max(5, min(100, int(self.quanti.get())))
        except ValueError:
            quanti = 30
        tipi = ['italiani', 'stranieri'] if self.tipo.get() == 'tutti' else [self.tipo.get()]
        escludi = set()
        if self.nascondi.get():
            escludi = gia_scaricati(self.app.folder.get()) | self.app.in_coda()
        args = (self.testo.get(), tipi, quanti, self.solo_k.get(), self.no_lunghi.get(), escludi)
        self.busy = True
        self.stop.clear()
        self.btn_cerca.config(state='disabled')
        self.btn_ferma.config(state='normal')
        self.btn_invia.config(state='disabled')
        self.status.config(text='Ricerca in corso...')

        def lavoro():
            try:
                self.q.put(('risultati', self.motore.cerca_karaoke(*args)))
            except DownloadCancelled:
                self.q.put(('errore', 'Ricerca fermata.'))
            except Exception as ex:
                self.q.put(('errore', f'Errore nella ricerca: {ex}'))
        threading.Thread(target=lavoro, daemon=True).start()

    def ferma(self):
        if self.busy:
            self.stop.set()
            self.status.config(text='Fermo la ricerca...')

    def poll(self):
        try:
            while True:
                k, v = self.q.get_nowait()
                if k == 'status':
                    self.status.config(text=v)
                elif k == 'risultati':
                    self.fine_ricerca()
                    self.mostra(v)
                    gia = getattr(self.motore, 'esclusi', 0)
                    extra = ''
                    if gia:
                        extra = (' (1 nascosto perché già scaricato o già in coda)' if gia == 1 else
                                 f' ({gia} nascosti perché già scaricati o già in coda)')
                    if v:
                        testo = f'Trovati {len(v)} karaoke nuovi.' + extra
                    elif gia:
                        testo = (f'Nessun karaoke nuovo: i {gia} trovati sono tutti già scaricati '
                                 'o già in coda. Prova con un\'altra canzone o aumenta i risultati.')
                    else:
                        testo = ('Nessun karaoke trovato: prova a scrivere in modo diverso '
                                 'o togli "Solo video karaoke".')
                    self.status.config(text=testo)
                elif k == 'errore':
                    self.fine_ricerca()
                    self.status.config(text=v)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self.poll)

    def fine_ricerca(self):
        self.busy = False
        self.btn_cerca.config(state='normal')
        self.btn_ferma.config(state='disabled')

    # ------------------------------------------------------------ elenco
    def mostra(self, risultati):
        self.risultati = risultati
        self.checked = set(range(len(risultati)))
        self.tree.delete(*self.tree.get_children())
        for i, it in enumerate(risultati):
            self.tree.insert('', 'end', iid=str(i), values=('✓', i + 1, it['title'], it['channel'],
                                                            durata(it.get('duration')), it['tipo']))
        self.conta()

    def conta(self):
        n = len(self.checked)
        self.lbl.config(text=f'{len(self.risultati)} trovati, {n} selezionati')
        self.btn_invia.config(state='normal' if n and not self.busy else 'disabled')

    def clic(self, ev):
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return 'break'
        i = int(iid)
        if i in self.checked:
            self.checked.discard(i)
        else:
            self.checked.add(i)
        self.tree.set(iid, 'ok', '✓' if i in self.checked else '')
        self.conta()
        return 'break'

    def tutti(self, si):
        self.checked = set(range(len(self.risultati))) if si else set()
        for iid in self.tree.get_children():
            self.tree.set(iid, 'ok', '✓' if si else '')
        self.conta()

    # ------------------------------------------------------------ invio
    def invia(self):
        scelti = [self.risultati[i] for i in sorted(self.checked)]
        if not scelti:
            return
        a = self.app
        if self.formato.get() == 'audio':
            fa = a.aformat.get() if a.aformat.get() != 'originale' else 'mp3'
            formato = formato_scelto('audio', a.quality.get(), fa, a.abitrate.get())
        else:
            formato = formato_scelto('full', a.quality.get(), a.aformat.get(), a.abitrate.get())
        testo = self.testo.get().strip()
        tipo = {'italiani': 'italiani', 'stranieri': 'stranieri', 'tutti': 'italiani e stranieri'}[self.tipo.get()]
        titolo = f'Karaoke - {testo}' if testo else f'Karaoke {tipo}'
        if not a.aggiungi_preparato(titolo, scelti, formato, karaoke=True):
            return
        if self.subito.get():
            a.scarica()
            self.status.config(text=f'Inviati {len(scelti)} karaoke: il download è partito nella finestra principale.')
        else:
            self.status.config(text=f'Inviati {len(scelti)} karaoke alla coda. '
                                    'Premi SCARICA LA CODA nella finestra principale.')

    def chiudi(self):
        self.stop.set()
        self.destroy()


if __name__ == '__main__':
    App().mainloop()
