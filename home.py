"""The start screen: chat with a model you already have, or train one on your own chats."""
import os, tkinter as tk, webbrowser
from tkinter import messagebox
import model_chat, run, ui
from ui import BG, BLUE, DIM, GOOD, PANEL, TEXT, WARN


class Home(ui.Base):
    def __init__(self, go):
        super().__init__("GroupGPT", 560, 600, (500, 520), go)
        p = int(24 * self.k); page = tk.Frame(self, bg=BG, padx=p, pady=p); page.pack(fill="both", expand=True)
        self.label(page, "What do you want to do?", font=self.fh, fg=TEXT).pack(fill="x", pady=(0, int(12*self.k)))
        a = self.card(page, "Chat with a model", "Talk to any model you have in Ollama. Your chats are saved in a folder on this PC, and you can bring in the ones from the Ollama app.")
        self.state = self.label(a, "Looking for your models..."); self.state.pack(fill="x", pady=(0, 8)); self.row = tk.Frame(a, bg=PANEL); self.row.pack(fill="x")
        b = self.card(page, "Make a model that talks like your friends", "Train one on your own Telegram or Discord chats, then talk to it or let it talk to itself. "
                      "Needs an NVIDIA graphics card with about 10 GB, and an hour or more.")
        title = ui.settings(run.READY).get("title"); row = tk.Frame(b, bg=PANEL); row.pack(fill="x")
        if title: self.button(row, f"Talk to {title}", lambda: self.open_window("chat"), bg=BLUE).pack(side="left", padx=(0, 6))
        self.button(row, "Add chats or train again" if title else "Set it up", lambda: self.open_window("setup")).pack(side="left")
        self.label(page, "Everything runs on this PC. Nothing you write is uploaded.").pack(side="bottom", fill="x")
        self.look(); self.after(60, self.poll)

    def card(self, page, title, text):
        c = tk.Frame(page, bg=PANEL, padx=int(18*self.k), pady=int(16*self.k)); c.pack(fill="x", pady=(0, int(14*self.k)))
        self.label(c, title, font=self.fh, fg=TEXT).pack(fill="x"); self.label(c, text, font=self.fs, wraplength=int(460*self.k)).pack(fill="x", pady=(4, 10)); return c

    def look(self):
        def job():
            if not run.ollama(): return None
            run.start_ollama(); return model_chat.models()
        self.back(job, self.found)

    def found(self, r):
        for w in self.row.winfo_children(): w.destroy()
        if r is None:
            self.state.configure(text="Ollama isn't installed yet. It's the free program that runs the models.", fg=WARN)
            self.button(self.row, "Install Ollama", self.install, bg=BLUE).pack(side="left")
        elif isinstance(r, Exception):
            self.state.configure(text="Ollama isn't answering. Open the Ollama app, then try again.", fg=WARN); self.button(self.row, "Try again", self.look).pack(side="left")
        elif not r:
            self.state.configure(text="You have no models yet. Pick one on Ollama's site and download it in the Ollama app.", fg=WARN)
            self.button(self.row, "See the models", lambda: webbrowser.open("https://ollama.com/library")).pack(side="left", padx=(0, 6)); self.button(self.row, "Look again", self.look).pack(side="left")
        else:
            self.state.configure(text=f"{len(r)} model{'s' if len(r) != 1 else ''} ready", fg=GOOD); self.button(self.row, "Start chatting", lambda: self.open_window("models"), bg=BLUE).pack(side="left")

    def install(self):
        if not messagebox.askyesno("Install Ollama?", "This downloads Ollama from ollama.com (over 1 GB) and installs it.", parent=self): return
        for w in self.row.winfo_children(): w.destroy()
        def then(r):
            if isinstance(r, Exception): messagebox.showerror("Couldn't install Ollama", f"{r}\n\nYou can also get it yourself from ollama.com.", parent=self)
            self.look()
        self.back(lambda: run.get_ollama(lambda x: self.q.put(("call", lambda: self.state.configure(text="Installing Ollama..." if x >= 1 else f"Downloading Ollama... {x:.0%}")))), then)

    def poll(self):
        try:
            while True: self.q.get_nowait()[1]()
        except ui.queue.Empty: pass
        self.after(60, self.poll)
