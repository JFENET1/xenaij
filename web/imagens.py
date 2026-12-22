"""
Geração de imagens da Xenai com SD-Turbo (Stable Diffusion rápido, roda em CPU).

Otimizações para CPU: pesos em bfloat16 (usa as instruções AMX/AVX-512 do processador) e o
decodificador pequeno TAESD no lugar do VAE completo, 1 passo de difusão (o SD-Turbo foi treinado para isso)
e o modelo já carregado e aquecido quando o servidor liga. Uma imagem leva ~6 s em vez de ~30 s.
Também faz "img2img" (redesenhar a partir de uma imagem), usado na animação quadro a quadro do vídeo V2/V3.

Imagem V2 (com permanência): a imagem nova nasce da anterior da mesma conversa, com a mesma "semente",
então o personagem, as cores e o estilo continuam iguais; e ganha uma segunda passada de detalhes.
"""
import math
import os
import threading
import uuid
from pathlib import Path

RAIZ = Path(__file__).parent.parent / "imagem"
MODELO = os.environ.get("XENAI_IMG_MODEL", str(RAIZ / "sd-turbo"))
TAESD = os.environ.get("XENAI_TAESD", str(RAIZ / "taesd"))
PASTA = Path(os.environ.get("XENAI_MEDIA", str(Path(__file__).parent / "media")))
PASTA.mkdir(parents=True, exist_ok=True)

_pipe = None
_i2i = None
lock = threading.RLock()


def _carregar():
    global _pipe
    if _pipe is None:
        import torch
        if not hasattr(torch.jit, "script"):   # torch >= 2.16 removeu o TorchScript; o diffusers ainda o cita
            torch.jit.script = lambda fn=None, *a, **k: fn
        from diffusers import AutoencoderTiny, AutoPipelineForText2Image
        rapido = os.environ.get("XENAI_IMG_FP32") != "1"
        pipe = AutoPipelineForText2Image.from_pretrained(MODELO, dtype=torch.float32, variant="fp16")
        if rapido and Path(TAESD, "diffusion_pytorch_model.safetensors").exists():
            pipe.vae = AutoencoderTiny.from_pretrained(TAESD, dtype=torch.float32)
        if rapido:
            pipe.to(torch.bfloat16)
        pipe.set_progress_bar_config(disable=True)
        _pipe = pipe
    return _pipe


def _img2img():
    global _i2i
    if _i2i is None:
        from diffusers import AutoPipelineForImage2Image
        _i2i = AutoPipelineForImage2Image.from_pipe(_carregar())
        _i2i.set_progress_bar_config(disable=True)
    return _i2i


def _gerador(seed):
    import torch
    return torch.Generator().manual_seed(seed) if seed is not None else None


def criar(prompt_ingles: str, largura=512, altura=512, passos=1, seed=None):
    """Gera e devolve uma imagem PIL."""
    with lock:
        return _carregar()(prompt=prompt_ingles, num_inference_steps=passos, guidance_scale=0.0,
                           width=largura, height=altura, generator=_gerador(seed)).images[0]


def redesenhar(imagem, prompt_ingles: str, forca=0.3, seed=None):
    """img2img: redesenha a imagem mudando só um pouco (força de 0 a 1). Devolve imagem PIL."""
    passos = max(2, math.ceil(1 / forca))   # o SD-Turbo precisa de passos * força >= 1
    with lock:
        return _img2img()(prompt=prompt_ingles, image=imagem, strength=forca, num_inference_steps=passos,
                          guidance_scale=0.0, generator=_gerador(seed)).images[0]


def aquecer():
    """Carrega o modelo e faz uma imagem pequena: a primeira imagem de verdade já sai rápida."""
    try:
        criar("warm up", 256, 256, passos=1)
        _img2img()
        print("Gerador de imagens pronto")
    except Exception as e:  # noqa: BLE001
        print("[imagens] não consegui aquecer:", e)


def gerar(prompt_ingles: str, passos: int = 1, largura=512, altura=512) -> str:
    """Gera uma imagem e devolve o nome do arquivo salvo em PASTA."""
    img = criar(prompt_ingles, largura, altura, passos)
    nome = f"{uuid.uuid4().hex}.png"
    img.save(PASTA / nome)
    return nome


def gerar_v2(prompt_ingles: str, seed: int, anterior: str | None = None, largura=512, altura=512) -> str:
    """Imagem V2 com permanência. anterior = nome do arquivo da imagem V2 anterior (mesma conversa)."""
    from PIL import Image
    with lock:
        base = None
        if anterior and (PASTA / anterior).exists():
            ref = Image.open(PASTA / anterior).convert("RGB").resize((largura, altura))
            # força 0,72: muda o que foi pedido, mas mantém o personagem, as cores e o estilo da anterior
            base = redesenhar(ref, prompt_ingles, forca=0.72, seed=seed)
        if base is None:
            base = criar(prompt_ingles, largura, altura, passos=1, seed=seed)
        img = redesenhar(base, prompt_ingles + ", sharp focus, fine details", forca=0.3, seed=seed)   # 2ª passada: detalhes
    nome = f"{uuid.uuid4().hex}.png"
    img.save(PASTA / nome)
    return nome
