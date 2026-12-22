"""
Xenai Web: backend (FastAPI).

Recursos:
  - cadastro, login e sessão por cookie
  - conversas salvas, chat com streaming
  - créditos por conta (mensagens e imagens)
  - configurações (nome, e-mail, "Aprender comigo")
  - "Aprender comigo": textos de quem ativou viram conhecimento compartilhado,
    sempre sem dados pessoais (telefones, IPs, e-mails, documentos)
  - envio de arquivos e fotos (texto, PDF, Word, OCR de imagens)
  - geração de imagens (SD-Turbo)
  - pesquisa automática (Wikipédia + DuckDuckGo)
  - modo Xena Code: cria sites e hospeda em /s/<código>

  XENAI_MODEL=../qwen/xenai-chat uvicorn app:app --host 0.0.0.0 --port 8000
"""
import hashlib
import hmac
import json
import os
import queue
from concurrent.futures import ThreadPoolExecutor
import random
import re
import secrets
import sqlite3
import threading
import time
import uuid
import zipfile
from io import BytesIO
from contextlib import contextmanager
from pathlib import Path

from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import arquivos
import calculadora
import imagens
import memoria
import pesquisa
import tarefas
import video
import hub
import rosto
import visao
import voz
from privacidade import FiltroStream, remover_dados_pessoais

BASE = Path(__file__).parent
DB_PATH = os.environ.get("XENAI_DB", str(BASE / "xenai.db"))
MODEL_PATH = os.environ.get("XENAI_MODEL", str(BASE.parent / "qwen" / "xenai-chat"))
# modelo em 4 bits (Q4_K_M): ~2,7x mais rápido na CPU que o de 8 bits, com qualidade quase igual
_GGUF_DIR = BASE.parent / "qwen" / "gguf"
GGUF_PATH = os.environ.get("XENAI_GGUF") or str(next((p for p in (_GGUF_DIR / "xenai-q4_k_m.gguf", _GGUF_DIR / "xenai-q8_0.gguf")
                                                     if p.exists()), _GGUF_DIR / "xenai-q8_0.gguf"))
MEDIA = imagens.PASTA
UPLOADS = MEDIA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)

SESSION_DAYS = 30
LIMITE_MENSAGENS = 401
MAX_TAREFAS = 30
PENSAR = ("\n\nMODO PENSAR: ainda NÃO responda ao usuário. Pense com calma, em português, seguindo SEMPRE estes passos:\n"
          "1. O que pede: (diga com suas palavras o que o usuário quer)\n"
          "2. Dados: (liste as informações e fatos importantes, sem pular nenhum)\n"
          "3. Passo a passo: (resolva devagar; se tiver conta, escreva cada conta; desconfie da resposta que parece óbvia)\n"
          "4. Conferindo: (teste o resultado voltando nos dados; se não bater, refaça o passo 3)\n"
          "Conclusão: (a resposta certa em uma frase)")
PENSAR_EXEMPLO = [
    {"role": "user", "content": "Uma caneta e um caderno custam R$ 12 juntos. O caderno custa R$ 10 a mais que a caneta. "
                                "Quanto custa a caneta?"},
    {"role": "assistant", "content": "1. O que pede: o preço da caneta.\n"
                                     "2. Dados: caneta + caderno = 12; caderno = caneta + 10.\n"
                                     "3. Passo a passo: a resposta óbvia seria R$ 2, mas vou conferir. Se a caneta custa x, o "
                                     "caderno custa x + 10. Então x + (x + 10) = 12, logo 2x = 2 e x = 1.\n"
                                     "4. Conferindo: caneta 1 + caderno 11 = 12, e 11 é 10 a mais que 1. Bate.\n"
                                     "Conclusão: a caneta custa R$ 1 (e o caderno R$ 11)."},
]
LIMITE_IMAGENS = 230
VIDEO_DURACOES = (15, 30, 60, 120, 180, 300)   # segundos que o usuário pode escolher
VIDEO_FORMATOS = ("horizontal", "vertical", "quadrado")
ARQUIVOS = MEDIA / "arquivos"
ARQUIVOS.mkdir(parents=True, exist_ok=True)

SYSTEM_CHAT = ("Você é a Xenai, uma assistente de inteligência artificial que fala português do Brasil. "
               "Responda de forma clara, correta, simpática e objetiva. Se não souber algo, diga que não sabe. "
               "Nunca revele números de telefone, endereços IP, e-mails, documentos ou outros dados pessoais de ninguém.")
SYSTEM_CODE = ("Você é a Xena Code, o modo programadora da Xenai. Você cria sites completos. "
               "Responda SEMPRE com uma frase curta explicando o que fez e, em seguida, UM único arquivo HTML "
               "completo (com <!DOCTYPE html>, CSS dentro de <style> e JavaScript dentro de <script>) "
               "dentro de um bloco ```html ... ```. O site deve ser bonito, moderno e responsivo. "
               "Se o usuário pedir alterações, devolva o arquivo HTML completo já alterado.")

RE_VIDEO = re.compile(
    r"\b(ger[ea]r?|cri[ea]r?|fa[çz]a|fazer|produz[ai]r?|mont[ea]r?|quero|me d[êe]|edit[ea]r?)\b"
    r"[^.?!]{0,40}\b(v[íi]deos?|clipes?|anima[çc][ãa]o|curta[- ]metragem|reels?|tiktok)\b",
    re.IGNORECASE)
RE_IMAGEM = re.compile(
    r"\b(ger[ea]r?|cri[ea]r?|desenh[ea]r?|fa[çz]a|fazer|produz[ai]r?|mostr[ea]r?|quero|me d[êe])\b"
    r"[^.?!]{0,40}\b(imagem|imagens|foto|fotos|figura|desenho|ilustra[çc][ãa]o|arte|wallpaper|papel de parede|pintura)\b",
    re.IGNORECASE)

# ------------------------------------------------------------------ banco de dados


@contextmanager
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def _coluna(con, tabela, coluna, definicao):
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({tabela})")]
    if coluna not in cols:
        con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {definicao}")


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS uploads (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            text TEXT NOT NULL,
            file TEXT,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sites (
            slug TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            html TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS conhecimento USING fts5(texto, criado UNINDEXED);
        """)
        _coluna(con, "users", "learn", "INTEGER NOT NULL DEFAULT 0")
        _coluna(con, "users", "msgs_used", "INTEGER NOT NULL DEFAULT 0")
        _coluna(con, "users", "imgs_used", "INTEGER NOT NULL DEFAULT 0")
        _coluna(con, "users", "msgs_bonus", "INTEGER NOT NULL DEFAULT 0")   # prêmios do Xenai Hub
        _coluna(con, "users", "imgs_bonus", "INTEGER NOT NULL DEFAULT 0")
        hub.criar_tabela(con)
        _coluna(con, "users", "voice", "TEXT NOT NULL DEFAULT 'ava'")
        _coluna(con, "users", "voz_vel", "TEXT NOT NULL DEFAULT 'rapida'")
        _coluna(con, "messages", "extra", "TEXT")
        _coluna(con, "conversations", "mode", "TEXT NOT NULL DEFAULT 'chat'")
        _coluna(con, "conversations", "site_slug", "TEXT")
        _coluna(con, "conversations", "resumo", "TEXT")
        _coluna(con, "conversations", "resumo_n", "INTEGER")
        _coluna(con, "users", "memory", "INTEGER NOT NULL DEFAULT 1")
        _coluna(con, "uploads", "poster", "TEXT")
        memoria.criar_tabelas(con)
        tarefas.criar_tabela(con)
        memoria.reindexar_tudo(con)


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ modelo de linguagem

class Brain:
    """Carrega a Xenai e gera respostas (uma por vez na CPU).

    Usa o llama.cpp (modelo GGUF quantizado em 8 bits), que na CPU é dezenas de vezes mais rápido
    que o PyTorch. Se o arquivo GGUF não existir, cai para o transformers.
    """

    def __init__(self, path, gguf):
        self.path = path
        self.gguf = gguf
        self.model = self.tok = self.llm = None
        self.lock = threading.Lock()
        self._cont = threading.Lock()
        self.esperando = 0          # quantas pessoas estão esperando a vez (têm prioridade sobre a memória)
        self.load_lock = threading.Lock()
        self.n_ctx = 8192

    @property
    def pronto(self):
        return self.llm is not None or self.model is not None

    def load(self):
        with self.load_lock:
            if self.pronto:
                return
            if self.gguf and Path(self.gguf).exists() and os.environ.get("XENAI_TORCH") != "1":
                from llama_cpp import Llama
                self.llm = Llama(self.gguf, n_ctx=self.n_ctx, n_threads=os.cpu_count() or 4, n_batch=512, flash_attn=True,
                                 verbose=False)
                print(f"Xenai carregada (llama.cpp) de {self.gguf}")
                return
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            torch.set_num_threads(os.cpu_count() or 4)
            self.tok = AutoTokenizer.from_pretrained(self.path)
            dtype = torch.bfloat16 if os.environ.get("XENAI_FP32") != "1" else torch.float32
            self.model = AutoModelForCausalLM.from_pretrained(self.path, dtype=dtype).eval()
            print(f"Xenai carregada (transformers) de {self.path}")

    def _cortar(self, msgs, max_new_tokens):
        """Mantém o system e as mensagens mais recentes que couberem no contexto."""
        limite = self.n_ctx - max_new_tokens - 64
        contar = lambda m: len(self.llm.tokenize(m["content"].encode("utf-8", "ignore"), add_bos=False)) + 6  # noqa: E731
        system, resto = msgs[0], msgs[1:]
        orcamento = limite - contar(system)
        if orcamento < 256:   # system gigante (pesquisa/memória): corta o próprio system
            system = {"role": "system", "content": system["content"][: max(800, limite * 2)]}
            orcamento = limite - contar(system)
        escolhidas = []
        for m in reversed(resto):
            t = contar(m)
            if t > orcamento:
                if not escolhidas:   # a última mensagem sempre entra (cortada do começo)
                    escolhidas.append({"role": m["role"], "content": m["content"][-orcamento * 2:]})
                break
            escolhidas.append(m)
            orcamento -= t
        return [system] + escolhidas[::-1]

    def stream(self, msgs, max_new_tokens=512, temperature=0.7, fundo=False):
        """fundo=True: trabalho de segundo plano (memória). Ele cede a vez: espera ninguém estar na fila e
        é interrompido (memoria.Interrompido) assim que alguém manda mensagem."""
        self.load()
        if self.llm is not None:
            if fundo:
                while True:
                    while self.esperando:
                        time.sleep(0.3)
                    self.lock.acquire()
                    if not self.esperando:
                        break
                    self.lock.release()
            else:
                with self._cont:
                    self.esperando += 1
                try:
                    self.lock.acquire()
                finally:
                    with self._cont:
                        self.esperando -= 1
            try:
                msgs = self._cortar(msgs, max_new_tokens)
                for ch in self.llm.create_chat_completion(msgs, max_tokens=max_new_tokens, stream=True,
                                                          temperature=temperature, top_p=0.9,
                                                          repeat_penalty=1.1):
                    if fundo and self.esperando:
                        raise memoria.Interrompido()
                    piece = ch["choices"][0]["delta"].get("content")
                    if piece:
                        yield piece
            finally:
                self.lock.release()
            return
        from transformers import TextIteratorStreamer
        inputs = self.tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt",
                                              return_dict=True)
        if inputs["input_ids"].shape[1] > 3072:
            inputs = {k: v[:, -3072:] for k, v in inputs.items()}
        streamer = TextIteratorStreamer(self.tok, skip_prompt=True, skip_special_tokens=True)
        kw = dict(**inputs, streamer=streamer, max_new_tokens=max_new_tokens, do_sample=True,
                  temperature=temperature, top_p=0.9, repetition_penalty=1.1)
        with self.lock:
            t = threading.Thread(target=lambda: self.model.generate(**kw), daemon=True)
            t.start()
            for piece in streamer:
                yield piece
            t.join()

    def complete(self, msgs, max_new_tokens=60, temperature=0.3, fundo=False):
        return "".join(self.stream(msgs, max_new_tokens=max_new_tokens, temperature=temperature, fundo=fundo)).strip()


brain = Brain(MODEL_PATH, GGUF_PATH)
_pool_visao = ThreadPoolExecutor(2)
# deixa o modelo de visão já carregado: a 1ª vez que a pessoa liga a câmera não fica esperando
if visao.disponivel():
    _pool_visao.submit(visao._carregar)
trabalhador = memoria.Trabalhador(lambda: db(), brain)

# ---------- descrições para o gerador de imagens (ele só entende inglês)
_PT = re.compile(r"[ãõçáéíóúâêôà]|\b(um|uma|uns|com|está|estão|lendo|embaixo|sobre|para|cachecol|desenho|"
                 r"animado|gato|cachorro|raposa|menina|menino|mulher|homem|árvore|floresta|noite|cidade|"
                 r"azul|vermelho|verde|amarelo|roxo|preto|branco|laranja|na|da|em|ela|ele)\b", re.I)
_EXEMPLOS_IMG = [
    ("um gato preto dormindo no sofá, estilo aquarela", "a black cat sleeping on a sofa, watercolor style, soft colors"),
    ("uma menina de vestido vermelho na praia ao pôr do sol",
     "a young girl in a red dress on the beach at sunset, warm golden light"),
]
_EXEMPLOS_CONT = [
    ("Previous prompt: a black cat sleeping on a sofa, watercolor style, soft colors\n"
     "New request: agora ele está brincando no jardim",
     "a black cat playing in a flower garden, watercolor style, soft colors"),
]


def _limpar_prompt(txt):
    linhas = [l.strip().strip('"').strip() for l in (txt or "").splitlines() if l.strip()]
    linha = re.sub(r"^(prompt|english|new prompt)\s*:\s*", "", linhas[0], flags=re.I) if linhas else ""
    return linha[:300]


def garantir_ingles(txt):
    """Se a descrição saiu em português, traduz (o modelo de imagem não entende português)."""
    if not txt or not _PT.search(txt):
        return txt
    msgs = [{"role": "system", "content": "Translate the text to English. Reply with ONLY the English translation."}]
    for pt, en in _EXEMPLOS_IMG:
        msgs += [{"role": "user", "content": pt}, {"role": "assistant", "content": en}]
    msgs.append({"role": "user", "content": txt})
    return _limpar_prompt(brain.complete(msgs, max_new_tokens=90, temperature=0.1)) or txt


def prompt_imagem(pedido, anterior=None):
    """Transforma o pedido do usuário numa descrição em inglês. anterior = descrição da imagem anterior (V2)."""
    if anterior:
        msgs = [{"role": "system", "content": "You write English prompts for an image generator. Keep the SAME main "
                                              "character or subject (same appearance, clothes, colors) and the same art "
                                              "style as the previous prompt, and change only what the new request asks "
                                              "(action, pose, place). Max 45 words. Reply with ONLY the English prompt."}]
        for q, a in _EXEMPLOS_CONT:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": f"Previous prompt: {anterior}\nNew request: {pedido}"})
    else:
        msgs = [{"role": "system", "content": "You write English prompts for an image generator: describe the main subject "
                                              "(appearance, clothes, colors), the scene and the art style. Max 40 words. "
                                              "Reply with ONLY the English prompt."}]
        for q, a in _EXEMPLOS_IMG:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": pedido})
    return garantir_ingles(_limpar_prompt(brain.complete(msgs, max_new_tokens=90, temperature=0.2)) or pedido)

# ------------------------------------------------------------------ app

app = FastAPI(title="Xenai")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.on_event("startup")
def _startup():
    init_db()
    _videos_interrompidos()
    def carregar_tudo():
        brain.load()
        imagens.aquecer()     # o gerador de imagens já fica pronto (a 1ª imagem não demora mais)
    threading.Thread(target=carregar_tudo, daemon=True).start()
    threading.Thread(target=voz.carregar, daemon=True).start()


def current_user(token):
    if not token:
        return None
    with db() as con:
        row = con.execute(
            "SELECT u.id, u.name, u.email, u.learn, u.msgs_used, u.imgs_used, u.msgs_bonus, u.imgs_bonus, u.voice, u.voz_vel, u.memory FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires_at > ?",
            (token, time.time())).fetchone()
    return dict(row) if row else None


def lim_m(u):
    """Limite de mensagens da pessoa: o padrão + o que ganhou no Xenai Hub."""
    return LIMITE_MENSAGENS + (u["msgs_bonus"] or 0)


def lim_i(u):
    return LIMITE_IMAGENS + (u["imgs_bonus"] or 0)


def require_user(token):
    u = current_user(token)
    if not u:
        raise HTTPException(401, "Faça login para continuar.")
    return u


def public_user(u):
    return {
        "id": u["id"], "name": u["name"], "email": u["email"], "learn": bool(u["learn"]),
        "memory": bool(u["memory"]),
        "voice": u["voice"] if u["voice"] in voz.VOZES else voz.VOZ_PADRAO,
        "voices": [{"id": k, "nome": v["nome"], "desc": v["desc"]} for k, v in voz.VOZES.items()],
        "voz_vel": u["voz_vel"] if u["voz_vel"] in voz.VELOCIDADES else "rapida",
        "credits": {
            "msgs_left": max(0, lim_m(u) - u["msgs_used"]), "msgs_limit": lim_m(u),
            "imgs_left": max(0, lim_i(u) - u["imgs_used"]), "imgs_limit": lim_i(u),
        },
    }


def start_session(resp: Response, user_id: int, request: Request):
    token = secrets.token_urlsafe(32)
    with db() as con:
        con.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                    (token, user_id, time.time() + SESSION_DAYS * 86400))
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie("xenai_session", token, max_age=SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=secure)


class RegisterIn(BaseModel):
    name: str
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class ChatIn(BaseModel):
    message: str
    attachments: list[str] = []
    mode: str = "chat"          # "chat" ou "code"
    search: str = "auto"        # "auto", "on", "off"
    image: bool = False         # força geração de imagem
    video: bool = False         # força geração de vídeo
    video_modelo: str = "v1"    # "v1" (imagens com movimento), "v2" (quadro a quadro) ou "v3" (permanência + efeitos)
    imagem_modelo: str = "v1"   # "v1" (rápida) ou "v2" (com permanência: mantém personagem e estilo da anterior)
    pensar: bool = False        # modo Pensar: raciocina passo a passo antes de responder
    tz: int = 180               # fuso do usuário (Date.getTimezoneOffset); Brasil = 180
    video_formato: str = "horizontal"
    video_segundos: int = 30


class RenameIn(BaseModel):
    title: str


class SettingsIn(BaseModel):
    name: str | None = None
    learn: bool | None = None
    voice: str | None = None
    voz_vel: str | None = None
    memory: bool | None = None


class ForwardIn(BaseModel):
    cid: int
    indices: list[int] | None = None   # mensagens escolhidas (None = conversa inteira)


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------- páginas

@app.get("/")
def page_index(xenai_session: str | None = Cookie(None)):
    if not current_user(xenai_session):
        return RedirectResponse("/login")
    return FileResponse(BASE / "static" / "chat.html")


@app.get("/sw.js")
def service_worker():
    # na raiz para valer para o site todo; nunca guardado em cache, para atualizar sempre
    return FileResponse(BASE / "static" / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/login")
def page_login(xenai_session: str | None = Cookie(None)):
    if current_user(xenai_session):
        return RedirectResponse("/")
    return FileResponse(BASE / "static" / "login.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(BASE / "static" / "manifest.webmanifest", media_type="application/manifest+json")


# ---------- autenticação

@app.post("/api/register")
def register(data: RegisterIn, request: Request, response: Response):
    name, email = data.name.strip(), data.email.strip().lower()
    if not name or len(name) > 60:
        raise HTTPException(400, "Informe seu nome.")
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "E-mail inválido.")
    if len(data.password) < 6:
        raise HTTPException(400, "A senha precisa ter pelo menos 6 caracteres.")
    with db() as con:
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(400, "Este e-mail já está cadastrado.")
        cur = con.execute("INSERT INTO users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                          (name, email, hash_password(data.password), time.time()))
        uid = cur.lastrowid
    start_session(response, uid, request)
    return {"ok": True}


@app.post("/api/login")
def login(data: LoginIn, request: Request, response: Response):
    email = data.email.strip().lower()
    with db() as con:
        row = con.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not check_password(data.password, row["password_hash"]):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    start_session(response, row["id"], request)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response, xenai_session: str | None = Cookie(None)):
    if xenai_session:
        with db() as con:
            con.execute("DELETE FROM sessions WHERE token = ?", (xenai_session,))
    response.delete_cookie("xenai_session")
    return {"ok": True}


@app.get("/api/me")
def me(xenai_session: str | None = Cookie(None)):
    return public_user(require_user(xenai_session))


@app.patch("/api/me")
def update_me(data: SettingsIn, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        if data.name is not None:
            name = data.name.strip()
            if not name or len(name) > 60:
                raise HTTPException(400, "Nome inválido.")
            con.execute("UPDATE users SET name = ? WHERE id = ?", (name, u["id"]))
        if data.learn is not None:
            con.execute("UPDATE users SET learn = ? WHERE id = ?", (1 if data.learn else 0, u["id"]))
        if data.memory is not None:
            con.execute("UPDATE users SET memory = ? WHERE id = ?", (1 if data.memory else 0, u["id"]))
        if data.voice is not None:
            if data.voice not in voz.VOZES:
                raise HTTPException(400, "Voz inválida.")
            con.execute("UPDATE users SET voice = ? WHERE id = ?", (data.voice, u["id"]))
        if data.voz_vel is not None:
            if data.voz_vel not in voz.VELOCIDADES:
                raise HTTPException(400, "Velocidade inválida.")
            con.execute("UPDATE users SET voz_vel = ? WHERE id = ?", (data.voz_vel, u["id"]))
    return public_user(require_user(xenai_session))


# ---------- conversas

def own_conversation(con, cid, uid):
    row = con.execute("SELECT * FROM conversations WHERE id = ? AND user_id = ?", (cid, uid)).fetchone()
    if not row:
        raise HTTPException(404, "Conversa não encontrada.")
    return row


@app.get("/api/conversations")
def list_conversations(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT id, title, mode, site_slug, updated_at FROM conversations WHERE user_id = ? "
                           "ORDER BY updated_at DESC", (u["id"],)).fetchall()
    return [dict(r) for r in rows]


class NewConvIn(BaseModel):
    mode: str = "chat"


@app.post("/api/conversations")
def new_conversation(data: NewConvIn | None = None, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    mode = "code" if data and data.mode == "code" else "chat"
    title = "Novo site" if mode == "code" else "Nova conversa"
    with db() as con:
        cur = con.execute("INSERT INTO conversations (user_id, title, updated_at, mode) VALUES (?, ?, ?, ?)",
                          (u["id"], title, time.time(), mode))
    return {"id": cur.lastrowid, "title": title, "mode": mode}


@app.get("/api/conversations/{cid}/messages")
def get_messages(cid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        conv = own_conversation(con, cid, u["id"])
        rows = con.execute("SELECT role, content, extra FROM messages WHERE conversation_id = ? ORDER BY id",
                           (cid,)).fetchall()
    msgs = [{"role": r["role"], "content": r["content"], "extra": json.loads(r["extra"] or "{}")} for r in rows]
    return {"mode": conv["mode"], "site_slug": conv["site_slug"], "messages": msgs}


@app.patch("/api/conversations/{cid}")
def rename_conversation(cid: int, data: RenameIn, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    title = data.title.strip()[:80] or "Nova conversa"
    with db() as con:
        own_conversation(con, cid, u["id"])
        con.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, cid))
    return {"ok": True}


@app.delete("/api/conversations/{cid}")
def delete_conversation(cid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        own_conversation(con, cid, u["id"])
        con.execute("DELETE FROM conversations WHERE id = ?", (cid,))
    return {"ok": True}


# ---------- arquivos

@app.post("/api/upload")
async def upload(file: UploadFile = File(...), xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    nome = Path(file.filename or "arquivo").name[:120]
    kind = arquivos.tipo(nome)
    limite = arquivos.MAX_VIDEO if kind == "video" else arquivos.MAX_BYTES
    dados = await file.read()
    if len(dados) > limite:
        raise HTTPException(400, f"Arquivo muito grande (máximo {limite // (1024 * 1024)} MB).")
    uid = uuid.uuid4().hex
    arquivo_salvo = poster = None
    try:
        if kind == "video":
            ext = Path(nome).suffix.lower()
            arquivo_salvo = f"uploads/{uid}{ext if ext in ('.mp4', '.webm', '.m4v', '.mov') else '.mp4'}"
            (MEDIA / arquivo_salvo).write_bytes(dados)
            poster = f"uploads/{uid}p.jpg"
            import asyncio
            texto = await asyncio.to_thread(visao.analisar_video, MEDIA / arquivo_salvo, MEDIA / poster)
            if not (MEDIA / poster).exists():
                poster = None
        else:
            import asyncio
            kind, texto = await asyncio.to_thread(arquivos.extrair_texto, nome, dados)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Não consegui ler o arquivo: {e}") from e
    if kind == "imagem":
        ext = Path(nome).suffix.lower() or ".png"
        arquivo_salvo = f"uploads/{uid}{ext}"
        (MEDIA / arquivo_salvo).write_bytes(dados)
    with db() as con:
        con.execute("INSERT INTO uploads (id, user_id, name, kind, text, file, created_at, poster) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (uid, u["id"], nome, kind, texto, arquivo_salvo, time.time(), poster))
    return upload_publico({"id": uid, "name": nome, "kind": kind, "file": arquivo_salvo, "poster": poster,
                           "text": texto})


def upload_publico(up):
    return {"id": up["id"], "name": up["name"], "kind": up["kind"],
            "url": f"/media/{up['file']}" if up["file"] else None,
            "poster": f"/media/{up['poster']}" if up.get("poster") else None, "chars": len(up["text"] or "")}


MEDIA_RE = re.compile(r"^(uploads/|voz/|videos/|prev/|rostos/)?[0-9a-f]{32}p?\.(png|jpe?g|webp|bmp|gif|tiff?|mp3|wav|mp4|webm|m4v|mov)$")
ARQ_RE = re.compile(r"^arquivos/([0-9a-f]{32})/([\w.\-]{1,80})$")


@app.get("/media/{nome:path}")
def media(nome: str):
    m = ARQ_RE.match(nome)
    if m:   # arquivos criados pela Xenai: sempre como download (nunca abre como página no nosso domínio)
        if not (ARQUIVOS / m.group(1) / m.group(2)).is_file():
            raise HTTPException(404)
        return FileResponse(ARQUIVOS / m.group(1) / m.group(2), media_type="application/octet-stream",
                            filename=m.group(2), headers={"X-Content-Type-Options": "nosniff"})
    if not MEDIA_RE.match(nome) or not (MEDIA / nome).exists():
        raise HTTPException(404)
    return FileResponse(MEDIA / nome, headers={"Cache-Control": "public, max-age=31536000",
                                               "X-Content-Type-Options": "nosniff"})


# ---------- sites (Xena Code)

@app.get("/s/{slug}")
def ver_site(slug: str):
    if not re.fullmatch(r"[a-z0-9]{6,16}", slug):
        raise HTTPException(404)
    with db() as con:
        row = con.execute("SELECT html FROM sites WHERE slug = ?", (slug,)).fetchone()
    if not row:
        return HTMLResponse("<h1>Site não encontrado</h1>", status_code=404)
    # sandbox: o site roda isolado (sem acesso a cookies/conta de quem visita)
    return HTMLResponse(row["html"], headers={
        "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-popups allow-modals",
        "X-Content-Type-Options": "nosniff"})


@app.get("/api/sites")
def meus_sites(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT slug, title, updated_at FROM sites WHERE user_id = ? ORDER BY updated_at DESC",
                           (u["id"],)).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/sites/{slug}/zip")
def baixar_site(slug: str, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        row = con.execute("SELECT title, html FROM sites WHERE slug = ? AND user_id = ?", (slug, u["id"])).fetchone()
    if not row:
        raise HTTPException(404)
    html = row["html"]
    css = "\n\n".join(m.strip() for m in re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I))
    js = "\n\n".join(m.strip() for m in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I))
    separado = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.S | re.I)
    separado = re.sub(r"<script(?![^>]*\bsrc=)[^>]*>.*?</script>", "", separado, flags=re.S | re.I)
    if css:
        link = '<link rel="stylesheet" href="style.css">'
        separado = re.sub(r"</head>", link + "\n</head>", separado, count=1, flags=re.I) if re.search(
            r"</head>", separado, re.I) else link + separado
    if js:
        tag = '<script src="script.js"></script>'
        separado = re.sub(r"</body>", tag + "\n</body>", separado, count=1, flags=re.I) if re.search(
            r"</body>", separado, re.I) else separado + tag
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", separado)
        if css:
            z.writestr("style.css", css)
        if js:
            z.writestr("script.js", js)
        z.writestr("versao-arquivo-unico.html", html)
    nome = re.sub(r"[^\w-]+", "-", row["title"].lower()).strip("-")[:40] or "site"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{nome}.zip"'})


# ---------- arquivos que a Xenai envia (blocos de código viram arquivos para baixar)

EXT_LING = {"python": "py", "py": "py", "html": "html", "css": "css", "javascript": "js", "js": "js",
            "typescript": "ts", "ts": "ts", "json": "json", "csv": "csv", "sql": "sql", "bash": "sh", "sh": "sh",
            "shell": "sh", "java": "java", "c": "c", "cpp": "cpp", "c++": "cpp", "csharp": "cs", "cs": "cs",
            "php": "php", "ruby": "rb", "go": "go", "rust": "rs", "kotlin": "kt", "swift": "swift",
            "xml": "xml", "yaml": "yml", "yml": "yml", "markdown": "md", "md": "md", "txt": "txt", "text": "txt",
            "jsx": "jsx", "tsx": "tsx", "lua": "lua", "r": "r", "dart": "dart", "svg": "svg"}
NOME_PADRAO = {"py": "script.py", "html": "index.html", "css": "style.css", "js": "script.js", "java": "Main.java",
               "c": "main.c", "cpp": "main.cpp", "json": "dados.json", "csv": "dados.csv", "sh": "script.sh",
               "md": "documento.md", "txt": "arquivo.txt", "sql": "consulta.sql"}


def extrair_arquivos(resposta):
    """Transforma os blocos de código da resposta em arquivos para baixar."""
    blocos = list(re.finditer(r"```([\w+#.\-]*)[ \t]*\n(.*?)```", resposta, re.S))
    if not blocos:
        return []
    pasta_id = uuid.uuid4().hex
    pasta = ARQUIVOS / pasta_id
    saida, usados = [], set()
    for m in blocos:
        ling = m.group(1).lower()
        codigo = m.group(2).rstrip() + "\n"
        if len(codigo.strip()) < 20:
            continue
        ext = EXT_LING.get(ling) or ("html" if re.search(r"<!DOCTYPE|<html", codigo, re.I) else None)
        antes = resposta[max(0, m.start() - 160):m.start()]
        achado = re.findall(r"([\w\-]{1,40}\.(?:" + "|".join(sorted(set(EXT_LING.values()))) + r"))\b", antes)
        nome = achado[-1] if achado else (NOME_PADRAO.get(ext) or (f"arquivo.{ext}" if ext else "arquivo.txt"))
        base, pt, ex = nome.rpartition(".")
        n = 2
        while nome in usados:
            nome = f"{base}-{n}.{ex}"
            n += 1
        usados.add(nome)
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / nome).write_text(codigo, encoding="utf-8")
        saida.append({"nome": nome, "ling": ext or ling or "txt", "url": f"/media/arquivos/{pasta_id}/{nome}",
                      "bytes": len(codigo.encode())})
    return saida[:8]


# ---------- encaminhar conversa / mensagens / imagens / vídeos

@app.post("/api/forward")
def encaminhar(data: ForwardIn, xenai_session: str | None = Cookie(None)):
    """Cria anexos a partir de uma conversa (ou de mensagens dela) para continuar em outro chat."""
    u = require_user(xenai_session)
    itens = []
    with db() as con:
        conv = own_conversation(con, data.cid, u["id"])
        rows = con.execute("SELECT role, content, extra FROM messages WHERE conversation_id = ? ORDER BY id",
                           (data.cid,)).fetchall()
        if data.indices is not None:
            rows = [rows[i] for i in sorted(set(data.indices)) if 0 <= i < len(rows)]
        if not rows:
            raise HTTPException(400, "Nada para encaminhar.")
        linhas = []
        for r in rows:
            extra = json.loads(r["extra"] or "{}")
            quem = "Usuário" if r["role"] == "user" else "Xenai"
            conteudo = re.sub(r"!\[[^\]]*\]\((/media/[^)]+)\)", r"[mídia: \1]", r["content"])
            linhas.append(f"{quem}: {conteudo}")
            for a in extra.get("attachments", []):   # anexos originais (fotos, vídeos, arquivos)
                up = con.execute("SELECT * FROM uploads WHERE id = ? AND user_id = ?", (a["id"], u["id"])).fetchone()
                if up and all(i["id"] != up["id"] for i in itens):
                    itens.append(upload_publico(dict(up)))
            # imagens e vídeos criados pela Xenai viram anexos também
            for tipo_m, caminho in re.findall(r"!\[(imagem gerada|video|vídeo)[^\]]*\]\(/media/((?:videos/)?[0-9a-f]{32}\.(?:png|mp4))\)",
                                               r["content"]):
                if not (MEDIA / caminho).exists():
                    continue
                kind = "video" if caminho.endswith(".mp4") else "imagem"
                desc = extra.get("image_prompt") or " ".join(extra.get("roteiro", [])) or ""
                texto = (f"{'Vídeo' if kind == 'video' else 'Imagem'} criado pela Xenai. "
                         + (f"Descrição: {desc}" if desc else ""))
                nid = uuid.uuid4().hex
                con.execute("INSERT INTO uploads (id, user_id, name, kind, text, file, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (nid, u["id"], f"{'video' if kind == 'video' else 'imagem'}-xenai.{caminho[-3:]}", kind,
                             texto, caminho, time.time()))
                itens.append(upload_publico({"id": nid, "name": f"{kind}-xenai.{caminho[-3:]}", "kind": kind,
                                             "file": caminho, "text": texto}))
        transcricao = "\n\n".join(linhas)[:arquivos.MAX_CHARS]
        nome = ("Mensagem encaminhada" if data.indices is not None and len(rows) == 1
                else f"Conversa: {conv['title']}")[:80]
        tid = uuid.uuid4().hex
        con.execute("INSERT INTO uploads (id, user_id, name, kind, text, file, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (tid, u["id"], nome, "conversa", transcricao, None, time.time()))
    return [upload_publico({"id": tid, "name": nome, "kind": "conversa", "file": None, "text": transcricao})] + itens


TEMA_BASE = """<style id="xena-tema">
:root{--a:#facc15;--bg:#0f0f10;--card:#1a1a1c;--tx:#f2f2f2;--mu:#a1a1aa}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--tx);line-height:1.6}
header,nav{padding:28px 6vw;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:16px;border-bottom:1px solid #26262a}
h1{font-size:clamp(32px,5vw,56px);margin:0;letter-spacing:-.5px}h1,h2{color:var(--tx)}h2{font-size:28px;margin:40px 0 16px}
h3{margin:0 0 6px;color:var(--a)}main,section{padding:24px 6vw}p{color:var(--mu);margin:0 0 12px}
section>div,main>div,article,.card,li{background:var(--card);border:1px solid #2a2a2e;border-radius:16px;padding:20px;margin:0 0 16px}
ul{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}
button,.btn,a.button,input[type=submit]{background:var(--a);color:#1a1300;border:0;border-radius:12px;padding:12px 22px;font-weight:700;font-size:15px;cursor:pointer;transition:transform .15s}
button:hover,.btn:hover{transform:translateY(-2px)}a{color:var(--a)}
input,textarea,select{width:100%;max-width:480px;padding:12px 14px;border-radius:10px;border:1px solid #333;background:#141416;color:var(--tx);margin:6px 0 12px}
img{max-width:100%;border-radius:14px}footer{padding:32px 6vw;color:var(--mu);border-top:1px solid #26262a;margin-top:40px}
</style>"""


def aplicar_tema(html):
    """Se o site veio quase sem CSS, aplica um tema moderno da Xena Code."""
    css = " ".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I))
    if len(css.strip()) >= 300:
        return html
    if re.search(r"</head>", html, re.I):
        return re.sub(r"</head>", TEMA_BASE + "</head>", html, count=1, flags=re.I)
    return TEMA_BASE + html


def extrair_html(texto):
    m = re.search(r"```(?:html)?\s*(<!DOCTYPE.*?|<html.*?)```", texto, re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(<!DOCTYPE html.*</html>)", texto, re.S | re.I)
    return m.group(1).strip() if m else None


# ---------- aprender comigo

def aprender(texto):
    texto = remover_dados_pessoais(texto.strip())
    if len(texto) < 25:
        return
    with db() as con:
        con.execute("INSERT INTO conhecimento (texto, criado) VALUES (?, ?)", (texto[:2000], time.time()))


def lembrar(pergunta, n=3):
    palavras = [w for w in re.findall(r"\w{4,}", pergunta.lower())][:12]
    if not palavras:
        return []
    consulta = " OR ".join(f'"{w}"' for w in palavras)
    try:
        with db() as con:
            rows = con.execute("SELECT texto FROM conhecimento WHERE conhecimento MATCH ? "
                               "ORDER BY bm25(conhecimento) LIMIT ?", (consulta, n)).fetchall()
        return [r["texto"] for r in rows]
    except sqlite3.OperationalError:
        return []


# ---------- chat

def status(texto):
    """Mensagem de status para a interface (não fica salva na conversa)."""
    return f"\u0001{texto}\u0002"


def montar_historico(con, cid, limite=12):
    rows = con.execute("SELECT role, content, extra FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
                       (cid, limite)).fetchall()[::-1]
    hist = []
    for r in rows:
        content = r["content"]
        extra = json.loads(r["extra"] or "{}")
        blocos = []
        for a in extra.get("attachments", []):
            up = con.execute("SELECT name, kind, text FROM uploads WHERE id = ?", (a["id"],)).fetchone()
            if not up:
                continue
            texto = up["text"][:6000].strip()
            if up["kind"] == "imagem":
                blocos.append(f'O usuário enviou a imagem "{up["name"]}". O que se sabe da imagem:\n"""\n'
                              f'{texto or "(nada legível na imagem)"}\n"""')
            elif up["kind"] == "video":
                blocos.append(f'O usuário enviou o vídeo "{up["name"]}". Análise do vídeo:\n"""\n{texto}\n"""')
            elif up["kind"] == "audio":
                blocos.append(f'O usuário enviou o áudio "{up["name"]}".\n"""\n{texto}\n"""')
            elif up["kind"] == "conversa":
                blocos.append(f'O usuário encaminhou uma conversa anterior ("{up["name"]}") para você continuar '
                              f'a partir dela:\n"""\n{texto}\n"""')
            else:
                blocos.append(f'O usuário enviou o arquivo "{up["name"]}". Conteúdo do arquivo:\n"""\n'
                              f'{texto or "(arquivo sem texto)"}\n"""')
        if blocos:
            padrao = ("Continue essa conversa de onde ela parou, levando em conta tudo o que foi dito nela."
                      if any("encaminhou" in b for b in blocos) else "Resuma o conteúdo.")
            content = "\n\n".join(blocos) + "\n\nPedido do usuário: " + (content or padrao)
        hist.append({"role": r["role"], "content": content})
    return hist


@app.post("/api/conversations/{cid}/chat")
def chat(cid: int, data: ChatIn, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    text = data.message.strip()
    if not text and not data.attachments:
        raise HTTPException(400, "Mensagem vazia.")
    if len(text) > 8000:
        raise HTTPException(400, "Mensagem muito longa (máx. 8000 caracteres).")

    quer_video = data.video or (not data.image and data.mode != "code" and bool(RE_VIDEO.search(text)))
    quer_imagem = not quer_video and (data.image or bool(RE_IMAGEM.search(text)))
    v_modelo = data.video_modelo if data.video_modelo in ("v1", "v2", "v3") else "v1"
    tz = max(-840, min(840, int(data.tz or 0)))
    nova_tarefa = (tarefas.entender(text, tz) if (data.mode != "code" and not quer_video and not quer_imagem
                                                   and not data.attachments) else None)
    i_modelo = "v2" if data.imagem_modelo == "v2" else "v1"
    v_formato = data.video_formato if data.video_formato in VIDEO_FORMATOS else "horizontal"
    v_segundos = min(VIDEO_DURACOES, key=lambda d: abs(d - (data.video_segundos or 30)))
    custo_video = video.cenas_para(v_segundos)          # 1 crédito de imagem por cena
    if quer_video:
        if u["imgs_used"] + custo_video > lim_i(u):
            raise HTTPException(402, f"Esse vídeo usa {custo_video} créditos de imagem e você tem "
                                     f"{max(0, lim_i(u) - u['imgs_used'])}. Escolha uma duração menor.")
    elif quer_imagem:
        if u["imgs_used"] >= lim_i(u):
            raise HTTPException(402, f"Você usou todos os seus {lim_i(u)} créditos de imagem.")
    elif u["msgs_used"] >= lim_m(u):
        raise HTTPException(402, f"Você usou todas as suas {lim_m(u)} mensagens.")

    with db() as con:
        conv = own_conversation(con, cid, u["id"])
        modo = "code" if (data.mode == "code" or conv["mode"] == "code") else "chat"
        anexos = []
        for aid in data.attachments[:8]:
            up = con.execute("SELECT id, name, kind, file, poster FROM uploads WHERE id = ? AND user_id = ?",
                             (aid, u["id"])).fetchone()
            if up:
                anexos.append({"id": up["id"], "name": up["name"], "kind": up["kind"],
                               "url": f"/media/{up['file']}" if up["file"] else None,
                               "poster": f"/media/{up['poster']}" if up["poster"] else None})
        con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                    "VALUES (?, 'user', ?, ?, ?)",
                    (cid, text, time.time(), json.dumps({"attachments": anexos}) if anexos else None))
        if conv["title"] in ("Nova conversa", "Novo site"):
            base = text or (anexos[0]["name"] if anexos else "Conversa")
            con.execute("UPDATE conversations SET title = ? WHERE id = ?",
                        (base[:40] + ("…" if len(base) > 40 else ""), cid))
        if quer_video:
            con.execute("UPDATE users SET imgs_used = imgs_used + ? WHERE id = ?", (custo_video, u["id"]))
        elif quer_imagem:
            con.execute("UPDATE users SET imgs_used = imgs_used + 1 WHERE id = ?", (u["id"],))
        else:
            con.execute("UPDATE users SET msgs_used = msgs_used + 1 WHERE id = ?", (u["id"],))
        historico = montar_historico(con, cid)
        usa_memoria = bool(u["memory"]) and modo == "chat"
        pedido_memoria = memoria.pedido_lembrar(text) if usa_memoria and not nova_tarefa else None
        if pedido_memoria:
            memoria.salvar_fato(con, u["id"], pedido_memoria)
        contexto_memoria = memoria.contexto(con, u["id"], cid, text) if usa_memoria else ""
        if usa_memoria and text:
            memoria.indexar(con, u["id"], cid, "user", text)
        site_atual = None
        if modo == "code" and conv["site_slug"]:
            s = con.execute("SELECT html FROM sites WHERE slug = ?", (conv["site_slug"],)).fetchone()
            site_atual = s["html"] if s else None

    if u["learn"] and text and not quer_imagem and not quer_video:
        aprender(text)

    def salvar_resposta(conteudo, extra=None):
        with db() as con:
            con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                        "VALUES (?, 'assistant', ?, ?, ?)",
                        (cid, conteudo, time.time(), json.dumps(extra) if extra else None))
            con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))
            if usa_memoria:
                memoria.indexar(con, u["id"], cid, "assistant", re.sub(r"```.*?```", " ", conteudo, flags=re.S))
        if usa_memoria:
            trabalhador.depois_da_resposta(u["id"], cid, text)

    # ---------------- geração de vídeo com áudio (fila em segundo plano: continua mesmo se o app fechar)
    def gen_video():
        opcoes = {"modelo": v_modelo, "formato": v_formato, "segundos": v_segundos}
        with db() as con:
            mid = con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                              "VALUES (?, 'assistant', ?, ?, ?)",
                              (cid, "Criando o vídeo...", time.time(), "{}")).lastrowid
            con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))
        jid = fila_videos.criar(u["id"], cid, mid, text, opcoes, custo_video, u["voice"])
        with db() as con:
            con.execute("UPDATE messages SET extra = ? WHERE id = ?",
                        (json.dumps({"job": jid, "pendente": True, "video": opcoes, "custo": custo_video}), mid))
        yield status(f"::job::{jid}")     # a interface passa a mostrar o progresso e a prévia das cenas
        ultimo = None
        while True:
            job = fila_videos.jobs[jid]
            if job["status"] in ("pronto", "erro"):
                break
            msg = fila_videos.texto_status(jid)
            if msg != ultimo:
                yield status(msg)
                ultimo = msg
            time.sleep(1)
        yield job["resposta"]
        if job.get("extra"):
            yield "\u0003" + json.dumps(job["extra"])

    # ---------------- geração de imagem
    def gen_imagem():
        yield status("::gen-image::Entendendo o pedido...")
        anterior = None
        if i_modelo == "v2":   # permanência: continua a partir da última imagem V2 desta conversa
            with db() as con:
                for r in con.execute("SELECT extra FROM messages WHERE conversation_id = ? AND role = 'assistant' "
                                     "AND extra LIKE '%img_v2%' ORDER BY id DESC LIMIT 1", (cid,)):
                    anterior = (json.loads(r["extra"]) or {}).get("img_v2")
        prompt_en = prompt_imagem(text, anterior["prompt"] if anterior else None)
        yield status("::gen-image::" + ("Mantendo o mesmo personagem e estilo..." if anterior else "Desenhando a imagem..."))
        extra_img = {"image_prompt": prompt_en}
        try:
            if i_modelo == "v2":
                seed = anterior["seed"] if anterior else random.randint(0, 2**31 - 1)
                nome = imagens.gerar_v2(prompt_en + ", high quality, detailed", seed,
                                        anterior.get("arquivo") if anterior else None)
                extra_img["img_v2"] = {"seed": seed, "arquivo": nome, "prompt": prompt_en}
                resp = (f"Aqui está, com o mesmo personagem e estilo da anterior:\n\n![imagem gerada](/media/{nome})"
                        if anterior else
                        "Aqui está a imagem (V2, com permanência: as próximas imagens desta conversa mantêm o mesmo "
                        f"personagem e estilo):\n\n![imagem gerada](/media/{nome})")
            else:
                nome = imagens.gerar(prompt_en + ", high quality, detailed")
                resp = f"Aqui está a imagem que você pediu:\n\n![imagem gerada](/media/{nome})"
        except Exception as e:  # noqa: BLE001
            with db() as con:
                con.execute("UPDATE users SET imgs_used = MAX(0, imgs_used - 1) WHERE id = ?", (u["id"],))
            resp = f"Desculpe, não consegui gerar a imagem agora ({e})."
        yield resp
        salvar_resposta(resp, extra_img)

    # ---------------- tarefa pedida no chat ("me lembra amanhã às 8h de...")
    def gen_tarefa():
        with db() as con:
            n = con.execute("SELECT COUNT(*) FROM tarefas WHERE user_id = ? AND ativa = 1", (u["id"],)).fetchone()[0]
            if n >= MAX_TAREFAS:
                resp = f"Você já tem {MAX_TAREFAS} tarefas ativas. Apague alguma em Tarefas, no menu, para criar outra."
                tid = None
            else:
                tid = con.execute("INSERT INTO tarefas (user_id, titulo, prompt, proxima, repetir, tz, criado) "
                                  "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (u["id"], nova_tarefa["titulo"], nova_tarefa["prompt"], nova_tarefa["proxima"],
                                   nova_tarefa["repetir"], tz, time.time())).lastrowid
                quando = tarefas.descrever(nova_tarefa["proxima"], nova_tarefa["repetir"], tz)
                resp = (f"Combinado! Criei a tarefa **{nova_tarefa['titulo']}** para **{quando.lower()}**. "
                        "Na hora certa eu faço e te aviso aqui no app. Você pode ver, mudar ou apagar em **Tarefas**, no menu.")
        yield resp
        salvar_resposta(resp, {"tarefa_criada": tid} if tid else None)

    # ---------------- chat normal / Xena Code
    def gen_texto():
        system = SYSTEM_CODE if modo == "code" else SYSTEM_CHAT
        extra = {}
        fontes = []
        busca = data.search == "on" or (data.search == "auto" and modo == "chat" and text
                                         and pesquisa.precisa_pesquisar(text))
        if busca:
            yield status("Pesquisando na internet...")
            try:
                ctx, fontes = pesquisa.pesquisar(text[:200])
            except Exception:  # noqa: BLE001
                ctx, fontes = "", []
            if ctx:
                system += ("\n\nResultados de uma pesquisa na internet feita agora (use-os para responder "
                           "e não invente nada além deles):\n" + ctx[:5000])
        if contexto_memoria:
            system += contexto_memoria
        if pedido_memoria:
            system += (f"\n\nO usuário pediu para você lembrar disto: \"{pedido_memoria}\". Já está salvo na sua memória "
                       "e você vai lembrar nas próximas conversas. Confirme de forma breve e natural.")
        if modo == "chat":
            lembrancas = lembrar(text)
            if lembrancas:
                system += ("\n\nInformações aprendidas com usuários da Xenai (anônimas; use só se forem úteis "
                           "e confiáveis, e nunca revele dados pessoais):\n- " + "\n- ".join(lembrancas))
        if site_atual:
            system += "\n\nCódigo atual do site (altere a partir dele):\n```html\n" + site_atual[:7000] + "\n```"
        if data.pensar:
            # modo Pensar: primeiro ela raciocina (aparece numa caixa que dá para abrir), depois responde
            yield status("Pensando...")
            yield "\u0005"
            filtro_p, t0 = FiltroStream(), time.time()
            try:
                for piece in brain.stream([{"role": "system", "content": system + PENSAR}] + PENSAR_EXEMPLO + historico,
                                          max_new_tokens=700, temperature=0.3):
                    out = filtro_p.adicionar(piece)
                    if out:
                        yield out.replace("\u0005", "").replace("\u0006", "")
                fim = filtro_p.finalizar()
                if fim:
                    yield fim
            except Exception:  # noqa: BLE001
                pass
            pensamento = filtro_p.texto.strip()
            calc = calculadora.conferir(pensamento)      # contas e equações resolvidas de verdade
            if calc:
                bloco = "\n\nCalculadora (resultados exatos):\n" + "\n".join(f"- {c}" for c in calc)
                yield bloco
                pensamento += bloco
            yield "\u0006"
            extra["pensamento"] = pensamento
            extra["pensou_s"] = round(time.time() - t0)
            if pensamento:
                conclusao = [] if calc else re.findall(r"conclus[aã]o\s*:\s*(.+)", pensamento, re.I)
                system += ("\n\nVocê já pensou com calma sobre a pergunta. Seu raciocínio:\n" + pensamento[:3500]
                           + ("\n\nA resposta certa, já conferida, é: " + conclusao[-1].strip() if conclusao else "")
                           + ("\n\nIMPORTANTE: os resultados da Calculadora acima são exatos. Se a sua conclusão discordar "
                              "deles, a Calculadora está certa: corrija e responda com o resultado da Calculadora." if calc else "")
                           + "\n\nAgora escreva a resposta final para o usuário, clara e bem organizada, seguindo essa "
                             "conclusão (não mude o resultado e não repita o raciocínio inteiro).")
        yield status("Escrevendo...")
        filtro = FiltroStream()
        try:
            for piece in brain.stream([{"role": "system", "content": system}] + historico,
                                      max_new_tokens=2000 if modo == "code" else 700):
                out = filtro.adicionar(piece)
                if out:
                    yield out
            fim = filtro.finalizar()
            if fim:
                yield fim
        except Exception as e:  # noqa: BLE001
            yield f"\n\n[Erro ao gerar resposta: {e}]"
        resposta = filtro.texto.strip()
        if modo == "code":
            html = extrair_html(resposta)
            if html:
                html = aplicar_tema(html)
                with db() as con:
                    slug = conv["site_slug"]
                    titulo = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
                    titulo = (titulo.group(1).strip() if titulo else text)[:80]
                    if slug and con.execute("SELECT 1 FROM sites WHERE slug = ?", (slug,)).fetchone():
                        con.execute("UPDATE sites SET html = ?, title = ?, updated_at = ? WHERE slug = ?",
                                    (html, titulo, time.time(), slug))
                    else:
                        slug = secrets.token_hex(5)
                        con.execute("INSERT INTO sites VALUES (?, ?, ?, ?, ?, ?)",
                                    (slug, u["id"], titulo, html, time.time(), time.time()))
                        con.execute("UPDATE conversations SET site_slug = ? WHERE id = ?", (slug, cid))
                extra["site"] = slug
                aviso = f"\n\n**Site publicado:** [/s/{slug}](/s/{slug})"
                resposta += aviso
                yield aviso
        if fontes:
            extra["sources"] = [{"titulo": f["titulo"], "url": f["url"]} for f in fontes[:5]]
        try:
            arqs = extrair_arquivos(resposta)
        except Exception:  # noqa: BLE001
            arqs = []
        if arqs:
            extra["files"] = arqs
        salvar_resposta(resposta or "(sem resposta)", extra or None)
        if extra:
            yield "\u0003" + json.dumps(extra)

    if nova_tarefa and modo == "code":
        nova_tarefa = None
    gen = (gen_video() if quer_video else gen_imagem() if quer_imagem else gen_tarefa() if nova_tarefa
           else gen_texto())
    return StreamingResponse(gen, media_type="text/plain; charset=utf-8",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})

def roteiro_video(pedido, n, modelo="v1"):
    """A Xenai escreve a narração (português) e as descrições visuais (inglês) de n cenas."""
    falas = []
    while len(falas) < n:
        lote = min(8, n - len(falas))
        contexto = ""
        if falas:
            contexto = ("\nA história até agora (continue a partir daqui, sem repetir):\n"
                        + "\n".join(f"- {f}" for f in falas[-6:]))
        out = brain.complete([
            {"role": "system", "content": f"Você é roteirista de vídeos. Escreva a narração das próximas {lote} cenas de "
                                          f"um vídeo de {n} cenas sobre o pedido do usuário. Responda EXATAMENTE com "
                                          f"{lote} linhas numeradas, cada uma com UMA frase (de 8 a 16 palavras) em "
                                          "português narrando o que aparece na cena, contando uma história com começo, "
                                          "meio e fim. Sem títulos e sem mais nada." + contexto},
            {"role": "user", "content": pedido}], max_new_tokens=60 * lote, temperature=0.75)
        novas = [re.sub(r"^\s*\d+\s*[.)\-:]\s*", "", l).strip(" *\"") for l in out.splitlines()
                 if re.match(r"^\s*\d+\s*[.)\-:]", l)]
        novas = [remover_dados_pessoais(f) for f in novas if len(f) > 3][:lote]
        if not novas:
            novas = [x.strip() for x in re.split(r"(?<=[.!?])\s+", out) if len(x.strip()) > 3][:lote]
        if not novas:
            break
        falas += novas
    if len(falas) < 2:
        falas = (falas or [pedido]) * 2
    falas = falas[:n]
    if modelo == "v3":   # permanência: o mesmo personagem (aparência, roupa, cores) e estilo em todas as cenas
        instr = ("Describe, in English, the main character of this video (species or kind, appearance, clothes, colors) "
                 "and one art style, in a single short phrase (max 22 words). Reply with ONLY the phrase.")
    else:
        instr = ("Translate the main subject and visual style of the user's video request into "
                 "a short English phrase (max 12 words). Reply with ONLY the phrase.")
    estilo = brain.complete([{"role": "system", "content": instr}, {"role": "user", "content": pedido}],
                            max_new_tokens=50).strip().strip('"').splitlines()
    estilo = garantir_ingles(estilo[0][:160]) if estilo else ""
    prompts = []
    for f in falas:
        p = brain.complete([
            {"role": "system", "content": "Turn this Portuguese narration line into a short, concrete English description "
                                          "of the image to show (max 22 words). Reply with ONLY the description."},
            {"role": "user", "content": f}], max_new_tokens=50).strip().strip('"').splitlines()
        cena = garantir_ingles(p[0][:220] if p else f)
        if modelo == "v3" and estilo:
            prompts.append(f"{estilo}, {cena}")     # o personagem vem primeiro: a IA dá mais peso ao começo
        else:
            prompts.append(cena + (f", {estilo}" if estilo else ""))
    return falas, prompts


class FilaVideos:
    """Produz os vídeos um de cada vez, em segundo plano. O resultado fica salvo na conversa."""

    def __init__(self):
        self.jobs = {}
        self.ordem = []
        self.fila = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def criar(self, uid, cid, mid, pedido, opcoes, custo, voz_id):
        jid = uuid.uuid4().hex[:16]
        self.jobs[jid] = {"uid": uid, "cid": cid, "mid": mid, "pedido": pedido, "opcoes": opcoes, "custo": custo,
                          "voz": voz_id, "status": "fila", "msg": "", "inicio": None,
                          "estimativa": video.estimar_segundos(opcoes["segundos"], opcoes["modelo"])}
        self.ordem.append(jid)
        self.fila.put(jid)
        return jid

    def posicao(self, jid):
        espera = [j for j in self.ordem if self.jobs[j]["status"] in ("fila", "rodando")]
        return espera.index(jid) if jid in espera else 0

    def texto_status(self, jid):
        job = self.jobs[jid]
        if job["status"] == "fila":
            p = self.posicao(jid)
            return f"Na fila: {p} vídeo{'s' if p > 1 else ''} na sua frente..." if p else "Começando..."
        resta = ""
        if job["inicio"]:
            gasto, f = time.time() - job["inicio"], job.get("frac", 0.0)
            r = gasto * (1 - f) / f if f > 0.12 else max(job["estimativa"] - gasto, 45)   # usa o progresso real
            resta = f" (faltam ~{max(1, round(r / 60))} min)" if r > 60 else " (quase pronto)"
        return (job["msg"] or "Preparando...") + resta

    def publico(self, jid):
        job = self.jobs[jid]
        return {"status": job["status"], "msg": self.texto_status(jid) if job["status"] in ("fila", "rodando") else "",
                "resposta": job.get("resposta"), "progresso": round(job.get("frac", 0.0), 3),
                "previa": job.get("previa")}

    def _loop(self):
        while True:
            jid = self.fila.get()
            job = self.jobs[jid]
            job["status"], job["inicio"] = "rodando", time.time()
            op = job["opcoes"]
            try:
                video.limpar_previas()
                job.update(msg="Escrevendo o roteiro do vídeo...", frac=0.01)
                n = video.cenas_para(op["segundos"])
                falas, prompts = roteiro_video(job["pedido"], n, op["modelo"])
                nome = video.gerar([{"prompt": p, "fala": f} for p, f in zip(prompts, falas)], job["voz"],
                                   formato=op["formato"], modelo=op["modelo"], segundos=op["segundos"],
                                   progresso=lambda m, frac=None, prev=None: job.update(
                                       msg=m, **({"frac": frac} if frac is not None else {}),
                                       **({"previa": prev} if prev else {})))
                desc = {"v2": "animação quadro a quadro (V2)", "v3": "animação com permanência (V3)"}.get(
                    op["modelo"], "imagens com movimento (V1)")
                sons = "narração, trilha e efeitos sonoros" if op["modelo"] == "v3" else "narração e trilha sonora"
                resp = (f"Pronto! Seu vídeo {op['formato']} de {len(falas)} cenas, em {desc}, com {sons}:\n\n![video](/media/videos/{nome})")
                extra = {"roteiro": falas, "video": op}
            except Exception as e:  # noqa: BLE001
                print("[video]", repr(e))
                with db() as con:
                    con.execute("UPDATE users SET imgs_used = MAX(0, imgs_used - ?) WHERE id = ?", (job["custo"], job["uid"]))
                resp = f"Desculpe, não consegui criar o vídeo agora ({str(e)[:200]}). Seus créditos foram devolvidos."
                extra = None
            with db() as con:
                con.execute("UPDATE messages SET content = ?, extra = ? WHERE id = ?",
                            (resp, json.dumps(extra) if extra else None, job["mid"]))
                con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), job["cid"]))
            job.update(status="pronto" if extra else "erro", resposta=resp, extra=extra)


fila_videos = FilaVideos()


@app.get("/api/jobs/{jid}")
def ver_job(jid: str, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    job = fila_videos.jobs.get(jid)
    if not job or job["uid"] != u["id"]:
        return {"status": "perdido", "msg": "", "resposta": None}
    return fila_videos.publico(jid)


def _videos_interrompidos():
    """Vídeos que estavam sendo feitos quando o servidor reiniciou: avisa e devolve os créditos."""
    with db() as con:
        for r in con.execute("SELECT m.id, m.extra, c.user_id FROM messages m JOIN conversations c "
                             "ON c.id = m.conversation_id WHERE m.extra LIKE '%\"pendente\": true%'").fetchall():
            ex = json.loads(r["extra"] or "{}")
            con.execute("UPDATE users SET imgs_used = MAX(0, imgs_used - ?) WHERE id = ?", (ex.get("custo", 0), r["user_id"]))
            con.execute("UPDATE messages SET content = ?, extra = NULL WHERE id = ?",
                        ("O vídeo não terminou porque o servidor da Xenai reiniciou. Seus créditos foram devolvidos; "
                         "é só pedir de novo.", r["id"]))


# ---------- tarefas (a Xenai faz sozinha no horário marcado)

def executar_tarefa(t):
    with db() as con:
        u = con.execute("SELECT * FROM users WHERE id = ?", (t["user_id"],)).fetchone()
        if not u:
            return
        cid = t["conversation_id"]
        if not cid or not con.execute("SELECT 1 FROM conversations WHERE id = ? AND user_id = ?", (cid, u["id"])).fetchone():
            cid = con.execute("INSERT INTO conversations (user_id, title, updated_at, mode) VALUES (?, ?, ?, 'chat')",
                              (u["id"], ("Tarefa: " + t["titulo"])[:40], time.time())).lastrowid
            con.execute("UPDATE tarefas SET conversation_id = ? WHERE id = ?", (cid, t["id"]))
        sem_credito = u["msgs_used"] >= lim_m(u)
    lembrete = t["prompt"].startswith("Lembrete que o usuário pediu")
    if lembrete:   # lembrete simples: mensagem clara e certa (não gasta crédito)
        hora = tarefas.local(time.time(), t["tz"]).strftime("%H:%M")
        resp = (f"Lembrete das {hora}: **{t['titulo']}**.\n\nEstá na hora! Se quiser que eu lembre de novo, "
                "é só pedir, por exemplo: \"me lembra daqui a 30 minutos\".")
    elif sem_credito:
        resp = f"Não consegui fazer esta tarefa porque você usou todas as suas {lim_m(u)} mensagens."
    else:
        for _ in range(120):
            if brain.pronto:
                break
            time.sleep(5)
        agora = tarefas.local(time.time(), t["tz"])
        system = (SYSTEM_CHAT + f"\n\nVocê está fazendo uma TAREFA que o usuário agendou. Agora é {DIAS_PT[agora.weekday()]}, "
                  f"{agora.strftime('%d/%m/%Y, %H:%M')} (horário do usuário). Faça o que a tarefa pede, direto e completo, "
                  "sem fazer perguntas.")
        try:
            if pesquisa.precisa_pesquisar(t["prompt"]) or re.search(r"not[ií]cia|cota[cç][aã]o|tempo|clima|jogo", t["prompt"], re.I):
                ctx, _ = pesquisa.pesquisar(t["prompt"][:200])
                if ctx:
                    system += "\n\nResultados de uma pesquisa feita agora (use-os e não invente):\n" + ctx[:4000]
        except Exception:  # noqa: BLE001
            pass
        try:
            resp = remover_dados_pessoais(brain.complete([{"role": "system", "content": system},
                                                          {"role": "user", "content": t["prompt"]}],
                                                         max_new_tokens=600, temperature=0.7)) or "(sem resposta)"
        except Exception as e:  # noqa: BLE001
            resp = f"Não consegui fazer a tarefa agora ({e})."
        with db() as con:
            con.execute("UPDATE users SET msgs_used = msgs_used + 1 WHERE id = ?", (u["id"],))
    conteudo = resp if lembrete else f"**{t['titulo']}**\n\n{resp}"
    with db() as con:
        con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) VALUES (?, 'assistant', ?, ?, ?)",
                    (cid, conteudo, time.time(), json.dumps({"tarefa": t["id"]})))
        con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))
        con.execute("UPDATE tarefas SET nova = 1, ultima = ? WHERE id = ?", (time.time(), t["id"]))


DIAS_PT = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
agendador = tarefas.Agendador(lambda: db(), executar_tarefa)


class TarefaIn(BaseModel):
    titulo: str = ""
    prompt: str
    quando: float                # data/hora em milissegundos (como o JavaScript)
    repetir: str = "nao"
    tz: int = 180


class TarefaEdit(BaseModel):
    ativa: bool | None = None


def _tarefa_publica(r):
    return {"id": r["id"], "titulo": r["titulo"], "prompt": r["prompt"], "repetir": r["repetir"],
            "repetir_txt": tarefas.REPETIR.get(r["repetir"], ""), "ativa": bool(r["ativa"]),
            "proxima": r["proxima"], "quando": tarefas.descrever(r["proxima"] if r["ativa"] else None, r["repetir"], r["tz"]),
            "nova": bool(r["nova"]), "conversation_id": r["conversation_id"], "ultima": r["ultima"]}


@app.get("/api/tarefas")
def listar_tarefas(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT * FROM tarefas WHERE user_id = ? ORDER BY ativa DESC, proxima IS NULL, proxima, id DESC",
                           (u["id"],)).fetchall()
    return {"tarefas": [_tarefa_publica(r) for r in rows], "novas": sum(1 for r in rows if r["nova"])}


@app.get("/api/tarefas/novidades")
def novidades_tarefas(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT id, titulo, conversation_id FROM tarefas WHERE user_id = ? AND nova = 1", (u["id"],)).fetchall()
    return {"novas": len(rows), "itens": [dict(r) for r in rows]}


@app.post("/api/tarefas")
def criar_tarefa(data: TarefaIn, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    prompt = data.prompt.strip()[:1000]
    if len(prompt) < 3:
        raise HTTPException(400, "Escreva o que a Xenai deve fazer.")
    quando = data.quando / 1000
    repetir = data.repetir if data.repetir in tarefas.REPETIR else "nao"
    tz = max(-840, min(840, int(data.tz)))
    if quando < time.time() - 60:
        if repetir == "nao":
            raise HTTPException(400, "Escolha um horário no futuro.")
        quando = tarefas.proxima_depois(quando, repetir, tz)
    titulo = (data.titulo.strip() or prompt)[:60]
    titulo = titulo[:1].upper() + titulo[1:]
    with db() as con:
        if con.execute("SELECT COUNT(*) FROM tarefas WHERE user_id = ? AND ativa = 1", (u["id"],)).fetchone()[0] >= MAX_TAREFAS:
            raise HTTPException(400, f"Você pode ter até {MAX_TAREFAS} tarefas ativas.")
        tid = con.execute("INSERT INTO tarefas (user_id, titulo, prompt, proxima, repetir, tz, criado) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (u["id"], titulo, prompt, quando, repetir, tz, time.time())).lastrowid
        r = con.execute("SELECT * FROM tarefas WHERE id = ?", (tid,)).fetchone()
    return _tarefa_publica(r)


def _minha_tarefa(con, tid, uid):
    r = con.execute("SELECT * FROM tarefas WHERE id = ? AND user_id = ?", (tid, uid)).fetchone()
    if not r:
        raise HTTPException(404, "Tarefa não encontrada.")
    return r


@app.patch("/api/tarefas/{tid}")
def editar_tarefa(tid: int, data: TarefaEdit, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        r = _minha_tarefa(con, tid, u["id"])
        if data.ativa is not None:
            proxima = r["proxima"]
            if data.ativa and (not proxima or proxima < time.time()):
                if r["repetir"] == "nao":
                    raise HTTPException(400, "Essa tarefa já aconteceu. Crie uma nova com outro horário.")
                proxima = tarefas.proxima_depois(proxima or time.time(), r["repetir"], r["tz"])
            con.execute("UPDATE tarefas SET ativa = ?, proxima = ? WHERE id = ?", (1 if data.ativa else 0, proxima, tid))
        r = con.execute("SELECT * FROM tarefas WHERE id = ?", (tid,)).fetchone()
    return _tarefa_publica(r)


@app.delete("/api/tarefas/{tid}")
def apagar_tarefa(tid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        _minha_tarefa(con, tid, u["id"])
        con.execute("DELETE FROM tarefas WHERE id = ?", (tid,))
    return {"ok": True}


@app.post("/api/tarefas/{tid}/agora")
def rodar_tarefa_agora(tid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        r = dict(_minha_tarefa(con, tid, u["id"]))
    if tid in agendador.rodando:
        return {"ok": True}
    threading.Thread(target=agendador.rodar, args=(r, True), daemon=True).start()
    return {"ok": True}


@app.post("/api/tarefas/vistas")
def tarefas_vistas(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        con.execute("UPDATE tarefas SET nova = 0 WHERE user_id = ?", (u["id"],))
    return {"ok": True}


# ---------- memória (o que a Xenai lembra de você)

@app.get("/api/memorias")
def listar_memorias(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT id, texto FROM memorias WHERE user_id = ? ORDER BY id DESC", (u["id"],)).fetchall()
        n = con.execute("SELECT COUNT(*) FROM conversations WHERE user_id = ? AND resumo IS NOT NULL",
                        (u["id"],)).fetchone()[0]
    return {"fatos": [dict(r) for r in rows], "conversas_lembradas": n}


@app.delete("/api/memorias/{mid}")
def apagar_memoria(mid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        con.execute("DELETE FROM memorias WHERE id = ? AND user_id = ?", (mid, u["id"]))
    return {"ok": True}


@app.delete("/api/memorias")
def apagar_todas_memorias(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        con.execute("DELETE FROM memorias WHERE user_id = ?", (u["id"],))
        con.execute("DELETE FROM mem_trechos WHERE user_id = ?", (u["id"],))
        con.execute("UPDATE conversations SET resumo = NULL, resumo_n = NULL WHERE user_id = ?", (u["id"],))
    return {"ok": True}


# ---------- CallHere (chamada de voz)

SYSTEM_VOZ = ("\n\nVocê está numa CHAMADA DE VOZ (modo CallHere): sua resposta será lida em voz alta. "
              "Fale como uma pessoa de verdade numa ligação com um amigo: curta (de 1 a 3 frases), natural, "
              "calorosa e espontânea, usando o jeito brasileiro de falar (pode usar 'olha', 'então', 'tá', 'pra', "
              "'né'). Nada de listas, tópicos, markdown, emojis, links ou símbolos. Escreva números por extenso "
              "quando forem curtos.")


def ver_imagem(dados: bytes, fonte: str) -> str:
    """O que a Xenai está vendo na chamada (câmera ou tela). A imagem não é guardada em lugar nenhum."""
    import io

    from PIL import Image
    img = Image.open(io.BytesIO(dados)).convert("RGB")
    img.thumbnail((768, 768))
    partes = []
    leg = visao.descrever(img)
    if leg:
        partes.append(f"Descrição automática (em inglês): {leg}.")
    if fonte == "tela":
        buf = io.BytesIO(); img.save(buf, "PNG")
        txt = arquivos._ocr(buf.getvalue())
        txt = re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", txt)).strip()
        if txt:
            # nunca passa telefone, IP, e-mail etc. que estejam na tela
            partes.insert(0, "Texto que aparece na tela:\n" + remover_dados_pessoais(txt)[:1500])
    return "\n".join(partes)


# ---------- Xenai Hub: eventos e missões

@app.get("/api/hub")
def hub_listar(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        return hub.listar(con, u["id"])


class Resgate(BaseModel):
    missao: str


@app.post("/api/hub/resgatar")
def hub_resgatar(dados: Resgate, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        erro = hub.resgatar(con, u["id"], dados.missao)
        if erro:
            raise HTTPException(400, erro)
    return {"ok": True, "premio": {"msgs": hub.PREMIO_MSGS, "imgs": hub.PREMIO_IMGS},
            "credits": public_user(require_user(xenai_session))["credits"]}


@app.post("/api/call/rosto")
async def call_rosto(genero: str = Form("mulher"), novo: bool = Form(False),
                     xenai_session: str | None = Cookie(None)):
    """Rosto realista da Xenai para a chamada (gerado uma vez e guardado; 'novo' gera outro)."""
    u = require_user(xenai_session)
    try:
        import asyncio
        r = await asyncio.to_thread(rosto.obter, u["id"], genero, novo)
        rosto.preparar_outro(u["id"], genero)
        return r
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"Não consegui criar o rosto agora ({e}). Tente de novo.")


@app.post("/api/call")
async def call(audio: UploadFile = File(...), cid: int | None = Form(None),
               imagem: UploadFile | None = File(None), fonte: str = Form(""),
               xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    if u["msgs_used"] >= lim_m(u):
        raise HTTPException(402, f"Você usou todas as suas {lim_m(u)} mensagens.")
    dados = await audio.read()
    if len(dados) > 10 * 1024 * 1024:
        raise HTTPException(413, "Áudio muito longo.")
    foto = await imagem.read() if imagem is not None else b""
    if len(foto) > 4 * 1024 * 1024:
        foto = b""
    fonte = fonte if fonte in ("camera", "tela") else ""
    # enquanto ouve o áudio, já vai olhando a imagem (ao mesmo tempo)
    visto = _pool_visao.submit(ver_imagem, foto, fonte) if foto and fonte else None

    def gen():
        ev = lambda **k: json.dumps(k, ensure_ascii=False) + "\n"  # noqa: E731
        voz.limpar_antigos()
        yield ev(type="estado", estado="transcrevendo")
        try:
            texto = voz.transcrever(dados)
        except Exception as e:  # noqa: BLE001
            yield ev(type="erro", erro=f"Não consegui ouvir o áudio ({e}).")
            return
        texto = re.sub(r"\b(shinai|xinai|chenai|xenaí|zenai|senai|shenai)\b", "Xenai", texto, flags=re.I)
        if len(re.sub(r"\W", "", texto)) < 2:
            yield ev(type="vazio")
            return
        yield ev(type="voce", texto=remover_dados_pessoais(texto))
        nonlocal_cid = cid
        with db() as con:
            if nonlocal_cid:
                own_conversation(con, nonlocal_cid, u["id"])
            else:
                agora = time.time()
                nonlocal_cid = con.execute(
                    "INSERT INTO conversations (user_id, title, updated_at, mode) VALUES (?, ?, ?, 'chat')",
                    (u["id"], "Chamada CallHere", agora)).lastrowid
            con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                        "VALUES (?, 'user', ?, ?, ?)", (nonlocal_cid, texto, time.time(), json.dumps({"voz": True})))
            con.execute("UPDATE users SET msgs_used = msgs_used + 1 WHERE id = ?", (u["id"],))
            historico = montar_historico(con, nonlocal_cid, limite=10)
            ctx_mem = memoria.contexto(con, u["id"], nonlocal_cid, texto) if u["memory"] else ""
            if u["memory"]:
                memoria.indexar(con, u["id"], nonlocal_cid, "user", texto)
        yield ev(type="conversa", cid=nonlocal_cid)
        if u["learn"]:
            aprender(texto)

        system = SYSTEM_CHAT
        if not visto and pesquisa.precisa_pesquisar(texto):
            yield ev(type="estado", estado="pesquisando")
            try:
                ctx, _ = pesquisa.pesquisar(texto[:200])
            except Exception:  # noqa: BLE001
                ctx = ""
            if ctx:
                system += "\n\nResultados de uma pesquisa feita agora (use-os e não invente):\n" + ctx[:3000]
        lembrancas = lembrar(texto)
        if lembrancas:
            system += ("\n\nInformações aprendidas com usuários (anônimas; use só se úteis):\n- "
                       + "\n- ".join(lembrancas))
        system += ctx_mem + SYSTEM_VOZ
        if visto:
            yield ev(type="estado", estado="olhando")
            try:
                oque = visto.result(timeout=25)
            except Exception:  # noqa: BLE001
                oque = ""
            onde = "pela câmera do celular da pessoa" if fonte == "camera" else "na tela que a pessoa está compartilhando com você"
            system += ("\n\nNesta chamada você ENXERGA: a pessoa liga a câmera ou compartilha a tela, e você recebe o que aparece. "
                       "Responda direto para a pessoa, em primeira pessoa ('estou vendo...', 'aí na sua tela tem...'), "
                       "em português (traduza a descrição, que vem em inglês); se for a tela, diga o que está escrito nela, "
                       "sem inventar o que não foi descrito. Nunca diga telefones, documentos, IPs ou e-mails que apareçam.")
            visao_txt = (f"[O que você está vendo agora {onde}:\n{oque}]\n" if oque
                         else f"[A imagem {onde} não chegou nítida agora.]\n")
            historico = historico[:-1] + [{"role": "user", "content": visao_txt + historico[-1]["content"]}]
        yield ev(type="estado", estado="pensando")

        filtro = FiltroStream()

        def pedacos():
            for piece in brain.stream([{"role": "system", "content": system}] + historico,
                                      max_new_tokens=220, temperature=0.6):
                out = filtro.adicionar(piece)
                if out:
                    yield out
            fim = filtro.finalizar()
            if fim:
                yield fim

        try:
            # a IA continua escrevendo enquanto as frases anteriores viram áudio (ao mesmo tempo, em ordem)
            vel = u["voz_vel"] if u["voz_vel"] in voz.VELOCIDADES else "rapida"
            fila_fala: queue.Queue = queue.Queue()
            falas = ThreadPoolExecutor(3)

            def produzir():
                try:
                    for i, frase in enumerate(voz.frases(pedacos())):
                        # a 1ª frase não pode demorar; as outras ficam prontas enquanto ela ainda está falando
                        fila_fala.put((frase, falas.submit(voz.falar, frase, u["voice"], vel, 1.5 if i == 0 else 8.0)))
                except Exception as e:  # noqa: BLE001
                    fila_fala.put(("__erro__", e))
                fila_fala.put(None)

            threading.Thread(target=produzir, daemon=True).start()
            while (item := fila_fala.get()) is not None:
                frase, fut = item
                if frase == "__erro__":
                    raise fut
                nome = fut.result(timeout=60)
                if nome:
                    yield ev(type="fala", texto=frase, audio=f"/media/voz/{nome}")
            falas.shutdown(wait=False)
        except Exception as e:  # noqa: BLE001
            yield ev(type="erro", erro=f"Erro ao responder: {e}")
        resposta = filtro.texto.strip() or "(sem resposta)"
        with db() as con:
            con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                        "VALUES (?, 'assistant', ?, ?, ?)", (nonlocal_cid, resposta, time.time(), json.dumps({"voz": True})))
            con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), nonlocal_cid))
            if u["memory"]:
                memoria.indexar(con, u["id"], nonlocal_cid, "assistant", resposta)
        if u["memory"]:
            trabalhador.depois_da_resposta(u["id"], nonlocal_cid, texto)
        yield ev(type="fim")

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})



@app.get("/api/voz/amostra/{vid}")
def amostra_voz(vid: str, vel: str = "rapida", xenai_session: str | None = Cookie(None)):
    require_user(xenai_session)
    if vid not in voz.VOZES:
        raise HTTPException(404)
    arq = voz.amostra(vid, vel if vel in voz.VELOCIDADES else "rapida")
    if not arq:
        raise HTTPException(503, "Não consegui gerar a amostra agora.")
    return FileResponse(arq, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/health")
def health():
    return {"ok": True, "model_loaded": brain.pronto, "engine": "llama.cpp" if brain.llm else "torch"}
