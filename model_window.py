"""Chat window for any model in Ollama."""
import os, shutil, threading, time, tkinter as tk, urllib.error
from tkinter import filedialog, messagebox
import model_chat, run, ui
from ui import BG, BLUE, DIM, FIELD, MINE, PANEL, TEXT, Bubble

SHOW = 6000                                              # letters shown per message, so a giant paste can't freeze the window
MEMORY = {"Short": 4096, "Normal": 8192, "Long": 16384}


class ModelWindow(ui.Base):
    def __init__(self, go):
        super().__init__("GroupGPT", 620, 780, go=go)
        self.c, self.busy, self.listing, self.known = model_chat.ModelChat(), False, False, {}
        self.build(); self.protocol("WM_DELETE_WINDOW", self.close); self.after(40, self.poll); self.look()

    def build(self):
        old, p = ui.settings(), int(10 * self.k)
        top = tk.Frame(self, bg=PANEL, padx=p, pady=p); top.pack(fill="x")
        self.button(top, "Home", lambda: self.leave("home"), bg=PANEL, fg=DIM).pack(side="left")
        self.model = tk.StringVar(value=old.get("model", "")); self.pick = self.menu(top, self.model, [""]); self.pick.pack(side="left", padx=p)
        self.button(top, "Options", self.toggle, bg=PANEL, fg=DIM).pack(side="right"); self.button(top, "Chats", self.history, bg=PANEL, fg=DIM).pack(side="right")
        self.button(top, "New chat", self.new, bg=PANEL, fg=DIM).pack(side="right")

        self.opts = tk.Frame(self, bg=PANEL, padx=p); self.opts.columnconfigure(1, weight=1)
        self.system, self.temp = tk.StringVar(), tk.DoubleVar(value=old.get("model_temp", 0.8)); self.memory = tk.StringVar(value=old.get("memory") if old.get("memory") in MEMORY else "Normal")
        self.think = tk.BooleanVar(value=old.get("think", False))
        for r, (name, w) in enumerate((("Instructions", self.entry(self.opts, self.system)), ("Randomness", self.slider(self.opts, self.temp, 0, 1.5, 0.05)),
                                       ("Memory", self.menu(self.opts, self.memory, list(MEMORY))))):
            self.label(self.opts, name).grid(row=r, column=0, sticky="w", padx=(0, p), pady=3); w.grid(row=r, column=1, sticky="ew", pady=3)
        self.label(self.opts, "Instructions tell the model how to act, like \"answer in one sentence\". More memory needs more graphics memory.", wraplength=int(480*self.k)).grid(row=3, column=1, sticky="w")
        row = tk.Frame(self.opts, bg=PANEL); row.grid(row=4, column=1, sticky="w", pady=(4, p)); self.button(row, "Try last answer again", self.redo).pack(side="left", padx=(0, 8))
        self.thinks = tk.Checkbutton(row, text="Think before answering (slower)", variable=self.think, font=self.fs, bg=PANEL, fg=TEXT, selectcolor=FIELD, activebackground=PANEL, activeforeground=TEXT, bd=0, highlightthickness=0)

        bottom = tk.Frame(self, bg=PANEL, padx=p, pady=p); bottom.pack(side="bottom", fill="x")
        self.send_b = self.button(bottom, "Send", self.send, bg=MINE, activebackground="#3a7fc8"); self.send_b.pack(side="right", anchor="s", padx=(6, 0))
        self.box = tk.Text(bottom, height=1, width=10, wrap="word", font=self.f, bg=FIELD, fg=TEXT, insertbackground=TEXT, bd=0, highlightthickness=1, highlightbackground=FIELD, highlightcolor=MINE, padx=6, pady=int(6*self.k), undo=True)
        self.box.pack(side="left", fill="x", expand=True); self.box.focus_set()
        self.box.bind("<Return>", self.enter); self.box.bind("<KeyRelease>", lambda e: self.grow())
        self.typing = self.label(self, "", bg=BG, padx=int(16*self.k)); self.typing.pack(side="bottom", fill="x")
        self.make_feed(); self.about()

    def about(self): self.note("Pick a model above and say something. Right-click a message to copy it.")

    def grow(self):
        lines = self.box.count("1.0", "end", "displaylines"); n = (lines[0] if isinstance(lines, tuple) else lines) or 1; self.box.configure(height=max(1, min(7, n)))

    def enter(self, e):
        if e.state & 1: return                           # Shift+Enter makes a new line
        self.send(); return "break"

    # ---------------------------------------------------------------- models
    def look(self):
        def job(): run.start_ollama(); return model_chat.models()
        self.back(job, self.found)

    def found(self, r):
        if isinstance(r, Exception) or not r:
            self.note("Can't reach Ollama. Open the Ollama app, then press New chat." if isinstance(r, Exception) else "There are no models in Ollama yet. Download one in the Ollama app first."); return
        self.known = r; m = self.pick["menu"]; m.delete(0, "end")
        for name in r: m.add_command(label=name, command=lambda n=name: self.choose(n))
        self.choose(self.model.get() if self.model.get() in r else next(iter(r)))

    def choose(self, name):
        self.model.set(name)
        if self.known.get(name): self.thinks.pack(side="left")
        else: self.thinks.pack_forget()

    # ---------------------------------------------------------------- messages
    def bubble(self, m):
        mine, text = m["role"] == "user", m["content"]; shown = text[:SHOW]
        if len(text) > SHOW: shown += f"\n\n({len(text)-SHOW:,} more letters. Right-click to copy all of it.)"
        if m["role"] == "system": self.note(shown); return None
        row = tk.Frame(self.feed, bg=BG); row.pack(fill="x", padx=int(12*self.k), pady=(8, 0)); b = Bubble(row, [(shown, self.f, TEXT)], MINE if mine else FIELD, self.k, self.wrap())
        b.pack(side="right" if mine else "left"); b.full = text; b.bind("<Button-3>", lambda e: self.copy(e, b)); self.trim(); return b

    def wrap(self): return int(max(self.cv.winfo_width(), 300) * 0.78)

    def copy(self, e, b):
        m = tk.Menu(self, tearoff=0, bg=FIELD, fg=TEXT, font=self.fs, bd=0); m.add_command(label="Copy", command=lambda: (self.clipboard_clear(), self.clipboard_append(b.full))); m.tk_popup(e.x_root, e.y_root)

    def redraw(self):
        for w in self.feed.winfo_children(): w.destroy()
        self.listing = False
        if not self.c.messages: self.about()
        for m in self.c.messages[-200:]: self.bubble(m)

    def settle(self):
        c = self.c; c.model, c.system, c.temp, c.ctx, c.think = self.model.get(), self.system.get().strip(), round(self.temp.get(), 2), MEMORY[self.memory.get()], self.think.get()
        ui.remember(model=c.model, model_temp=c.temp, memory=self.memory.get(), think=c.think)

    def send(self):
        if self.busy: self.c.stop = True; self.typing.configure(text="Stopping..."); return
        text = self.box.get("1.0", "end").strip()
        if not text: return
        if not self.known: self.look(); return
        if self.listing: self.redraw()
        if not self.c.messages: self.redraw(); [w.destroy() for w in self.feed.winfo_children()]
        self.box.delete("1.0", "end"); self.grow(); self.settle(); self.c.add("user", text); self.bubble(self.c.messages[-1]); self.work()

    def work(self):
        self.busy, self.c.stop, self.live, self.fresh, self.t0 = True, False, None, None, time.time()
        self.send_b.configure(text="Stop", bg=FIELD); self.doing = "Getting the model ready..."
        def job():
            try: self.c.answer(lambda text: setattr(self, "fresh", text), self.known.get(self.c.model, False), lambda: self.q.put(("state", "Thinking...")))
            except urllib.error.HTTPError as e: self.q.put(("note", "Ollama said: " + e.read().decode(errors="replace")[:200]))
            except (urllib.error.URLError, ConnectionError, TimeoutError): self.q.put(("note", "Ollama stopped answering. Open the Ollama app and try again."))
            except Exception as e: self.q.put(("note", f"Something went wrong: {e}"))
            self.q.put(("done", ""))
        threading.Thread(target=job, daemon=True).start()

    def draw_live(self):
        """Show what has been written so far. Called from poll, so fast models don't redraw hundreds of times a second."""
        text, self.fresh = self.fresh, None
        if text is None: return
        if self.live is None: self.typing.configure(text="Writing..."); self.live = self.bubble(dict(role="assistant", content=text)); return
        low = self.cv.yview()[1] > 0.98; self.live.full = text; self.live.parts = [(text[:SHOW], self.f, TEXT)]; self.live.draw(self.wrap())
        if low: self.update_idletasks(); self.cv.yview_moveto(1.0)      # don't pull somebody down who scrolled up to read

    def redo(self):
        if self.busy or not self.c.messages: return
        while self.c.messages and self.c.messages[-1]["role"] != "user": self.c.messages.pop()
        if self.c.messages: self.settle(); self.c.save(); self.redraw(); self.work()

    # ---------------------------------------------------------------- saved chats
    def new(self):
        if self.busy: return
        self.c.new(); self.redraw(); self.box.focus_set()
        if not self.known: self.look()

    def history(self):
        if self.busy: return
        if self.listing: self.redraw(); return
        for w in self.feed.winfo_children(): w.destroy()
        self.listing, p = True, int(12 * self.k); bar = tk.Frame(self.feed, bg=BG); bar.pack(fill="x", padx=p, pady=(p, 4))
        self.button(bar, "Bring in chats from Ollama", self.bring_in, bg=BLUE).pack(side="left"); self.button(bar, "Open file...", self.open_file).pack(side="left", padx=6)
        self.button(bar, "Open folder", self.folder).pack(side="left"); self.button(bar, "Back", self.redraw).pack(side="right")
        found = model_chat.saved()
        for path, title, model, at in found[:150]:
            row = tk.Frame(self.feed, bg=FIELD); row.pack(fill="x", padx=p, pady=3)
            self.button(row, "Delete", lambda x=path, t=title: self.delete(x, t), font=self.fs, fg=DIM).pack(side="right", fill="y")
            self.button(row, f"{title}\n{time.strftime('%b %d %Y, %I:%M %p', time.localtime(at))}  \u00b7  {model}", lambda x=path: self.open_chat(x), font=self.fs, anchor="w", justify="left", pady=int(8*self.k)).pack(side="left", fill="x", expand=True)
        if not found: self.label(self.feed, "No saved chats yet.", bg=BG).pack(pady=20)
        self.update_idletasks(); self.cv.yview_moveto(0)

    def bring_in(self):
        self.typing.configure(text="Reading the Ollama app's chats...")
        def then(r):
            self.typing.configure(text=""); self.listing = False; self.history()
            messagebox.showinfo("Chats from Ollama", str(r) if isinstance(r, Exception) else f"{r} chat{'s' if r != 1 else ''} brought in. The Ollama app keeps its own copy." if r else "There was nothing new to bring in.", parent=self)
        self.back(model_chat.from_ollama_app, then)

    def open_file(self):
        path = filedialog.askopenfilename(parent=self, title="Open a saved chat", filetypes=[("Chats", "*.jsonl"), ("All files", "*.*")])
        if path: self.open_other(path)

    def open_other(self, path):
        try:
            model_chat.ModelChat().load(path); inside = os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(model_chat.CHATS))
            if not inside:                               # work on a copy, the original never changes
                os.makedirs(model_chat.CHATS, exist_ok=True); base, n = os.path.splitext(os.path.basename(path))[0], 1
                while os.path.exists(new := os.path.join(model_chat.CHATS, base + (f" ({n})" if n > 1 else "") + ".jsonl")): n += 1
                path = shutil.copyfile(path, new)
        except (OSError, ValueError, KeyError, TypeError, AttributeError): messagebox.showerror("Couldn't open that", "That file isn't a chat saved by this app.", parent=self); return
        self.open_chat(path)

    def open_chat(self, path):
        try: model = self.c.load(path)
        except (OSError, ValueError, KeyError, TypeError) as e: messagebox.showerror("Couldn't open that chat", str(e), parent=self); return
        self.system.set(self.c.system)
        if model in self.known: self.choose(model)
        self.redraw(); self.update_idletasks(); self.cv.yview_moveto(1.0)

    def delete(self, path, title):
        if not messagebox.askyesno("Delete this chat?", f"\u201c{title}\u201d goes to the Recycle Bin.", parent=self): return
        try: ui.recycle(path)
        except OSError as e: messagebox.showerror("Couldn't delete it", str(e), parent=self); return
        if self.c.file and os.path.abspath(self.c.file) == os.path.abspath(path): self.c.new()
        self.listing = False; self.history()

    def folder(self): os.makedirs(model_chat.CHATS, exist_ok=True); os.startfile(model_chat.CHATS)

    def toggle(self):
        if self.opts.winfo_ismapped(): self.opts.pack_forget()
        else: self.opts.pack(fill="x", before=self.mid)

    def leave(self, what): self.c.stop = True; self.settle(); self.open_window(what)

    def close(self): self.c.stop = True; self.settle(); self.destroy()

    def poll(self):
        try:
            while True:
                kind, x = self.q.get_nowait()
                if kind == "call": x()
                elif kind == "state": self.doing = x
                elif kind == "note": self.draw_live(); self.note(x)
                else: self.draw_live(); self.busy = False; self.typing.configure(text=""); self.send_b.configure(text="Send", bg=MINE)
        except ui.queue.Empty: pass
        if self.busy:
            self.draw_live(); s = int(time.time() - self.t0)
            if self.live is None and not self.c.stop: self.typing.configure(text=self.doing + (f" {s} s" if s > 2 else ""))
        self.after(60, self.poll)
