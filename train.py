"""QLoRA training of one multi-person chat model on the output of prepare.py.

    work\\venv\\Scripts\\python.exe train.py --model work\\models\\ministral-4bit --out work\\runs\\model

--stress runs the longest batches first and stops after a few steps (memory / speed test).
Run the same command again to resume from the last checkpoint. Nothing is uploaded anywhere.
"""
import os
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", UNSLOTH_DISABLE_STATISTICS="1", WANDB_DISABLED="true",
                  TORCHDYNAMO_DISABLE="1", UNSLOTH_COMPILE_DISABLE="1", TOKENIZERS_PARALLELISM="false",
                  PYTORCH_CUDA_ALLOC_CONF="expandable_segments:False")
import argparse, collections, json, math, random, re, shutil, sys, time
from unsloth import FastVisionModel, FastLanguageModel   # must come before torch / transformers
import bitsandbytes as bnb
import torch
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

ap = argparse.ArgumentParser()
ap.add_argument("--model", required=True)
ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset"))
ap.add_argument("--out", required=True)
ap.add_argument("--epochs", type=float, default=1.5)
ap.add_argument("--lr", type=float, default=1e-4)
ap.add_argument("--rank", type=int, default=16)
ap.add_argument("--max-len", type=int, default=2048)
ap.add_argument("--batch-tokens", type=int, default=2048, help="padded tokens per forward pass")
ap.add_argument("--accum", type=int, default=3, help="forward passes per weight update")
ap.add_argument("--evals-per-epoch", type=int, default=4)
ap.add_argument("--stress", type=int, default=0, help="only run this many updates, longest batches first")
ap.add_argument("--text-only", action="store_true", help="the model has no vision part (e.g. Qwen3)")
a = ap.parse_args()
SPEAKER = re.compile(r"[^:(\n]+")

sys.stdout.reconfigure(encoding="utf-8")
if sys.platform == "win32":          # no sleeping while this runs (ends with the script)
    __import__("ctypes").windll.kernel32.SetThreadExecutionState(0x80000001)
os.makedirs(a.out, exist_ok=True)
logf = open(os.path.join(a.out, "log.txt"), "a", encoding="utf-8")


def say(*x):
    s = time.strftime("%H:%M:%S ") + " ".join(map(str, x))
    print(s, flush=True); logf.write(s + "\n"); logf.flush()


# ---------------------------------------------------------------- model
# Without a limit PyTorch hoards memory until Windows moves some of it to normal RAM, and training slows to a crawl.
# With one, it reuses what it has first. Some room is left for the desktop.
_free, _all = torch.cuda.mem_get_info()
torch.cuda.set_per_process_memory_fraction(max(0.5, (_free - 0.6e9) / _all))
Fast = FastLanguageModel if a.text_only else FastVisionModel
model, tok = Fast.from_pretrained(a.model, max_seq_length=a.max_len, load_in_4bit=True, dtype=torch.bfloat16,
                                  use_gradient_checkpointing="unsloth", local_files_only=True)
tok = getattr(tok, "tokenizer", tok)
common = dict(r=a.rank, lora_alpha=a.rank, lora_dropout=0, bias="none", random_state=7, use_gradient_checkpointing="unsloth")
if a.text_only:
    model = Fast.get_peft_model(model, target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"], **common)
else:
    model = Fast.get_peft_model(model, finetune_vision_layers=False, finetune_language_layers=True,
                                finetune_attention_modules=True, finetune_mlp_modules=True, **common)
core = model.base_model.model            # ...ForConditionalGeneration / ...ForCausalLM
if not a.text_only:                      # text only: the image part just wastes GPU memory
    for part in ("vision_tower", "multi_modal_projector"):
        if hasattr(core.model, part):
            getattr(core.model, part).to("cpu")
torch.cuda.empty_cache()
params = [p for p in model.parameters() if p.requires_grad]
say(f"trainable parameters {sum(p.numel() for p in params)/1e6:.1f}M | GPU after load {torch.cuda.memory_allocated()/1e9:.2f} GB")


# ---------------------------------------------------------------- data
cut = 0


def encode(row):
    last = None
    ids, w, who = [tok.bos_token_id] if tok.bos_token_id is not None else [], [], []
    w, who = [0.0] * len(ids), [None] * len(ids)
    for text, learn in row["segments"]:
        t = tok(text, add_special_tokens=False)["input_ids"]
        m = SPEAKER.match(text); last = m.group().strip() if m else last       # ": text" belongs to the name before it
        ids += t; w += [1.0 if learn else 0.0] * len(t); who += [last if learn else None] * len(t)
    global cut; cut += len(ids) > a.max_len
    return ids[:a.max_len], w[:a.max_len], who[:a.max_len]


def read(name):
    with open(os.path.join(a.data, name), encoding="utf-8") as fh:
        rows = [encode(json.loads(l)) for l in fh]
    return [r for r in rows if sum(r[1]) > 0]


train, val = read("train.jsonl"), read("val.jsonl")
if not train or not val: sys.exit("Only a handful of messages can be used. That is too little to train on.")
if cut: say(f"{cut} pieces were longer than {a.max_len} tokens and lost their end")
# people who wrote less count for more, so nobody drowns out the others. The average weight stays 1
_n = collections.Counter(n for r in train for n in r[2] if n); _mid = sorted(_n.values())[len(_n) // 2]
WEIGHT = {k: min(1.6, max(0.6, (_mid / v) ** 0.4)) for k, v in _n.items()}
_avg = sum(WEIGHT[k] * v for k, v in _n.items()) / sum(_n.values()); WEIGHT = {k: v / _avg for k, v in WEIGHT.items()}
for r in train: r[1][:] = [WEIGHT[n] if x else 0.0 for x, n in zip(r[1], r[2])]
say("weights", {k: round(v, 2) for k, v in WEIGHT.items()})
say(f"train {len(train)} chunks, {sum(len(r[0]) for r in train):,} tokens | val {len(val)} chunks | longest {max(len(r[0]) for r in train)}")


def batches(rows, rng=None):
    """Group chunks of similar length so little is wasted on padding."""
    order = sorted(range(len(rows)), key=lambda i: len(rows[i][0]) + (rng.random() * 40 if rng else 0))
    out, cur = [], []
    for i in order:
        if cur and max(len(rows[j][0]) for j in cur + [i]) * (len(cur) + 1) > a.batch_tokens:
            out.append(cur); cur = []
        cur.append(i)
    out.append(cur)
    if rng:
        rng.shuffle(out)
    return out


def collate(rows, idx):
    n = max(len(rows[i][0]) for i in idx)
    ids = torch.full((len(idx), n), tok.pad_token_id or 0); mask = torch.zeros((len(idx), n), dtype=torch.long); w = torch.zeros((len(idx), n))
    for k, i in enumerate(idx):
        r = rows[i]; m = len(r[0])
        ids[k, :m] = torch.tensor(r[0]); mask[k, :m] = 1; w[k, :m] = torch.tensor(r[1])
    return ids.cuda(), mask.cuda(), w.cuda()


def token_losses(ids, mask, keep):
    """Loss for the wanted positions only, so the huge vocabulary layer never sees the rest."""
    h = core.model(input_ids=ids, attention_mask=mask, use_cache=False).last_hidden_state[:, :-1][keep]
    y = ids[:, 1:][keep]

    def part(h, y):
        return F.cross_entropy(core.lm_head(h).float(), y, reduction="none")
    return torch.cat([checkpoint(part, h[i:i + 256], y[i:i + 256], use_reentrant=False) for i in range(0, len(y), 256)])


@torch.no_grad()
def evaluate():
    model.eval()
    tot, n = collections.Counter(), collections.Counter()
    for idx in batches(val):
        ids, mask, w = collate(val, idx)
        keep = w[:, 1:] > 0
        with torch.autocast("cuda", dtype=torch.bfloat16):
            l = token_losses(ids, mask, keep).tolist()
        names = [val[i][2][p + 1] for k, i in enumerate(idx) for p in range(len(val[i][0]) - 1) if val[i][1][p + 1] > 0]
        for x, name in zip(l, names, strict=True):
            tot[name] += x; n[name] += 1
    model.train(); torch.cuda.empty_cache()
    per = {k: tot[k] / n[k] for k in sorted(n)}
    return sum(per.values()) / len(per), per      # every person counts equally


# ---------------------------------------------------------------- loop
opt = bnb.optim.AdamW8bit(params, lr=a.lr, weight_decay=0.01)
# every pass groups the pieces a little differently, so count the updates of each pass instead of assuming they are equal
passes = [math.ceil(len(batches(train, random.Random(100 + e))) / a.accum) for e in range(max(1, math.ceil(a.epochs)))]
per_epoch = passes[0]
total = min(sum(passes), max(1, round(per_epoch * a.epochs)))
SETTINGS = dict(rank=a.rank, lr=a.lr, epochs=a.epochs, max_len=a.max_len, batch=a.batch_tokens, accum=a.accum, pieces=len(train), tokens=sum(len(r[0]) for r in train))
eval_every = max(1, per_epoch // a.evals_per_epoch)


def lr_at(s):
    warm = min(30, total // 10 + 1)
    return a.lr * ((s + 1) / warm if s < warm else 0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, total - warm))))


step, best, worse = 0, float("inf"), 0
state = os.path.join(a.out, "state.pt"); BEST = os.path.join(a.out, "best")
if not os.path.exists(BEST) and os.path.exists(os.path.join(BEST + "-new", "complete")): os.replace(BEST + "-new", BEST)      # stopped in the middle of the swap


def checkpoint_now():
    tmp = state + ".tmp"
    torch.save(dict(lora={k: p.detach().cpu() for k, p in model.named_parameters() if p.requires_grad}, opt=opt.state_dict(),
                    step=step, best=best, worse=worse, settings=SETTINGS), tmp)
    os.replace(tmp, state)


st = torch.load(state, map_location="cpu", weights_only=False) if os.path.exists(state) and not a.stress else None
if st and st.get("settings") != SETTINGS:
    say("the settings or the data changed since the last save, starting over"); st = None; shutil.rmtree(BEST, ignore_errors=True)
if st:
    named = dict(model.named_parameters())
    for k, v in st["lora"].items():
        named[k].data.copy_(v)
    opt.load_state_dict(st["opt"]); step, best, worse = st["step"], st["best"], st["worse"]; st = None; torch.cuda.empty_cache()
    say(f"resumed at update {step}/{total}")
elif not a.stress:
    s, per = evaluate(); best = s                     # anything worse than the untouched model is never kept
    say(f"before training: val {s:.3f}", {k: round(v, 3) for k, v in per.items()})

model.train()
say(f"{per_epoch} updates per epoch, {total} in total, testing every {eval_every}")
t0, toks, run, first = time.time(), 0, [], step
torch.cuda.reset_peak_memory_stats()
stop, saved = worse >= 3, time.time()
while step < total and not stop:
    ep, done = 0, step                                  # which pass, and how far into it
    while done >= passes[ep]: done -= passes[ep]; ep += 1
    b = batches(train, random.Random(100 + ep))
    if a.stress:
        b = sorted(b, key=lambda x: -max(len(train[i][0]) for i in x) * len(x))
    for g in range(done * a.accum, len(b), a.accum):
        group = [collate(train, i) for i in b[g:g + a.accum]]
        denom = max(1, sum((w[:, 1:] > 0).sum() for _, _, w in group))
        for gr in opt.param_groups:
            gr["lr"] = lr_at(step)
        loss_sum = 0.0
        for ids, mask, w in group:
            keep = w[:, 1:] > 0
            with torch.autocast("cuda", dtype=torch.bfloat16):
                l = token_losses(ids, mask, keep)
            loss = (l * w[:, 1:][keep]).sum() / denom
            loss.backward()
            loss_sum += loss.item(); toks += int(mask.sum())
        if not math.isfinite(loss_sum):
            raise SystemExit(f"loss became {loss_sum} at update {step}")
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step(); opt.zero_grad(set_to_none=True)
        step += 1; run.append(loss_sum)
        if step % 10 == 0 or a.stress:
            dt = time.time() - t0
            say(f"update {step}/{total} loss {sum(run)/len(run):.3f} | {toks/dt:.0f} tok/s | peak GPU {torch.cuda.max_memory_reserved()/1e9:.2f} GB"
                f" | about {(total-step)*dt/(step-first)/3600:.1f} h left")
            run = []
        if a.stress and step >= a.stress:
            stop = True; break
        if not a.stress and (step % eval_every == 0 or step == total):
            s, per = evaluate()
            good = s < best
            say(f"== epoch {step/per_epoch:.2f}: val {s:.3f}", {k: round(v, 3) for k, v in per.items()}, "(best so far)" if good else "")
            if good:
                best, worse = s, 0
                shutil.rmtree(BEST + "-new", ignore_errors=True); model.save_pretrained(BEST + "-new"); tok.save_pretrained(BEST + "-new"); open(os.path.join(BEST + "-new", "complete"), "w").close()
                shutil.rmtree(BEST, ignore_errors=True); os.replace(BEST + "-new", BEST)      # never a half-written one
            else:
                worse += 1
            checkpoint_now(); saved = time.time()
            if worse >= 3:
                say("no improvement in 3 tests in a row, stopping early"); stop = True; break
        elif not a.stress and time.time() - saved > 600: checkpoint_now(); saved = time.time()      # at least every 10 minutes
        if step >= total:
            break
say(f"done: {step} updates in {(time.time()-t0)/60:.1f} min, best val {best:.3f}")
if not a.stress and not os.path.exists(BEST): sys.exit("Training didn't make the model any better, so there is nothing to keep. More messages usually help.")
