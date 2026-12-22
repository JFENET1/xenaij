"""
Memória da Xenai: ela lembra de cada conversa do usuário.

Três camadas (sempre por usuário; nada disso é compartilhado com outras pessoas):
  1. Fatos: coisas duradouras sobre a pessoa ("se chama Ana", "gosta de Python"), extraídas
     automaticamente ou quando o usuário pede "lembra que ...".
  2. Resumos: cada conversa ganha um resumo curto, usado nas outras conversas.
  3. Trechos: tudo que foi dito fica num índice de busca (FTS5); quando o assunto volta,
     os trechos relevantes de conversas antigas entram no contexto.
Antes de guardar, telefones, IPs, e-mails e documentos são removidos.
"""
import queue
import re
import threading
import time

from privacidade import remover_dados_pessoais

SCHEMA = """
CREATE TABLE IF NOT EXISTS memorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    texto TEXT NOT NULL,
    criado REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS mem_trechos USING fts5(texto, user_id UNINDEXED, cid UNINDEXED,
                                                         papel UNINDEXED, criado UNINDEXED);
"""

LEMBRAR_RE = re.compile(r"^\s*(?:xenai[,\s]+)?(?:por favor[,\s]+)?(?:lembr[ae](?:-se)?|guarde|memorize|anote)"
                        r"\s+(?:de\s+|que\s+|isso:?\s*)?(.{4,300})$", re.I | re.S)
# frases que costumam conter algo duradouro sobre a pessoa
PESSOAL_RE = re.compile(r"\b(meu nome|me chamo|eu sou|sou (?:um|uma|de|do|da)|eu tenho|tenho \d+|moro|trabalho|"
                        r"estudo|gosto|adoro|amo|odeio|prefiro|minha (?:m[ãa]e|esposa|namorada|filha|irm[ãa]|cidade|"
                        r"profiss[ãa]o|empresa)|meu (?:pai|marido|namorado|filho|irm[ãa]o|cachorro|gato|time|trabalho)|"
                        r"me chame|pode me chamar|nasci|meu objetivo|estou aprendendo|quero aprender)\b", re.I)
STOP = set("para pela pelo como quando onde qual quais quem porque sobre isso esse essa este esta muito mais "
           "menos você voce ainda depois antes também tambem então entao agora aqui pode poderia queria quero "
           "fazer faça faz tenho estou está esta são sao será sera seria uma umas uns dele dela meus minhas "
           "seus suas nosso nossa aquele aquela tudo nada algo alguma algum cada".split())

TRIGGER_FATOS = ("Você extrai FATOS DURADOUROS sobre o usuário a partir da mensagem dele (nome, apelido, idade, "
                 "cidade, profissão, estudos, gostos, preferências, objetivos, pessoas e bichos próximos). "
                 "Ignore perguntas, pedidos e coisas passageiras. Nunca inclua telefones, e-mails, endereços, "
                 "documentos ou senhas. Escreva cada fato em terceira pessoa, curto, começando com '- ' "
                 "(ex.: '- O usuário se chama Ana.'). Se não houver nenhum fato, responda só: NENHUM")
TRIGGER_RESUMO = ("Resuma a conversa abaixo em UMA ou DUAS frases curtas em português, dizendo o assunto e o que "
                  "foi decidido ou feito. Não use listas. Não inclua dados pessoais como telefones ou e-mails.")


def criar_tabelas(con):
    con.executescript(SCHEMA)


def _limpo(texto, n=600):
    return remover_dados_pessoais(re.sub(r"\s+", " ", texto or "")).strip()[:n]


def indexar(con, uid, cid, papel, texto):
    t = _limpo(texto, 1200)
    if len(t) >= 12:
        con.execute("INSERT INTO mem_trechos (texto, user_id, cid, papel, criado) VALUES (?, ?, ?, ?, ?)",
                    (t, uid, cid, papel, time.time()))


def reindexar_tudo(con):
    """Primeira vez: coloca as mensagens antigas no índice de memória."""
    if con.execute("SELECT 1 FROM mem_trechos LIMIT 1").fetchone():
        return
    rows = con.execute("SELECT c.user_id, m.conversation_id, m.role, m.content FROM messages m "
                       "JOIN conversations c ON c.id = m.conversation_id ORDER BY m.id").fetchall()
    for r in rows:
        indexar(con, r[0], r[1], r[2], r[3])


def salvar_fato(con, uid, texto):
    t = _limpo(texto, 240).rstrip(".") + "."
    if len(t) < 6:
        return False
    chave = re.sub(r"\W+", " ", t.lower()).strip()
    for r in con.execute("SELECT texto FROM memorias WHERE user_id = ?", (uid,)).fetchall():
        if re.sub(r"\W+", " ", r[0].lower()).strip() == chave:
            return False
    con.execute("INSERT INTO memorias (user_id, texto, criado) VALUES (?, ?, ?)", (uid, t, time.time()))
    # mantém no máximo 60 fatos (descarta os mais antigos)
    con.execute("DELETE FROM memorias WHERE user_id = ? AND id NOT IN "
                "(SELECT id FROM memorias WHERE user_id = ? ORDER BY id DESC LIMIT 60)", (uid, uid))
    return True


def pedido_lembrar(texto):
    """'lembra que eu sou vegetariano' -> 'O usuário disse: eu sou vegetariano'."""
    m = LEMBRAR_RE.match(texto or "")
    if not m:
        return None
    t = m.group(1).strip().rstrip(".!")
    return t if t.lower().startswith("o usuário") else f"O usuário disse: {t}"


def _palavras(texto):
    ws = [w for w in re.findall(r"\w{4,}", (texto or "").lower()) if w not in STOP]
    vistos = []
    for w in ws:
        if w not in vistos:
            vistos.append(w)
    return vistos[:12]


def contexto(con, uid, cid, pergunta):
    """Bloco de texto com o que a Xenai lembra desta pessoa (para o prompt de sistema)."""
    partes = []
    fatos = [r[0] for r in con.execute("SELECT texto FROM memorias WHERE user_id = ? ORDER BY id DESC LIMIT 25",
                                       (uid,)).fetchall()][::-1]
    if fatos:
        partes.append("Fatos sobre o USUÁRIO (a pessoa que está falando com você; você é a Xenai):\n- "
                      + "\n- ".join(fatos))
    resumos = con.execute("SELECT title, resumo FROM conversations WHERE user_id = ? AND id != ? AND resumo IS NOT NULL "
                          "ORDER BY updated_at DESC LIMIT 5", (uid, cid or -1)).fetchall()
    if resumos:
        partes.append("Conversas anteriores com esta pessoa:\n- " +
                      "\n- ".join(f'"{r[0]}": {r[1]}' for r in resumos))
    ws = _palavras(pergunta)
    if ws:
        consulta = " OR ".join(f'"{w}"' for w in ws)
        try:
            rows = con.execute("SELECT texto, papel FROM mem_trechos WHERE mem_trechos MATCH ? AND user_id = ? "
                               "AND cid != ? ORDER BY bm25(mem_trechos) LIMIT 4",
                               (consulta, uid, cid or -1)).fetchall()
        except Exception:  # noqa: BLE001
            rows = []
        if rows:
            partes.append("Trechos de conversas antigas que podem ter a ver com o assunto:\n- " +
                          "\n- ".join(("Usuário: " if r[1] == "user" else "Você: ") + r[0][:300] for r in rows))
    if not partes:
        return ""
    return ("\n\nMEMÓRIA (você lembra de conversas anteriores com esta pessoa; use com naturalidade só quando "
            "ajudar, sem dizer que está lendo uma memória):\n" + "\n\n".join(partes))


# ------------------------------------------------------------------ trabalho em segundo plano

def _pergunta(texto):
    t = texto.strip().lower()
    return t.endswith("?") or bool(re.match(r"(voc[êe] (lembra|sabe)|qual|quais|quem|onde|quando|como|por que|o que)\b", t))


def _fundamentado(fato, texto):
    """Evita fatos inventados: nomes próprios e números do fato precisam estar no que a pessoa escreveu."""
    original = texto.lower()
    corpo = re.sub(r"^(o|a) usu[áa]rio\s*", "", fato.strip(), flags=re.I)
    chaves = re.findall(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wáéíóúâêôãõç]{2,}\b", corpo[1:]) + re.findall(r"\d+", corpo)
    return all(c.lower() in original for c in chaves)


class Interrompido(Exception):
    """Alguém mandou mensagem: o trabalho de memória para na hora e é refeito depois."""


class Trabalhador:
    """Fila de tarefas de memória (extrair fatos, resumir conversas) que roda depois das respostas."""

    def __init__(self, db, brain):
        self.db, self.brain = db, brain
        self.fila = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def depois_da_resposta(self, uid, cid, texto_usuario):
        self.fila.put((uid, cid, texto_usuario))

    def _loop(self):
        while True:
            uid, cid, texto = self.fila.get()
            try:
                # dá prioridade a quem está conversando: espera a IA ficar livre
                time.sleep(1.5)
                while self.brain.lock.locked():
                    time.sleep(0.5)
                if texto and PESSOAL_RE.search(texto) and not pedido_lembrar(texto) and not _pergunta(texto):
                    self._fatos(uid, texto)
                self._resumo(uid, cid)
            except Interrompido:
                self.fila.put((uid, cid, texto))       # refaz quando a pessoa terminar de conversar
                time.sleep(3)
            except Exception as e:  # noqa: BLE001
                print("[memoria]", e)

    def _fatos(self, uid, texto):
        out = self.brain.complete([{"role": "system", "content": TRIGGER_FATOS},
                                   {"role": "user", "content": texto[:1500]}], max_new_tokens=90, temperature=0.2,
                                  fundo=True)
        if not out or "NENHUM" in out.upper()[:12]:
            return
        with self.db() as con:
            for linha in out.splitlines():
                linha = linha.strip()
                if linha.startswith(("-", "•", "*")):
                    fato = linha.lstrip("-•* ").strip()
                    if 6 <= len(fato) <= 200 and "NENHUM" not in fato.upper() and _fundamentado(fato, texto):
                        salvar_fato(con, uid, fato)

    def _resumo(self, uid, cid):
        with self.db() as con:
            conv = con.execute("SELECT resumo_n FROM conversations WHERE id = ? AND user_id = ?", (cid, uid)).fetchone()
            if not conv:
                return
            n = con.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (cid,)).fetchone()[0]
            if n < 2 or (conv[0] and n - conv[0] < 4):
                return
            rows = con.execute("SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 16",
                               (cid,)).fetchall()[::-1]
        texto = "\n".join(("Usuário: " if r[0] == "user" else "Xenai: ") + r[1][:500] for r in rows)
        out = self.brain.complete([{"role": "system", "content": TRIGGER_RESUMO},
                                   {"role": "user", "content": texto[-5000:]}], max_new_tokens=80, temperature=0.2,
                                  fundo=True)
        out = _limpo(out, 400)
        if out:
            with self.db() as con:
                con.execute("UPDATE conversations SET resumo = ?, resumo_n = ? WHERE id = ?", (out, n, cid))
