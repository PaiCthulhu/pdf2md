"""Texto de dentro das figuras: a etapa da montagem que devolve ao .md a prosa e os títulos que
o Docling deixou dentro da caixa de uma figura."""

# Quando a caixa de uma figura engloba linhas do texto em volta (a arte invade a coluna), o
# Docling guarda essas linhas como filhas da figura, e o Markdown não as exporta. No Core
# Rulebook sumiam pedaços de parágrafo (págs. 414, 416, 417 e 446) e títulos de perícia como
# "Heal (Wis)", cujo ícone virou figura. Na montagem, com RECUPERAR_TEXTO_DAS_FIGURAS, volta o
# que é texto do livro:
#   - prosa: linhas seguidas da mesma coluna com pelo menos uma longa (PROSA_MIN_CARACTERES e
#     PROSA_MIN_PALAVRAS). Rótulo de arte, nome de item e número de página são curtos;
#   - título: o que o Docling marcou como título (section_header).
# Legenda e rótulo curto ficam de fora. O bloco entra logo depois do item mais perto acima dele
# na mesma coluna ou, se ele abre a coluna, logo antes do mais perto abaixo. Continuação de
# parágrafo (começa em minúscula, ou o parágrafo de cima é longo e não fecha a frase) é emendada
# nele. O que já está no .md, na mesma página, não entra de novo, nem linha por linha. Nada é
# reconvertido: tudo sai do JSON salvo de cada trecho.

import html
import re
from collections import Counter, defaultdict

from ..util import resumir_intervalos
from ..progresso import arquivos_unidade
from .documento import (
    CERCA_DE_CODIGO, MARCA_DE_LISTA, chave_texto, itens_da_unidade, alinhar_linhas,
)


FOLGA_LINHA_CURTA = 10            # pt antes da margem direita do bloco: a linha fecha o parágrafo
FIM_DE_FRASE = re.compile(r"[.!?:][\"'’”)\]]*$")
# Bloco em maiúscula emenda no parágrafo de cima sem ponto final só se esse parágrafo é longo:
# "Each additional" + "Medium character..." sim; "Aura faint abjuration; CL 3rd" (estatística) não
EMENDA_MIN_CARACTERES = 80
LINHA_REPETIDA_MIN = 30           # linha da figura com chave deste tamanho que já está no .md da página sai


def emendar(a, b):
    """Junta dois pedaços do mesmo parágrafo como o Docling junta as linhas: o soft hyphen do
    fim some, o hífen antes de minúscula também ("dun-" + "geon"); senão, com espaço."""
    if a.endswith("\xad"):
        return a[:-1] + b
    if a.endswith("-") and a[-2:-1].isalpha() and b[:1].islower():
        return a[:-1] + b
    return f"{a} {b}"


def paragrafos_do_bloco(linhas):
    """Junta as linhas (texto, caixa, rótulo) em parágrafos. Linha curta (acaba antes da margem
    direita do bloco) que fecha a frase fecha também o parágrafo. Item de lista abre um parágrafo
    próprio, com "- " na frente, como o Docling escreve."""
    direita = max(caixa[2] for _, caixa, _ in linhas)
    paragrafos, atual = [], ""
    for texto, caixa, rotulo in linhas:
        if rotulo == "list_item":
            if atual:
                paragrafos.append(atual)
            atual = f"- {texto}"
        else:
            atual = emendar(atual, texto) if atual else texto
        if caixa[2] < direita - FOLGA_LINHA_CURTA and FIM_DE_FRASE.search(texto):
            paragrafos.append(atual)
            atual = ""
    if atual:
        paragrafos.append(atual)
    return paragrafos


def escapar_md(texto):
    """O mesmo escape que o Docling aplica ao texto do Markdown: "_" e as entidades & < >."""
    return html.escape(re.sub(r"(?<!\\)_", r"\\_", texto), quote=False)


def paragrafo_simples(linha):
    """Linha de parágrafo comum do .md: não é título, tabela, lista, figura, fórmula nem código."""
    return (bool(linha.strip()) and not MARCA_DE_LISTA.match(linha)
            and not linha.startswith(("#", "|", "<!--", "![", "$$", "```", "~~~")))


def posicao_no_md(linha, texto, corte):
    """Onde começa, na linha do .md do item, o pedaço texto[corte:]; None se não achou um lugar
    só. O corte precisa cair depois de um espaço: quando o Docling tira o hífen ao emendar os
    pedaços ("pad-" + "locks"), o charspan fica adiantado e apontaria para o meio de uma palavra.
    Link no .md ([texto](url)) não é cortado."""
    if not 0 < corte <= len(texto) or not texto[corte - 1].isspace() or "](" in linha:
        return None
    pedaco = escapar_md(" ".join(texto[corte:].split()))[:40]
    if len(pedaco) < 10:
        return None
    pos = linha.find(pedaco)
    return pos if pos > 0 and linha.find(pedaco, pos + 1) < 0 else None


def fim_do_bloco_md(linhas, i):
    """Última linha do bloco do .md que começa na linha i: tabela e código ocupam várias."""
    if linhas[i].startswith("|"):
        while i + 1 < len(linhas) and linhas[i + 1].startswith("|"):
            i += 1
        return i
    c = CERCA_DE_CODIGO.match(linhas[i])
    if c:
        cerca = c.group(1)
        for j in range(i + 1, len(linhas)):
            fecho = linhas[j].strip()
            if fecho and set(fecho) == {cerca[0]} and len(fecho) >= len(cerca):
                return j
        return len(linhas) - 1
    return i


def linhas_novas(linhas, ja):
    """As linhas (texto, caixa, rótulo) do bloco que ainda não estão no .md. ja são as chaves das
    linhas do .md da página, emendadas. Linha curta conta junto com a vizinha, para não sobrar o
    fim de um parágrafo que já está lá."""
    chaves = [chave_texto(linha[0]) for linha in linhas]

    def esta(i):
        if len(chaves[i]) >= LINHA_REPETIDA_MIN:
            return chaves[i] in ja
        return any(0 <= a and b < len(chaves) and len(chaves[a] + chaves[b]) >= LINHA_REPETIDA_MIN
                   and chaves[a] + chaves[b] in ja for a, b in ((i - 1, i), (i, i + 1)))

    return [linha for i, linha in enumerate(linhas) if not esta(i)]


def recuperar_texto_das_figuras(ctx, unidades, partes):
    """Etapa da montagem: põe no .md de cada trecho a prosa e os títulos de dentro das figuras.
    Guarda em ctx.itens os itens de cada trecho como ficaram no .md, para a etapa dos títulos
    alinhar as linhas com os mesmos itens."""
    ctx.itens = {}
    novas, contagem, paginas = [], Counter(), set()
    for (tipo, pags), texto in zip(unidades, partes):
        itens = itens_da_unidade(ctx, tipo, pags, com_figuras=True)
        base = [item for item in itens if not item.recuperado]
        # Nada a recuperar, ou trecho não convertido (a parte é só o aviso de erro)
        if len(base) == len(itens) or not arquivos_unidade(ctx, tipo, pags).md.exists():
            ctx.itens[(tipo, tuple(pags))] = base
            novas.append(texto)
            continue
        linhas = texto.split("\n")
        pagina_da_linha, linha_de = alinhar_linhas(linhas, base, pags[0])
        linha_do = {id(item): linha for item, linha in zip(base, linha_de)}
        chaves = [chave_texto(re.sub(r"^#+\s+", "", MARCA_DE_LISTA.sub("", linha))) for linha in linhas]
        da_pagina = defaultdict(str)  # chaves das linhas do .md de cada página, emendadas
        for i, chave in enumerate(chaves):
            da_pagina[pagina_da_linha[i]] += chave

        def casado(j):
            return not itens[j].recuperado and linha_do[id(itens[j])] is not None

        # Cada linha do .md sai assim: os blocos de antes dela; a linha, com as emendas (cortada
        # onde começa o pedaço seguinte do item, se um bloco entra no meio dele); os blocos do
        # corte; o resto da linha; os blocos de depois
        antes, meio, depois = defaultdict(list), defaultdict(list), defaultdict(list)
        emendas, cortes = defaultdict(list), {}
        ficam = []
        for k, item in enumerate(itens):
            r = item.recuperado
            anterior = ficam[-1] if ficam else None
            if not r:
                ficam.append(item)
                continue
            # O que já está no .md da página (outro caminho de exportação, ou o texto também está
            # no corpo) não entra de novo: o título inteiro, a prosa linha por linha
            if r.titulo:
                restam = [] if any(c == item.chave and pagina_da_linha[i] == item.pagina
                                   for i, c in enumerate(chaves)) else r.linhas
            else:
                restam = linhas_novas(r.linhas, da_pagina[item.pagina])
                contagem["linhas_repetidas"] += len(r.linhas) - len(restam) if restam else 0
            if not restam:
                contagem["repetidos"] += 1
                continue
            ficam.append(item)
            paginas.add(item.pagina)
            contagem["titulos" if r.titulo else "prosa"] += 1
            crus = [restam[0][0]] if r.titulo else paragrafos_do_bloco(restam)
            paragrafos = [f"## {escapar_md(p)}" if r.titulo else escapar_md(p) for p in crus]
            j = next((j for j in range(k - 1, -1, -1) if casado(j)), None)
            if j is None:
                j = next((j for j in range(k + 1, len(itens)) if casado(j)), None)
                (antes[linha_do[id(itens[j])]] if j is not None else depois[len(linhas) - 1]).extend(paragrafos)
                continue
            fim = fim_do_bloco_md(linhas, linha_do[id(itens[j])])
            colado = anterior is itens[j]  # logo depois do item, sem outro bloco no meio: pode emendar nele
            cabeca, destino = linhas[fim], depois[fim]
            if r.corte is not None:
                if colado and fim not in cortes and paragrafo_simples(cabeca):
                    pos = posicao_no_md(cabeca, itens[j].texto, r.corte)
                    if pos is not None:
                        cortes[fim] = (pos, r.corte)
                if fim in cortes and cortes[fim][1] == r.corte:  # o mesmo corte serve a vários blocos
                    cabeca, destino = cabeca[:cortes[fim][0]].rstrip(), meio[fim]
                else:  # o bloco vai depois do item inteiro, e a emenda ficaria fora do lugar
                    contagem["aproximados"] += 1
                    colado = False
            continua = crus[0][:1].islower() or (not FIM_DE_FRASE.search(cabeca.rstrip())
                                                 and len(cabeca) >= EMENDA_MIN_CARACTERES)
            if colado and not r.titulo and not crus[0].startswith("- ") and paragrafo_simples(cabeca) and continua:
                emendas[fim].append(paragrafos.pop(0))
                contagem["emendados"] += 1
            destino.extend(paragrafos)

        saida = []
        for i, linha in enumerate(linhas):
            for bloco in antes[i]:
                saida += [bloco, ""]
            cabeca, resto = (linha[:cortes[i][0]].rstrip(), linha[cortes[i][0]:]) if i in cortes else (linha, None)
            for pedaco in emendas[i]:
                cabeca = emendar(cabeca.rstrip(), pedaco)
            saida.append(cabeca)
            for bloco in meio[i]:
                saida += ["", bloco]
            if resto is not None:
                saida += ["", resto]
            for bloco in depois[i]:
                saida += ["", bloco]
        ctx.itens[(tipo, tuple(pags))] = ficam
        contagem["cortes"] += len(cortes)
        novas.append("\n".join(saida))

    if contagem["prosa"] or contagem["titulos"]:
        print(f"🖼️  Texto de dentro de figuras: {contagem['prosa']} trecho(s) de prosa "
              f"({contagem['emendados']} emendado(s) no parágrafo de cima) e {contagem['titulos']} "
              f"título(s) recuperados, nas páginas {resumir_intervalos(sorted(paginas))}")
    if contagem["cortes"]:
        print(f"   {contagem['cortes']} parágrafo(s) que o Docling emendou de uma coluna na outra "
              f"foi(ram) separado(s) para o texto entrar no meio")
    if contagem["aproximados"]:
        print(f"   ⚠️  {contagem['aproximados']} trecho(s) entraram depois do parágrafo inteiro: "
              f"o ponto do meio dele não foi achado no .md")
    if contagem["repetidos"] or contagem["linhas_repetidas"]:
        print(f"   Já estavam no .md, na mesma página, e ficaram de fora: {contagem['repetidos']} "
              f"trecho(s) inteiro(s) e {contagem['linhas_repetidas']} linha(s) de outros")
    return novas
