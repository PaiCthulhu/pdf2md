Pdf2Md - conversor PDF -> Markdown (Docling + GPU)

INSTALACAO
  1. Instale o uv (https://docs.astral.sh/uv/) e o driver da NVIDIA atualizado.
     O torch ja traz o CUDA: nao precisa do CUDA Toolkit.
  2. Na pasta do repositorio: uv sync
     Cria o .venv\ com Python 3.12, torch com CUDA, docling e easyocr.
  3. Copie .env.exemplo para .env e ajuste as pastas e os modelos.

USO
  Duplo clique em pdf2md.cmd       lista os PDFs da pasta de entrada e grava na de saida
  pdf2md.cmd arquivo.pdf           grava ao lado do PDF
  pdf2md.cmd pasta\ -o saida\      varios PDFs de uma vez
  pdf2md.cmd doc.pdf -p 10-50      so um trecho de paginas
  pdf2md.cmd doc.pdf -m escaneado  forca OCR em tudo (ou -m nativo)
  pdf2md.cmd doc.pdf --recomecar   ignora o progresso salvo
  pdf2md.cmd doc.pdf --com-figuras salva as figuras em PNG, mesmo com PDF2MD_FIGURAS=0

  Para cada PDF sai: <nome>_completo.md, <nome>_qualidade.csv (nota por pagina)
  e <nome>_docling\ (progresso + JSON). Com as figuras ligadas, tambem <nome>_imagens\.
  Nas duas pastas, o nome perde os caracteres especiais.
  Se interromper (Ctrl+C), rodar o mesmo comando continua de onde parou.

O QUE TEM AQUI
  pdf2md.py           o script (a entrada do conversor)
  conversor\          o codigo do conversor, um modulo por responsabilidade
  pdf2md.cmd          le o .env e roda o script com o Python do .venv\
  .env.exemplo        modelo do .env: pastas de entrada e saida, modelos, figuras, links
  pyproject.toml      dependencias (o uv.lock trava as versoes)
  testes\             gerador de PDF de teste e testes das correcoes
  todo.md             defeitos conhecidos da conversao e o que falta fazer
  CLAUDE.md           contexto para abrir uma sessao do Claude Code nesta pasta

  Ficam fora do git: .venv\, .env, CLAUDE.local.md, entrada\ e saida\, e as fixtures
  do teste de regressao (testes\teste_regressao.py). As fixtures sao paginas do Core
  Rulebook e a saida esperada: nao apague e nao distribua (e conteudo do livro).

MODELOS (~1,2 GB, baixados na 1a execucao)
  Layout, TableFormer e CodeFormula vao para o cache do Hugging Face (HF_HOME), e o
  OCR em ingles para o EASYOCR_MODULE_PATH. Os dois vem do .env. Sem eles, os modelos
  vao para o cache padrao do usuario, no disco do sistema.

CORRECOES EM RELACAO AO ORIGINAL (o 1o commit do repositorio)
  Detalhes no topo do pdf2md.py. Em resumo:
  - tabela de pagina escaneada saia com as celulas vazias -> corrigido
  - --sem-figuras nao fazia efeito -> corrigido
  - erro de GPU no meio estragava o resto do PDF -> o Docling reinicia a cada erro
  - falha geral (sem internet, sem modelo) gravava tudo como "texto simples"
    -> 5 paginas seguidas falhando abortam o PDF sem gravar o trecho
  - pagina descartada pelo Docling sumia calada -> agora conta como falha
  - texto preso dentro de figura sumia do .md (a arte engloba linhas da
    coluna, ou o icone ao lado de um titulo vira figura) -> a prosa e os
    titulos de dentro das figuras voltam ao lugar deles no .md. Rodar de novo
    um PDF ja convertido so remonta o .md.
  - todo titulo saia "##" -> se o PDF tem marcadores (o sumario do painel
    lateral do leitor), os titulos seguem o nivel deles: capitulo "#", secao
    "##"... Rodar de novo um PDF ja convertido so remonta o .md (1 minuto).
  - sumario do livro sem links -> cada entrada da pagina de sumario vira link
    para o titulo. Variavel PDF2MD_LINKS_SUMARIO, no .env: 0 = sem links
    (padrao do script), 1 = Obsidian, 2 = GitHub/VS Code.
  - livro ilustrado gerava centenas de PNG de arte e numero de pagina
    -> PDF2MD_FIGURAS=0 no .env desliga as figuras, e --com-figuras liga.
       O script continua com figuras por padrao, como o original.

CUIDADOS
  - Pagina que falha em TODAS as tentativas (e nao e falha em serie) fica salva
    como "texto simples" e a retomada nao refaz: use --recomecar.
  - Ao rodar com arquivo na linha de comando, um PDF que deu erro ainda sai com
    codigo 0 (comportamento original do modo em lote). Confira o log/relatorio.
  - OCR so em ingles (IDIOMAS_OCR). PDF escaneado em portugues: use ["en", "pt"].
    Pagina com texto digital nao depende disso.
  - PDF sem formula matematica? FORMULAS_EM_LATEX = False em conversor\config.py
    poupa o modelo mais pesado e pode deixar a conversao mais rapida (nao medido).
    Mudar essa constante faz um PDF ja convertido recomecar do zero.
  - Ligar ou desligar as figuras (--com-figuras, --sem-figuras ou
    PDF2MD_FIGURAS) faz um PDF ja convertido recomecar do zero.
  - PDF sem marcadores continua com todos os titulos em "##". Com marcadores,
    ainda sobram titulos falsos (cabecalho de pagina, logo) e, quando o nome
    da secao so existe na arte, o titulo inserido pode cair algumas linhas
    fora do lugar. Titulo quebrado em duas linhas so e juntado quando os dois
    pedacos formam o nome de um marcador.
  - Do texto de dentro das figuras, rotulo curto e legenda ficam de fora de
    proposito. Por isso, um titulo que o Docling leu como texto comum dentro
    de figura (no Core Rulebook, "Type" e "Drowning") continua faltando.
  - Os links do modo 1 so funcionam no Obsidian, e os do modo 2 so no GitHub
    e no VS Code. Entrada do sumario sem titulo correspondente fica sem link:
    o fim da conversao lista quais.
  - Pagina travada (sem cair) so e detectada no tempo limite: 15 min + 3 min por
    pagina do trecho (ate 32). Ajuste TEMPO_LIMITE_* em conversor\config.py se
    incomodar.
