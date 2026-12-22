"""
Geração de imagens da Xenai com SD-Turbo (Stable Diffusion rápido, roda em CPU).
"""
import os
import threading
import uuid
from pathlib import Path

MODELO = os.environ.get("XENAI_IMG_MODEL", str(Path(__file__).parent.parent / "imagem" / "sd-turbo"))
PASTA = Path(os.environ.get("XENAI_MEDIA", str(Path(__file__).parent / "media")))
PASTA.mkdir(parents=True, exist_ok=True)

_pipe = None
_lock = threading.Lock()


def _carregar():
    global _pipe
    if _pipe is None:
        import torch
        if not hasattr(torch.jit, "script"):   # torch >= 2.16 removeu o TorchScript; o diffusers ainda o cita
            torch.jit.script = lambda fn=None, *a, **k: fn
        from diffusers import AutoPipelineForText2Image
        _pipe = AutoPipelineForText2Image.from_pretrained(MODELO, torch_dtype=torch.float32, variant="fp16")
        _pipe.set_progress_bar_config(disable=True)
        _pipe.enable_attention_slicing()   # economiza memória
    return _pipe


def gerar(prompt_ingles: str, passos: int = 2) -> str:
    """Gera uma imagem 512x512 e devolve o nome do arquivo salvo em PASTA."""
    with _lock:
        pipe = _carregar()
        img = pipe(prompt=prompt_ingles, num_inference_steps=passos, guidance_scale=0.0,
                   width=512, height=512).images[0]
    nome = f"{uuid.uuid4().hex}.png"
    img.save(PASTA / nome)
    return nome
