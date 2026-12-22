"""
Filtro de privacidade da Xenai.

Remove dados pessoais de textos: e-mails, telefones, IPs (v4 e v6), CPF, CNPJ,
números de cartão e outras sequências longas de dígitos.

Usado em dois lugares:
  1. antes de guardar qualquer texto no "Aprender comigo";
  2. em TODAS as respostas da Xenai, para ela nunca mostrar esses dados.
"""
import re

_REGRAS = [
    # e-mails
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[e-mail removido]"),
    # IPv6 (pelo menos 3 grupos hexadecimais separados por ':')
    (re.compile(r"(?<![\w:])(?=[0-9a-fA-F:]*::|(?:[0-9a-fA-F]{1,4}:){3})"
                r"[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7}(?![\w:])"), "[IP removido]"),
    # IPv4
    (re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"), "[IP removido]"),
    # CNPJ 00.000.000/0000-00
    (re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b"), "[documento removido]"),
    # CPF 000.000.000-00
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-?\d{2}\b"), "[documento removido]"),
    # cartões (13 a 19 dígitos em grupos)
    (re.compile(r"\b(?:\d{4}[ -]){3}\d{1,7}\b"), "[número removido]"),
    # telefones: +55 (11) 91234-5678, (11) 1234-5678, 11 912345678, 91234-5678...
    (re.compile(r"(?<![\w.])(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,3}\)[\s.-]?|\d{2,3}[\s.-])?9?\d{4}[\s.-]?\d{4}(?![\w])"),
     "[número removido]"),
    # qualquer sequência de 10 ou mais dígitos seguidos
    (re.compile(r"\d{10,}"), "[número removido]"),
]


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\uFE0F\u200D]")


def remover_dados_pessoais(texto: str) -> str:
    for padrao, troca in _REGRAS:
        texto = padrao.sub(troca, texto)
    return texto


def remover_emojis(texto: str) -> str:
    return _EMOJI.sub("", texto)


class FiltroStream:
    """Aplica o filtro num texto que chega aos pedaços (streaming).

    Guarda os últimos caracteres até ter certeza de que não fazem parte
    de um número/IP/e-mail que ainda está sendo escrito.
    """

    RESERVA = 48

    def __init__(self):
        self.bruto = ""
        self.enviado = ""

    def _emitir(self, limpo):
        if limpo.startswith(self.enviado):
            novo = limpo[len(self.enviado):]
            self.enviado = limpo
            return novo
        return ""

    def adicionar(self, pedaco: str) -> str:
        self.bruto += pedaco
        limpo = remover_emojis(remover_dados_pessoais(self.bruto))
        corte = max(0, len(limpo) - self.RESERVA)
        # não corta no meio de uma palavra
        while corte > 0 and not limpo[corte - 1].isspace():
            corte -= 1
        return self._emitir(limpo[:corte]) if corte > len(self.enviado) else ""

    def finalizar(self) -> str:
        return self._emitir(remover_emojis(remover_dados_pessoais(self.bruto)))

    @property
    def texto(self):
        return remover_emojis(remover_dados_pessoais(self.bruto))


if __name__ == "__main__":
    exemplos = [
        "Meu zap é (11) 91234-5678 e meu e-mail joao.silva@gmail.com",
        "O IP do servidor é 192.168.0.10 e o IPv6 2001:db8::ff00:42:8329",
        "CPF 123.456.789-09, CNPJ 12.345.678/0001-90, cartão 4111 1111 1111 1111",
        "Liga no +55 21 98765 4321 ou 2134567890",
        "O Brasil tem 213 milhões de habitantes e foi descoberto em 1500.",
    ]
    for e in exemplos:
        print(remover_dados_pessoais(e))
