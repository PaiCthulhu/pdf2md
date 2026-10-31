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
- Deriva: quando as linhas da grade escorregam em relação às do PDF (índices), cada linha do
  PDF vira uma linha da tabela.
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
    como na grade do docling-core."""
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
        celulas.append(SimpleNamespace(i=i, j=j, rs=rs, cs=cs, texto=c.get("text") or "",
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
    Two-Weapon / Fighting*", pág. 117). Devolve as células tocadas."""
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


def refazer_celulas(tab):
    """Texto novo das células com tabulação e das tocadas pelos consertos; as outras ficam com o
    texto do Docling. No fim, as letras e números das células (mais os do título tirado) têm de
    ser os das células do Docling: se faltar, a palavra que o Docling pôs na tabela e a
    sobreposição deixou de fora vai para a célula da vizinha; se ainda não fechar, a tabela volta
    a ser a do Docling, com alerta."""
    grade = faixas(tab)
    if grade is None:
        return
    original = [(c, c.i, c.j, c.rs, c.cs, c.texto) for c in tab.celulas]
    nr, nh = tab.nr, tab.nh
    do_docling = {id(c): c.texto for c in tab.celulas}
    antes = letras_de(c.texto for c in tab.celulas)
    tirar_titulo(tab)
    tocadas = consertar(tab, grade)
    tocadas |= separar_linhas_juntadas(tab)
    for p in tab.palavras:
        if getattr(p, "titulo", False) and p.tocada_de is not None:
            tocadas.add(id(p.tocada_de))
    def escrever():
        """Se houve conserto, todas as células saem da mesma atribuição das palavras: cada palavra
        do PDF fica numa célula só, e nada sai duas vezes (a célula que perdeu uma palavra para a
        vizinha também é refeita). A célula cujo texto refeito tem as mesmas letras e números
        fica com o texto do Docling."""
        por_celula = defaultdict(list)
        for p in tab.palavras:
            if p.cel is not None:
                por_celula[id(p.cel)].append(p)
        if not (tocadas or tab.titulo or any(c.tab for c in tab.celulas)):
            return por_celula
        for c in tab.celulas:
            docling = do_docling.get(id(c), "")
            novo = em_ordem(por_celula.get(id(c), []))
            c.texto = novo if c.tab or chave_texto(novo) != chave_texto(docling) else docling
        return por_celula

    def depois():
        return letras_de([c.texto for c in tab.celulas] + [p.texto for p in tab.titulo])

    por_celula = escrever()
    falta = antes - depois()
    if falta:  # palavra que o Docling tinha na tabela e a sobreposição deixou de fora
        for p in tab.palavras:
            chave = Counter(chave_texto(p.texto))
            if (p.cel is None and not getattr(p, "titulo", False) and chave
                    and all(falta[x] >= n for x, n in chave.items())):
                vizinha = palavra_vizinha(p, tab.palavras)
                if vizinha is not None:
                    p.cel = vizinha.cel
                    tocadas.add(id(p.cel))
                    falta -= chave
        por_celula = escrever()
    if antes - depois():  # palavra a mais é texto que o Docling perdeu dentro da tabela
        for c, i, j, rs, cs, texto in original:
            c.i, c.j, c.rs, c.cs, c.texto = i, j, rs, cs, texto
        tab.celulas = [x[0] for x in original]
        tab.nr, tab.nh, tab.titulo, tab.consertos = nr, nh, [], 0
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
    # alertas
    lado_a_lado = 0
    for c in tab.celulas:
        if c.cabecalho or c.cs > 1:
            continue
        da = [p for p in por_celula.get(id(c), []) if p.cel is c]
        por_linha = defaultdict(set)
        for p in da:
            por_linha[p.linha].add(p.trecho)
        # só célula de uma linha: na prosa justificada de várias linhas, o espaço largo não é coluna
        if len(por_linha) == 1 and any(len(v) > 1 for v in por_linha.values()):
            lado_a_lado += 1
    if lado_a_lado:
        tab.alertas.append(f"{lado_a_lado} célula(s) com dois valores lado a lado: o Docling pode ter "
                           f"juntado duas colunas")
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
    """O que fazer com a tabela: virar texto, refazer as linhas (deriva) ou as células."""
    if tab.palavras:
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
        if (grade and len(partidas) >= DERIVA_MIN_LINHAS and len(partidas) >= DERIVA_MIN_FRACAO * total
                and refazer_por_linhas(tab, grade)):
            tab.acao = "linhas"
            tab.alertas.append("linhas refeitas pelas linhas do PDF: a grade do Docling escorregava")
            return
        antes = [(c.i, c.j, c.texto) for c in tab.celulas]
        refazer_celulas(tab)
        if [(c.i, c.j, c.texto) for c in tab.celulas] != antes:
            tab.acao = "celulas"
    elif tipo != NATIVA and (any(c.cs > 1 or c.rs > 1 for c in tab.celulas) or tab.nh > 1):
        tab.alertas.append("página escaneada: a mescla e o cabeçalho de várias linhas ficam sem "
                           "conferência no PDF")


def tabelas_do_trecho(linhas, tipo, itens, pdf, cache, rel):
    """As tabelas do trecho, já decididas: (k do item, início, fim, tabela), na ordem do .md. Cada
    tabela do JSON fica com o bloco do .md igual à exportação do Docling dela, procurado a partir
    do último achado: não depende do alinhamento, que escorrega depois de uma tabela com célula
    rica (tabela dentro de tabela), que esta etapa não refaz."""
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
    if t0.acao in ("celulas", "linhas"):
        rel[t0.acao] += 1
        rel["consertos"] += t0.consertos
        rel["paginas"].add(t0.pagina)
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
