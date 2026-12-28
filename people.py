"""Finds everyone in your exports and asks who is who. Writes config.json.

    python people.py            looks in the exports folder
Give the same person the same name for each of their accounts and they are merged.
"""
import collections, glob, json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def read_chat(path):
    """-> (app, chat name, id, kind, messages) or a ValueError that says what is wrong with the file."""
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
    except ValueError: raise ValueError("it isn't a JSON file. Export the chat again and pick JSON as the format")
    if isinstance(d, dict) and "chats" in d: raise ValueError("it's an export of a whole Telegram account. Export one chat at a time")
    if not isinstance(d, dict) or not isinstance(d.get("messages"), list): raise ValueError("it isn't a chat export")
    if "channel" in d:
        c = d["channel"]; return "Discord", c.get("name") or "chat", c.get("id", ""), "DM" if c.get("type") == "DirectTextChat" else "group", d["messages"]
    return "Telegram", d.get("name") or "chat", d.get("id", ""), "DM" if d.get("type") == "personal_chat" else "group", d["messages"]


def files(folder):
    return sorted(glob.glob(os.path.join(folder, "**", "*.json"), recursive=True))


def add(paths, exports):
    """Copy chat exports (files or folders) into the exports folder. A newer export of the same chat replaces the old copy."""
    added, problems = [], []
    for p in paths:
        found = files(p) if os.path.isdir(p) else [p]
        if not found:
            html = glob.glob(os.path.join(p, "**", "*.html"), recursive=True)
            problems.append(f"{os.path.basename(p)}: " + ("that's an HTML export. Export the chat again and pick JSON as the format" if html else "no JSON files in that folder"))
        for f in found:
            try: app, name, i, _, ms = read_chat(f)
            except (ValueError, OSError) as e:
                if f == p or len(found) == 1: problems.append(f"{os.path.basename(f)}: {e}")
                continue
            safe = re.sub(r"[^\w .-]", "", str(name)).strip(" .")[:40] or "chat"; i = re.sub(r"[^\w-]", "", str(i)) or "no id"
            to = os.path.join(exports, f"{app} - {safe} [{i}].json"); os.makedirs(exports, exist_ok=True)
            if os.path.dirname(os.path.abspath(f)) == os.path.abspath(exports): added.append(f); continue      # already ours
            same = [x for x in files(exports) if os.path.basename(x).startswith(app + " - ") and x.endswith(f"[{i}].json") and (i != "no id" or x == os.path.abspath(to) or os.path.basename(x) == os.path.basename(to))]
            if any(len(read_chat(x)[4]) > len(ms) for x in same): problems.append(f"{os.path.basename(f)}: the copy you added before has more messages, so that one is kept"); continue
            shutil.copyfile(f, to + ".part"); os.replace(to + ".part", to)
            for x in same:                               # the same chat under an older name
                if os.path.basename(x) != os.path.basename(to): os.remove(x)
            added.append(to)
    return added, problems


def senders(folder):
    """account id -> [name, app, messages], most active first"""
    found = {}
    for path in files(folder):
        try: app, _, _, _, ms = read_chat(path)
        except ValueError: continue
        for m in ms:
            if app == "Discord":
                if m["author"].get("isBot"): continue
                i, name = m["author"]["id"], m["author"].get("nickname") or m["author"]["name"]
            else:
                if m.get("type") != "message": continue
                i, name = m.get("from_id"), m.get("from") or "Deleted account"
            if i: found.setdefault(i, [name, app, 0])[2] += 1
    return dict(sorted(found.items(), key=lambda kv: -kv[1][2]))


VALID = re.compile(r"[^\W_][\w .'-]{0,24}")


def valid(name): return bool(VALID.fullmatch(name)) and name.lower() not in ("anyone", "all")


def suggest(name):
    return (re.findall(r"[^\W_]+", name) or ["Someone"])[0].capitalize()[:25]


def save(out, me, people, imitate):
    """Write config.json, keeping settings somebody changed by hand."""
    try:
        with open(out, encoding="utf-8") as f: old = json.load(f)
    except (OSError, ValueError): old = {}
    new = {"model": "groupgpt", "never_redact": [], **old, "title": " & ".join([p for p in imitate if p != me][:3]), "you": me, "people": people, "imitate": imitate}
    with open(out, "w", encoding="utf-8") as f: json.dump(new, f, ensure_ascii=False, indent=2)


def main():
    for s in (sys.stdout, sys.stdin): s.reconfigure(encoding="utf-8")
    folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "exports")
    out = os.environ.get("GROUPCHAT_CONFIG") or os.path.join(HERE, "config.json")
    found = senders(folder)
    if len(found) < 2: sys.exit(f"Found {len(found)} people in {folder}. Export at least one chat as JSON and put it there.")
    if os.path.exists(out) and input("config.json already exists. Replace it? (y/n) ").strip().lower() != "y": return
    print("\nType a short name for each account. Enter keeps the suggestion, - leaves that account out.\n")
    people = collections.OrderedDict(); count = collections.Counter()
    for i, (name, app, n) in found.items():
        hint = suggest(name)
        while True:
            t = input(f"  {name} ({app}, {n:,} messages) [{hint}]: ").strip() or hint
            if t == "-" or valid(t): break
            print("  Letters, numbers and spaces only, please.")
        if t != "-": people.setdefault(t, []).append(i); count[t] += n
    if len(people) < 2: sys.exit("At least two people are needed. Run this again.")
    names = sorted(people, key=lambda p: -count[p]); low = {n.lower(): n for n in names}
    me = ""
    while me.lower() not in low: me = input(f"\nWhich one is you? ({', '.join(names)}): ").strip()
    me = low[me.lower()]
    print("\nWho should the model learn to write as? People you leave out are still read, so replies to them make sense.\nOnly pick people who are OK with this.")
    while True:
        t = input(f"Names separated by commas [{', '.join(names)}]: ").strip()
        pick = [low.get(x.strip().lower()) for x in t.split(",")] if t else names
        if None not in pick and any(p != me for p in pick): break
        print("Pick at least one person besides you, spelled as above.")
    for p in pick:
        if count[p] < 5000: print(f"  Note: {p} has only {count[p]:,} messages. Expect a weak imitation below about 5,000.")
    save(out, me, people, pick)
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
