"""
Gerador de vídeo com áudio da Xenai (roda inteiro na CPU).

Dois modelos:
  V1  Cada cena vira uma imagem (SD-Turbo) com movimento de câmera (zoom/panorâmica) e transições.
  V2  Animação quadro a quadro: a primeira imagem da cena é redesenhada pela IA várias vezes
      (img2img), cada vez com um pequeno movimento de câmera, como num desenho animado; os quadros
      intermediários são criados por interpolação de movimento, deixando a animação fluida.
  V3  Animação com permanência: o mesmo personagem, cores e estilo do começo ao fim (cada cena nasce
      da anterior e todas usam a mesma "semente" da IA), muito mais quadros desenhados por segundo,
      30 quadros por segundo no vídeo final e efeitos sonoros (chuva, vento, mar, fogo, passos, magia...).
Nos dois: narração com voz neural, trilha ambiente sintetizada, legendas e transições.
Formatos: horizontal (1280x720), vertical (720x1280) ou quadrado (720x720).
"""
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import imagens
import voz

PASTA = imagens.PASTA / "videos"
PASTA.mkdir(parents=True, exist_ok=True)
FPS = 24
FADE = 0.7
KFPS = 1            # quadros desenhados pela IA por segundo no V2 (o resto é misturado suavemente)
MAX_QUADROS = 8     # no máximo 8 quadros desenhados por cena (cada um leva ~3 s)
PREVIAS = imagens.PASTA / "prev"
PREVIAS.mkdir(parents=True, exist_ok=True)
SEG_POR_CENA = 7    # duração média de uma cena
FPS_V3 = 30
KFPS_V3 = 2.5       # V3: 2,5 quadros desenhados por segundo (V2 desenha 1)
MAX_QUADROS_V3 = 20

#              imagem V1     saída         quadros V2   legenda(tamanho, margem)
FORMATOS = {
    "horizontal": ((768, 432), (1280, 720), (640, 360), (14, 18)),
    "vertical":   ((432, 768), (720, 1280), (360, 640), (9, 40)),
    "quadrado":   ((512, 512), (720, 720), (512, 512), (15, 28)),
}

MOVIMENTOS = [
    "z='min(1+0.0009*on,1.22)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
    "z='max(1.22-0.0009*on,1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
    "z='1.18':x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'",
    "z='1.18':x='(iw-iw/zoom)*(1-on/{n})':y='(ih-ih/zoom)*0.4'",
]
# movimento por quadro no V2: (zoom, deslocamento x, deslocamento y) em fração da imagem
MOVIMENTOS_V2 = [(1.025, 0.0, 0.0), (1.012, 0.012, 0.0), (1.012, -0.012, 0.0), (1.02, 0.0, -0.008)]


def cenas_para(segundos):
    return max(2, min(45, round(segundos / SEG_POR_CENA)))


def estimar_segundos(segundos, modelo):
    """Estimativa (aproximada) do tempo de produção nesta CPU."""
    n = cenas_para(segundos)
    if modelo == "v2":
        return int(n * (7 + min(MAX_QUADROS, SEG_POR_CENA * KFPS) * 3.5 + 4) + 25)
    if modelo == "v3":
        q = min(MAX_QUADROS_V3, math.ceil(max(SEG_POR_CENA, segundos / n) * KFPS_V3))
        return int(n * (8 + q * 4.5 + 6) + 40)
    return int(n * 9 + segundos * 0.25 + 25)


def _duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(arq)],
                       capture_output=True, text=True, timeout=30)
    return float(json.loads(r.stdout)["format"]["duration"])


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-600:])


def _srt_tempo(t):
    h, t = divmod(t, 3600)
    m, s = divmod(t, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def _mover(img, zoom, dx, dy):
    """Pequeno movimento de câmera (zoom + deslocamento) mantendo o tamanho."""
    from PIL import Image
    w, h = img.size
    cw, ch = w / zoom, h / zoom
    cx, cy = w / 2 + dx * w, h / 2 + dy * h
    cx = min(max(cx, cw / 2), w - cw / 2)
    cy = min(max(cy, ch / 2), h - ch / 2)
    caixa = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
    return img.resize((w, h), Image.LANCZOS, box=caixa)


def _cores_como(img, ref):
    """Mantém as cores do quadro parecidas com as da imagem original (evita a imagem 'derreter')."""
    import numpy as np
    from PIL import Image
    a = np.asarray(img).astype(np.float32)
    r = np.asarray(ref).astype(np.float32)
    for c in range(3):
        am, asd = a[..., c].mean(), a[..., c].std() + 1e-5
        rm, rsd = r[..., c].mean(), r[..., c].std() + 1e-5
        a[..., c] = (a[..., c] - am) * (0.5 + 0.5 * rsd / asd) + (0.5 * am + 0.5 * rm)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def _clipe_v1(img_path, dur, i, saida, ow, oh):
    n = int(dur * FPS)
    mov = MOVIMENTOS[i % len(MOVIMENTOS)].format(n=n)
    _run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(img_path), "-vf",
          f"scale={ow * 3 // 4 * 2}:{oh * 3 // 4 * 2}:flags=bicubic,zoompan={mov}:d={n}:s={ow}x{oh}:fps={FPS},format=yuv420p",
          "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(saida)])
    return n / FPS


def _previa(img):
    """Miniatura da cena para a tela de 'criando' (aparece borrada e vai ficando nítida)."""
    nome = f"{uuid.uuid4().hex}.jpg"
    im = img.copy()
    im.thumbnail((480, 480))
    im.convert("RGB").save(PREVIAS / nome, quality=70)
    return f"/media/prev/{nome}"


def limpar_previas(horas=3):
    limite = time.time() - horas * 3600
    for p in PREVIAS.glob("*.jpg"):
        if p.stat().st_mtime < limite:
            p.unlink(missing_ok=True)


def _clipe_v2(prompt, dur, i, tmp, saida, aw, ah, ow, oh, progresso, rotulo, frac):
    import random
    seed = random.randint(0, 2**31 - 1)
    pasta = tmp / f"q{i}"
    pasta.mkdir()
    k_total = min(MAX_QUADROS, math.ceil(dur * KFPS)) + 1
    base = imagens.criar(prompt, aw, ah, passos=1, seed=seed)
    base.save(pasta / "f0000.png")
    progresso(f"{rotulo}: imagem pronta, animando...", frac(0.15), _previa(base))
    zoom, dx, dy = MOVIMENTOS_V2[i % len(MOVIMENTOS_V2)]
    # cada quadro parte da imagem original com a câmera um pouco mais adiante (não acumula defeitos);
    # a IA redesenha os detalhes, o que dá vida ao movimento
    passo = min(1.0, 16 / max(1, k_total - 1))   # cenas longas andam mais devagar
    for k in range(1, k_total):
        progresso(f"{rotulo}: animando quadro {k + 1} de {k_total}...", frac(0.15 + 0.8 * k / k_total), None)
        t = k * passo
        movido = _mover(base, min(1.6, zoom ** t), dx * t, dy * t)
        novo = imagens.redesenhar(movido, prompt, forca=0.3, seed=seed)
        _cores_como(novo, base).save(pasta / f"f{k:04d}.png")
    taxa = (k_total - 1) / max(1.0, dur)      # quadros desenhados por segundo nesta cena
    n = int(dur * FPS)
    _run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{taxa:.4f}", "-i", str(pasta / "f%04d.png"), "-vf",
          f"scale={ow}:{oh}:flags=bicubic,framerate=fps={FPS}:interp_start=0:interp_end=255:scene=100,"
          f"zoompan=z='1+0.0006*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={ow}x{oh}:fps={FPS},"
          f"tpad=stop_mode=clone:stop_duration=3,format=yuv420p", "-frames:v", str(n),
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(saida)])
    return _duracao(saida)


# ---------------- V3: animação com permanência

def _clipe_v3(prompt, dur, i, tmp, saida, aw, ah, ow, oh, progresso, rotulo, frac, estado):
    """Como o V2, mas: mesma semente no vídeo inteiro, cada cena nasce da imagem da cena anterior
    (mesmo personagem/cores/estilo), força baixa no redesenho (o quadro muda pouco = sem tremedeira)
    e muito mais quadros desenhados por segundo."""
    from PIL import Image
    seed = estado["seed"]
    pasta = tmp / f"q{i}"
    pasta.mkdir()
    k_total = min(MAX_QUADROS_V3, math.ceil(dur * KFPS_V3)) + 1
    if estado.get("base") is None:
        base = imagens.criar(prompt, aw, ah, passos=1, seed=seed)
        estado["ref"] = base
    else:
        # a nova cena é redesenhada a partir da anterior: muda a ação, mantém o mundo e o personagem
        base = imagens.redesenhar(estado["base"], prompt, forca=0.62, seed=seed)
        base = Image.blend(base, _cores_como(base, estado["ref"]), 0.6)
    base.save(pasta / "f0000.png")
    progresso(f"{rotulo}: imagem pronta, animando...", frac(0.12), _previa(base))
    zoom, dx, dy = MOVIMENTOS_V2[i % len(MOVIMENTOS_V2)]
    passo = min(1.0, 20 / max(1, k_total - 1))
    anterior = base
    for k in range(1, k_total):
        if k % 2 == 1:
            progresso(f"{rotulo}: animando quadro {k + 1} de {k_total}...", frac(0.12 + 0.83 * k / k_total), None)
        t = k * passo
        movido = _mover(base, min(1.6, zoom ** t), dx * t, dy * t)
        novo = imagens.redesenhar(movido, prompt, forca=0.24, seed=seed)
        novo = _cores_como(novo, base)
        # mistura um pouco do quadro anterior (já movido) para os detalhes não "piscarem"
        novo = Image.blend(novo, _mover(anterior, zoom ** passo, dx * passo, dy * passo), 0.18)
        novo.save(pasta / f"f{k:04d}.png")
        anterior = novo
    estado["base"] = base
    taxa = (k_total - 1) / max(1.0, dur)
    n = int(dur * FPS_V3)
    _run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{taxa:.4f}", "-i", str(pasta / "f%04d.png"), "-vf",
          f"scale={ow}:{oh}:flags=bicubic,framerate=fps={FPS_V3}:interp_start=0:interp_end=255:scene=100,"
          f"zoompan=z='1+0.0005*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={ow}x{oh}:fps={FPS_V3},"
          f"tpad=stop_mode=clone:stop_duration=3,format=yuv420p", "-frames:v", str(n),
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", str(saida)])
    return _duracao(saida)


# efeitos sonoros sintetizados (nada é baixado da internet): palavra-chave -> som
_RUIDO = "anoisesrc=d={d}:c={c}:a={a}:r=44100"
EFEITOS = {
    "chuva":    _RUIDO.format(d="{d}", c="pink", a=0.5) + ",highpass=f=500,lowpass=f=7000,volume=0.8",
    "vento":    _RUIDO.format(d="{d}", c="brown", a=0.6) + ",bandpass=f=500:w=400,tremolo=f=0.25:d=0.7,volume=1.8",
    "mar":      _RUIDO.format(d="{d}", c="brown", a=0.7) + ",lowpass=f=1200,volume='0.25+0.75*pow(sin(PI*t/5),2)':eval=frame",
    "fogo":     "aevalsrc='0.7*gt(random(0),0.9965)*(random(1)-0.5)':s=44100:d={d},highpass=f=900,volume=1.4",
    "trovao":   _RUIDO.format(d="{d}", c="brown", a=1) + ",lowpass=f=300,volume='if(gt(t,0.8),2.2*exp(-(t-0.8)*1.1),0.04)':eval=frame",
    "passaros": "aevalsrc='0.22*sin(2*PI*(2800+900*sin(2*PI*14*t))*t)*gt(sin(2*PI*1.3*t),0.85)*gt(sin(2*PI*0.37*t),-0.3)':s=44100:d={d}",
    "cidade":   _RUIDO.format(d="{d}", c="brown", a=0.6) + ",lowpass=f=400,volume=1.6",
    "passos":   "aevalsrc='0.9*exp(-mod(t,0.55)*40)*(random(0)-0.5)':s=44100:d={d},lowpass=f=600,volume=1.5",
    "magia":    "aevalsrc='0.16*exp(-mod(t,1.7)*2.5)*(sin(2*PI*1568*t)+sin(2*PI*2093*t)+0.6*sin(2*PI*2637*t))':s=44100:d={d}",
    "explosao": _RUIDO.format(d="{d}", c="brown", a=1) + ",lowpass=f=500,volume='if(gt(t,0.3),3*exp(-(t-0.3)*1.6),0)':eval=frame",
    "espaco":   "aevalsrc='0.2*sin(2*PI*55*t)*(0.7+0.3*sin(2*PI*0.2*t))+0.12*sin(2*PI*82.4*t)':s=44100:d={d}",
    "motor":    _RUIDO.format(d="{d}", c="brown", a=0.8) + ",lowpass=f=250,tremolo=f=18:d=0.5,volume=1.8",
    "espada":   "aevalsrc='0.4*exp(-mod(t,1.3)*6)*(sin(2*PI*1200*t)+sin(2*PI*1830*t)+sin(2*PI*2650*t))/3':s=44100:d={d}",
    "multidao": _RUIDO.format(d="{d}", c="pink", a=0.5) + ",bandpass=f=1800:w=1500,tremolo=f=7:d=0.4,volume=0.9",
}
WHOOSH = _RUIDO.format(d=0.9, c="pink", a=0.8) + ",bandpass=f=1200:w=1500,volume='1.3*sin(PI*t/0.9)':eval=frame"
_PALAVRAS = [   # em ordem de prioridade (os mais marcantes primeiro)
    ("magia", r"magia|m[aá]gic|feiti[cç]|encant|brilh|fada|bruxa|mag[oa]s?\b|\bmagic|spell|sparkl|fairy|wizard|witch"),
    ("explosao", r"explo|bomba|\bexplosion|blast"),
    ("espada", r"batalha|\bluta|espada|guerra|cavaleiro|battle|\bfight|sword|\bwar\b|knight"),
    ("fogo", r"fogo|fogueira|chama|lareira|vulc[aã]o|\bfire|flame|campfire|volcano"),
    ("chuva", r"chuv|tempestade|garoa|\brain|storm"),
    ("trovao", r"trov[aã]o|trovoada|rel[aâ]mpago|\braio|thunder|lightning|storm|tempestade"),
    ("motor", r"\bnave|carro|motor|avi[aã]o|foguete|moto\b|\bcar\b|engine|plane|rocket|spaceship|vehicle"),
    ("mar", r"\bmar\b|oceano|praia|\bonda|navio|barco|\bsea\b|ocean|beach|wave|\bboat"),
    ("multidao", r"multid[aã]o|plateia|aplau|festa|torcida|crowd|cheer|party|audience"),
    ("passaros", r"p[aá]ssar|floresta|jardim|bosque|\bbird|forest|garden|\bwoods"),
    ("cidade", r"cidade|\brua\b|tr[aâ]nsito|\bcity|street|traffic"),
    ("passos", r"\banda\b|andando|caminh|corre|passos|\bwalk|running|footstep"),
    ("espaco", r"espa[cç]o|estrela|planeta|gal[aá]x|universo|astronauta|\bspace\b|\bstars?\b|planet|galaxy|astronaut"),
    ("vento", r"vento|ventania|montanha|deserto|\bwind|mountain|desert"),
]


def efeitos_para(texto):
    """Escolhe até 2 efeitos sonoros que combinam com a cena."""
    import re
    t = (texto or "").lower()
    return [nome for nome, rx in _PALAVRAS if re.search(rx, t)][:2]


def _sfx(nomes, dur, saida):
    """Gera um .wav com os efeitos da cena (misturados), com entrada e saída suaves."""
    if not nomes:
        return None
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for nm in nomes:
        cmd += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", EFEITOS[nm].format(d=f"{dur:.2f}")]
    fade = f"afade=t=in:d=0.6,afade=t=out:st={max(0.0, dur - 0.9):.2f}:d=0.9"
    if len(nomes) == 1:
        cmd += ["-af", f"aformat=channel_layouts=stereo,{fade}"]
    else:
        cmd += ["-filter_complex", f"amix=inputs={len(nomes)}:normalize=0,aformat=channel_layouts=stereo,{fade}"]
    cmd += ["-ar", "44100", str(saida)]
    try:
        _run(cmd)
        return saida
    except Exception as e:  # noqa: BLE001
        print("[video] efeito sonoro falhou:", nomes, e)
        return None


def gerar(cenas, voz_id, formato="horizontal", modelo="v1", segundos=None, progresso=lambda msg, frac=None, prev=None: None):
    """cenas: [{"prompt": "english image prompt", "fala": "narração"}]. Devolve o nome do mp4 em PASTA."""
    (gw, gh), (ow, oh), (aw, ah), (fonte, margem) = FORMATOS.get(formato, FORMATOS["horizontal"])
    alvo = ((segundos + (len(cenas) - 1) * FADE) / len(cenas)) if segundos else 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clipes, falas, duracoes = [], [], []
        # as narrações são feitas todas ao mesmo tempo (é rede, não CPU) enquanto as imagens são desenhadas
        vozes = ThreadPoolExecutor(4)
        pedidos = [vozes.submit(voz.falar, c["fala"], voz_id) if c.get("fala") else None for c in cenas]
        n_cenas = len(cenas)
        import random
        estado = {"seed": random.randint(0, 2**31 - 1), "base": None}   # V3: o mesmo "mundo" no vídeo inteiro
        sons = []
        for i, c in enumerate(cenas):
            rotulo = f"Cena {i + 1} de {n_cenas}"
            frac = lambda x, i=i: 0.93 * (i + x) / n_cenas  # noqa: E731
            progresso(f"{rotulo}: desenhando...", frac(0.0), None)
            try:
                nome_voz = pedidos[i].result(timeout=120) if pedidos[i] else None
            except Exception:  # noqa: BLE001
                nome_voz = None
            audio = None
            if nome_voz:   # guarda a narração junto do vídeo (a limpeza da pasta de voz não apaga no meio)
                audio = tmp / f"a{i}{Path(nome_voz).suffix}"
                shutil.move(str(voz.PASTA / nome_voz), audio)
            dur = max(3.2, alvo, (_duracao(audio) if audio else 3.0) + 0.9)
            clipe = tmp / f"c{i}.mp4"
            prompt = c["prompt"] + ", cinematic, high quality, detailed"
            if modelo == "v3":
                dur = _clipe_v3(prompt, dur, i, tmp, clipe, aw, ah, ow, oh, progresso, rotulo, frac, estado)
                sons.append(_sfx(efeitos_para(f"{c.get('fala', '')} {c['prompt']}"), dur, tmp / f"s{i}.wav"))
            elif modelo == "v2":
                dur = _clipe_v2(prompt, dur, i, tmp, clipe, aw, ah, ow, oh, progresso, rotulo, frac)
            else:
                img = tmp / f"i{i}.png"
                quadro = imagens.criar(prompt, gw, gh, passos=1)
                quadro.save(img)
                progresso(f"{rotulo}: dando movimento...", frac(0.7), _previa(quadro))
                dur = _clipe_v1(img, dur, i, clipe, ow, oh)
            clipes.append(clipe)
            falas.append(audio)
            duracoes.append(dur)

        vozes.shutdown(wait=False)
        progresso("Montando o vídeo com narração e trilha...", 0.95, None)
        inicios, t = [], 0.0
        for d in duracoes:
            inicios.append(t)
            t += d - FADE
        total = t + FADE

        srt = tmp / "legendas.srt"
        linhas = []
        for i, c in enumerate(cenas):
            if c.get("fala"):
                ini, fim = inicios[i] + 0.3, inicios[i] + duracoes[i] - FADE
                linhas.append(f"{len(linhas) + 1}\n{_srt_tempo(ini)} --> {_srt_tempo(fim)}\n{c['fala']}\n")
        srt.write_text("\n".join(linhas), encoding="utf-8")

        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for c in clipes:
            cmd += ["-i", str(c)]
        for a in falas:
            if a:
                cmd += ["-i", str(a)]
        for a in sons:
            if a:
                cmd += ["-i", str(a)]
        transicoes = len(clipes) - 1 if modelo == "v3" else 0
        for _ in range(transicoes):
            cmd += ["-f", "lavfi", "-t", "0.9", "-i", WHOOSH]
        trilha = ("0.05*(sin(2*PI*110*t)+0.7*sin(2*PI*164.81*t)+0.6*sin(2*PI*220*t)+0.45*sin(2*PI*277.18*t))"
                  "*(0.75+0.25*sin(2*PI*0.18*t))")
        cmd += ["-f", "lavfi", "-t", f"{total:.2f}", "-i", f"aevalsrc={trilha}:s=44100:c=stereo"]

        filtros, ultimo = [], "[0:v]"
        for i in range(1, len(clipes)):
            saida = f"[v{i}]"
            filtros.append(f"{ultimo}[{i}:v]xfade=transition=fade:duration={FADE}:offset={inicios[i]:.3f}{saida}")
            ultimo = saida
        srt_esc = str(srt).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
        estilo = (f"FontName=DejaVu Sans,FontSize={fonte},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                  f"BorderStyle=1,Outline=2,Shadow=0,MarginV={margem},Alignment=2")
        filtros.append(f"{ultimo}subtitles='{srt_esc}':force_style='{estilo}'[vout]")

        idx_audio = len(clipes)
        mix = []
        for i, a in enumerate(falas):
            if a:
                ms = int((inicios[i] + 0.35) * 1000)
                filtros.append(f"[{idx_audio}:a]aresample=44100,aformat=channel_layouts=stereo,"
                               f"adelay={ms}|{ms}[f{i}]")
                mix.append(f"[f{i}]")
                idx_audio += 1
        for i, a in enumerate(sons):
            if a:
                ms = int(inicios[i] * 1000)
                filtros.append(f"[{idx_audio}:a]adelay={ms}|{ms},volume=0.8[s{i}]")
                mix.append(f"[s{i}]")
                idx_audio += 1
        for k in range(transicoes):
            ms = int(max(0.0, inicios[k + 1] - 0.15) * 1000)
            filtros.append(f"[{idx_audio}:a]aformat=channel_layouts=stereo,adelay={ms}|{ms},volume=0.35[w{k}]")
            mix.append(f"[w{k}]")
            idx_audio += 1
        filtros.append(f"[{idx_audio}:a]lowpass=f=900,afade=t=in:d=1.5,afade=t=out:st={max(0, total - 2):.2f}:d=2,"
                       f"volume=0.55[trilha]")
        mix.append("[trilha]")
        filtros.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=longest,"
                       f"atrim=0:{total:.2f}[aout]")

        nome = f"{uuid.uuid4().hex}.mp4"
        script = tmp / "filtros.txt"
        script.write_text(";".join(filtros), encoding="utf-8")
        cmd += ["-filter_complex_script", str(script), "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", f"{total:.2f}",
                str(PASTA / nome)]
        _run(cmd)
    return nome
