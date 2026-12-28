"""Chat with your group chat model through Ollama (everything stays on this PC).

    python chat.py                       the first person in config.json answers you
    python chat.py --who sam             only Sam answers
    python chat.py --who anyone          whoever would naturally reply
    python chat.py --auto "who's hungry" they talk by themselves

While chatting:
    /sam                     only that person answers from now on (any name in your config)
    /anyone                  the model decides who answers
    /auto 30                 they talk by themselves for 30 lines (Ctrl+C stops)
    /as sam                  you type as someone else
    /scene ...               background line at the top, e.g. /scene Everyone is at Sam's house
    /year 2023               talk like that year        /temp 0.8   lower = safer, higher = weirder
    /redo                    try the last answer again   /reset      forget the conversation
    /quit
"""
import argparse, difflib, json, os, re, sys, time, urllib.error, urllib.request

os.environ["GROUPGPT_CHAT"] = "1"
from config import APP, EVERYONE, IMITATE, ME, MODEL, NAME, OTHERS, QUOTED, YEARS, slug, warmup

PEOPLE = {slug(n): n for n in dict.fromkeys(IMITATE + [ME])}      # who can write, by command name
COLOR = {n: f"\033[{(92, 96, 93, 95, 94, 91)[i % 6]}m" for i, n in enumerate(dict.fromkeys([ME] + EVERYONE))}
CHATS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chats")   # every chat is saved here as text
VAGUE = set("""about actually already also anything because been being cant could didnt does doesnt doing dont don't i'll i'm it's going gonna gotta guess have havent idea just know
like literally lmao lmfao maybe might mean more much only probably really right should some something still stuff than that that's thats their them then there they they're thing things
think this want well were what what's when where which will with would yeah your you're""".split())
MAX_CHARS = 6000          # how much of the chat the model sees, about as much as it saw in training


class Chat:
    def __init__(self, a):
        self.a, self.lines, self.me, self.stop, self.talking = a, [], ME, False, False
        self.who = None if a.who == "anyone" else PEOPLE[a.who]
        self.scene, self.year, self.temp = a.scene, a.year, a.temp
        self.tries, self.sure = getattr(a, "tries", 6), 0.0

    def prompt(self):
        """Same layout the model was trained on: a header, then one 'Name: text' line per message."""
        in_chat = {*IMITATE, self.me} if self.who is None else {self.who, self.me}
        in_chat |= {NAME.match(l).group(1) for l in self.lines if NAME.match(l)}
        kind = "group" if len(in_chat) > 2 else "DM"
        keep, size = [], 0                               # the newest lines that fit
        for l in reversed(self.lines):
            size += len(l) + 1
            if size > MAX_CHARS and keep: break
            keep.append(l)
        more = " | continued" if len(keep) < len(self.lines) else ""
        head = f"[{APP} {kind} | {self.year} | {', '.join(sorted(in_chat))}{more}]\n" + (f"[{self.scene}]\n" if self.scene else "")
        body = "".join(l + "\n" for l in reversed(keep))
        return warmup() + head + body

    def generate(self, prompt, stop, limit):
        opts = dict(temperature=self.temp, top_p=0.95, min_p=0.05, repeat_penalty=1.08, repeat_last_n=256,
                    num_predict=limit, num_ctx=4096, stop=stop)
        body = json.dumps(dict(model=self.a.model, prompt=prompt, raw=True, stream=False, logprobs=True, options=opts, keep_alive="15m")).encode()
        req = urllib.request.Request(self.a.url + "/api/generate", body, {"Content-Type": "application/json"})
        try: r = urllib.request.urlopen(req, timeout=300)
        except urllib.error.HTTPError as e:
            if e.code != 500: raise
            time.sleep(2); r = urllib.request.urlopen(req, timeout=300)      # the graphics card was busy for a moment
        with r:
            d = json.load(r)
        p = [x["logprob"] for x in d.get("logprobs") or []]
        self.sure = sum(p) / len(p) if p else 0.0            # how natural the model found its own words
        return d["response"]

    def rate(self, line, sure):
        """Higher is better. Marks down replies that repeat, parrot or say nothing."""
        m = NAME.match(line); who, w = m.group(1), re.findall(r"[\w']+", line[m.end():].lower().replace("’", "'"))
        score = 0.25 * max(sure, -4.0)
        score += 0.15 * min(4, len({x for x in w if len(x) > 3 and x not in VAGUE}))        # says something specific
        if re.fullmatch(r"(?:\s*\[[^\]]*\])+\s*", line[m.end():]): score -= 0.35      # only a [gif] / [link]
        if len(re.findall(r"[\U0001F300-\U0001FAFF]", line)) > 6: score -= 0.8      # a wall of emoji
        said = " ".join(self.lines[-40:]).lower()
        if any(x in line.lower() and x not in said for x in ("pineapple", "pizza", "anchov")): score -= 3      # that's from the hidden example, nobody here said it
        for age, old in enumerate(reversed(self.lines[-40:])):
            o = NAME.match(old); mine = o and o.group(1) == who
            v = re.findall(r"[\w']+", old[o.end():].lower().replace("’", "'")) if o else []
            if len(w) > 2 and len(v) > 2:
                same = difflib.SequenceMatcher(None, w, v).ratio()
                if same > 0.6: score -= 1.5 * same
                elif mine and w[:2] == v[:2]: score -= 0.5 if age < 15 else 0.25   # "I agree ..." again
            elif w and w == v and mine and age < 8: score -= 0.4                   # "yeah" ... "yeah"
        return score

    def best(self, line):
        """Write a few more versions of this message and keep the best one."""
        who, prompt, options = NAME.match(line).group(1), self.prompt(), [(self.rate(line, self.sure), line)]
        for _ in range(self.tries - 1):
            if self.stop: break
            text = self.generate(prompt + who + ":", ["\n"], 160).rstrip()
            if text.strip(): options.append((self.rate(f"{who}:{text}", self.sure), f"{who}:{text}"))
        return self.fix_quote(max(options, key=lambda x: x[0])[1])

    def one(self, who=None, avoid=None):
        """One message. who=None lets the model pick the speaker."""
        for _ in range(6):
            if self.stop: return None
            if who:
                text = self.generate(self.prompt() + who + ":", ["\n"], 160)
                line = f"{who}:{text.rstrip()}"
            else:
                line = self.generate(self.prompt(), ["\n"], 180).rstrip()
            m = NAME.match(line)
            if m and line[m.end():].strip() and m.group(1) != avoid and m.group(1) in PEOPLE.values() and (m.group(1) in IMITATE or who):
                return self.best(line)
        return None

    def fix_quote(self, line):
        """The model writes quotes from memory and gets them wrong: swap in the real message, or drop the quote."""
        m = QUOTED.match(line)
        if not m:
            return line
        def score(old):
            a, b = m.group(3).lower().rstrip(". "), old.lower()
            return difflib.SequenceMatcher(None, a, b[:max(len(a), 20)]).ratio() if a else 0
        said = [l[NAME.match(l).end():].strip() for l in self.lines[-80:] if NAME.match(l) and NAME.match(l).group(1) == m.group(2)]
        best = max(said, key=score, default="")
        rest = line[m.end():]
        if not best or score(best) < 0.6:
            return f"{m.group(1)}:{rest}"
        return f'{m.group(1)} (to {m.group(2)}: "{best[:50]}{"..." if len(best) > 50 else ""}"):{rest}'

    def save(self, line):
        now = f"# you: {self.me} | answering: {'talking by themselves' if self.talking else self.who or 'anyone'} | year {self.year} | randomness {self.temp}" + (f" | scene: {self.scene}" if self.scene else "")
        try:
            if len(self.lines) == 1:                 # first line of a new chat
                os.makedirs(CHATS, exist_ok=True)
                self.file, self.saved, self.noted = os.path.join(CHATS, time.strftime("%Y-%m-%d_%H%M%S.txt")), 0, None
            with open(self.file, "a", encoding="utf-8") as f:
                if len(self.lines) <= self.saved: f.write("# tried again\n")
                if now != self.noted: f.write(now + "\n")
                f.write(line + "\n")
            self.saved, self.noted = len(self.lines), now
        except OSError:
            pass                                     # never let saving break the chat

    def answer(self):
        """A reply can be several messages in a row, the way people text."""
        said = self.lines[-1][NAME.match(self.lines[-1]).end():].lower() if self.lines else ""
        asked = {n for n in IMITATE if n != self.me and re.search(rf"\b{re.escape(n.lower())}\b", said)}
        first = self.one(self.who or (asked.pop() if len(asked) == 1 else None), avoid=self.me)
        if not first:
            self.note("(no answer, try again)"); return
        self.add(first)
        for _ in range(4):
            if self.stop:
                break
            nxt = self.generate(self.prompt(), ["\n"], 160).rstrip()
            m = NAME.match(nxt)
            if not m or not nxt[m.end():].strip() or m.group(1) == self.me or m.group(1) not in IMITATE:
                break
            if self.who and m.group(1) != self.who:
                break
            nxt = self.best(nxt)
            if any(difflib.SequenceMatcher(None, nxt.lower(), l.lower()).ratio() > 0.85 for l in self.lines[-4:]):      # the same thing again, or with one more digit
                break
            self.add(nxt)

    def add(self, line, show=True):
        self.lines.append(line); self.save(line)
        if show:
            self.show(line)

    def show(self, line):            # the chat window replaces these two
        m = NAME.match(line)
        print(f"{COLOR.get(m.group(1), '')}{line[:m.end()]}\033[0m{line[m.end():]}", flush=True)

    def note(self, text):
        print(text)

    def load(self, path):
        """Open a saved chat so it can be continued."""
        lines, me = [], ME
        with open(path, encoding="utf-8") as f:
            for l in f.read().splitlines():
                if l.startswith("# you: "): me = l[7:].split(" |")[0]
                elif l == "# tried again":
                    while lines and NAME.match(lines[-1]).group(1) != me: lines.pop()
                elif NAME.match(l): lines.append(l)
        self.lines, self.me, self.file, self.saved, self.noted = lines, me, path, len(lines), None

    def auto(self, n):
        self.talking = True
        try:
            for _ in range(n):
                if self.stop:
                    break
                keep, self.who = self.who, None
                line = self.one()
                self.who = keep
                if not line or self.lines[-6:].count(line) >= 2:
                    self.note("(they ran out of things to say)"); break
                self.add(line)
        except KeyboardInterrupt:
            print("\n(stopped)")
        finally:
            self.talking = False


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--who", default=slug(OTHERS[0]), type=str.lower, choices=[*PEOPLE, "anyone"])
    p.add_argument("--auto", metavar="OPENING LINE")
    p.add_argument("--lines", type=int, default=30, help="length of an --auto chat")
    p.add_argument("--scene", default=""); p.add_argument("--year", default=YEARS[-1])
    p.add_argument("--temp", type=float, default=0.8)
    p.add_argument("--tries", type=int, default=6, help="versions written per message, the best is kept")
    p.add_argument("--model", default=MODEL); p.add_argument("--url", default="http://127.0.0.1:11434")
    a = p.parse_args()
    for s in (sys.stdout, sys.stdin):
        s.reconfigure(encoding="utf-8")
    if sys.platform == "win32":
        __import__("os").system("")              # turns on colours in the old console
    c = Chat(a)
    try:
        if a.auto:
            c.who = None; c.add(f"{ME}: {a.auto}"); c.auto(a.lines); return
        print(f"Talking to {c.who or 'everyone'}. /{' /'.join(slug(n) for n in OTHERS)} /anyone /auto 30 /reset /quit. All commands: python chat.py --help")
        while True:
            try:
                t = input(f"{COLOR[c.me]}{c.me}:\033[0m ").strip()
            except (EOFError, KeyboardInterrupt):
                print(); return
            if not t:
                c.answer(); continue
            if not t.startswith("/"):
                c.add(f"{c.me}: {t}", show=False); c.answer(); continue
            cmd, _, arg = t[1:].partition(" "); cmd, arg = cmd.lower(), arg.strip()
            if cmd in PEOPLE: c.who = PEOPLE[cmd]; print(f"(only {c.who} answers)")
            elif cmd in ("anyone", "all"): c.who = None; print("(anyone can answer)")
            elif cmd == "auto": c.auto(int(arg) if arg.isdigit() else 30)
            elif cmd == "as" and slug(arg) in PEOPLE: c.me = PEOPLE[slug(arg)]; print(f"(you are {c.me})")
            elif cmd == "scene": c.scene = arg; print("(scene set)" if arg else "(scene cleared)")
            elif cmd == "year" and arg.isdigit(): c.year = arg; print(f"(year {arg})")
            elif cmd == "temp":
                try: c.temp = float(arg); print(f"(temperature {c.temp})")
                except ValueError: print("(like /temp 0.8)")
            elif cmd == "reset": c.lines = []; print("(forgotten)")
            elif cmd == "redo":
                while c.lines and NAME.match(c.lines[-1]).group(1) != c.me: c.lines.pop()
                c.answer()
            elif cmd in ("quit", "exit", "q"): return
            else: print(f"(commands: /{' /'.join(PEOPLE)} /anyone /auto 30 /as {slug(OTHERS[0])} /scene ... /year 2023 /temp 0.8 /redo /reset /quit)")
    except urllib.error.HTTPError as e:
        print("Ollama said:", e.read().decode(errors="replace")[:300])
    except urllib.error.URLError:
        print("Can't reach Ollama. Start the Ollama app and try again.")


if __name__ == "__main__":
    main()
