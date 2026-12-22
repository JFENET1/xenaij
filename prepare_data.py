"""
Prepara os dados de treino da Xenai:
  1. Baixa texto (Hugging Face em streaming, ou arquivos .txt locais)
  2. Treina um tokenizador BPE (byte-level) próprio da Xenai
  3. Tokeniza até atingir a quantidade de tokens pedida e grava train.bin / val.bin

Exemplos:
  # Completo: 593M tokens de português (FineWeb-2)
  python prepare_data.py --out data/pt593m --target_tokens 593000000 --vocab_size 32768

  # Mini (para CPU)
  python prepare_data.py --out data/mini --target_tokens 5000000 --vocab_size 8192

  # A partir dos seus próprios .txt
  python prepare_data.py --source txt --txt_dir meus_textos/ --out data/meu --target_tokens 50000000
"""
import argparse
import glob
import json
import os
import time

import numpy as np
from tokenizers import Tokenizer, decoders, models, normalizers, pre_tokenizers, trainers

SPECIAL = ["<|endoftext|>", "<|pad|>", "<|user|>", "<|assistant|>", "<|system|>"]


def iter_hf(dataset, config, split, min_chars):
    from datasets import load_dataset
    ds = load_dataset(dataset, name=config, split=split, streaming=True)
    for ex in ds:
        t = ex.get("text") or ""
        if len(t) >= min_chars:
            yield t


def iter_txt(txt_dir, min_chars):
    files = sorted(glob.glob(os.path.join(txt_dir, "**", "*.txt"), recursive=True))
    if not files:
        raise SystemExit(f"Nenhum .txt encontrado em {txt_dir}")
    for f in files:
        with open(f, encoding="utf-8", errors="ignore") as fh:
            # cada parágrafo separado por linha em branco vira um "documento"
            buf = []
            for line in fh:
                if line.strip():
                    buf.append(line.rstrip("\n"))
                elif buf:
                    t = "\n".join(buf)
                    buf = []
                    if len(t) >= min_chars:
                        yield t
            if buf:
                t = "\n".join(buf)
                if len(t) >= min_chars:
                    yield t


def make_iter(args):
    if args.source == "hf":
        return iter_hf(args.hf_dataset, args.hf_config, args.hf_split, args.min_chars)
    return iter_txt(args.txt_dir, args.min_chars)


def train_tokenizer(docs, vocab_size):
    tok = Tokenizer(models.BPE(byte_fallback=False))
    tok.normalizer = normalizers.NFC()
    tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tok.decoder = decoders.ByteLevel()
    trainer = trainers.BpeTrainer(
        vocab_size=vocab_size,
        min_frequency=2,
        special_tokens=SPECIAL,
        initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
        show_progress=True,
    )
    tok.train_from_iterator(docs, trainer=trainer, length=len(docs))
    return tok


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=["hf", "txt"], default="hf")
    p.add_argument("--hf_dataset", default="HuggingFaceFW/fineweb-2")
    p.add_argument("--hf_config", default="por_Latn")
    p.add_argument("--hf_split", default="train")
    p.add_argument("--txt_dir", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--target_tokens", type=int, default=593_000_000)
    p.add_argument("--vocab_size", type=int, default=32768)
    p.add_argument("--tokenizer_docs", type=int, default=200_000,
                   help="quantos documentos usar para treinar o tokenizador")
    p.add_argument("--val_fraction", type=float, default=0.005)
    p.add_argument("--min_chars", type=int, default=200)
    p.add_argument("--batch_docs", type=int, default=2000)
    args = p.parse_args()

    assert args.vocab_size <= 65535, "uint16 exige vocab_size <= 65535"
    os.makedirs(args.out, exist_ok=True)
    it = make_iter(args)

    # ---- 1) tokenizador ----
    print(f"[1/2] Coletando {args.tokenizer_docs:,} documentos para o tokenizador...")
    first_docs = []
    for t in it:
        first_docs.append(t)
        if len(first_docs) >= args.tokenizer_docs:
            break
    print(f"      {len(first_docs):,} docs. Treinando BPE com vocab {args.vocab_size}...")
    tok = train_tokenizer(first_docs, args.vocab_size)
    tok_path = os.path.join(args.out, "tokenizer.json")
    tok.save(tok_path)
    eos = tok.token_to_id("<|endoftext|>")
    print(f"      tokenizador salvo em {tok_path} (eos={eos})")

    # ---- 2) tokenização ----
    val_target = int(args.target_tokens * args.val_fraction)
    train_target = args.target_tokens - val_target
    print(f"[2/2] Tokenizando: {train_target:,} treino + {val_target:,} validação")

    f_val = open(os.path.join(args.out, "val.bin"), "wb")
    f_train = open(os.path.join(args.out, "train.bin"), "wb")
    n_val = n_train = n_docs = 0
    t0 = time.time()

    def docs_all():
        yield from first_docs
        yield from it

    batch = []

    def flush(batch):
        nonlocal n_val, n_train
        encs = tok.encode_batch(batch, add_special_tokens=False)
        for e in encs:
            ids = e.ids + [eos]
            arr = np.asarray(ids, dtype=np.uint16)
            if n_val < val_target:
                f_val.write(arr.tobytes()); n_val += len(arr)
            elif n_train < train_target:
                f_train.write(arr.tobytes()); n_train += len(arr)

    for t in docs_all():
        batch.append(t); n_docs += 1
        if len(batch) >= args.batch_docs:
            flush(batch); batch = []
            el = time.time() - t0
            done = n_val + n_train
            print(f"      {done:,}/{args.target_tokens:,} tokens "
                  f"({100*done/args.target_tokens:.1f}%) | {n_docs:,} docs | {done/el:,.0f} tok/s",
                  flush=True)
            if n_train >= train_target:
                break
    if batch and n_train < train_target:
        flush(batch)
    f_val.close(); f_train.close()

    meta = dict(vocab_size=args.vocab_size, eos_id=eos, train_tokens=n_train, val_tokens=n_val,
                docs=n_docs, source=args.source,
                dataset=f"{args.hf_dataset}/{args.hf_config}" if args.source == "hf" else args.txt_dir)
    with open(os.path.join(args.out, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=2)
    print(f"Pronto! {n_train:,} tokens de treino, {n_val:,} de validação -> {args.out}")
    if n_train < train_target:
        print("AVISO: a fonte de dados acabou antes de atingir o alvo de tokens.")


if __name__ == "__main__":
    main()
    # o streaming do Hugging Face pode deixar threads presas; encerra de vez
    os._exit(0)
