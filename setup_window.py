"""The setup window: add chats, say who is who, train. It runs run.py in the background and shows how far it is."""
import json, os, queue, re, subprocess, sys, threading, time, tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
import people, run

BG, PANEL, FIELD, TEXT, DIM = "#0f1318", "#171c23", "#222a34", "#e8edf2", "#8492a3"
BLUE, GOOD, WARN, BAD = "#2b6cb0", "#6fc276", "#e0a83a", "#e07a6a"
LOG = os.path.join(run.HERE, "setup-log.txt")
HELP = """Telegram (the desktop app, not the phone):
Open the chat, click the three dots, Export chat history. Set the format to JSON. You can leave photos and videos off.

Discord:
Use DiscordChatExporter and pick JSON. Using it with your own account's token is against Discord's rules and could get the account banned. A bot in a server you run is the allowed way.

You can add several chats, from both apps."""
# what run.py prints -> what people read, and how far along that is
# what went wrong, in words that say what to do
TROUBLE = [(r"out of memory|CUDA error", "The graphics card ran out of memory. Close games, browsers and other programs, then press the button again."),
           (r"No space left|not enough space|Errno 28", "The disk is full. Free some space, then press the button again."),
           (r"Connection|getaddrinfo|timed out|Max retries|HTTPError|URLError|SSLError|LocalEntryNotFound", "The download failed. Check your internet, then press the button again. It continues where it stopped."),
           (r"could not connect to ollama|ollama.*(refused|not running)", "Ollama didn't answer. Open the Ollama app, then press the button again.")]
STAGES = [("Checking this PC", "Checking this PC", 0), ("Building the training set", "Reading your chats", 1), ("Installing the training software", "Installing the training software", 2),
          ("Getting the model converter", "Installing the training software", 2), ("Downloading", "Downloading the base model", 3), ("Training", "Training", 4),
          ("Building the finished model", "Building your model", 5), ("Adding it to Ollama", "Adding it to Ollama", 6)]


class Setup(tk.Tk):
    def __init__(self, chat=None):
        super().__init__()
        self.chat, self.proc, self.q, self.rows, self.result = chat, None, queue.Queue(), [], ""
        self.adding, self.turn, self.reviewed, self.facts = False, 0, None, {}
        self.title("GroupGPT"); self.configure(bg=BG); k = self.k = self.winfo_fpixels("1i") / 96
        self.geometry(f"{int(640*k)}x{int(780*k)}"); self.minsize(int(560*k), int(520*k))
        try: self.iconbitmap(os.path.join(run.HERE, "chat.ico"))
        except tk.TclError: pass
        self.f, self.fs = tkfont.Font(family="Segoe UI", size=11), tkfont.Font(family="Segoe UI", size=9)
        self.fb, self.fh = tkfont.Font(family="Segoe UI Semibold", size=10), tkfont.Font(family="Segoe UI Semibold", size=13)
        self.build(); self.protocol("WM_DELETE_WINDOW", self.close); self.reload(); self.look(); self.after(80, self.poll)

    # ---------------------------------------------------------------- layout
    def button(self, parent, text, cmd, **kw):
        return tk.Button(parent, **{**dict(text=text, command=cmd, font=self.fb, bg=FIELD, fg=TEXT, activebackground="#2e3946", activeforeground=TEXT,
                         disabledforeground="#566270", bd=0, relief="flat", padx=int(12*self.k), pady=int(5*self.k), cursor="hand2"), **kw})

    def label(self, parent, text="", **kw):
        return tk.Label(parent, **{**dict(text=text, font=self.fs, bg=parent["bg"], fg=DIM, anchor="w", justify="left"), **kw})

    def part(self, title, hint):
        p = int(16 * self.k); box = tk.Frame(self.page, bg=BG); box.pack(fill="x", padx=p, pady=(p, 0))
        self.label(box, title, font=self.fh, fg=TEXT).pack(fill="x"); self.label(box, hint, wraplength=int(580*self.k)).pack(fill="x", pady=(0, 6))
        return box

    def build(self):
        k, p = self.k, int(12 * self.k)
        bottom = tk.Frame(self, bg=PANEL, padx=p, pady=p); bottom.pack(side="bottom", fill="x")
        self.stage = self.label(bottom, "", fg=TEXT, font=self.fb); self.stage.pack(fill="x")
        st = ttk.Style(self); st.theme_use("clam")
        st.configure("G.Horizontal.TProgressbar", troughcolor=FIELD, background=BLUE, bordercolor=FIELD, lightcolor=BLUE, darkcolor=BLUE, thickness=int(8*k))
        self.bar = ttk.Progressbar(bottom, style="G.Horizontal.TProgressbar", maximum=100)
        self.detail = self.label(bottom, "", wraplength=int(600*k)); self.detail.pack(fill="x", pady=(2, 6))
        line = tk.Frame(bottom, bg=PANEL); line.pack(fill="x")
        self.go = self.button(line, "Train", self.train, bg=BLUE, activebackground="#3a7fc8"); self.go.pack(side="right")
        self.talk = self.button(line, "Start chatting", self.open_chat)
        self.see = self.button(line, "See what it learns", lambda: os.startfile(os.path.join(run.HERE, "dataset", "preview.txt")))
        self.free = self.button(line, "Free up space", self.clean); self.free.pack(side="left")
        self.button(line, "Show log", self.show_log).pack(side="left", padx=6)

        mid = tk.Frame(self, bg=BG); mid.pack(fill="both", expand=True); cv = self.cv = tk.Canvas(mid, bg=BG, highlightthickness=0)
        st.layout("Slim.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Slim.Vertical.TScrollbar", troughcolor=BG, background="#2e3946", bordercolor=BG, lightcolor="#2e3946", darkcolor="#2e3946", relief="flat", width=int(8*k))
        st.map("Slim.Vertical.TScrollbar", background=[("disabled", BG), ("active", "#435162")], lightcolor=[("disabled", BG)], darkcolor=[("disabled", BG)])
        sb = ttk.Scrollbar(mid, command=cv.yview, style="Slim.Vertical.TScrollbar"); sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        self.page = tk.Frame(cv, bg=BG); w = cv.create_window(0, 0, anchor="nw", window=self.page); cv.configure(yscrollcommand=sb.set)
        self.page.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all"))); cv.bind("<Configure>", lambda e: cv.itemconfigure(w, width=e.width))
        self.bind_all("<MouseWheel>", lambda e: self.page.winfo_height() > cv.winfo_height() and cv.yview_scroll(int(-e.delta / 60), "units"))

        box = self.part("1. Add your chats", "One-on-one or group, from Telegram or Discord. They stay on this PC.")
        line = tk.Frame(box, bg=BG); line.pack(fill="x")
        self.adders = [self.button(line, "Add files...", self.add_files), self.button(line, "Add a folder...", self.add_folder)]
        for b in self.adders: b.pack(side="left", padx=(0, 6))
        self.button(line, "How do I export a chat?", lambda: messagebox.showinfo("Exporting a chat", HELP, parent=self), bg=BG, fg=DIM).pack(side="left")
        self.chats = tk.Frame(box, bg=BG); self.chats.pack(fill="x", pady=(6, 0))

        box = self.part("2. Who is who", "Give the same person the same name on every line to merge their accounts. Untick anyone the model shouldn't "
                        "imitate: it still reads their messages, so the replies make sense.")
        self.who = tk.Frame(box, bg=BG); self.who.pack(fill="x"); self.who.columnconfigure(0, weight=1)
        self.thin = self.label(box, "", fg=WARN, wraplength=int(580*k)); self.thin.pack(fill="x")

        box = self.part("3. Ask them", "The model will talk like them, using messages they sent privately.")
        self.fine = tk.BooleanVar(); self.tick(box, "Everyone I ticked is OK with this", self.fine, self.update_go).pack(anchor="w")

        box = self.part("4. This PC", "Training takes a while. You can stop any time and carry on later.")
        self.pc = tk.Frame(box, bg=BG); self.pc.pack(fill="x", pady=(0, int(16*k)))

    def tick(self, parent, text, var, cmd=None):
        return tk.Checkbutton(parent, text=text, variable=var, command=cmd, font=self.f if text else self.fs, bg=BG, fg=TEXT, selectcolor=FIELD, activebackground=BG, activeforeground=TEXT, bd=0, highlightthickness=0, cursor="hand2")

    # ---------------------------------------------------------------- 1. chats
    def back(self, job, then):
        """Run something slow without freezing the window."""
        def go():
            try: r = job()
            except Exception as e: r = e
            self.q.put(("call", lambda: then(r)))
        threading.Thread(target=go, daemon=True).start()

    def add_files(self):
        self.add(filedialog.askopenfilenames(parent=self, title="Chat exports", filetypes=[("Chat exports", "*.json"), ("All files", "*.*")]))

    def add_folder(self):
        p = filedialog.askdirectory(parent=self, title="A folder with chat exports in it"); self.add([p] if p else [])

    def add(self, paths):
        if not paths or self.proc or self.adding: return
        self.keep(); self.adding = True; self.update_go(); self.stage.configure(text="Adding your chats...")
        self.back(lambda: people.add(paths, run.EXPORTS), self.added)

    def added(self, r):
        self.adding = False; self.stage.configure(text="")
        if isinstance(r, Exception): messagebox.showerror("Couldn't add that", str(r), parent=self)
        elif r[1]: messagebox.showwarning("Some files were skipped", "\n".join(r[1][:12]), parent=self)
        self.reload()

    def drop(self, path):
        if self.proc or self.adding: return
        if messagebox.askyesno("Remove this chat?", "It is removed from GroupGPT. The file you added it from isn't touched.", parent=self):
            self.keep(); os.remove(path); self.reload()

    def reload(self):
        def job():
            chats = []
            for f in people.files(run.EXPORTS):
                try: app, name, _, kind, ms = people.read_chat(f); chats.append((f, app, name, kind, len(ms)))
                except (ValueError, OSError): continue
            return chats, people.senders(run.EXPORTS)
        self.turn += 1; mine = self.turn                 # an older, slower answer must not replace a newer one
        self.back(job, lambda r: self.show(r) if mine == self.turn else None)

    def show(self, r):
        if isinstance(r, Exception): self.stage.configure(text=f"Couldn't read the chats: {r}"); return
        chats, found = r
        for w in [*self.chats.winfo_children(), *self.who.winfo_children()]: w.destroy()
        for f, app, name, kind, n in chats:
            row = tk.Frame(self.chats, bg=FIELD, padx=int(10*self.k), pady=int(5*self.k)); row.pack(fill="x", pady=2)
            self.label(row, str(name)[:44], font=self.f, fg=TEXT).pack(side="left"); self.label(row, f"  {app} {kind}, {n:,} messages").pack(side="left")
            self.button(row, "Remove", lambda x=f: self.drop(x), bg=FIELD, fg=DIM, pady=0).pack(side="right")
        try:
            with open(run.CONFIG, encoding="utf-8") as f: c = json.load(f)
        except (OSError, ValueError): c = {}
        try:
            with open(run.CONFIG + ".draft", encoding="utf-8") as f: draft = json.load(f)
        except (OSError, ValueError): draft = {}
        known = {i: n for n, ids in c.get("people", {}).items() for i in ids}; self.me = tk.StringVar(value=draft.get("me", next((i for i, n in known.items() if n == c.get("you")), "")))
        self.rows = []
        if not found: self.label(self.who, "Add a chat first.").grid(sticky="w"); self.update_go(); return
        for col, t in enumerate(("Account", "Name", "Imitate", "This is me")): self.label(self.who, t).grid(row=0, column=col, sticky="w", padx=(0, int(12*self.k)))
        used = set()
        for r, (i, (name, app, n)) in enumerate(list(found.items())[:60], 1):
            d = draft.get("rows", {}).get(i); called = d[0] if d else known.get(i)
            if not called:                               # two accounts in one app are probably two people, even with the same name
                called, x = people.suggest(name), 2
                while (app, called) in used: called, x = f"{people.suggest(name)} {x}", x + 1
            used.add((app, called))
            learn = d[1] if d else called in c["imitate"] if i in known else n >= 1000
            nv, lv = tk.StringVar(value=called), tk.BooleanVar(value=learn); self.rows.append((i, nv, lv, n))
            self.label(self.who, f"{name[:26]}  ({app}, {n:,})", fg=TEXT).grid(row=r, column=0, sticky="w", pady=2)
            e = tk.Entry(self.who, textvariable=nv, width=16, font=self.f, bg=FIELD, fg=TEXT, insertbackground=TEXT, bd=0, highlightthickness=1, highlightbackground=FIELD, highlightcolor=BLUE)
            e.grid(row=r, column=1, sticky="w", padx=(0, int(12*self.k)), pady=2); e.bind("<KeyRelease>", lambda _: self.update_go())
            self.tick(self.who, "", lv, self.changed).grid(row=r, column=2)
            tk.Radiobutton(self.who, variable=self.me, value=i, command=self.update_go, bg=BG, selectcolor=FIELD, activebackground=BG, fg=TEXT, activeforeground=TEXT, bd=0, highlightthickness=0, cursor="hand2").grid(row=r, column=3)
        if len(found) > 60: self.label(self.who, f"{len(found)-60} more people who wrote less aren't listed. The model reads them but doesn't imitate them.").grid(row=99, column=0, columnspan=4, sticky="w")
        self.update_go()

    # ---------------------------------------------------------------- 2. people
    def changed(self): self.reviewed = None; self.fine.set(False); self.update_go()

    def keep(self):
        """Remember half-filled names while chats are added or removed."""
        if self.rows:
            with open(run.CONFIG + ".draft", "w", encoding="utf-8") as f: json.dump(dict(me=self.me.get(), rows={i: [n.get(), l.get()] for i, n, l, _ in self.rows}), f, ensure_ascii=False)

    def answers(self):
        """-> (me, people, imitate, what is still missing)"""
        who, count, learn = {}, {}, {}; self.thin.configure(text="")
        if self.adding: return None, {}, [], "One moment..."
        for i, nv, lv, n in self.rows:
            name = " ".join(nv.get().split())
            if not people.valid(name): return None, {}, [], f'"{name or "(empty)"}" can\'t be used as a name. Letters and numbers work.'
            name = next((x for x in who if x.lower() == name.lower()), name)
            if learn.get(name, lv.get()) != lv.get(): return None, {}, [], f"{name} is on several lines. Tick all of them or none."
            who.setdefault(name, []).append(i); count[name] = count.get(name, 0) + n; learn[name] = lv.get()
        me = next((n for n, ids in who.items() if self.rows and self.me.get() in ids), None); pick = sorted((n for n in who if learn[n]), key=lambda n: -count[n])
        if not self.rows: return None, {}, [], "Add a chat to start."
        if not me: return None, who, pick, "Pick which one is you."
        if not [n for n in pick if n != me]: return me, who, pick, "Tick at least one person besides you."
        thin = [n for n in pick if count[n] < 5000]
        if thin: self.thin.configure(text=f"Under 5,000 messages, so expect a weak imitation: {', '.join(thin)}.")
        return me, who, pick, "" if self.fine.get() else "Tick step 3 when they've said yes."

    # ---------------------------------------------------------------- 4. this PC
    def look(self): self.back(run.checks, self.looked)

    def looked(self, r):
        for w in self.pc.winfo_children(): w.destroy()
        self.bad = isinstance(r, Exception) or any(s == "bad" for s, _, _ in r)
        for s, name, text in [("bad", "Check", str(r))] if isinstance(r, Exception) else r:
            row = tk.Frame(self.pc, bg=BG); row.pack(fill="x")
            self.label(row, dict(ok="\u2713", warn="!", bad="\u2717")[s], fg=dict(ok=GOOD, warn=WARN, bad=BAD)[s], font=self.fb, width=2).pack(side="left"); self.label(row, f"{name}: {text}", fg=DIM if s == "ok" else TEXT).pack(side="left")
        if self.bad:
            row = tk.Frame(self.pc, bg=BG); row.pack(anchor="w", pady=4)
            if not run.ollama(): self.button(row, "Install Ollama", self.get_ollama, bg=BLUE).pack(side="left", padx=(0, 6))
            self.button(row, "Check again", self.look).pack(side="left")
        self.update_go()

    def get_ollama(self):
        if self.proc or self.adding or not messagebox.askyesno("Install Ollama?", "Ollama is the free program that runs your model. This downloads it from ollama.com (over 1 GB) and installs it.", parent=self): return
        self.adding = True; self.stage.configure(text="Downloading Ollama..."); self.bar.configure(mode="determinate", value=0); self.bar.pack(fill="x", pady=4, after=self.stage); shown = [0]
        def progress(share):
            if int(share * 100) > shown[0]:
                shown[0] = int(share * 100); self.q.put(("call", lambda x=shown[0]: (self.bar.configure(value=x), self.stage.configure(text="Installing Ollama..." if x == 100 else "Downloading Ollama..."))))
        def then(r):
            self.adding = False; self.bar.pack_forget(); self.stage.configure(text="")
            if isinstance(r, Exception): messagebox.showerror("Couldn't install Ollama", f"{r}\n\nYou can also get it yourself from ollama.com.", parent=self)
            self.look()
        self.back(lambda: run.get_ollama(progress), then)

    def update_go(self):
        if self.proc: return
        _, _, _, missing = self.answers(); trained = os.path.exists(run.READY); half = os.path.exists(os.path.join(run.RUN, "state.pt")) and not os.path.exists(os.path.join(run.RUN, "finished"))
        if getattr(self, "bad", True) and not missing: missing = "This PC can't train yet, see step 4."
        self.go.configure(text="Start training" if self.reviewed else "Continue training" if half else "Train again" if trained else "Train", state="disabled" if missing else "normal", bg=FIELD if missing else BLUE)
        if self.reviewed: self.see.pack(side="right", padx=6)
        else: self.see.pack_forget()
        self.detail.configure(text=missing or self.result)
        if trained and self.chat: self.talk.pack(side="right", padx=6)
        else: self.talk.pack_forget()

    # ---------------------------------------------------------------- training
    def command(self, *args):
        exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
        return [exe if os.path.exists(exe) else sys.executable, "-u", os.path.join(run.HERE, "run.py"), *args, "--yes"]

    def train(self):
        if self.proc: return self.stop()
        me, who, pick, missing = self.answers()
        if missing: return
        people.save(run.CONFIG, me, who, pick)
        if os.path.exists(run.CONFIG + ".draft"): os.remove(run.CONFIG + ".draft")
        same = os.path.exists(run.READY) and os.path.exists(os.path.join(run.RUN, "finished")) and run.note(os.path.join(run.RUN, "made_from.txt")) == run.fingerprint()
        if same and not messagebox.askyesno("Train again?", "Nothing has changed since the last training, so the result will be about the same. Train again anyway?", parent=self): return
        now = run.fingerprint(); ready = run.note(os.path.join(run.HERE, "dataset", "made_from.txt")) == now
        if self.reviewed == now or ready and run.note(os.path.join(run.RUN, "made_from.txt")) == now and not same: self.start("all")      # looked at already, or carrying on
        elif same: self.start("retrain")
        else: self.start("data")                         # quick first part, then a look at the result before the long part

    def start(self, *args):
        self.result, self.last, self.stopping, self.doing, self.facts = "", [], False, args[0], {}; self.see.pack_forget()
        self.proc = subprocess.Popen(self.command(*args), cwd=run.HERE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=run.HIDE, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
        for b in (*self.adders, self.free): b.configure(state="disabled")
        self.talk.pack_forget(); self.go.configure(text="Stop", state="normal", bg=FIELD); self.stage.configure(text="Starting..."); self.detail.configure(text="")
        self.bar.configure(mode="indeterminate"); self.bar.pack(fill="x", pady=4, after=self.stage); self.bar.start(15)
        threading.Thread(target=self.listen, args=(self.proc,), daemon=True).start()

    def listen(self, proc):
        def write(text):                                 # a problem with the log must never stop the training
            try:
                with open(LOG, "a", encoding="utf-8") as f: f.write(text + "\n")
            except OSError: pass
        write(time.strftime("\n----- %Y-%m-%d %H:%M:%S")); part = b""
        try:
            while True:
                chunk = proc.stdout.read1(4096); *lines, part = re.split(rb"[\r\n]+", part + chunk) if chunk else (part, b"")
                for l in lines:
                    l = l.decode("utf-8", "replace").strip()
                    if l and not re.search(r"\d+%\|", l): write(l)                       # no progress bars in the log
                    if l: self.q.put(("out", l))
                if not chunk: break
        finally: self.q.put(("end", proc.wait()))

    def heard(self, l):
        if l.startswith("==="):
            for start, text, n in STAGES:
                if l[4:].startswith(start): self.stage.configure(text=f"{text} (step {max(n, 1)} of 6)"); self.detail.configure(text=""); self.percent(None)
            return
        if m := re.search(r"update (\d+)/(\d+) .*about ([\d.]+) h left", l):
            left = float(m.group(3)) * 60; self.percent(100 * int(m.group(1)) / int(m.group(2))); self.detail.configure(text=f"About {left:.0f} minutes left, often less" if left < 90 else f"About {left/60:.1f} hours left, often less")
        elif m := re.search(r"(\d+)%\|.*?\| *([\d.]+[kMG]?B?/[\d.]+[kMG]?B?)", l): self.percent(int(m.group(1))); self.detail.configure(text=m.group(2) if "G" in m.group(2) or "M" in m.group(2) else "")
        elif m := re.match(r"(messages|private things removed): (\d+)", l): self.facts[m.group(1)] = int(m.group(2))
        if not re.search(r"\d+%\|", l): self.last = [*self.last[-40:], l]

    def percent(self, x):
        if x is None: self.bar.configure(mode="indeterminate"); self.bar.start(15)
        else: self.bar.stop(); self.bar.configure(mode="determinate", value=x)

    def stop(self):
        if messagebox.askyesno("Stop training?", "You can continue later from the last save, which is at most about 10 minutes old.", parent=self): self.kill()

    def kill(self):
        if self.proc: self.stopping = True; subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=run.HIDE)

    def ended(self, code):
        self.proc = None; self.bar.stop(); self.bar.pack_forget(); self.go.configure(bg=BLUE)
        for b in (*self.adders, self.free): b.configure(state="normal")
        freed = next((l for l in self.last if l.startswith("Freed")), "")
        if self.stopping: self.stage.configure(text="Stopped"); self.result = "Press the button to carry on."
        elif code: self.stage.configure(text="That didn't work"); self.result = next((l for l in reversed(self.last) if l.startswith(("Only", "Can't", "Training didn't"))), None) or next((say for rx, say in TROUBLE if any(re.search(rx, l, re.I) for l in self.last)), "Pressing the button again picks up where it stopped. If it keeps happening, Show log has the details.")
        elif self.doing == "data":
            self.reviewed = run.fingerprint(); self.stage.configure(text=f"{self.facts.get('messages', 0):,} messages are ready, {self.facts.get('private things removed', 0):,} private things were taken out")
            self.result = "The filter misses things, so have a look at what it learns first. Then start the training, which takes an hour or more."
        else: self.reviewed = None; self.stage.configure(text=freed.split(".")[0] if freed else "Your model is ready"); self.result = "" if freed else "Keep it to yourself: it can repeat things people really said."
        self.look()
        if not code and not freed and self.doing != "data" and not self.stopping: self.after(300, self.offer_shortcut)

    # ---------------------------------------------------------------- the rest
    def offer_shortcut(self):
        """Puts a normal icon on the desktop, so nobody has to find this folder again."""
        script = ("$d = [Environment]::GetFolderPath('Desktop'); $f = Join-Path $d 'GroupGPT.lnk'; if ($env:GG_TEST) { $f = $env:GG_TEST } elseif (Test-Path $f) { exit 3 }; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($f); "
                  "$s.TargetPath = $env:GG_PY; $s.Arguments = '\"' + $env:GG_APP + '\"'; $s.WorkingDirectory = Split-Path $env:GG_APP; $s.IconLocation = (Join-Path (Split-Path $env:GG_APP) 'chat.ico'); $s.Save()")
        if not messagebox.askyesno("Your model is ready", "Put a GroupGPT icon on your desktop?", parent=self): return
        exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", script], creationflags=run.HIDE, env={**os.environ, "GG_PY": exe, "GG_APP": os.path.join(run.HERE, "GroupGPT.pyw")})
        if r.returncode not in (0, 3): messagebox.showwarning("Desktop icon", "That didn't work. You can still open GroupGPT from its folder.", parent=self)

    def clean(self):
        if not self.proc and messagebox.askyesno("Free up space?", "This removes the training software and the base models (about 30 GB) and the backup of your previous model.\n\nYour chats and the current model stay, and chatting still works. Training again would download the rest again.", parent=self): self.start("clean")

    def show_log(self):
        if os.path.exists(LOG): os.startfile(LOG)
        else: messagebox.showinfo("Log", "Nothing has run yet.", parent=self)

    def open_chat(self): self.keep(); self.destroy(); self.chat()

    def close(self):
        if self.proc and not messagebox.askyesno("Stop training?", "Closing this window stops the training. You can continue later from the last save.", parent=self): return
        self.kill(); self.keep(); self.destroy()

    def poll(self):
        try:
            while True:
                kind, x = self.q.get_nowait()
                if kind == "call": x()
                elif kind == "out": self.heard(x)
                else: self.ended(x)
        except queue.Empty: pass
        self.after(80, self.poll)
