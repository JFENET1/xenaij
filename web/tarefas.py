"""
Tarefas da Xenai: o usuário marca algo para ela fazer sozinha num horário (uma vez, todo dia,
nos dias úteis ou toda semana). Na hora certa ela faz a tarefa (responde, pesquisa, lembra) e o
resultado aparece numa conversa própria da tarefa, com aviso no app.

Também entende pedidos escritos no chat, como:
  "me lembra amanhã às 8h de tomar remédio"
  "todo dia às 7:30 me manda uma frase motivacional"
  "me avisa sexta às 18h para pagar a conta"
"""
import datetime as dt
import re
import threading
import time
import unicodedata

REPETIR = {"nao": "Uma vez", "diario": "Todo dia", "uteis": "Dias úteis", "semanal": "Toda semana"}


def criar_tabela(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS tarefas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            titulo TEXT NOT NULL,
            prompt TEXT NOT NULL,
            proxima REAL,
            repetir TEXT NOT NULL DEFAULT 'nao',
            tz INTEGER NOT NULL DEFAULT 180,
            ativa INTEGER NOT NULL DEFAULT 1,
            conversation_id INTEGER,
            nova INTEGER NOT NULL DEFAULT 0,
            ultima REAL,
            criado REAL NOT NULL
        )""")


# ---------------- datas (tz = minutos que o navegador informa: UTC - hora local; Brasil = 180)

def local(ts, tz):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(minutes=tz)


def para_ts(d_local, tz):
    return (d_local + dt.timedelta(minutes=tz)).replace(tzinfo=dt.timezone.utc).timestamp()


def proxima_depois(ts, repetir, tz, agora=None):
    """Próxima execução depois de ts (sempre no futuro). None = não repete."""
    if repetir not in ("diario", "uteis", "semanal"):
        return None
    agora = agora or time.time()
    passo = 7 if repetir == "semanal" else 1
    d = local(ts, tz)
    while True:
        d += dt.timedelta(days=passo)
        if repetir == "uteis" and d.weekday() >= 5:
            continue
        if para_ts(d, tz) > agora:
            return para_ts(d, tz)


def descrever(ts, repetir, tz):
    if not ts:
        return "Concluída"
    d, hoje = local(ts, tz), local(time.time(), tz).date()
    hora = d.strftime("%H:%M")
    if repetir == "diario":
        return f"Todo dia às {hora}"
    if repetir == "uteis":
        return f"Dias úteis às {hora}"
    dia = ("hoje" if d.date() == hoje else "amanhã" if d.date() == hoje + dt.timedelta(days=1)
           else DIAS[d.weekday()] if d.date() < hoje + dt.timedelta(days=7) else d.strftime("%d/%m"))
    if repetir == "semanal":
        return f"Toda {DIAS[d.weekday()]} às {hora}" if d.weekday() < 5 else f"Todo {DIAS[d.weekday()]} às {hora}"
    return f"{dia.capitalize()} às {hora}"


DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


# ---------------- entender pedidos escritos no chat

def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


_GATILHO = re.compile(r"\b(me\s+)?(lembr\w*|avis\w*|alert\w*|notifi\w*)\b")
_RECORRENTE = re.compile(r"\b(todo dia|todos os dias|diariamente|toda manha|toda tarde|toda noite|todas as manhas|"
                         r"todas as noites|dias uteis|de segunda a sexta|toda semana|semanalmente|"
                         r"toda (segunda|terca|quarta|quinta|sexta)|todo (sabado|domingo))\b")
_ACAO = re.compile(r"\b(me )?(mand|envi|diga|diz|cont|d[aeê]|fal|escrev|faca|faz|resum|cri|pesquis|traga|sugir)\w*")
_HORA = re.compile(r"\b(?:as|a|ao|pelas|para as)?\s*(\d{1,2})(?:(?::|h)(\d{2}))?\s*(?:h\b|hrs?\b|horas?\b)?"
                   r"(?:\s*(da manha|da tarde|da noite|de manha|de tarde|de noite))?")
_DAQUI = re.compile(r"\b(?:daqui a|em)\s+(\d{1,3})\s*(min|minutos?|h|horas?)\b")
_DIA_SEMANA = re.compile(r"\b(?:n[ao]\s+|na proxima\s+|no proximo\s+|toda\s+|todo\s+)?"
                         r"(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira| feira)?\b")
_LIMPAR = [
    r"\b(por favor|pfv|pf)\b", r"\b(me\s+)?(lembr\w*|avis\w*|alert\w*|notifi\w*)\b", r"\bxenai\b",
    r"\b(daqui a|em)\s+\d{1,3}\s*(min|minutos?|h|horas?)\b",
    r"\b(depois de amanha|amanha|hoje( a noite| de manha| a tarde)?|meio[- ]dia|meia[- ]noite)\b",
    r"\b(todo dia|todos os dias|diariamente|toda manha|toda tarde|toda noite|todas as manhas|todas as noites|"
    r"dias uteis|de segunda a sexta|toda semana|semanalmente)\b", r"\b(nos|em|aos)\s+(?=\s|$)",
    r"\b(n[ao]\s+|na proxima\s+|no proximo\s+|toda\s+|todo\s+)?(segunda|terca|quarta|quinta|sexta|sabado|domingo)(-feira| feira)?\b",
    r"\b(as|a|ao|pelas|para as)?\s*\d{1,2}((:|h)\d{2})?\s*(h\b|hrs?\b|horas?\b)?(\s*(da manha|da tarde|da noite|de manha|de tarde|de noite))?",
]


def entender(texto, tz=180, agora=None):
    """Se o texto pede uma tarefa com horário, devolve {titulo, prompt, proxima, repetir}; senão None."""
    if not texto or len(texto) > 400:
        return None
    agora = agora or time.time()
    t = _sem_acento(texto.lower())
    lembrete = bool(_GATILHO.search(t))
    recorrente = _RECORRENTE.search(t)
    if not lembrete and not (recorrente and _ACAO.search(t)):
        return None

    base = local(agora, tz)
    repetir = "nao"
    if recorrente:
        r = recorrente.group(0)
        repetir = ("uteis" if ("uteis" in r or "segunda a sexta" in r) else
                   "semanal" if ("semana" in r or re.search(r"toda (segunda|terca|quarta|quinta|sexta)|todo (sabado|domingo)", r))
                   else "diario")

    m = _DAQUI.search(t)
    if m:
        n = int(m.group(1))
        quando = base + (dt.timedelta(minutes=n) if m.group(2).startswith("m") else dt.timedelta(hours=n))
    else:
        hora = minuto = None
        if re.search(r"\bmeio[- ]dia\b", t):
            hora, minuto = 12, 0
        elif re.search(r"\bmeia[- ]noite\b", t):
            hora, minuto = 0, 0
        else:
            for h in _HORA.finditer(t):
                txt = h.group(0)
                if not (re.search(r"\b(as|a|ao|pelas|para as)\s*\d", txt) or ":" in txt or re.search(r"\d\s*h", txt)
                        or h.group(3)):
                    continue      # um número solto (ex.: "3 copos") não é horário
                hh, mm = int(h.group(1)), int(h.group(2) or 0)
                if hh > 23 or mm > 59:
                    continue
                if h.group(3) and ("tarde" in h.group(3) or "noite" in h.group(3)) and hh < 12:
                    hh += 12
                hora, minuto = hh, mm
                break
        if hora is None:
            if re.search(r"\b(manha|de manha)\b", t):
                hora, minuto = 8, 0
            elif re.search(r"\b(tarde)\b", t):
                hora, minuto = 14, 0
            elif re.search(r"\b(noite)\b", t):
                hora, minuto = 20, 0
            elif lembrete and not recorrente and not re.search(r"\b(amanha|hoje|segunda|terca|quarta|quinta|sexta|sabado|domingo)\b", t):
                return None      # "lembra que eu gosto de azul" é memória, não tarefa
            else:
                hora, minuto = 9, 0
        quando = base.replace(hour=hora, minute=minuto, second=0, microsecond=0)
        ds = _DIA_SEMANA.search(t)
        if "depois de amanha" in t:
            quando += dt.timedelta(days=2)
        elif "amanha" in t and not re.search(r"\bamanha(s)?\b.*\b(toda|todo)\b", t) and "todas as manhas" not in t:
            quando += dt.timedelta(days=1)
        elif ds:
            alvo = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"].index(ds.group(1))
            dias = (alvo - quando.weekday()) % 7
            quando += dt.timedelta(days=dias)
        if quando <= base:
            quando += dt.timedelta(days=7 if repetir == "semanal" else 1)
        if repetir == "uteis":
            while quando.weekday() >= 5:
                quando += dt.timedelta(days=1)

    resto = t
    for rx in _LIMPAR:
        resto = re.sub(rx, " ", resto)
    resto = re.sub(r"^[\s,.:;-]*(de|que|para|pra|pro|sobre|a|o|e)\s+", "", re.sub(r"\s+", " ", resto).strip())
    resto = re.sub(r"\s+(de|que|para|pra)$", "", resto).strip(" ,.;:!?-")
    if len(resto) < 3:
        return None
    # usa o trecho do texto original (com acentos) quando der
    original = re.sub(r"\s+", " ", texto).strip()
    resto = re.sub(r"^me\s+", "", resto)
    titulo = resto[:1].upper() + resto[1:60]
    pos = _sem_acento(original.lower()).find(resto)
    if pos >= 0:
        titulo = original[pos:pos + len(resto)][:60]
        titulo = titulo[:1].upper() + titulo[1:]
    if lembrete and not _ACAO.match(resto):
        prompt = (f"Lembrete que o usuário pediu: \"{titulo}\". Escreva um lembrete curto, simpático e direto "
                  "para ele, em português.")
    else:
        prompt = titulo
    return {"titulo": titulo, "prompt": prompt, "proxima": para_ts(quando, tz), "repetir": repetir}


# ---------------- agendador

class Agendador:
    """Confere a cada 15 s se alguma tarefa chegou na hora e a executa."""

    def __init__(self, db, executar):
        self.db, self.executar = db, executar
        self.rodando = set()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(20)
        while True:
            try:
                with self.db() as con:
                    devidas = [dict(r) for r in con.execute(
                        "SELECT * FROM tarefas WHERE ativa = 1 AND proxima IS NOT NULL AND proxima <= ? ORDER BY proxima LIMIT 5",
                        (time.time(),))]
                for tarefa in devidas:
                    if tarefa["id"] not in self.rodando:
                        self.rodar(tarefa)
            except Exception as e:  # noqa: BLE001
                print("[tarefas]", repr(e))
            time.sleep(15)

    def rodar(self, tarefa, agora_manual=False):
        self.rodando.add(tarefa["id"])
        try:
            self.executar(tarefa)
        finally:
            self.rodando.discard(tarefa["id"])
            if not agora_manual:
                prox = proxima_depois(tarefa["proxima"], tarefa["repetir"], tarefa["tz"])
                with self.db() as con:
                    con.execute("UPDATE tarefas SET proxima = ?, ativa = ? WHERE id = ?",
                                (prox, 1 if prox else 0, tarefa["id"]))
