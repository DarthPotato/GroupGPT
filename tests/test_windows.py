"""Opens the windows without showing them and talks to a pretend Ollama. No GPU, no real model, no internet."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = '''
import os, sys, time, tkinter as tk
real = tk.Tk.__init__
def quiet(self, *a, **k): real(self, *a, **k); self.withdraw()
tk.Tk.__init__ = quiet
import ui; ui.SETTINGS = os.path.join(sys.argv[2], "settings.json")
def wait(app, ok, s=10):
    t = time.time()
    while time.time() - t < s and not ok(): app.update(); time.sleep(.01)
'''


class Ollama(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def say(self, *parts):
        self.send_response(200); self.end_headers()
        for p in parts: self.wfile.write((json.dumps(p) + "\n").encode())

    def do_GET(self): self.say(dict(version="x", models=[dict(name="tiny", capabilities=["completion"])]))

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/chat": self.say(dict(message=dict(content="hello ")), dict(message=dict(content="you")))
        else: self.say(dict(response=" im down"))


class Windows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Ollama); threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls): cls.server.shutdown(); cls.server.server_close()

    def run_window(self, code):
        with tempfile.TemporaryDirectory() as t:
            config = os.path.join(t, "config.json")
            with open(config, "w") as f: json.dump(dict(title="Sam", you="Alex", people=dict(Alex=["1"], Sam=["2"]), imitate=["Alex", "Sam"], years=[2026]), f)
            env = {**os.environ, "GROUPCHAT_CONFIG": config, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
            r = subprocess.run([sys.executable, "-c", START + code, f"http://127.0.0.1:{self.server.server_port}", t], cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr); return r.stdout.strip().split("\n")[-1]

    def test_group_chat_gets_a_reply(self):
        out = self.run_window('''
import argparse, chat, chat_window as w; chat.CHATS = sys.argv[2]; w.SETTINGS = ui.SETTINGS
app = w.Window(argparse.Namespace(who="sam", scene="", year="2026", temp=.8, tries=2, model="x", url=sys.argv[1]), lambda x: 0)
app.msg.set("bowling?"); app.send(); wait(app, lambda: not app.busy); print(app.c.lines[:2]); app.destroy()''')
        self.assertEqual(out, "['Alex: bowling?', 'Sam: im down']")

    def test_model_chat_gets_a_reply_and_is_saved(self):
        out = self.run_window('''
import model_chat, model_window, run; model_chat.API = sys.argv[1]; model_chat.CHATS = os.path.join(sys.argv[2], "chats"); run.start_ollama = lambda *a: None
app = model_window.ModelWindow(lambda x: 0); wait(app, lambda: app.known); app.box.insert("1.0", "hi"); app.send(); wait(app, lambda: not app.busy)
c = model_chat.ModelChat(); c.load(model_chat.saved()[0][0]); print([m["content"] for m in c.messages]); app.destroy()''')
        self.assertEqual(out, "['hi', 'hello you']")

    def test_every_window_opens_and_can_go_home(self):
        out = self.run_window('''
import home, model_chat, run, setup_window; model_chat.API = sys.argv[1]; run.start_ollama = lambda *a: None; run.EXPORTS = sys.argv[2]; run.checks = lambda: []; went = []
app = home.Home(went.append); wait(app, lambda: "ready" in app.state["text"] or "installed" in app.state["text"]); app.open_window("setup")
app = setup_window.Setup(went.append); app.home(); print(went)''')
        self.assertEqual(out, "['setup', 'home']")


if __name__ == "__main__":
    unittest.main()
