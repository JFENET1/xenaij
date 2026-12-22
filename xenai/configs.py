"""Configurações prontas da Xenai."""
from .model import XenaiConfig

CONFIGS = {
    # Versão completa: ~393M parâmetros. Feita para GPU (A100 / H100).
    "xenai-400m": dict(
        model=XenaiConfig(vocab_size=32768, block_size=1024, n_layer=28, n_head=16,
                          n_embd=1024, mlp_hidden=2816),
        train=dict(
            micro_batch=16,            # sequências por passo na GPU (reduza se faltar memória)
            batch_tokens=524_288,      # ~0,5M tokens por atualização (via acumulação de gradiente)
            lr=3e-4, min_lr=3e-5, warmup_steps=200, weight_decay=0.1,
            eval_interval=100, eval_iters=40, save_interval=200,
        ),
    ),
    # Versão pequena para provar que tudo funciona em CPU.
    "xenai-mini": dict(
        model=XenaiConfig(vocab_size=8192, block_size=256, n_layer=6, n_head=6,
                          n_embd=384, mlp_hidden=1024),
        train=dict(
            micro_batch=16,
            batch_tokens=16_384,
            lr=1e-3, min_lr=1e-4, warmup_steps=50, weight_decay=0.1,
            eval_interval=50, eval_iters=10, save_interval=50,
        ),
    ),
}
