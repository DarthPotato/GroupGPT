"""One command from chat exports to a model you can talk to.

    python run.py            does whatever still needs doing. New exports or changed people mean a new training
    python run.py check      only checks whether this PC can do it
    python run.py data       only builds the training set (no downloads, no GPU)
    python run.py retrain    trains again even if nothing changed
    python run.py clean      frees about 30 GB: removes the downloads, keeps your chats and the finished model
    add --yes to skip questions

GroupGPT.pyw does all of this in a window.

Your chats never leave this PC. The only things downloaded are the free base model and the tools.
"""
import ctypes, glob, hashlib, json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
PY = os.path.join(WORK, "venv", "Scripts", "python.exe")
SMALL, FULL = os.path.join(WORK, "models", "4bit"), os.path.join(WORK, "models", "full")
RUN, EXPORT, TOOLS = os.path.join(WORK, "runs", "model"), os.path.join(WORK, "export"), os.path.join(WORK, "tools")
CONFIG = os.environ.get("GROUPCHAT_CONFIG") or os.path.join(HERE, "config.json")
# exact versions this was tested with
TORCH = ["torch==2.11.0", "torchvision==0.26.0", "--index-url", "https://download.pytorch.org/whl/cu128"]
PACKAGES = ["unsloth==2026.12.16", "unsloth_zoo==2026.12.13", "transformers==5.18.0", "peft==0.22.0", "bitsandbytes==0.51.0"]
MODELS = [(SMALL, "unsloth/Ministral-3-8B-Base-2512-bnb-4bit", "ab236c202e36d45e99bdf64f0bbbe28eeee4ec3a"),      # for training, 7 GB
          (FULL, "mistralai/Ministral-3-8B-Base-2512", "d4883f9b36aa2e5d775730d3fdba3d30de51a8ef")]              # for the finished model, 18 GB
HIDE = 0x08000000 if sys.platform == "win32" else 0    # no console windows popping up
LLAMA = "b13741"
LLAMA_SHA = "dd28a4ee4d7915d3b41505f4d7319091707874d8fdfe9d1420a238f465793b03"
NEED_LINES = 3000
EXPORTS = os.path.join(HERE, "exports")
READY = os.path.join(WORK, "ready.json")             # the people and years the model in Ollama was trained on
FORMAT = 2                                           # raise this when prepare.py changes what the model sees


def sh(*cmd):
    r = subprocess.run([str(c) for c in cmd], cwd=HERE)
    if r.returncode: sys.exit("\nThat step stopped with an error (see above). Fix it and run the same command again: finished steps are skipped.")


def step(text): print(f"\n=== {text}", flush=True)


def ollama():
    exe = shutil.which("ollama") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    return exe if os.path.exists(exe) else None


def signed_by(path, who):
    """Is this installer really from the company it should be from?"""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "$s = Get-AuthenticodeSignature -LiteralPath $env:GG_FILE; $s.Status; $s.SignerCertificate.Subject"], capture_output=True, text=True, creationflags=HIDE, env={**os.environ, "GG_FILE": path})
    return r.stdout.startswith("Valid") and who.lower() in r.stdout.lower()


def get_ollama(progress=lambda share: None, install=True):
    """Download Ollama's own installer, check it, and run it."""
    path = os.path.join(tempfile.gettempdir(), "groupgpt-OllamaSetup.exe")
    try:
        urllib.request.urlretrieve("https://ollama.com/download/OllamaSetup.exe", path, lambda n, block, total: progress(min(1, n * block / total) if total > 0 else 0))
        if not signed_by(path, "Ollama"): raise OSError("the download is damaged or not from Ollama")
        if install and subprocess.run([path, "/SILENT"]).returncode: raise OSError("the installer was closed before it finished")
    finally:
        if os.path.exists(path): os.remove(path)


def start_ollama(url="http://127.0.0.1:11434"):
    """Start Ollama quietly if it isn't running."""
    def up():
        try: urllib.request.urlopen(url + "/api/version", timeout=2).close(); return True
        except urllib.error.HTTPError: return True
        except OSError: return False
    if up() or not ollama() or not url.endswith(":11434"): return
    subprocess.Popen([ollama(), "serve"], creationflags=HIDE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if up(): return
        time.sleep(0.5)


def there(*path): return os.path.exists(os.path.join(*path))


def need_gb():
    """Disk space the remaining steps take, at the worst moment."""
    return 42 + (0 if there(WORK, "venv", "installed") else 6) + sum(gb for (f, _, _), gb in zip(MODELS, (7, 18)) if not there(f, "ready"))


def checks():
    """-> [(state, name, text)], state is ok, warn or bad"""
    out = []
    def add(ok, name, text, soft=False): out.append(("ok" if ok else "warn" if soft else "bad", name, text))
    add(sys.platform == "win32", "Windows", sys.platform if sys.platform != "win32" else "yes")
    add((3, 12) <= sys.version_info[:2] <= (3, 13), "Python", sys.version.split()[0] + " (needs 3.12 or 3.13)")
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, check=True, creationflags=HIDE)
        name, total, used = [x.strip() for x in r.stdout.splitlines()[0].split(",")]; total, used = int(total), int(used)
        add(total > 7900, "Graphics card", f"{name}, {total/1024:.0f} GB" + ("" if total > 9900 else " (tested on 10 GB, less may run out)"))
        add(total - used > 8700, "Free graphics memory", f"{(total-used)/1024:.1f} GB" + ("" if total - used > 8700 else ". Close games and other heavy programs"), soft=True)
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        add(False, "Graphics card", "no NVIDIA card found")
    if sys.platform == "win32":
        class Mem(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in ("total", "free", "a", "b", "c", "d", "e")]
        m = Mem(); m.n = ctypes.sizeof(m); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        add(m.total > 15e9, "Memory", f"{m.total/2**30:.0f} GB" + ("" if m.total > 15e9 else " (tested on 24 GB)"), soft=True)
    free, need = shutil.disk_usage(HERE).free / 1e9, need_gb()
    add(free > need, "Disk space", f"{free:.0f} GB free, needs {need} GB while it works")
    add(bool(ollama()), "Ollama", "installed" if ollama() else "not installed yet")
    return out


def fingerprint():
    """Changes when the chats or the people change, so we know when a new training is needed."""
    with open(CONFIG, encoding="utf-8") as f: c = json.load(f)
    h = hashlib.sha1(json.dumps([FORMAT, c["you"], c["people"], c["imitate"], c.get("never_redact")], sort_keys=True).encode())
    for p in sorted(glob.glob(os.path.join(EXPORTS, "**", "*.json"), recursive=True)):
        with open(p, "rb") as f: h.update(hashlib.file_digest(f, "sha1").digest())
    return h.hexdigest()


def note(path, text=None):
    if text is None:
        try:
            with open(path, encoding="utf-8") as f: return f.read()
        except OSError: return ""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f: f.write(text)


def remove(folder):
    """Delete one of our own folders. Links are only unlinked, and nothing outside this project is ever touched."""
    home, parent = os.path.realpath(HERE), os.path.realpath(os.path.dirname(folder))
    if parent != home and not parent.startswith(home + os.sep): print(f"Left alone, it is a link to somewhere else: {folder}"); return
    if os.path.isjunction(folder) or os.path.islink(folder): os.rmdir(folder)
    elif os.path.isdir(folder): shutil.rmtree(folder)


def set_aside():
    """Keep the last finished training and model as "previous". A training that never finished doesn't replace them."""
    if there(RUN, "finished"): remove(RUN + "-previous"); os.replace(RUN, RUN + "-previous")
    else: remove(RUN)
    for f in glob.glob(os.path.join(EXPORT, "*-Q4_K_M.gguf")): os.replace(f, os.path.join(EXPORT, "previous.gguf"))


def clean():
    before = shutil.disk_usage(HERE).free
    for f in (os.path.join(WORK, "venv"), TOOLS, SMALL, FULL, RUN + "-previous", os.path.join(EXPORT, "merged")): remove(f)
    for f in ("previous.gguf", "full.gguf"):
        if there(EXPORT, f): os.remove(os.path.join(EXPORT, f))
    print(f"Freed {(shutil.disk_usage(HERE).free - before)/1e9:.0f} GB. Your chats, the training set and the finished model are still here.\nA new training will download the rest again.")


def data():
    if there(HERE, "dataset", "made_from.txt"): os.remove(os.path.join(HERE, "dataset", "made_from.txt"))      # not valid again until this finishes
    if not os.path.exists(CONFIG):
        step("Who is who"); sh(sys.executable, "people.py")
        if not os.path.exists(CONFIG): sys.exit(1)
    step("Building the training set and removing private info"); sh(sys.executable, "prepare.py", "exports", "dataset")
    print("\nHave a look before training: dataset\\preview.txt (what it learns) and dataset\\redactions.csv (what was removed).\n"
          "The filter catches emails, phone numbers, addresses and keys, but no filter catches everything.")
    with open(os.path.join(HERE, "dataset", "info.json"), encoding="utf-8") as f: lines = sum(json.load(f)["lines"].values())
    if lines < NEED_LINES or not os.path.getsize(os.path.join(HERE, "dataset", "val.jsonl")):
        sys.exit(f"\nOnly {lines:,} messages to learn from. That is too little: aim for at least 5,000 per person.")
    note(os.path.join(HERE, "dataset", "made_from.txt"), fingerprint())


def tools():
    if not os.path.exists(os.path.join(WORK, "venv", "installed")):
        step("Installing the training software (about 5 GB)")
        if not os.path.exists(PY): sh(sys.executable, "-m", "venv", os.path.join(WORK, "venv"))
        sh(PY, "-m", "pip", "install", *TORCH); sh(PY, "-m", "pip", "install", *PACKAGES)
        open(os.path.join(WORK, "venv", "installed"), "w").close()
    if not os.path.exists(os.path.join(TOOLS, "ready")):
        step("Getting the model converter (llama.cpp)"); remove(TOOLS); os.makedirs(TOOLS, exist_ok=True)
        base = "https://github.com/ggml-org/llama.cpp"
        for url, folder, sha in ((f"{base}/releases/download/{LLAMA}/llama-{LLAMA}-bin-win-cpu-x64.zip", "llama-bin", LLAMA_SHA),
                                 (f"{base}/archive/refs/tags/{LLAMA}.zip", "llama-src", None)):
            z = os.path.join(TOOLS, folder + ".zip"); urllib.request.urlretrieve(url, z)
            with open(z, "rb") as f: got = hashlib.file_digest(f, "sha256").hexdigest()
            if sha and got != sha: os.remove(z); sys.exit(f"The download from {url} is damaged or was changed. Try again.")
            with zipfile.ZipFile(z) as f: f.extractall(os.path.join(TOOLS, folder))
            os.remove(z)
        inner = os.path.join(TOOLS, "llama-src", f"llama.cpp-{LLAMA}")          # the source zip has one folder inside
        os.replace(inner, os.path.join(TOOLS, "src")); os.rmdir(os.path.join(TOOLS, "llama-src")); os.replace(os.path.join(TOOLS, "src"), os.path.join(TOOLS, "llama-src"))
        open(os.path.join(TOOLS, "ready"), "w").close()
    for folder, repo, rev in MODELS:
        if os.path.exists(os.path.join(folder, "ready")): continue
        step(f"Downloading {repo} (continues where it left off if interrupted)")
        sh(PY, "-c", "import sys; from huggingface_hub import snapshot_download as d; d(sys.argv[1], revision=sys.argv[2], local_dir=sys.argv[3], ignore_patterns=['consolidated*', '.git*'])", repo, rev, folder)
        open(os.path.join(folder, "ready"), "w").close()


def train():
    done = os.path.join(RUN, "finished"); note(os.path.join(RUN, "made_from.txt"), note(os.path.join(HERE, "dataset", "made_from.txt")))
    if not os.path.exists(done):
        step("Training. Close games and other heavy programs. Stop any time with Ctrl+C and run this again to continue.")
        sh(PY, "train.py", "--model", SMALL, "--out", RUN); open(done, "w").close()
    from config import MODEL
    out = os.path.join(EXPORT, f"{MODEL}-Q4_K_M.gguf")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(done):
        step("Building the finished model file")
        for f in ("full.gguf", f"{MODEL}-Q4_K_M.gguf.part"):      # leftovers of a build that was cut off
            if there(EXPORT, f): os.remove(os.path.join(EXPORT, f))
        sh(PY, "export.py", "--base", FULL, "--lora", os.path.join(RUN, "best"), "--work", EXPORT, "--name", MODEL)
    step("Adding it to Ollama")
    start_ollama()
    os.environ["OLLAMA_HOST"] = "127.0.0.1:11434"        # always this PC, even if Ollama is set up to use another one
    sh(ollama(), "create", MODEL, "-f", os.path.join(EXPORT, "Modelfile"))
    with open(CONFIG, encoding="utf-8") as f: now = json.load(f)
    with open(os.path.join(HERE, "dataset", "info.json"), encoding="utf-8") as f: now |= {k: v for k, v in json.load(f).items() if k in ("years", "app")}
    note(READY, json.dumps(now, ensure_ascii=False, indent=2))
    print("\nDone. Open GroupGPT.pyw to chat, or run: python chat.py\nKeep the exports, dataset and work folders private: a trained model can repeat real messages.")


def main():
    args = [x for x in sys.argv[1:] if x != "--yes"]; yes = "--yes" in sys.argv; what = args[0] if args else "all"
    if what not in ("all", "check", "data", "retrain", "clean"): sys.exit(__doc__)
    if what != "check":
        try: import msvcrt; lock = open(os.path.join(HERE, "running.lock"), "w"); msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except ImportError: pass
        except OSError: sys.exit("Can't start: GroupGPT is already training in another window.")
    if what == "data": return data()
    if what == "clean":
        if yes or input("Remove the training software, the base models and the previous model? A new training downloads what it needs again. (y/n) ").strip().lower() == "y": clean()
        return
    step("Checking this PC"); found = checks()
    for state, name, text in found: print(f"  {dict(ok='ok', warn='? ', bad='NO')[state]}  {name}: {text}")
    if what == "check": return
    bad = [n for s, n, _ in found if s == "bad"]
    if bad: sys.exit(f"\nCan't continue yet: {', '.join(bad)}.")
    old = note(os.path.join(RUN, "made_from.txt"))
    if what == "retrain" or not os.path.exists(CONFIG) or note(os.path.join(HERE, "dataset", "made_from.txt")) != fingerprint(): data()
    if not yes and input("\nStart now? This can take a few hours the first time. (y/n) ").strip().lower() != "y": return
    if os.path.isdir(RUN) and (what == "retrain" or old != fingerprint()): set_aside()
    tools(); train()


if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: sys.exit("\nStopped. Run the same command again to continue.")
