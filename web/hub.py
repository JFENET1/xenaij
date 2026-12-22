"""
Xenai Hub: eventos com missões. Cada missão cumprida dá +10 mensagens e +10 imagens.

O progresso é contado pelo servidor, a partir do que a pessoa fez de verdade
(mensagens, imagens, chamadas, sites...), só dentro do período do evento.
Nada de clicar e ganhar: o resgate só passa se a missão estiver feita.
"""
import json
import time
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
PREMIO_MSGS = 10
PREMIO_IMGS = 10


def _ts(data: str, fim=False) -> float:
    d = datetime.strptime(data, "%Y-%m-%d").replace(tzinfo=FUSO)
    return d.timestamp() + (86400 if fim else 0)


# tipo de missão: msg (o que você escreve), img (imagem gerada), voz (CallHere), site, video,
# pensar (modo Pensar), pesquisa, upload (foto/arquivo), tarefa
EVENTOS = [
    {
        "id": "natal26", "titulo": "Natal Xenai 2026", "tema": "natal", "icone": "gift",
        "desc": "Entre no clima do Natal com a Xenai e ganhe créditos extras.",
        "inicio": "2026-12-01", "fim": "2026-12-30",
        "missoes": [
            {"id": "natal26-ola", "titulo": "Deseje Feliz Natal", "desc": "Mande \"Feliz Natal\" para a Xenai no chat.",
             "tipo": "msg", "palavras": ["feliz natal"], "meta": 1, "icone": "chat"},
            {"id": "natal26-img", "titulo": "Imagem natalina", "desc": "Gere uma imagem de Natal (Papai Noel, árvore, renas...).",
             "tipo": "img", "palavras": ["natal", "christmas", "santa", "papai noel", "reindeer", "rena", "xmas"], "meta": 1, "icone": "image"},
            {"id": "natal26-ceia", "titulo": "Chef da ceia", "desc": "Peça uma receita para a ceia (panetone, rabanada, peru...).",
             "tipo": "msg", "palavras": ["ceia", "panetone", "rabanada", "peru", "chester", "receita de natal"], "meta": 1, "icone": "book"},
            {"id": "natal26-voz", "titulo": "Ligue para a Xenai", "desc": "Converse por voz no CallHere.",
             "tipo": "voz", "meta": 1, "icone": "phone"},
            {"id": "natal26-video", "titulo": "Vídeo de Natal", "desc": "Gere um vídeo com o botão Gerar vídeo.",
             "tipo": "video", "meta": 1, "icone": "video"},
        ],
    },
    {
        "id": "anonovo27", "titulo": "Virada 2027", "tema": "anonovo", "icone": "spark",
        "desc": "Comece 2027 com metas, fogos e créditos extras.",
        "inicio": "2026-12-31", "fim": "2027-01-06",
        "missoes": [
            {"id": "ano27-meta", "titulo": "Meta para 2027", "desc": "Conte para a Xenai uma meta sua para 2027.",
             "tipo": "msg", "palavras": ["2027", "meta", "ano novo", "resolucao"], "meta": 1, "icone": "chat"},
            {"id": "ano27-fogos", "titulo": "Céu de fogos", "desc": "Gere uma imagem de fogos de artifício.",
             "tipo": "img", "palavras": ["fogos", "firework", "reveillon", "new year", "ano novo"], "meta": 1, "icone": "image"},
            {"id": "ano27-site", "titulo": "Contagem regressiva", "desc": "Crie um site no Xena Code.",
             "tipo": "site", "meta": 1, "icone": "code"},
            {"id": "ano27-tarefa", "titulo": "Lembrete do ano", "desc": "Crie uma tarefa ou lembrete.",
             "tipo": "tarefa", "meta": 1, "icone": "tasks"},
        ],
    },
    {
        "id": "primeiros", "titulo": "Primeiros passos", "tema": "base", "icone": "star", "sempre": True,
        "desc": "Conheça tudo o que a Xenai faz. Missões que nunca expiram.",
        "missoes": [
            {"id": "pp-msgs", "titulo": "Bate-papo", "desc": "Mande 5 mensagens para a Xenai.",
             "tipo": "msg", "palavras": [], "meta": 5, "icone": "chat"},
            {"id": "pp-pensar", "titulo": "Pense comigo", "desc": "Faça uma pergunta com o modo Pensar ligado.",
             "tipo": "pensar", "meta": 1, "icone": "bulb"},
            {"id": "pp-pesquisa", "titulo": "Pesquisadora", "desc": "Peça uma pesquisa na internet.",
             "tipo": "pesquisa", "meta": 1, "icone": "globe"},
            {"id": "pp-arquivo", "titulo": "Me mostra", "desc": "Envie uma foto ou um arquivo.",
             "tipo": "upload", "meta": 1, "icone": "clip"},
            {"id": "pp-site", "titulo": "Meu primeiro site", "desc": "Crie um site no Xena Code.",
             "tipo": "site", "meta": 1, "icone": "code"},
        ],
    },
]
MISSOES = {m["id"]: (e, m) for e in EVENTOS for m in e["missoes"]}


def criar_tabela(con):
    con.execute("CREATE TABLE IF NOT EXISTS hub_resgates (user_id INTEGER NOT NULL, missao TEXT NOT NULL, "
                "criado REAL NOT NULL, PRIMARY KEY (user_id, missao))")


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _janela(e):
    if e.get("sempre"):
        return 0.0, float("inf")
    return _ts(e["inicio"]), _ts(e["fim"], fim=True)


def _estado(e, agora):
    if e.get("sempre"):
        return "ativo"
    a, b = _janela(e)
    return "futuro" if agora < a else "encerrado" if agora >= b else "ativo"


def _progresso(con, uid, m, a, b) -> int:
    t = m["tipo"]
    if t in ("site", "upload", "tarefa"):
        tabela, col = {"site": ("sites", "created_at"), "upload": ("uploads", "created_at"),
                       "tarefa": ("tarefas", "criado")}[t]
        return con.execute(f"SELECT COUNT(*) FROM {tabela} WHERE user_id = ? AND {col} >= ? AND {col} < ?",
                           (uid, a, b)).fetchone()[0]
    papel = "assistant" if t in ("img", "video", "pensar", "pesquisa") else "user"
    linhas = con.execute(
        "SELECT m.content, m.extra FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.user_id = ? AND m.role = ? AND m.created_at >= ? AND m.created_at < ?", (uid, papel, a, b)).fetchall()
    palavras = [_norm(p) for p in m.get("palavras", [])]
    n = 0
    for conteudo, extra in linhas:
        try:
            ex = json.loads(extra) if extra else {}
        except ValueError:
            ex = {}
        if t == "msg":
            texto = _norm(conteudo)          # vale no chat escrito ou falado
        elif t == "voz":
            n += bool(ex.get("voz"))
            continue
        elif t == "img":
            if not (ex.get("image_prompt") or ex.get("img_v2")):
                continue
            texto = _norm(str(ex.get("image_prompt", "")) + " " + (conteudo or ""))
        elif t == "video":
            n += bool(ex.get("video"))
            continue
        elif t == "pensar":
            n += bool(ex.get("pensamento"))
            continue
        elif t == "pesquisa":
            n += bool(ex.get("sources"))
            continue
        else:
            continue
        if not palavras or any(p in texto for p in palavras):
            n += 1
    return n


def listar(con, uid) -> dict:
    agora = time.time()
    feitos = {r[0] for r in con.execute("SELECT missao FROM hub_resgates WHERE user_id = ?", (uid,))}
    saida = []
    for e in EVENTOS:
        estado = _estado(e, agora)
        if estado == "encerrado":
            continue
        a, b = _janela(e)
        missoes = []
        for m in e["missoes"]:
            prog = _progresso(con, uid, m, a, b) if estado == "ativo" else 0
            missoes.append({"id": m["id"], "titulo": m["titulo"], "desc": m["desc"], "icone": m["icone"],
                            "meta": m["meta"], "progresso": min(prog, m["meta"]),
                            "feita": prog >= m["meta"], "resgatada": m["id"] in feitos})
        saida.append({"id": e["id"], "titulo": e["titulo"], "desc": e["desc"], "tema": e["tema"], "icone": e["icone"],
                      "estado": estado, "sempre": bool(e.get("sempre")),
                      "inicio": None if e.get("sempre") else a, "fim": None if e.get("sempre") else b,
                      "missoes": missoes})
    ordem = {"ativo": 0, "futuro": 1}
    saida.sort(key=lambda x: (ordem[x["estado"]], x["sempre"]))
    pendentes = sum(1 for e in saida for m in e["missoes"] if m["feita"] and not m["resgatada"])
    return {"eventos": saida, "premio": {"msgs": PREMIO_MSGS, "imgs": PREMIO_IMGS}, "para_resgatar": pendentes}


def resgatar(con, uid, missao_id) -> str | None:
    """Dá o prêmio se a missão estiver feita. Devolve uma mensagem de erro, ou None se deu certo."""
    if missao_id not in MISSOES:
        return "Missão não encontrada."
    e, m = MISSOES[missao_id]
    if _estado(e, time.time()) != "ativo":
        return "Este evento não está acontecendo agora."
    if con.execute("SELECT 1 FROM hub_resgates WHERE user_id = ? AND missao = ?", (uid, missao_id)).fetchone():
        return "Você já resgatou esta missão."
    a, b = _janela(e)
    if _progresso(con, uid, m, a, b) < m["meta"]:
        return "Missão ainda não concluída."
    con.execute("INSERT INTO hub_resgates (user_id, missao, criado) VALUES (?, ?, ?)", (uid, missao_id, time.time()))
    con.execute("UPDATE users SET msgs_bonus = msgs_bonus + ?, imgs_bonus = imgs_bonus + ? WHERE id = ?",
                (PREMIO_MSGS, PREMIO_IMGS, uid))
    return None
