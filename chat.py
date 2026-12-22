"""
Conversa / gera texto com a Xenai treinada.

  python chat.py --ckpt checkpoints/xenai-mini/best.pt
  python chat.py --ckpt checkpoints/xenai-400m/best.pt --prompt "O Brasil é"

Observação: a Xenai é um modelo *pré-treinado* (completa textos).
Ela continua o que você escreve; para responder como assistente
seria preciso uma etapa extra de ajuste fino com conversas (SFT).
"""
import argparse
import os

import torch
from tokenizers import Tokenizer

from xenai import Xenai, XenaiConfig


def load(ckpt, device):
    ck = torch.load(ckpt, map_location=device)
    model = Xenai(XenaiConfig(**ck["model_config"]))
    model.load_state_dict(ck["model"])
    model.to(device).eval()
    tok = Tokenizer.from_file(os.path.join(os.path.dirname(ckpt), "tokenizer.json"))
    return model, tok


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ckpt", required=True)
    p.add_argument("--prompt", default=None)
    p.add_argument("--max_new_tokens", type=int, default=150)
    p.add_argument("--temperature", type=float, default=0.8)
    p.add_argument("--top_k", type=int, default=50)
    p.add_argument("--top_p", type=float, default=0.95)
    p.add_argument("--repetition_penalty", type=float, default=1.15)
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if args.seed is not None:
        torch.manual_seed(args.seed)
    model, tok = load(args.ckpt, device)
    eos = tok.token_to_id("<|endoftext|>")
    print(f"Xenai carregada ({model.num_params()/1e6:.1f}M parâmetros).")

    def run(prompt):
        ids = tok.encode(prompt).ids or [eos]
        x = torch.tensor([ids], device=device)
        y = model.generate(x, args.max_new_tokens, args.temperature, args.top_k, args.top_p,
                           args.repetition_penalty, eos_id=eos)
        return tok.decode(y[0].tolist())

    if args.prompt:
        print(run(args.prompt))
        return
    print("Digite um começo de texto (ou 'sair'):")
    while True:
        try:
            s = input("\nVocê: ").strip()
        except EOFError:
            break
        if s.lower() in ("sair", "exit", "quit"):
            break
        if s:
            print("Xenai:", run(s))


if __name__ == "__main__":
    main()
