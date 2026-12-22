"""
Treina a Xenai.

  # Completo (GPU):
  python train.py --config xenai-400m --data data/pt593m --out checkpoints/xenai-400m --compile

  # Mini (CPU):
  python train.py --config xenai-mini --data data/mini --out checkpoints/xenai-mini

  # Continuar um treino interrompido:
  python train.py ... --resume

Por padrão treina 1 época sobre todos os tokens de train.bin
(ex.: 593M tokens -> ~1131 passos de 524.288 tokens).
"""
import argparse
import json
import math
import os
import time
from contextlib import nullcontext
from dataclasses import asdict

import numpy as np
import torch

from xenai import CONFIGS, Xenai, XenaiConfig


def get_batch(data, block, bsz, device):
    ix = torch.randint(len(data) - block - 1, (bsz,))
    x = torch.stack([torch.from_numpy(data[i:i + block].astype(np.int64)) for i in ix])
    y = torch.stack([torch.from_numpy(data[i + 1:i + 1 + block].astype(np.int64)) for i in ix])
    if device == "cuda":
        return x.pin_memory().to(device, non_blocking=True), y.pin_memory().to(device, non_blocking=True)
    return x.to(device), y.to(device)


def lr_at(step, total, warmup, lr, min_lr):
    if step < warmup:
        return lr * (step + 1) / warmup
    if step >= total:
        return min_lr
    r = (step - warmup) / max(1, total - warmup)
    return min_lr + 0.5 * (1 + math.cos(math.pi * r)) * (lr - min_lr)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="xenai-400m", choices=list(CONFIGS))
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--max_tokens", type=int, default=0, help="0 = 1 época de train.bin")
    p.add_argument("--micro_batch", type=int, default=0, help="sobrescreve o micro batch")
    p.add_argument("--batch_tokens", type=int, default=0, help="sobrescreve tokens por passo")
    for k in ("warmup_steps", "eval_interval", "eval_iters", "save_interval"):
        p.add_argument(f"--{k}", type=int, default=0, help=f"sobrescreve {k}")
    p.add_argument("--lr", type=float, default=0, help="sobrescreve a taxa de aprendizado")
    p.add_argument("--device", default="auto")
    p.add_argument("--compile", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--max_minutes", type=float, default=0, help="para e salva após N minutos")
    p.add_argument("--seed", type=int, default=1337)
    args = p.parse_args()

    preset = CONFIGS[args.config]
    mcfg: XenaiConfig = preset["model"]
    tcfg = dict(preset["train"])
    if args.micro_batch:
        tcfg["micro_batch"] = args.micro_batch
    if args.batch_tokens:
        tcfg["batch_tokens"] = args.batch_tokens
    for k in ("warmup_steps", "eval_interval", "eval_iters", "save_interval"):
        if getattr(args, k):
            tcfg[k] = getattr(args, k)
    if args.lr:
        tcfg["lr"], tcfg["min_lr"] = args.lr, args.lr / 10

    device = ("cuda" if torch.cuda.is_available() else "cpu") if args.device == "auto" else args.device
    torch.manual_seed(args.seed)
    if device == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    use_bf16 = device == "cuda" and torch.cuda.is_bf16_supported()
    ctx = torch.autocast("cuda", dtype=torch.bfloat16) if use_bf16 else nullcontext()

    meta = json.load(open(os.path.join(args.data, "meta.json")))
    assert meta["vocab_size"] == mcfg.vocab_size, \
        f"vocab do tokenizador ({meta['vocab_size']}) != vocab do modelo ({mcfg.vocab_size})"
    train = np.memmap(os.path.join(args.data, "train.bin"), dtype=np.uint16, mode="r")
    val = np.memmap(os.path.join(args.data, "val.bin"), dtype=np.uint16, mode="r")

    block, mb = mcfg.block_size, tcfg["micro_batch"]
    accum = max(1, tcfg["batch_tokens"] // (block * mb))
    tokens_per_step = block * mb * accum
    max_tokens = args.max_tokens or len(train)
    total_steps = max(1, max_tokens // tokens_per_step)

    os.makedirs(args.out, exist_ok=True)
    model = Xenai(mcfg).to(device)
    opt = model.configure_optimizer(tcfg["weight_decay"], tcfg["lr"], (0.9, 0.95), device)
    step, best_val = 0, float("inf")
    ck_path = os.path.join(args.out, "last.pt")
    if args.resume and os.path.exists(ck_path):
        ck = torch.load(ck_path, map_location=device)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"])
        step, best_val = ck["step"], ck.get("best_val", best_val)
        print(f"Retomando do passo {step}")

    n_params = model.num_params()
    print(f"Xenai [{args.config}] | {n_params/1e6:.1f}M parâmetros | device={device} bf16={use_bf16}")
    print(f"Dados: {len(train):,} tokens treino, {len(val):,} validação")
    print(f"Batch: {mb}x{block} x accum {accum} = {tokens_per_step:,} tokens/passo | "
          f"{total_steps} passos = {total_steps*tokens_per_step:,} tokens")
    print(f"Custo estimado: {6*n_params*total_steps*tokens_per_step:.2e} FLOPs")

    raw_model = model
    if args.compile:
        model = torch.compile(model)

    @torch.no_grad()
    def evaluate():
        model.eval()
        out = {}
        for name, d in (("train", train), ("val", val)):
            ls = []
            for _ in range(tcfg["eval_iters"]):
                x, y = get_batch(d, block, mb, device)
                with ctx:
                    _, loss = model(x, y)
                ls.append(loss.item())
            out[name] = float(np.mean(ls))
        model.train()
        return out

    def save(path, extra=None):
        torch.save(dict(model=raw_model.state_dict(), opt=opt.state_dict(), step=step,
                        best_val=best_val, model_config=asdict(mcfg), config_name=args.config,
                        **(extra or {})), path)

    log = open(os.path.join(args.out, "log.jsonl"), "a")
    t_start = time.time()
    t0 = time.time()
    x, y = get_batch(train, block, mb, device)
    while step < total_steps:
        lr = lr_at(step, total_steps, tcfg["warmup_steps"], tcfg["lr"], tcfg["min_lr"])
        for g in opt.param_groups:
            g["lr"] = lr

        if step % tcfg["eval_interval"] == 0 or step == total_steps - 1:
            ev = evaluate()
            print(f"== passo {step}: loss treino {ev['train']:.4f} | val {ev['val']:.4f} "
                  f"| ppl val {math.exp(ev['val']):.1f}")
            log.write(json.dumps(dict(step=step, eval=ev, tokens=step*tokens_per_step)) + "\n"); log.flush()
            if ev["val"] < best_val:
                best_val = ev["val"]
                save(os.path.join(args.out, "best.pt"))

        loss_acc = 0.0
        for _ in range(accum):
            with ctx:
                _, loss = model(x, y)
                loss = loss / accum
            x, y = get_batch(train, block, mb, device)
            loss.backward()
            loss_acc += loss.item()
        norm = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        step += 1

        dt = time.time() - t0; t0 = time.time()
        tps = tokens_per_step / dt
        eta = (total_steps - step) * dt / 60
        print(f"passo {step}/{total_steps} | loss {loss_acc:.4f} | lr {lr:.2e} | norm {norm:.2f} "
              f"| {tps:,.0f} tok/s | ETA {eta:.1f} min", flush=True)
        log.write(json.dumps(dict(step=step, loss=loss_acc, lr=lr, tok_s=tps)) + "\n")

        if step % tcfg["save_interval"] == 0:
            save(ck_path)
        if args.max_minutes and (time.time() - t_start) / 60 > args.max_minutes:
            print("Tempo máximo atingido, salvando e parando.")
            break

    ev = evaluate()
    print(f"FIM: loss treino {ev['train']:.4f} | val {ev['val']:.4f} | ppl {math.exp(ev['val']):.1f}")
    log.write(json.dumps(dict(step=step, eval=ev, final=True)) + "\n"); log.close()
    if ev["val"] < best_val:
        best_val = ev["val"]
        save(os.path.join(args.out, "best.pt"))
    save(ck_path)
    # cópia do tokenizador junto do modelo
    import shutil
    shutil.copy(os.path.join(args.data, "tokenizer.json"), os.path.join(args.out, "tokenizer.json"))
    print(f"Modelo salvo em {args.out}")


if __name__ == "__main__":
    main()
