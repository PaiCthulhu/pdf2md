# TODO — qualidade da conversão PDF → Markdown

Diagnóstico registrado em 23/10/2026. Os itens abaixo estão pendentes, e as soluções são sugestões, não mudanças já implementadas nem garantias de recuperação automática.

Item finalizado sai da lista, e os que ficam não são renumerados (ver "Ao editar o script", no `CLAUDE.md`). Por isso a numeração tem lacunas: o item 3, texto descartado dentro de figuras, foi resolvido em 28/10/2026, e o que sobrou dele virou o item 9; o item 7, caracteres invisíveis e resíduos de extração, foi resolvido em 31/10/2026, e o que sobrou dele virou o item 10.

Objetivo: melhorar o conversor para gerar uma base confiável para um vault dos livros de Pathfinder 1e do Will, evitando repetir trabalho manual em cada livro. A coleção tem 765 PDFs, incluindo fichas, mapas e materiais de terceiros; nem todos precisam do mesmo tratamento.

## Base de evidências e convenções

- `<entrada>` e `<saída>` são as pastas de `PDF2MD_ENTRADA` e `PDF2MD_SAIDA` no `.env`. Ficam fora do repositório.
- Markdown analisado, `<saída>/Core Rulebook_completo.md`: 36.016 linhas na versão examinada.
- Relatório de qualidade, `<saída>/Core Rulebook_qualidade.csv`: 578 páginas; 561 classificadas como nativas e 17 como escaneadas. Essa classificação é por página: uma página nativa também pode receber OCR em regiões específicas.
- PDF de origem: `<entrada>/Core Rulebook.pdf`.
- JSONs e Markdown intermediários: `<saída>/Core_Rulebook_docling/unidades/`.
- [Conversor](pdf2md.py) com o [pacote `conversor/`](conversor/), [atalho de execução](pdf2md.cmd) e [orientações do projeto](CLAUDE.md).
- As páginas citadas são as páginas físicas do PDF, contadas a partir de 1, não necessariamente o número impresso no livro. Nos JSONs de trechos, `page_no` é relativo ao trecho: no arquivo que começa em 410, `page_no: 5` corresponde à página física 414.
- As linhas do Markdown são referências da versão examinada e podem mudar após uma remontagem. Localizar também pelo texto citado.
- Houve varredura textual do Markdown, CSV e JSONs e conferência visual de páginas selecionadas. Não houve revisão visual completa das 578 páginas nem auditoria dos demais livros.

Ordem sugerida: figuras necessárias e o título perdido em figura (4 e 9), tabelas (6), rastreabilidade e alertas (8, em paralelo como suporte), depois limpeza recorrente (1, 2, 5 e 10).

## 1. Espaços indevidos dentro de palavras e letras capitulares

- [ ] Investigar e corrigir a separação indevida de palavras sem juntar espaços legítimos.

### O que rolou

Letras capitulares ficaram separadas do restante da palavra: `T he`, `W ith`, `S kills`, `P restige`. Também aparecem palavras partidas como `half lings`, `ref lexes`, `f laring` e `Pathf inder`, prejudicando leitura, busca e futuros links.

### Por que rolou — evidências

- No Markdown, a linha 154 começa com `T he dragon`; a 160, com `T he Pathfinder`; a 464 contém `ref lexes`. Esses exemplos são texto de parágrafo, não títulos Markdown.
- Em `00008-00018_nativa.json`, `T he dragon`, `ref lexes` e `half lings` já estão no campo `text`. Logo, nesses casos, a montagem final apenas reproduz o defeito anterior.
- Na extração direta com pypdfium2, a página 8 contém `The dragon` e a 17 contém `reflexes`, sem os espaços. A imagem da página 8 confirma a letra capitular ornamentada. Isso localiza esses defeitos no caminho de extração/agrupamento do Docling, mas ainda não identifica o componente interno exato que inseriu o espaço.
- Já `half lings` aparece também na extração direta da página 11. Há, portanto, mais de uma origem: não basta atribuir tudo ao OCR ou a uma única etapa.

### Sugestões de como resolver

- Separar o tratamento de capitulares no início de parágrafos do tratamento de palavras partidas no meio do texto.
- Comparar texto nativo, geometria dos caracteres e texto do Docling nos exemplos conhecidos; avaliar um ajuste na extração antes de adotar correções textuais.
- Para pós-processamento, exigir evidência suficiente: posição de capitular, alternativa íntegra no texto nativo ou vocabulário controlado com contexto. Registrar alterações e sinalizar ambiguidades.
- Aplicar a normalização antes de montar destinos de links, para que o texto visível e o destino usem a mesma versão.

### Sugestões do que não fazer

- Não juntar toda letra isolada à palavra seguinte: `A creature`, `I can`, iniciais e variáveis são válidos.
- Não remover indiscriminadamente espaços depois de `f`; palavras legítimas e expressões com `of` seriam afetadas.
- Não forçar OCR no livro inteiro sem comparação de qualidade, custo e preservação de números e símbolos.

### Sugestões de como testar se resolveu

- Criar regressões com as páginas 8, 11 e 17, verificando `The dragon`, `halflings` e `reflexes` nos contextos corretos.
- Incluir controles que devem permanecer iguais: `A creature`, `I can`, iniciais de nomes, `of light` e notação de regras.
- Conferir que uma segunda passagem não altera novamente o texto e que títulos normalizados continuam recebendo links válidos.
- Comparar amostras de outros livros antes de generalizar a regra para a coleção.

## 2. Logos, cabeçalhos e números de página tratados como conteúdo

- [ ] Reconhecer e filtrar elementos de margem sem apagar títulos e regras legítimos.

### O que rolou

O logo do Pathfinder foi lido como texto e virou título. Também sobraram cabeçalhos e números soltos na hierarquia do Markdown.

### Por que rolou — evidências

- Há 45 ocorrências contendo `ATHrinDER`. Exemplos: `#### {JATHrinDER` na linha 3640 e `## {JATHrinDER` na linha 4556.
- Outros exemplos: `## Getting Started 1` na linha 178 e `#### 11` na linha 24345.
- Em `00086-00110_nativa.json`, o logo da página física 93 está como `label: section_header`, no corpo do documento. Seu `bbox` ocupa aproximadamente x=23–132 e y=742–767, junto à margem superior; a imagem da página confirma que é o logo.
- `aplicar_niveis()` ajusta o nível dos títulos recebidos. Não há nessa função uma etapa que rejeite um título por ser um logo ou cabeçalho repetido. Ajustar o nível preserva a classificação incorreta de origem.

### Sugestões de como resolver

- Combinar posição na página, repetição entre páginas e padrão visual/textual, considerando margens alternadas de páginas pares e ímpares.
- Retirar elementos classificados como decoração antes de calcular a hierarquia e os links.
- Permitir perfis por família de layout, com critérios conservadores para editoras e livros diferentes.
- Registrar o que foi removido, com página e motivo, para permitir auditoria e recuperação.

### Sugestões do que não fazer

- Não remover toda ocorrência de `Pathfinder` nem qualquer texto que contenha números.
- Não apagar títulos apenas porque se repetem: `Class Features`, `Description` e `Construction` são repetições legítimas.
- Não usar apenas uma faixa fixa de margem para toda a coleção; títulos reais também podem ficar próximos ao topo.

### Sugestões de como testar se resolveu

- Verificar a remoção do logo na página 93 e dos exemplos de cabeçalho/número citados.
- Testar páginas pares e ímpares, aberturas de capítulos e páginas sem o logo.
- Incluir controles como `Taking 10 and Taking 20`, títulos de tabelas e referências a Pathfinder no texto corrido.
- Comparar a hierarquia e os links antes/depois: retirar um falso título não pode deslocar seções legítimas para pais errados.

## 4. Ausência de diagramas e outras figuras necessárias às regras

- [ ] Permitir preservar figuras úteis ao vault e revisar sua seleção sem exportar obrigatoriamente toda a decoração.

### O que rolou

O Markdown não preservou o diagrama de áreas de magia. Em outros livros, mapas e diagramas podem ser igualmente necessários para compreender ou usar o conteúdo.

### Por que rolou — evidências

- Na página física 216, há uma figura de áreas de magia, registrada em `00206-00222_nativa.json` (página relativa 11).
- Nesse JSON, a figura tem rótulos como `Spell Areas`, `15-Foot Cones` e `30-Foot Lines`. Esses rótulos específicos estão ausentes do Markdown examinado. Rótulos que ocorrem em outro ponto do livro não comprovam que o diagrama foi preservado.
- O `pdf2md.cmd` desta conversão definia `PDF2MD_FIGURAS=0` (hoje, quem define é o `.env`); o manifesto desta conversão registra `figuras: false`.
- `salvar_figuras()` retorna sem salvar quando `SALVAR_FIGURAS` está desligado, e `exportar_markdown()` escolhe o modo de placeholder. Na saída examinada, o diagrama não tem imagem utilizável nem referência para um arquivo salvo.
- A ausência das figuras decorre da configuração de saída. Escolher quais figuras são necessárias é uma decisão adicional, que ainda precisa de critérios e validação.

### Sugestões de como resolver

- Oferecer exportação seletiva ou uma galeria de candidatos para revisão, com página e recorte de cada figura.
- Salvar anexos com nomes estáveis e referências relativas compatíveis com Obsidian.
- Disponibilizar referência à página do PDF quando uma figura necessária não puder ser extraída com qualidade suficiente.
- Considerar perfis para livros de regras, aventuras, mapas e fichas; o valor de cada imagem muda conforme o documento.

### Sugestões do que não fazer

- Não presumir que toda figura é decoração nem que toda figura é necessária.
- Não usar OCR dos rótulos como substituto da geometria do diagrama.
- Não mudar globalmente `SALVAR_FIGURAS` ignorando o contrato de configuração por variável/CLI descrito em `CLAUDE.md`.
- Não ativar figuras no cache atual sem tratar a invalidação: essa opção faz a próxima conversão recomeçar, conforme a configuração existente.

### Sugestões de como testar se resolveu

- Exportar a página 216 para uma pasta isolada e abrir o resultado no Obsidian, confirmando referência, resolução, rótulos e geometria legíveis.
- Incluir controles com logo, arte de abertura e um mapa ou diagrama de outro livro.
- Verificar nomes estáveis e ausência de anexos duplicados em execuções repetidas.
- Mover uma cópia do vault para outro diretório e confirmar que as referências relativas continuam funcionando.

## 5. Campos de regras transformados em títulos e hierarquia inconsistente

- [ ] Distinguir títulos reais de campos de magias e itens antes de atribuir níveis Markdown.

### O que rolou

Alguns campos de blocos de regras viraram subtítulos, enquanto campos equivalentes de outras magias permaneceram como texto corrido. Isso polui o sumário e dificulta uma divisão futura em notas.

### Por que rolou — evidências

- A linha 12313 contém `#### School divination; Level sorcerer/wizard 7`, abaixo de `Arcane Sight, Greater`. Também há falsos títulos iniciados por `Saving Throw`, `Components`, `Target` e `Duration`.
- Em `00224-00255_nativa.json`, o campo `School divination; Level sorcerer/wizard 7`, na página relativa 22 (física 245), já tem `label: section_header`. O erro de classificação vem antes do ajuste de níveis.
- `aplicar_niveis()` usa marcador do PDF, estilo ou posição abaixo do último título conhecido para decidir o nível. Não valida se o candidato é um campo de ficha ou magia.
- Repetição, sozinha, não indica defeito: os títulos `Description` e `Construction` aparecem legitimamente em vários itens diferentes.

### Sugestões de como resolver

- Reconhecer campos pelo conjunto de sinais: início da linha, conteúdo, posição dentro do bloco, estilo e títulos vizinhos.
- Rebaixar falsos títulos a texto ou campos formatados antes de calcular a hierarquia final e os links.
- Padronizar a apresentação dos blocos sem alterar valores ou o texto das regras.
- Manter cabeçalhos repetidos legítimos subordinados à magia, classe ou item correspondente.

### Sugestões do que não fazer

- Não remover qualquer título que comece com `School`, `Range` ou `Cost`: existem seções reais como `School (Subschool)` e `Cost of Living`.
- Não deduplicar globalmente `Description`, `Construction` ou `Class Features`.
- Não reconstruir campos ausentes com conhecimento presumido das regras.

### Sugestões de como testar se resolveu

- Conferir `Arcane Sight, Greater` e exemplos de `Saving Throw`, `Components` e `Duration`: devem permanecer no bloco correto, sem virar entradas indevidas no sumário.
- Incluir controles com títulos reais como `School (Subschool)` e `Cost of Living`.
- Verificar que duas magias ou dois itens consecutivos mantêm campos e subtítulos próprios, sem vazamento de conteúdo entre eles.
- Remontar uma cópia do livro e conferir os links do sumário após alterar a hierarquia.

## 6. Tabelas com cabeçalhos e células reconhecidos ou exportados incorretamente

- [ ] Separar defeitos de exportação de defeitos de reconhecimento e sinalizar tabelas que exigem revisão.

### O que rolou

Algumas tabelas têm cabeçalhos misturados, tabulações, texto repetido de células mescladas ou conteúdo atribuído à coluna errada. O problema pode alterar a interpretação de regras e números, não apenas a aparência.

### Por que rolou — evidências

- Há 342 tabelas nos JSONs. Foram encontrados campos com tabulações em cinco delas; esse número não é uma contagem de todas as tabelas defeituosas.
- A tabela `Ability Modifiers and Bonus Spells` aparece perto da linha 490 e corresponde à página física 18. Seu cabeçalho contém `Ability` e `Bonus` misturados, e a mensagem `Can't cast spells tied to this ability` foi fragmentada/repetida por várias células.
- Em `00008-00018_nativa.json`, essa tabela tem 25 linhas e 12 colunas. O cabeçalho `Spells per Day (by Spell Level)` começa na coluna de índice 5 com span 7, embora visualmente cubra as dez colunas de níveis de magia. Há erro na estrutura intermediária, não apenas no Markdown.
- A tabela do bardo, perto da linha 1119 e na página física 36, mistura `Will`, `Save`, `Spells` e `Special` no cabeçalho; a primeira linha inclui resíduos como `1 +1` e `Day -`.
- `exportar_markdown()` delega a exportação ao Docling. Ainda é necessário separar, por tabela, o que nasceu no reconhecimento/casamento de células do que é limitação da representação de células mescladas em Markdown.

### Sugestões de como resolver

- Inspecionar `table_cells`, coordenadas, offsets, `row_span` e `col_span` antes de alterar a serialização.
- Quando a estrutura estiver correta, exportar cabeçalhos em múltiplos níveis de maneira legível e consistente; avaliar HTML compatível com o destino ou achatamento conservador dos cabeçalhos.
- Quando a estrutura estiver errada, emitir alerta e oferecer recorte da tabela ou comparação de uma nova extração. Não prometer reconstrução automática confiável.
- Usar opções/modelos alternativos somente em amostras, comparando resultados com o PDF; preservar a configuração atual que evita células vazias em páginas escaneadas.

### Sugestões do que não fazer

- Não considerar uma tabela correta só porque as barras Markdown alinham e todas as linhas têm o mesmo número de colunas.
- Não redistribuir números, preencher lacunas ou corrigir valores com base em regras lembradas de Pathfinder.
- Não desligar indiscriminadamente `do_cell_matching`: há uma regressão documentada e um teste existente para células vazias em páginas escaneadas.
- Não generalizar um ajuste específico do Core Rulebook para tabelas de toda a coleção sem controles de outros layouts.

### Sugestões de como testar se resolveu

- Criar referências conferidas visualmente para as tabelas das páginas 18 e 36; comparar cabeçalhos, associação entre valores e colunas, notas e linhas completas.
- Incluir uma tabela simples já correta e outra escaneada, para detectar regressões.
- Para mudanças na exportação, usar JSONs salvos sem GPU; para mudanças no reconhecimento, converter apenas as páginas necessárias em saída isolada.
- Se a estrutura continuar ambígua, o teste deve exigir alerta de revisão, não uma tabela silenciosamente considerada aprovada.

## 8. Relatório de qualidade insuficiente e pouca rastreabilidade no Markdown

- [ ] Acrescentar alertas de integridade e origem sem confundir confiança do modelo com fidelidade verificada.

### O que rolou

O CSV atribui notas altas a páginas com defeitos reais e não informa qualidade das tabelas. A ausência de referências de página no Markdown também encarece a revisão de um livro grande e a futura divisão em notas.

### Por que rolou — evidências

- O CSV tem 343 páginas com `nota: excellent`, 201 com `good` e 34 com `fair`. Considerando `fair` em `nota` ou `pior`, como faz o relatório do script, são 204 páginas de atenção. São métricas diferentes.
- A coluna `tabelas` está vazia nas 578 linhas. Isso significa informação indisponível na saída registrada, não aprovação das tabelas.
- A página 18 recebeu `nota: excellent`, média 0,933 e `texto: 1.0`, apesar da tabela defeituosa descrita no item 6. A página 8 também recebeu `excellent`, embora o parágrafo contenha `T he`.
- `extrair_qualidade()` copia métricas do resultado do Docling, e `relatorio_qualidade()` organiza essas métricas e observações. Não há comparação sistemática entre conteúdo reconhecido e conteúdo efetivamente exportado.
- `MARCAR_QUEBRA_DE_PAGINA` está desativado, como confirma o manifesto. O marcador opcional atual é apenas `<!-- page break -->`, sem número de origem. Os JSONs possuem páginas e caixas, mas essas informações não acompanham cada bloco do Markdown final.
- `alinhar_linhas()` usa correspondência textual e atribui a linhas sem correspondência a última página conhecida. Isso é uma aproximação útil para títulos, mas exige cuidado antes de ser apresentada como origem exata de todo parágrafo.

### Sugestões de como resolver

- Manter as notas originais, indicando métricas indisponíveis explicitamente; acrescentar uma camada separada de alertas verificáveis.
- Incluir alertas de texto subordinado a figuras e não exportado, tabelas suspeitas, caracteres de controle, falsos títulos e trechos/páginas inesperadamente vazios.
- Incluir página física, página impressa quando conhecida, item/caixa de origem e referência ao PDF. Preferir obter a origem da estrutura antes de exportar; sinalizar aproximações e ambiguidades.
- Produzir um mapa auxiliar de origem por bloco ou seção e links úteis ao Obsidian. Manter a rastreabilidade quando o livro for dividido em notas.
- Definir uma passagem de extração e uma passagem de acabamento/revisão, para que novas remontagens não apaguem correções manuais silenciosamente.

### Sugestões do que não fazer

- Não apresentar `excellent` como garantia de que a página está íntegra ou de que seus números estão corretos.
- Não transformar campo vazio em zero ou em aprovação automática, nem inventar uma nota de tabela.
- Não depender apenas do CSV atual para decidir o que revisar.
- Não usar linhas ou offsets do arquivo como identificadores permanentes após uma nova montagem.
- Não testar remontagens sobre o único Markdown revisado: `processar_pdf()` escreve novamente o arquivo final.

### Sugestões de como testar se resolveu

- Usar a página 18 para exigir um alerta de tabela mesmo quando a nota original é `excellent`.
- Usar as páginas 414 e 416 para exigir alertas de conteúdo reconhecido e ausente da exportação; incluir uma página íntegra como controle de falso positivo.
- Verificar separadamente métrica ausente, métrica numérica válida e falha real, inclusive na leitura/exportação do CSV.
- Abrir os links de origem para páginas conhecidas e conferir limites de trechos e páginas relativas. Repetir após dividir uma amostra em notas do vault.
- Reexecutar o acabamento em cópias e confirmar que há um comportamento explícito para correções manuais: preservação, reaplicação ou detecção de conflito, sem sobrescrita silenciosa.

## 9. Título lido como texto comum dentro de figura

- [ ] Recuperar o título que o Docling deixou como texto comum dentro de uma figura, sem trazer junto os rótulos da arte.

### O que rolou

A etapa do texto de dentro das figuras (`conversor/montagem/figuras.py`, descrita no `CLAUDE.md` em "Texto de dentro das figuras") devolve ao `.md` a prosa e os títulos que o Docling deixou dentro de figuras. É o que sobrou do item 3. Fica de fora o título que o Docling marcou como texto comum: ele é curto demais para passar como prosa e se confunde com um rótulo da arte. No Core Rulebook, somem os títulos "Type" (pág. 417) e "Drowning" (pág. 446), e o parágrafo de baixo fica sob o título anterior.

### Por que rolou — evidências

- Em `00410-00441_nativa.json`, "Type" é `texts/143`, com `label: text` e `parent` igual a `#/pictures/5` (página relativa 8, física 417), em x=312–334 e y=348–359. A mesma figura tem mais dez filhos de texto: o número de página `416` e as nove linhas de prosa do Green Slime e do Phosphorescent Fungus, que a etapa já recupera.
- Em `00442-00446_nativa.json`, "Drowning" é `texts/96`, com `label: text` e `parent` igual a `#/pictures/2` (página relativa 5, física 446), em x=312–361 e y=360–371. O outro filho é a linha "Medium character or significant fire source...", que a etapa já recupera e emenda.
- No `_completo.md` (remontagem de 28/10/2026), falta o título antes de `A trap can be either mechanical or magical in nature.` (linha 25017, sob `### Elements of a Trap`) e antes de `Any character can hold her breath...` (linha 26490, sob `### Water Dangers`).
- A etapa só traz texto comum como prosa: pelo menos uma linha com `PROSA_MIN_CARACTERES` e `PROSA_MIN_PALAVRAS`. "Type" tem 4 caracteres e "Drowning", 8; o maior rótulo de arte do livro tem 29.
- Os dois têm marcador de nível 3 no PDF, na própria página: Traps > Elements of a Trap > Type e Water Dangers > Drowning. A etapa dos títulos só insere marcador sem título no texto até `INSERIR_ATE_NIVEL` (1, no `conversor/montagem/titulos.py`), então eles também não entram por esse caminho.
- Os outros limites da etapa (figura dentro de figura, continuação no topo da página seguinte, título recuperado com o texto do PDF e não com o nome do marcador) estão no `CLAUDE.md`, em "O que ainda falha".
- Para o item 8, estes dois títulos são exemplos de texto reconhecido e ausente da exportação. Os trechos das págs. 414 e 416, citados lá, já voltam ao `.md`.

### Sugestões de como resolver

- Usar o marcador como sinal: um filho de figura cujo texto casa com o nome de um marcador da mesma página, pelo critério da etapa dos títulos, é título. Os dois casos conhecidos se resolvem assim.
- Sem marcador, usar o estilo da fonte lido do PDF (tamanho, fonte e peso), como a etapa dos títulos já faz com `ESTILO_MIN_TITULOS`: texto curto no estilo dos títulos vizinhos é título; no estilo dos rótulos da arte, não.
- Somar a posição: o título fica na mesma coluna, logo acima da primeira linha do parágrafo que ele abre (`linha_logo_abaixo`).
- O título recuperado entra como `##`, e o nível vem depois, na etapa dos títulos, como já acontece com os títulos recuperados hoje.

### Sugestões do que não fazer

- Não trazer todo texto curto de dentro de figura: rótulo de arte, número de página (o `416` da pág. 417) e legenda continuam de fora.
- Não baixar `PROSA_MIN_CARACTERES` nem `PROSA_MIN_PALAVRAS` para pegar estes casos: os dois existem para separar prosa de rótulo.
- Não subir `INSERIR_ATE_NIVEL` só por estes dois títulos sem medir o efeito no livro inteiro: a posição do título inserido é estimada, e cada nível a mais insere muito mais títulos.

### Sugestões de como testar se resolveu

- No Core Rulebook, `#### Type` antes de "A trap can be either mechanical or magical in nature." e `#### Drowning` antes de "Any character can hold her breath...".
- As págs. 417 e 446 estão na amostra da regressão e no `testes/teste_texto_das_figuras.py`, que já confere as duas páginas: acrescentar os títulos ali.
- Controles: os rótulos curtos de arte continuam de fora, e os 3 títulos de diagrama já presentes no texto ("Attacks of Opportunity", "Tactical Movement" e "Flanking") não entram de novo.
- Rodar a etapa duas vezes não muda nada.
- Conferir no Bestiary e em outro livro antes de generalizar o critério do estilo.

## 10. Traços em página escaneada e hifenização sem prova

- [ ] Devolver os traços também onde o PDF não tem camada de texto e decidir melhor a hifenização sem prova.

### O que rolou

A etapa dos caracteres e traços (`conversor/montagem/caracteres.py`, descrita no `CLAUDE.md` em "Caracteres e traços") resolveu o item 7 nas páginas com texto digital. Ela tira o soft hyphen e o U+0008 e, com o texto do PDF lido pelo pypdfium2 como prova, devolve o travessão que o leitor do Docling troca por `-` e o traço que ele engole na quebra de linha (`mindaffecting`, `Table 1311`). É o que sobrou do item 7: o que não tem prova no PDF.

### Por que rolou — evidências

- Página escaneada não consulta o PDF: a camada de texto dela, se houver, é o OCR do scanner. O Docling junta as linhas do OCR com a mesma regra das nativas, então `mind-` + `affecting` também vira `mindaffecting`, e o travessão sai como o EasyOCR leu. São 17 páginas escaneadas no Core Rulebook e 2 no Bestiary 1.
- Hifenização sem prova: o pypdfium2 marca o hífen do fim da linha como hifenização (U+FFFE), e nem a forma com hífen nem a junta aparecem em outro ponto do livro. Ela segue a tendência do livro: no Core, 77 de 86 casos com prova são palavras compostas, então os 30 sem prova ganharam hífen, e um deles é hifenização de verdade, `subcat-egory` (pág. 114). No Bestiary, os 40 sem prova são todos palavras compostas.
- Hífen suspenso no fim da linha (`Dexterity- and Strength-based`, pág. 151 do Core) sai `Dexterity-and`: o pypdfium2 não mostra o espaço depois do hífen.
- Cerca de 2% dos travessões do PDF continuam `-` no `.md`: o `-` não tem par com as mesmas letras e números em volta (ordem de leitura diferente, tabela) ou tem pares de sinais diferentes (20 no Core).

### Sugestões de como resolver

- Página escaneada: usar a prova do próprio livro, como na hifenização sem prova. A forma colada que não existe como palavra, e cuja forma com hífen aparece em outro ponto, ganha o hífen.
- Hifenização sem prova: somar à tendência as metades da palavra. Numa palavra composta, elas costumam existir sozinhas no livro (`hip` e `deep`); numa palavra partida, não (`subcat` e `egory`).
- Hífen suspenso: reconhecer o padrão da frase (`X- and Y-based`, `X- or Y-`).
- Travessão sem par: em tabela, usar a posição da célula ou um contexto maior.

### Sugestões do que não fazer

- Não aplicar a prova do livro em página escaneada sem medir antes: palavra com letra errada pelo OCR não acha prova e cai na tendência.
- Não trocar todo `-` por `—` em página escaneada: no OCR, travessão e hífen se confundem.
- Não baixar `COMPOSTAS_MIN_FRACAO` para pegar mais casos: num livro que hifeniza de verdade, as palavras partidas ganhariam hífen.

### Sugestões de como testar se resolveu

- Converter um livro escaneado, ou as 17 páginas escaneadas do Core, e contar as formas coladas antes e depois.
- No Core, `subcategory` na pág. 114 e `Dexterity- and` na pág. 151; os outros 28 sem prova do Core e os 40 do Bestiary continuam certos.
- `testes/teste_caracteres.py` continua verde, e a regressão só muda onde era esperado.

## Orientações para executar os trabalhos depois

- Começar com regressões pequenas dos defeitos observados e controles que não devem mudar. Usar `.venv\Scripts\python.exe`, conforme `CLAUDE.md`.
- Priorizar testes com JSONs já salvos para alterações de montagem/exportação. `testes/remontar_titulos.py` permite experimentar títulos e links sem GPU, escolhendo um destino separado; ele não refaz a extração nem resolve sozinho todos estes itens.
- Reconverter páginas apenas quando a hipótese envolver OCR, layout ou reconhecimento de tabelas, sempre em pasta de teste isolada. Não rodar testes na GPU durante uma conversão em andamento.
- Não editar o conversor enquanto ele estiver convertendo: os processos filhos reiniciados releriam o arquivo e poderiam misturar versões na mesma execução.
- Tratar compatibilidade/invalidação do cache conforme `CLAUDE.md`. Distinguir remontagem de mudanças no resultado armazenado; não misturar intermediários antigos e novos inadvertidamente.
- Validar primeiro o conteúdo recuperado e sua associação correta; depois a aparência. A aceitação de tabelas e perdas de texto requer comparação com páginas do PDF, não apenas contagens ou sintaxe Markdown válida.
- Correções editoriais pontuais, como `CoRE RuLEBOOR` na capa e `Chaper 14` já errado no marcador do PDF, continuam fora destes oito trabalhos de automação geral.
