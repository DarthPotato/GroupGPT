"""Reads config.json, which people.py writes. Everything personal lives there, never in the code."""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
_ready = os.path.join(HERE, "work", "ready.json")     # what the finished model was trained on. The chat uses this, so changing the setup can't break it
_chat = os.environ.pop("GROUPGPT_CHAT", None)        # set by chat.py
PATH = os.environ.get("GROUPCHAT_CONFIG") or (_ready if _chat and os.path.exists(_ready) else os.path.join(HERE, "config.json"))
try:
    with open(PATH, encoding="utf-8") as f:
        _c = json.load(f)
except FileNotFoundError:
    sys.exit("Not set up yet. Open GroupGPT.pyw first.")

TITLE = _c.get("title", "Group Chat")
MODEL = _c.get("model", "groupgpt")                 # its name in Ollama
ME = _c["you"]
IDS = {i: name for name, ids in _c["people"].items() for i in ids}      # account id -> name
EVERYONE = list(_c["people"])
IMITATE = [n for n in _c.get("imitate", EVERYONE) if n in _c["people"]]  # the model learns to write as these
OTHERS = [n for n in IMITATE if n != ME]             # who can answer you
KEEP = [w.lower() for w in _c.get("never_redact", []) if len(w) > 3]
_names = "|".join(re.escape(n) for n in sorted(EVERYONE, key=len, reverse=True))
NAME = re.compile(rf"^({_names})(?: \(to [^\n]*?\))?:", re.M)
QUOTED = re.compile(rf'^({_names}) \(to ({_names}): "(.*?)"\):')
if ME not in _c["people"] or not OTHERS:
    sys.exit("config.json needs you plus at least one other person to imitate. Open GroupGPT.pyw to fix it.")


def slug(name):
    return re.sub(r"[\W_]+", "-", name.lower()).strip("-") or "person"


_info = _c
if "years" not in _c:
    try:                                             # written by prepare.py
        with open(os.path.join(HERE, "dataset", "info.json"), encoding="utf-8") as f: _info = json.load(f)
    except (OSError, ValueError): pass
YEARS = [str(y) for y in _info.get("years") or [__import__("time").strftime("%Y")]]
APP = _info.get("app", "Telegram")                   # where most of the messages came from


def warmup():
    """A made-up chat shown to the model before every conversation. It teaches: answer what was asked."""
    a, b = OTHERS[0], OTHERS[1] if len(OTHERS) > 1 else OTHERS[0]
    kind = "group" if a != b else "DM"
    return (f"[{APP} {kind} | {YEARS[-1]} | {', '.join(sorted({ME, a, b}))}]\n{ME}: opinion on pineapple pizza?\n{a}: Its good, people just like complaining\n"
            f"{ME}: ok what about anchovies\n{b}: too salty but id eat it if i was hungry\n{ME}: how was work {a}\n{a}: Boring, only like four customers the whole day\n\n")
