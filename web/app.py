"""
Xenai Web: backend (FastAPI) com cadastro, login, conversas salvas e chat com streaming.

  XENAI_MODEL=../qwen/xenai-chat uvicorn app:app --host 0.0.0.0 --port 8000
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).parent
DB_PATH = os.environ.get("XENAI_DB", str(BASE / "xenai.db"))
MODEL_PATH = os.environ.get("XENAI_MODEL", str(BASE.parent / "qwen" / "xenai-chat"))
SESSION_DAYS = 30
SYSTEM_PROMPT = ("Você é a Xenai, uma assistente de inteligência artificial que fala português do Brasil. "
                 "Responda de forma clara, correta, simpática e objetiva. Se não souber algo, diga que não sabe.")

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
        """)


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


# ------------------------------------------------------------------ modelo

class Brain:
    """Carrega a Xenai sob demanda e gera respostas em streaming (uma por vez na CPU)."""

    def __init__(self, path):
        self.path = path
        self.model = self.tok = None
        self.lock = threading.Lock()

    def load(self):
        if self.model is None:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            torch.set_num_threads(os.cpu_count() or 4)
            self.tok = AutoTokenizer.from_pretrained(self.path)
            self.model = AutoModelForCausalLM.from_pretrained(self.path, dtype=torch.float32).eval()
            print(f"Xenai carregada de {self.path}")

    def stream(self, history):
        import torch
        from transformers import TextIteratorStreamer
        self.load()
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + history[-12:]
        inputs = self.tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt",
                                              return_dict=True)
        # limita o contexto para manter a resposta rápida na CPU
        if inputs["input_ids"].shape[1] > 2048:
            inputs = {k: v[:, -2048:] for k, v in inputs.items()}
        streamer = TextIteratorStreamer(self.tok, skip_prompt=True, skip_special_tokens=True)
        kw = dict(**inputs, streamer=streamer, max_new_tokens=512, do_sample=True, temperature=0.7,
                  top_p=0.9, repetition_penalty=1.1)
        with self.lock:
            t = threading.Thread(target=lambda: self.model.generate(**kw), daemon=True)
            t.start()
            for piece in streamer:
                yield piece
            t.join()


brain = Brain(MODEL_PATH)

# ------------------------------------------------------------------ app

app = FastAPI(title="Xenai")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.on_event("startup")
def _startup():
    init_db()
    threading.Thread(target=brain.load, daemon=True).start()


def current_user(token):
    if not token:
        return None
    with db() as con:
        row = con.execute(
            "SELECT u.id, u.name, u.email FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ? AND s.expires_at > ?", (token, time.time())).fetchone()
    return dict(row) if row else None


def require_user(token):
    u = current_user(token)
    if not u:
        raise HTTPException(401, "Faça login para continuar.")
    return u


def start_session(resp: Response, user_id: int, request: Request):
    token = secrets.token_urlsafe(32)
    with db() as con:
        con.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                    (token, user_id, time.time() + SESSION_DAYS * 86400))
    resp.set_cookie("xenai_session", token, max_age=SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=request.url.scheme == "https")


class RegisterIn(BaseModel):
    name: str
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class ChatIn(BaseModel):
    message: str


class RenameIn(BaseModel):
    title: str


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
    return {"ok": True, "user": {"id": uid, "name": name, "email": email}}


@app.post("/api/login")
def login(data: LoginIn, request: Request, response: Response):
    email = data.email.strip().lower()
    with db() as con:
        row = con.execute("SELECT id, name, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not check_password(data.password, row["password_hash"]):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    start_session(response, row["id"], request)
    return {"ok": True, "user": {"id": row["id"], "name": row["name"], "email": email}}


@app.post("/api/logout")
def logout(response: Response, xenai_session: str | None = Cookie(None)):
    if xenai_session:
        with db() as con:
            con.execute("DELETE FROM sessions WHERE token = ?", (xenai_session,))
    response.delete_cookie("xenai_session")
    return {"ok": True}


@app.get("/api/me")
def me(xenai_session: str | None = Cookie(None)):
    return require_user(xenai_session)


# ---------- conversas

@app.get("/api/conversations")
def list_conversations(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        rows = con.execute("SELECT id, title, updated_at FROM conversations WHERE user_id = ? "
                           "ORDER BY updated_at DESC", (u["id"],)).fetchall()
    return [dict(r) for r in rows]


def own_conversation(con, cid, uid):
    row = con.execute("SELECT * FROM conversations WHERE id = ? AND user_id = ?", (cid, uid)).fetchone()
    if not row:
        raise HTTPException(404, "Conversa não encontrada.")
    return row


@app.post("/api/conversations")
def new_conversation(xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        cur = con.execute("INSERT INTO conversations (user_id, title, updated_at) VALUES (?, ?, ?)",
                          (u["id"], "Nova conversa", time.time()))
    return {"id": cur.lastrowid, "title": "Nova conversa"}


@app.get("/api/conversations/{cid}/messages")
def get_messages(cid: int, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    with db() as con:
        own_conversation(con, cid, u["id"])
        rows = con.execute("SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id",
                           (cid,)).fetchall()
    return [dict(r) for r in rows]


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


@app.post("/api/conversations/{cid}/chat")
def chat(cid: int, data: ChatIn, xenai_session: str | None = Cookie(None)):
    u = require_user(xenai_session)
    text = data.message.strip()
    if not text:
        raise HTTPException(400, "Mensagem vazia.")
    if len(text) > 4000:
        raise HTTPException(400, "Mensagem muito longa (máx. 4000 caracteres).")
    with db() as con:
        conv = own_conversation(con, cid, u["id"])
        con.execute("INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                    (cid, text, time.time()))
        if conv["title"] == "Nova conversa":
            title = text[:40] + ("…" if len(text) > 40 else "")
            con.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, cid))
        history = [dict(r) for r in con.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id", (cid,)).fetchall()]

    def gen():
        parts = []
        try:
            for piece in brain.stream(history):
                parts.append(piece)
                yield piece
        except Exception as e:  # noqa: BLE001
            err = f"\n\n[Erro ao gerar resposta: {e}]"
            parts.append(err)
            yield err
        finally:
            answer = "".join(parts).strip()
            if answer:
                with db() as con:
                    con.execute("INSERT INTO messages (conversation_id, role, content, created_at) "
                                "VALUES (?, 'assistant', ?, ?)", (cid, answer, time.time()))
                    con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})


@app.get("/api/health")
def health():
    return {"ok": True, "model_loaded": brain.model is not None}
