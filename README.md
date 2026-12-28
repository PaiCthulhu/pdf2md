# Pdf2Md: conversor PDF → Markdown (Docling + GPU)

Converte PDFs com texto digital, escaneados ou mistos em Markdown, com o
[Docling](https://github.com/docling-project/docling) na GPU. Feito para livros grandes,
ilustrados e em duas colunas, como os de RPG. Roda no Windows, com placa NVIDIA.

Criado por João Pagotto e William J. Venancio. Livre para uso não comercial: veja
[Licença](#licença).

## Instalação

1. Instale o [uv](https://docs.astral.sh/uv/) e o driver da NVIDIA atualizado.
   O torch já traz o CUDA: não precisa do CUDA Toolkit.
2. Na pasta do repositório: `uv sync`.
   Cria o `.venv\` com Python 3.12, torch com CUDA, docling e easyocr.
3. Copie `.env.exemplo` para `.env` e ajuste as pastas e os modelos.

## Uso

| Comando | O que faz |
|---|---|
| duplo clique em `pdf2md.cmd` | lista os PDFs da pasta de entrada e grava na de saída |
| `pdf2md.cmd arquivo.pdf` | grava ao lado do PDF |
| `pdf2md.cmd pasta\ -o saida\` | vários PDFs de uma vez |
| `pdf2md.cmd doc.pdf -p 10-50` | só um trecho de páginas |
| `pdf2md.cmd doc.pdf -m escaneado` | força OCR em tudo (ou `-m nativo`) |
| `pdf2md.cmd doc.pdf --recomecar` | ignora o progresso salvo |
| `pdf2md.cmd doc.pdf --com-figuras` | salva as figuras em PNG, mesmo com `PDF2MD_FIGURAS=0` |

Para cada PDF sai: `<nome>_completo.md`, `<nome>_qualidade.csv` (nota por página)
e `<nome>_docling\` (progresso + JSON). Com as figuras ligadas, também `<nome>_imagens\`.
Nas duas pastas, o nome perde os caracteres especiais.

Se interromper (Ctrl+C), rodar o mesmo comando continua de onde parou.

## O que tem aqui

| Caminho | O que é |
|---|---|
| `pdf2md.py` | o script (a entrada do conversor) |
| `conversor\` | o código do conversor, um módulo por responsabilidade |
| `pdf2md.cmd` | lê o `.env` e roda o script com o Python do `.venv\` |
| `.env.exemplo` | modelo do `.env`: pastas de entrada e saída, modelos, figuras, links |
| `pyproject.toml` | dependências (o `uv.lock` trava as versões) |
| `testes\` | gerador de PDF de teste e testes das correções |
| `todo.md` | defeitos conhecidos da conversão e o que falta fazer |
| `docs\arquitetura.md` | por que o código tem a estrutura que tem |
| `CLAUDE.md` | contexto para abrir uma sessão do Claude Code nesta pasta |
| `LICENSE` | a licença (PolyForm Noncommercial 1.0.0) |

Ficam fora do git: `.venv\`, `.env`, `CLAUDE.local.md`, `entrada\` e `saida\`, e as fixtures
do teste de regressão (`testes\teste_regressao.py`). As fixtures são páginas do Core
Rulebook e a saída esperada: não apague e não distribua (é conteúdo do livro).

## Modelos (~1,2 GB, baixados na 1ª execução)

Layout, TableFormer e CodeFormula vão para o cache do Hugging Face (`HF_HOME`), e o
OCR em inglês para o `EASYOCR_MODULE_PATH`. Os dois vêm do `.env`. Sem eles, os modelos
vão para o cache padrão do usuário, no disco do sistema.

## Correções em relação ao original (o 1º commit do repositório)

Detalhes no topo do `pdf2md.py`. Em resumo:

- tabela de página escaneada saía com as células vazias → corrigido
- `--sem-figuras` não fazia efeito → corrigido
- erro de GPU no meio estragava o resto do PDF → o Docling reinicia a cada erro
- falha geral (sem internet, sem modelo) gravava tudo como "texto simples"
  → 5 páginas seguidas falhando abortam o PDF sem gravar o trecho
- página descartada pelo Docling sumia calada → agora conta como falha
- texto preso dentro de figura sumia do .md (a arte engloba linhas da
  coluna, ou o ícone ao lado de um título vira figura) → a prosa e os
  títulos de dentro das figuras voltam ao lugar deles no .md. Rodar de novo
  um PDF já convertido só remonta o .md.
- todo título saía `##` → se o PDF tem marcadores (o sumário do painel
  lateral do leitor), os títulos seguem o nível deles: capítulo `#`, seção
  `##`... Rodar de novo um PDF já convertido só remonta o .md (1 minuto).
- caracteres invisíveis no .md (soft hyphen e o U+0008 do InDesign, que
  atrapalhavam busca e links), travessão trocado por `-` (`DR 10/-`) e traço
  engolido na quebra de linha (`mindaffecting`, `Table 1311` no lugar de
  `13–11`) → os invisíveis saem e, nas páginas com texto digital, os traços
  voltam pelo texto do PDF: travessão `—`, meia-risca e sinal de menos `-`
  (conta: `1d4-1`). Também só na montagem.
- tabela estragada na exportação ou no reconhecimento: texto de célula
  mesclada repetido em cada coluna, cabeçalho de duas linhas achatado com
  ` - ` (`Spells per Day - 1st`), palavras com tabulação numa célula só
  (`Ability⇥Bonus`, `1 +1`, `Day -`), índice com duas entradas numa célula,
  duas colunas juntadas numa só (`1st 2nd`), linha do PDF partida entre duas
  linhas da tabela, tabela inteira numa célula só, bloco de estatística
  marcado como tabela, título dentro do cabeçalho e tabela partida por uma
  figura → a mescla sai uma vez só, o cabeçalho sai em duas linhas como no
  livro, as células erradas são refeitas pelo texto do PDF, as colunas
  juntadas se separam pelos vãos do PDF, a linha partida volta inteira, a
  tabela de uma célula só é refeita, o bloco vira texto, o título sai antes
  da tabela e os pedaços se juntam. Tabela ambígua ganha um comentário
  `<!-- ⚠️ tabela para revisar ... -->` logo depois dela. Também só na
  montagem.
- sumário do livro sem links → cada entrada da página de sumário vira link
  para o título. Variável `PDF2MD_LINKS_SUMARIO`, no `.env`: 0 = sem links
  (padrão do script), 1 = Obsidian, 2 = GitHub/VS Code.
- livro ilustrado gerava centenas de PNG de arte e número de página
  → `PDF2MD_FIGURAS=0` no `.env` desliga as figuras, e `--com-figuras` liga.
  O script continua com figuras por padrão, como o original.

## Cuidados

- Página que falha em TODAS as tentativas (e não é falha em série) fica salva
  como "texto simples" e a retomada não refaz: use `--recomecar`.
- Ao rodar com arquivo na linha de comando, um PDF que deu erro ainda sai com
  código 0 (comportamento original do modo em lote). Confira o log/relatório.
- OCR só em inglês (`IDIOMAS_OCR`). PDF escaneado em português: use `["en", "pt"]`.
  Página com texto digital não depende disso.
- PDF sem fórmula matemática? `FORMULAS_EM_LATEX = False` em `conversor\config.py`
  poupa o modelo mais pesado e pode deixar a conversão mais rápida (não medido).
  Mudar essa constante faz um PDF já convertido recomeçar do zero.
- Ligar ou desligar as figuras (`--com-figuras`, `--sem-figuras` ou
  `PDF2MD_FIGURAS`) faz um PDF já convertido recomeçar do zero.
- Página escaneada não tem traço consertado: sem camada de texto, não há prova
  de qual era o sinal, e o hífen de fim de linha fica colado como o OCR leu.
  Na página nativa, a hifenização sem prova no livro segue a tendência dele e
  aparece num aviso ⚠️ na montagem, para conferir.
- PDF sem marcadores continua com todos os títulos em `##`. Com marcadores,
  ainda sobram títulos falsos (cabeçalho de página, logo) e, quando o nome
  da seção só existe na arte, o título inserido pode cair algumas linhas
  fora do lugar. Título quebrado em duas linhas só é juntado quando os dois
  pedaços formam o nome de um marcador.
- Do texto de dentro das figuras, rótulo curto e legenda ficam de fora de
  propósito. Por isso, um título que o Docling leu como texto comum dentro
  de figura (no Core Rulebook, "Type" e "Drowning") continua faltando.
- Os links do modo 1 só funcionam no Obsidian, e os do modo 2 só no GitHub
  e no VS Code. Entrada do sumário sem título correspondente fica sem link:
  o fim da conversão lista quais.
- Página travada (sem cair) só é detectada no tempo limite: 15 min + 3 min por
  página do trecho (até 32). Ajuste `TEMPO_LIMITE_*` em `conversor\config.py` se
  incomodar.
- No Windows, o torch avisa "NOTE: Redirects are currently not supported in Windows
  or MacOs" quando o Docling carrega. É inofensivo: o conversor não usa esse recurso.

## Licença

[PolyForm Noncommercial 1.0.0](LICENSE). Em resumo (o que vale é o texto da licença):

- **Pode** usar, modificar, fazer fork e redistribuir, para qualquer fim não comercial.
- **Precisa dar o crédito**: quem redistribuir, com ou sem mudanças, leva junto a licença (ou o
  link dela) e a linha `Required Notice` do topo do `LICENSE`, com os nomes dos autores.
- **Não pode** usar para fim comercial. Para isso, fale com os autores.

A licença cobre só este código. O Docling, os modelos e as outras dependências têm as licenças
deles, e os PDFs que você converte continuam sendo de quem tem os direitos.
