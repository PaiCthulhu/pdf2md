# Por que o conversor tem esta estrutura

Em 29/10/2026, o `converter_gpu3.py` (2.364 linhas, um arquivo só) foi separado na entrada
`pdf2md.py` e no pacote `conversor\`, com um módulo por responsabilidade. O `CLAUDE.md` descreve
como cada parte funciona. Este arquivo guarda o porquê das decisões que alguém poderia desfazer
achando que estava arrumando.

## A entrada roda pelo caminho do arquivo, não com `python -m`

- O conversor roda como `python pdf2md.py`, e o código mora no pacote `conversor\`.
- O jeito idiomático seria `python -m conversor`. Só que o `-m` procura o pacote na pasta atual,
  e o duplo clique roda de dentro da pasta de entrada. O `pdf2md.cmd` precisaria de
  `PYTHONPATH`, e quem roda à mão precisaria estar na raiz do repositório.
- O pacote não se chama `pdf2md`: um `pdf2md.py` ao lado de uma pasta `pdf2md\` daria dois
  módulos com o mesmo nome no mesmo `sys.path`.
- O projeto continua com `package = false` no `pyproject.toml`, sem console script. Com o
  `PDF2MD_PYTHON`, qualquer Python que tenha as dependências roda o conversor, sem instalar o
  projeto nele.
- O `pdf2md.py` põe a própria pasta no `sys.path`. Com `-I` (ou `PYTHONSAFEPATH`), o Python não
  põe, e o script num arquivo só funcionava assim.

## A entrada não importa nada no topo

O processo do Docling é criado com `spawn`. No Windows, o `spawn` roda de novo o script
principal, como `__mp_main__`, antes de achar a função alvo. Com os imports dentro do
`if __name__ == "__main__":`, o filho carrega só `conversor`, `config`, `util` e
`processo_docling`, e nada da montagem, que é metade do código. Um import no topo do `pdf2md.py`
desfaz isso sem dar erro nenhum. Para conferir, num interpretador novo:

    python -I -c "import sys; sys.path.insert(0, '<repo>'); import conversor.processo_docling; print(sorted(m for m in sys.modules if m.startswith('conversor')))"

A saída tem de ser só esses quatro.

## Por que existe o `montagem\documento.py`

No script antigo, as seções de figuras, títulos e sumário usavam funções umas das outras nos
dois sentidos:
- figuras usava o alinhamento com o `.md` e as chaves de texto dos títulos;
- os títulos usavam os blocos de texto das figuras;
- o sumário usava a comparação de nomes dos títulos, e os títulos chamavam o sumário.

Separadas uma por arquivo, essas seções se importariam em círculo. O `documento.py` guarda o que
mais de uma etapa usa. A divisão saiu do grafo de nomes: começou por `itens_do_trecho`,
`itens_da_unidade`, `linha_do_item` e `alinhar_linhas` e puxou tudo o que eles usam e tudo o
que duas etapas usam. A regra para manter isso está em "Ao editar o script", no `CLAUDE.md`.

## Como a separação foi conferida

O requisito era a saída idêntica, e por isso a mudança foi provada em três camadas:
1. Um script copiou o texto de cada definição para o módulo dela, sem retocar nada.
2. Outro script comparou a AST (`ast.dump`) de cada definição com a da tag
   `antes-dos-modulos`. A única diferença aceita foi a leitura de `SALVAR_FIGURAS` e
   `LINKS_NO_SUMARIO` como `config.X`. Ele também conferiu, com o `symtable`, que nenhum módulo
   usa um nome que não define nem importa, e que cada import aponta para o mesmo objeto de
   antes. Isso cobre os caminhos que nenhum teste roda: Ctrl+C, tempo limite e queda do filho.
3. Depois vieram a regressão `tudo` e a tabela de testes do `CLAUDE.md` inteira.

Os dois scripts não foram versionados, porque só serviam para essa mudança. Numa outra
reorganização grande, vale repetir o método: mover por script, comparar a AST contra uma tag e
rodar a regressão.

Para manter a cópia idêntica, duas menções à antiga "seção TEXTO DE DENTRO DAS FIGURAS" ficaram
no código: uma num comentário do `config.py` e outra na docstring de `itens_do_trecho`.
