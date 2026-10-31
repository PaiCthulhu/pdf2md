"""Processamento de um PDF: classificação das páginas, conversão e montagem do Markdown final."""

import time
from pathlib import Path
from types import SimpleNamespace

from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
import pypdfium2 as pdfium

from . import config
from .config import (
    NIVEIS_PELOS_MARCADORES, RECUPERAR_TEXTO_DAS_FIGURAS, AJUSTAR_TABELAS, NORMALIZAR_CARACTERES, NATIVA,
    ESCANEADA,
    MODOS_CLI, NIVEL_NORMAL, NIVEL_ALTERNATIVO, log,
)
from .util import resumir_intervalos, parse_paginas, nome_seguro, nome_saida, separador_md
from .paginas import classificar_pagina, montar_unidades
from .progresso import (
    arquivos_unidade, unidade_pronta, configuracao_atual, limpar_cache, preparar_cache,
)
from .conversao import converter_tipo
from .qualidade import relatorio_qualidade
from .montagem.figuras import recuperar_texto_das_figuras
from .montagem.tabelas import ajustar_tabelas
from .montagem.caracteres import normalizar_caracteres
from .montagem.titulos import ajustar_titulos


def perguntar_modo():
    print("\n--- 🔍 TIPO DAS PÁGINAS ---")
    print("  [1] Automático, página a página (recomendado)")
    print("  [2] Tratar tudo como PDF nativo (texto digital)")
    print("  [3] Tratar tudo como escaneado (OCR forçado em tudo)")
    escolha = input("\n👉 Opção [1]: ").strip()
    return {"2": NATIVA, "3": ESCANEADA}.get(escolha, "auto")


def processar_pdf(caminho_pdf, opcoes, vigia, prefixo="", interativo=False):
    caminho_pdf = Path(caminho_pdf)
    nome_base = caminho_pdf.stem
    pasta_saida = Path(opcoes.saida) if opcoes.saida else caminho_pdf.parent
    pasta_saida.mkdir(parents=True, exist_ok=True)

    pdf = pdfium.PdfDocument(str(caminho_pdf))
    try:
        total = len(pdf)
        print(f"\n📄 {prefixo}'{caminho_pdf.name}' — {total} página(s)")

        if interativo:
            print("\n--- 📄 SELEÇÃO DE PÁGINAS ---")
            print("Exemplos: 'todas', '406', '10-20', '1, 5, 10-15'")
            paginas = parse_paginas(input("\n👉 Páginas: "), total)
            modo = perguntar_modo()
        else:
            paginas = parse_paginas(opcoes.paginas, total)
            modo = MODOS_CLI[opcoes.modo]

        if not paginas:
            print("❌ Nenhuma página válida selecionada. Pulando.")
            return

        seguro = nome_seguro(nome_base)
        ctx = SimpleNamespace(
            pdf=pdf, caminho_pdf=caminho_pdf.resolve(), nome_base=nome_base, prefixo=prefixo,
            pasta_cache=pasta_saida / f"{seguro}_docling",
            pasta_unidades=(pasta_saida / f"{seguro}_docling" / "unidades").resolve(),
            pasta_imgs=(pasta_saida / f"{seguro}_imagens").resolve(),
            nivel_base=NIVEL_ALTERNATIVO if opcoes.leitor_alternativo else NIVEL_NORMAL,
            paginas_problema=0, falhas_seguidas=0,
        )
        preparar_cache(ctx, configuracao_atual(caminho_pdf), opcoes.recomecar)
        tempo_inicio = time.time()

        # [1/3] Classificação
        print(f"🔍 [1/3] Classificando {len(paginas)} página(s)...")
        if modo == "auto":
            tipos = {p: classificar_pagina(pdf, p - 1)
                     for p in tqdm(paginas, desc="Analisando", unit="pág",
                                   leave=False, dynamic_ncols=True)}
        else:
            tipos = {p: modo for p in paginas}

        nativas = [p for p in paginas if tipos[p] == NATIVA]
        escaneadas = [p for p in paginas if tipos[p] == ESCANEADA]
        print(f"   Nativas    ({len(nativas)}): {resumir_intervalos(nativas)}")
        print(f"   Escaneadas ({len(escaneadas)}): {resumir_intervalos(escaneadas)}")

        unidades = montar_unidades(paginas, tipos)
        feitas = sum(len(p) for t, p in unidades if unidade_pronta(ctx, t, p))

        if feitas and interativo:
            r = input(f"\n♻️  Há {feitas} página(s) já convertidas. "
                      f"[Enter] continuar de onde parou / [r] recomeçar: ").strip().lower()
            if r == "r":
                limpar_cache(ctx)
                ctx.pasta_unidades.mkdir(parents=True, exist_ok=True)
                feitas = 0
        elif feitas:
            print(f"♻️  Retomando: {feitas} de {len(paginas)} página(s) já convertidas.")

        # [2/3] Conversão: nativas primeiro, depois escaneadas (um conjunto de modelos por vez)
        if feitas < len(paginas):
            vigia.mostrar_gpu()
        print(f"🔥 [2/3] Convertendo {len(paginas) - feitas} página(s)...")
        formato = ("{desc}{percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} pág "
                   "[{elapsed}<{remaining}, {rate_fmt}{postfix}]")
        with logging_redirect_tqdm(), tqdm(total=len(paginas), initial=feitas, unit="pág",
                                           bar_format=formato, dynamic_ncols=True) as barra:
            for tipo in (NATIVA, ESCANEADA):
                pendentes = [p for t, p in unidades
                             if t == tipo and not unidade_pronta(ctx, t, p)]
                if pendentes:
                    converter_tipo(vigia, tipo, pendentes, ctx, barra)
            barra.set_description(f"{prefixo}Concluído")
            barra.set_postfix_str("")
    finally:
        pdf.close()

    # [3/3] Montagem do Markdown final a partir das unidades salvas
    output_md = pasta_saida / nome_saida(nome_base, paginas, total)
    print(f"💾 [3/3] Salvando em '{output_md}'...")
    partes = []
    for tipo, pags in unidades:
        arq = arquivos_unidade(ctx, tipo, pags).md
        if arq.exists():
            partes.append(arq.read_text(encoding="utf-8").strip())
        else:
            partes.append(f"<!-- ERRO: páginas {resumir_intervalos(pags)} não convertidas -->")
    if RECUPERAR_TEXTO_DAS_FIGURAS:
        try:
            partes = recuperar_texto_das_figuras(ctx, unidades, partes)
        except Exception as e:
            ctx.itens = None  # os títulos voltam a ler os itens sem o texto das figuras
            log.warning(f"Texto de dentro das figuras não recuperado ({type(e).__name__}: {e}); "
                        f"fica de fora, como o Docling gerou.")
    # Depois das figuras, que acham o ponto de corte no .md do Docling; antes dos caracteres, que
    # devolvem os traços e tiram os invisíveis do texto refeito das células
    if AJUSTAR_TABELAS:
        try:
            partes = ajustar_tabelas(ctx, unidades, partes)
        except Exception as e:
            log.warning(f"Tabelas não ajustadas ({type(e).__name__}: {e}); ficam como o Docling gerou.")
    # Antes dos títulos: o título e o destino do link saem sem os invisíveis e com os traços
    if NORMALIZAR_CARACTERES:
        try:
            partes = normalizar_caracteres(ctx, unidades, partes)
        except Exception as e:
            log.warning(f"Caracteres e traços não normalizados ({type(e).__name__}: {e}); "
                        f"ficam como o Docling gerou.")
    if NIVEIS_PELOS_MARCADORES or config.LINKS_NO_SUMARIO:
        try:
            partes = ajustar_titulos(ctx, unidades, partes)
        except Exception as e:
            log.warning(f"Títulos não ajustados ({type(e).__name__}: {e}); "
                        f"ficam como o Docling gerou, sem links no sumário.")
    output_md.write_text(separador_md().join(partes) + "\n", encoding="utf-8")

    relatorio_qualidade(unidades, ctx, pasta_saida / f"{nome_base}_qualidade.csv")

    print(f"\n✅ Concluído em {time.time() - tempo_inicio:.1f}s")
    print(f"📄 Markdown: {output_md}")
    if config.SALVAR_FIGURAS and ctx.pasta_imgs.exists():
        print(f"🖼️  Figuras:  {ctx.pasta_imgs}")
    print(f"🗂️  JSON e progresso: {ctx.pasta_unidades}")
