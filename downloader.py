# -*- coding: utf-8 -*-
"""
SirJoe Downloader 2.0
Scarica video o solo audio da YouTube (video singoli, playlist intere,
canali interi) e da tutti i siti supportati da yt-dlp
(Facebook, Instagram, TikTok, X, Vimeo, Dailymotion, Twitch, SoundCloud...).
Funziona su Windows e Mac.
"""
import json
import os
import queue
import re
import shutil
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import yt_dlp
from yt_dlp.utils import DownloadCancelled

APP = 'SirJoe Downloader'
VERSION = '2.0'
IS_WIN = sys.platform.startswith('win')
IS_MAC = sys.platform == 'darwin'
SETTINGS_FILE = os.path.join(os.path.expanduser('~'), '.sirjoe_downloader.json')
ARCHIVE_NAME = 'sirjoe_gia_scaricati.txt'

QUALITA_VIDEO = ['Migliore', '2160p (4K)', '1440p', '1080p', '720p', '480p', '360p']
FORMATI_AUDIO = ['mp3', 'm4a', 'opus', 'wav', 'originale']
QUALITA_AUDIO = ['128 kbps', '192 kbps', '256 kbps', '320 kbps']

# Sezioni di un canale YouTube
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


# ----------------------------------------------------------------------------
# Programmi di supporto (ffmpeg, ffprobe, deno) inclusi nell'app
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
    """Opzioni comuni a analisi e download."""
    o = {'remote_components': ['ejs:github']}
    if DENO:
        o['js_runtimes'] = {'deno': {'path': DENO}, 'node': {}}
    else:
        o['js_runtimes'] = {'deno': {}, 'node': {}}
    if FFMPEG:
        o['ffmpeg_location'] = os.path.dirname(FFMPEG)
    return o


def url_canale(url, sezione):
    """Se il link e' un canale YouTube restituisce il link della sezione scelta."""
    m = YT_CANALE_RE.match(url.strip())
    if not m:
        return None
    tab = SEZIONI_CANALE.get(sezione, 'videos')
    return m.group(1) + ('/' + tab if tab else '')


def nome_cartella(testo):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '-', testo or 'Download')
    s = re.sub(r'\s+', ' ', s).strip(' .-')
    return (s or 'Download')[:100].replace('%', '%%')


def durata(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ''
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def formato_scelto(modo, qualita, formato_audio, kbps):
    """Restituisce le opzioni yt-dlp per il tipo di download scelto."""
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
    def __init__(self, q):
        self.q = q

    def debug(self, m):
        if m.startswith('[debug]'):
            return
        self.q.put(('log', m))

    def info(self, m):
        self.q.put(('log', m))

    def warning(self, m):
        self.q.put(('log', 'Attenzione: ' + m))

    def error(self, m):
        self.q.put(('log', 'ERRORE: ' + m))


# ----------------------------------------------------------------------------
# Finestra principale
# ----------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'{APP} {VERSION}')
        self.geometry('900x780')
        self.minsize(760, 620)
        self.q = queue.Queue()
        self.busy = False
        self.stop_flag = threading.Event()
        self.items = []          # elenco video trovati dall'analisi
        self.checked = set()     # indici dei video spuntati
        self.analisi_valida = False
        self._ignora_trace = False
        self.prefisso = ''
        self.scaricato = False

        cfg = self.carica_impostazioni()
        self.url = tk.StringVar()
        self.contenuto = tk.StringVar(value='single')
        self.sezione = tk.StringVar(value=cfg.get('sezione', 'Video'))
        self.limite = tk.StringVar(value='0')
        self.mode = tk.StringVar(value=cfg.get('mode', 'full'))
        self.quality = tk.StringVar(value=cfg.get('quality', 'Migliore'))
        self.aformat = tk.StringVar(value=cfg.get('aformat', 'mp3'))
        self.abitrate = tk.StringVar(value=cfg.get('abitrate', '192 kbps'))
        self.folder = tk.StringVar(value=cfg.get('folder') or os.path.join(os.path.expanduser('~'), 'Downloads'))
        self.sottocartella = tk.BooleanVar(value=cfg.get('sottocartella', True))
        self.numera = tk.BooleanVar(value=cfg.get('numera', True))
        self.salta = tk.BooleanVar(value=cfg.get('salta', True))

        self.costruisci_finestra()

        for v in (self.url, self.contenuto, self.sezione, self.limite):
            v.trace_add('write', self.analisi_scaduta)
        self.mode.trace_add('write', lambda *a: self.aggiorna_stato_formati())
        self.aggiorna_stato_formati()

        self.protocol('WM_DELETE_WINDOW', self.chiudi)
        self.after(100, self.poll)
        if not FFMPEG:
            self.write('Attenzione: ffmpeg non trovato. Unione video+audio e '
                       'conversione in mp3 non funzioneranno.')

    # ---------------------------------------------------------------- UI
    def costruisci_finestra(self):
        pad = {'padx': 10, 'pady': 4}
        f = ttk.Frame(self)
        f.pack(fill='both', expand=True, padx=8, pady=8)

        ttk.Label(f, text='Link (video, playlist o canale YouTube, Facebook, Instagram, '
                          'TikTok, X, Vimeo...):').pack(anchor='w', **pad)
        row = ttk.Frame(f)
        row.pack(fill='x', **pad)
        e = ttk.Entry(row, textvariable=self.url)
        e.pack(side='left', fill='x', expand=True)
        e.bind('<Return>', lambda ev: self.analizza())
        ttk.Button(row, text='Incolla', command=self.paste).pack(side='left', padx=(6, 0))
        self.btn_analizza = ttk.Button(row, text='Analizza link', command=self.analizza)
        self.btn_analizza.pack(side='left', padx=(6, 0))

        # --- cosa scaricare dal link
        box = ttk.LabelFrame(f, text='Cosa scaricare dal link')
        box.pack(fill='x', **pad)
        r1 = ttk.Frame(box)
        r1.pack(fill='x', padx=6, pady=2)
        ttk.Radiobutton(r1, text='Solo questo video', variable=self.contenuto,
                        value='single').pack(side='left', padx=4)
        ttk.Radiobutton(r1, text='Tutta la playlist / tutto il canale', variable=self.contenuto,
                        value='all').pack(side='left', padx=12)
        r2 = ttk.Frame(box)
        r2.pack(fill='x', padx=6, pady=(2, 6))
        ttk.Label(r2, text='Sezione canale YouTube:').pack(side='left', padx=4)
        ttk.Combobox(r2, textvariable=self.sezione, state='readonly', width=38,
                     values=list(SEZIONI_CANALE)).pack(side='left', padx=4)
        ttk.Label(r2, text='Massimo video (0 = tutti):').pack(side='left', padx=(16, 4))
        ttk.Spinbox(r2, from_=0, to=100000, increment=10, width=7,
                    textvariable=self.limite).pack(side='left')

        # --- formato
        fbox = ttk.LabelFrame(f, text='Formato')
        fbox.pack(fill='x', **pad)
        r3 = ttk.Frame(fbox)
        r3.pack(fill='x', padx=6, pady=2)
        ttk.Radiobutton(r3, text='Video completo (video + audio)', variable=self.mode,
                        value='full').pack(side='left', padx=4)
        ttk.Radiobutton(r3, text='Solo audio', variable=self.mode,
                        value='audio').pack(side='left', padx=12)
        ttk.Radiobutton(r3, text='Solo video (senza audio)', variable=self.mode,
                        value='video').pack(side='left', padx=12)
        r4 = ttk.Frame(fbox)
        r4.pack(fill='x', padx=6, pady=(2, 6))
        ttk.Label(r4, text='Qualità video:').pack(side='left', padx=4)
        self.cb_qv = ttk.Combobox(r4, textvariable=self.quality, state='readonly', width=11,
                                  values=QUALITA_VIDEO)
        self.cb_qv.pack(side='left', padx=(4, 16))
        ttk.Label(r4, text='Formato audio:').pack(side='left')
        self.cb_fa = ttk.Combobox(r4, textvariable=self.aformat, state='readonly', width=9,
                                  values=FORMATI_AUDIO)
        self.cb_fa.pack(side='left', padx=(4, 16))
        ttk.Label(r4, text='Qualità audio:').pack(side='left')
        self.cb_qa = ttk.Combobox(r4, textvariable=self.abitrate, state='readonly', width=9,
                                  values=QUALITA_AUDIO)
        self.cb_qa.pack(side='left', padx=4)

        # --- elenco video
        lbox = ttk.LabelFrame(f, text='Video trovati (clic su una riga per spuntarla o toglierla)')
        lbox.pack(fill='both', expand=True, **pad)
        tf = ttk.Frame(lbox)
        tf.pack(fill='both', expand=True, padx=6, pady=(4, 2))
        self.tree = ttk.Treeview(tf, columns=('ok', 'n', 'titolo', 'durata'),
                                 show='headings', height=8, selectmode='none')
        for col, txt, w, anc, st in (('ok', '✓', 34, 'center', False),
                                     ('n', 'N.', 50, 'e', False),
                                     ('titolo', 'Titolo', 560, 'w', True),
                                     ('durata', 'Durata', 70, 'e', False)):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor=anc, stretch=st)
        tsb = ttk.Scrollbar(tf, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        tsb.pack(side='right', fill='y')
        self.tree.bind('<Button-1>', self.clic_riga)
        rb = ttk.Frame(lbox)
        rb.pack(fill='x', padx=6, pady=(2, 6))
        ttk.Button(rb, text='Seleziona tutti', command=lambda: self.spunta_tutti(True)).pack(side='left')
        ttk.Button(rb, text='Deseleziona tutti', command=lambda: self.spunta_tutti(False)).pack(side='left', padx=6)
        self.lbl_conta = ttk.Label(rb, text='Premi "Analizza link" per vedere i video, '
                                            'oppure "SCARICA" per scaricare subito.')
        self.lbl_conta.pack(side='left', padx=10)

        # --- opzioni e cartella
        ob = ttk.Frame(f)
        ob.pack(fill='x', **pad)
        ttk.Checkbutton(ob, text='Sottocartella col nome della playlist/canale',
                        variable=self.sottocartella).pack(side='left')
        ttk.Checkbutton(ob, text='Numera i file', variable=self.numera).pack(side='left', padx=12)
        ttk.Checkbutton(ob, text='Salta i video già scaricati', variable=self.salta).pack(side='left')

        fr = ttk.Frame(f)
        fr.pack(fill='x', **pad)
        ttk.Label(fr, text='Cartella:').pack(side='left')
        ttk.Entry(fr, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(fr, text='Sfoglia...', command=self.pick).pack(side='left')
        ttk.Button(fr, text='Apri', command=self.apri_cartella).pack(side='left', padx=(6, 0))

        bb = ttk.Frame(f)
        bb.pack(fill='x', **pad)
        self.btn = ttk.Button(bb, text='SCARICA', command=self.start)
        self.btn.pack(side='left', fill='x', expand=True)
        self.btn_stop = ttk.Button(bb, text='FERMA', command=self.ferma, state='disabled')
        self.btn_stop.pack(side='left', padx=(6, 0))

        self.bar = ttk.Progressbar(f, maximum=100)
        self.bar.pack(fill='x', **pad)
        self.status = ttk.Label(f, text='Pronto')
        self.status.pack(anchor='w', **pad)

        lf = ttk.Frame(f)
        lf.pack(fill='both', **pad)
        self.log = tk.Text(lf, height=6, state='disabled', wrap='word')
        sb = ttk.Scrollbar(lf, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

    def aggiorna_stato_formati(self):
        audio = self.mode.get() == 'audio'
        self.cb_qv.configure(state='disabled' if audio else 'readonly')
        self.cb_fa.configure(state='readonly' if audio else 'disabled')
        self.cb_qa.configure(state='readonly' if audio else 'disabled')

    # ---------------------------------------------------------------- utilità UI
    def paste(self):
        try:
            self.url.set(self.clipboard_get().strip())
        except tk.TclError:
            pass

    def pick(self):
        d = filedialog.askdirectory(initialdir=self.folder.get())
        if d:
            self.folder.set(d)

    def apri_cartella(self):
        d = self.folder.get()
        os.makedirs(d, exist_ok=True)
        try:
            if IS_WIN:
                os.startfile(d)
            elif IS_MAC:
                os.system(f'open "{d}"')
            else:
                os.system(f'xdg-open "{d}"')
        except Exception:
            pass

    def write(self, t):
        self.log.configure(state='normal')
        self.log.insert('end', t + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def analisi_scaduta(self, *a):
        if self._ignora_trace or self.busy:
            return
        if self.items:
            self.mostra_elenco([])
        self.analisi_valida = False

    def mostra_elenco(self, items):
        self.items = items
        self.checked = set(range(len(items)))
        self.tree.delete(*self.tree.get_children())
        for i, it in enumerate(items):
            self.tree.insert('', 'end', iid=str(i),
                             values=('✓', it['num'], it['title'], durata(it.get('duration'))))
        self.aggiorna_conta()

    def aggiorna_conta(self):
        if not self.items:
            self.lbl_conta.config(text='Nessun video in elenco.')
            return
        self.lbl_conta.config(text=f'{len(self.items)} video trovati, {len(self.checked)} selezionati')

    def clic_riga(self, ev):
        if self.busy:
            return 'break'
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return
        i = int(iid)
        if i in self.checked:
            self.checked.discard(i)
            self.tree.set(iid, 'ok', '')
        else:
            self.checked.add(i)
            self.tree.set(iid, 'ok', '✓')
        self.aggiorna_conta()
        return 'break'

    def spunta_tutti(self, si):
        if self.busy:
            return
        self.checked = set(range(len(self.items))) if si else set()
        for iid in self.tree.get_children():
            self.tree.set(iid, 'ok', '✓' if si else '')
        self.aggiorna_conta()

    # ---------------------------------------------------------------- coda messaggi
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
                elif k == 'items':
                    items, tutto = v
                    self._ignora_trace = True
                    if tutto:
                        self.contenuto.set('all')
                    self._ignora_trace = False
                    self.mostra_elenco(items)
                    self.analisi_valida = True
                elif k == 'riga':
                    i, simbolo = v
                    if self.tree.exists(str(i)):
                        self.tree.set(str(i), 'ok', simbolo)
                        self.tree.see(str(i))
                elif k == 'done':
                    self.busy = False
                    self.btn.config(state='normal')
                    self.btn_analizza.config(state='normal')
                    self.btn_stop.config(state='disabled')
                    self.status.config(text=v)
        except queue.Empty:
            pass
        self.after(100, self.poll)

    # ---------------------------------------------------------------- avvio lavori
    def link_effettivo(self):
        u = self.url.get().strip()
        c = url_canale(u, self.sezione.get())
        return (c, True) if c else (u, self.contenuto.get() == 'all')

    def limite_num(self):
        try:
            return max(0, int(self.limite.get()))
        except ValueError:
            return 0

    def avvia(self, scarica):
        if self.busy:
            return
        u = self.url.get().strip()
        if not u:
            messagebox.showwarning(APP, 'Incolla prima un link.')
            return
        selezionati = None
        if scarica and self.analisi_valida:
            selezionati = [self.items[i] for i in sorted(self.checked)]
            if not selezionati:
                messagebox.showwarning(APP, 'Non hai selezionato nessun video nell\'elenco.')
                return
        if scarica:
            try:
                os.makedirs(self.folder.get(), exist_ok=True)
            except OSError as e:
                messagebox.showerror(APP, f'Cartella non valida:\n{e}')
                return
        self.salva_impostazioni()
        self.busy = True
        self.stop_flag.clear()
        self.btn.config(state='disabled')
        self.btn_analizza.config(state='disabled')
        self.btn_stop.config(state='normal')
        self.bar['value'] = 0
        link, tutto = self.link_effettivo()
        cfg = {
            'link': link, 'tutto': tutto, 'limite': self.limite_num(),
            'scarica': scarica, 'selezionati': selezionati,
            'cartella': self.folder.get(), 'sottocartella': self.sottocartella.get(),
            'numera': self.numera.get(), 'salta': self.salta.get(),
            'formato': formato_scelto(self.mode.get(), self.quality.get(),
                                      self.aformat.get(), self.abitrate.get()),
        }
        self.write('--- Avvio: ' + link)
        threading.Thread(target=self.work, args=(cfg,), daemon=True).start()

    def analizza(self):
        self.avvia(scarica=False)

    def start(self):
        self.avvia(scarica=True)

    def ferma(self):
        if self.busy:
            self.stop_flag.set()
            self.q.put(('status', 'Interruzione in corso...'))

    # ---------------------------------------------------------------- analisi link
    def analizza_link(self, link, tutto, limite):
        o = opzioni_base()
        o.update({'extract_flat': 'in_playlist', 'skip_download': True,
                  'noplaylist': not tutto, 'ignoreerrors': True,
                  'logger': QLogger(self.q), 'noprogress': True})
        if limite:
            o['playlistend'] = limite
        risultati, visti = [], set()
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(link, download=False)
            if not info:
                raise RuntimeError('Nessun video trovato a questo link.')
            self.raccogli(y, info, None, risultati, visti, 0, limite, link)
        for n, it in enumerate(risultati, 1):
            it['num'] = n
        return risultati

    def raccogli(self, y, info, gruppo, out, visti, livello, limite, link):
        if self.stop_flag.is_set():
            raise DownloadCancelled('Interrotto')
        tipo = info.get('_type', 'video')
        if tipo in ('playlist', 'multi_video') and info.get('entries') is not None:
            titolo = info.get('title') or info.get('uploader') or info.get('id') or 'Playlist'
            g = gruppo or titolo
            self.q.put(('status', f'Analisi: {titolo}...'))
            for e in info['entries']:
                if limite and len(out) >= limite:
                    return
                if not e:
                    continue
                annidata = (e.get('_type') == 'playlist'
                            or (e.get('ie_key') == 'YoutubeTab' and livello < 2))
                if annidata:
                    sub = e if e.get('entries') is not None else y.extract_info(e.get('url'), download=False)
                    if sub:
                        self.raccogli(y, sub, g, out, visti, livello + 1, limite, link)
                    continue
                url = e.get('webpage_url') or e.get('url') or e.get('original_url')
                if not url or url in visti:
                    continue
                visti.add(url)
                out.append({'url': url, 'title': e.get('title') or url,
                            'duration': e.get('duration'), 'group': g})
        else:
            url = info.get('webpage_url') or info.get('original_url') or link
            if url not in visti:
                visti.add(url)
                out.append({'url': url, 'title': info.get('title') or url,
                            'duration': info.get('duration'), 'group': None})

    # ---------------------------------------------------------------- download
    def hook(self, d):
        if self.stop_flag.is_set():
            raise DownloadCancelled('Interrotto dall\'utente')
        self.scaricato = True
        if d['status'] == 'downloading':
            tot = d.get('total_bytes') or d.get('total_bytes_estimate')
            if tot:
                self.q.put(('pct', d['downloaded_bytes'] * 100 / tot))
            sp = d.get('speed')
            s = self.prefisso
            if tot:
                s += f'  {d.get("downloaded_bytes", 0) * 100 / tot:.0f}%'
            if sp:
                s += f'  ({sp / 1048576:.1f} MB/s)'
            self.q.put(('status', s))
        elif d['status'] == 'finished':
            self.q.put(('pct', 100))
            self.q.put(('status', self.prefisso + '  elaborazione file...'))

    def opzioni_download(self, cfg, cartella, nome):
        o = opzioni_base()
        o.update({
            'outtmpl': os.path.join(cartella, nome),
            'noplaylist': True,
            'logger': QLogger(self.q),
            'progress_hooks': [self.hook],
            'noprogress': True,
            'restrictfilenames': False,
            'windowsfilenames': True,
            'ignoreerrors': True,
            'retries': 5,
            'fragment_retries': 5,
            'concurrent_fragment_downloads': 4,
        })
        if cfg['salta']:
            o['download_archive'] = os.path.join(cfg['cartella'], ARCHIVE_NAME)
        o.update(cfg['formato'])
        return o

    def work(self, cfg):
        try:
            items = cfg['selezionati']
            if items is None:
                self.q.put(('status', 'Analisi del link in corso...'))
                items = self.analizza_link(cfg['link'], cfg['tutto'], cfg['limite'])
                self.q.put(('items', (items, len(items) > 1)))
                self.q.put(('log', f'Trovati {len(items)} video.'))
                if not cfg['scarica']:
                    self.q.put(('done', f'Analisi completata: {len(items)} video trovati. '
                                        'Togli la spunta a quelli che non vuoi e premi SCARICA.'))
                    return
            totale = len(items)
            if not totale:
                self.q.put(('done', 'Nessun video da scaricare.'))
                return
            ok = errori = saltati = 0
            for pos, it in enumerate(items, 1):
                if self.stop_flag.is_set():
                    break
                idx = it['num'] - 1
                self.q.put(('riga', (idx, '⏳')))
                cartella = cfg['cartella']
                if cfg['sottocartella'] and it.get('group') and totale > 1:
                    cartella = os.path.join(cartella, nome_cartella(it['group']))
                nome = '%(title).150B [%(id)s].%(ext)s'
                if cfg['numera'] and totale > 1:
                    nome = f'{it["num"]:03d} - ' + nome
                self.prefisso = f'Video {pos} di {totale}'
                self.scaricato = False
                self.q.put(('pct', 0))
                self.q.put(('status', self.prefisso))
                self.q.put(('log', f'[{pos}/{totale}] {it["title"]}'))
                with yt_dlp.YoutubeDL(self.opzioni_download(cfg, cartella, nome)) as y:
                    rc = y.download([it['url']])
                if rc:
                    errori += 1
                    self.q.put(('riga', (idx, '✗')))
                elif not self.scaricato:
                    saltati += 1
                    self.q.put(('riga', (idx, '=')))
                else:
                    ok += 1
                    self.q.put(('riga', (idx, '✔')))
            gia = f', {saltati} già presenti' if saltati else ''
            if self.stop_flag.is_set():
                msg = f'Interrotto. Scaricati {ok} di {totale}{gia}.'
            elif errori:
                msg = f'Finito: {ok} scaricati{gia}, {errori} con errori (vedi il registro).'
            else:
                msg = f'Completato: {ok} file salvati{gia}.'
            self.q.put(('log', msg + ' Cartella: ' + cfg['cartella']))
            self.q.put(('done', msg))
        except DownloadCancelled:
            self.q.put(('log', 'Operazione interrotta.'))
            self.q.put(('done', 'Interrotto'))
        except Exception as e:
            self.q.put(('log', 'ERRORE: ' + str(e)))
            self.q.put(('done', 'Errore (vedi il registro)'))

    # ---------------------------------------------------------------- impostazioni
    def carica_impostazioni(self):
        try:
            with open(SETTINGS_FILE, encoding='utf-8') as fh:
                return json.load(fh)
        except Exception:
            return {}

    def salva_impostazioni(self):
        cfg = {k: getattr(self, k).get() for k in (
            'sezione', 'mode', 'quality', 'aformat', 'abitrate', 'folder',
            'sottocartella', 'numera', 'salta')}
        try:
            with open(SETTINGS_FILE, 'w', encoding='utf-8') as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def chiudi(self):
        self.stop_flag.set()
        self.salva_impostazioni()
        self.destroy()


if __name__ == '__main__':
    App().mainloop()
