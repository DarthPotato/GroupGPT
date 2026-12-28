"""The chat window. Same brain as chat.py, just nicer to look at. Opened by GroupGPT.pyw."""
import argparse, glob, json, os, queue, re, shutil, sys, threading, time, tkinter as tk, urllib.error
from tkinter import filedialog, messagebox
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat
from chat import Chat, NAME
import run, ui
from ui import BG, DIM, FIELD, MINE, PANEL, TEXT, Bubble, recycle
from config import QUOTED, EVERYONE, IMITATE, ME, MODEL, OTHERS, TITLE, YEARS, slug

SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
WHO = {n: ("#5aa9f0", "#35b5c9", "#e0a83a", "#c77dd8", "#6fc276", "#e07a6a")[i % 6] for i, n in enumerate(dict.fromkeys([ME] + EVERYONE))}
TAG = re.compile(r"\[(?:photo|gif[^\]]*|video|video message|voice message|audio|file|link|forwarded post|sticker[^\]]*)\]")


class Engine(Chat):
    """Chat that reports to the window instead of printing."""
    def __init__(self, a, out):
        super().__init__(a); self.out = out

    def show(self, line): self.out.put(("line", line))
    def note(self, text): self.out.put(("note", text.strip("()")))


class Window(ui.Base):
    def __init__(self, a, go=None):
        super().__init__(TITLE, 520, 760, go=go)
        self.busy, self.listing = False, False
        self.c = Engine(a, self.q)
        self.build(); self.protocol("WM_DELETE_WINDOW", lambda: (self.remember(), self.destroy())); self.pick(self.c.who or "Anyone"); self.after(40, self.poll)
        self.note("This is AI. It makes things up, so nothing here is a real quote.")

    # ---------------------------------------------------------------- layout
    def build(self):
        p = int(10 * self.k)
        top = tk.Frame(self, bg=PANEL, padx=p, pady=p); top.pack(fill="x")
        if self.switch: self.button(top, "Home", lambda: (self.remember(), self.open_window("home")), bg=PANEL, fg=DIM).pack(side="left", padx=(0, 4))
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
        if self.switch: self.button(row, "Add chats or train again", lambda: (self.remember(), self.open_window("setup"))).pack(side="left", padx=6)

        bottom = tk.Frame(self, bg=PANEL, padx=p, pady=p); bottom.pack(side="bottom", fill="x")
        self.auto = self.button(bottom, "Let them talk", self.toggle_auto); self.auto.pack(side="right", padx=(6, 0))
        self.send_b = self.button(bottom, "Send", self.send, bg=MINE, activebackground="#3a7fc8"); self.send_b.pack(side="right", padx=(6, 0))
        self.msg = tk.StringVar(); self.box = self.entry(bottom, self.msg); self.box.pack(side="left", fill="x", expand=True, ipady=int(6*self.k))
        self.box.bind("<Return>", lambda e: self.send()); self.box.focus_set()
        self.typing = tk.Label(self, text="", font=self.fs, bg=BG, fg=DIM, anchor="w", padx=int(16*self.k)); self.typing.pack(side="bottom", fill="x")

        self.make_feed()

    def toggle(self):
        if self.opts.winfo_ismapped(): self.opts.pack_forget()
        else: self.opts.pack(fill="x", before=self.mid)

    def bubble(self, line):
        m = NAME.match(line); who, text = m.group(1), line[m.end():].strip(); mine = who == self.c.me
        q = QUOTED.match(line); pad = int(12 * self.k); same = self.last == who; only = TAG.fullmatch(text); parts = []
        if not same and not mine: parts.append((who, self.fb, WHO[who]))
        if q: parts.append((f"\u21a9 {q.group(2)}: {q.group(3)}", self.fs, "#c3d5ea" if mine else DIM))
        parts.append((only.group()[1:-1], self.fi, "#c3d5ea" if mine else DIM) if only else (text, self.f, TEXT))
        row = tk.Frame(self.feed, bg=BG); row.pack(fill="x", padx=pad, pady=(3 if same else 12, 0))
        Bubble(row, parts, MINE if mine else FIELD, self.k, self.wrap()).pack(side="right" if mine else "left")
        self.last = who; self.trim()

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

    def remember(self): ui.remember(SETTINGS, temp=round(self.temp.get(), 2), year=self.year.get(), tries=self.tries.get())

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

        def reply():
            try:
                run.start_ollama(self.c.a.url); job()
            except urllib.error.HTTPError as e:
                self.q.put(("note", "Ollama doesn't have the model any more. Options, Add chats or train again, then the Train button puts it back." if e.code == 404 else "Ollama said: " + e.read().decode(errors="replace")[:200]))
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                self.q.put(("note", "Can't reach Ollama. Open the Ollama app and try again."))
            except Exception as e:
                self.q.put(("note", f"Something went wrong: {e}"))
            self.q.put(("done", ""))
        threading.Thread(target=reply, daemon=True).start()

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


def main(go=None):
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=MODEL); p.add_argument("--url", default="http://127.0.0.1:11434")
    a, _ = p.parse_known_args(); a.who, a.scene, a.year, a.temp, a.tries = slug(OTHERS[0]), "", YEARS[-1], 0.8, 6
    try:
        with open(SETTINGS, encoding="utf-8") as f: old = json.load(f)
        a.temp = min(1.4, max(0.3, float(old["temp"])))
        if str(old["year"]) in YEARS: a.year = str(old["year"])
        a.tries = min(10, max(1, int(old.get("tries", 6))))
    except (OSError, ValueError, KeyError, TypeError): pass
    Window(a, go).mainloop()


if __name__ == "__main__":
    main()
