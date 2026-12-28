"""Turn the Telegram / Discord exports into a training set for a multi-person chat model.

    python prepare.py exports dataset

Safe to re-run whenever a new export is dropped into exports. The exports are only read.

Writes to the output folder:
  train.jsonl, val.jsonl  one conversation chunk per line, as [text, train?] segments
  preview.txt             a few chunks as the model sees them
  stickers.json           sticker tag -> image file
  redactions.csv          what was removed and where (never the removed value)
"""
import collections, csv, glob, hashlib, json, os, random, re, sys
from datetime import datetime, timezone
from config import EVERYONE, IDS, IMITATE, KEEP

# ---------------------------------------------------------------- settings
SESSION_GAP = 3 * 3600   # a silence this long (seconds) starts a new conversation
CHUNK_TOKENS = 1900      # estimated, with some room: train.py reads up to 2,048
BLIND = re.compile(r"(?:\s*\[(?:photo|video|video message|voice message|audio|file|link|forwarded post)\])+\s*")   # the model can't see these
OVERLAP = 6              # lines repeated as untrained context when a long chat is split
VAL_SHARE = 0.03         # newest share of each chat, held back for testing
THIN = 0.5               # share of very common one-line replies that is not trained on
THIN_OVER = 60           # "very common" = the same person sent it more often than this
PASTE_CHARS = 700        # longer messages are mostly pasted code/articles: shortened, context only
STICKER_MIN = 10         # stickers used at least this often get their own tag
random.seed(7)

# ---------------------------------------------------------------- private info
STREET = (r"(?<![\w$€£:.,-])\d{1,5}[A-Za-z]? (?:(?:[A-Za-z][\w'.]*|\d{1,3}(?:st|nd|rd|th)) ){1,3}"
          r"(?:st|street|ave|avenue|rd|road|dr|drive|ln|lane|blvd|boulevard|ct|court|terrace)\b\.?")
NOT_STREET = re.compile(r"^\d+ (?:\w+ )*?(?:min|mins|minute|minutes|hour|hours|hr|hrs|mile|miles|wheel|rainbow|scooters|driver|drivers|k|bucks|dollars|and|to|a|the|of|on|in|is)\b", re.I)
RULES = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}")),
    ("key", re.compile(r"\b(?:sk-|ghp_|gho_|AKIA|AIza|xox[bp]-)[A-Za-z0-9_-]{12,}")),
    ("key", re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{24,}\b", re.I)),
    ("card", re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{4}(?!\d)")),
    ("ssn", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("phone", re.compile(r"(?<!\d)(?:\+?\d{1,2}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]?\d{4}(?!\d)")),
    ("phone", re.compile(r"(?<![\w+])\+\d(?:[ .()-]{0,2}\d){7,13}(?!\d)")),
    ("number", re.compile(r"(?<![\d.,])(?!\d{1,3}0{4,}(?!\d))\d{7,}(?![\d.,]\d)")),
    ("secret", re.compile(r"(?<!\S)(?=\S*[a-z])(?=\S*[A-Z])(?=\S*\d)(?=\S*[!@#$%^&*])[^\s()\[\]/=]{8,40}(?!\S)")),
    ("ip", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    ("birthdate", re.compile(r"(?i)\b(?:dob|date of birth)\b\s*:?\s*[^\n]{4,30}")),
    ("address", re.compile(STREET, re.I)),
    ("zip", re.compile(r"\b[A-Z]{2},?\s+\d{5}(?:-\d{4})?\b")),
]
PASSWORD_TALK = re.compile(r"\b(?:password|passcode|passwd|pwd|pw|login|log in|my pin|2fa)\b", re.I)
NAMED = re.compile(r"(?i)\b((?:password|passcode|passwd|pwd|pw|pin|pin code|code)\s*[:=]\s*)(\S[^\n]{0,40})")      # "password: ..." is never harmless
SECRETISH = re.compile(r"(?<!\S)(?=\S*\d)(?=\S*[A-Za-z])[^\s/]{7,40}(?!\S)")
LABELLED = re.compile(r"(?i)\b((?:password|passcode|pwd|pw|pin)\s*(?:is|:|=)\s*)(\S+)")
URL = re.compile(r"(?i)(?:https?://|www\.|magnet:)\S+|\b(?:[\w-]+\.)+(?:com|org|net|gg|io|me|co|be|tv|app|dev|ly|link|site|xyz)/\S*")


def allowed(text):
    return any(k in text.lower() for k in KEEP if len(k) > 3)


def cost(text):
    """Rough number of tokens. Emoji and other alphabets take more than English letters."""
    plain = sum(c < "\u0100" for c in text)
    return int(plain / 3 + 1.5 * (len(text) - plain)) + 1


def stranger(name):
    """Name tag for somebody who isn't in the setup. Never the same as a person the model imitates."""
    n = (re.findall(r"[^\W\d_]+", name or "") or ["Someone"])[0][:20]
    return f"{n} 2" if n.lower() in {x.lower() for x in EVERYONE} else n


GIF_LINK = re.compile(r"https?://(?:www\.)?(?:tenor\.com/view/|giphy\.com/gifs/)([\w-]+)\S*")


def gif(name):
    """mike-tyson-mike-gif-1234.mp4 -> [gif: mike tyson mike]"""
    words = [w for w in re.sub(r"(\.\w{3,4})+$", "", name or "").lower().split("-") if w.isalpha() and w not in ("gif", "gifs")]
    return f"[gif: {' '.join(words[:6])}]" if len(words) > 1 else "[gif]"


def scrub(text, near_password, log):
    def sub(kind, rx, s):
        def f(m):
            if allowed(m.group()) or (kind == "address" and NOT_STREET.search(m.group())):
                return m.group()
            log.append(kind)
            return f"[{kind}]"
        return rx.sub(f, s)
    def named(m):
        if allowed(m.group(2)) or m.group(2).startswith("["): return m.group()
        log.append("secret"); return m.group(1) + "[secret]"
    text = NAMED.sub(named, text)
    for kind, rx in RULES:
        text = sub(kind, rx, text)
    if near_password:
        text = sub("secret", SECRETISH, text)

        def labelled(m):
            v = m.group(2)
            if allowed(v) or v.startswith("[") or not re.search(r"\d|[^\w\s.,!?'\"]", v.strip(".,!?'\"")):
                return m.group()
            log.append("secret")
            return m.group(1) + "[secret]"
        text = LABELLED.sub(labelled, text)
    return text


# ---------------------------------------------------------------- reading
def tg_text(t):
    return t if isinstance(t, str) else "".join(x if isinstance(x, str) else x.get("text", "") for x in t)


def file_hash(base, rel):
    p = os.path.realpath(os.path.join(base, rel or "")); base = os.path.realpath(base)
    if not p.startswith(base + os.sep): return None       # an export can't point at files outside its folder
    if not rel or rel.startswith("(") or not os.path.isfile(p):
        return None
    with open(p, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


MEDIA = {"video_file": "[video]", "animation": "[gif]", "voice_message": "[voice message]",
         "video_message": "[video message]", "audio_file": "[audio]"}


def load(path):
    """-> (label, messages); each message: id, t, who, text, media, reply, sticker"""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    base, out = os.path.dirname(path), []
    if "channel" in d:
        group = d["channel"].get("type", "") != "DirectTextChat"
        for m in d["messages"]:
            if m["type"] not in ("Default", "Reply") or m["author"].get("isBot"):
                continue
            media = []
            for a in m.get("attachments") or []:
                ext = os.path.splitext(a.get("fileName", ""))[1].lower()
                media.append("[video]" if ext in (".mp4", ".mov", ".webm") else "[gif]" if ext == ".gif"
                             else "[photo]" if ext in (".png", ".jpg", ".jpeg", ".webp", ".heic") else "[file]")
            media += ["[sticker]"] * len(m.get("stickers") or [])
            out.append(dict(id=m["id"], t=datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).timestamp(),
                            who=IDS.get(m["author"]["id"]) or stranger(m["author"].get("nickname") or m["author"]["name"]), ok=IDS.get(m["author"]["id"]) in IMITATE,
                            text=m.get("content") or "", media=media,
                            reply=(m.get("reference") or {}).get("messageId"), sticker=None))
        return f"Discord {'group' if group else 'DM'}", out
    group = d.get("type") != "personal_chat"
    for m in d["messages"]:
        if m.get("type") != "message":
            continue
        media, sticker, text = [], None, tg_text(m.get("text", ""))
        if m.get("forwarded_from"):
            text, media = "", ["[forwarded post]"]      # not their own words
        elif m.get("media_type") == "sticker":
            sticker = (file_hash(base, m.get("file")), m.get("sticker_emoji") or "", os.path.join(base, m.get("file") or ""))
        elif m.get("photo"):
            media = ["[photo]"]
        elif m.get("media_type"):
            media = [gif(m.get("file_name")) if m["media_type"] == "animation" else MEDIA.get(m["media_type"], "[file]")]
        elif m.get("file"):
            media = ["[file]"]
        out.append(dict(id=m["id"], t=float(m["date_unixtime"]),
                        who=IDS.get(m.get("from_id")) or stranger(m.get("from")), ok=IDS.get(m.get("from_id")) in IMITATE,
                        text=text, media=media, reply=m.get("reply_to_message_id"), sticker=sticker))
    return f"Telegram {'group' if group else 'DM'}", out


# ---------------------------------------------------------------- building
def main(src, dst):
    os.makedirs(dst, exist_ok=True)
    chats = [(p, *load(p)) for p in sorted(glob.glob(os.path.join(src, "**", "*.json"), recursive=True))]

    uses = collections.Counter(m["sticker"][0] for _, _, ms in chats for m in ms if m["sticker"] and m["sticker"][0])
    tags = {h: f"[sticker {i}]" for i, (h, n) in enumerate(uses.most_common(), 1) if n >= STICKER_MIN}
    smap, no_file = {}, 0
    redactions, common = [], collections.Counter()

    for path, _, ms in chats:
        name = os.path.relpath(path, src)
        ms.sort(key=lambda m: m["t"])
        hot = [i for i, m in enumerate(ms) if PASSWORD_TALK.search(m["text"])]
        near = {j for i in hot for j in range(i - 8, i + 9) if 0 <= j < len(ms) and abs(ms[j]["t"] - ms[i]["t"]) < 3600}
        for i, m in enumerate(ms):
            log = []
            text = URL.sub("[link]", GIF_LINK.sub(lambda g: gif(g.group(1)), m["text"]))
            text = scrub(text, i in near, log)
            redactions += [(name, m["id"], m["who"], k) for k in log]
            if m["sticker"]:
                h, emoji, f = m["sticker"]
                no_file += h is None
                tag = tags.get(h) or (f"[sticker {emoji}]" if emoji else "[sticker]")
                if h in tags:
                    smap[tag] = dict(file=os.path.abspath(f), emoji=emoji, uses=uses[h])
                m["media"] = [tag]
            m["line"] = re.sub(r"\s*\n\s*", " ", " ".join(m["media"] + [text.strip()]).strip())      # one message is one line, like in the app
            m["paste"] = len(m["line"]) > PASTE_CHARS
            if m["paste"]:
                m["line"] = m["line"][:PASTE_CHARS // 2].rstrip() + " [...]"
            common[(m["who"], m["line"].lower())] += 1

    train, val, stats, val_stats = [], [], collections.Counter(), collections.Counter()
    for path, label, ms in chats:
        ms = [m for m in ms if m["line"]]
        pos = {m["id"]: i for i, m in enumerate(ms)}
        sessions, base = [], 0
        for i, m in enumerate(ms):
            if not sessions or m["t"] - ms[i - 1]["t"] > SESSION_GAP:
                sessions.append([]); base = i
            quote, j = "", pos.get(m["reply"])
            if j is not None and i - j > 3:             # only when it isn't obvious from the lines above
                q = ms[j]["line"]
                quote = f' (to {ms[j]["who"]}: "{q[:50]}{"..." if len(q) > 50 else ""}")'
            learn = m["ok"] and not m["paste"]
            if learn and common[(m["who"], m["line"].lower())] > THIN_OVER and random.random() < THIN:
                learn = False
            for before in sessions[-1][-2:]:            # an answer to an unseen photo looks like nonsense: read it, don't learn it
                if before["m"]["who"] != m["who"] and BLIND.fullmatch(before["m"]["line"]): learn = False
            sessions[-1].append(dict(m=m, quote=quote, learn=learn, at=i - base, to=j - base if quote else 0, quote_ok=quote and ms[j]["ok"],
                                     cost=cost(f'{m["who"]}{quote}: {m["line"]}\n')))

        pieces = []
        for sess in sessions:
            who = list(dict.fromkeys(x["m"]["who"] for x in sess))
            if len(who) < 2:
                continue                                  # nobody answered
            year = datetime.fromtimestamp(sess[0]["m"]["t"], timezone.utc).year
            start = 0
            while start < len(sess):
                head = f"[{label} | {year} | {', '.join(sorted(who))}{' | continued' if start else ''}]\n"
                first, size = start, cost(head)
                while first > max(0, start - OVERLAP) and size + sess[first - 1]["cost"] < CHUNK_TOKENS // 4: first -= 1; size += sess[first]["cost"]
                segs, end, count = [[head, False]], start, collections.Counter()
                while end < len(sess) and (end == start or size + sess[end]["cost"] <= CHUNK_TOKENS): size += sess[end]["cost"]; end += 1
                for k in range(first, end):
                    x, new = sess[k], k >= start; name, text = x["m"]["who"], f': {x["m"]["line"]}\n'; learn = bool(x["learn"] and new)
                    # the name tag is trained too, so the model learns who tends to speak next. A quote is only trained if the quoted
                    # message is visible above (otherwise it learns to invent quotes) and its writer agreed to be imitated
                    if learn and x["quote"] and not (x["quote_ok"] and x["to"] >= first): segs += [[name + x["quote"], False], [text, True]]
                    else: segs.append([name + x["quote"] + text, learn])
                    if new: count["_lines"] += 1; count[name] += learn
                if any(t for _, t in segs): pieces.append((dict(source=os.path.relpath(path, src), year=year, segments=segs), count))
                start = end
        # the newest few percent of every chat is held back for testing
        want, held = VAL_SHARE * sum(sum(c.values()) - c["_lines"] for _, c in pieces), 0
        while len(pieces) > 10 and held < want:
            row, c = pieces.pop(); val.append(row); val_stats.update(c); held += sum(c.values()) - c["_lines"]
        for row, c in pieces: train.append(row); stats.update(c)

    random.shuffle(train)
    for fn, rows in (("train.jsonl", train), ("val.jsonl", val)):
        with open(os.path.join(dst, fn), "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    with open(os.path.join(dst, "preview.txt"), "w", encoding="utf-8") as fh:
        for r in train[:12]:
            fh.write("".join(("" if t else "~ ") + s for s, t in r["segments"]) + "\n" + "-" * 60 + "\n")
    with open(os.path.join(dst, "stickers.json"), "w", encoding="utf-8") as fh:
        json.dump(smap, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(dst, "redactions.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh); w.writerow(["file", "message_id", "sender", "kind"]); w.writerows(redactions)

    with open(os.path.join(dst, "info.json"), "w", encoding="utf-8") as fh:
        seen = collections.Counter(r["year"] for r in train)
        json.dump(dict(years=[y for y in sorted(seen) if seen[y] >= max(1, max(seen.values()) // 50)], lines={n: stats[n] for n in IMITATE},
                       app=collections.Counter(l.split()[0] for _, l, ms in chats for _ in ms).most_common(1)[0][0] if chats else "Telegram"), fh)

    chars = sum(len(s) for r in train for s, _ in r["segments"])
    learned = sum(len(s) for r in train for s, t in r["segments"] if t)
    print(f"train chunks {len(train)} | val chunks {len(val)} | ~{chars // 4:,} tokens, ~{learned // 4:,} trained on")
    print("messages:", stats["_lines"] + val_stats["_lines"]); print("learned from:", {n: stats[n] for n in IMITATE}); print("held back for testing:", {n: val_stats[n] for n in IMITATE})
    print("private things removed:", len(redactions)); print("redacted:", dict(collections.Counter(k for *_, k in redactions).most_common()))
    print(f"stickers: {len(uses)} different with a file, {len(tags)} tagged {[uses[h] for h in tags]}, {no_file} sent without a file")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1], sys.argv[2])
