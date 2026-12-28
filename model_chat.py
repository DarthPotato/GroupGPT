"""Chats with any model in Ollama. Every chat is a file in the chats folder: a line about the chat, then one line per message."""
import datetime, glob, json, os, re, shutil, sqlite3, tempfile, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CHATS = os.path.join(HERE, "chats")
API = "http://127.0.0.1:11434"
OLLAMA_APP = os.path.expandvars(r"%LOCALAPPDATA%\Ollama")


def models():
    """Names of the installed models that can chat, and whether they think first."""
    with urllib.request.urlopen(API + "/api/tags", timeout=10) as r: found = json.load(r)["models"]
    return {m["name"]: "thinking" in (m.get("capabilities") or []) for m in found if "completion" in (m.get("capabilities") or ["completion"])}


def short(text, n=60):
    t = " ".join(text[:400].split()); return t[:n].rstrip() + "..." if len(t) > n else t or "Empty chat"


def saved(folder=None):
    """-> [(file, title, model, when)], newest first"""
    out = []
    for p in glob.glob(os.path.join(folder or CHATS, "*.jsonl")):
        try:
            with open(p, encoding="utf-8") as f: head = json.loads(f.readline(20000))
            out.append((p, head["title"], head.get("model") or "", os.path.getmtime(p)))
        except (OSError, ValueError, KeyError, TypeError): continue
    return sorted(out, key=lambda x: -x[3])


def write(path, head, messages):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f: f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in (head, *messages))
    os.replace(path + ".part", path)


def when(text):
    """Ollama writes times like 2026-11-13 02:06:04.0444963-05:00"""
    try: return datetime.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text)).timestamp()
    except (TypeError, ValueError): return time.time()


def from_ollama_app(folder=None, source=None):
    """Copy the chats of the Ollama app into our folder. Ollama's own files are only read. -> how many are new or longer than before"""
    folder, source, n = folder or CHATS, source or OLLAMA_APP, 0
    if not os.path.exists(os.path.join(source, "db.sqlite")): raise OSError("The Ollama app has no saved chats on this PC.")
    with tempfile.TemporaryDirectory() as t:             # work on a copy, the app may be using the original
        for f in ("db.sqlite", "db.sqlite-wal"):
            if os.path.exists(os.path.join(source, f)): shutil.copyfile(os.path.join(source, f), os.path.join(t, f))
        db = sqlite3.connect(os.path.join(t, "db.sqlite"))
        try:
            files = {}
            try:
                for i, name in db.execute("select message_id, filename from attachments"): files.setdefault(i, []).append(name)
            except sqlite3.Error: pass
            for chat, title in db.execute("select id, title from chats").fetchall():
                rows = db.execute("select id, role, content, model_name, created_at from messages where chat_id = ? and role in ('user', 'assistant', 'system') order by id", (chat,)).fetchall()
                ms = [dict(role=r, content="".join(f"[file: {x}]\n" for x in files.get(i, [])) + (c or ""), time=when(at)) for i, r, c, _, at in rows]
                ms = [m for m in ms if m["content"].strip()]
                if not ms: continue
                path = os.path.join(folder, "ollama-" + re.sub(r"\W", "", str(chat))[:40] + ".jsonl")
                if os.path.exists(path):                 # already here: only replace it if the app's version went on longer
                    with open(path, encoding="utf-8") as f:
                        if sum(1 for _ in f) - 1 >= len(ms): continue
                model = next((m for *_, m, _ in reversed(rows) if m), "")
                write(path, dict(title=short(title or next((m["content"] for m in ms if m["role"] == "user"), "")), model=model, system=""), ms)
                os.utime(path, (ms[-1]["time"],) * 2); n += 1
        except sqlite3.Error as e: raise OSError(f"This version of the Ollama app stores its chats differently ({e}).")
        finally: db.close()
    return n


class ModelChat:
    def __init__(self, model=""):
        self.model, self.system, self.temp, self.ctx, self.think, self.stop = model, "", 0.8, 8192, False, False
        self.new()

    def new(self): self.messages, self.file = [], None

    def head(self): return dict(title=short(next((m["content"] for m in self.messages if m["role"] == "user"), "")), model=self.model, system=self.system)

    def load(self, path):
        with open(path, encoding="utf-8") as f: head, *ms = [json.loads(l) for l in f if l.strip()]
        ms = [dict(role=m["role"], content=str(m["content"]), time=m.get("time", 0)) for m in ms if m["role"] in ("user", "assistant", "system")]
        if "title" not in head: raise ValueError("it isn't a chat from this app")
        self.messages, self.file, self.system = ms, path, head.get("system") or ""; return head.get("model") or ""

    def save(self):
        if not self.messages: return
        head = self.head()
        if not self.file:
            base = os.path.join(CHATS, time.strftime("%Y-%m-%d_%H%M%S")); n = 1
            while os.path.exists(f"{base}{'' if n == 1 else f'-{n}'}.jsonl"): n += 1
            self.file = f"{base}{'' if n == 1 else f'-{n}'}.jsonl"
        elif os.path.exists(self.file):                  # keep the title it already had
            try:
                with open(self.file, encoding="utf-8") as f: head["title"] = json.loads(f.readline())["title"]
            except (ValueError, KeyError): pass
        write(self.file, head, self.messages)

    def add(self, role, text): self.messages.append(dict(role=role, content=text, time=round(time.time()))); self.save()

    def sent(self):
        """The newest messages that fit in what the model can read. One giant message is cut, not dropped."""
        room, out = int(self.ctx * 2.2), []              # about 3 letters per token, with space left for the answer
        for m in reversed(self.messages):
            text = m["content"]
            if len(text) > room:
                if out: break
                text = text[:room // 2] + "\n[...]\n" + text[-room // 2:]
            room -= len(text); out.append(dict(role=m["role"], content=text))
            if room <= 0: break
        while out and out[-1]["role"] == "assistant" and len(out) > 1: out.pop()      # start with a question, not half an exchange
        return ([dict(role="system", content=self.system)] if self.system.strip() else []) + out[::-1]

    def answer(self, show, thinks=False, thinking=lambda: None):
        """Ask for a reply and call show(text so far) while it is written."""
        body = dict(model=self.model, messages=self.sent(), stream=True, keep_alive="15m", options=dict(temperature=self.temp, num_ctx=self.ctx))
        if thinks: body["think"] = self.think
        req = urllib.request.Request(API + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}); text = ""
        try:
            try: r = urllib.request.urlopen(req, timeout=600)
            except urllib.error.HTTPError as e:
                if e.code != 400 or not thinks: raise
                body.pop("think"); req.data = json.dumps(body).encode(); r = urllib.request.urlopen(req, timeout=600)      # some models always think
            with r:
                for line in r:
                    if self.stop: break
                    d = json.loads(line)
                    if d.get("error"): raise RuntimeError(d["error"])
                    m = d.get("message") or {}
                    if m.get("thinking") and not text: thinking()
                    if m.get("content"): text += m["content"]; show(text)
        finally:
            if text.strip(): self.add("assistant", text.strip())      # also what was written before Stop or an error
        return text.strip()
