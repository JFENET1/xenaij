"""
Monta o modelo completo da Xenai: baixa o Qwen2.5-1.5B-Instruct original
e aplica o adaptador LoRA da Xenai (pasta xenai-chat-lora/).

  python montar_modelo.py --lora xenai-chat-lora --saida xenai-chat
"""
import argparse
import os

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE_ID = "Qwen/Qwen2.5-1.5B-Instruct"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default=BASE_ID)
    p.add_argument("--lora", default="xenai-chat-lora")
    p.add_argument("--saida", default="xenai-chat")
    args = p.parse_args()

    if os.path.exists(os.path.join(args.saida, "config.json")):
        print(f"Modelo já existe em {args.saida}/")
        return
    print(f"Baixando {args.base}...")
    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.float32)
    print("Aplicando o ajuste da Xenai...")
    model = PeftModel.from_pretrained(model, args.lora).merge_and_unload()
    model.to(torch.bfloat16).save_pretrained(args.saida)
    tok.save_pretrained(args.saida)
    print(f"Pronto! Xenai montada em {args.saida}/")


if __name__ == "__main__":
    main()
