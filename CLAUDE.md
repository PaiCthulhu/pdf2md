# Pdf2Md: conversor PDF → Markdown (Docling + GPU)

Converte PDFs com texto digital, escaneados ou mistos em Markdown, usando o Docling na GPU.
O conversor começou como o script `converter_gpu3.py`, escrito pelo João Pagotto. O 1º commit do
repositório é a versão original dele, e os commits seguintes trazem as correções e as etapas novas
feitas com o Will. Os dois mantêm o repositório. Desde 29/10/2026, o script é o `pdf2md.py`, com o
código no pacote `conversor\`, um módulo por responsabilidade. Uso típico: livros de RPG (PDFs
grandes, cheios de arte, em duas colunas).

**O repositório é compartilhado: nada que só vale numa máquina entra nos arquivos versionados.**
Caminho absoluto, letra de drive, host, credencial e a configuração de uma máquina (discos, venv,
outros apps) ficam em dois arquivos fora do git:
- `.env`: a configuração do `pdf2md.cmd`. O modelo é o `.env.exemplo`.
- `CLAUDE.local.md`, opcional. Este `CLAUDE.md` é o do projeto e vale para quem trabalha nele.
  O `.local` é seu: guarda o que só vale na sua máquina (pastas de dados, fixtures, modelos,
  hardware, comandos prontos) ou no seu jeito de trabalhar. O Claude Code carrega o `.local`
  sozinho, junto com este arquivo, quando ele existe: não precisa de `@` para importar.

Nos arquivos versionados, use caminho relativo à raiz do repositório ou um marcador:
`<fixtures>`, `<entrada>`, `<saída>`, `<scratchpad>`.

## Mapa

| Caminho | O que é |
|---|---|
| `pdf2md.py` | o script, que é a entrada do conversor. Só tem a docstring do topo (o que o conversor faz e as correções) e, dentro do `if __name__ == "__main__":`, a chamada de `conversor.entrada.main` |
| `conversor\` | o pacote com todo o código do conversor, um módulo por responsabilidade (tabela abaixo) |
| `pdf2md.cmd` | lê o `.env` e roda o `pdf2md.py` com o Python do `.venv\` |
| `.env.exemplo` | modelo do `.env`: pastas de entrada e saída, modelos, figuras e links |
| `pyproject.toml`, `uv.lock` | as dependências. O `uv sync` cria o `.venv\` |
| `README.md` | manual de uso, que o GitHub mostra na página do repositório |
| `todo.md` | diagnóstico dos defeitos da conversão e o que falta fazer. Item finalizado sai da lista (ver "Ao editar o script") |
| `docs\arquitetura.md` | por que a estrutura é esta: a entrada sem `python -m`, a entrada sem import no topo, o `documento.py` e como a separação em módulos foi conferida. Leia antes de reorganizar o código |
| `testes\` | gerador de PDF sintético e testes de regressão (ver "Testes") |
| `.venv\` | venv do uv, com torch, docling e easyocr. Fica fora do git |
| `<entrada>`, `<saída>` | pastas do duplo clique: `PDF2MD_ENTRADA` e `PDF2MD_SAIDA` no `.env`. Sem elas, valem `entrada\` e `saida\` na raiz, fora do git. **Os arquivos são do dono da máquina: não apague nem mova** |
| `<fixtures>` | bases do teste de regressão, tiradas do Core Rulebook (`testes\gerar_fixtures_core.py`). Ficam fora do repositório, porque são conteúdo do livro: não distribua. **Não apague**: a referência da amostra custa uma conversão na GPU |
| `HF_HOME`, `EASYOCR_MODULE_PATH` | onde ficam os modelos, definidos no `.env`. O cache do Hugging Face pode ser compartilhado com outros apps: **nunca limpe** |

Os módulos do `conversor\`, com o caminho relativo a ele. Eles seguem as seções do script antigo,
e os nomes delas ainda aparecem em alguns comentários do código:

| Módulo | O que tem |
|---|---|
| `__init__.py` | silencia os avisos do Hugging Face e do transformers, antes de qualquer import, no processo principal e no do Docling |
| `config.py` | o bloco CONFIGURAÇÃO: as constantes de uso geral e o `log` |
| `util.py` | utilitários: intervalos de páginas, nomes de arquivo, `gravar_atomico`, o id de cada trecho |
| `processo_docling.py` | o processo filho: `_Docling` e `_processo_docling`. É o único módulo que usa torch e Docling |
| `vigia.py` | `Vigia`, que mantém o filho e o reinicia se ele cair ou travar, e `DoclingCaiu` |
| `paginas.py` | `classificar_pagina`, `montar_unidades` e `texto_simples` |
| `progresso.py` | o progresso salvo: os arquivos de cada trecho (`arquivos_unidade`) e o manifesto (`configuracao_atual`, `preparar_cache`) |
| `conversao.py` | `converter_trecho` e `converter_tipo`, com a cadeia de tentativas |
| `qualidade.py` | `relatorio_qualidade`, que grava o CSV |
| `processamento.py` | `processar_pdf`, com as quatro etapas de um PDF, e `perguntar_modo` |
| `entrada.py` | `main`, `ler_argumentos`, `ler_variavel` e a fila de PDFs |
| `montagem\__init__.py` | só a docstring. A montagem gera o `.md` final a partir dos trechos salvos, sem reconverter nada |
| `montagem\documento.py` | o que mais de uma etapa da montagem usa: ler o JSON salvo (`itens_do_trecho`, `itens_da_unidade`), alinhar com o `.md` (`alinhar_linhas`), os blocos de dentro das figuras, as chaves de texto, a emenda e o escape do texto (`emendar`, `escapar_md`) e a comparação de nomes |
| `montagem\figuras.py` | a etapa do texto de dentro das figuras (a antiga seção TEXTO DE DENTRO DAS FIGURAS) |
| `montagem\tabelas.py` | a etapa das tabelas: exportação como no livro, células refeitas pelas letras do PDF (pypdfium2), deriva, bloco que vira texto, título do cabeçalho, tabela partida e alertas |
| `montagem\caracteres.py` | a etapa dos caracteres invisíveis e dos traços, que lê o texto do PDF pelo pypdfium2 |
| `montagem\titulos.py` | a etapa dos níveis dos títulos (a antiga seção NÍVEIS DOS TÍTULOS). O `ajustar_titulos` também chama a etapa dos links |
| `montagem\sumario.py` | a etapa dos links no sumário (a antiga seção LINKS NO SUMÁRIO) |

## Ambiente

- **Use sempre `.venv\Scripts\python.exe` como Python.** O `python` global não tem torch nem
  docling. A regra global de usar `python` não vale aqui.
- **Instalação**: `uv sync` na raiz cria o `.venv\` com as versões do `uv.lock`. O torch e o
  torchvision vêm do índice cu128 do PyTorch, declarado no `pyproject.toml`. No PyPI, para
  Windows, só há a versão para CPU. O cu128 serve para Ada (RTX 40) e Blackwell (RTX 50).
- Versões em uso: Python 3.12.13, torch 2.11.0+cu128, torchvision 0.26.0+cu128, docling 2.142.0,
  docling-core 2.104.0, easyocr 1.7.2, pypdfium2 5.14.0, huggingface_hub 1.33.0.
- **Pacotes**: não use pip no `.venv`. Mude o `pyproject.toml` (ou use `uv add`), rode `uv lock`
  e confira no diff do `uv.lock` que o torch não foi trocado. Depois, rode `uv sync`.
- **Não troque o torch nem o Python sem combinar com o Will.** O motivo é a configuração da
  máquina dele.
- O lote automático depende da VRAM: numa placa de 12 GB, fica em 16 páginas. Duas coisas no
  script vieram da máquina do João (Ryzen 5700X, RTX 4060 Ti): `NUM_THREADS = 8`, no `config.py`,
  e a docstring do `pdf2md.py`.
- Para checar a GPU, rode
  `.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"`.
  A saída esperada é `2.11.0+cu128 True`.

## Numa máquina nova

1. Rode `uv sync` na raiz para criar o `.venv\`.
2. Copie o `.env.exemplo` para `.env` e preencha as pastas e os modelos.
3. Se quiser, crie um `CLAUDE.local.md` com o que só vale na sua máquina: onde ficam a entrada,
   a saída, as fixtures e os modelos, qual é a placa de vídeo e os comandos prontos com esses
   caminhos (Bash tool, regressão).
4. As `<fixtures>` não estão no git. Para a regressão, peça a pasta ao Will por um canal
   privado. Outra saída é gerá-la de novo com `testes\gerar_fixtures_core.py`, a partir de uma
   conversão do Core Rulebook inteiro (horas), seguida de `teste_regressao.py ... conversao
   --atualizar`.

## Como rodar

Rode sempre pelo `pdf2md.cmd`. Ele lê o `.env`, uma variável por linha, e liga `PYTHONUTF8=1`.
Sem essa última, os emojis do script quebram em cp1252 quando a saída é redirecionada. As
variáveis do `.env`:
- `HF_HOME` e `EASYOCR_MODULE_PATH`: onde ficam os modelos (~1,2 GB). Sem elas, os modelos vão
  para o cache padrão do usuário, no disco do sistema.
- `PDF2MD_FIGURAS=0`: desliga as figuras. O `SALVAR_FIGURAS` do `config.py` continua `True`,
  porque o João usa o script com figuras por padrão. **Não troque a constante: ajuste a variável.**
- `PDF2MD_LINKS_SUMARIO`: links no sumário do livro. Os valores são 0 (sem links), 1 (Obsidian) e
  2 (GitHub/VS Code). Pela mesma razão das figuras, a constante `LINKS_NO_SUMARIO` do `config.py`
  continua 0.
- `PDF2MD_ENTRADA` e `PDF2MD_SAIDA`: as pastas do duplo clique. Só o `pdf2md.cmd` lê as duas.
  Caminho relativo vale a partir da raiz do repositório.
- `PDF2MD_PYTHON`: outro Python no lugar do `.venv\`.

Formas de chamar:
- **Duplo clique**: modo interativo. Lista os PDFs da pasta de entrada, pergunta as páginas e o
  modo, e grava na pasta de saída.
- **PowerShell tool**: `& .\pdf2md.cmd <pdf ou pasta> -o <saída>`, a partir da raiz. Opções:
  - `-p 10-50`: só algumas páginas;
  - `-m auto|nativo|escaneado`: força o tipo das páginas;
  - `--recomecar`: descarta o progresso salvo;
  - `--com-figuras` e `--sem-figuras`: ligam ou desligam as figuras e vencem o
    `PDF2MD_FIGURAS`. As duas juntas dão erro;
  - `--leitor-alternativo`: começa direto no leitor pypdfium2.
- **Bash tool**: chame o `.venv/Scripts/python.exe` direto, com as variáveis do `.env` e mais
  `PYTHONUTF8=1`. O comando pronto da máquina, se houver, fica no `CLAUDE.local.md`.
- **Conversão longa**: use `run_in_background` e mande a saída para um log. A barra do tqdm escreve
  com `\r`, o que deixa o log com linhas enormes. Para ler, filtre com `grep -a`.

Cada PDF gera estes arquivos. Aqui `<nome>` é o nome do arquivo e `<seguro>` é o mesmo nome sem
caracteres especiais:
- `<nome>_completo.md`: o resultado. Com `-p`, o nome vira `_pag_N.md` ou `_paginas_A-B.md`.
- `<seguro>_imagens\pNNNNN_NN.png`: as figuras, já referenciadas no Markdown. Só aparecem com as
  figuras ligadas. Desligadas (`PDF2MD_FIGURAS=0` no `.env`), o Markdown traz o marcador
  `<!-- image -->` no lugar de cada figura.
- `<nome>_qualidade.csv`: a nota do Docling por página (poor, fair, good ou excellent). A coluna
  `obs` registra qual nível de alternativa foi usado.
- `<seguro>_docling\manifesto.json`: a configuração que gerou o progresso salvo.
- `<seguro>_docling\unidades\00001-00032_nativa.{md,qualidade.json,json}`: um trio de arquivos por
  trecho.
  - Se o `.md` existe, o trecho está pronto.
  - O `.json` traz o DoclingDocument inteiro numa linha só, enorme. Não rode Grep em modo
    conteúdo nele.

O `pdf2md_crash.log` é criado na pasta atual (no duplo clique, a pasta de entrada). O processo do Docling
registra ali o início de cada trecho, e o arquivo é apagado no fim se nada caiu. Durante a
conversão, ele existir é normal. Se continuar lá depois que a conversão terminou, houve queda ou
a janela foi fechada no meio.

## Antes de mexer, veja se há conversão rodando

Converter um livro leva horas. Antes de editar ou testar qualquer coisa, rode:

    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object CommandLine -like '*pdf2md.py*' | Select-Object ProcessId, CommandLine

O filtro leva o `.py`. Sem ele, `*pdf2md*` pegaria qualquer Python do `.venv`, que fica dentro da
pasta do repositório.

Se aparecer alguma conversão:
- **Não edite nada na pasta `conversor\`, nem o `pdf2md.py`.** O processo do Docling é criado com
  `spawn` e relê os arquivos do disco toda vez que é reiniciado, depois de uma queda ou de um erro.
  Com um arquivo editado, o processo filho passaria a rodar o código novo enquanto o pai continua
  no antigo.
- **Não rode testes na GPU.** Dois Docling não cabem juntos na VRAM: o segundo pode derrubar a
  conversão em andamento por falta de memória.
- Não mexa na pasta de saída do PDF que está sendo convertido.

## Progresso salvo: o que o invalida

A função `configuracao_atual()`, do `progresso.py`, grava no manifesto o tamanho e a data do PDF,
mais estas constantes, todas do `config.py`:
- `VERSAO_CACHE`;
- `IDIOMAS_OCR`;
- `IMAGES_SCALE`;
- `FORMULAS_EM_LATEX`;
- `BLOCOS_DE_CODIGO`;
- `SALVAR_FIGURAS`, que também muda com `PDF2MD_FIGURAS`, `--com-figuras` e `--sem-figuras`;
- `MARCAR_QUEBRA_DE_PAGINA`;
- `FRACAO_TEXTO_INVISIVEL`;
- `MIN_CARACTERES_TEXTO`.

Consequências:
- Se qualquer item dessa lista mudar, **todo PDF com progresso salvo recomeça do zero** na próxima
  execução: o script apaga `unidades\` e `_imagens\`. Se houver um livro convertido pela metade na
  `<saída>`, avise o dono da máquina antes de mudar.
- Se uma mudança altera a saída e **não** está na lista (opções do Docling em `criar_conversor`,
  no `processo_docling.py`, pós-processamento do Markdown), suba o `VERSAO_CACHE`. Sem isso,
  trechos antigos e novos se misturam no mesmo `.md`.
- Mudar `PAGINAS_POR_CHECKPOINT` muda o nome dos trechos. O progresso antigo é ignorado, mas não é
  apagado: fica sobrando em `unidades\`, e tudo é convertido de novo.
- Lote, threads, tempos limite, `TROCAR_LEITOR_APOS` e `ABORTAR_APOS_FALHAS_SEGUIDAS` não
  invalidam nada.
- O texto de dentro das figuras (`RECUPERAR_TEXTO_DAS_FIGURAS`), as tabelas (`AJUSTAR_TABELAS`),
  os caracteres e traços (`NORMALIZAR_CARACTERES`), os níveis dos títulos
  (`NIVEIS_PELOS_MARCADORES`), os links no sumário (`LINKS_NO_SUMARIO`, `PDF2MD_LINKS_SUMARIO`)
  e as constantes das cinco etapas, que ficam em `conversor\montagem\`, também não: eles só
  mexem na montagem. Rodar de novo um PDF já
  convertido só remonta o `.md`. No Core Rulebook, isso leva ~70 s.

## Como o script funciona

Os módulos citados aqui ficam em `conversor\`. As constantes em maiúsculas ficam no `config.py`,
inclusive as que ligam as etapas da montagem (`RECUPERAR_TEXTO_DAS_FIGURAS`, `AJUSTAR_TABELAS`,
`NORMALIZAR_CARACTERES`, `NIVEIS_PELOS_MARCADORES`, `LINKS_NO_SUMARIO`). As que só a montagem usa
ficam no módulo da etapa, como cada parte abaixo indica.

Para cada PDF, `processar_pdf()` (`processamento.py`) segue quatro etapas:
1. **Classifica** cada página com o pypdfium2 (`classificar_pagina`, no `paginas.py`). A página é
   `ESCANEADA`, e recebe OCR forçado, quando tem menos que `MIN_CARACTERES_TEXTO` caracteres ou
   quando a fração de texto invisível chega a `FRACAO_TEXTO_INVISIVEL` (é a camada de OCR que o
   scanner coloca). As demais são `NATIVA` e usam o texto do próprio PDF.
2. **Agrupa** páginas consecutivas do mesmo tipo em trechos de até `PAGINAS_POR_CHECKPOINT`
   (`montar_unidades`, no `paginas.py`). Converte primeiro todas as nativas, depois todas as
   escaneadas.
3. **Converte** cada trecho pendente (`converter_tipo` → `converter_trecho`, no `conversao.py`). O
   `.md` do trecho é gravado por último, com `gravar_atomico` (`util.py`), e é ele que marca o
   trecho como pronto.
4. **Monta** o Markdown final juntando os `.md` dos trechos na ordem e gera o CSV de qualidade
   (`relatorio_qualidade`, no `qualidade.py`). Antes de gravar, `recuperar_texto_das_figuras`
   (`montagem\figuras.py`) devolve ao `.md` a prosa e os títulos que o Docling deixou dentro de
   figuras. Em seguida, `ajustar_tabelas` (`montagem\tabelas.py`) refaz as tabelas: exportação
   como no livro, células erradas pelo texto do PDF, bloco que não é tabela em texto e alerta na
   tabela ambígua. Depois, `normalizar_caracteres` (`montagem\caracteres.py`) tira os caracteres
   invisíveis e devolve os traços do PDF. Por fim, `ajustar_titulos` (`montagem\titulos.py`)
   ajusta os níveis dos títulos, se o PDF tem marcadores, e põe os links no sumário do livro
   (`montagem\sumario.py`), se `LINKS_NO_SUMARIO` estiver ligado. Ver "Texto de dentro das
   figuras", "Tabelas", "Caracteres e traços", "Níveis dos títulos" e "Links no sumário" abaixo.

**Isolamento.** Todo o código que usa torch ou Docling fica no `processo_docling.py`, na classe
`_Docling`, que só é criada dentro do processo filho (`_processo_docling`). O processo pai
(`Vigia`, no `vigia.py`) conversa com ele por um `Pipe`:
- na partida, o filho responde `("pronto", info)` ou `("falha_inicio", msg)`;
- a cada `("converter", job)`, ele devolve `("ok", md, qualidade, lote)` ou `("erro", msg)`.

O pai mata o filho se ele passar de `TEMPO_LIMITE_BASE + TEMPO_LIMITE_POR_PAGINA × páginas`.

> **Regra do spawn:** o processo filho reimporta os módulos e vê o valor *padrão* das constantes.
> Uma constante alterada em `main()` (`entrada.py`) não chega até ele. Toda opção de linha de
> comando que muda o comportamento do Docling precisa ser passada de forma explícita nos `args` de
> `Vigia.iniciar` (`vigia.py`) para `_processo_docling` (`processo_docling.py`), como já acontece
> com `SALVAR_FIGURAS`.
>
> - **As duas constantes que mudam em tempo de execução**: `SALVAR_FIGURAS` (pelo `main()` e pelo
>   filho) e `LINKS_NO_SUMARIO` (pelo `main()` e pelos testes). Leia e troque as duas sempre como
>   `config.SALVAR_FIGURAS` e `config.LINKS_NO_SUMARIO`, depois de `from . import config` (na
>   montagem, `from .. import config`). Um `from .config import SALVAR_FIGURAS` guardaria uma
>   cópia do valor padrão, e a opção deixaria de fazer efeito sem erro. As outras constantes entram
>   por `from .config import (...)`, com os nomes que cada módulo usa.
> - **A entrada não importa nada no topo**: o filho roda o `pdf2md.py` de novo, e o import de
>   `conversor.entrada` fica dentro do `if __name__ == "__main__":`. Assim, o filho carrega só
>   `conversor`, `config`, `util` e `processo_docling`, sem a montagem.

**Cadeia de tentativas** (`converter_trecho`, no `conversao.py`). Quando o filho cai, trava ou
devolve erro:
1. O script reinicia o filho e divide o trecho ao meio até isolar a página com problema.
2. A página isolada passa por níveis cada vez mais simples, até um deles funcionar:
   1. `NIVEL_NORMAL`;
   2. `NIVEL_ALTERNATIVO`, com o leitor pypdfium2;
   3. `NIVEL_SEGURO`, sem tabelas, figuras nem fórmulas, com `images_scale` 1.0;
   4. `texto_simples()` (`paginas.py`): o texto cru do PDF ou, se a página for escaneada, um
      comentário de erro.
3. Página que chega ao texto simples é gravada com `tentativas = TENTATIVAS_TOTAIS`. Por isso a
   retomada **não** a refaz. Só `--recomecar` refaz.
4. Depois de `TROCAR_LEITOR_APOS` páginas problemáticas, o resto do PDF já começa no leitor
   alternativo. Com `--leitor-alternativo`, o PDF inteiro começa nele.
5. Se `ABORTAR_APOS_FALHAS_SEGUIDAS` páginas seguidas chegam ao texto simples, o script trata como
   falha geral: levanta `RuntimeError` e não grava o trecho atual.

Falta de VRAM fica fora dessa cadeia: `_Docling.converter` corta o lote pela metade e tenta de novo
(`reduzir_lote`).

**Texto de dentro das figuras** (`recuperar_texto_das_figuras`, no `montagem\figuras.py`, no
processo pai). Quando a caixa de uma figura engloba linhas da coluna (a arte invade o texto, ou o
ícone ao lado de um título vira figura), o Docling guarda essas linhas como filhas da figura, e o
export para Markdown não as inclui. A etapa usa só o JSON de cada trecho, lido como dicionário, e
o `.md` salvo. Os nomes abaixo ficam no `figuras.py`, menos os que a etapa divide com a dos
títulos, que ficam no `montagem\documento.py`: `linha_logo_abaixo`, `PROSA_MIN_CARACTERES`,
`PROSA_MIN_PALAVRAS`, `posicao_do_bloco` e `itens_da_unidade`.
- **O que volta**:
  - prosa: linhas da mesma coluna, cada uma logo abaixo da outra (`linha_logo_abaixo`), com pelo
    menos uma linha de `PROSA_MIN_CARACTERES` e `PROSA_MIN_PALAVRAS`. O maior rótulo de arte do
    Core Rulebook tem 29 caracteres. As linhas são encadeadas pela geometria, não pela ordem dos
    filhos: o Docling os lista na ordem em que o PDF desenha o texto, e um rótulo da arte pode cair
    entre duas linhas;
  - título: filho com label `section_header` ou `title`. Sai como `##`, e o nível vem depois, na
    etapa dos títulos;
  - item de lista (`list_item`): abre um parágrafo próprio, com `- ` na frente.
  - Legenda, número de página e rótulo curto ficam de fora.
- **Parágrafos do bloco** (`paragrafos_do_bloco`): uma linha que acaba antes da margem direita do
  bloco (`FOLGA_LINHA_CURTA`) e fecha a frase fecha também o parágrafo. As linhas são juntadas como
  o Docling junta (`emendar`): o soft hyphen do fim some, e o hífen antes de minúscula também
  ("dun-" + "geon").
- **Posição** (`posicao_do_bloco`, pela geometria da página):
  - o bloco entra logo depois do item mais perto acima dele na mesma coluna. Na mesma coluna quer
    dizer qualquer sobreposição na horizontal, porque o vão entre colunas impede que duas colunas
    se toquem;
  - se esse item ocupa mais de uma coluna (título de capítulo, tabela larga), os itens que vêm
    depois dele na página e ficam todos à esquerda do bloco são de uma coluna anterior, e o bloco
    entra depois deles;
  - se o bloco abre a coluna, entra logo antes do item mais perto abaixo;
  - se não há vizinho, entra depois do último item da página;
  - a figura não serve de vizinho, porque ela engloba o bloco;
  - blocos no mesmo ponto saem por página, pelo ponto de corte e com o que vem "depois de um
    pedaço" antes do que vem "antes de um pedaço". Assim, o fim da coluna 1 sai antes do começo da
    coluna 2.
- **Emenda**: a prosa é emendada na linha de cima quando é continuação. Isso vale quando ela começa
  em minúscula, ou quando a linha de cima tem `EMENDA_MIN_CARACTERES` ou mais e não fecha a frase
  (`FIM_DE_FRASE`). O exemplo do Core Rulebook é "Each additional" + "Medium character…". A linha de
  estatística "Aura faint abjuration; CL 3rd" é curta e não recebe emenda. Também só vale para
  parágrafo comum: título, tabela, lista e figura nunca recebem emenda.
- **Corte**: o Docling às vezes emenda num item só o fim de uma coluna e o começo da outra, com um
  `prov` e um `charspan` para cada pedaço. Se o vizinho do bloco é um pedaço do meio, a linha do
  `.md` é cortada onde começa o pedaço seguinte (`posicao_no_md`), e o bloco entra no corte. Na
  pág. 417, isso também separou o "Shrieker:", que o Docling tinha emendado no parágrafo do Green
  Slime.
  - O corte só vale depois de um espaço. Quando o Docling tira o hífen ao emendar os pedaços
    ("pad-" + "locks"), o `charspan` fica 2 caracteres adiantado e cairia no meio da palavra.
  - Linha com link (`](`) não é cortada.
  - Se o ponto não é achado, o bloco entra depois do item inteiro, sem emenda, e a montagem
    avisa com ⚠️.
- **Repetido**: o título não entra de novo se a chave dele já existe numa linha da mesma página. A
  prosa é conferida linha a linha contra as chaves das linhas do `.md` da mesma página: sai a linha
  com chave de `LINHA_REPETIDA_MIN` caracteres que já está lá, e a linha curta, se ela e a vizinha
  juntas estão. Por isso, rodar a etapa de novo sobre o resultado não muda nada.
- **Trecho não convertido**: se o `.md` do trecho não existe, a parte é só o aviso de erro, e nada
  é recuperado nela, mesmo com o JSON lá.
- **Mesma lista para os títulos**: a etapa guarda em `ctx.itens` os itens de cada trecho como
  ficaram no `.md`, e `itens_da_unidade` devolve essa lista à etapa dos títulos. Assim o título
  recuperado chega com caixa, e o estilo da fonte funciona nele. Se a etapa falha, `processar_pdf`
  zera `ctx.itens`, e os títulos voltam a ler os itens sem o texto das figuras.
- **Resultado no Core Rulebook**: 4 trechos de prosa voltaram, nas págs. 414, 416, 417 e 446 (3
  deles emendados). Voltaram também 22 títulos: as perícias Craft, Heal, Intimidate, Perform e
  Ride, que não existiam no `.md`, e outros 17. Destes 17, 15 tomaram o lugar do marcador que antes
  era inserido, como "Bard", "Armor" e "Potions". Além disso, um parágrafo emendado entre colunas
  foi separado, e 3 títulos de diagrama, já presentes no texto, ficaram de fora ("Attacks of
  Opportunity", "Tactical Movement" e "Flanking").
- **O que ainda falha**:
  - título que o Docling marcou como texto comum fica de fora junto com os rótulos, como "Type"
    (pág. 417) e "Drowning" (pág. 446);
  - o título recuperado sai com o texto do PDF, não com o nome do marcador: "ARMOR", "PALADIN
    SPELLS" e "rings", este último em minúsculas na camada de texto;
  - quando o nome do marcador difere do título impresso, os dois entram. Na pág. 240, o título
    impresso é "Spells" e o marcador é "Spell Descriptions";
  - figura dentro de figura e tabela dentro de figura não são percorridas;
  - continuação que começa no topo da página seguinte não é emendada no parágrafo da página de
    cima: entra como parágrafo próprio;
  - em página escaneada, um OCR de mapa ou folheto da arte com linha longa entraria como prosa.
    No Core Rulebook, nenhum caso.

**Tabelas** (`ajustar_tabelas`, no `montagem\tabelas.py`, no processo pai, depois do texto das
figuras e antes dos caracteres). O Docling acerta a estrutura da maioria das tabelas, mas a
exportação do docling-core e alguns casos de reconhecimento estragam o resultado. A etapa usa o
JSON de cada trecho (as células, com caixa e marca de cabeçalho), o `.md` salvo e as letras do
PDF pelo pypdfium2, com a posição de cada uma. Os nomes abaixo ficam no `tabelas.py`.
- **Por que nessa posição**: a etapa das figuras precisa do `.md` como o Docling gerou. A dos
  caracteres devolve os traços do texto refeito, que sai como o docling-parse lê: aspas retas e
  todo traço como `-` (`COMO_O_DOCLING`). A dos títulos lê o estilo dos títulos novos pela caixa
  do item.
- **Qual bloco é de qual tabela**: o bloco de linhas `|` do `.md` igual à exportação do
  docling-core daquela tabela, procurado a partir do último achado. A `exportar_como_docling`
  reproduz essa exportação, sem a legenda. Tabela sem bloco igual fica como está: é a de célula
  rica (tabela dentro de tabela, pág. 292 do Bestiary).
- **Exportação** (`exportar`):
  - a célula mesclada sai uma vez só, na 1ª linha e na 1ª coluna dela;
  - no cabeçalho de várias linhas, a 1ª linha é o cabeçalho do Markdown, e as outras saem como
    as primeiras linhas do corpo, como no livro. O docling-core repetia o texto em cada coluna e
    juntava as linhas com ` - `.

  Tabela sem mescla e com cabeçalho de uma linha sai byte a byte como antes.
- **Palavras do PDF** (`palavras_da_caixa`):
  - montadas pela geometria, não pelo fluxo: o InDesign às vezes desenha uma letra depois das
    outras ("Shar" e o "k");
  - a posição horizontal vem da caixa solta da letra, porque a justa sai errada em algumas
    fontes;
  - a palavra de letras espremidas (`ESPREMIDA`, "Evasi" na pág. 481) segue pelo fluxo;
  - um trecho são as palavras separadas só por espaço comum (`VAO_TRECHO`), sem tabulação.
- **Células refeitas** (página nativa, `refazer_celulas`): cada palavra fica na célula do Docling
  com que mais se sobrepõe (`SOBREPOSICAO_MIN`), o que reproduz o Docling nas tabelas certas. Os
  consertos:
  - o pedaço de palavra com tabulação vai para a célula da grade em que cai, que pode ser uma
    posição vazia ("Ability⇥⇥Bonus", "Will⇥⇥Spells");
  - o trecho partido numa mescla fica inteiro nela ("Can't cast spells tied to this ability");
  - o trecho que vaza para a coluna seguinte, que já tem outro texto, volta para a sua coluna
    ("inspire courage +1");
  - a linha da tabela que junta duas linhas completas do PDF vira duas ("Robe of stars" e
    "Carpet of flying", pág. 500; "orangutan" e "plague zombie", pág. 322 do Bestiary)
    (`separar_linhas_juntadas`). Vale só no corpo, em tabela de linhas simples, e quando nenhuma
    coluna das linhas de cima chega à margem direita dela (`MARGEM_QUEBRA`), fora as colunas
    alinhadas à direita. Quem chega à margem quebrou por falta de espaço e é uma entrada só
    ("Greater Two-Weapon / Fighting*", pág. 117);
  - a palavra que o Docling deixou fora da tabela não entra, porque ele a exporta em outro lugar
    ("Spells Known").

  Se houve conserto, todas as células saem da mesma atribuição das palavras. Assim, cada palavra
  do PDF fica numa célula só, e a célula que perdeu uma palavra para a vizinha também é refeita;
  a que fica com as mesmas letras e números guarda o texto do Docling. No fim, nenhuma letra ou
  número das células do Docling pode faltar (`letras_de`). Se faltar, entra a palavra de fora que
  cobre a falta, na célula da palavra vizinha, de preferência a que vem logo antes na mesma linha
  do PDF. Se ainda faltar, a tabela volta a ser a do Docling, com alerta. A palavra a mais, dentro
  da caixa de uma célula, é texto que o Docling perdeu e volta: "Reach 0 ft." saía "Reach", e
  "(evil, extraplanar)" saía sem "extraplanar".
- **Separação das palavras**: o espaço que o pypdfium2 gera conta como fim de palavra quando
  está entre duas letras seguidas do fluxo, com algum vão (`VAO_GERADO`). Sem essa regra, "Base
  Atk" virava "BaseAtk". O "Shar" + "k" continua junto, porque o "k" não vem logo depois do "r"
  no fluxo.
- **Título no cabeçalho** (`tirar_titulo`): a 1ª linha do PDF na caixa, em fonte
  `TITULO_MIN_FONTE` vezes maior, que o Docling pôs nas células do cabeçalho de verdade ("Ocean
  d%") ou numa linha de cabeçalho só dela. Ela sai antes da tabela: o 1º trecho como título `##`,
  o resto como parágrafo ("## Ocean", "CR 8"). A 1ª linha de um sumário, em fonte maior, não
  entra em nenhum dos dois casos.
- **Deriva** (`linhas_partidas`, `refazer_por_linhas`): quando a mesma linha do PDF cai em duas
  linhas da tabela em `DERIVA_MIN_LINHAS` casos ou mais, e em `DERIVA_MIN_FRACAO` das linhas,
  cada linha do PDF vira uma linha da tabela, nas colunas do Docling. Nos dois livros, só os
  índices: págs. 571 e 574 do Core e 4 e 5 do Bestiary. Entram as palavras das células do
  Docling e, das outras, só as que cobrem letras que faltariam. A que ele exportou fora da tabela
  não sai duas vezes. Se faltar letra, vale o conserto das células.
- **Bloco que não é tabela** (`eh_bloco`, `blocos_de_texto`): tabela de 1 coluna, ou com
  `BLOCO_MIN_ROTULOS` das linhas do corpo no padrão "rótulo em negrito e valor normal no mesmo
  trecho" ("Init +2"). Nenhuma tabela de verdade dos dois livros passa de 29% dessas linhas, e os
  blocos ficam entre 46% e 83%. O bloco vira texto pelas linhas do PDF:
  - é título a linha em outra família de fonte, e a linha toda em negrito que abre o bloco ou que
    tem fonte menor que a do corpo (o versalete de "Defense"), como o Docling marca nos blocos
    que ele exporta como texto;
  - abre parágrafo a linha que começa em negrito ou que vem depois de linha curta;
  - a tabulação separa parágrafos.

  Vale a mesma conferência das letras. Se não fechar, fica a tabela, com alerta.
- **Tabela partida** (`grupos_de_tabelas`, `continua`): quando uma tabela é seguida de outra só
  com figura no meio, também de um trecho para o seguinte, as duas viram uma, e a figura fica
  depois. Vale quando a 2ª tem o mesmo número de colunas, nenhuma célula de cabeçalho e a 1ª
  linha com o tipo (número ou texto) do corpo da 1ª. Com `MARCAR_QUEBRA_DE_PAGINA`, a junção não
  passa de um trecho para o outro. As linhas que vêm de outro trecho levam a página dele em
  `ctx.paginas_extras`, onde a etapa dos caracteres procura o traço delas no meio da linha. A
  linha em branco que sobra onde saiu a tabela juntada sai; o resto do `.md` fica como estava.
- **Alerta** (`<!-- ⚠️ tabela para revisar (pág. N): motivo -->`, logo depois da tabela). Antes
  dela, ele quebraria o título de tabela da etapa dos títulos. Os motivos:
  - célula de uma linha com dois valores lado a lado: o Docling juntou duas colunas ("1st" e
    "2nd", pág. 63);
  - linha do PDF partida entre duas linhas da tabela, sem chegar à deriva;
  - linhas refeitas pela deriva;
  - células ou bloco não refeitos, porque as letras não fecharam;
  - página escaneada com mescla ou cabeçalho de várias linhas, que ficam sem prova.

  O alerta não entra de novo se já está lá. O resumo da montagem mostra a linha 📊 e as páginas
  dos alertas.
- **Itens**: as etapas seguintes alinham o `.md` pelos itens, então a lista acompanha o `.md`:
  - o bloco convertido troca o item da tabela por itens de texto com caixa;
  - o título entra como item antes da tabela;
  - a tabela juntada sai da lista.

  O `ctx.itens` só é gravado no fim, se a etapa inteira deu certo.
- **Resultado** (remontagem de 31/10/2026):
  - Core Rulebook, 342 tabelas:
    - 258 sem nada a ajustar, que saem byte a byte como antes;
    - 38 exportadas com a mescla e o cabeçalho como no livro;
    - 12 com células refeitas pelo PDF, entre elas as das págs. 18, 37, 115, 497 e 500;
    - 2 índices refeitos linha a linha;
    - 39 blocos convertidos em texto;
    - 1 título tirado do cabeçalho ("Wand Costs").

    15 tabelas recebem alerta. Os links do sumário continuam 121 de 122. A etapa leva ~20 s.
  - Bestiary 1, 111 tabelas:
    - 14 com células refeitas;
    - os 2 índices refeitos linha a linha;
    - 39 blocos convertidos em texto;
    - 13 títulos tirados (as tabelas de encontro, págs. 325-328);
    - os 3 pedaços do índice de variantes (págs. 322-323) juntados;
    - 11 letras e números que o Docling tinha perdido recuperados, em 3 blocos.

    4 tabelas recebem alerta, e o bloco da pág. 126 continua tabela: falta um "e" no fim da
    caixa.
  - O PDF sintético `misto` (tabela simples com bordas, nativa e escaneada) sai como antes, sem
    alerta.
- **O que ainda falha**:
  - quando o Docling junta duas colunas (págs. 53, 63 e 130 do Core), a etapa só alerta:
    refazer a grade das colunas fica para depois;
  - a linha do PDF partida entre linhas da tabela, sem chegar à deriva, só tem alerta;
  - a tabela de célula rica (pág. 292 do Bestiary) não é refeita;
  - em página escaneada, sem prova no PDF, valem só a exportação e o alerta;
  - não há controle de outro desenho de livro: só os dois da Paizo e o PDF sintético.

**Caracteres e traços** (`normalizar_caracteres`, no `montagem\caracteres.py`, no processo pai,
depois das tabelas e antes dos títulos). O leitor padrão do Docling (docling-parse) lê
o PDF glifo a glifo e deixa no texto o que o InDesign pôs lá sem aparecer na página. O pypdfium2,
que já está na montagem, lê o mesmo texto sem esses resíduos e com o traço certo: por isso ele
serve de prova. Os nomes abaixo ficam no `caracteres.py`.
- **Por que nessa posição**: a etapa das figuras acha o ponto de corte pelo texto cru do JSON e
  precisa do `.md` sem mudança. Os títulos e os links precisam do texto limpo, senão o destino do
  link leva o caractere invisível. A etapa não muda nenhuma letra nem número, e as chaves de
  comparação (`chave_texto`) só usam letras e números: o alinhamento com o JSON não muda.
- **Invisíveis** (`limpar_linhas`, sem o PDF, em todo trecho):
  - soft hyphen (U+00AD), o hífen discricionário do InDesign. Nos livros da Paizo, vem depois da
    1ª letra (`e<U+00AD>ffects`, `m<U+00AD>aterial`; a notação representa o caractere), para a
    palavra não ser hifenizada, e às vezes encosta num travessão (`1/day<U+00AD>-summon`). Sai;
  - U+0008, o tab de recuo à direita do InDesign, entre o nome e o "CR" do bloco de estatística
    (`Pit Trap⌫CR 1`). Vira espaço, e a linha que só tinha ele some, com uma linha em branco. Na
    tabela, a célula volta à largura que tinha (`realinhar`);
  - U+200B, U+2060 e U+FEFF saem;
  - outro caractere de controle, de formato, de uso privado ou sem atribuição, e o U+FFFD, fica
    no texto e entra no aviso ⚠️, com as páginas. O tab fica: na tabela de página nativa, a
    etapa das tabelas, que roda antes, já refez a célula.
- **A regra dos traços** (`saida_do_traco`): travessão é `—` (pontuação, e "nulo" em `DR 10/—`,
  `Con —` e nas células das tabelas); meia-risca e sinal de menos são `-` (conta e intervalo:
  `1d4-1`, `-2 size`, `19-20`), fora a meia-risca com espaço dos dois lados e letra antes e
  depois, que é pontuação e fica `–` (`entre_palavras`). A regra segue a tipografia, não o
  Pathfinder: nos dois livros medidos, todo travessão é pontuação ou "nulo", e toda meia-risca é
  conta ou intervalo. A meia-risca que já está no `.md` segue a mesma regra, em qualquer trecho,
  menos no começo da linha seguida de espaço ou do fim dela, onde `-` viraria item de lista ou
  régua do Markdown (`-5` vira, `- ` não).
- **O fluxo**: as duas buscas abaixo comparam o PDF e o `.md` só pelas letras e números, em
  minúsculas e em sequência (`analisar_pagina_pdf`, `fluxo_das_linhas`). Espaço, pontuação,
  barra de tabela e quebra de linha não contam, e entidade HTML do `.md` (`&#124;`) fica de fora.
  Um traço é identificado pelas `CONTEXTO` letras e números de cada lado dele.
- **Traço no meio da linha** (`devolver_tracos`, só nos trechos nativos): o docling-parse lê
  travessão, meia-risca e hífen como `-` (no Core, só a largura do glifo muda: 8,5, 4,2 e 3,2 pt).
  Cada `-` do `.md` vira o sinal do traço do PDF com o mesmo contexto dos dois lados, em
  qualquer página do trecho (e nas de outro trecho cujas linhas a etapa das tabelas trouxe,
  `ctx.paginas_extras`), da mais perto da linha para a mais longe (`tipos_do_traco`,
  `por_distancia`): a linha que não casou com item do JSON herda a página da linha de cima, às
  vezes várias páginas atrás (nos apêndices do Bestiary, até 3). Se não achar, vale o contexto de
  um lado só, mas só na página da linha: é o que pega a célula `—` de tabela cuja vizinha está em
  outra ordem no PDF. Sem par, ou
  com pares de sinais diferentes, fica `-`. Ficam de fora marcador de lista, separador de tabela,
  código, fórmula, comentário, figura e o ` - ` com que o docling-core junta as linhas de um
  cabeçalho de tabela (`SEPARADOR_DE_CABECALHO`: "Treasure per Encounter - Slow"), que não
  existe no PDF.
- **Traço que fechava a linha** (`devolver_quebras`, só nos trechos nativos): o Docling trata
  todo `-` no fim de uma linha como hifenização, tira o sinal e cola as metades
  (`mind-|affecting` vira `mindaffecting`, `encounter—|the` vira `encounterthe`, `13–|11` vira
  `1311`). O pypdfium2 mostra o sinal que fechava a linha (`analisar_pagina_pdf`). A forma colada
  é achada pelo contexto do traço no PDF, com nada entre as duas metades no `.md`
  (`onde_colou`), e ganha o sinal de volta. A busca parte das páginas do trecho no PDF e procura
  no `.md` do trecho inteiro, da página mais perto para a mais longe. Pelo contexto, e não pela
  palavra, um `14` legítimo não recebe o `1–|4` de outro ponto da página. O contexto pode se
  repetir no trecho: uma composta comum (`spell-like`), às vezes já com o hífen, ou um número
  (`of 1–|4` e um `of 14` legítimo). Então ele cresce, até `CONTEXTO_MAX` de cada lado,
  enquanto sobra mais de uma ocorrência. Se ainda sobram várias, a forma colada só vale se
  nenhuma outra for a mesma passagem sem nada colado, que pode ser a quebra de verdade que o
  Docling não colou. Quando o pypdfium2 marca o hífen como hifenização (U+FFFE, já sem a quebra
  de linha), decide a prova do próprio livro (`decidir_hifenizacao`):
  - a forma com hífen no meio de uma linha ou a forma junta, em outro ponto do livro: vence a que
    aparece mais;
  - sem nenhuma das duas, maiúscula depois (`Spell-Like`, `Two-Weapon`) dá hífen;
  - sem prova, vale a tendência do livro (`evidencias_do_livro`): se, das hifenizações com prova,
    pelo menos `COMPOSTAS_MIN_FRACAO` (e no mínimo `COMPOSTAS_MIN_CASOS`) são de palavra composta,
    ganha hífen; senão, fica junta. As sem prova que mudaram, ou que ficaram juntas, entram no
    aviso ⚠️, como ficaram.
- **Página escaneada** não consulta o PDF: a camada de texto dela, se houver, é o OCR do scanner,
  não o que está no `.md`.
- **Resultado** (remontagem de 31/10/2026):
  - Core Rulebook: 713 soft hyphens e 32 U+0008 tirados; 2.637 travessões no meio da linha e 163
    traços de fim de linha devolvidos (45 travessões). 9 hifenizações ficaram juntas pela prova
    (`num|ber`, `reli|gion`, `Long|sword`), e 30 sem prova ganharam hífen pela tendência (77 de
    86 com prova são compostas). Dos 2.743 travessões do PDF, ~98% voltaram;
  - Bestiary 1: 2 soft hyphens e 51 U+0008 tirados; 1.031 travessões e 125 traços de fim de linha
    (28 travessões); 40 sem prova ganharam hífen (56 de 56). Dos 1.064 travessões, ~99,5%;
  - conferido nos dois: tirando invisíveis, traços e espaços, o texto é idêntico ao de antes;
    todo hífen novo entre duas palavras está no PDF; e cada travessão ou meia-risca novo tem, no
    PDF, os mesmos caracteres em volta, fora 13 células de tabela e itens de lista cuja ordem o
    Docling mudou. A conferência foi feita por scripts fora do repositório, sobre o `.md` inteiro.
- **O que ainda falha**:
  - hifenização de verdade, sem prova, num livro que tende a palavra composta ganha hífen: no
    Core, `subcat-egory` (pág. 114);
  - hífen suspenso no fim da linha (`Dexterity- and Strength-based`, pág. 151) sai
    `Dexterity-and`: o pypdfium2 não mostra o espaço;
  - ~2% dos travessões do Core ficam `-`: sem par no PDF (ordem de leitura diferente, tabela) ou
    com pares de sinais diferentes (20 no Core);
  - linha de tabela com parte dos `—` devolvidos e parte não (`| Strength | - | - | -2 | ... | — |`),
    quando a ordem das células no `.md` difere da do PDF;
  - página escaneada: travessão e hífen colado ficam como o OCR leu (item 10 do `todo.md`).

**Níveis dos títulos** (`ajustar_titulos` e `aplicar_niveis`, no `montagem\titulos.py`, no
processo pai). O Docling não dá nível: todo título sai `##`. O nível vem dos marcadores do PDF, o
sumário do painel lateral do leitor. Os nomes abaixo ficam no `titulos.py`, menos os que outra
etapa também usa, que ficam no `montagem\documento.py`: `alinhar_linhas`, `itens_da_unidade`,
`SEMELHANCA_MIN`, `PREFIXO_MIN` e `DISTANCIA_MAX_PAGINAS`.
- **Por que na montagem**: os trechos são convertidos como PDFs separados, e esses PDFs não levam
  os marcadores. Por isso o ajuste usa o PDF inteiro e o JSON salvo de cada trecho, sem nada do
  Docling: só pypdfium2 e o JSON lido como dicionário.
- **Página de cada linha**: `alinhar_linhas` casa os itens da árvore `body` do JSON com as linhas
  do `.md`, na ordem. O texto de dentro de figura fica de fora, porque o Docling não o exporta;
  só entra o que a etapa do texto das figuras recuperou. Linha sem item herda a página da linha
  de cima.
- **Casamento** (`casar_marcadores`): nome igual (também sem parênteses: "Heal (Wis)" casa com
  "Heal"), quase igual (difflib ≥ `SEMELHANCA_MIN`) ou, numa segunda passada, um nome que é o
  começo do outro (`PREFIXO_MIN`). Sempre a até `DISTANCIA_MAX_PAGINAS` páginas. Nem no "quase
  igual" nem no "começo do nome" casa o marcador que é o nome do título mais um índice de série
  (`INDICE_DE_SERIE`: "Spells - A", "Spells-B", "Itens 2", "Itens - 10"). Esse marcador é
  navegação: casado com o título "Spells", ele empurrava as ~600 magias para `####`.
- **Título sem marcador**:
  - pega o nível do seu estilo (tamanho efetivo, fonte, peso, lidos do PDF) quando pelo menos
    `ESTILO_MIN_TITULOS` títulos casados desse estilo concordam em `ESTILO_MIN_CONCORDANCIA`;
  - senão, fica um nível abaixo do último título de nível conhecido;
  - nunca vira `#`.
- **Marcador sem título no texto** (o nome está na arte), até `INSERIR_ATE_NIVEL`, entra como
  título:
  - capítulo: antes do primeiro item da página dele;
  - seção: a busca fica na página dela, depois do último título casado que vem antes dela no
    sumário e antes do primeiro que vem depois. O título de tabela não conta como limite de
    baixo, porque a tabela "flutua" na ordem de leitura (o título de tabela é reconhecido pela
    linha seguinte, que é tabela). Dentro desse intervalo, o título entra antes da primeira
    figura que não encoste na borda (as da borda são decoração); senão, antes de um parágrafo
    que comece com o nome dela; senão, antes do título que vem depois; senão, no começo do
    intervalo;
  - sem linha casada a até `DISTANCIA_MAX_PAGINAS` páginas (página só com figura, texto simples,
    JSON perdido): entra no começo do `.md` do trecho, se a página do marcador for a primeira do
    trecho; senão, não entra.
- **Trecho dividido**: quando o Docling cai num trecho, `converter_trecho` divide o trecho ao
  meio, e cada pedaço grava o seu JSON com o próprio id. Já o `.md` sai com o id do trecho
  inteiro. `itens_da_unidade` refaz essa mesma divisão para achar os JSONs.
- **Título quebrado em duas linhas** (`juntar_titulos_quebrados`, logo depois do casamento): dois
  títulos seguidos, só com linha em branco entre eles, que juntos formam o nome de um marcador
  perto da página viram um só, casado com ele. Exemplos: `## MOVEMENT, POSITION,` +
  `## AND DISTANCE`, e `### Disable Device` + `### (Dex; Armor Check Penalty; Trained Only)`. Se
  o 2º pedaço tinha casado sozinho com outro marcador, esse marcador é solto. Sem um marcador que
  cubra os dois pedaços, nada é juntado, porque dois títulos seguidos podem ser dois de verdade.
- **Fechamento de saltos**: no fim, nenhum título fica mais de um nível abaixo do pai. É isso que
  resolve os marcadores só de navegação, como "Spells - A".
- **Resultado no Core Rulebook**: 1.532 títulos pelo marcador, 421 pelo estilo, 862 abaixo do
  anterior, 22 inseridos (17 capítulos, 5 seções) e 5 juntados. Antes da etapa do texto das
  figuras, eram 1.512 pelo marcador, 419 pelo estilo e 37 inseridos (17 capítulos, 20 seções).
- **O que ainda falha**:
  - títulos falsos: cabeçalho de página ("Getting Started 1"), o logo lido como "{JATHrinDER";
  - a posição do título inserido é estimada: sem figura, parágrafo com o nome ou título
    vizinho casado, ele pode cair algumas linhas fora (no Core Rulebook, "Table 4–3: Skill
    Summary" entra depois da tabela).
- **Sem marcadores**: nada muda, e todo título continua `##`. A fase 2 combinada com o Will é usar
  a página de sumário impressa mais a calibração pela fonte. Dá para medi-la no Core Rulebook,
  usando os marcadores como gabarito.
- **Para iterar sem GPU**: `testes\remontar_titulos.py` roda o ajuste sobre um progresso salvo e
  grava o resultado onde você mandar.

**Links no sumário** (`links_no_sumario`, no `montagem\sumario.py`, no processo pai, depois dos
níveis). Funciona com ou sem marcadores. A comparação de nomes e o `DISTANCIA_MAX_PAGINAS` vêm do
`montagem\documento.py`.
- **Onde está o sumário**: o primeiro título nas primeiras `SUMARIO_ATE_PAGINA` páginas cujo nome
  está em `NOMES_DE_SUMARIO` ("Table of Contents", "Contents", "Sumário", "Índice"...). As
  entradas vão até o próximo título.
- **Entradas**:
  - célula de tabela seguida de uma célula com número (o Core Rulebook saiu assim);
  - ou texto corrido. Com pontinhos guia, cabem várias entradas na mesma linha, porque o Docling
    junta as linhas do sumário num parágrafo só. Sem pontinhos, é uma entrada por linha,
    terminada em número.
- **Título de cada entrada**: o critério de nome é o mesmo dos marcadores: igual, quase igual ou
  começo do outro. Vale também a entrada abreviada, cujas palavras aparecem em ordem e somam
  pelo menos metade das do título ("Movement and Distance" em "Movement, Position, and
  Distance"). Um nome exato e único decide sozinho. Os outros casos usam a página impressa
  mais o deslocamento entre a numeração impressa e a do PDF, estimado pelos nomes únicos, com
  tolerância de `DISTANCIA_MAX_PAGINAS`.
- **Formato**:
  - modo 1, Obsidian: `[[#Título|texto]]`, com `\|` dentro de tabela. O título vai sem
    `# | ^ : [ ] %%`. Se um título anterior tem o mesmo texto, o link usa o caminho
    `Capítulo#Seção#Título`. Se nem o caminho desambigua (PDF sem marcadores, tudo `##`), a
    entrada fica sem link;
  - modo 2, GitHub e VS Code: `[texto](#slug)`, com a mesma regra do github-slugger
    (minúsculas, pontuação removida, cada espaço vira hífen, repetidos com `-1`, `-2`).
- **Resultado no Core Rulebook**: 121 das 122 entradas. Só "Spell Lists" fica sem link, porque
  não existe como título: a seção começa direto no texto, e o nome deve estar na arte. Ligar a
  entrada ao título principal da página indicada (seria "## BARD SPELLS") foi descartado pelo
  Will: sem título correspondente, fica sem link.
- **Conferido no Obsidian pelo Will (23/10/2026)**: link simples (`[[#Bard\|Bard]]`), caminho
  para título repetido (`[[#Chapter 15 - Magic Items#Armor\|Armor]]`) e título com dois-pontos
  (`[[#Appendix 1 Special abilities\|...]]`), todos dentro da tabela. O modo 2 não foi
  conferido no GitHub nem no VS Code.

## Correções em relação ao original: não reverter

Estas correções também estão descritas na docstring do topo do `pdf2md.py` e na seção "Correções
em relação ao original" do `README.md`. Se mudar algum comportamento, atualize os três lugares.
Na coluna "Onde", os módulos ficam em `conversor\`.

| Correção | Onde | Por quê |
|---|---|---|
| `do_cell_matching = True` sempre | `criar_conversor` (`processo_docling.py`) | com `False` e OCR forçado, o docling 2.142 devolve a tabela com as células vazias (teste A/B em `testes\teste_cell_matching.py`) |
| `SALVAR_FIGURAS` passado ao filho | `Vigia.iniciar` (`vigia.py`), `_processo_docling` (`processo_docling.py`) | `--sem-figuras` não fazia efeito, por causa da regra do spawn |
| o filho reinicia a cada `"erro"` | `converter_trecho` (`conversao.py`) | um erro de CUDA deixa a GPU inutilizável até o processo morrer; antes, o resto do PDF virava texto simples |
| `ABORTAR_APOS_FALHAS_SEGUIDAS = 5` | `converter_trecho` (`conversao.py`) | uma falha geral (sem internet no primeiro download, problema de GPU ou de disco) gravava o PDF inteiro como texto simples, e a retomada nunca refazia |
| página faltando em `result.pages` vira erro | `_Docling.converter` (`processo_docling.py`) | com `PARTIAL_SUCCESS`, o Docling descartava páginas e elas sumiam do Markdown sem aviso |
| `VERSAO_CACHE` passou de 2 para 3 | `config.py` | invalida o progresso feito com o script antigo |
| texto de dentro das figuras volta ao `.md` | `montagem\figuras.py` (a antiga seção TEXTO DE DENTRO DAS FIGURAS), `itens_do_trecho` (`montagem\documento.py`), `processar_pdf` [3/3] (`processamento.py`) | o Docling deixa como filha da figura a linha que a caixa da arte engloba, e o Markdown não a exporta; no Core Rulebook sumiam parágrafos (págs. 414-417 e 446) e cinco títulos de perícia |
| tabelas como no livro, células erradas refeitas pelo PDF, bloco em texto e alerta na ambígua | `montagem\tabelas.py`, `processar_pdf` [3/3] (`processamento.py`) | o docling-core repetia o texto da mescla em cada coluna e achatava o cabeçalho de duas linhas com ` - `; o docling-parse não separa palavra na tabulação (`Ability⇥Bonus`, `1 +1`, `Day -` nas págs. 18 e 37 do Core Rulebook); a grade dos índices escorregava; 57 blocos de estatística, magia e item saíam como tabela de 1 ou 2 colunas, fora de ordem; a figura partia a tabela em pedaços sem cabeçalho |
| caracteres invisíveis saem e os traços voltam pelo texto do PDF | `montagem\caracteres.py`, `processar_pdf` [3/3] (`processamento.py`) | o soft hyphen e o U+0008 do InDesign ficavam no `.md` (713 e 32 no Core Rulebook) e atrapalhavam busca e destino de link; o docling-parse lê travessão como `-` (`DR 10/-`), e o Docling engolia o traço de fim de linha (`mindaffecting`, `Table 1311` no lugar de 13–11) |
| títulos no nível dos marcadores do PDF | `montagem\titulos.py` (a antiga seção NÍVEIS DOS TÍTULOS), `processar_pdf` [3/3] (`processamento.py`) | o Docling marca todo título como `##`; no Core Rulebook eram 2.798, todos iguais |
| links no sumário do livro (`PDF2MD_LINKS_SUMARIO`) | `montagem\sumario.py` (a antiga seção LINKS NO SUMÁRIO), `main` (`entrada.py`), `.env.exemplo` | o Will lê no Obsidian e queria navegar pelo sumário; o modo 2 serve ao GitHub/VS Code. Fica atrás de variável para não mudar a saída do João |
| `PDF2MD_FIGURAS` e `--com-figuras` | `main` e `ler_argumentos` (`entrada.py`), `.env.exemplo` | no Core Rulebook saíram 445 PNG, a maioria de arte e de número de página. O Will quer sem figuras, e o João, com: por isso a constante continua `True` e o `.env` do Will desliga |

Para ver o que mudou em relação ao original até a separação em módulos (a tag
`antes-dos-modulos`, o último commit com o script num arquivo só):
`git diff $(git rev-list --max-parents=0 HEAD) antes-dos-modulos -- converter_gpu3.py`.
Daí em diante, o histórico está nos módulos: `git log antes-dos-modulos.. -- pdf2md.py conversor`.
Desde a separação, toda mudança entra nos módulos. O João confirmou em 29/10/2026 que não havia
versão dele feita fora do repositório.

## Problemas conhecidos, deixados sem correção de propósito

- **Tempo limite enorme**: 900 s + 180 s por página. Se uma página trava sem derrubar o processo,
  um trecho de 32 páginas só é dado como travado depois de ~1h50. Depois disso, cada metade do
  trecho volta a esperar o tempo limite dela. No total, uma única página travada pode custar
  cerca de 5 horas.
- **Código de saída**: quando os PDFs são passados na linha de comando, um PDF com erro é só
  registrado na lista `com_erro` de `main`, e o processo termina com código 0. Só o modo
  interativo termina com 1.
- **Colisão de nomes**: dois PDFs de mesmo nome, vindos de pastas diferentes e gravados com o
  mesmo `-o`, sobrescrevem um ao outro.
- **OCR só em inglês** (`IDIOMAS_OCR = ["en"]`). Para PDF escaneado em português, use
  `["en", "pt"]`; o EasyOCR baixa o modelo latino na primeira vez. Páginas nativas não passam por
  OCR. Mudar essa constante invalida o progresso salvo.
- **Camada de texto embaralhada**: se a fonte não tem mapa Unicode, a página é classificada como
  NATIVA e o texto sai como lixo. Contorno: `-m escaneado`. O modo vale para todas as páginas
  selecionadas.
- **`force_full_page_ocr` está obsoleto** no docling 2.142. Ainda é aceito e vira
  `mode=OcrMode.FULL_PAGE`. Se uma versão nova remover o parâmetro, `criar_conversor` quebra nos
  dois `EasyOcrOptions`.
- **Docstring**: o hardware descrito na docstring do `pdf2md.py` é o do João.

## Desempenho (referência)

- A primeira execução numa máquina sem os modelos baixa ~1,2 GB: layout heron 164 MB, TableFormer
  342 MB, CodeFormula 610 MB, EasyOCR 87 MB.
- O PDF sintético de 6 páginas leva ~15 s, já contando a carga dos modelos.
- No Core Rulebook (livro de RPG de 64 MB, out/2026), numa RTX 5070, com `FORMULAS_EM_LATEX = True`
  e as figuras ligadas, a conversão ficou em ~6 páginas nativas por minuto.
- Opções que podem acelerar, todas sem medição aqui:
  - `FORMULAS_EM_LATEX = False`. O CodeFormula é o modelo mais pesado, mas só roda no que o layout
    marca como fórmula. O ganho depende do livro.
  - Um `IMAGES_SCALE` menor.

  Meça antes e depois, de preferência com `-p` num trecho curto. As duas opções invalidam o
  progresso salvo.

## Testes

Não há pytest. Os testes geram um PDF sintético e rodam o script de verdade, na GPU.
- **A saída dos testes vai para o scratchpad da sessão**, nunca para a pasta de entrada nem para a de saída.
- Rode cada teste com a pasta atual dentro do scratchpad, para o `pdf2md_crash.log` cair lá.
- Antes de qualquer teste, confira se há conversão rodando (seção "Antes de mexer").

O gerador é `testes\gerar_pdf_teste.py <destino.pdf> [misto|figura|nativo6|marcadores|sumario|sumario_sem_marcadores]`. Ele usa
só a CPU e leva segundos. O PDF sai um pouco diferente a cada execução (o pdfium grava um ID
novo), mas o conteúdo é o mesmo:
- `misto` (padrão): a página 1 tem texto digital e uma tabela 4×3 com bordas. A página 2 é a
  página 1 renderizada a 200 DPI como imagem, sem camada de texto, e por isso é classificada
  como escaneada.
- `figura`: igual ao `misto`, mais um gráfico de barras (uma imagem) na página 1.
- `nativo6`: seis cópias da página 1 digital.
- `marcadores`: 3 páginas com sumário de 3 níveis.
  - Página 1: abertura do capítulo 1, sem título no texto (o nome só está no marcador).
  - Página 2: "Ability Scores" em 18 pt e seis atributos em 13 pt, todos com marcador. O
    marcador de "Constitution" tem um erro de digitação ("Constitutoin").
  - Página 3: "Chapter 2 - Gear", com título no texto e marcador; "Equipment" com marcador;
    "Longsword" em 13 pt e "Construction" em 10 pt, os dois sem marcador.
- `sumario`: 3 páginas.
  - Página 1: página de sumário em texto corrido, com pontinhos guia. A numeração impressa está
    uma página atrás da do PDF.
  - "Strength" existe nas páginas 2 e 3, e a entrada "Missing Section" não tem título.
  - Marcadores de 2 níveis.
- `sumario_sem_marcadores`: o mesmo, sem os marcadores.

**Regressão com páginas reais** (`testes\teste_regressao.py`). Serve para saber se uma mudança
alterou a saída sem converter o livro inteiro, que leva horas. Compara a saída de agora com a
referência guardada em `<fixtures>`, fora do repositório (o caminho, cada um anota no seu
`CLAUDE.local.md`).
São duas bases, cada uma com o PDF e uma pasta `referencia\` no formato da saída do conversor:
- `core_completo`: o Core Rulebook inteiro. A referência é a conversão de 23/10/2026, remontada
  em 31/10/2026, com a etapa dos caracteres.
- `core_amostra`: 33 páginas difíceis do livro, com os marcadores do livro que caem nelas. O
  `mapa.json` diz a página original e o motivo de cada página: capitular, palavra partida, tabela
  ruim, logo, texto dentro de figura, campo de magia, caractere de controle, escaneada de nota
  baixa, controles que não podem mudar.

Os modos:
- `montagem`, sem GPU, ~1,5 min: remonta as duas bases a partir do progresso salvo e compara o
  `.md`. Rode **sempre** que mexer no script.
- `conversao`, GPU, ~4 min: converte a amostra do zero e compara o `.md` e o CSV. Rode quando a
  mudança passa pelo Docling (opções em `criar_conversor`, processo filho, figuras, tabelas) ou
  muda o `VERSAO_CACHE`. Duas conversões seguidas dão o mesmo `.md`, mas as notas do CSV variam
  na 3ª casa decimal: por isso o CSV é comparado com `TOLERANCIA_CSV` (0,01). O JSON não é
  comparado, porque muda a cada conversão (`binary_hash` e caixas de figura e tabela com
  variação de centésimos de ponto).
  A referência da amostra é a conversão de 29/10/2026, no Python 3.12 com torch 2.11.0+cu128,
  com o `.md` remontado em 31/10/2026, com a etapa dos caracteres. A anterior,
  do Python 3.14 com torch 2.14.1+cu130, tinha um `<!-- image -->` a mais, no meio da tabela de
  Perception, e o Will aceitou a troca. A conversão leva ~250 s, menos a primeira depois de
  instalar o torch, que leva ~300 s.
- `tudo`: os dois.

Diferença sai como resumo na tela e diff inteiro num arquivo na pasta de trabalho. Se a
diferença é a esperada, `--atualizar` troca a referência, **só com o OK do Will**. A amostra
não precisa sair certa, só igual à da rodada anterior: o sumário dela acha poucos links, porque
quase todos os títulos ficaram de fora.

Na amostra, 27 das 33 páginas saem do Docling idênticas às do livro inteiro. As outras 6 (págs.
6, 11, 99, 245, 421 e 462 do livro) diferem só porque o Docling junta o parágrafo que continua
na página seguinte, e na amostra a página seguinte é outra: na pág. 11 ele emendou o parágrafo
com o texto da pág. 17. Para medir um defeito específico, prefira as páginas idênticas ou o
`core_completo`.

Para refazer as fixtures, use `testes\gerar_fixtures_core.py <pdf do livro> <pasta de saída da
conversão do livro> <fixtures>`. O script pula a base que já existe. A referência da amostra sai
depois, de `teste_regressao.py ... conversao --atualizar`. O pdfium não grava marcadores, então o
gerador os acrescenta ao PDF numa atualização incremental e confere que são os do livro.

Depois de mexer no script, rode `.venv\Scripts\python.exe -m compileall -q pdf2md.py conversor`,
a regressão e o teste que cobre a mudança. O `compileall` compila a pasta inteira, e o
`py_compile` precisaria de cada arquivo na linha de comando. Nos comandos, `<pasta do script>` é a
raiz do repositório, onde fica o `pdf2md.py`:

| Teste | Como rodar | Resultado esperado |
|---|---|---|
| Fumaça | PDF `figura` com as três variáveis | 1 página nativa e 1 escaneada; as duas tabelas preenchidas (linha North com 1,200 e 1,850); `p00001_01.png` e `p00002_01.png` referenciados; código 0; ~30 s |
| Sem figuras | o mesmo PDF, com `PDF2MD_FIGURAS=0` (ou com `--sem-figuras`) | só o marcador `<!-- image -->`, nenhuma pasta `_imagens` e `"figuras": false` no manifesto |
| Linha de comando vence | o mesmo PDF, com `PDF2MD_FIGURAS=0` e `--com-figuras` | figuras como na fumaça |
| Marcadores | PDF `marcadores` com as três variáveis | linha "9 pelo marcador, 1 pelo estilo da fonte, 1 abaixo do anterior; 1 inserido(s)". No `.md`: `# Chapter 1 - Testing` antes do primeiro parágrafo, `## Ability Scores`, os seis atributos em `###` (Constitution inclusive), `# Chapter 2 - Gear`, `## Equipment`, `### Longsword` e `#### Construction`. A fumaça, sem marcadores, continua toda em `##` e sem a linha 🔖 |
| Links no sumário | PDFs `sumario` e `sumario_sem_marcadores` pelo `pdf2md.cmd`, com `PDF2MD_LINKS_SUMARIO=1` no `.env` (modo 1); o modo 2 pela remontagem sem GPU, com `PDF2MD_LINKS_SUMARIO=2` | com marcadores, "4 de 5 entradas" nos dois modos: o 2º Strength vira `[[#Gear#Strength\|Strength]]` no modo 1 e `#strength-1` no 2. Sem marcadores, "3 de 5" no modo 1 (o 2º Strength fica sem link) e "4 de 5" no 2. "Missing Section" sempre sem link. Os PDFs `marcadores` e `figura` mostram "Página de sumário não encontrada" |
| Remontagem sem GPU | `testes\remontar_titulos.py <pasta do script> <pdf> <pasta _docling> <md de saída>`, com `$PY -I -X utf8` | grava o `.md` remontado com o texto das figuras, as tabelas, os caracteres e traços e os níveis, e mostra as mesmas linhas 🖼️, 📊, 🔤, 🔖 e 🔗 da montagem. No Core Rulebook leva ~90 s e, com `PDF2MD_LINKS_SUMARIO=1`, sai idêntico ao `_completo.md` da remontagem pelo `pdf2md.cmd` |
| Caracteres e traços | `testes\teste_caracteres.py <pasta do script> [<pdf> <pasta _docling>]...`, com `$PY -I -X utf8`, sem GPU | "✅ Tudo certo" e código 0. O sintético confere soft hyphen, U+0008 em título, parágrafo e célula de tabela, meias-riscas, caractere desconhecido e controles (×, °, ½, acento, tab, hífens e notações). Com o texto de uma página no formato do pypdfium2, confere o travessão no meio da linha e na tabela, o traço de fim de linha, as saídas da hifenização e a tendência do livro, e os casos da revisão: número legítimo (`DC 14`, e um `14` com o mesmo contexto curto) e entidade HTML intocados, quebra de página sem linha atribuída, página distante no trecho, contexto repetido já com hífen, separador do cabeçalho de tabela, um lado só na página vizinha, U+0130 e meia-risca no começo da linha. Em todos, que rodar de novo não muda nada e que nenhuma letra ou número muda. Com o Core Rulebook e o Bestiary 1, confere os exemplos do TASK-435, os mesmos invariantes e os links do sumário; ~1min40 os dois |
| Tabelas | `testes\teste_tabelas.py <pasta do script> [<pdf> <pasta _docling>]...`, com `$PY -I -X utf8`, sem GPU | "✅ Tudo certo" e código 0. O sintético confere a exportação como o docling-core (números à direita, `\|` escapado, cabeçalho achatado), a mescla uma vez só, o cabeçalho de duas linhas, a tabela partida (continua ou não), a família da fonte e o hífen de fim de linha. Com o Core Rulebook e o Bestiary 1, confere o controle (a exportação "como o Docling" igual à do docling-core em todas as tabelas, e a tabela sem nada a ajustar byte a byte igual), que nenhuma letra some de nenhuma tabela mexida (a que sobra é texto que o Docling perdeu: só é contada), que rodar de novo não muda nada, que a etapa dos caracteres continua sem mudar letra, e os exemplos do TASK-434 (págs. 4, 18, 37, 63, 115, 481, 497 e 500 do Core; 5, 132, 322-323 e 327 do Bestiary); ~4 min os dois |
| Texto das figuras | `testes\teste_texto_das_figuras.py <pasta do script> [<pdf> <pasta _docling>]`, com `$PY -I -X utf8`, sem GPU | "✅ Tudo certo" e código 0. O sintético confere emenda, corte do parágrafo emendado entre colunas, título, escape de `&` e `_`, rótulo, legenda e número de fora, os dois modos de figura, que rodar de novo não muda nada e que trecho sem `.md` fica como está. Os cenários de layout conferem título de largura total, dois blocos no mesmo ponto, filhos fora de ordem, linha de estatística, hífen, `charspan` adiantado e lista. Com o Core Rulebook, confere as págs. 414, 416, 417 e 446, as cinco perícias e as magias em `###`; ~30 s |
| Regressão | `testes\teste_regressao.py <pasta do script> <fixtures> <pasta de trabalho> [montagem\|conversao\|tudo] [--atualizar]`, com `$PY -I -X utf8`. A conversão precisa de `HF_HOME` e `EASYOCR_MODULE_PATH` no ambiente | "✅ Tudo igual à referência" e código 0. Diferença dá código 1, com o resumo e o caminho do diff |
| Aborto | PDF `nativo6` com `HF_HOME` apontando para uma pasta vazia, `HF_HUB_OFFLINE=1` e `EASYOCR_MODULE_PATH` vazio | `LocalEntryNotFoundError`, reinício a cada erro, a mensagem "5 páginas seguidas falharam" e nenhum `.md` gravado; ~200 s; termina com código 0 (problema conhecido) |
| Página descartada | `testes\teste_parcial.py <pasta do script> <pdf nativo6> <pasta de saída>` | controle com "6 de 6"; com `document_timeout` de 0,5 s e de 0,001 s, `RuntimeError -> Docling descartou 6 de 6` |
| Cell matching | `testes\teste_cell_matching.py <pdf misto>` | `False` devolve células vazias, `True` preenche. Rode de novo ao atualizar o docling: se `False` passar a funcionar, a correção pode sair |

Exemplo do teste de fumaça na Bash tool. `<scratchpad>` é o scratchpad da sessão e `<repo>` é a
raiz do repositório em caminho absoluto, porque o teste roda com a pasta atual no scratchpad.
`<HF_HOME>` e `<EASYOCR_MODULE_PATH>` são os valores do `.env`:

    S=<scratchpad>/fumaca; mkdir -p "$S" && cd "$S"
    PY=<repo>/.venv/Scripts/python.exe
    $PY -I <repo>/testes/gerar_pdf_teste.py "$S/figura.pdf" figura
    HF_HOME=<HF_HOME> EASYOCR_MODULE_PATH=<EASYOCR_MODULE_PATH> PYTHONUTF8=1 \
      $PY <repo>/pdf2md.py "$S/figura.pdf" -o "$S" > "$S/execucao.log" 2>&1; echo "exit=$?"

Os outros testes:
- **Aborto**: crie a pasta `"$S/hf_vazio"` e rode o mesmo comando trocando as variáveis por
  `HF_HOME="$S/hf_vazio" HF_HUB_OFFLINE=1 EASYOCR_MODULE_PATH="$S/hf_vazio/easyocr"`.
- **`teste_parcial.py` e `teste_cell_matching.py`**: precisam das mesmas três variáveis do teste
  de fumaça. Rode com `$PY -I`.
- **`-I` e acentos**: o `-I` ignora as variáveis `PYTHON*`, inclusive o `PYTHONUTF8`. Script que
  importa o pacote `conversor` e imprime emoji precisa de `-X utf8` junto, ou quebra em cp1252.

## Ao editar o script

- Siga o estilo do João:
  - nomes e comentários em português;
  - constante nova no `config.py` ou, quando só uma etapa da montagem usa, no módulo da etapa.
    O comentário vai na mesma linha, ou acima dela quando precisar de explicação;
  - mensagens ao usuário com emoji;
  - `gravar_atomico` para tudo o que vai para a pasta de progresso.
- Na montagem, os imports só vão de `figuras`, `tabelas`, `caracteres`, `titulos` e `sumario` para
  `documento`, e de `titulos` para `sumario`. O que passar a servir a mais de uma etapa vai para o `documento.py`:
  assim não surge import circular.
- O script aceita várias versões do docling, com `try/except ImportError`, `getattr` e `hasattr`.
  Mantenha esse padrão ao usar uma API nova.
- O original do João é o 1º commit, e a tag `antes-dos-modulos` marca o último commit com o
  script num arquivo só: não reescreva o histórico.
- Comportamento novo ou alterado precisa ser registrado na docstring do topo do `pdf2md.py` e no
  `README.md`.
- **Item do `todo.md` finalizado sai da lista.** O `todo.md` guarda só o que falta fazer. Não
  deixe o item marcado como feito: o histórico fica no git, e o funcionamento, aqui no
  `CLAUDE.md`. Duas ressalvas:
  - o que sobrou sem resolver não some junto com o item. Continua no `todo.md`, como item próprio
    ou dentro de outro item;
  - não renumere os itens que ficam: commits e anotações citam o número deles.
