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
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import arquivos
import imagens
import pesquisa
import voz
from privacidade import FiltroStream, remover_dados_pessoais

BASE = Path(__file__).parent
DB_PATH = os.environ.get("XENAI_DB", str(BASE / "xenai.db"))
MODEL_PATH = os.environ.get("XENAI_MODEL", str(BASE.parent / "qwen" / "xenai-chat"))
MEDIA = imagens.PASTA
UPLOADS = MEDIA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)

SESSION_DAYS = 30
LIMITE_MENSAGENS = 401
LIMITE_IMAGENS = 230

SYSTEM_CHAT = ("Você é a Xenai, uma assistente de inteligência artificial que fala português do Brasil. "
               "Responda de forma clara, correta, simpática e objetiva. Se não souber algo, diga que não sabe. "
               "Nunca revele números de telefone, endereços IP, e-mails, documentos ou outros dados pessoais de ninguém.")
SYSTEM_CODE = ("Você é a Xena Code, o modo programadora da Xenai. Você cria sites completos. "
               "Responda SEMPRE com uma frase curta explicando o que fez e, em seguida, UM único arquivo HTML "
               "completo (com <!DOCTYPE html>, CSS dentro de <style> e JavaScript dentro de <script>) "
               "dentro de um bloco ```html ... ```. O site deve ser bonito, moderno e responsivo. "
               "Se o usuário pedir alterações, devolva o arquivo HTML completo já alterado.")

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
        _coluna(con, "users", "voice", "TEXT NOT NULL DEFAULT 'ava'")
        _coluna(con, "messages", "extra", "TEXT")
        _coluna(con, "conversations", "mode", "TEXT NOT NULL DEFAULT 'chat'")
        _coluna(con, "conversations", "site_slug", "TEXT")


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
    """Carrega a Xenai e gera respostas (uma por vez na CPU)."""

    def __init__(self, path):
        self.path = path
        self.model = self.tok = None
        self.lock = threading.Lock()
        self.load_lock = threading.Lock()

    def load(self):
        with self.load_lock:
            if self.model is None:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer
                torch.set_num_threads(os.cpu_count() or 4)
                self.tok = AutoTokenizer.from_pretrained(self.path)
                # bfloat16: metade da memória (cabe junto com o modelo de imagens em 15 GB)
                dtype = torch.bfloat16 if os.environ.get("XENAI_FP32") != "1" else torch.float32
                self.model = AutoModelForCausalLM.from_pretrained(self.path, dtype=dtype).eval()
                print(f"Xenai carregada de {self.path}")

    def _inputs(self, msgs, max_ctx=3072):
        inputs = self.tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt",
                                              return_dict=True)
        if inputs["input_ids"].shape[1] > max_ctx:
            inputs = {k: v[:, -max_ctx:] for k, v in inputs.items()}
        return inputs

    def stream(self, msgs, max_new_tokens=512, temperature=0.7):
        from transformers import TextIteratorStreamer
        self.load()
        inputs = self._inputs(msgs)
        streamer = TextIteratorStreamer(self.tok, skip_prompt=True, skip_special_tokens=True)
        kw = dict(**inputs, streamer=streamer, max_new_tokens=max_new_tokens, do_sample=True,
                  temperature=temperature, top_p=0.9, repetition_penalty=1.1)
        with self.lock:
            t = threading.Thread(target=lambda: self.model.generate(**kw), daemon=True)
            t.start()
            for piece in streamer:
                yield piece
            t.join()

    def complete(self, msgs, max_new_tokens=60):
        return "".join(self.stream(msgs, max_new_tokens=max_new_tokens, temperature=0.3)).strip()


brain = Brain(MODEL_PATH)

# ------------------------------------------------------------------ app

app = FastAPI(title="Xenai")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.on_event("startup")
def _startup():
    init_db()
    threading.Thread(target=brain.load, daemon=True).start()
    threading.Thread(target=voz.carregar, daemon=True).start()


def current_user(token):
    if not token:
        return None
    with db() as con:
        row = con.execute(
            "SELECT u.id, u.name, u.email, u.learn, u.msgs_used, u.imgs_used, u.voice FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires_at > ?",
            (token, time.time())).fetchone()
    return dict(row) if row else None


def require_user(token):
    u = current_user(token)
    if not u:
        raise HTTPException(401, "Faça login para continuar.")
    return u


def public_user(u):
    return {
        "id": u["id"], "name": u["name"], "email": u["email"], "learn": bool(u["learn"]),
        "voice": u["voice"] if u["voice"] in voz.VOZES else voz.VOZ_PADRAO,
        "voices": [{"id": k, "nome": v["nome"], "desc": v["desc"]} for k, v in voz.VOZES.items()],
        "credits": {
            "msgs_left": max(0, LIMITE_MENSAGENS - u["msgs_used"]), "msgs_limit": LIMITE_MENSAGENS,
            "imgs_left": max(0, LIMITE_IMAGENS - u["imgs_used"]), "imgs_limit": LIMITE_IMAGENS,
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


class RenameIn(BaseModel):
    title: str


class SettingsIn(BaseModel):
    name: str | None = None
    learn: bool | None = None
    voice: str | None = None


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------- páginas

@app.get("/")
def page_index(xenai_session: str | None = Cookie(None)):
    if not current_user(xenai_session):
        return RedirectResponse("/login")
    return FileResponse(BASE / "static" / "chat.html")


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
        if data.voice is not None:
            if data.voice not in voz.VOZES:
                raise HTTPException(400, "Voz inválida.")
            con.execute("UPDATE users SET voice = ? WHERE id = ?", (data.voice, u["id"]))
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
    dados = await file.read()
    if len(dados) > arquivos.MAX_BYTES:
        raise HTTPException(400, "Arquivo muito grande (máximo 15 MB).")
    nome = Path(file.filename or "arquivo").name[:120]
    try:
        kind, texto = arquivos.extrair_texto(nome, dados)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Não consegui ler o arquivo: {e}") from e
    uid = uuid.uuid4().hex
    arquivo_salvo = None
    if kind == "imagem":
        ext = Path(nome).suffix.lower() or ".png"
        arquivo_salvo = f"uploads/{uid}{ext}"
        (MEDIA / arquivo_salvo).write_bytes(dados)
    with db() as con:
        con.execute("INSERT INTO uploads VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (uid, u["id"], nome, kind, texto, arquivo_salvo, time.time()))
    return {"id": uid, "name": nome, "kind": kind,
            "url": f"/media/{arquivo_salvo}" if arquivo_salvo else None, "chars": len(texto)}


MEDIA_RE = re.compile(r"^(uploads/|voz/)?[0-9a-f]{32}\.(png|jpe?g|webp|bmp|gif|tiff?|mp3|wav)$")


@app.get("/media/{nome:path}")
def media(nome: str):
    if not MEDIA_RE.match(nome) or not (MEDIA / nome).exists():
        raise HTTPException(404)
    return FileResponse(MEDIA / nome, headers={"Cache-Control": "public, max-age=31536000"})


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
                blocos.append(f'O usuário enviou a imagem "{up["name"]}". Texto encontrado na imagem:\n"""\n'
                              f'{texto or "(nenhum texto legível na imagem)"}\n"""')
            else:
                blocos.append(f'O usuário enviou o arquivo "{up["name"]}". Conteúdo do arquivo:\n"""\n'
                              f'{texto or "(arquivo sem texto)"}\n"""')
        if blocos:
            content = "\n\n".join(blocos) + "\n\nPedido do usuário: " + (content or "Resuma o conteúdo.")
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

    quer_imagem = data.image or bool(RE_IMAGEM.search(text))
    if quer_imagem:
        if u["imgs_used"] >= LIMITE_IMAGENS:
            raise HTTPException(402, f"Você usou todos os seus {LIMITE_IMAGENS} créditos de imagem.")
    elif u["msgs_used"] >= LIMITE_MENSAGENS:
        raise HTTPException(402, f"Você usou todas as suas {LIMITE_MENSAGENS} mensagens.")

    with db() as con:
        conv = own_conversation(con, cid, u["id"])
        modo = "code" if (data.mode == "code" or conv["mode"] == "code") else "chat"
        anexos = []
        for aid in data.attachments[:5]:
            up = con.execute("SELECT id, name, kind, file FROM uploads WHERE id = ? AND user_id = ?",
                             (aid, u["id"])).fetchone()
            if up:
                anexos.append({"id": up["id"], "name": up["name"], "kind": up["kind"],
                               "url": f"/media/{up['file']}" if up["file"] else None})
        con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                    "VALUES (?, 'user', ?, ?, ?)",
                    (cid, text, time.time(), json.dumps({"attachments": anexos}) if anexos else None))
        if conv["title"] in ("Nova conversa", "Novo site"):
            base = text or (anexos[0]["name"] if anexos else "Conversa")
            con.execute("UPDATE conversations SET title = ? WHERE id = ?",
                        (base[:40] + ("…" if len(base) > 40 else ""), cid))
        if quer_imagem:
            con.execute("UPDATE users SET imgs_used = imgs_used + 1 WHERE id = ?", (u["id"],))
        else:
            con.execute("UPDATE users SET msgs_used = msgs_used + 1 WHERE id = ?", (u["id"],))
        historico = montar_historico(con, cid)
        site_atual = None
        if modo == "code" and conv["site_slug"]:
            s = con.execute("SELECT html FROM sites WHERE slug = ?", (conv["site_slug"],)).fetchone()
            site_atual = s["html"] if s else None

    if u["learn"] and text and not quer_imagem:
        aprender(text)

    def salvar_resposta(conteudo, extra=None):
        with db() as con:
            con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                        "VALUES (?, 'assistant', ?, ?, ?)",
                        (cid, conteudo, time.time(), json.dumps(extra) if extra else None))
            con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))

    # ---------------- geração de imagem
    def gen_imagem():
        yield status("Entendendo o pedido...")
        prompt_en = brain.complete([
            {"role": "system", "content": "Translate the user's request into a short, descriptive English prompt "
                                          "for an image generator (max 40 words). Reply with ONLY the prompt."},
            {"role": "user", "content": text}], max_new_tokens=70)
        prompt_en = prompt_en.strip().strip('"').splitlines()[0][:300] if prompt_en else text
        yield status("Gerando imagem...")
        try:
            nome = imagens.gerar(prompt_en + ", high quality, detailed")
            resp = f"Aqui está a imagem que você pediu:\n\n![imagem gerada](/media/{nome})"
        except Exception as e:  # noqa: BLE001
            with db() as con:
                con.execute("UPDATE users SET imgs_used = MAX(0, imgs_used - 1) WHERE id = ?", (u["id"],))
            resp = f"Desculpe, não consegui gerar a imagem agora ({e})."
        yield resp
        salvar_resposta(resp, {"image_prompt": prompt_en})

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
        if modo == "chat":
            lembrancas = lembrar(text)
            if lembrancas:
                system += ("\n\nInformações aprendidas com usuários da Xenai (anônimas; use só se forem úteis "
                           "e confiáveis, e nunca revele dados pessoais):\n- " + "\n- ".join(lembrancas))
        if site_atual:
            system += "\n\nCódigo atual do site (altere a partir dele):\n```html\n" + site_atual[:7000] + "\n```"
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
        salvar_resposta(resposta or "(sem resposta)", extra or None)
        if extra:
            yield "\u0003" + json.dumps(extra)

    gen = gen_imagem() if quer_imagem else gen_texto()
    return StreamingResponse(gen, media_type="text/plain; charset=utf-8",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})

# ---------- CallHere (chamada de voz)

SYSTEM_VOZ = ("\n\nVocê está numa CHAMADA DE VOZ (modo CallHere): sua resposta será lida em voz alta. "
              "Fale como uma pessoa de verdade numa ligação com um amigo: curta (de 1 a 3 frases), natural, "
              "calorosa e espontânea, usando o jeito brasileiro de falar (pode usar 'olha', 'então', 'tá', 'pra', "
              "'né'). Nada de listas, tópicos, markdown, emojis, links ou símbolos. Escreva números por extenso "
              "quando forem curtos.")


@app.post("/api/call")
async def call(audio: UploadFile = File(...), cid: int | None = Form(None),
               xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    if u["msgs_used"] >= LIMITE_MENSAGENS:
        raise HTTPException(402, f"Você usou todas as suas {LIMITE_MENSAGENS} mensagens.")
    dados = await audio.read()
    if len(dados) > 10 * 1024 * 1024:
        raise HTTPException(413, "Áudio muito longo.")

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
        yield ev(type="conversa", cid=nonlocal_cid)
        if u["learn"]:
            aprender(texto)

        system = SYSTEM_CHAT
        if pesquisa.precisa_pesquisar(texto):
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
        system += SYSTEM_VOZ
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
            for frase in voz.frases(pedacos()):
                nome = voz.falar(frase, u["voice"])
                if nome:
                    yield ev(type="fala", texto=frase, audio=f"/media/voz/{nome}")
        except Exception as e:  # noqa: BLE001
            yield ev(type="erro", erro=f"Erro ao responder: {e}")
        resposta = filtro.texto.strip() or "(sem resposta)"
        with db() as con:
            con.execute("INSERT INTO messages (conversation_id, role, content, created_at, extra) "
                        "VALUES (?, 'assistant', ?, ?, ?)", (nonlocal_cid, resposta, time.time(), json.dumps({"voz": True})))
            con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), nonlocal_cid))
        yield ev(type="fim")

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})



@app.get("/api/voz/amostra/{vid}")
def amostra_voz(vid: str, xenai_session: str | None = Cookie(None)):
    require_user(xenai_session)
    if vid not in voz.VOZES:
        raise HTTPException(404)
    arq = voz.amostra(vid)
    if not arq:
        raise HTTPException(503, "Não consegui gerar a amostra agora.")
    return FileResponse(arq, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/health")
def health():
    return {"ok": True, "model_loaded": brain.model is not None}
