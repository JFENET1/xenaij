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


VOZ_NEURAL = os.environ.get("XENAI_VOZ_NEURAL", "on")   # "off" desliga as vozes neurais (usa só o Piper)

# vozes que o usuário pode escolher nas Configurações
VOZES = {
    "ava":       {"edge": "en-US-AvaMultilingualNeural",    "nome": "Ava",       "desc": "Feminina, expressiva e conversacional (mais realista)"},
    "emma":      {"edge": "en-US-EmmaMultilingualNeural",   "nome": "Emma",      "desc": "Feminina, alegre e clara"},
    "francisca": {"edge": "pt-BR-FranciscaNeural",          "nome": "Francisca", "desc": "Feminina, sotaque brasileiro, mais rápida"},
    "andrew":    {"edge": "en-US-AndrewMultilingualNeural", "nome": "Andrew",    "desc": "Masculina, calorosa e confiante"},
    "antonio":   {"edge": "pt-BR-AntonioNeural",            "nome": "Antônio",   "desc": "Masculina, sotaque brasileiro"},
}
VOZ_PADRAO = "ava"
AMOSTRA = "Oi! Eu sou a Xenai. Olha, que bom falar com você. É assim que eu vou conversar com você nas chamadas, tá bom?"


def _falar_neural(texto: str, destino: Path, voz_id: str = VOZ_PADRAO) -> bool:
    """Voz neural feminina (Francisca). Precisa de internet; se falhar, usamos o Piper."""
    if VOZ_NEURAL.lower() == "off":
        return False
    edge = VOZES.get(voz_id, VOZES[VOZ_PADRAO])["edge"]
    taxa = "+4%" if "Multilingual" in edge else "+6%"
    try:
        import asyncio
        import ssl
        import edge_tts.communicate as ec
        ca = os.environ.get("SSL_CERT_FILE")
        if ca:
            ec.SSL_CTX = ssl.create_default_context(cafile=ca)
        asyncio.run(asyncio.wait_for(ec.Communicate(texto, edge, rate=taxa).save(str(destino)), 20))
        return destino.exists() and destino.stat().st_size > 500
    except Exception as e:  # noqa: BLE001
        print("voz neural falhou, usando Piper:", e)
        destino.unlink(missing_ok=True)
        return False


def amostra(voz_id: str):
    """Amostra da voz para as Configurações (gerada uma vez e guardada)."""
    destino = PASTA.parent / "amostras" / f"{voz_id}.mp3"
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists() and destino.stat().st_size > 500:
        return destino
    return destino if _falar_neural(AMOSTRA, destino, voz_id) else None


def limpar_antigos(horas=2):
    import time
    limite = time.time() - horas * 3600
    for f in PASTA.glob("*"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def falar(texto: str, voz_id: str = VOZ_PADRAO) -> str | None:
    """Texto -> arquivo de áudio (nome dentro de media/voz). Retorna None se não houver o que falar."""
    texto = _limpar_para_fala(texto)
    if not re.search(r"\w", texto):
        return None
    base = uuid.uuid4().hex
    if _falar_neural(texto, PASTA / f"{base}.mp3", voz_id):
        return f"{base}.mp3"
    nome = f"{base}.wav"
    with _lock_tts, wave.open(str(PASTA / nome), "wb") as wf:
        _piper().synthesize_wav(texto, wf)
    return nome


FIM_FRASE = re.compile(r"(.+?[.!?…:;])(\s+|$)", re.S)


FIM = re.compile(r"[.!?…:;](?=\s)")


def frases(stream):
    """Agrupa o texto do modelo em trechos para falar: a 1ª frase sai sozinha (resposta rápida) e as
    seguintes em blocos maiores, para a entonação ficar contínua como numa fala de verdade."""
    buf, primeira = "", True
    for pedaco in stream:
        buf += pedaco
        minimo = 20 if primeira else 140
        corte = None
        for m in FIM.finditer(buf):
            if m.end() >= minimo:
                corte = m.end()
                if primeira:
                    break
        if corte:
            yield buf[:corte].strip()
            buf, primeira = buf[corte:], False
    if buf.strip():
        yield buf.strip()
