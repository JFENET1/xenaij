"""
Ajuste fino (LoRA) do Qwen2.5-1.5B-Instruct para virar a Xenai.

  python treinar_xenai.py --base base-1.5b --dados dados_xenai.jsonl --saida xenai-chat

Gera:
  xenai-chat/            modelo completo já com o LoRA aplicado (pronto para usar)
  xenai-chat-lora/       só o adaptador LoRA (pequeno, ~35 MB)
"""
import argparse
import json
import math
import random
import time

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer


def encode(tok, messages, max_len):
    """Tokeniza a conversa; só os tokens das respostas da assistente entram na perda."""
    ids = tok.apply_chat_template(messages, tokenize=True, return_dict=True)["input_ids"]
    labels = [-100] * len(ids)
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        start = len(tok.apply_chat_template(messages[:i], tokenize=True, add_generation_prompt=True,
                                            return_dict=True)["input_ids"])
        end = len(tok.apply_chat_template(messages[:i + 1], tokenize=True, return_dict=True)["input_ids"])
        labels[start:end] = ids[start:end]
    return ids[:max_len], labels[:max_len]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="base-1.5b")
    p.add_argument("--dados", default="dados_xenai.jsonl")
    p.add_argument("--saida", default="xenai-chat")
    p.add_argument("--epocas", type=int, default=3)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--batch", type=int, default=4)
    p.add_argument("--max_len", type=int, default=512)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--alvos", default="q_proj,k_proj,v_proj,o_proj",
                   help="camadas que recebem LoRA (só atenção preserva melhor o conhecimento)")
    args = p.parse_args()

    torch.manual_seed(0); random.seed(0)
    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.float32)
    model.gradient_checkpointing_enable()   # economiza memória (cabe em ~15 GB de RAM)
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=args.alvos.split(",")))
    model.print_trainable_parameters()

    data = [encode(tok, json.loads(l)["messages"], args.max_len) for l in open(args.dados, encoding="utf-8")]
    n_tok = sum(len(d[0]) for d in data)
    print(f"{len(data)} exemplos, {n_tok:,} tokens por época")

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.0)
    total = args.epocas * math.ceil(len(data) / args.batch)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / 10) * 0.5 * (1 + math.cos(math.pi * s / total)))
    model.train()
    step, t0 = 0, time.time()
    for ep in range(args.epocas):
        random.shuffle(data)
        for b in range(0, len(data), args.batch):
            batch = data[b:b + args.batch]
            L = max(len(x[0]) for x in batch)
            ids = torch.tensor([x[0] + [tok.pad_token_id] * (L - len(x[0])) for x in batch])
            lab = torch.tensor([x[1] + [-100] * (L - len(x[1])) for x in batch])
            att = torch.tensor([[1] * len(x[0]) + [0] * (L - len(x[0])) for x in batch])
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
            step += 1
            el = time.time() - t0
            print(f"época {ep+1}/{args.epocas} | passo {step}/{total} | perda {loss.item():.4f} "
                  f"| {el/60:.1f} min | ETA {(total-step)*el/step/60:.1f} min", flush=True)

    model.save_pretrained(args.saida + "-lora")
    merged = model.merge_and_unload()
    merged.to(torch.bfloat16).save_pretrained(args.saida)
    tok.save_pretrained(args.saida)
    print(f"Pronto! Modelo salvo em {args.saida}/ e adaptador em {args.saida}-lora/")


if __name__ == "__main__":
    main()
