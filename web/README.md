# Xenai Web

Site da Xenai: cadastro, login, conversas salvas e chat com streaming, no estilo do ChatGPT.

- **Backend:** FastAPI (`app.py`) + SQLite (`xenai.db`). Senhas com hash scrypt e sessão em cookie `httpOnly`.
- **Frontend:** HTML/CSS/JS puro em `static/`, sem etapa de build.
  - `login.html`: entrar / cadastrar
  - `chat.html` + `chat.js`: chat com barra lateral de conversas, renomear/apagar, respostas em tempo real
- **Modelo:** a Xenai (Qwen2.5-1.5B-Instruct com ajuste fino LoRA), em `../qwen/xenai-chat`.

## Instalação automática (servidor Ubuntu/Debian + Tailscale)

```bash
curl -fsSL -o instalar.sh https://raw.githubusercontent.com/JFENET1/xenaij/claude/xenai-projeto/deploy/instalar.sh
bash instalar.sh
```

O script:
1. instala Python e as dependências;
2. monta o modelo (baixa o Qwen original e aplica o ajuste da Xenai);
3. cria o serviço `xenai`, que liga sozinho com o servidor;
4. instala o Tailscale e publica o site com HTTPS na sua rede Tailscale.

Na primeira vez, o Tailscale mostra um link: abra no navegador para conectar o servidor à sua conta.

Para deixar o site **aberto na internet** para qualquer pessoa (Tailscale Funnel), rode:

```bash
XENAI_PUBLICO=1 bash instalar.sh
```

## Rodar manualmente

```bash
pip install -r requirements.txt
cd ../qwen && python montar_modelo.py && cd ../web
XENAI_MODEL=../qwen/xenai-chat uvicorn app:app --host 0.0.0.0 --port 8000
```

Depois abra http://localhost:8000.

## Comandos úteis no servidor

```bash
sudo systemctl status xenai      # ver se está rodando
sudo journalctl -u xenai -f      # ver os logs
sudo systemctl restart xenai     # reiniciar
sudo tailscale serve status      # ver o endereço do site
```

## Requisitos

- **RAM:** pelo menos 8 GB.
- **CPU:** com 4 núcleos, a resposta sai a uns poucos tokens por segundo, aparecendo aos poucos na tela. Com GPU NVIDIA fica bem mais rápido.
