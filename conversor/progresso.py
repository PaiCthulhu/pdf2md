"""Cache e retomada: os arquivos de cada trecho em <nome>_docling/unidades/ e o manifesto com a
configuração que gerou o progresso salvo."""

import json
import os
import shutil
from types import SimpleNamespace

from . import config
from .config import (
    IDIOMAS_OCR, IMAGES_SCALE, MIN_CARACTERES_TEXTO, FRACAO_TEXTO_INVISIVEL, FORMULAS_EM_LATEX,
    BLOCOS_DE_CODIGO, MARCAR_QUEBRA_DE_PAGINA, VERSAO_CACHE, TENTATIVAS_TOTAIS, OBS_TEXTO,
    OBS_FALHOU,
)
from .util import gravar_atomico, id_unidade


def arquivos_unidade(ctx, tipo, pags):
    base = ctx.pasta_unidades / id_unidade(tipo, pags)
    return SimpleNamespace(
        md=base.with_name(base.name + ".md"),           # existe = unidade concluída
        qualidade=base.with_name(base.name + ".qualidade.json"),
        json=base.with_name(base.name + ".json"),       # DoclingDocument completo
    )


def unidade_pronta(ctx, tipo, pags):
    """
    Pronta = o .md existe. Exceção: páginas que ficaram só com texto simples ou
    falharam numa versão do script com menos tentativas são refeitas.
    """
    arq = arquivos_unidade(ctx, tipo, pags)
    if not arq.md.exists():
        return False
    try:
        qualidade = json.loads(arq.qualidade.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    for dados in qualidade.values():
        if (dados.get("obs") in (OBS_TEXTO, OBS_FALHOU)
                and dados.get("tentativas", 0) < TENTATIVAS_TOTAIS):
            return False
    return True


def configuracao_atual(caminho_pdf):
    st = os.stat(caminho_pdf)
    return {
        "versao": VERSAO_CACHE,
        "pdf_tamanho": st.st_size,
        "pdf_modificado": int(st.st_mtime),
        "ocr": IDIOMAS_OCR,
        "escala": IMAGES_SCALE,
        "formulas": FORMULAS_EM_LATEX,
        "codigo": BLOCOS_DE_CODIGO,
        "figuras": config.SALVAR_FIGURAS,
        "quebra_pagina": MARCAR_QUEBRA_DE_PAGINA,
        "invisivel": FRACAO_TEXTO_INVISIVEL,
        "min_caracteres": MIN_CARACTERES_TEXTO,
    }


def limpar_cache(ctx):
    shutil.rmtree(ctx.pasta_unidades, ignore_errors=True)
    shutil.rmtree(ctx.pasta_imgs, ignore_errors=True)


def preparar_cache(ctx, cfg, recomecar):
    manifesto = ctx.pasta_cache / "manifesto.json"
    antigo = None
    if manifesto.exists():
        try:
            antigo = json.loads(manifesto.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            antigo = None

    if recomecar:
        limpar_cache(ctx)
    elif antigo is not None and antigo != cfg:
        print("♻️  O PDF ou as configurações mudaram desde a última execução — recomeçando do zero.")
        limpar_cache(ctx)

    ctx.pasta_unidades.mkdir(parents=True, exist_ok=True)
    gravar_atomico(manifesto, json.dumps(cfg, indent=2))
