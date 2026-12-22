"""
Gerador de vídeo com áudio da Xenai.

Roda inteiro na CPU:
  1. a Xenai escreve um roteiro com cenas (narração em português + descrição visual),
  2. cada cena vira uma imagem (SD-Turbo),
  3. cada imagem ganha movimento de câmera (zoom e panorâmica) e transições suaves,
  4. a narração é falada com a voz neural escolhida pelo usuário,
  5. uma trilha ambiente é sintetizada e mixada por baixo da voz,
  6. legendas são gravadas no vídeo. Sai um MP4 (H.264 + AAC) que toca em qualquer celular.
"""
import json
import subprocess
import tempfile
import uuid
from pathlib import Path

import imagens
import voz

PASTA = imagens.PASTA / "videos"
PASTA.mkdir(parents=True, exist_ok=True)
LADO = 720
FPS = 25
FADE = 0.7

# movimentos de câmera alternados (zoom in, zoom out, panorâmicas)
MOVIMENTOS = [
    "z='min(1+0.0009*on,1.22)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
    "z='max(1.22-0.0009*on,1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
    "z='1.18':x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'",
    "z='1.18':x='(iw-iw/zoom)*(1-on/{n})':y='(ih-ih/zoom)*0.4'",
]


def _duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(arq)],
                       capture_output=True, text=True, timeout=30)
    return float(json.loads(r.stdout)["format"]["duration"])


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-600:])


def _srt_tempo(t):
    h, t = divmod(t, 3600)
    m, s = divmod(t, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def gerar(cenas, voz_id, progresso=lambda msg: None):
    """cenas: [{"prompt": "english image prompt", "fala": "narração em português"}]. Devolve o nome do mp4."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clipes, falas, duracoes = [], [], []
        for i, c in enumerate(cenas):
            progresso(f"Criando a cena {i + 1} de {len(cenas)}...")
            img = imagens.PASTA / imagens.gerar(c["prompt"] + ", cinematic, high quality, detailed", passos=2)
            audio = None
            nome_voz = voz.falar(c["fala"], voz_id) if c.get("fala") else None
            if nome_voz:
                audio = voz.PASTA / nome_voz
            dur = max(3.2, (_duracao(audio) if audio else 3.0) + 0.9)
            n = int(dur * FPS)
            mov = MOVIMENTOS[i % len(MOVIMENTOS)].format(n=n)
            clipe = tmp / f"c{i}.mp4"
            _run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(img), "-vf",
                  f"scale={LADO * 2}:{LADO * 2}:flags=lanczos,zoompan={mov}:d={n}:s={LADO}x{LADO}:fps={FPS},"
                  "format=yuv420p", "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                  str(clipe)])
            clipes.append(clipe)
            falas.append(audio)
            duracoes.append(n / FPS)
            img.unlink(missing_ok=True)

        progresso("Montando o vídeo com áudio...")
        # início de cada cena no vídeo final (as transições sobrepõem FADE segundos)
        inicios, t = [], 0.0
        for d in duracoes:
            inicios.append(t)
            t += d - FADE
        total = t + FADE

        # legendas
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
        # trilha ambiente: acorde suave com leve pulsação
        trilha = ("0.05*(sin(2*PI*110*t)+0.7*sin(2*PI*164.81*t)+0.6*sin(2*PI*220*t)+0.45*sin(2*PI*277.18*t))"
                  "*(0.75+0.25*sin(2*PI*0.18*t))")
        cmd += ["-f", "lavfi", "-t", f"{total:.2f}", "-i", f"aevalsrc={trilha}:s=44100:c=stereo"]

        filtros, ultimo = [], "[0:v]"
        for i in range(1, len(clipes)):
            saida = f"[v{i}]"
            filtros.append(f"{ultimo}[{i}:v]xfade=transition=fade:duration={FADE}:offset={inicios[i]:.3f}{saida}")
            ultimo = saida
        srt_esc = str(srt).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
        estilo = ("FontName=DejaVu Sans,FontSize=15,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                  "BorderStyle=1,Outline=2,Shadow=0,MarginV=28,Alignment=2")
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
        filtros.append(f"[{idx_audio}:a]lowpass=f=900,afade=t=in:d=1.5,afade=t=out:st={max(0, total - 2):.2f}:d=2,"
                       f"volume=0.55[trilha]")
        mix.append("[trilha]")
        filtros.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=longest,"
                       f"atrim=0:{total:.2f}[aout]")

        nome = f"{uuid.uuid4().hex}.mp4"
        cmd += ["-filter_complex", ";".join(filtros), "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", f"{total:.2f}",
                str(PASTA / nome)]
        _run(cmd)
        for a in falas:
            if a:
                a.unlink(missing_ok=True)
    return nome
