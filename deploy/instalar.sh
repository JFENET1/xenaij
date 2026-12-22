#!/usr/bin/env bash
# Instala a Xenai (site + modelo) num servidor Ubuntu/Debian e publica pelo Tailscale.
#
#   curl -fsSL https://raw.githubusercontent.com/JFENET1/xenaij/claude/xenai-projeto/deploy/instalar.sh | bash
#
set -euo pipefail

REPO="https://github.com/JFENET1/xenaij.git"
BRANCH="${XENAI_BRANCH:-claude/xenai-projeto}"
DIR="${XENAI_DIR:-$HOME/xenaij}"
PORT="${XENAI_PORT:-8000}"

echo "==> Instalando pacotes do sistema"
sudo apt-get update -y
sudo apt-get install -y git python3 python3-venv python3-pip python3-dev build-essential cmake curl ffmpeg \
  tesseract-ocr tesseract-ocr-por fonts-dejavu-core

echo "==> Baixando o projeto em $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch origin "$BRANCH" && git -C "$DIR" checkout "$BRANCH" && git -C "$DIR" pull --ff-only
else
  git clone -b "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"

echo "==> Criando ambiente Python"
python3 -m venv venv
. venv/bin/activate
pip install --upgrade pip
if command -v nvidia-smi >/dev/null 2>&1; then
  pip install torch
else
  pip install torch --index-url https://download.pytorch.org/whl/cpu
fi
# llama.cpp sem AMX: evita conflito com o PyTorch (que usa AMX nas imagens) no mesmo processo
CMAKE_ARGS="-DGGML_AMX_TILE=OFF -DGGML_AMX_INT8=OFF -DGGML_AMX_BF16=OFF" pip install --no-cache-dir llama-cpp-python
pip install -r web/requirements.txt

echo "==> Montando o modelo da Xenai (baixa ~1 GB do Hugging Face)"
(cd qwen && python montar_modelo.py --lora xenai-chat-lora --saida xenai-chat)

echo "==> Convertendo a Xenai para o llama.cpp (8 bits: respostas muito mais rápidas na CPU)"
if [ ! -f qwen/gguf/xenai-q8_0.gguf ]; then
  rm -rf /tmp/llamacpp-src && git clone --depth 1 https://github.com/ggml-org/llama.cpp.git /tmp/llamacpp-src
  pip install /tmp/llamacpp-src/gguf-py sentencepiece
  mkdir -p qwen/gguf
  python /tmp/llamacpp-src/convert_hf_to_gguf.py qwen/xenai-chat --outtype q8_0 --outfile qwen/gguf/xenai-q8_0.gguf
fi

echo "==> Versão em 4 bits (Q4_K_M): a Xenai escreve ~2,7x mais rápido"
if [ ! -f qwen/gguf/xenai-q4_k_m.gguf ]; then
  python - <<'PY'
import llama_cpp
p = llama_cpp.llama_model_quantize_default_params()
p.ftype = llama_cpp.LLAMA_FTYPE_MOSTLY_Q4_K_M
p.allow_requantize = True
llama_cpp.llama_model_quantize(b"qwen/gguf/xenai-q8_0.gguf", b"qwen/gguf/xenai-q4_k_m.gguf", p)
PY
fi

echo "==> Baixando o modelo de visão (fotos e vídeos encaminhados, ~1 GB)"
HF_HUB_DISABLE_XET=1 python - <<'PY'
import os
from huggingface_hub import hf_hub_download, snapshot_download
d = "visao/blip-base"
if not os.path.exists(f"{d}/model.safetensors"):
    snapshot_download("Salesforce/blip-image-captioning-base", local_dir=d, allow_patterns=["*.json", "*.txt"])
    p = hf_hub_download("Salesforce/blip-image-captioning-base", "pytorch_model.bin", local_dir=d)
    from transformers import BlipForConditionalGeneration
    BlipForConditionalGeneration.from_pretrained(d).save_pretrained(d, safe_serialization=True)
    os.remove(p)
PY

echo "==> Baixando o modelo de imagens SD-Turbo (~2,5 GB)"
python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("stabilityai/sd-turbo", local_dir="imagem/sd-turbo",
                  allow_patterns=["*.json", "*.txt", "*fp16.safetensors"])
snapshot_download("madebyollin/taesd", local_dir="imagem/taesd",
                  allow_patterns=["*.json", "diffusion_pytorch_model.safetensors"])
PY

echo "==> Baixando os modelos de voz do CallHere (Whisper + voz Piper de reserva, ~520 MB)"
python - <<'PY'
from huggingface_hub import snapshot_download, hf_hub_download
snapshot_download("Systran/faster-whisper-small", local_dir="voz/whisper-small")
for f in ["pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx", "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx.json"]:
    hf_hub_download("rhasspy/piper-voices", f, local_dir="voz/piper")
PY

echo "==> Criando o serviço systemd 'xenai'"
sudo tee /etc/systemd/system/xenai.service >/dev/null <<EOF
[Unit]
Description=Xenai - site e assistente de IA
After=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR/web
Environment=XENAI_MODEL=$DIR/qwen/xenai-chat
Environment=XENAI_DB=$DIR/web/xenai.db
Environment=XENAI_IMG_MODEL=$DIR/imagem/sd-turbo
Environment=ONEDNN_MAX_CPU_ISA=AVX512_CORE_BF16
Environment=XENAI_GGUF=$DIR/qwen/gguf/xenai-q4_k_m.gguf
Environment=XENAI_VISAO=$DIR/visao/blip-base
ExecStart=$DIR/venv/bin/uvicorn app:app --host 127.0.0.1 --port $PORT
Restart=always

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now xenai
sleep 3
sudo systemctl --no-pager status xenai | head -5 || true

echo "==> Instalando o Tailscale"
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
if ! sudo tailscale status >/dev/null 2>&1; then
  echo ">>> Abra o link abaixo no navegador para conectar este servidor à sua conta Tailscale:"
  sudo tailscale up
fi

if [ "${XENAI_PUBLICO:-0}" = "1" ]; then
  echo "==> Publicando na internet (Tailscale Funnel)"
  sudo tailscale funnel --bg "$PORT"
else
  echo "==> Publicando na sua rede Tailscale (HTTPS)"
  sudo tailscale serve --bg "$PORT"
fi

echo
echo "Pronto! A Xenai está no ar. Endereço:"
sudo tailscale serve status 2>/dev/null || sudo tailscale funnel status
