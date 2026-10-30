"""Conversão com isolamento de páginas problemáticas: se o Docling cair, travar ou falhar, o
trecho é dividido ao meio até achar a página culpada, que passa pelos níveis de tentativa."""

import json

from .config import (
    NATIVA, NIVEL_NORMAL, NIVEL_ALTERNATIVO, NIVEL_SEGURO, TENTATIVAS_TOTAIS, TROCAR_LEITOR_APOS,
    ABORTAR_APOS_FALHAS_SEGUIDAS, OBS_TEXTO, ROTULO_NIVEL,
)
from .util import resumir_intervalos, separador_md, gravar_atomico
from .vigia import DoclingCaiu
from .paginas import texto_simples
from .progresso import arquivos_unidade


def converter_trecho(vigia, ctx, tipo, pags, barra, nivel=NIVEL_NORMAL, avisar=True):
    """
    Converte as páginas no processo do Docling. Se ele cair, travar ou falhar,
    divide o trecho ao meio até achar a página culpada. Essa página é refeita com
    o leitor de PDF alternativo, depois em modo seguro e, por último, vira o
    texto simples do PDF.
    Retorna (lista de markdowns na ordem, {pagina: qualidade}).
    """
    rotulo = "nativas" if tipo == NATIVA else "escaneadas"
    barra.set_description(f"{ctx.prefixo}Convertendo {rotulo}")
    barra.set_postfix_str(f"pág. {resumir_intervalos(pags)}{ROTULO_NIVEL[nivel]}", refresh=True)
    try:
        r = vigia.converter(pdf=str(ctx.caminho_pdf), tipo=tipo, pags=pags, nivel=nivel,
                            pasta_unidades=str(ctx.pasta_unidades), pasta_imgs=str(ctx.pasta_imgs),
                            nome_base=ctx.nome_base)
        if r[0] == "ok":
            ctx.falhas_seguidas = 0
            barra.update(len(pags))
            return [r[1]], r[2]
        # Uma exceção pode deixar a GPU inutilizável até o processo morrer (ex.: erro de
        # CUDA), e aí toda página seguinte falharia. Processo novo para a próxima tentativa.
        motivo = r[1]
        barra.set_description(f"{ctx.prefixo}Reiniciando o Docling")
        vigia.reiniciar()
    except DoclingCaiu as e:
        motivo = f"o Docling caiu: {e}"
        vigia.registrar_queda(ctx.caminho_pdf.name, pags, str(e))
        barra.set_description(f"{ctx.prefixo}Reiniciando o Docling")
        vigia.reiniciar()

    if len(pags) > 1:
        if avisar:
            barra.write(f"   ⚠️  Páginas {resumir_intervalos(pags)}: {motivo} — "
                        f"isolando a página problemática")
        meio = len(pags) // 2
        md_a, q_a = converter_trecho(vigia, ctx, tipo, pags[:meio], barra, nivel, avisar=False)
        md_b, q_b = converter_trecho(vigia, ctx, tipo, pags[meio:], barra, nivel, avisar=False)
        return md_a + md_b, {**q_a, **q_b}

    pag = pags[0]
    if nivel == NIVEL_NORMAL:
        ctx.paginas_problema += 1
        barra.write(f"   🔁 Página {pag}: {motivo} — tentando com o leitor de PDF alternativo")
        return converter_trecho(vigia, ctx, tipo, pags, barra, NIVEL_ALTERNATIVO, avisar=False)
    if nivel == NIVEL_ALTERNATIVO:
        barra.write(f"   🛟 Página {pag}: {motivo} — tentando em modo seguro")
        return converter_trecho(vigia, ctx, tipo, pags, barra, NIVEL_SEGURO, avisar=False)

    texto, obs = texto_simples(ctx.pdf, pag, tipo)
    barra.write(f"   ❌ Página {pag}: falhou também em modo seguro — "
                f"{'usando o texto simples do PDF' if obs == OBS_TEXTO else 'página marcada como erro'}")
    barra.update(1)
    ctx.falhas_seguidas += 1
    if ABORTAR_APOS_FALHAS_SEGUIDAS and ctx.falhas_seguidas >= ABORTAR_APOS_FALHAS_SEGUIDAS:
        raise RuntimeError(
            f"{ctx.falhas_seguidas} páginas seguidas falharam em todas as tentativas — parece "
            f"problema geral (internet no 1º download dos modelos, GPU, disco), não do PDF. "
            f"O trecho atual não foi gravado; resolva e rode de novo. Se o PDF tiver mesmo "
            f"tantas páginas quebradas, use ABORTAR_APOS_FALHAS_SEGUIDAS = 0.")
    return [texto], {pag: {"obs": obs, "tentativas": TENTATIVAS_TOTAIS}}


def converter_tipo(vigia, tipo, pendentes, ctx, barra):
    for pags in pendentes:
        if (ctx.nivel_base == NIVEL_NORMAL and TROCAR_LEITOR_APOS
                and ctx.paginas_problema >= TROCAR_LEITOR_APOS):
            ctx.nivel_base = NIVEL_ALTERNATIVO
            barra.write(f"   🔁 O leitor padrão caiu em {ctx.paginas_problema} páginas deste PDF — "
                        f"usando o leitor alternativo no restante")
        mds, qualidade = converter_trecho(vigia, ctx, tipo, pags, barra, ctx.nivel_base)
        arq = arquivos_unidade(ctx, tipo, pags)
        gravar_atomico(arq.qualidade, json.dumps({str(k): v for k, v in qualidade.items()}))
        gravar_atomico(arq.md, separador_md().join(m.strip() for m in mds))  # marca como pronta
