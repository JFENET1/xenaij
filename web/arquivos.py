"""
Leitura de arquivos enviados pelo usuário: texto, código, PDF, Word e imagens (OCR).
"""
import io
import subprocess
import tempfile
from pathlib import Path

TEXTO = {".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".html", ".css", ".xml", ".yml", ".yaml",
         ".java", ".c", ".cpp", ".h", ".cs", ".php", ".rb", ".go", ".rs", ".sql", ".sh", ".log", ".ini"}
IMAGEM = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_BYTES = 15 * 1024 * 1024
MAX_CHARS = 12000


def tipo(nome: str) -> str:
    ext = Path(nome).suffix.lower()
    if ext in IMAGEM:
        return "imagem"
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext in TEXTO:
        return "texto"
    return "desconhecido"


def _ocr(dados: bytes) -> str:
    from PIL import Image
    img = Image.open(io.BytesIO(dados))
    img = img.convert("RGB")
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        img.save(f.name)
        r = subprocess.run(["tesseract", f.name, "stdout", "-l", "por+eng"],
                           capture_output=True, text=True, timeout=60)
    return r.stdout.strip()


def extrair_texto(nome: str, dados: bytes) -> tuple[str, str]:
    """Retorna (tipo, texto extraído)."""
    t = tipo(nome)
    if t == "texto":
        texto = dados.decode("utf-8", "ignore")
    elif t == "pdf":
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(dados))
        texto = "\n".join((p.extract_text() or "") for p in r.pages[:50])
    elif t == "docx":
        import docx
        d = docx.Document(io.BytesIO(dados))
        texto = "\n".join(p.text for p in d.paragraphs)
    elif t == "imagem":
        texto = _ocr(dados)
    else:
        try:
            texto = dados.decode("utf-8")
            t = "texto"
        except UnicodeDecodeError:
            raise ValueError("Tipo de arquivo não suportado. Envie texto, código, PDF, Word (.docx) ou imagem.")
    return t, texto[:MAX_CHARS]
