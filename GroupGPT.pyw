"""Double-click this. It opens the setup the first time, and your chat after that."""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def again(what):
    """Open the other window fresh, so it sees the newest settings."""
    subprocess.Popen([sys.executable, os.path.abspath(__file__), what])


if __name__ == "__main__":
    try: __import__("ctypes").windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError): pass
    try:
        import run
        if "setup" in sys.argv or not (os.path.exists(run.READY) or "chat" in sys.argv):
            import setup_window; setup_window.Setup(lambda: again("chat")).mainloop()
        else:
            import chat_window; chat_window.main(lambda: again("setup"))
    except (Exception, SystemExit) as e:                 # there is no console here, so say it in a window
        if isinstance(e, SystemExit) and not isinstance(e.code, str): raise
        import tkinter as tk, traceback
        from tkinter import messagebox
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup-log.txt"), "a", encoding="utf-8") as f: f.write(traceback.format_exc())
        tk.Tk().withdraw()
        if messagebox.askyesno("GroupGPT couldn't open", f"{e}\n\nOpen the setup to fix it?"): again("setup")
