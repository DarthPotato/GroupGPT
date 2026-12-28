"""What all the windows share: colours, buttons, message bubbles, settings."""
import ctypes, json, os, queue, threading, tkinter as tk
from tkinter import font as tkfont, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
BG, PANEL, FIELD, TEXT, DIM = "#0f1318", "#171c23", "#222a34", "#e8edf2", "#8492a3"
MINE = BLUE = "#2b6cb0"
GOOD, WARN, BAD = "#6fc276", "#e0a83a", "#e07a6a"


def settings(path=None):
    try:
        with open(path or SETTINGS, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def remember(path=None, **new):
    try:
        old = settings(path)
        with open(path or SETTINGS, "w", encoding="utf-8") as f: json.dump({**old, **new}, f, ensure_ascii=False)
    except OSError: pass


def recycle(path):
    """Move a file to the Recycle Bin."""
    class Op(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", ctypes.c_uint), ("source", ctypes.c_wchar_p), ("to", ctypes.c_wchar_p), ("flags", ctypes.c_ushort),
                    ("aborted", ctypes.c_int), ("names", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    op = Op(None, 3, os.path.abspath(path) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400, 0, None, None)      # delete, allow undo, no extra questions
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.aborted or os.path.exists(path): raise OSError(f"Windows refused (code {code})")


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


class Base(tk.Tk):
    """An empty window in our style. open_window(what) opens another of our windows in its place."""
    def __init__(self, title, width, height, least=(470, 420), go=None):
        super().__init__(); self.switch = go
        self.title(title); self.configure(bg=BG)
        k = self.k = self.winfo_fpixels("1i") / 96          # follow the Windows display scaling
        self.geometry(f"{int(width*k)}x{int(height*k)}{os.environ.pop('GROUPGPT_AT', '')}"); self.minsize(int(least[0]*k), int(least[1]*k))
        try: self.iconbitmap(os.path.join(HERE, "chat.ico"))
        except tk.TclError: pass
        self.f, self.fs = tkfont.Font(family="Segoe UI", size=11), tkfont.Font(family="Segoe UI", size=9)
        self.fb, self.fh = tkfont.Font(family="Segoe UI Semibold", size=10), tkfont.Font(family="Segoe UI Semibold", size=13)
        self.fi = tkfont.Font(family="Segoe UI", size=10, slant="italic")
        self.q, self.last, self.width = queue.Queue(), None, 0
        st = self.style = ttk.Style(self); st.theme_use("clam")
        st.layout("Slim.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Slim.Vertical.TScrollbar", troughcolor=BG, background="#2e3946", bordercolor=BG, lightcolor="#2e3946", darkcolor="#2e3946", relief="flat", gripcount=0, width=int(8*k))
        st.map("Slim.Vertical.TScrollbar", background=[("disabled", BG), ("active", "#435162")], lightcolor=[("disabled", BG)], darkcolor=[("disabled", BG)])

    def open_window(self, what):
        os.environ["GROUPGPT_AT"] = f"+{self.winfo_x()}+{self.winfo_y()}"      # the next window opens in the same spot
        self.destroy(); self.switch(what)

    def back(self, job, then):
        """Run something slow without freezing the window. then(result or exception) runs back in the window."""
        def run():
            try: r = job()
            except Exception as e: r = e
            self.q.put(("call", lambda: then(r)))
        threading.Thread(target=run, daemon=True).start()

    # ---------------------------------------------------------------- pieces
    def button(self, parent, text, cmd, **kw):
        o = dict(text=text, command=cmd, font=self.fb, bg=FIELD, fg=TEXT, activebackground="#2e3946", activeforeground=TEXT,
                 disabledforeground="#566270", bd=0, relief="flat", padx=int(12*self.k), pady=int(5*self.k), cursor="hand2")
        return tk.Button(parent, **{**o, **kw})

    def label(self, parent, text="", **kw):
        return tk.Label(parent, **{**dict(text=text, font=self.fs, bg=parent["bg"], fg=DIM, anchor="w", justify="left"), **kw})

    def entry(self, parent, var):
        return tk.Entry(parent, textvariable=var, font=self.f, bg=FIELD, fg=TEXT, insertbackground=TEXT, bd=0, relief="flat",
                        highlightthickness=1, highlightbackground=FIELD, highlightcolor=MINE)

    def menu(self, parent, var, values, command=None):
        m = tk.OptionMenu(parent, var, *values, command=command)
        m.configure(font=self.fs, bg=FIELD, fg=TEXT, activebackground="#2e3946", activeforeground=TEXT, bd=0, highlightthickness=0, anchor="w")
        m["menu"].configure(bg=FIELD, fg=TEXT, font=self.fs, bd=0); return m

    def slider(self, parent, var, low, high, step=1):
        return tk.Scale(parent, variable=var, from_=low, to=high, resolution=step, orient="horizontal", bg=PANEL, fg=TEXT, troughcolor=FIELD, highlightthickness=0, bd=0, font=self.fs, activebackground=MINE)

    # ---------------------------------------------------------------- a scrolling list of messages
    def make_feed(self):
        mid = self.mid = tk.Frame(self, bg=BG); mid.pack(fill="both", expand=True); self.cv = tk.Canvas(mid, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(mid, command=self.cv.yview, style="Slim.Vertical.TScrollbar"); sb.pack(side="right", fill="y"); self.cv.pack(side="left", fill="both", expand=True)
        self.feed = tk.Frame(self.cv, bg=BG); self.win = self.cv.create_window(0, 0, anchor="nw", window=self.feed)
        self.cv.configure(yscrollcommand=sb.set)
        self.feed.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", self.resize)
        self.bind_all("<MouseWheel>", lambda e: self.feed.winfo_height() > self.cv.winfo_height() and self.cv.yview_scroll(int(-e.delta / 60), "units"))

    def wrap(self): return int(max(self.cv.winfo_width(), 300) * 0.68)

    def resize(self, e):
        self.cv.itemconfigure(self.win, width=e.width)
        if e.width != self.width:                        # only a new width changes the line breaks
            self.width = e.width
            for row in self.feed.winfo_children():
                for b in row.winfo_children():
                    if isinstance(b, Bubble): b.draw(self.wrap())
        self.after_idle(self.cv.yview_moveto, 1.0)

    def note(self, text):
        l = tk.Label(self.feed, text=text, font=self.fs, bg=BG, fg=DIM, wraplength=int(420 * self.k), justify="center"); l.pack(pady=10)
        self.last = None; self.trim()

    def trim(self):
        for w in self.feed.winfo_children()[:-400]: w.destroy()
        self.update_idletasks(); self.cv.yview_moveto(1.0)
