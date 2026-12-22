"""
Voz da Xenai (modo CallHere):
  - ouvir: Whisper (faster-whisper "small") transcreve o áudio do microfone
  - falar: Piper (voz neural pt-BR) transforma o texto em fala
"""
import os
import re
import threading
import uuid
import wave
from pathlib import Path

RAIZ = Path(__file__).parent.parent / "voz"
WHISPER = os.environ.get("XENAI_WHISPER", str(RAIZ / "whisper-small"))
VOZ = os.environ.get("XENAI_VOZ", str(RAIZ / "piper" / "pt" / "pt_BR" / "faber" / "medium" / "pt_BR-faber-medium.onnx"))
PASTA = Path(os.environ.get("XENAI_MEDIA", str(Path(__file__).parent / "media"))) / "voz"
PASTA.mkdir(parents=True, exist_ok=True)

_stt = _tts = None
_lock_stt = threading.Lock()
_lock_tts = threading.Lock()


def _whisper():
    global _stt
    if _stt is None:
        from faster_whisper import WhisperModel
        _stt = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    return _stt


def _piper():
    global _tts
    if _tts is None:
        from piper import PiperVoice
        _tts = PiperVoice.load(VOZ)
    return _tts


def carregar():
    _whisper()


def transcrever(audio: bytes) -> str:
    """Áudio (webm/ogg/wav/mp4...) -> texto em português."""
    import subprocess
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
                         input=audio, capture_output=True, timeout=60).stdout
    if len(pcm) < 3200:  # menos de 0,1 s
        return ""
    arr = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    import time as _t
    t0 = _t.time()
    with _lock_stt:
        segs, _ = _whisper().transcribe(arr, language="pt", beam_size=1,
                                        vad_filter=True, condition_on_previous_text=False)
        texto = " ".join(s.text.strip() for s in segs).strip()
    print(f"[voz] {len(arr)/16000:.1f}s de áudio transcritos em {_t.time()-t0:.1f}s")
    return texto


def _limpar_para_fala(texto: str) -> str:
    texto = re.sub(r"```.*?```", " ", texto, flags=re.S)
    texto = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texto)
    texto = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"[*_#`>|]", "", texto)
    texto = re.sub(r"\[(número|IP|e-mail|documento) removido\]", r"\1 removido", texto)
    return re.sub(r"\s+", " ", texto).strip()


VOZ_NEURAL = os.environ.get("XENAI_VOZ_NEURAL", "pt-BR-FranciscaNeural")


def _falar_neural(texto: str, destino: Path) -> bool:
    """Voz neural feminina (Francisca). Precisa de internet; se falhar, usamos o Piper."""
    if VOZ_NEURAL.lower() == "off":
        return False
    try:
        import asyncio
        import ssl
        import edge_tts.communicate as ec
        ca = os.environ.get("SSL_CERT_FILE")
        if ca:
            ec.SSL_CTX = ssl.create_default_context(cafile=ca)
        asyncio.run(asyncio.wait_for(ec.Communicate(texto, VOZ_NEURAL, rate="+6%").save(str(destino)), 20))
        return destino.exists() and destino.stat().st_size > 500
    except Exception as e:  # noqa: BLE001
        print("voz neural falhou, usando Piper:", e)
        destino.unlink(missing_ok=True)
        return False


def limpar_antigos(horas=2):
    import time
    limite = time.time() - horas * 3600
    for f in PASTA.glob("*"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def falar(texto: str) -> str | None:
    """Texto -> arquivo de áudio (nome dentro de media/voz). Retorna None se não houver o que falar."""
    texto = _limpar_para_fala(texto)
    if not re.search(r"\w", texto):
        return None
    base = uuid.uuid4().hex
    if _falar_neural(texto, PASTA / f"{base}.mp3"):
        return f"{base}.mp3"
    nome = f"{base}.wav"
    with _lock_tts, wave.open(str(PASTA / nome), "wb") as wf:
        _piper().synthesize_wav(texto, wf)
    return nome


FIM_FRASE = re.compile(r"(.+?[.!?…:;])(\s+|$)", re.S)


def frases(stream):
    """Agrupa os pedaços de texto do modelo em frases completas (para falar uma de cada vez)."""
    buf = ""
    for pedaco in stream:
        buf += pedaco
        while True:
            m = FIM_FRASE.match(buf)
            if not m or len(m.group(1)) < 12:
                break
            yield m.group(1).strip()
            buf = buf[m.end():]
    if buf.strip():
        yield buf.strip()
