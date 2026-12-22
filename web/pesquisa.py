"""
Pesquisa automática da Xenai: DuckDuckGo (resultados da web) + Wikipédia em português.
"""
import html
import json
import re
import urllib.parse
import urllib.request

UA = "XenaiBot/1.0 (assistente de IA em portugues; uso educacional)"
TIMEOUT = 12

# Quando a mensagem tem cara de precisar de informação atual/da internet
GATILHOS = re.compile(
    r"\b(pesquis\w*|procur\w*|busc\w*|googl\w*|not[íi]cias?|hoje|agora|atual\w*|recente\w*|"
    r"[úu]ltim[oa]s?|202[4-9]|quem (?:é|e|foi|ganhou|venceu)(?!\s+(?:voc[êe]|vc|tu)\b)|o que (?:é|e|foi|aconteceu)|"
    r"pre[çc]o|cota[çc][ãa]o|d[óo]lar|euro|bitcoin|placar|resultado|lan[çc]amento|elei[çc][ãa]o|"
    r"quando (?:é|foi|vai)|onde fica|clima|previs[ãa]o)\b",
    re.IGNORECASE)


def precisa_pesquisar(texto: str) -> bool:
    return bool(GATILHOS.search(texto))


def _get(url, data=None, tentativas=3):
    import time
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            if i == tentativas - 1:
                raise
            time.sleep(1.5 * (i + 1))


def _limpar(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def duckduckgo(consulta, n=5):
    body = urllib.parse.urlencode({"q": consulta, "kl": "br-pt"}).encode()
    page = _get("https://html.duckduckgo.com/html/", data=body)
    resultados = []
    blocos = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)',
                        page, re.S)
    for href, titulo, resto in blocos:
        m = re.search(r"uddg=([^&]+)", href)
        url = urllib.parse.unquote(m.group(1)) if m else href
        if "duckduckgo.com/y.js" in url:  # anúncio
            continue
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', resto, re.S)
        resultados.append({"titulo": _limpar(titulo), "url": url, "resumo": _limpar(sn.group(1)) if sn else ""})
        if len(resultados) >= n:
            break
    return resultados


def wikipedia(consulta):
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": consulta,
                                "format": "json", "srlimit": 1})
    data = json.loads(_get(f"https://pt.wikipedia.org/w/api.php?{q}"))
    hits = data.get("query", {}).get("search", [])
    if not hits:
        return None
    titulo = hits[0]["title"]
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                "titles": titulo, "format": "json", "redirects": 1})
    pages = json.loads(_get(f"https://pt.wikipedia.org/w/api.php?{q}"))["query"]["pages"]
    texto = next(iter(pages.values())).get("extract", "")
    url = "https://pt.wikipedia.org/wiki/" + urllib.parse.quote(titulo.replace(" ", "_"))
    return {"titulo": titulo, "url": url, "resumo": texto[:1500]}


def pesquisar(consulta):
    """Retorna (contexto_para_o_modelo, lista_de_fontes)."""
    fontes, partes = [], []
    try:
        w = wikipedia(consulta)
        if w and w["resumo"]:
            fontes.append(w)
            partes.append(f"[Wikipédia: {w['titulo']}]\n{w['resumo']}")
    except Exception as e:  # noqa: BLE001
        print("wikipedia falhou:", e)
    try:
        for r in duckduckgo(consulta):
            fontes.append(r)
            partes.append(f"[{r['titulo']}] {r['resumo']}")
    except Exception as e:  # noqa: BLE001
        print("duckduckgo falhou:", e)
    return "\n\n".join(partes), fontes


if __name__ == "__main__":
    import sys
    ctx, fontes = pesquisar(" ".join(sys.argv[1:]) or "Santos Dumont")
    print(ctx[:1500])
    print([f["url"] for f in fontes])
