"""The chat window. Same brain as chat.py, just nicer to look at. Opened by GroupGPT.pyw."""
import argparse, ctypes, glob, json, os, queue, re, shutil, subprocess, sys, threading, time, tkinter as tk, urllib.error, urllib.request
from tkinter import filedialog, font as tkfont, messagebox, ttk
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat
from chat import Chat, NAME
from config import QUOTED, EVERYONE, IMITATE, ME, MODEL, OTHERS, TITLE, YEARS, slug

SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
BG, PANEL, FIELD, TEXT, DIM = "#0f1318", "#171c23", "#222a34", "#e8edf2", "#8492a3"
MINE = "#2b6cb0"
WHO = {n: ("#5aa9f0", "#35b5c9", "#e0a83a", "#c77dd8", "#6fc276", "#e07a6a")[i % 6] for i, n in enumerate(dict.fromkeys([ME] + EVERYONE))}
TAG = re.compile(r"\[(?:photo|gif[^\]]*|video|video message|voice message|audio|file|link|forwarded post|sticker[^\]]*)\]")


class Bubble(tk.Canvas):
    """One message with rounded corners. parts = [(text, font, colour), ...]"""
    def __init__(self, parent, parts, fill, k, wrap):
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0)
        self.parts, self.fill, self.k = parts, fill, k; self.draw(wrap)

    def draw(self, wrap):
        self.delete("all"); px, y, w = 13 * self.k, 7 * self.k, 0
        for text, font, col in self.parts:
            x0, _, x1, y1 = self.bbox(self.create_text(px, y, text=text, font=font, fill=col, width=wrap, anchor="nw"))
            y, w = y1 + 1, max(w, x1)
        w, h, r = int(w + px), int(y + 6 * self.k), 15 * self.k
        self.tag_lower(self.create_polygon(r, 0, w-r, 0, w, 0, w, r, w, h-r, w, h, w-r, h, r, h, 0, h, 0, h-r, 0, r, 0, 0, r, 0, smooth=True, fill=self.fill))
        self.configure(width=w, height=h)


class Engine(Chat):
    """Chat that reports to the window instead of printing."""
    def __init__(self, a, out):
        super().__init__(a); self.out = out

    def show(self, line): self.out.put(("line", line))
    def note(self, text): self.out.put(("note", text.strip("()")))


class Window(tk.Tk):
    def __init__(self, a, setup=None):
        super().__init__(); self.setup = setup
        self.title(TITLE); self.configure(bg=BG)
        k = self.winfo_fpixels("1i") / 96              # follow the Windows display scaling
        self.k = k; self.geometry(f"{int(520*k)}x{int(760*k)}"); self.minsize(int(470*k), int(420*k))
        try: self.iconbitmap(os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat.ico"))
        except tk.TclError: pass
        self.f = tkfont.Font(family="Segoe UI", size=11); self.fs = tkfont.Font(family="Segoe UI", size=9)
        self.fb = tkfont.Font(family="Segoe UI Semibold", size=10); self.fi = tkfont.Font(family="Segoe UI", size=10, slant="italic")
        self.q, self.busy, self.last, self.width, self.listing = queue.Queue(), False, None, 0, False
        self.c = Engine(a, self.q)
        self.build(); self.protocol("WM_DELETE_WINDOW", lambda: (self.remember(), self.destroy())); self.pick(self.c.who or "Anyone"); self.after(40, self.poll)
        self.note("This is AI. It makes things up, so nothing here is a real quote.")

    # ---------------------------------------------------------------- layout
    def button(self, parent, text, cmd, **kw):
        o = dict(text=text, command=cmd, font=self.fb, bg=FIELD, fg=TEXT, activebackground="#2e3946", activeforeground=TEXT,
                 disabledforeground="#566270", bd=0, relief="flat", padx=int(12*self.k), pady=int(5*self.k), cursor="hand2")
        return tk.Button(parent, **{**o, **kw})

    def build(self):
        p = int(10 * self.k)
        top = tk.Frame(self, bg=PANEL, padx=p, pady=p); top.pack(fill="x")
        solo = len(OTHERS) == 1                              # a one-on-one chat needs no "who answers"
        tk.Label(top, text=OTHERS[0] if solo else "Who answers", font=self.fb if solo else self.fs, bg=PANEL, fg=TEXT if solo else DIM).pack(side="left", padx=(0, p))
        self.tabs = {}
        self.answers = tk.StringVar()
        if len(OTHERS) > 3: self.menu(top, self.answers, [*OTHERS, "Anyone"], self.pick).pack(side="left")
        for name in () if solo or len(OTHERS) > 3 else (*OTHERS, "Anyone"):
            b = self.button(top, name, lambda n=name: self.pick(n)); b.pack(side="left", padx=(0, 4)); self.tabs[name] = b
        self.more = self.button(top, "Options", self.toggle, bg=PANEL, fg=DIM); self.more.pack(side="right")
        self.button(top, "Chats", self.history, bg=PANEL, fg=DIM).pack(side="right")

        self.opts = tk.Frame(self, bg=PANEL, padx=p); self.opts.columnconfigure(1, weight=1)
        self.scene, self.year, self.temp = tk.StringVar(value=self.c.scene), tk.StringVar(value=self.c.year), tk.DoubleVar(value=self.c.temp)
        self.me, self.tries = tk.StringVar(value=self.c.me), tk.IntVar(value=self.c.tries)
        for r, (label, w) in enumerate((
                ("Scene", lambda f: self.entry(f, self.scene)),
                ("Year", lambda f: self.menu(f, self.year, YEARS[::-1])),
                ("You are", lambda f: self.menu(f, self.me, list(dict.fromkeys([ME] + IMITATE)))),
                ("Randomness", lambda f: tk.Scale(f, variable=self.temp, from_=0.3, to=1.4, resolution=0.05, orient="horizontal", bg=PANEL,
                                                  fg=TEXT, troughcolor=FIELD, highlightthickness=0, bd=0, font=self.fs, activebackground=MINE)),
                ("Best of", lambda f: tk.Scale(f, variable=self.tries, from_=1, to=10, orient="horizontal", bg=PANEL,
                                               fg=TEXT, troughcolor=FIELD, highlightthickness=0, bd=0, font=self.fs, activebackground=MINE)))):
            tk.Label(self.opts, text=label, font=self.fs, bg=PANEL, fg=DIM).grid(row=r, column=0, sticky="w", padx=(0, p), pady=3)
            w(self.opts).grid(row=r, column=1, sticky="ew", pady=3)
        row = tk.Frame(self.opts, bg=PANEL); row.grid(row=5, column=1, sticky="w", pady=(4, p))
        self.button(row, "Try last answer again", self.redo).pack(side="left", padx=(0, 6)); self.button(row, "New chat", self.reset).pack(side="left")
        if self.setup: self.button(row, "Chats and training...", lambda: (self.remember(), self.destroy(), self.setup())).pack(side="left", padx=6)

        bottom = tk.Frame(self, bg=PANEL, padx=p, pady=p); bottom.pack(side="bottom", fill="x")
        self.auto = self.button(bottom, "Let them talk", self.toggle_auto); self.auto.pack(side="right", padx=(6, 0))
        self.send_b = self.button(bottom, "Send", self.send, bg=MINE, activebackground="#3a7fc8"); self.send_b.pack(side="right", padx=(6, 0))
        self.msg = tk.StringVar(); self.box = self.entry(bottom, self.msg); self.box.pack(side="left", fill="x", expand=True, ipady=int(6*self.k))
        self.box.bind("<Return>", lambda e: self.send()); self.box.focus_set()
        self.typing = tk.Label(self, text="", font=self.fs, bg=BG, fg=DIM, anchor="w", padx=int(16*self.k)); self.typing.pack(side="bottom", fill="x")

        mid = tk.Frame(self, bg=BG); mid.pack(fill="both", expand=True); self.mid = mid
        self.cv = tk.Canvas(mid, bg=BG, highlightthickness=0)
        st = ttk.Style(self); st.theme_use("clam")
        st.layout("Slim.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Slim.Vertical.TScrollbar", troughcolor=BG, background="#2e3946", bordercolor=BG, lightcolor="#2e3946", darkcolor="#2e3946", relief="flat", width=int(8*self.k))
        st.map("Slim.Vertical.TScrollbar", background=[("disabled", BG), ("active", "#435162")], lightcolor=[("disabled", BG)], darkcolor=[("disabled", BG)])
        sb = ttk.Scrollbar(mid, command=self.cv.yview, style="Slim.Vertical.TScrollbar"); sb.pack(side="right", fill="y"); self.cv.pack(side="left", fill="both", expand=True)
        self.feed = tk.Frame(self.cv, bg=BG); self.win = self.cv.create_window(0, 0, anchor="nw", window=self.feed)
        self.cv.configure(yscrollcommand=sb.set)
        self.feed.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", self.resize)
        self.bind_all("<MouseWheel>", lambda e: self.feed.winfo_height() > self.cv.winfo_height() and self.cv.yview_scroll(int(-e.delta / 60), "units"))

    def entry(self, parent, var):
        return tk.Entry(parent, textvariable=var, font=self.f, bg=FIELD, fg=TEXT, insertbackground=TEXT, bd=0, relief="flat",
                        highlightthickness=1, highlightbackground=FIELD, highlightcolor=MINE)

    def menu(self, parent, var, values, command=None):
        m = tk.OptionMenu(parent, var, *values, command=command)
        m.configure(font=self.fs, bg=FIELD, fg=TEXT, activebackground="#2e3946", activeforeground=TEXT, bd=0, highlightthickness=0, anchor="w")
        m["menu"].configure(bg=FIELD, fg=TEXT, font=self.fs, bd=0); return m

    def toggle(self):
        if self.opts.winfo_ismapped(): self.opts.pack_forget()
        else: self.opts.pack(fill="x", before=self.mid)

    def wrap(self):
        return int(max(self.cv.winfo_width(), 300) * 0.68)

    def resize(self, e):
        self.cv.itemconfigure(self.win, width=e.width)
        if e.width != self.width:                        # only a new width changes the line breaks
            self.width = e.width
            for row in self.feed.winfo_children():
                for b in row.winfo_children():
                    if isinstance(b, Bubble): b.draw(self.wrap())
        self.after_idle(self.cv.yview_moveto, 1.0)

    # ---------------------------------------------------------------- messages
    def bubble(self, line):
        m = NAME.match(line); who, text = m.group(1), line[m.end():].strip(); mine = who == self.c.me
        q = QUOTED.match(line); pad = int(12 * self.k); same = self.last == who; only = TAG.fullmatch(text); parts = []
        if not same and not mine: parts.append((who, self.fb, WHO[who]))
        if q: parts.append((f"\u21a9 {q.group(2)}: {q.group(3)}", self.fs, "#c3d5ea" if mine else DIM))
        parts.append((only.group()[1:-1], self.fi, "#c3d5ea" if mine else DIM) if only else (text, self.f, TEXT))
        row = tk.Frame(self.feed, bg=BG); row.pack(fill="x", padx=pad, pady=(3 if same else 12, 0))
        Bubble(row, parts, MINE if mine else FIELD, self.k, self.wrap()).pack(side="right" if mine else "left")
        self.last = who; self.trim()

    def note(self, text):
        l = tk.Label(self.feed, text=text, font=self.fs, bg=BG, fg=DIM, wraplength=int(420 * self.k), justify="center"); l.pack(pady=10)
        self.last = None; self.trim()

    def trim(self):
        for w in self.feed.winfo_children()[:-400]: w.destroy()
        self.update_idletasks(); self.cv.yview_moveto(1.0)

    # ---------------------------------------------------------------- actions
    def pick(self, name):
        if len(OTHERS) == 1 and self.c.me == ME: name = OTHERS[0]
        self.c.who = None if name == "Anyone" else name; self.answers.set(name)
        for n, b in self.tabs.items():
            b.configure(bg=MINE if n == name else FIELD)

    def history(self):
        """List of saved chats, shown in place of the conversation. Click one to carry on with it."""
        if self.busy: return
        if self.listing: self.redraw(); return
        for w in self.feed.winfo_children(): w.destroy()
        self.listing, p = True, int(12 * self.k)
        bar = tk.Frame(self.feed, bg=BG); bar.pack(fill="x", padx=p, pady=(p, 4))
        self.button(bar, "New chat", self.reset, bg=MINE).pack(side="left")
        self.button(bar, "Open file...", self.open_file).pack(side="left", padx=6)
        self.button(bar, "Open folder", self.folder).pack(side="left")
        self.button(bar, "Back", self.redraw).pack(side="right")
        shown = 0
        for path in sorted(glob.glob(os.path.join(chat.CHATS, "*.txt")), key=os.path.getmtime, reverse=True)[:100]:
            try:
                with open(path, encoding="utf-8") as f: said = [l.strip() for l in f if NAME.match(l)]
                when = time.strftime("%b %d, %I:%M %p", time.localtime(os.path.getmtime(path)))
                name = os.path.splitext(os.path.basename(path))[0]
            except (OSError, ValueError): continue
            if not said: continue
            title = said[0].split(": ", 1)[-1] if re.fullmatch(r"\d{4}-\d\d-\d\d_\d{6}", name) else name; title = title[:48] + ("..." if len(title) > 48 else "")
            row = tk.Frame(self.feed, bg=FIELD); row.pack(fill="x", padx=p, pady=3); shown += 1
            self.button(row, "Delete", lambda x=path, t=title: self.delete(x, t), font=self.fs, fg=DIM).pack(side="right", fill="y")
            self.button(row, f"{title}\n{when}  \u00b7  {len(said)} messages", lambda x=path: self.open_chat(x), font=self.fs, anchor="w",
                        justify="left", pady=int(8 * self.k)).pack(side="left", fill="x", expand=True)
        if not shown: tk.Label(self.feed, text="No saved chats yet.", font=self.fs, bg=BG, fg=DIM).pack(pady=20)
        self.update_idletasks(); self.cv.yview_moveto(0)

    def delete(self, path, title):
        if not messagebox.askyesno("Delete this chat?", f"\u201c{title}\u201d goes to the Recycle Bin.", parent=self): return
        try: recycle(path)
        except OSError as e: messagebox.showerror("Couldn't delete it", str(e), parent=self); return
        if self.c.file and os.path.abspath(self.c.file) == os.path.abspath(path): self.c.lines = []      # it was the open one
        self.listing = False; self.history()

    def open_file(self):
        """Open a chat saved anywhere. It is copied into the chats folder, so the original never changes."""
        path = filedialog.askopenfilename(parent=self, title="Open a saved chat", filetypes=[("Chats", "*.txt"), ("All files", "*.*")])
        if path: self.bring_in(path)

    def bring_in(self, path):
        try:
            with open(path, encoding="utf-8") as f: ok = any(NAME.match(l) for l in f)
            if not ok: raise ValueError("there are no messages in it")
            if os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(chat.CHATS):
                os.makedirs(chat.CHATS, exist_ok=True); base, ext = os.path.splitext(os.path.basename(path)); new, n = base + ext, 2
                while os.path.exists(os.path.join(chat.CHATS, new)): new, n = f"{base} ({n}){ext}", n + 1
                path = shutil.copyfile(path, os.path.join(chat.CHATS, new))
        except (OSError, ValueError) as e: self.redraw(); self.note(f"Couldn't open that file: {e}"); return
        self.open_chat(path)

    def open_chat(self, path):
        try: self.c.load(path)
        except (OSError, AttributeError) as e: self.redraw(); self.note(f"Couldn't open that chat: {e}"); return
        self.me.set(self.c.me); self.redraw()

    def folder(self):
        os.makedirs(chat.CHATS, exist_ok=True); os.startfile(chat.CHATS)

    def remember(self):
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f: json.dump(dict(temp=round(self.temp.get(), 2), year=self.year.get(), tries=self.tries.get()), f)
        except OSError: pass

    def settings(self):
        if self.listing: self.redraw()
        self.remember()
        self.c.scene, self.c.year, self.c.temp, self.c.me = self.scene.get().strip(), self.year.get(), self.temp.get(), self.me.get()
        self.c.tries = self.tries.get()
        if self.c.who == self.c.me:
            self.pick("Anyone")

    def work(self, job, label):
        if self.busy: return
        self.busy, self.c.stop = True, False
        self.typing.configure(text=label); self.send_b.configure(state="disabled"); self.auto.configure(text="Stop")

        def run():
            try:
                start_ollama(self.c.a.url); job()
            except urllib.error.HTTPError as e:
                self.q.put(("note", "Ollama doesn't have the model any more. Options, Chats and training..., then Train again puts it back." if e.code == 404 else "Ollama said: " + e.read().decode(errors="replace")[:200]))
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                self.q.put(("note", "Can't reach Ollama. Open the Ollama app and try again."))
            except Exception as e:
                self.q.put(("note", f"Something went wrong: {e}"))
            self.q.put(("done", ""))
        threading.Thread(target=run, daemon=True).start()

    def send(self):
        t = " ".join(self.msg.get().split())
        if not t or self.busy: return
        self.settings(); self.msg.set("")
        line = f"{self.c.me}: {t}"; self.c.add(line, show=False); self.bubble(line)
        self.work(self.c.answer, f"{self.c.who or 'Someone'} is typing...")

    def toggle_auto(self):
        if self.busy:
            self.c.stop = True; self.typing.configure(text="Stopping..."); return
        if self.msg.get().strip():                       # whatever is typed becomes the opening line
            self.settings(); line = f"{self.c.me}: {' '.join(self.msg.get().split())}"; self.msg.set("")
            self.c.add(line, show=False); self.bubble(line)
        if not self.c.lines:
            self.note("Type an opening line first, then press Let them talk."); return
        self.settings(); self.work(lambda: self.c.auto(40), "They're talking...")

    def redo(self):
        if self.busy: return
        while self.c.lines and NAME.match(self.c.lines[-1]).group(1) != self.c.me: self.c.lines.pop()
        if not self.c.lines: return
        self.redraw(); self.settings(); self.work(self.c.answer, "Trying again...")

    def reset(self):
        if not self.busy: self.c.lines = []; self.redraw()

    def redraw(self):
        for w in self.feed.winfo_children(): w.destroy()
        self.last, self.listing = None, False
        for l in self.c.lines: self.bubble(l)

    def poll(self):
        try:
            while True:
                kind, x = self.q.get_nowait()
                if kind == "line": self.bubble(x)
                elif kind == "note": self.note(x[:1].upper() + x[1:])
                else:
                    self.busy = False; self.typing.configure(text=""); self.send_b.configure(state="normal"); self.auto.configure(text="Let them talk")
        except queue.Empty:
            pass
        self.after(40, self.poll)


def recycle(path):
    """Move a file to the Recycle Bin."""
    class Op(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", ctypes.c_uint), ("source", ctypes.c_wchar_p), ("to", ctypes.c_wchar_p), ("flags", ctypes.c_ushort),
                    ("aborted", ctypes.c_int), ("names", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    op = Op(None, 3, os.path.abspath(path) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400, 0, None, None)      # delete, allow undo, no extra questions
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.aborted or os.path.exists(path): raise OSError(f"Windows refused (code {code})")


def start_ollama(url):
    """Start Ollama quietly if it isn't running."""
    def up():
        try: urllib.request.urlopen(url + "/api/version", timeout=2).close(); return True
        except urllib.error.HTTPError: return True
        except OSError: return False
    exe = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    if up() or not os.path.exists(exe) or not url.endswith(":11434"): return
    subprocess.Popen([exe, "serve"], creationflags=0x08000000, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if up(): return
        time.sleep(0.5)


def main(setup=None):
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=MODEL); p.add_argument("--url", default="http://127.0.0.1:11434")
    a, _ = p.parse_known_args(); a.who, a.scene, a.year, a.temp, a.tries = slug(OTHERS[0]), "", YEARS[-1], 0.8, 6
    try:
        with open(SETTINGS, encoding="utf-8") as f: old = json.load(f)
        a.temp = min(1.4, max(0.3, float(old["temp"])))
        if str(old["year"]) in YEARS: a.year = str(old["year"])
        a.tries = min(10, max(1, int(old.get("tries", 6))))
    except (OSError, ValueError, KeyError, TypeError): pass
    Window(a, setup).mainloop()


if __name__ == "__main__":
    main()
