"""Remonta o Markdown de um PDF já convertido com o texto de dentro das figuras, os caracteres e
traços, os níveis dos títulos e os links do sumário, sem GPU.

Serve para iterar nas etapas da montagem (conversor/montagem/: figuras, caracteres, títulos e
sumário) sem rodar o conversor (que sobe o Docling na GPU mesmo sem ter
nada para converter). Só lê o PDF e a pasta _docling; grava apenas o .md de saída. Os links
seguem PDF2MD_LINKS_SUMARIO (0, 1, 2). O teste_regressao.py usa a função remontar.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/remontar_titulos.py <pasta do script> <pdf> <pasta _docling> <md de saída>
"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace


def remontar(caminho_pdf, pasta_cache):
    """Texto do .md final, montado como em processar_pdf, a partir do progresso salvo.
    A pasta do script já tem de estar no sys.path."""
    import pypdfium2 as pdfium
    from conversor.config import RECUPERAR_TEXTO_DAS_FIGURAS, AJUSTAR_TABELAS, NORMALIZAR_CARACTERES
    from conversor.montagem.caracteres import normalizar_caracteres
    from conversor.montagem.figuras import recuperar_texto_das_figuras
    from conversor.montagem.tabelas import ajustar_tabelas
    from conversor.montagem.titulos import ajustar_titulos
    from conversor.paginas import classificar_pagina, montar_unidades
    from conversor.progresso import arquivos_unidade
    from conversor.util import resumir_intervalos, separador_md

    # Mesma divisão em trechos da conversão (modo automático, todas as páginas)
    pdf = pdfium.PdfDocument(str(caminho_pdf))
    paginas = list(range(1, len(pdf) + 1))
    tipos = {p: classificar_pagina(pdf, p - 1) for p in paginas}
    pdf.close()
    unidades = montar_unidades(paginas, tipos)

    ctx = SimpleNamespace(caminho_pdf=Path(caminho_pdf).resolve(),
                          pasta_unidades=(Path(pasta_cache) / "unidades").resolve())
    partes = []
    for tipo, pags in unidades:
        arq = arquivos_unidade(ctx, tipo, pags).md
        if arq.exists():
            partes.append(arq.read_text(encoding="utf-8").strip())
        else:
            partes.append(f"<!-- ERRO: páginas {resumir_intervalos(pags)} não convertidas -->")

    if RECUPERAR_TEXTO_DAS_FIGURAS:  # mesma ordem da montagem em processar_pdf
        partes = recuperar_texto_das_figuras(ctx, unidades, partes)
    if AJUSTAR_TABELAS:
        partes = ajustar_tabelas(ctx, unidades, partes)
    if NORMALIZAR_CARACTERES:
        partes = normalizar_caracteres(ctx, unidades, partes)
    novas = ajustar_titulos(ctx, unidades, partes)
    return separador_md().join(novas) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    from conversor import config  # noqa: E402
    from conversor.entrada import ler_variavel  # noqa: E402

    caminho_pdf, pasta_cache, destino = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    # O -I ignora só as variáveis PYTHON*; a do conversor chega normalmente
    links = ler_variavel(config.VARIAVEL_LINKS, ("0", "1", "2"))
    if links is not None:
        config.LINKS_NO_SUMARIO = int(links)

    inicio = time.time()
    texto = remontar(caminho_pdf, pasta_cache)
    print(f"⏱️  Classificação, texto das figuras, tabelas, caracteres, títulos e links: {time.time() - inicio:.1f}s")
    destino.write_text(texto, encoding="utf-8")
    print(f"📄 {destino}")
