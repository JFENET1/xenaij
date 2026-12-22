"""
Rosto realista da Xenai no CallHere.

  1. O gerador de imagens (o mesmo do V2/V3) cria um retrato realista, com semente fixa:
     o rosto fica o mesmo em todas as chamadas, até a pessoa pedir outro.
  2. Um detector de rosto (YuNet, OpenCV) acha olhos, nariz e boca.
  3. O navegador anima o retrato em tempo real (60 quadros/s): a boca abre com a voz,
     os olhos piscam e a cabeça se mexe. Nada de vídeo pesado: começa na hora e não trava.
"""
import json
import random
import threading
import uuid
from pathlib import Path

import imagens

BASE = Path(__file__).parent
PASTA = BASE / "media" / "rostos"
PASTA.mkdir(parents=True, exist_ok=True)
YUNET = BASE.parent / "visao" / "yunet" / "yunet.onnx"
_lock = threading.Lock()

PROMPTS = {
    "mulher": ("professional studio portrait photo of a friendly young brazilian woman, looking straight at the camera, "
               "head and shoulders, centered, gentle smile, soft lighting, dark purple background, photorealistic, "
               "85mm, sharp focus"),
    "homem": ("professional studio portrait photo of a friendly young brazilian man, looking straight at the camera, "
              "head and shoulders, centered, gentle smile, soft lighting, dark purple background, photorealistic, "
              "85mm, sharp focus"),
}


URL_YUNET = "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx"


def _modelo():
    """Detector de rosto (230 KB): baixa sozinho na primeira vez."""
    if not YUNET.exists():
        import urllib.request
        YUNET.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(URL_YUNET, YUNET.with_suffix(".tmp"))
        YUNET.with_suffix(".tmp").rename(YUNET)
    return str(YUNET)


def _pontos(img):
    """Olhos, nariz e cantos da boca do rosto principal (ou None se não achar um rosto de frente)."""
    import cv2
    import numpy as np
    a = np.array(img.convert("RGB"))[:, :, ::-1].copy()
    det = cv2.FaceDetectorYN.create(_modelo(), "", (a.shape[1], a.shape[0]), 0.7)
    _, f = det.detect(a)
    if f is None or not len(f):
        return None
    f = max(f, key=lambda r: r[2] * r[3])
    x, y, w, h = (float(v) for v in f[:4])
    p = [float(v) for v in f[4:14]]
    olho_d, olho_e, nariz, boca_d, boca_e = (p[0:2], p[2:4], p[4:6], p[6:8], p[8:10])
    W, H = img.size
    # rosto de frente, inteiro na foto e de bom tamanho
    if not (0.22 * W < w < 0.62 * W and 0.25 * W < x + w / 2 < 0.75 * W and y > 0 and y + h < H * 0.98):
        return None
    if abs(olho_d[1] - olho_e[1]) > 0.06 * h or abs(boca_d[1] - boca_e[1]) > 0.06 * h:
        return None
    iod = abs(olho_e[0] - olho_d[0])
    if abs(nariz[0] - (olho_d[0] + olho_e[0]) / 2) > 0.12 * iod:   # rosto virado de lado: tenta outro
        return None
    return {"rosto": [x, y, w, h], "olhos": [olho_d, olho_e], "nariz": nariz, "boca": [boca_d, boca_e],
            "tamanho": [W, H]}


def obter(uid: int, genero: str, novo: bool = False) -> dict:
    """Devolve {url, pontos}. Gera na primeira vez (ou quando a pessoa pede outro rosto).
    A imagem tem nome aleatório: ninguém acha o rosto de outra pessoa pelo número da conta."""
    genero = genero if genero in PROMPTS else "mulher"
    info_arq = PASTA / f"{uid}_{genero}.json"
    with _lock:
        if not novo and info_arq.exists():
            info = json.loads(info_arq.read_text())
            if (PASTA / info["arquivo"]).exists():
                return {"url": f"/media/rostos/{info['arquivo']}", "pontos": info["pontos"]}
        melhor = None
        for _ in range(5):
            seed = random.randint(0, 2**31 - 1)
            img = imagens.criar(PROMPTS[genero], 512, 512, passos=2, seed=seed)
            pts = _pontos(img)
            if pts:
                melhor = (img, pts, seed)
                break
        if not melhor:
            raise RuntimeError("não consegui gerar um rosto de frente agora")
        img, pts, seed = melhor
        if info_arq.exists():   # o rosto antigo sai quando a pessoa pede outro
            antigo = json.loads(info_arq.read_text()).get("arquivo")
            if antigo:
                (PASTA / antigo).unlink(missing_ok=True)
        arquivo = f"{uuid.uuid4().hex}.jpg"
        img.save(PASTA / arquivo, quality=92)
        info_arq.write_text(json.dumps({"seed": seed, "arquivo": arquivo, "pontos": pts}))
        return {"url": f"/media/rostos/{arquivo}", "pontos": pts}


def preparar_outro(uid: int, genero: str):
    """Depois do primeiro rosto, já deixa o do outro gênero pronto (em segundo plano)."""
    outro = "homem" if genero == "mulher" else "mulher"
    if not (PASTA / f"{uid}_{outro}.json").exists():
        threading.Thread(target=lambda: _tentar(uid, outro), daemon=True).start()


def _tentar(uid, genero):
    try:
        obter(uid, genero)
    except Exception as e:  # noqa: BLE001
        print("[rosto] não preparei o outro rosto:", e)


def apagar_do_usuario(uid: int):
    for f in PASTA.glob(f"{uid}_*.json"):
        arq = json.loads(f.read_text()).get("arquivo")
        if arq:
            (PASTA / arq).unlink(missing_ok=True)
        f.unlink(missing_ok=True)
