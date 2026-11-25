"""
Conversor PDF -> Markdown com Docling, otimizado para máxima precisão
em documentos mistos (páginas nativas + páginas escaneadas), em inglês.

Ajustado para: Ryzen 7 5700X (8 núcleos), 32 GB RAM, RTX 4060 Ti (8 ou 16 GB).

Recursos
  - Detecção página a página: NATIVA (texto digital) ou ESCANEADA (sem texto,
    ou com camada de OCR invisível). Só as escaneadas levam OCR forçado.
  - Retomada: cada trecho convertido fica salvo em <nome>_docling/. Se a
    conversão for interrompida, basta rodar de novo que ela continua de onde parou.
  - Isolamento: o Docling roda num processo separado. Se uma página derrubar o
    Docling (crash nativo, sem mensagem de erro), o script reinicia o processo,
    isola a página culpada e a converte em modo seguro.
  - Figuras extraídas como PNG em <nome>_imagens/ e referenciadas no Markdown.
  - Prosa e títulos que o Docling deixa dentro da caixa de uma figura voltam ao
    lugar deles no Markdown (conversor/montagem/figuras.py).
  - Tabelas como no livro: célula mesclada uma vez só, cabeçalho de várias linhas em
    várias linhas, células refeitas pelo texto do PDF quando o Docling as encheu errado,
    juntou duas colunas, partiu uma linha ou pôs a tabela inteira numa célula só, bloco de
    estatística marcado como tabela convertido em texto e alerta ⚠️ na tabela que precisa
    de revisão (conversor/montagem/tabelas.py).
  - Sem os caracteres invisíveis da extração (soft hyphen, U+0008) e com os traços do
    PDF: travessão, e o hífen que o Docling engolia na quebra de linha
    (conversor/montagem/caracteres.py).
  - Títulos no nível do sumário (marcadores) do PDF, quando houver: capítulo "#",
    seção "##", e assim por diante (conversor/montagem/titulos.py).
  - Links nas entradas da página de sumário do livro para os títulos do .md, com
    PDF2MD_LINKS_SUMARIO = 1 (Obsidian) ou 2 (GitHub/VS Code)
    (conversor/montagem/sumario.py).
  - Relatório de qualidade por página (<nome>_qualidade.csv).
  - JSON do Docling (estrutura completa, sem perdas) em <nome>_docling/unidades/.
  - Modo em lote pela linha de comando.

Uso
  python pdf2md.py                        # interativo
  python pdf2md.py arquivo.pdf            # um arquivo, todas as páginas
  python pdf2md.py pasta/ outra.pdf       # vários PDFs, sem perguntas
  python pdf2md.py doc.pdf -p "10-50" -m nativo -o saida/
  python pdf2md.py doc.pdf --recomecar    # ignora o progresso salvo

Dependências: docling, torch (com CUDA). pypdfium2 e tqdm já vêm com o docling.

Ajustes em relação ao converter_gpu3.py original (23/10/2026, testados com docling 2.142):
  - Tabelas de páginas escaneadas: do_cell_matching ligado também no OCR (desligado,
    o docling atual devolve a tabela com as células vazias).
  - --sem-figuras chega ao processo do Docling (antes o filho via sempre o padrão).
  - Erro comum do Docling também reinicia o processo (erro de CUDA deixa a GPU
    inutilizável até o processo morrer), e várias páginas seguidas falhando em todas
    as tentativas abortam o PDF sem gravar o trecho atual (ABORTAR_APOS_FALHAS_SEGUIDAS).
  - Página que o Docling descarta em silêncio (PARTIAL_SUCCESS) agora conta como
    falha e passa pelas tentativas alternativas.
  - PDF2MD_FIGURAS=0 no ambiente desliga as figuras sem mexer em SALVAR_FIGURAS
    (num livro de RPG saíam centenas de PNG de arte e de número de página).
    --com-figuras e --sem-figuras vencem a variável.
  - Níveis dos títulos: o Docling marca todo título como "##". Na montagem, se o PDF tem
    marcadores, os títulos seguem o nível deles (NIVEIS_PELOS_MARCADORES). Só mexe na
    montagem: não invalida o progresso, e rodar um PDF já convertido só remonta o .md.
  - Links no sumário do livro (LINKS_NO_SUMARIO, ou PDF2MD_LINKS_SUMARIO no ambiente):
    0 = sem links (padrão), 1 = Obsidian, 2 = GitHub/VS Code. Também só na montagem.
  - Texto de dentro das figuras (RECUPERAR_TEXTO_DAS_FIGURAS, 28/10/2026): a linha que a caixa
    de uma figura engloba fica como filha da figura no Docling e não ia para o Markdown (num
    livro de RPG sumiam parágrafos e títulos de perícia). Na montagem, a prosa e os títulos
    voltam ao lugar deles, a partir do JSON salvo. Também só na montagem.
  - Caracteres e traços (NORMALIZAR_CARACTERES, 31/10/2026): o leitor do Docling deixava no
    texto o soft hyphen e o U+0008 do InDesign, invisíveis no PDF, trocava travessão e
    meia-risca por "-" e, na quebra de linha, engolia o traço e colava as palavras
    ("mindaffecting", "Table 1311" no lugar de 13–11). Na montagem, os invisíveis saem e,
    nas páginas nativas, os traços voltam com o texto do PDF (pypdfium2) como prova:
    travessão "—", meia-risca e menos "-". Também só na montagem.
  - Tabelas (AJUSTAR_TABELAS, 31/10/2026): o docling-core repetia o texto da célula
    mesclada em cada coluna e achatava o cabeçalho de várias linhas com " - "; o
    docling-parse não separa palavra na tabulação, e "Ability⇥Bonus" caía numa célula só;
    a grade dos índices escorregava e juntava duas entradas numa célula; o layout marcava
    bloco de estatística como tabela; uma figura partia a tabela em pedaços sem cabeçalho.
    Na montagem, a tabela sai com a mescla uma vez só e o cabeçalho em várias linhas; nas
    páginas nativas, as letras do PDF (pypdfium2) refazem só as células erradas, as linhas
    do índice e o bloco, que vira texto; o título preso no cabeçalho sai antes da tabela; os
    pedaços se juntam; e a tabela ambígua ganha um comentário ⚠️ logo depois dela. Também
    só na montagem.
    Em 24/11/2026, foram corrigidas as tabelas que ficavam só com o alerta: o Docling
    juntava duas colunas numa só ("1st 2nd" na tabela do Paladin), partia uma linha do PDF
    entre duas linhas da tabela e pôs uma tabela inteira numa célula só (Tabela 1-2 do
    Bestiary). Nas páginas nativas, as colunas saem dos vãos verticais entre os trechos do
    PDF, e o rótulo de grupo do cabeçalho ("Spells per Day") fica mesclado sobre as colunas
    dele; só a faixa em volta da linha partida é refeita pelas linhas do PDF, com a linha de
    continuação colada na de cima; e a tabela de uma célula só sai inteira das letras do
    PDF. Vale a mesma prova: nenhuma letra ou número do Docling some, senão fica a tabela
    dele, com o alerta.
"""


if __name__ == "__main__":
    # Tudo aqui dentro: o processo do Docling ("spawn") roda este arquivo de novo e não deve
    # carregar o resto do conversor. Com -I, o Python não põe a pasta do script no caminho.
    import multiprocessing as mp
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from conversor.entrada import main

    mp.freeze_support()
    main()
