"""
Calculadora do modo Pensar: o modelo pequeno monta a conta certa mas às vezes erra o resultado.
Aqui pegamos as contas e equações que ela escreveu no raciocínio e resolvemos de verdade (sympy),
devolvendo resultados exatos para ela usar na resposta final.
"""
import re

_NUM = r"\d+(?:[.,]\d+)*"
# equação com uma letra (ex.: "2x + 1,00 = 1,10", "x + (x + 1,00) = 1,10")
_MAT = r"(?:[\d()+\-*/×÷·−]|[.,](?=\d)|[ \t]|(?<![A-Za-zÀ-ú])[a-z](?![A-Za-zÀ-ú]))"
_EQ = re.compile(rf"({_MAT}+=[ \t]*{_MAT}+)")
# conta simples (ex.: "3 × 12 = 37", "36 − 7")
_CONTA = re.compile(rf"((?:{_NUM}\s*[+\-−*/×÷x·]\s*)+{_NUM})(?:\s*=\s*({_NUM}))?")


def _numero_br(t):
    """'1.234,56' -> '1234.56'; '1,10' -> '1.10'; '0.5' fica."""
    def conv(m):
        s = m.group(0)
        if "," in s:
            return s.replace(".", "").replace(",", ".")
        return s
    return re.sub(_NUM, conv, t)


def _normalizar(t):
    t = t.replace("×", "*").replace("·", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    t = re.sub(r"r\$\s*", "", t, flags=re.I)
    t = _numero_br(t)
    t = re.sub(r"(\d)\s*([a-z(])", r"\1*\2", t, flags=re.I)        # 2x -> 2*x
    t = re.sub(r"\)\s*(\d|[a-z(])", r")*\1", t, flags=re.I)
    return t


def _fmt(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(f - round(f)) < 1e-9:
        return str(int(round(f)))
    return f"{f:.6f}".rstrip("0").rstrip(".").replace(".", ",")


def conferir(texto, maximo=6):
    """Devolve uma lista de frases com resultados exatos das contas/equações do texto."""
    try:
        import sympy
    except ImportError:
        return []
    saida, vistos = [], set()
    for linha in (texto or "").splitlines():
        # equações com incógnita
        for m in _EQ.finditer(linha):
            bruto = m.group(1).strip(" .,:;")
            if not re.search(r"\d", bruto):
                continue
            letras = set(re.findall(r"(?<![a-z])([a-z])(?![a-z])", bruto, re.I))
            if len(letras) != 1 or re.search(r"[a-z]{2,}", bruto, re.I) or len(bruto) > 80:
                continue
            letra = letras.pop()
            if re.fullmatch(rf"\s*{letra}\s*=\s*{_NUM}\s*", bruto):
                continue                                         # "x = 5" já é resultado, não equação
            try:
                esq, dir_ = _normalizar(bruto).split("=", 1)
                x = sympy.Symbol(letra)
                sol = sympy.solve(sympy.Eq(sympy.sympify(esq, locals={letra: x}), sympy.sympify(dir_, locals={letra: x})), x)
            except Exception:  # noqa: BLE001
                continue
            if len(sol) == 1 and bruto not in vistos:
                vistos.add(bruto)
                saida.append(f"{bruto} → {letra} = {_fmt(sol[0])}")
        # contas sem incógnita (confere se o resultado escrito está certo)
        for m in _CONTA.finditer(linha):
            expr, escrito = m.group(1), m.group(2)
            if expr in vistos or not re.search(r"[+\-−*/×÷·]|\dx\d|\d x \d", expr):
                continue
            try:
                valor = sympy.sympify(_normalizar(expr.replace(" x ", " * ")).replace("x", "*"))
                valor = float(valor)
            except Exception:  # noqa: BLE001
                continue
            vistos.add(expr)
            if escrito is not None:
                try:
                    certo = abs(float(_numero_br(escrito)) - valor) < 1e-6
                except ValueError:
                    certo = True
                if not certo:
                    saida.append(f"{expr.strip()} = {_fmt(valor)} (e não {escrito})")
            elif len(saida) < maximo:
                saida.append(f"{expr.strip()} = {_fmt(valor)}")
        if len(saida) >= maximo:
            break
    return saida[:maximo]
