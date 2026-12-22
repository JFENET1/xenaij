# Xenai 🧠

Modelo de linguagem próprio, estilo GPT (arquitetura tipo Llama: RMSNorm, RoPE, SwiGLU),
treinado do zero em português.

| Versão | Parâmetros | Camadas | Dimensão | Cabeças | Contexto | Vocabulário |
|---|---|---|---|---|---|---|
| `xenai-400m` | **393M** | 28 | 1024 | 16 | 1024 | 32.768 |
| `xenai-mini` | 13,8M | 6 | 384 | 6 | 256 | 8.192 |

## Arquivos

- `xenai/model.py`: a arquitetura do modelo
- `xenai/configs.py`: as configurações `xenai-400m` e `xenai-mini`
- `prepare_data.py`: baixa o texto, treina o tokenizador e gera `train.bin`/`val.bin`
- `train.py`: treino com checkpoints, retomada, bf16, `torch.compile` e LR com cosseno
- `chat.py`: gerar texto / conversar com o modelo treinado

---

## 🚀 Guia: treinar a Xenai-400M com 593M tokens numa GPU alugada

### Custo e tempo

O treino precisa de cerca de 6 × 393M × 593M ≈ **1,4 × 10¹⁸ FLOPs**.

| GPU | Tempo aproximado | Custo aproximado |
|---|---|---|
| H100 80GB | ~1,5–2 h | US$ 4–8 |
| A100 80GB | ~3–4 h | US$ 5–10 |
| A100 40GB | ~3–4 h | `--micro_batch 8` |
| RTX 4090 24GB | ~8–10 h | `--micro_batch 4` |

Tem também o preparo dos dados: cerca de 30–60 min de download e tokenização, que roda na CPU da máquina alugada.

### Passo 1: alugar uma GPU

Pode ser no RunPod, Vast.ai, Lambda Labs ou Google Colab Pro. Escolha uma máquina com:
- imagem com **PyTorch**;
- pelo menos **30 GB de disco**.

### Passo 2: enviar o projeto e instalar

```bash
# copie a pasta xenai/ para a máquina (scp, git, upload...)
cd xenai
pip install -r requirements.txt
```

### Passo 3: preparar os 593M tokens (português, FineWeb-2)

```bash
python prepare_data.py --out data/pt593m --target_tokens 593000000 --vocab_size 32768
```

O resultado fica em `data/pt593m/`: `train.bin` (~1,2 GB), `val.bin` e `tokenizer.json`.

### Passo 4: treinar

```bash
python train.py --config xenai-400m --data data/pt593m --out checkpoints/xenai-400m --compile
```

- Faz 1 época sobre os 593M tokens: **~1131 passos de 524.288 tokens**.
- Salva `best.pt` (o de menor perda de validação) e `last.pt` (para retomar).
- **Se faltar memória** ("CUDA out of memory"), use `--micro_batch 8` ou `--micro_batch 4`. O lote total continua igual graças à acumulação de gradiente.
- **Se cair a conexão**, rode o mesmo comando com `--resume`.
- Dica: rode dentro de `tmux` ou com `nohup ... &` para o treino não parar se você fechar o terminal.

### Passo 5: testar

```bash
python chat.py --ckpt checkpoints/xenai-400m/best.pt
python chat.py --ckpt checkpoints/xenai-400m/best.pt --prompt "A história do Brasil"
```

Baixe a pasta `checkpoints/xenai-400m/` (`best.pt` + `tokenizer.json`) antes de desligar a máquina.
**Atenção:** o `.pt` tem ~4,7 GB porque inclui o otimizador.

### O que esperar

Com 593M tokens, a Xenai-400M fica com uma perda de validação em torno de 3,0–3,5.
Ela escreve português fluente e coerente em frases e parágrafos curtos.

Ela é um modelo **pré-treinado**: **completa texto**, não segue instruções como um assistente.
Para virar um assistente que responde perguntas, o próximo passo é um ajuste fino (SFT) com conversas.

> Para referência: pelas "leis de Chinchilla", o ideal para 400M parâmetros seria ~8B tokens.
> Com 593M a Xenai fica "subtreinada", mas já funciona bem para o tamanho.

---

## Mini-Xenai (CPU)

```bash
python prepare_data.py --out data/mini --target_tokens 12000000 --vocab_size 8192 --tokenizer_docs 30000
python train.py --config xenai-mini --data data/mini --out checkpoints/xenai-mini
python chat.py --ckpt checkpoints/xenai-mini/best.pt --prompt "O Brasil é"
```

Numa CPU de 4 núcleos leva cerca de 1 hora.

### Modelo Mini já treinado (incluído neste repositório)

O arquivo `checkpoints/xenai-mini/xenai-mini.pt` é a Mini-Xenai já treinada:
13,8M parâmetros, 11,9M tokens do FineWeb-2 (português), ~1 hora numa CPU de 4 núcleos.
Perda de validação final 4,58, perplexidade ~97.

```bash
pip install -r requirements.txt
python chat.py --ckpt checkpoints/xenai-mini/xenai-mini.pt --prompt "O Brasil é"
```

Exemplo de saída:

> O Brasil é um conjunto de diferentes profissionais dos professores, mas que estão sendo feitas nos EUA e Brasil. O objetivo do governo em uma reunião de trabalho foi construído na empresa brasileira.
