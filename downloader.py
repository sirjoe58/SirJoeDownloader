import os, sys, threading, queue, re
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import yt_dlp

APP = "SirJoe Downloader"


def ffmpeg_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return base if os.path.exists(os.path.join(base, "ffmpeg.exe")) else None


class QLogger:
    def __init__(self, q): self.q = q
    def debug(self, m):
        if m.startswith("[debug]"): return
        self.q.put(("log", m))
    def info(self, m): self.q.put(("log", m))
    def warning(self, m): self.q.put(("log", "Attenzione: " + m))
    def error(self, m): self.q.put(("log", "ERRORE: " + m))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP)
        self.geometry("720x540")
        self.minsize(640, 480)
        self.q = queue.Queue()
        self.busy = False

        self.url = tk.StringVar()
        self.mode = tk.StringVar(value="full")
        self.quality = tk.StringVar(value="Migliore")
        self.aformat = tk.StringVar(value="mp3")
        self.folder = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
        self.playlist = tk.BooleanVar(value=False)

        pad = {"padx": 10, "pady": 4}
        f = ttk.Frame(self); f.pack(fill="both", expand=True, padx=8, pady=8)

        ttk.Label(f, text="Link (YouTube, Facebook, Instagram, TikTok, X, Vimeo...):").pack(anchor="w", **pad)
        row = ttk.Frame(f); row.pack(fill="x", **pad)
        e = ttk.Entry(row, textvariable=self.url); e.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Incolla", command=self.paste).pack(side="left", padx=(6, 0))

        box = ttk.LabelFrame(f, text="Cosa vuoi scaricare"); box.pack(fill="x", **pad)
        ttk.Radiobutton(box, text="Video completo (video + audio)", variable=self.mode, value="full").pack(anchor="w", padx=10, pady=2)
        ttk.Radiobutton(box, text="Solo audio", variable=self.mode, value="audio").pack(anchor="w", padx=10, pady=2)
        ttk.Radiobutton(box, text="Solo video (senza audio)", variable=self.mode, value="video").pack(anchor="w", padx=10, pady=2)

        opt = ttk.Frame(f); opt.pack(fill="x", **pad)
        ttk.Label(opt, text="Qualità video:").pack(side="left")
        ttk.Combobox(opt, textvariable=self.quality, state="readonly", width=10,
                     values=["Migliore", "1080p", "720p", "480p", "360p"]).pack(side="left", padx=(4, 16))
        ttk.Label(opt, text="Formato audio:").pack(side="left")
        ttk.Combobox(opt, textvariable=self.aformat, state="readonly", width=6,
                     values=["mp3", "m4a", "opus", "wav"]).pack(side="left", padx=4)
        ttk.Checkbutton(opt, text="Scarica tutta la playlist", variable=self.playlist).pack(side="left", padx=16)

        fr = ttk.Frame(f); fr.pack(fill="x", **pad)
        ttk.Label(fr, text="Cartella:").pack(side="left")
        ttk.Entry(fr, textvariable=self.folder).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(fr, text="Sfoglia...", command=self.pick).pack(side="left")

        self.btn = ttk.Button(f, text="SCARICA", command=self.start); self.btn.pack(fill="x", **pad)
        self.bar = ttk.Progressbar(f, maximum=100); self.bar.pack(fill="x", **pad)
        self.status = ttk.Label(f, text="Pronto"); self.status.pack(anchor="w", **pad)

        lf = ttk.Frame(f); lf.pack(fill="both", expand=True, **pad)
        self.log = tk.Text(lf, height=8, state="disabled", wrap="word")
        sb = ttk.Scrollbar(lf, command=self.log.yview); self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")

        self.after(100, self.poll)

    def paste(self):
        try: self.url.set(self.clipboard_get().strip())
        except tk.TclError: pass

    def pick(self):
        d = filedialog.askdirectory(initialdir=self.folder.get())
        if d: self.folder.set(d)

    def write(self, t):
        self.log.configure(state="normal"); self.log.insert("end", t + "\n")
        self.log.see("end"); self.log.configure(state="disabled")

    def poll(self):
        try:
            while True:
                k, v = self.q.get_nowait()
                if k == "log": self.write(re.sub(r"\x1b\[[0-9;]*m", "", v))
                elif k == "pct": self.bar["value"] = v
                elif k == "status": self.status.config(text=v)
                elif k == "done":
                    self.busy = False; self.btn.config(state="normal")
                    self.status.config(text=v)
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def options(self):
        mode, qual = self.mode.get(), self.quality.get()
        h = None if qual == "Migliore" else qual.replace("p", "")
        hf = f"[height<={h}]" if h else ""
        o = {
            "outtmpl": os.path.join(self.folder.get(), "%(title).150B [%(id)s].%(ext)s"),
            "noplaylist": not self.playlist.get(),
            "logger": QLogger(self.q),
            "progress_hooks": [self.hook],
            "restrictfilenames": False,
            "windowsfilenames": True,
            "ignoreerrors": False,
            "retries": 5,
        }
        fd = ffmpeg_dir()
        if fd: o["ffmpeg_location"] = fd
        if mode == "full":
            o["format"] = (f"bestvideo[ext=mp4]{hf}+bestaudio[ext=m4a]/bestvideo{hf}+bestaudio/best{hf}/best")
            o["merge_output_format"] = "mp4"
        elif mode == "video":
            o["format"] = f"bestvideo[ext=mp4]{hf}/bestvideo{hf}/best{hf}/best"
        else:
            o["format"] = "bestaudio/best"
            o["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                    "preferredcodec": self.aformat.get(),
                                    "preferredquality": "192"}]
        return o

    def hook(self, d):
        if d["status"] == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate")
            if tot:
                self.q.put(("pct", d["downloaded_bytes"] * 100 / tot))
            sp = d.get("speed")
            s = f"Download in corso... {d.get('downloaded_bytes', 0) * 100 / tot:.0f}%" if tot else "Download in corso..."
            if sp: s += f"  ({sp / 1048576:.1f} MB/s)"
            self.q.put(("status", s))
        elif d["status"] == "finished":
            self.q.put(("pct", 100)); self.q.put(("status", "Elaborazione file..."))

    def start(self):
        if self.busy: return
        u = self.url.get().strip()
        if not u:
            messagebox.showwarning(APP, "Incolla prima un link."); return
        os.makedirs(self.folder.get(), exist_ok=True)
        self.busy = True; self.btn.config(state="disabled"); self.bar["value"] = 0
        self.write("--- Avvio: " + u)
        threading.Thread(target=self.work, args=(u, self.options()), daemon=True).start()

    def work(self, u, o):
        try:
            with yt_dlp.YoutubeDL(o) as y:
                y.download([u])
            self.q.put(("log", "Completato. File salvato in: " + self.folder.get()))
            self.q.put(("done", "Completato"))
        except Exception as e:
            self.q.put(("log", "ERRORE: " + str(e)))
            self.q.put(("done", "Errore (vedi il registro)"))


if __name__ == "__main__":
    App().mainloop()
