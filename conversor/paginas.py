"""Classificação das páginas: NATIVA ou ESCANEADA, os trechos de páginas seguidas do mesmo tipo
e o texto simples, último recurso quando o Docling não converte uma página."""

import re

import pypdfium2.raw as pdfium_c

from .config import (
    PAGINAS_POR_CHECKPOINT, MIN_CARACTERES_TEXTO, FRACAO_TEXTO_INVISIVEL, NATIVA, ESCANEADA,
    OBS_TEXTO, OBS_FALHOU, log,
)


TEXTO_INVISIVEL = getattr(pdfium_c, "FPDF_TEXTRENDERMODE_INVISIBLE", 3)


def classificar_pagina(pdf, indice):
    """
    NATIVA: tem texto visível -> usa o texto exato do PDF.
    ESCANEADA: quase sem texto, ou com texto majoritariamente invisível
               (camada de OCR que scanners colocam por baixo da imagem).
    """
    page = pdf[indice]
    try:
        textpage = page.get_textpage()
        try:
            texto = textpage.get_text_bounded() or ""
        finally:
            textpage.close()

        if len("".join(texto.split())) < MIN_CARACTERES_TEXTO:
            return ESCANEADA

        total = invisiveis = 0
        for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_TEXT,)):
            total += 1
            if pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw) == TEXTO_INVISIVEL:
                invisiveis += 1

        if total and invisiveis / total >= FRACAO_TEXTO_INVISIVEL:
            return ESCANEADA
        return NATIVA

    except Exception as e:
        log.warning(f"Falha ao classificar a página {indice + 1} ({e}); tratando como nativa.")
        return NATIVA
    finally:
        page.close()


def montar_unidades(paginas, tipos):
    """Páginas consecutivas do mesmo tipo, com no máximo PAGINAS_POR_CHECKPOINT páginas."""
    unidades = []
    for p in paginas:
        if (unidades and unidades[-1][0] == tipos[p]
                and len(unidades[-1][1]) < PAGINAS_POR_CHECKPOINT):
            unidades[-1][1].append(p)
        else:
            unidades.append((tipos[p], [p]))
    return unidades


def texto_simples(pdf, pag, tipo):
    """Último recurso quando o Docling não converte a página nem em modo seguro."""
    if tipo == NATIVA:
        page = pdf[pag - 1]
        try:
            textpage = page.get_textpage()
            try:
                texto = textpage.get_text_bounded() or ""
            finally:
                textpage.close()
        finally:
            page.close()
        texto = re.sub(r"\n{3,}", "\n\n", texto.replace("\r\n", "\n").replace("\r", "\n")).strip()
        if texto:
            return (f"<!-- página {pag}: texto simples, sem formatação "
                    f"(o Docling falhou nesta página) -->\n\n{texto}"), OBS_TEXTO
    return f"<!-- ERRO: página {pag} não convertida (o Docling falhou nesta página) -->", OBS_FALHOU
