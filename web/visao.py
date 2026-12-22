"""
Visão da Xenai: descreve fotos e vídeos enviados ou encaminhados.

  - fotos: legenda automática (BLIP) + texto da imagem (OCR, em arquivos.py)
  - vídeos: legenda de alguns quadros ao longo do vídeo + transcrição do áudio (Whisper)
  - áudios: transcrição
"""
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

MODELO = os.environ.get("XENAI_VISAO", str(Path(__file__).parent.parent / "visao" / "blip-base"))
_lock = threading.Lock()
_proc = _model = None


def _carregar():
    global _proc, _model
    if _model is None:
        import torch
        from transformers import BlipForConditionalGeneration, BlipProcessor
        _proc = BlipProcessor.from_pretrained(MODELO)
        _model = BlipForConditionalGeneration.from_pretrained(MODELO, dtype=torch.float32).eval()
    return _proc, _model


def disponivel():
    return Path(MODELO, "model.safetensors").exists()


def descrever(img):
    """Legenda curta em inglês de uma imagem PIL (ou '' se o modelo não estiver instalado)."""
    if not disponivel():
        return ""
    import torch
    with _lock:
        proc, model = _carregar()
        ins = proc(images=img.convert("RGB"), text="a picture of", return_tensors="pt")
        with torch.no_grad():
            out = model.generate(**ins, max_new_tokens=40, num_beams=3, repetition_penalty=1.3)
    texto = proc.decode(out[0], skip_special_tokens=True).strip()
    for pre in ("a picture of ", "arafed ", "there is "):
        if texto.lower().startswith(pre):
            texto = texto[len(pre):]
    return texto[0].upper() + texto[1:] if texto else ""


def _duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(arq)],
                       capture_output=True, text=True, timeout=60)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:  # noqa: BLE001
        return 0.0


def analisar_video(caminho, poster_destino=None, quadros=4):
    """Devolve um texto descrevendo o vídeo (cenas + o que é falado) e salva uma capa (jpg)."""
    from PIL import Image

    import voz
    dur = _duracao(caminho)
    partes = [f"Duração: {int(dur // 60)} min {int(dur % 60)} s." if dur else "Vídeo."]
    with tempfile.TemporaryDirectory() as tmp:
        cenas = []
        for i in range(quadros):
            t = dur * (i + 0.5) / quadros if dur else 0
            img = Path(tmp) / f"q{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(caminho),
                            "-frames:v", "1", "-vf", "scale=512:-2", str(img)], timeout=60)
            if not img.exists():
                continue
            if i == 0 and poster_destino:
                Image.open(img).convert("RGB").save(poster_destino, quality=85)
            leg = descrever(Image.open(img))
            if leg:
                cenas.append(f"[{int(t)} s] {leg}")
        if cenas:
            partes.append("Cenas do vídeo (descrição automática em inglês):\n" + "\n".join(cenas))
    try:
        audio = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(caminho), "-vn", "-ac", "1", "-ar", "16000",
                                "-f", "wav", "-"], capture_output=True, timeout=300).stdout
        fala = voz.transcrever(audio) if len(audio) > 20000 else ""
    except Exception:  # noqa: BLE001
        fala = ""
    partes.append("O que é falado no vídeo:\n" + (fala.strip() or "(nenhuma fala detectada)"))
    return "\n\n".join(partes)


def transcrever_audio(dados):
    import voz
    return voz.transcrever(dados).strip()
