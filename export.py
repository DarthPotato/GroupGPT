"""Merge the trained add-on into the full model and register it with Ollama.

    work\\venv\\Scripts\\python.exe export.py --base work\\models\\ministral-full
        --lora work\\runs\\model\\best --work work\\export --name groupchat
"""
import argparse, glob, json, os, re, shutil, subprocess, sys
import torch
from safetensors import safe_open
from safetensors.torch import save_file
from config import EVERYONE, ME, OTHERS, YEARS

ap = argparse.ArgumentParser()
ap.add_argument("--base", required=True); ap.add_argument("--lora", required=True)
ap.add_argument("--work", required=True); ap.add_argument("--name", default="groupchat")
ap.add_argument("--tools", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "work", "tools")); ap.add_argument("--quant", default="Q4_K_M")
a = ap.parse_args()
KEY = re.compile(r"layers\.\d+\.(?:self_attn|mlp)\.\w+")
dev = "cuda" if torch.cuda.is_available() else "cpu"

cfg = json.load(open(os.path.join(a.lora, "adapter_config.json")))
scale = cfg["lora_alpha"] / (cfg["r"] ** 0.5 if cfg.get("use_rslora") else cfg["r"])
lora = {}
with safe_open(os.path.join(a.lora, "adapter_model.safetensors"), "pt") as f:
    for k in f.keys():
        lora.setdefault(KEY.search(k).group(), {})["A" if "lora_A" in k else "B"] = f.get_tensor(k)
print(f"{len(lora)} trained layers, scale {scale}")

merged = os.path.join(a.work, "merged"); shutil.rmtree(merged, ignore_errors=True); os.makedirs(merged)      # leftovers of a stopped export
left = set(lora)
for shard in sorted(glob.glob(os.path.join(a.base, "model*.safetensors"))):
    out = {}
    with safe_open(shard, "pt") as f:
        for k in f.keys():
            t = f.get_tensor(k); m = KEY.search(k)
            if m and k.endswith(".weight") and "vision" not in k and m.group() in lora:
                p = lora[m.group()]
                t = (t.to(dev, torch.float32) + scale * (p["B"].to(dev, torch.float32) @ p["A"].to(dev, torch.float32))).to(torch.bfloat16).cpu()
                left.discard(m.group())
            out[k] = t
    save_file(out, os.path.join(merged, os.path.basename(shard)), metadata={"format": "pt"}); del out
    print("merged", os.path.basename(shard), flush=True)
if left:
    sys.exit(f"{len(left)} trained layers found no match in the base model, e.g. {sorted(left)[:3]}")
for f in glob.glob(os.path.join(a.base, "*")):
    if os.path.isfile(f) and not f.endswith(".safetensors"):
        shutil.copy(f, merged)

big, small = os.path.join(a.work, "full.gguf"), os.path.join(a.work, f"{a.name}-{a.quant}.gguf"); part = small + ".part"
subprocess.run([sys.executable, os.path.join(a.tools, "llama-src", "convert_hf_to_gguf.py"), merged, "--outtype", "bf16", "--outfile", big], check=True)
shutil.rmtree(merged)                                   # our own temporary copy
subprocess.run([os.path.join(a.tools, "llama-bin", "llama-quantize.exe"), big, part, a.quant], check=True)
os.remove(big)
who, stops = OTHERS[0], [s for n in EVERYONE for s in (f"{n}:", f"{n} (to")] + ["[Telegram", "[Discord"]
with open(os.path.join(a.work, "Modelfile"), "w", encoding="utf-8") as f:      # the template is for Ollama's own app; chat.py doesn't use it
    f.write(f"""FROM {small}
TEMPLATE \"\"\"[Telegram DM | {YEARS[-1]} | {', '.join(sorted((ME, who)))}]
{{{{ range .Messages }}}}{{{{ if eq .Role "user" }}}}{ME}: {{{{ .Content }}}}
{{{{ else if eq .Role "assistant" }}}}{who}: {{{{ .Content }}}}
{{{{ end }}}}{{{{ end }}}}{who}:\"\"\"
PARAMETER temperature 0.8
PARAMETER top_p 0.95
PARAMETER min_p 0.05
PARAMETER repeat_penalty 1.08
PARAMETER num_ctx 4096
PARAMETER num_predict 160
""" + "".join(f'PARAMETER stop "{s}"\n' for s in stops))
os.replace(part, small)                                 # last, so a stopped export never looks finished
print("ready:", small, f"{os.path.getsize(small)/1e9:.1f} GB")
