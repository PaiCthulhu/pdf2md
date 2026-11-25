"""Etapa da montagem: as tabelas.

O Docling acerta a estrutura da maioria das tabelas, mas a exportação para Markdown e alguns
casos de reconhecimento estragam o resultado. Esta etapa usa o JSON salvo de cada trecho (as
células, com caixa e marca de cabeçalho), o .md salvo e as letras do PDF pelo pypdfium2, com a
posição de cada uma. Ela roda depois do texto das figuras e antes dos caracteres: os traços e
os invisíveis do texto refeito saem na etapa seguinte, como no resto do .md.

- Exportação: a célula mesclada sai uma vez só, na 1ª coluna e na 1ª linha dela, e o cabeçalho
  de várias linhas sai em várias linhas, como no livro. O docling-core repete o texto em cada
  coluna e junta as linhas do cabeçalho com " - ". O resto sai como o docling-core escreve.
- Células refeitas (página nativa): cada palavra do PDF fica na célula do Docling com que mais se
  sobrepõe, o que reproduz o Docling nas tabelas certas. São consertados só a palavra com
  tabulação (o docling-parse não a separa: "Ability⇥⇥Bonus" cai numa célula só), o trecho
  partido numa célula mesclada e o trecho que vaza para a coluna vizinha ("inspire courage +1").
- Régua dos vãos: quando os vãos verticais entre os trechos do corpo dividem uma coluna do
  Docling em quase todas as linhas, ele juntou duas colunas ("1st 2nd"), e cada palavra vai para
  a coluna da régua pelo x.
- Linha partida: a linha do PDF que o Docling partiu entre duas linhas da tabela volta inteira.
  Só a faixa em volta dela é refeita pelas linhas do PDF, e a linha de continuação ("(water)", o
  recuo francês de "Fighting") cola na de cima.
- Deriva: quando as linhas da grade escorregam em relação às do PDF (índices), cada linha do
  PDF vira uma linha da tabela.
- Célula rica: a tabela que o Docling pôs inteira numa célula só (Tabela 1-2 do Bestiary) sai
  das letras da caixa, com as colunas da régua e as linhas do PDF.
- Bloco que não é tabela (bloco de estatística, de magia, de item) vira texto.
- Título que o Docling pôs no cabeçalho sai antes da tabela; tabela partida por uma figura volta
  a ser uma.
- Tabela que continua ambígua ganha um alerta ⚠️ logo depois dela.
"""

import ctypes
import re
import statistics
from collections import Counter, defaultdict
from types import SimpleNamespace

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from tabulate import _column_type, tabulate

from ..config import MARCAR_QUEBRA_DE_PAGINA, NATIVA, log
from ..progresso import arquivos_unidade
from ..util import resumir_intervalos
from .documento import chave_texto, escapar_md, emendar, itens_da_unidade


SOBREPOSICAO_MIN = 0.5      # fração da palavra dentro da caixa da célula para ser dela
VAO_PALAVRA = 0.25          # vão entre letras (fração da altura da fonte) que separa palavras; nos
                            # títulos com espaço entre as letras ("Giant") o vão fica abaixo disso
VAO_GERADO = 0.05           # vão que basta quando o pypdfium2 gerou um espaço entre as duas letras
VAO_TRECHO = 0.45           # vão entre palavras que separa dois trechos (colunas)
MESMA_LINHA = 0.3           # diferença do meio das letras (fração da altura) na mesma linha
MARGEM_CAIXA = 3            # pt de folga na caixa da tabela ao juntar as letras dela
MARGEM_QUEBRA = 1.5         # a coluna que chega a tanto (em alturas de letra) da margem direita quebrou
ESPREMIDA = 0.3             # letra mais estreita que esta fração da largura mediana das letras da
                            # linha está espremida: em "Evasi" ficam em 16%, em "ft." perto de 60%
DERIVA_MIN_LINHAS = 3       # linhas do PDF partidas entre linhas da tabela para refazer a grade...
DERIVA_MIN_FRACAO = 0.10    # ...e a fração das linhas do corpo
QUASE_TODAS = 0.9           # fração das linhas do PDF do corpo com palavra em cada coluna da régua
                            # que divide uma coluna do Docling
RECUO_MIN = 0.5             # recuo da 1ª coluna (em alturas de letra) que marca a linha de continuação
BLOCO_MIN_ROTULOS = 0.4     # fração das linhas do corpo com rótulo em negrito e valor: é bloco
BLOCO_MIN_LINHAS = 3
TITULO_MIN_FONTE = 1.2      # 1ª linha com fonte tanto maior que a da tabela é o título dela
FOLGA_LINHA_CURTA = 10      # pt antes da margem direita do bloco: a linha fecha o parágrafo
QUEBRAS = ("\r", "\n")
TABULACOES = ("\t", "\x08")
HIFENIZACAO = ("￾", "\x02")   # como o pypdfium2 marca o hífen de fim de linha
SEPARADOR_DE_TABELA = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+$")
FIGURA = re.compile(r"^(<!-- image|!\[)")
ALERTA = "<!-- ⚠️ tabela para revisar"
NUMERO = re.compile(r"^[\d\s.,/+×x%–—-]+$")
# O texto refeito sai como o docling-parse o lê: aspas retas e todo traço como "-". A etapa dos
# caracteres devolve os traços do PDF depois, como no resto do .md.
COMO_O_DOCLING = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", "‑": "-"})


# ---------- exportação ----------
def escapar_celula(texto):
    return (texto or "").replace("\n", " ").replace("|", "&#124;")


def formatar(cabecalho, corpo, alinhamento_de=None):
    """Tabela no formato do docling-core: tabulate "github", sem converter números, com as colunas
    de número à direita (decididas pelas linhas de alinhamento_de, por padrão o corpo)."""
    base = corpo if alinhamento_de is None else alinhamento_de
    colalign = None
    if corpo:
        colalign = tuple("right" if _column_type([linha[k] if k < len(linha) else "" for linha in base])
                         in (int, float) else "left" for k in range(len(cabecalho)))
    return tabulate(corpo, headers=cabecalho, tablefmt="github", disable_numparse=True, colalign=colalign)


def linhas_de_cabecalho(celulas, nr):
    """Quantas linhas do começo formam o cabeçalho, pela regra do docling-core
    (TableData._count_column_header_rows e _count_header_rows)."""
    if not celulas:
        return 0
    primeira_col = min(c.j for c in celulas)
    comecam = defaultdict(list)
    for c in celulas:
        comecam[c.i].append(c)
    abaixo = any(c.cabecalho and c.j == primeira_col and c.i > 0 for c in celulas)
    n = 0
    for i in range(nr):
        inicio = comecam.get(i, [])
        corpo = (i > 0 or abaixo) and any(not c.cabecalho and c.texto.strip() and c.j != primeira_col
                                          for c in inicio)
        if not any(c.cabecalho for c in inicio) or corpo:
            break
        n += 1
    if n == 0 and not any(c.cabecalho for c in celulas if c.i > 0 or c.i + c.rs > 1):
        return 1
    return n


def celulas_do_docling(dados):
    """As células, com a mescla cortada na borda da grade; a que começa fora dela fica de fora,
    como na grade do docling-core. A célula rica fica com o texto dos filhos do grupo dela
    (texto_rico, gravado por itens_do_trecho), como o docling-core a exporta."""
    nr, nc = dados.get("num_rows") or 0, dados.get("num_cols") or 0
    celulas = []
    for c in dados.get("table_cells") or []:
        i, j = c["start_row_offset_idx"], c["start_col_offset_idx"]
        if nr and nc and not (0 <= i < nr and 0 <= j < nc):
            continue
        rs = max(1, c["end_row_offset_idx"] - i)
        cs = max(1, c["end_col_offset_idx"] - j)
        if nr and nc:
            rs, cs = min(rs, nr - i), min(cs, nc - j)
        celulas.append(SimpleNamespace(i=i, j=j, rs=rs, cs=cs, texto=c.get("texto_rico") or c.get("text") or "",
                                       cabecalho=bool(c.get("column_header")), orig=c))
    return celulas


def exportar_como_docling(dados):
    """A tabela como o docling-core a exporta: serve para conferir que as linhas do .md são dela."""
    nr, nc = dados.get("num_rows", 0), dados.get("num_cols", 0)
    if not nr or not nc:
        return ""
    celulas = celulas_do_docling(dados)
    grade = [[""] * nc for _ in range(nr)]
    for c in celulas:
        for i in range(c.i, min(c.i + c.rs, nr)):
            for j in range(c.j, min(c.j + c.cs, nc)):
                grade[i][j] = escapar_celula(c.texto)
    nh = linhas_de_cabecalho(celulas, nr)
    cabecalho = []
    for j in range(nc):
        partes = []
        for linha in grade[:nh]:
            if linha[j] and (not partes or partes[-1] != linha[j]):
                partes.append(linha[j])
        cabecalho.append(" - ".join(partes))
    return formatar(cabecalho, grade[nh:])


def exportar(tab):
    """A tabela com as regras desta etapa: texto da mescla uma vez só; as linhas do cabeçalho
    além da 1ª saem como as primeiras do corpo, cada rótulo na linha em que o Docling o pôs. Subir
    para a 1ª linha o rótulo sem nada acima ("Door Type", ao lado de "Break DC") foi descartado: na
    Tabela 1-3, a mescla do grupo "Bonus Spells per Day" vem curta do Docling, e "0", "1st" e
    "2nd" subiriam para fora do grupo deles."""
    nr, nc = tab.nr, tab.nc
    grade = [[""] * nc for _ in range(nr)]
    for c in tab.celulas:
        if 0 <= c.i < nr and 0 <= c.j < nc:
            grade[c.i][c.j] = escapar_celula(c.texto)
    nh = tab.nh
    if nh == 0:
        return formatar([""] * nc, grade, grade)
    return formatar(grade[0], grade[1:], grade[nh:] or grade[1:])


# ---------- letras e palavras do PDF ----------
def letras_da_pagina(textpage, altura):
    """Cada letra: (caractere, esquerda, topo, direita, base, altura da fonte, meio, fonte, negrito,
    gerada pelo pypdfium2, posição no fluxo), com o topo para baixo, como as caixas das células. A esquerda e a
    direita vêm da caixa solta (a largura de avanço da letra): a justa sai errada em algumas
    fontes, como no "Ring of Evasion" (pág. 481 do Core Rulebook). O topo e a base vêm da caixa
    justa, que não invade a linha de cima nem a de baixo; a altura da fonte e o meio da linha, da
    solta."""
    letras = []
    esq, dir_, base, topo = (ctypes.c_double() for _ in range(4))
    solta = pdfium_c.FS_RECTF()
    nome = ctypes.create_string_buffer(128)
    flags = ctypes.c_int()
    fontes = {}
    for i in range(pdfium_c.FPDFText_CountChars(textpage.raw)):
        u = pdfium_c.FPDFText_GetUnicode(textpage.raw, i)
        if not pdfium_c.FPDFText_GetLooseCharBox(textpage.raw, i, ctypes.byref(solta)):
            continue
        if (pdfium_c.FPDFText_GetCharBox(textpage.raw, i, ctypes.byref(esq), ctypes.byref(dir_),
                                         ctypes.byref(base), ctypes.byref(topo))
                and solta.bottom - 1 <= base.value < topo.value <= solta.top + 1):
            caixa = (solta.left, altura - topo.value, solta.right, altura - base.value)
        else:
            caixa = (solta.left, altura - solta.top, solta.right, altura - solta.bottom)
        n = pdfium_c.FPDFText_GetFontInfo(textpage.raw, i, nome, len(nome), ctypes.byref(flags))
        fonte = nome.value.decode("latin-1", "replace") if n else ""
        if fonte not in fontes:
            fontes[fonte] = familia_e_negrito(fonte)
        peso = pdfium_c.FPDFText_GetFontWeight(textpage.raw, i)
        familia, negrito = fontes[fonte]
        gerada = pdfium_c.FPDFText_IsGenerated(textpage.raw, i) == 1   # espaço ou quebra do pypdfium2
        letras.append((chr(u) if u and not 0xD800 <= u <= 0xDFFF else "", *caixa, solta.top - solta.bottom,
                       altura - (solta.top + solta.bottom) / 2, familia, negrito or peso >= 600, gerada, i))
    return letras


def familia_e_negrito(fonte):
    """"ABCDEF+Lucida-Bold" vira ("lucida", True)."""
    nome = fonte.split("+", 1)[-1]
    negrito = bool(re.search(r"bold|black|heavy|semibold|demi", nome, re.I))
    familia = re.split(r"[-,]", nome)[0]
    familia = re.sub(r"(bold|black|heavy|semibold|demi|italic|oblique|regular|roman|book|medium|light)+$",
                     "", familia, flags=re.I)
    return familia.lower(), negrito


def palavras_da_caixa(letras, caixa):
    """Palavras das letras dentro da caixa (esquerda, topo, direita, base), pela geometria: as
    linhas do PDF pelo meio das letras, e em cada linha as letras da esquerda para a direita,
    partidas no espaço, na tabulação e no vão. O fluxo do PDF não serve: o InDesign às vezes
    desenha uma letra depois das outras ("Shar" e o "k"), e o pypdfium2 põe um espaço gerado
    entre elas. Cada palavra sabe se veio depois de uma tabulação e a que trecho pertence
    (palavras separadas só por espaço comum, sem vão grande)."""
    l, t, r, b = caixa
    dentro = [a for a in letras
              if not a[9] and a[0] not in QUEBRAS
              and l - MARGEM_CAIXA <= (a[1] + a[3]) / 2 <= r + MARGEM_CAIXA
              and t - MARGEM_CAIXA <= a[6] <= b + MARGEM_CAIXA]
    gerada = {a[10]: a[9] for a in letras}
    espaco_gerado = {a[10]: a[9] and not a[0].strip() for a in letras}
    grupos = []
    for a in sorted((a for a in dentro if a[0].strip()), key=lambda a: a[6]):
        if grupos and a[6] - grupos[-1][-1][6] < MESMA_LINHA * max(a[5], 1):
            grupos[-1].append(a)
        else:
            grupos.append([a])
    centros = [statistics.median(x[6] for x in g) for g in grupos]
    por_linha = defaultdict(list)
    for a in dentro:
        if centros:
            por_linha[min(range(len(centros)), key=lambda k: abs(centros[k] - a[6]))].append(a)
    palavras, trecho = [], 0
    for linha in sorted(por_linha):
        atual, tab, ant = [], False, None
        largura = statistics.median([x[3] - x[1] for x in por_linha[linha] if x[0].strip()] or [1])
        for a in sorted(por_linha[linha], key=lambda a: (a[1], a[3])) + [None]:
            quebra = a is None or a[0] in TABULACOES or not a[0].strip()
            if not quebra and atual:
                h, vao = max(atual[-1][5], 1), a[1] - atual[-1][3]
                # "Base Atk": o PDF não tem o espaço, e o pypdfium2 o gera no fluxo
                gerado = a[10] == atual[-1][10] + 2 and espaco_gerado.get(a[10] - 1)
                if (gerado and vao > VAO_GERADO * h) or vao > VAO_PALAVRA * h:
                    # letras espremidas (o PDF desenha "Evasi" em 3,7 pt, pág. 481 do Core
                    # Rulebook) seguem a palavra pelo fluxo: a letra seguinte do fluxo é dela
                    espremida = statistics.median(x[3] - x[1] for x in atual) < ESPREMIDA * largura
                    seguinte = a[10] > atual[-1][10] and all(gerada.get(x, True)
                                                             for x in range(atual[-1][10] + 1, a[10]))
                    quebra = not (espremida and seguinte)
            if quebra and atual:
                p = SimpleNamespace(
                    texto="".join(x[0] for x in atual).translate(COMO_O_DOCLING),
                    l=min(x[1] for x in atual), t=min(x[2] for x in atual), r=max(x[3] for x in atual),
                    b=max(x[4] for x in atual), h=max(x[5] for x in atual),
                    meio=statistics.median(x[6] for x in atual), familia=atual[0][7], negrito=atual[0][8],
                    tab=tab, trecho=None, linha=linha, cel=None)
                if ant is None or p.tab or p.l - ant.r > VAO_TRECHO * max(p.h, 1):
                    trecho += 1
                p.trecho = trecho
                palavras.append(p)
                ant, atual, tab = p, [], False
            if a is None:
                break
            if a[0] in TABULACOES:
                tab = True
            elif a[0].strip():
                atual.append(a)
    return palavras


def em_ordem(palavras):
    """Texto das palavras na ordem de leitura: linha a linha, da esquerda para a direita. O hífen
    de fim de linha some e cola as metades, como o Docling faz (a etapa dos caracteres decide se
    ele volta)."""
    texto = ""
    for p in sorted(palavras, key=lambda p: (p.linha, p.l)):
        if texto.endswith(HIFENIZACAO):
            texto = texto[:-1] + p.texto
        else:
            texto = f"{texto} {p.texto}" if texto else p.texto
    return texto.rstrip("".join(HIFENIZACAO))


def area(a):
    return max((a[2] - a[0]) * (a[3] - a[1]), 1e-6)


def intersecao(a, b):
    return max(min(a[2], b[2]) - max(a[0], b[0]), 0) * max(min(a[3], b[3]) - max(a[1], b[1]), 0)


def caixa_tl(bb, altura):
    """(esquerda, topo, direita, base) com o topo para baixo."""
    t, b = bb["t"], bb["b"]
    if bb.get("coord_origin") != "TOPLEFT":
        t, b = altura - t, altura - b
    return bb["l"], t, bb["r"], b


# ---------- a tabela pelo PDF ----------
def montar_tabela(item, letras, altura):
    """A tabela do item, com a geometria do PDF quando há (letras da página nativa)."""
    dados = item.tabela.get("data") or {}
    celulas = celulas_do_docling(dados)
    tab = SimpleNamespace(nr=dados.get("num_rows", 0), nc=dados.get("num_cols", 0), celulas=celulas,
                          nh=linhas_de_cabecalho(celulas, dados.get("num_rows", 0)), palavras=[],
                          alertas=[], acao=None, titulo=[], pagina=item.pagina, consertos=0)
    provs = item.tabela.get("prov") or []
    if letras is None or len(provs) != 1 or not provs[0].get("bbox") or not tab.nr or not tab.nc:
        return tab
    tab.caixa = caixa_tl(provs[0]["bbox"], altura)
    tab.palavras = palavras_da_caixa(letras, tab.caixa)
    for c in celulas:
        c.caixa = caixa_tl(c.orig["bbox"], altura) if c.orig.get("bbox") else None
        c.tab = "\t" in c.texto or "\x08" in c.texto
    limpas = [c for c in celulas if c.caixa and not c.tab and c.texto.strip()]
    sujas = [c for c in celulas if c.caixa and c.tab]
    for p in tab.palavras:
        caixa = (p.l, p.t, p.r, p.b)
        # a célula limpa com mais sobreposição; no empate, a menor (caixa de célula suja engloba
        # as vizinhas)
        melhor = max(limpas, key=lambda c: (round(intersecao(caixa, c.caixa) / area(caixa), 2), -area(c.caixa)),
                     default=None)
        if melhor is not None and intersecao(caixa, melhor.caixa) / area(caixa) >= SOBREPOSICAO_MIN:
            p.cel = melhor
        elif any(intersecao(caixa, c.caixa) / area(caixa) >= SOBREPOSICAO_MIN for c in sujas):
            p.orfa = True   # pedaço de palavra com tabulação: vai para a célula da grade em que cai
    return tab


def faixas(tab):
    """Limites das colunas e das linhas da grade, pelas células limpas: (limites, faixas)."""
    col, lin = defaultdict(lambda: ([], [])), defaultdict(lambda: ([], []))
    for c in tab.celulas:
        if not c.caixa or c.tab or not c.texto.strip():
            continue
        if c.cs == 1:
            col[c.j][0].append(c.caixa[0])
            col[c.j][1].append(c.caixa[2])
        if c.rs == 1:
            lin[c.i][0].append(c.caixa[1])
            lin[c.i][1].append(c.caixa[3])
    if len(col) < tab.nc or len(lin) < tab.nr:
        return None
    colunas = [(statistics.median(col[k][0]), statistics.median(col[k][1])) for k in range(tab.nc)]
    linhas = [(statistics.median(lin[k][0]), max(lin[k][1])) for k in range(tab.nr)]
    lim_col = [(colunas[k][1] + colunas[k + 1][0]) / 2 for k in range(tab.nc - 1)]
    lim_lin = [(min(linhas[k][1], linhas[k + 1][0]) + linhas[k + 1][0]) / 2 for k in range(tab.nr - 1)]
    return SimpleNamespace(colunas=colunas, lim_col=lim_col, lim_lin=lim_lin)


def coluna_de(x, grade):
    return sum(x > v for v in grade.lim_col)


# ---------- régua dos vãos (colunas que o Docling juntou) ----------
def regua_de(palavras):
    """As colunas pelos vãos verticais: a projeção no eixo x dos trechos das palavras, cada pedaço
    contínuo uma coluna, da esquerda para a direita. Dentro de um trecho o espaço é comum, então a
    prosa de uma célula não abre vão."""
    trechos = {}
    for p in palavras:
        l, r = trechos.get((p.linha, p.trecho), (p.l, p.r))
        trechos[(p.linha, p.trecho)] = (min(l, p.l), max(r, p.r))
    colunas = []
    for l, r in sorted(trechos.values()):
        if colunas and l <= colunas[-1][1]:
            colunas[-1] = (colunas[-1][0], max(colunas[-1][1], r))
        else:
            colunas.append((l, r))
    return colunas


def grade_da_regua(colunas, lim_lin):
    """A grade da régua, no formato de faixas(), para coluna_de e consertar: cada limite no meio
    de um vão, não entre as medianas das células (na pág. 63 do Core Rulebook, o Special vai até
    x=409, depois do limite que as medianas dariam)."""
    lim_col = [(colunas[k][1] + colunas[k + 1][0]) / 2 for k in range(len(colunas) - 1)]
    return SimpleNamespace(colunas=list(colunas), lim_col=lim_col, lim_lin=lim_lin)


def regua_da_tabela(tab):
    """(colunas, mapa) quando a régua do corpo refina a grade do Docling, senão None. mapa[k] é a
    coluna do Docling da maioria das palavras da coluna k da régua. A régua só vale quando tem
    mais colunas, só divide (cada coluna do Docling com pelo menos uma da régua, na ordem), e as
    colunas da régua que dividem uma coluna do Docling têm palavra em quase todas as linhas do
    corpo: a prosa justificada abre vão largo em poucas linhas. Toda célula de uma coluna com
    texto precisa de palavra do PDF, senão a redistribuição perderia o texto dela."""
    corpo = [p for p in tab.palavras
             if p.cel is not None and not p.cel.cabecalho and p.cel.cs == 1 and p.cel.i >= tab.nh]
    colunas = regua_de(corpo)
    if len(colunas) <= tab.nc:
        return None
    grade = grade_da_regua(colunas, [])
    por_coluna = defaultdict(list)
    for p in corpo:
        por_coluna[coluna_de((p.l + p.r) / 2, grade)].append(p)
    mapa = [Counter(p.cel.j for p in por_coluna[k]).most_common(1)[0][0] for k in range(len(colunas))]
    if set(mapa) != set(range(tab.nc)) or any(b < a for a, b in zip(mapa, mapa[1:])):
        return None
    linhas = len({p.linha for p in corpo})
    for k, j in enumerate(mapa):
        if mapa.count(j) > 1 and len({p.linha for p in por_coluna[k]}) < QUASE_TODAS * linhas:
            return None
    com_palavra = {id(p.cel) for p in tab.palavras if p.cel is not None}
    if any(c.cs == 1 and c.texto.strip() and id(c) not in com_palavra for c in tab.celulas):
        return None
    return colunas, mapa


def aplicar_regua(tab, colunas, mapa):
    """Cada palavra de célula de uma coluna só, do cabeçalho e do corpo, vai para a coluna da
    régua em que cai o meio dela, na linha da célula em que o Docling a pôs. É pelo x em toda a
    régua, não só nas colunas da régua da coluna do Docling dela: na pág. 53 do Core Rulebook, o
    Docling juntou colunas diferentes em cada linha ("2 1" na 1ª, "2 +0" na 2ª). A célula mesclada
    fica com as palavras dela e passa a cobrir as colunas da régua das colunas que cobria; a
    palavra que cai dentro dela também fica nela. Cada célula de uma coluna fica na posição que
    recebeu mais palavras dela (no empate, a mais à esquerda), se livre; as outras posições ganham
    célula nova, e a célula que ficou sem palavra sai. Devolve as células cujas palavras mudaram:
    o texto delas tem de sair das palavras, mesmo com as mesmas letras ("- -" e "-" não têm
    nenhuma, e a conferência das letras não veria o traço perdido)."""
    grade = grade_da_regua(colunas, [])
    primeira, ultima = {}, {}
    for k, j in enumerate(mapa):
        primeira.setdefault(j, k)
        ultima[j] = k
    antes = defaultdict(set)   # célula -> palavras dela
    for p in tab.palavras:
        if p.cel is not None:
            antes[id(p.cel)].add(id(p))
    dona = {}   # (linha, coluna da régua) -> célula
    for c in tab.celulas:
        if c.cs > 1:
            c.j, c.cs = primeira[c.j], ultima[c.j + c.cs - 1] - primeira[c.j] + 1
            for i in range(c.i, c.i + c.rs):
                for k in range(c.j, c.j + c.cs):
                    dona[(i, k)] = c
    por_posicao = defaultdict(list)
    votos = defaultdict(Counter)   # célula de origem -> posição -> palavras
    for p in tab.palavras:
        if p.cel is not None and p.cel.cs == 1:
            pos = (p.cel.i, coluna_de((p.l + p.r) / 2, grade))
            por_posicao[pos].append(p)
            votos[id(p.cel)][pos] += 1
    for c in sorted((c for c in tab.celulas if c.cs == 1), key=lambda c: (c.i, c.j)):
        if votos[id(c)]:
            pos = max(votos[id(c)], key=lambda pos: (votos[id(c)][pos], -pos[1]))
            if pos not in dona:
                dona[pos] = c
                c.j = pos[1]
    novas = []
    for pos, ps in sorted(por_posicao.items()):
        destino = dona.get(pos)
        if destino is None:
            origem = ps[0].cel
            destino = SimpleNamespace(i=pos[0], j=pos[1], rs=origem.rs, cs=1, texto="", cabecalho=origem.cabecalho,
                                      orig={}, caixa=None, tab=False)
            dona[pos] = destino
            novas.append(destino)
        for p in ps:
            p.cel = destino
    donas = {id(c) for c in dona.values()}
    tab.celulas = [c for c in tab.celulas if c.cs > 1 or id(c) in donas] + novas
    tab.nc = len(colunas)
    tab.consertos += 1
    depois = defaultdict(set)
    for p in tab.palavras:
        if p.cel is not None:
            depois[id(p.cel)].add(id(p))
    return {id(c) for c in tab.celulas if antes[id(c)] != depois[id(c)]}


def grupo_do_rotulo(l, r, colunas):
    """(j0, j1): o menor grupo de colunas vizinhas da régua que cobre a largura do rótulo, pela
    tinta das colunas: j0 é a última que começa até l (0 se nenhuma) e j1, a primeira que termina
    depois de r (a última se nenhuma)."""
    j0 = max((k for k, (a, _) in enumerate(colunas) if a <= l), default=0)
    j1 = next((k for k, (_, b) in enumerate(colunas) if b >= r), len(colunas) - 1)
    return j0, max(j0, j1)


def subir_rotulos(tab, colunas):
    """Rótulo de grupo do cabeçalho ("Spells per Day", pág. 63 do Core Rulebook): o trecho cujas
    palavras a régua pôs em duas ou mais células do cabeçalho, de uma coluna só, na mesma linha.
    Sobe para a linha de cima como célula mesclada sobre o menor grupo de colunas que cobre a
    largura dele; na linha 0, fica nela e só a mescla muda. Se a linha de destino já tem texto ou
    mescla nessas colunas, o rótulo fica onde caiu. A mescla do Docling nunca é rótulo: as palavras
    dela estão numa célula só. Devolve os id das células tocadas."""
    trechos = defaultdict(list)
    for p in tab.palavras:
        if p.cel is not None and p.cel.i < tab.nh:
            trechos[(p.linha, p.trecho)].append(p)
    tocadas = set()
    for ps in sorted(trechos.values(), key=lambda ps: min(p.l for p in ps)):
        celulas = {id(p.cel): p.cel for p in ps}
        if len(celulas) < 2 or any(c.cs > 1 for c in celulas.values()) or len({c.i for c in celulas.values()}) > 1:
            continue
        j0, j1 = grupo_do_rotulo(min(p.l for p in ps), max(p.r for p in ps), colunas)
        destino = max(0, ps[0].cel.i - 1)
        meus = {id(p) for p in ps}
        restantes = defaultdict(int)   # célula -> palavras que ficam nela
        for p in tab.palavras:
            if p.cel is not None and id(p) not in meus:
                restantes[id(p.cel)] += 1
        if any(c.i <= destino < c.i + c.rs and c.j <= j1 and j0 < c.j + c.cs
               and (c.cs > 1 or restantes[id(c)] or (c.texto.strip() and id(c) not in celulas))
               for c in tab.celulas):
            continue
        nova = SimpleNamespace(i=destino, j=j0, rs=1, cs=j1 - j0 + 1, texto="", cabecalho=True, orig={},
                               caixa=None, tab=False)
        for p in ps:
            p.cel = nova
        # saem as células que ficaram sem palavra: uma vazia na posição da mescla apagaria o texto dela
        tab.celulas = [c for c in tab.celulas
                       if restantes[id(c)] or not (id(c) in celulas or (c.i == destino and j0 <= c.j <= j1
                                                                        and c.cs == 1 and not c.texto.strip()))]
        tab.celulas.append(nova)
        tocadas |= {id(c) for c in celulas.values()} | {id(nova)}
    return tocadas


def eh_bloco(tab):
    """Bloco de estatística, de magia ou de item que o layout marcou como tabela: 1 coluna, ou
    linhas de "rótulo e valor" em boa parte do corpo, com o rótulo em negrito e o valor em texto
    normal no mesmo trecho ("Init +2", "AC 14"). Na tabela, cada célula tem um estilo só: nos
    dois livros, nenhuma tabela de verdade passa de 29% dessas linhas, e os blocos ficam entre
    46% e 83%."""
    if tab.nc == 1:
        return True
    por_linha = defaultdict(list)
    for p in tab.palavras:
        if p.cel is not None and not p.cel.cabecalho:
            por_linha[p.linha].append(p)
    if len(por_linha) < BLOCO_MIN_LINHAS:
        return False
    rotulos = 0
    for ps in por_linha.values():
        ps.sort(key=lambda p: p.l)
        if any(a.negrito and not z.negrito and a.trecho == z.trecho for a, z in zip(ps, ps[1:])):
            rotulos += 1
    return rotulos / len(por_linha) >= BLOCO_MIN_ROTULOS


def linhas_partidas(tab):
    """Linhas do PDF cujas palavras caem em mais de uma linha do corpo da tabela."""
    inicios = defaultdict(set)
    for p in tab.palavras:
        if p.cel is not None and not p.cel.cabecalho:
            inicios[p.linha].add(p.cel.i)
    partidas = [k for k, v in inicios.items() if len(v) > 1 and not linha_coberta_por_mescla(tab, k)]
    return partidas, len(inicios)


def linha_coberta_por_mescla(tab, k):
    """A linha do PDF está toda em células que ocupam várias linhas (rótulo centrado): não é deriva."""
    cels = {id(p.cel): p.cel for p in tab.palavras if p.linha == k and p.cel is not None}
    inicios = {c.i for c in cels.values()}
    return any(all(c.i <= i < c.i + c.rs for i in inicios) for c in cels.values() if c.rs > 1)


def tirar_titulo(tab):
    """1ª linha do PDF na caixa, em fonte bem maior que a da tabela e com as palavras nas
    células: é o título que o Docling engoliu no cabeçalho."""
    usadas = [p for p in tab.palavras if p.cel is not None or getattr(p, "orfa", False)]
    if len(usadas) < 4:
        return
    primeira = min(p.linha for p in usadas)
    da_linha = [p for p in usadas if p.linha == primeira]
    resto = [p for p in usadas if p.linha != primeira]
    if not resto or len(da_linha) == len(usadas):
        return
    if statistics.median(p.h for p in da_linha) < TITULO_MIN_FONTE * statistics.median(p.h for p in resto):
        return
    if any(p.cel is not None and not p.cel.cabecalho and p.cel.i >= tab.nh for p in da_linha):
        return  # uma palavra da linha está no corpo: não é título
    # O Docling ou pôs as palavras dela nas células do cabeçalho de verdade ("Ocean d%"), ou deu
    # a ela uma linha só sua, seguida de outra linha de cabeçalho. A 1ª linha de um sumário, em
    # fonte maior, é uma linha da tabela, e não entra em nenhum dos dois casos.
    celulas = {id(p.cel) for p in da_linha if p.cel is not None}
    misturada = any(q.cel is not None and id(q.cel) in celulas for q in resto)
    propria = (tab.nh >= 2 and all(p.cel is None or p.cel.i == 0 for p in da_linha)
               and not any(q.cel is not None and q.cel.i == 0 for q in resto))
    if not (misturada or propria):
        return
    tab.titulo = sorted(da_linha, key=lambda p: p.l)
    for p in da_linha:
        p.tocada_de = p.cel
        p.cel = None
        p.orfa = False
        p.titulo = True


def consertar(tab, grade):
    """Os três consertos: pedaço de palavra com tabulação, trecho partido numa mescla e trecho
    que vaza para a coluna vizinha. Devolve as células tocadas."""
    tocadas = set()
    dono = {}
    for c in tab.celulas:
        for i in range(c.i, c.i + c.rs):
            for j in range(c.j, c.j + c.cs):
                dono[(i, j)] = c
    for p in tab.palavras:
        if getattr(p, "orfa", False):
            i = sum(p.meio > v for v in grade.lim_lin)
            j = coluna_de((p.l + p.r) / 2, grade)
            c = dono.get((i, j))
            if c is None:  # posição vazia na grade: célula nova
                c = SimpleNamespace(i=i, j=j, rs=1, cs=1, texto="", cabecalho=i < tab.nh, orig={},
                                    caixa=None, tab=False)
                tab.celulas.append(c)
                dono[(i, j)] = c
            p.cel = c
            tocadas.add(id(c))
    por_trecho = defaultdict(list)
    for p in tab.palavras:
        por_trecho[p.trecho].append(p)

    def outros_trechos(celula, trecho):
        return {q.trecho for q in tab.palavras if q.cel is celula and q.trecho != trecho}

    for trecho, membros in por_trecho.items():
        for a, z in zip(membros, membros[1:]):
            if a.cel is None or z.cel is None or a.cel is z.cel:
                continue
            # na mesma linha do PDF, a palavra seguinte cai nas colunas da mescla ou logo depois
            # dela (a caixa de outra célula, estragada pela tabulação, pode tê-la puxado)
            mescla = a.cel.cs > 1 and a.cel.j <= z.cel.j <= a.cel.j + a.cel.cs
            vazou = ((z.l + z.r) / 2 < grade.colunas[z.cel.j][0] and z.cel.j == a.cel.j + a.cel.cs
                     and bool(outros_trechos(z.cel, trecho)))
            if mescla or vazou:
                destino = a.cel
                for q in membros[membros.index(z):]:
                    if q.cel is not None:
                        tocadas.add(id(q.cel))
                        q.cel = destino
                tocadas.add(id(destino))
                tab.consertos += 1
                break
    return tocadas


def separar_linhas_juntadas(tab):
    """Linha da tabela que junta duas ou mais linhas completas do PDF (cada uma com palavras em
    todas as colunas da linha) junta duas entradas ("orangutan / plague zombie" e "17 / 289"):
    vira uma linha por linha completa. Linha do PDF incompleta é continuação da completa de
    cima. Só vale em tabela de linhas simples (pelo menos 80% das linhas do corpo numa linha só
    do PDF), em linha sem mescla, e quando nenhuma coluna das linhas de cima chega perto da
    margem direita dela: aí a coluna quebrou por falta de espaço, e é uma entrada só ("Greater
    Two-Weapon* / Fighting", pág. 117). Devolve as células tocadas."""
    por_linha = defaultdict(list)
    for p in tab.palavras:
        if p.cel is not None and not p.cel.cabecalho:
            por_linha[p.cel.i].append(p)
    if not por_linha or sum(len({p.linha for p in ps}) == 1 for ps in por_linha.values()) < 0.8 * len(por_linha):
        return set()
    margem = defaultdict(float)   # a direita mais longe de cada coluna, no corpo
    fins = defaultdict(dict)      # coluna -> (linha da tabela, linha do PDF) -> direita do texto
    for ps in por_linha.values():
        for p in ps:
            margem[p.cel.j] = max(margem[p.cel.j], p.r)
            chave = (p.cel.i, p.linha)
            fins[p.cel.j][chave] = max(fins[p.cel.j].get(chave, 0), p.r)
    h = statistics.median(p.h for ps in por_linha.values() for p in ps)
    # coluna alinhada à direita ("58,000 gp", "36 ft."): o texto encosta na margem sem ter quebrado
    a_direita = {j for j, f in fins.items()
                 if sum(r >= margem[j] - MARGEM_QUEBRA * h for r in f.values()) >= 0.7 * len(f)}
    separar = {}
    for i, ps in por_linha.items():
        if i < tab.nh or any(c.i == i and (c.rs > 1 or c.cs > 1) for c in tab.celulas):
            continue
        colunas = defaultdict(set)
        for p in ps:
            colunas[p.linha].add(p.cel.j)
        todas = set().union(*colunas.values())
        completas = sorted(k for k, js in colunas.items() if len(todas) >= 2 and js == todas)
        quebrou = any(p.r >= margem[p.cel.j] - MARGEM_QUEBRA * h
                      for p in ps if completas and p.linha in completas[:-1] and p.cel.j not in a_direita)
        if len(completas) >= 2 and not quebrou:
            separar[i] = completas
    if not separar:
        return set()
    novo_inicio, atual = {}, 0
    for i in range(tab.nr):
        novo_inicio[i] = atual
        atual += len(separar.get(i, [None]))
    for c in tab.celulas:
        fim = c.i + c.rs - 1
        c.i, c.rs = novo_inicio[c.i], novo_inicio[fim] + len(separar.get(fim, [None])) - novo_inicio[c.i]
    tocadas = set()
    for i, completas in separar.items():
        base = novo_inicio[i]
        novas = {}
        for p in por_linha[i]:
            m = max((n for n, k in enumerate(completas) if k <= p.linha), default=0)
            if m == 0:
                destino = p.cel
            else:
                destino = novas.get((m, p.cel.j))
                if destino is None:
                    destino = SimpleNamespace(i=base + m, j=p.cel.j, rs=1, cs=1, texto="", cabecalho=False,
                                              orig={}, caixa=None, tab=False)
                    novas[(m, p.cel.j)] = destino
            tocadas.update({id(p.cel), id(destino)})
            p.cel = destino
        for c in tab.celulas:  # a linha de cima fica com a altura de uma linha
            if c.i == base:
                c.rs = 1
        tab.celulas += list(novas.values())
    tab.nr = atual
    tab.consertos += len(separar)
    return tocadas


# ---------- faixa da linha partida ----------
def eh_continuacao(linha, abertura, todas, coluna):
    """A linha do PDF continua a linha da tabela aberta por abertura (outra linha do PDF, ou None):
    não tem palavra na 1ª coluna ("(water)", pág. 480 do Core Rulebook), ou tem, recuada em
    relação à da abertura, e sem palavra em todas as colunas (todas): é o recuo francês da Paizo
    ("Fighting", 7 pt à direita de "Greater", pág. 117). Sem recuo, abre linha, como "Lock" (pág.
    159), que é título de seção; recuada e completa também, como "Stunning Critical*" (pág. 115),
    que é um talento abaixo do outro. coluna(p) dá a coluna da palavra."""
    primeira = [p for p in linha if coluna(p) == 0]
    if not primeira:
        return True
    da_abertura = [p for p in abertura or [] if coluna(p) == 0]
    if not da_abertura:
        return False
    recuo = min(p.l for p in primeira) - min(p.l for p in da_abertura)
    h = statistics.median(p.h for p in primeira)
    return recuo > RECUO_MIN * h and not todas <= {coluna(p) for p in linha}


def agrupar_linhas(linhas, todas, coluna, abertura=None):
    """As linhas do PDF (listas de palavras, em ordem) agrupadas, cada grupo uma linha da tabela:
    a linha de continuação cola no grupo da linha que o abriu, e as outras abrem grupo. abertura
    é a linha que abriu o grupo de cima: se a 1ª linha a continua, ela e as continuações seguintes
    ficam no 1º grupo, comparadas com a abertura. Devolve os índices em linhas."""
    grupos, quem_abriu = [], None
    for n, linha in enumerate(linhas):
        if not grupos:
            grupos.append([n])
            continua = abertura is not None and eh_continuacao(linha, abertura, todas, coluna)
            quem_abriu = abertura if continua else linha
        elif eh_continuacao(linha, quem_abriu, todas, coluna):
            grupos[-1].append(n)
        else:
            grupos.append([n])
            quem_abriu = linha
    return grupos


def fechar_faixa(linhas_tab, linhas_de, pdf_de):
    """A faixa fechada pelas linhas do PDF: toda linha do PDF de uma linha da faixa entra, e toda
    linha da tabela de uma linha do PDF da faixa entra, sem buraco entre a menor e a maior, até
    não mudar."""
    while True:
        do_pdf = set().union(*(pdf_de[i] for i in linhas_tab))
        novas = linhas_tab | set().union(*(linhas_de[k] for k in do_pdf))
        novas = set(range(min(novas), max(novas) + 1))
        if novas == linhas_tab:
            return linhas_tab
        linhas_tab = novas


def simbolos_de(textos):
    """Os pedaços sem letra nem número dos textos ("-"): a conferência das letras não os vê, e o
    traço de uma célula sumiria sem aviso."""
    return Counter(x for t in textos for x in t.translate(COMO_O_DOCLING).split() if not chave_texto(x))


def palavras_da_faixa(tab, linhas_tab, linhas_pdf):
    """(palavras, fecha): as palavras das células das linhas da faixa e, das sem célula nas linhas
    do PDF dela, só as que cobrem letras ou traços que faltariam ("Staggering Critical*", pág. 115
    do Core Rulebook; o "-" do Warhammer, pág. 143), como na deriva. fecha diz se nenhuma letra
    nem traço das células do Docling da faixa se perde."""
    usadas = [p for p in tab.palavras if p.cel is not None and p.cel.i in linhas_tab]
    textos = [c.texto for c in tab.celulas if c.i in linhas_tab]
    falta = letras_de(textos) - letras_de(p.texto for p in usadas)
    falta_traco = simbolos_de(textos) - simbolos_de(p.texto for p in usadas)
    for p in tab.palavras:
        if p.cel is not None or getattr(p, "titulo", False) or p.linha not in linhas_pdf:
            continue
        chave = Counter(chave_texto(p.texto))
        if chave and falta and all(falta[x] >= n for x, n in chave.items()):
            usadas.append(p)
            falta -= chave
        elif not chave and falta_traco[p.texto] > 0:
            usadas.append(p)
            falta_traco -= Counter([p.texto])
    return usadas, not falta and not falta_traco


def refazer_faixas(tab, grade):
    """Linha do PDF partida entre duas linhas da tabela, sem chegar à deriva: só a faixa em volta
    dela é refeita, pelas linhas do PDF, e o resto da tabela fica como o Docling a deu. A faixa
    são as linhas da tabela das linhas partidas, fechadas pelas linhas do PDF; as que têm linha
    da tabela em comum viram uma. Se a 1ª linha do PDF da faixa continua a linha da tabela de
    cima, esta entra na faixa. Cada linha do PDF abre uma linha da tabela, menos a de
    continuação, que cola na de cima (eh_continuacao). A coluna de cada palavra é a da célula
    dela; na falta, a da grade pelo meio dela, nunca a do trecho: na pág. 117 do Core Rulebook,
    "Fighting* Dex 17," é um trecho só e cruza duas colunas. Fica como está a faixa com célula de
    várias linhas ou colunas, ou em que alguma letra ou traço das células do Docling se perderia:
    o alerta da linha partida continua. As faixas são refeitas de baixo para cima, e as linhas de
    baixo andam a diferença. Devolve os id das células tocadas."""
    partidas, _ = linhas_partidas(tab)
    if not partidas:
        return set()
    linhas_de, pdf_de = defaultdict(set), defaultdict(set)   # linha do PDF -> linhas da tabela; e o contrário
    for p in tab.palavras:
        if p.cel is not None and not p.cel.cabecalho:
            linhas_de[p.linha].add(p.cel.i)
            pdf_de[p.cel.i].add(p.linha)

    def coluna(p):
        return p.cel.j if p.cel is not None else coluna_de((p.l + p.r) / 2, grade)

    def abertura(i):
        """A 1ª linha do PDF da linha da tabela i, se ela é do corpo."""
        if i < tab.nh or not pdf_de[i]:
            return None
        k = min(pdf_de[i])
        return [p for p in tab.palavras if p.linha == k and p.cel is not None and not p.cel.cabecalho]

    lista = [fechar_faixa(set(linhas_de[k]), linhas_de, pdf_de) for k in partidas]
    while True:
        juntas = []
        for f in sorted(lista, key=min):
            if juntas and min(f) <= max(juntas[-1]):
                juntas[-1] = fechar_faixa(juntas[-1] | f, linhas_de, pdf_de)
            else:
                juntas.append(f)
        crescidas = []
        for f in juntas:
            linhas_pdf = set().union(*(pdf_de[i] for i in f))
            ps, _ = palavras_da_faixa(tab, f, linhas_pdf)
            primeira = [p for p in ps if p.linha == min(linhas_pdf)]
            de_cima = abertura(min(f) - 1)
            if de_cima is not None and eh_continuacao(primeira, de_cima, {coluna(p) for p in ps}, coluna):
                f = fechar_faixa(f | {min(f) - 1}, linhas_de, pdf_de)
            crescidas.append(f)
        if crescidas == lista:
            break
        lista = crescidas
    tocadas = set()
    for f in sorted(lista, key=min, reverse=True):
        i0, i1 = min(f), max(f)
        if i0 < tab.nh or any(c.i <= i1 and i0 < c.i + c.rs and (c.rs > 1 or c.cs > 1 or c.cabecalho)
                              for c in tab.celulas):
            continue
        linhas_pdf = set().union(*(pdf_de[i] for i in f))
        ps, fecha = palavras_da_faixa(tab, f, linhas_pdf)
        if not fecha:
            continue
        por_linha = defaultdict(list)
        for p in ps:
            por_linha[p.linha].append(p)
        ordem = sorted(por_linha)
        grupos = agrupar_linhas([por_linha[k] for k in ordem], {coluna(p) for p in ps}, coluna)
        destino = {}   # palavra -> (linha nova, coluna)
        for g, grupo in enumerate(grupos):
            for n in grupo:
                for p in por_linha[ordem[n]]:
                    destino[id(p)] = (i0 + g, coluna(p))
        novas = {}
        for p in ps:
            pos = destino[id(p)]
            if pos not in novas:
                novas[pos] = SimpleNamespace(i=pos[0], j=pos[1], rs=1, cs=1, texto="", cabecalho=False, orig={},
                                             caixa=None, tab=False)
            p.cel = novas[pos]
        diferenca = len(grupos) - (i1 - i0 + 1)
        tocadas |= {id(c) for c in tab.celulas if i0 <= c.i <= i1} | {id(c) for c in novas.values()}
        tab.celulas = [c for c in tab.celulas if not i0 <= c.i <= i1]
        for c in tab.celulas:
            if c.i > i1:
                c.i += diferenca
        tab.celulas += list(novas.values())
        tab.nr += diferenca
        tab.consertos += 1
    return tocadas


def letras_de(textos):
    """As letras e números dos textos, sem ordem: a conferência de que nada sumiu nem sobrou."""
    return Counter(chave_texto(" ".join(textos)))


def palavra_vizinha(p, palavras):
    """A palavra com célula mais perto de p: a que vem logo antes dela na mesma linha do PDF
    (o "+11" que fecha "base attack bonus"); senão, na mesma coluna (sobreposição na horizontal),
    a menor distância na vertical."""
    candidatas = [q for q in palavras if q.cel is not None and q is not p]
    antes = [q for q in candidatas if q.linha == p.linha and q.r <= p.l + 1]
    if antes:
        return max(antes, key=lambda q: q.r)
    mesma_coluna = [q for q in candidatas if min(q.r, p.r) > max(q.l, p.l)]
    if mesma_coluna:
        return min(mesma_coluna, key=lambda q: abs(q.meio - p.meio))
    return min(candidatas, key=lambda q: abs(q.meio - p.meio) + abs((q.l + q.r) / 2 - (p.l + p.r) / 2),
               default=None)


def dona_da_palavra(p, palavras, celulas, faltas):
    """A célula da palavra que o Docling pôs na tabela e a sobreposição deixou de fora: a da
    palavra logo antes dela no mesmo trecho (o "+11" que fecha "base attack bonus", pág. 115 do
    Core Rulebook, que o Docling pôs na descrição); senão, a célula do Docling que tem as letras
    dela no texto e não no texto refeito (faltas: id da célula -> letras que faltam), cuja caixa,
    com a folga de MARGEM_CAIXA, mais a toca. A vizinha na linha seria de outra coluna: "Dmg (M)"
    para "Critical", no cabeçalho do meio da tabela da pág. 143, e "Bead of force" para "3,000
    gp", pág. 498, cuja caixa só encosta na da célula. Senão, a da palavra vizinha. A 1ª regra
    usa o trecho, e o trecho pode cruzar colunas ("Fighting* Dex 17,", pág. 117)."""
    antes = [q for q in palavras if q.cel is not None and q is not p and q.linha == p.linha
             and q.trecho == p.trecho and q.r <= p.l + 1]
    if antes:
        return max(antes, key=lambda q: q.r).cel
    chave = Counter(chave_texto(p.texto))
    caixa = (p.l, p.t, p.r, p.b)

    def toque(c):
        l, t, r, b = c.caixa
        return intersecao(caixa, (l - MARGEM_CAIXA, t - MARGEM_CAIXA, r + MARGEM_CAIXA, b + MARGEM_CAIXA))

    candidatas = [c for c in celulas if getattr(c, "caixa", None) and toque(c) > 0
                  and all(faltas[id(c)][x] >= n for x, n in chave.items())]
    if candidatas:
        return max(candidatas, key=toque)
    vizinha = palavra_vizinha(p, palavras)
    return vizinha.cel if vizinha is not None else None


def alertar_lado_a_lado(tab):
    """Alerta da célula com dois trechos (dois valores separados por vão largo) numa linha só do
    PDF: a coluna dela pode ser duas juntadas, pelo Docling ou, na célula rica, por um trecho largo
    que fundiu as colunas da régua. Só conta a célula de uma linha: na prosa justificada de várias
    linhas, o espaço largo não é coluna. Fica de fora o cabeçalho e a mescla."""
    por_celula = defaultdict(list)
    for p in tab.palavras:
        if p.cel is not None:
            por_celula[id(p.cel)].append(p)
    lado_a_lado = 0
    for c in tab.celulas:
        if c.cabecalho or c.cs > 1:
            continue
        por_linha = defaultdict(set)
        for p in por_celula.get(id(c), []):
            por_linha[p.linha].add(p.trecho)
        if len(por_linha) == 1 and any(len(v) > 1 for v in por_linha.values()):
            lado_a_lado += 1
    if lado_a_lado:
        tab.alertas.append(f"{lado_a_lado} célula(s) com dois valores lado a lado: o Docling pode ter "
                           f"juntado duas colunas")


def refazer_celulas(tab, com_faixas=True):
    """Texto novo das células com tabulação e das tocadas pelos consertos; as outras ficam com o
    texto do Docling. No fim, as letras e números das células (mais os do título tirado) têm de
    ser os das células do Docling: se faltar, a palavra que o Docling pôs na tabela e a
    sobreposição deixou de fora vai para a célula dela (dona_da_palavra); se ainda não fechar, a
    tabela volta a ser a do Docling, com alerta. com_faixas=False (a deriva se aplicava e não
    fechou as letras) deixa as linhas partidas como estão."""
    grade = faixas(tab)
    if grade is None:
        return
    original = [(c, c.i, c.j, c.rs, c.cs, c.texto) for c in tab.celulas]
    nr, nc, nh = tab.nr, tab.nc, tab.nh
    do_docling = {id(c): c.texto for c in tab.celulas}
    antes = letras_de(c.texto for c in tab.celulas)
    tirar_titulo(tab)
    tocadas, pela_regua = set(), set()
    regua = regua_da_tabela(tab)
    if regua is not None:   # o Docling juntou colunas: os consertos seguem na grade da régua
        colunas, mapa = regua
        pela_regua = aplicar_regua(tab, colunas, mapa)
        tocadas |= pela_regua
        tocadas |= subir_rotulos(tab, colunas)
        grade = grade_da_regua(colunas, grade.lim_lin)
    tocadas |= consertar(tab, grade)
    tocadas |= separar_linhas_juntadas(tab)
    pela_faixa = refazer_faixas(tab, grade) if com_faixas else set()
    tocadas |= pela_faixa
    for p in tab.palavras:
        if getattr(p, "titulo", False) and p.tocada_de is not None:
            tocadas.add(id(p.tocada_de))
    def escrever():
        """Se houve conserto, todas as células saem da mesma atribuição das palavras: cada palavra
        do PDF fica numa célula só, e nada sai duas vezes (a célula que perdeu uma palavra para a
        vizinha também é refeita). A célula cujo texto refeito tem as mesmas letras e números
        fica com o texto do Docling, menos a que a régua mudou e a da faixa refeita, que não tem
        texto do Docling (a célula só com "-" ficaria vazia)."""
        if not (tocadas or tab.titulo or any(c.tab for c in tab.celulas)):
            return
        por_celula = defaultdict(list)
        for p in tab.palavras:
            if p.cel is not None:
                por_celula[id(p.cel)].append(p)
        for c in tab.celulas:
            docling = do_docling.get(id(c), "")
            novo = em_ordem(por_celula.get(id(c), []))
            c.texto = (novo if c.tab or id(c) in pela_regua or id(c) in pela_faixa
                       or chave_texto(novo) != chave_texto(docling) else docling)

    def depois():
        return letras_de([c.texto for c in tab.celulas] + [p.texto for p in tab.titulo])

    escrever()
    falta = antes - depois()
    if falta:  # palavra que o Docling tinha na tabela e a sobreposição deixou de fora
        faltas = {id(c): letras_de([do_docling.get(id(c), "")]) - letras_de([c.texto]) for c in tab.celulas}
        for p in tab.palavras:
            chave = Counter(chave_texto(p.texto))
            if (p.cel is None and not getattr(p, "titulo", False) and chave
                    and all(falta[x] >= n for x, n in chave.items())):
                dona = dona_da_palavra(p, tab.palavras, tab.celulas, faltas)
                if dona is not None:
                    p.cel = dona
                    faltas[id(dona)] -= chave
                    tocadas.add(id(p.cel))
                    falta -= chave
        escrever()
    if antes - depois():  # palavra a mais é texto que o Docling perdeu dentro da tabela
        for c, i, j, rs, cs, texto in original:
            c.i, c.j, c.rs, c.cs, c.texto = i, j, rs, cs, texto
        tab.celulas = [x[0] for x in original]
        tab.nr, tab.nc, tab.nh, tab.titulo, tab.consertos = nr, nc, nh, [], 0
        tab.alertas.append("células não refeitas: as letras do PDF não fecharam com as do Docling")
        return
    if tab.titulo:  # linha do cabeçalho que ficou vazia sai
        vazias = [i for i in range(tab.nh) if not any(c.texto.strip() for c in tab.celulas if c.i == i)]
        for i in sorted(vazias, reverse=True):
            tab.celulas = [c for c in tab.celulas if not (c.i == i and c.rs == 1)]
            for c in tab.celulas:
                if c.i > i:
                    c.i -= 1
                elif c.i + c.rs > i:
                    c.rs -= 1
            tab.nr -= 1
            tab.nh -= 1
    alertar_lado_a_lado(tab)
    partidas, _ = linhas_partidas(tab)
    if partidas:
        tab.alertas.append(f"{len(partidas)} linha(s) do PDF partida(s) entre duas linhas da tabela")


def refazer_por_linhas(tab, grade):
    """Deriva: cada linha do PDF vira uma linha da tabela, nas colunas do Docling. Entram as
    palavras que estão nas células do Docling e, das outras, só as que cobrem letras que faltariam:
    a que ele exportou fora da tabela não sai duas vezes. Devolve False, sem mexer na tabela, se
    alguma letra das células do Docling se perderia."""
    antes = letras_de(c.texto for c in tab.celulas)
    usadas = [p for p in tab.palavras if p.cel is not None or getattr(p, "orfa", False)]
    falta = antes - letras_de(p.texto for p in usadas)
    for p in tab.palavras:
        chave = Counter(chave_texto(p.texto))
        if falta and p not in usadas and chave and all(falta[x] >= n for x, n in chave.items()):
            usadas.append(p)
            falta -= chave
    if falta:
        return False
    linhas = sorted({p.linha for p in usadas})
    novas = []
    for n, k in enumerate(linhas):
        por_coluna = defaultdict(list)
        da_linha = [p for p in usadas if p.linha == k]
        por_trecho = defaultdict(list)
        for p in da_linha:
            por_trecho[p.trecho].append(p)
        for membros in por_trecho.values():
            l, r = min(p.l for p in membros), max(p.r for p in membros)
            por_coluna[coluna_de((l + r) / 2, grade)].extend(membros)
        for j, ps in por_coluna.items():
            novas.append(SimpleNamespace(i=n, j=j, rs=1, cs=1, texto=em_ordem(ps), cabecalho=False, orig={},
                                         caixa=None, tab=False))
    tab.celulas, tab.nr, tab.nh = novas, len(linhas), 1
    return True


def blocos_de_texto(tab):
    """Bloco que não é tabela, como texto: [é título, texto, caixa] de cada parágrafo. É título a
    linha em outra família de fonte, e a linha toda em negrito que abre o bloco (o nome) ou que
    tem fonte menor que a do corpo (o versalete de "Defense", "Construction"), como o Docling
    marca nos blocos que ele exporta como texto. Linha que começa em negrito, ou que vem depois de
    linha curta, abre parágrafo; tabulação separa parágrafos. As palavras são as que estão nas
    células do Docling, mais as de dentro da caixa que cobrem o que faltar: se as letras não
    fecharem com as das células, devolve None, e a tabela fica como o Docling a deu."""
    usadas = [p for p in tab.palavras if p.cel is not None or getattr(p, "orfa", False)]
    antes = letras_de(c.texto for c in tab.celulas)
    falta = antes - letras_de(p.texto for p in usadas)
    for p in tab.palavras:
        chave = Counter(chave_texto(p.texto))
        if falta and p not in usadas and chave and all(falta[x] >= n for x, n in chave.items()):
            usadas.append(p)
            falta -= chave
    if not usadas or antes - letras_de(p.texto for p in usadas):
        return None
    familias, tamanhos = Counter(), Counter()
    for p in usadas:
        familias[p.familia] += len(p.texto)
        tamanhos[round(p.h * 2) / 2] += len(p.texto)
    principal = familias.most_common(1)[0][0]
    corpo = tamanhos.most_common(1)[0][0]
    direita = max(p.r for p in usadas)
    primeira = min(p.linha for p in usadas)
    saida = []   # [é título, texto, caixa]
    curta = True
    for k in sorted({p.linha for p in usadas}):
        da_linha = sorted((p for p in usadas if p.linha == k), key=lambda p: p.l)
        pedacos, atual = [], []
        for p in da_linha:
            if atual and (p.tab or p.trecho != atual[-1].trecho and p.l - atual[-1].r > 2 * VAO_TRECHO * p.h):
                pedacos.append(atual)
                atual = []
            atual.append(p)
        pedacos.append(atual)
        negrito = all(p.negrito for p in da_linha)
        menor = statistics.median(p.h for p in da_linha) < corpo - 0.5
        titulo = all(p.familia != principal for p in da_linha) or (negrito and (k == primeira or menor))
        for n, ps in enumerate(pedacos):
            texto = em_ordem(ps)
            caixa = (min(p.l for p in ps), min(p.t for p in ps), max(p.r for p in ps), max(p.b for p in ps))
            if titulo and n == 0:
                saida.append([True, texto, caixa])
            elif titulo or n > 0 or curta or ps[0].negrito or not saida or saida[-1][0]:
                saida.append([False, texto, caixa])
            else:
                anterior = saida[-1]
                anterior[1] = emendar(anterior[1], texto)
                anterior[2] = (min(anterior[2][0], caixa[0]), anterior[2][1], max(anterior[2][2], caixa[2]),
                               caixa[3])
        curta = da_linha[-1].r < direita - FOLGA_LINHA_CURTA
    return saida


# ---------- célula rica (a tabela inteira numa célula só) ----------
def eh_celula_rica(tab):
    """Tabela 1×1 cuja célula é um grupo de textos com o texto guardado (texto_rico): o Docling
    pôs a tabela inteira numa célula só (Tabela 1-2 do Bestiary). Precisa ser decidida antes de
    eh_bloco, que trataria a tabela de uma coluna como bloco de texto."""
    return tab.nr == 1 and tab.nc == 1 and len(tab.celulas) == 1 and "texto_rico" in tab.celulas[0].orig


def refazer_celula_rica(tab):
    """A tabela de célula rica pelas letras da caixa: não há grade do Docling, então tudo sai do PDF.
    - Cabeçalho: as linhas do começo todas em negrito; se não há nenhuma, ou se todas são em
      negrito, a 1ª linha.
    - Colunas: a régua do corpo (regua_de); a coluna de cada palavra, pelo meio dela.
    - Linhas: as do PDF, com a de continuação colada na de cima (agrupar_linhas). O cabeçalho e o
      corpo são agrupados cada um por si: a linha do corpo sem nada na 1ª coluna não cola numa
      linha do cabeçalho.
    - O rótulo de grupo do cabeçalho vira mescla sobre as colunas dele (subir_rotulos): "Challenge
      Rating", sozinho na 1ª linha, fica nela, sobre as colunas de CR 7 a 11.
    - A célula de uma linha com dois trechos ganha o alerta de lado a lado: um trecho largo do
      corpo (linha de seção, nota) pode ter fundido duas colunas da régua.
    Devolve False, sem mexer na tabela, se a régua não separa colunas (o trecho largo fundiu todas)
    ou se as letras e números das células novas não são os do texto da célula rica: nem falta,
    nem sobra."""
    rico = tab.celulas[0].orig["texto_rico"]
    por_linha = defaultdict(list)
    for p in tab.palavras:
        por_linha[p.linha].append(p)
    linhas = [sorted(por_linha[k], key=lambda p: p.l) for k in sorted(por_linha)]
    em_negrito = next((k for k, linha in enumerate(linhas) if not all(p.negrito for p in linha)), len(linhas))
    no_cabecalho = em_negrito if 0 < em_negrito < len(linhas) else 1
    colunas = regua_de([p for linha in linhas[no_cabecalho:] for p in linha])
    if len(colunas) < 2:   # uma coluna só não é tabela: um trecho largo fundiu as colunas
        return False
    grade = grade_da_regua(colunas, [])

    def coluna(p):
        return coluna_de((p.l + p.r) / 2, grade)

    todas = {coluna(p) for p in tab.palavras}
    grupos = agrupar_linhas(linhas[:no_cabecalho], todas, coluna)
    grupos += [[no_cabecalho + n for n in g] for g in agrupar_linhas(linhas[no_cabecalho:], todas, coluna)]
    original = (tab.celulas, tab.nr, tab.nc, tab.nh, [(p, p.cel) for p in tab.palavras])
    celulas = {}   # (linha da tabela, coluna) -> célula
    for i, grupo in enumerate(grupos):
        for k in grupo:
            for p in linhas[k]:
                pos = (i, coluna(p))
                if pos not in celulas:
                    celulas[pos] = SimpleNamespace(i=i, j=pos[1], rs=1, cs=1, texto="", cabecalho=k < no_cabecalho,
                                                   orig={}, caixa=None, tab=False)
                p.cel = celulas[pos]
    tab.celulas, tab.nr, tab.nc = list(celulas.values()), len(grupos), len(colunas)
    tab.nh = sum(1 for g in grupos if g[0] < no_cabecalho)
    subir_rotulos(tab, colunas)
    das_celulas = defaultdict(list)
    for p in tab.palavras:
        das_celulas[id(p.cel)].append(p)
    for c in tab.celulas:
        c.texto = em_ordem(das_celulas[id(c)])
    if letras_de([rico]) != letras_de(c.texto for c in tab.celulas):   # nem falta nem sobra
        tab.celulas, tab.nr, tab.nc, tab.nh, celula_de = original
        for p, cel in celula_de:
            p.cel = cel
        return False
    tab.consertos += 1
    alertar_lado_a_lado(tab)
    return True


# ---------- itens novos (para as etapas seguintes alinharem o .md) ----------
def item_de_texto(texto, caixa, pagina, altura):
    l, t, r, b = caixa
    bbox = {"l": l, "t": altura - t, "r": r, "b": altura - b, "coord_origin": "BOTTOMLEFT"}
    return SimpleNamespace(tipo="texts", chave=chave_texto(texto), texto=texto, bbox=bbox, pagina=pagina,
                           decoracao=False, caixas=[(pagina, (l, altura - t, r, altura - b), None)],
                           recuperado=None, tabela=None)


def linhas_e_itens_do_texto(partes, pagina, altura):
    linhas, itens = [], []
    for titulo, texto, caixa in partes:
        md = f"## {escapar_md(texto)}" if titulo else escapar_md(texto)
        linhas += [md, ""]
        itens.append(item_de_texto(texto, caixa, pagina, altura))
    return linhas[:-1], itens


def titulo_da_tabela(tab, altura):
    pedacos, atual = [], []
    for p in tab.titulo:
        if atual and (p.tab or p.trecho != atual[-1].trecho):
            pedacos.append(atual)
            atual = []
        atual.append(p)
    pedacos.append(atual)
    partes = []
    for n, ps in enumerate(pedacos):
        caixa = (min(p.l for p in ps), min(p.t for p in ps), max(p.r for p in ps), max(p.b for p in ps))
        partes.append((n == 0, em_ordem(ps), caixa))
    return linhas_e_itens_do_texto(partes, tab.pagina, altura)


# ---------- tabela partida por figura ----------
def tipo_da_celula(texto):
    texto = texto.strip()
    if not texto:
        return None
    return "numero" if NUMERO.match(texto) else "texto"


def continua(primeira, segunda):
    """A 2ª tabela é continuação da 1ª: mesmo número de colunas, nenhuma célula de cabeçalho, e a
    1ª linha dela tem, em cada coluna, o tipo (número ou texto) da maioria do corpo da 1ª."""
    if primeira.nc != segunda.nc or any(c.cabecalho for c in segunda.celulas):
        return False
    corpo = [c for c in primeira.celulas if c.i >= max(primeira.nh, 1)]
    if not corpo:
        return False
    for j in range(primeira.nc):
        tipos = Counter(t for c in corpo if c.j == j and (t := tipo_da_celula(c.texto)))
        linha0 = [tipo_da_celula(c.texto) for c in segunda.celulas if c.i == 0 and c.j == j]
        if tipos and linha0 and linha0[0] and linha0[0] != tipos.most_common(1)[0][0]:
            return False
    return True


def juntar(primeira, segunda):
    deslocar = primeira.nr
    for c in segunda.celulas:
        c.i += deslocar
    primeira.celulas += segunda.celulas
    primeira.nr += segunda.nr
    primeira.alertas += [a for a in segunda.alertas if a not in primeira.alertas]


# ---------- o trecho ----------
def blocos_de_tabela(linhas):
    """(início, fim, texto) de cada bloco de linhas de tabela do .md."""
    blocos, i = [], 0
    while i < len(linhas):
        if linhas[i].startswith("|"):
            j = i
            while j < len(linhas) and linhas[j].startswith("|"):
                j += 1
            blocos.append((i, j, "\n".join(linhas[i:j])))
            i = j
        else:
            i += 1
    return blocos


def decidir(tab, tipo):
    """O que fazer com a tabela: refazer a célula rica, virar texto, refazer as linhas (deriva) ou
    as células."""
    if tab.palavras:
        if eh_celula_rica(tab):   # a tabela 1×1 seria tratada como bloco de texto por eh_bloco
            if refazer_celula_rica(tab):
                tab.acao = "celulas"
            else:
                tab.alertas.append("tabela dentro de uma célula não refeita: as letras do PDF não fecharam "
                                   "com as do Docling")
            return
        if eh_bloco(tab):
            tab.texto = blocos_de_texto(tab)
            if tab.texto:
                tab.acao = "texto"
            else:
                tab.alertas.append("bloco marcado como tabela, não convertido em texto: as letras do "
                                   "PDF não fecharam com as do Docling")
            return
        grade = faixas(tab)
        partidas, total = linhas_partidas(tab) if grade else ([], 0)
        deriva = bool(grade) and len(partidas) >= DERIVA_MIN_LINHAS and len(partidas) >= DERIVA_MIN_FRACAO * total
        if deriva and refazer_por_linhas(tab, grade):
            tab.acao = "linhas"
            tab.alertas.append("linhas refeitas pelas linhas do PDF: a grade do Docling escorregava")
            return
        antes = [(c.i, c.j, c.texto) for c in tab.celulas]
        # a deriva que não fechou as letras não passa para as faixas: com tantas linhas partidas,
        # elas refariam a tabela quase inteira, e o alerta da linha partida fica
        refazer_celulas(tab, com_faixas=not deriva)
        if [(c.i, c.j, c.texto) for c in tab.celulas] != antes:
            tab.acao = "celulas"
    elif tipo != NATIVA and (any(c.cs > 1 or c.rs > 1 for c in tab.celulas) or tab.nh > 1):
        tab.alertas.append("página escaneada: a mescla e o cabeçalho de várias linhas ficam sem "
                           "conferência no PDF")


def tabelas_do_trecho(linhas, tipo, itens, pdf, cache, rel):
    """As tabelas do trecho, já decididas: (k do item, início, fim, tabela), na ordem do .md. Cada
    tabela do JSON fica com o bloco do .md igual à exportação do Docling dela, procurado a partir
    do último achado: não depende do alinhamento, que escorrega depois de uma tabela com célula
    rica (tabela dentro de tabela). A célula rica é achada pelo texto dos filhos (texto_rico)."""
    blocos = blocos_de_tabela(linhas)
    usados, cursor, tabelas = set(), 0, []
    for k, item in enumerate(itens):
        if item.tipo != "tables" or getattr(item, "tabela", None) is None:
            continue
        esperado = exportar_como_docling(item.tabela.get("data") or {})
        achado = next((n for n in list(range(cursor, len(blocos))) + list(range(cursor))
                       if n not in usados and blocos[n][2] == esperado), None)
        if achado is None:
            rel["diferentes"] += 1
            continue
        usados.add(achado)
        cursor = achado + 1
        letras, altura = None, None
        if tipo == NATIVA and pdf is not None:
            if item.pagina not in cache:
                cache[item.pagina] = ler_pagina(pdf, item.pagina)
            letras, altura = cache[item.pagina]
        tab = montar_tabela(item, letras, altura)
        tab.altura = altura
        decidir(tab, tipo)
        tabelas.append((k, blocos[achado][0], blocos[achado][1], tab))
    return sorted(tabelas, key=lambda t: t[1])


def grupos_de_tabelas(todas, linhas_de):
    """Tabela partida por figura entra no grupo da de cima, também de um trecho para o seguinte.
    todas: (parte, k, início, fim, tabela) na ordem do livro. A 1ª tabela do grupo decide."""
    grupos = []
    for idx, (n, k, ini, fim, t1) in enumerate(todas):
        if grupos:
            t0 = todas[grupos[-1][0]][4]
            pn, _, _, pfim, _ = todas[idx - 1]
            if pn == n:
                meio = linhas_de[n][pfim:ini]
            elif pn == n - 1 and not MARCAR_QUEBRA_DE_PAGINA:   # o fim de um trecho e o começo do seguinte
                meio = linhas_de[pn][pfim:] + linhas_de[n][:ini]
            else:
                meio = None
            if (meio is not None and t0.acao != "texto" and t1.acao != "texto" and not t1.titulo
                    and all(not x.strip() or FIGURA.match(x) for x in meio)
                    and any(FIGURA.match(x) for x in meio) and continua(t0, t1)):
                grupos[-1].append(idx)
                continue
        grupos.append([idx])
    return grupos


def contar_refeita(t, rel):
    """A tabela com as células ou as linhas refeitas entra no 📊, também o pedaço juntado a outra
    (a faixa da pág. 323 do Bestiary é do 2º pedaço do índice de habilidades)."""
    if t.acao in ("celulas", "linhas"):
        rel[t.acao] += 1
        rel["consertos"] += t.consertos
        rel["paginas"].add(t.pagina)


def bloco_da_tabela(t0, linhas_originais, rel, juntou, seguinte=""):
    """Linhas do .md e itens novos da tabela (ou do bloco que virou texto). O alerta não entra de
    novo se a linha seguinte à tabela já é ele (a etapa rodou sobre um .md já ajustado)."""
    if t0.acao == "texto":
        partes = t0.texto
        rel["texto"] += 1
        rel["paginas"].add(t0.pagina)
        return linhas_e_itens_do_texto(partes, t0.pagina, t0.altura)
    bloco, itens_bloco = [], []
    if t0.titulo:
        bloco, itens_bloco = titulo_da_tabela(t0, t0.altura)
        bloco.append("")
        rel["titulos"] += 1
        rel["paginas"].add(t0.pagina)
    nova = exportar(t0).split("\n")
    if nova != linhas_originais or juntou:
        rel["exportadas"] += 1
    contar_refeita(t0, rel)
    bloco += nova
    if t0.alertas and not seguinte.startswith(ALERTA):
        bloco += ["", f"<!-- ⚠️ tabela para revisar (pág. {t0.pagina}): {'; '.join(t0.alertas)} -->"]
        rel["alertas"].append(t0.pagina)
    return bloco, itens_bloco


def montar_trecho(linhas, itens, trocas, trocar, antes_de, tirar):
    """O .md e os itens novos do trecho. trocas: início -> (fim, linhas novas); trocar: k -> itens
    que tomam o lugar do item (bloco convertido); antes_de: k -> itens que entram antes (título);
    tirar: k das tabelas juntadas a outra."""
    saida, i = [], 0
    while i < len(linhas):
        if i in trocas:
            fim, bloco = trocas[i]
            saida += bloco
            i = fim
            # a linha em branco que sobra onde saiu uma tabela juntada (só ali: o resto do .md
            # fica como estava, inclusive as linhas em branco seguidas de um bloco de código)
            while not bloco and i < len(linhas) and not linhas[i].strip() and (not saida or not saida[-1].strip()):
                i += 1
            continue
        saida.append(linhas[i])
        i += 1
    novos = []
    for k, item in enumerate(itens):
        if k in tirar:
            continue
        if k in trocar:
            novos += trocar[k]
            continue
        novos += antes_de.get(k, [])
        novos.append(item)
    return "\n".join(saida).strip("\n"), novos


def ler_pagina(pdf, pag):
    try:
        page = pdf[pag - 1]
        try:
            textpage = page.get_textpage()
            try:
                altura = page.get_height()
                return letras_da_pagina(textpage, altura), altura
            finally:
                textpage.close()
        finally:
            page.close()
    except Exception as e:
        log.warning(f"Letras da página {pag} não lidas pelo pypdfium2 ({type(e).__name__}: {e}); "
                    f"as tabelas dela ficam só com a exportação")
        return None, None


def novo_relatorio():
    return {"exportadas": 0, "celulas": 0, "consertos": 0, "linhas": 0, "texto": 0, "titulos": 0,
            "juntadas": 0, "diferentes": 0, "alertas": [], "paginas": set()}


def imprimir_relatorio(rel):
    feito = []
    if rel["celulas"]:
        feito.append(f"{rel['celulas']} com células refeitas pelo PDF")
    if rel["linhas"]:
        feito.append(f"{rel['linhas']} com as linhas refeitas (deriva)")
    if rel["texto"]:
        feito.append(f"{rel['texto']} bloco(s) que não era(m) tabela, agora texto")
    if rel["titulos"]:
        feito.append(f"{rel['titulos']} título(s) tirado(s) do cabeçalho")
    if rel["juntadas"]:
        feito.append(f"{rel['juntadas']} pedaço(s) de tabela partida juntado(s)")
    if feito or rel["exportadas"]:
        print(f"📊 Tabelas: {rel['exportadas']} exportada(s) com mescla e cabeçalho como no livro"
              + (f"; {', '.join(feito)}" if feito else "")
              + (f", nas páginas {resumir_intervalos(sorted(rel['paginas']))}" if rel["paginas"] else ""))
    if rel["alertas"]:
        print(f"   ⚠️  {len(rel['alertas'])} tabela(s) para revisar (comentário ⚠️ depois de cada uma), "
              f"nas páginas {resumir_intervalos(sorted(set(rel['alertas'])))}")
    if rel["diferentes"]:
        print(f"   {rel['diferentes']} tabela(s) ficaram como estavam: as linhas do .md não eram a "
              f"exportação do Docling")


def ajustar_tabelas(ctx, unidades, partes):
    """Etapa da montagem: as tabelas de cada trecho. Trecho não convertido fica como está. Os
    itens novos de cada trecho só vão para ctx.itens no fim, se a etapa inteira deu certo."""
    rel = novo_relatorio()
    linhas_de, itens_de, todas = {}, {}, []
    pdf = pdfium.PdfDocument(str(ctx.caminho_pdf))
    try:
        cache = {}
        for n, ((tipo, pags), texto) in enumerate(zip(unidades, partes)):
            if not arquivos_unidade(ctx, tipo, pags).md.exists():
                continue
            itens = itens_da_unidade(ctx, tipo, pags)
            if not any(i.tipo == "tables" for i in itens):
                continue
            linhas_de[n], itens_de[n] = texto.split("\n"), itens
            todas += [(n, *t) for t in tabelas_do_trecho(linhas_de[n], tipo, itens, pdf, cache, rel)]
            cache.clear()
    finally:
        pdf.close()
    trocas, trocar, antes_de, tirar = defaultdict(dict), defaultdict(dict), defaultdict(dict), defaultdict(set)
    extras = defaultdict(list)   # trecho -> páginas de outro trecho cujas linhas vieram para ele
    for grupo in grupos_de_tabelas(todas, linhas_de):
        n0, k0, ini0, fim0, t0 = todas[grupo[0]]
        for idx in grupo[1:]:
            n, k, ini, fim, t = todas[idx]
            juntar(t0, t)
            trocas[n][ini] = (fim, [])
            tirar[n].add(k)
            if n != n0:
                tipo0, pags0 = unidades[n0]
                extras[(tipo0, tuple(pags0))].append(t.pagina)
            rel["juntadas"] += 1
            rel["paginas"].add(t.pagina)
            contar_refeita(t, rel)
        seguinte = next((x for x in linhas_de[n0][fim0:] if x.strip()), "")
        bloco, itens_bloco = bloco_da_tabela(t0, linhas_de[n0][ini0:fim0], rel, len(grupo) > 1, seguinte)
        trocas[n0][ini0] = (fim0, bloco)
        if t0.acao == "texto" and itens_bloco:
            trocar[n0][k0] = itens_bloco
        elif itens_bloco:
            antes_de[n0][k0] = itens_bloco
    novas, guardar = list(partes), {}
    for n, linhas in linhas_de.items():
        tipo, pags = unidades[n]
        novas[n], guardar[(tipo, tuple(pags))] = montar_trecho(linhas, itens_de[n], trocas[n], trocar[n],
                                                                antes_de[n], tirar[n])
    if getattr(ctx, "itens", None) is None:
        ctx.itens = {}
    ctx.itens.update(guardar)
    ctx.paginas_extras = dict(extras)   # a etapa dos caracteres procura o traço dessas linhas lá
    imprimir_relatorio(rel)
    return novas
