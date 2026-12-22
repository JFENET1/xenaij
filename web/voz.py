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


# velocidade da fala (escolhida nas Configurações): quanto a voz acelera, em %
VELOCIDADES = {"normal": 4, "rapida": 20, "muito": 38}


def _falar_neural(texto: str, destino: Path, voz_id: str = VOZ_PADRAO, vel: str = "rapida", limite: float = 7.0) -> bool:
    """Voz neural feminina (Francisca). Precisa de internet; se falhar, usamos o Piper."""
    if VOZ_NEURAL.lower() == "off":
        return False
    edge = VOZES.get(voz_id, VOZES[VOZ_PADRAO])["edge"]
    taxa = f"+{VELOCIDADES.get(vel, 20) + (0 if 'Multilingual' in edge else 2)}%"
    try:
        import asyncio
        import ssl
        import edge_tts.communicate as ec
        ca = os.environ.get("SSL_CERT_FILE")
        if ca:
            ec.SSL_CTX = ssl.create_default_context(cafile=ca)
        asyncio.run_coroutine_threadsafe(_corrida(ec, texto, edge, taxa, destino, limite=limite), _laco()).result(timeout=limite + 5)
        return destino.exists() and destino.stat().st_size > 500
    except Exception as e:  # noqa: BLE001
        print("voz neural falhou, usando Piper:", e)
        destino.unlink(missing_ok=True)
        return False


_LACO = None
_LACO_LOCK = threading.Lock()


def _laco():
    """Um único laço assíncrono sempre ligado para o serviço de voz: abrir um novo a cada frase custava
    de 3 a 8 s (montar a conexão); reaproveitando, cada frase sai em ~0,5 s."""
    global _LACO
    with _LACO_LOCK:
        if _LACO is None:
            import asyncio
            _LACO = asyncio.new_event_loop()
            threading.Thread(target=_LACO.run_forever, daemon=True, name="voz-laco").start()
    return _LACO


async def _corrida(ec, texto, edge, taxa, destino, esperas=(1.1, 1.4), limite=7.0):
    """O serviço de voz às vezes trava por vários segundos. Se a voz não chegar logo, manda um 2º (e 3º)
    pedido igual em paralelo e fica com o primeiro que terminar: a fala sai quase sempre em < 1,5 s."""
    import asyncio

    async def um(i):
        tmp = destino.with_name(f"{destino.stem}.{i}{destino.suffix}")
        await ec.Communicate(texto, edge, rate=taxa).save(str(tmp))
        if not tmp.exists() or tmp.stat().st_size <= 500:
            raise RuntimeError("áudio vazio")
        return tmp

    tarefas, inicio = [asyncio.ensure_future(um(0))], asyncio.get_event_loop().time()
    vencedor = None
    try:
        for k in range(len(esperas) + 1):
            resta = limite - (asyncio.get_event_loop().time() - inicio)
            if resta <= 0:
                break
            espera = min(esperas[k], resta) if k < len(esperas) else resta
            feitas, _ = await asyncio.wait(tarefas, timeout=espera, return_when=asyncio.FIRST_COMPLETED)
            for f in feitas:
                if not f.exception():
                    vencedor = f.result()
                    break
                tarefas.remove(f)
            if vencedor:
                break
            if k < len(esperas):
                tarefas.append(asyncio.ensure_future(um(k + 1)))
            elif not tarefas:
                break
    finally:
        for t in tarefas:
            t.cancel()
    for i in range(len(esperas) + 1):            # apaga os pedidos que perderam a corrida
        tmp = destino.with_name(f"{destino.stem}.{i}{destino.suffix}")
        if tmp != vencedor:
            tmp.unlink(missing_ok=True)
    if not vencedor:
        raise TimeoutError("serviço de voz não respondeu")
    vencedor.replace(destino)


def amostra(voz_id: str, vel: str = "rapida"):
    """Amostra da voz para as Configurações (gerada uma vez e guardada)."""
    destino = PASTA.parent / "amostras" / f"{voz_id}-{vel}.mp3"
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists() and destino.stat().st_size > 500:
        return destino
    return destino if _falar_neural(AMOSTRA, destino, voz_id, vel) else None


def limpar_antigos(horas=2):
    import time
    limite = time.time() - horas * 3600
    for f in PASTA.glob("*"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def falar(texto: str, voz_id: str = VOZ_PADRAO, vel: str = "rapida", limite: float = 7.0) -> str | None:
    """limite: quantos segundos esperar a voz realista antes de usar a voz local (a 1ª frase da chamada usa pouco)."""
    """Texto -> arquivo de áudio (nome dentro de media/voz). Retorna None se não houver o que falar."""
    texto = _limpar_para_fala(texto)
    if not re.search(r"\w", texto):
        return None
    base = uuid.uuid4().hex
    if _falar_neural(texto, PASTA / f"{base}.mp3", voz_id, vel, limite):
        return f"{base}.mp3"
    nome = f"{base}.wav"
    with _lock_tts, wave.open(str(PASTA / nome), "wb") as wf:
        _piper().synthesize_wav(texto, wf)
    return nome


FIM_FRASE = re.compile(r"(.+?[.!?…:;])(\s+|$)", re.S)


FIM = re.compile(r"[.!?…:;](?=\s)")
FIM_PRIMEIRA = re.compile(r"[.!?…:;,](?=\s)")    # a 1ª fala pode sair já na primeira vírgula


def frases(stream):
    """Agrupa o texto do modelo em trechos para falar: a 1ª frase sai sozinha (resposta rápida) e as
    seguintes em blocos maiores, para a entonação ficar contínua como numa fala de verdade."""
    buf, primeira = "", True
    for pedaco in stream:
        buf += pedaco
        minimo = 20 if primeira else 140
        corte = None
        for m in (FIM_PRIMEIRA if primeira else FIM).finditer(buf):
            if m.end() >= minimo:
                corte = m.end()
                if primeira:
                    break
        if corte:
            yield buf[:corte].strip()
            buf, primeira = buf[corte:], False
    if buf.strip():
        yield buf.strip()
