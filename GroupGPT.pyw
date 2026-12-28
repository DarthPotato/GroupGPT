"""Opens GroupGPT where you left it. Start GroupGPT.bat runs this."""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def again(what):
    """Open the other window fresh, so it sees the newest settings."""
    subprocess.Popen([sys.executable, os.path.abspath(__file__), what])


if __name__ == "__main__":
    try: __import__("ctypes").windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError): pass
    try:
        import run, ui
        what = next((x for x in ("home", "models", "setup", "chat") if x in sys.argv), None) or ui.settings().get("last", "home")
        if what == "chat" and not os.path.exists(run.READY): what = "home"
        if what != "setup": ui.remember(last=what)       # opens the same way next time
        if what == "models": import model_window; model_window.ModelWindow(again).mainloop()
        elif what == "setup": import setup_window; setup_window.Setup(again).mainloop()
        elif what == "chat": import chat_window; chat_window.main(again)
        else: import home; home.Home(again).mainloop()
    except (Exception, SystemExit) as e:                 # there is no console here, so say it in a window
        if isinstance(e, SystemExit) and not isinstance(e.code, str): raise
        import tkinter as tk, traceback
        from tkinter import messagebox
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup-log.txt"), "a", encoding="utf-8") as f: f.write(traceback.format_exc())
        tk.Tk().withdraw()
        if messagebox.askyesno("GroupGPT couldn't open", f"{e}\n\nGo to the start screen?"): again("home")
