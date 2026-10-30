"""Níveis dos títulos, pelos marcadores do PDF. A etapa da montagem (ajustar_titulos) também
chama a dos links no sumário."""

# O Docling marca todo título com o mesmo nível ("##"). Na montagem, se o PDF tem marcadores
# (o sumário do painel lateral do leitor de PDF):
#   - título que bate com um marcador (nome igual ou quase, página próxima) fica no nível
#     dele: topo do sumário (capítulo) = "#", o nível seguinte = "##", e assim por diante;
#   - título fora dos marcadores fica no nível do seu estilo de fonte, quando os títulos desse
#     estilo que bateram concordam; senão, um nível abaixo do último título de nível
#     conhecido. Nunca "#";
#   - marcador de capítulo ou seção cujo título não está no texto (o nome está na arte) entra
#     como título: o capítulo no começo da página dele; a seção antes da figura da página
#     que vem antes do primeiro título dela, ou antes desse título, se não houver figura.
# A página de cada linha vem do JSON salvo de cada trecho: nada é reconvertido.

import bisect
import ctypes
import difflib
import re
from collections import Counter, defaultdict
from types import SimpleNamespace

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from .. import config
from ..config import NIVEIS_PELOS_MARCADORES, NATIVA, log
from .documento import (
    CERCA_DE_CODIGO, DISTANCIA_MAX_PAGINAS, SEMELHANCA_MIN, chave_texto, chaves_titulo,
    um_comeca_o_outro, itens_da_unidade, alinhar_linhas,
)
from .sumario import links_no_sumario


TITULO_MD = re.compile(r"^(#{1,6}) +(\S.*)$")
# Marcador que é o nome do título mais um índice ("Spells - A", "Spells-B", "Parte 2", "Itens - 10")
# é item de uma série de navegação, não o título: nem "quase igual" nem "começo do nome" casam
INDICE_DE_SERIE = re.compile(r"(?:\s*[-–—:]\s*|\s+)(?:\d{1,3}|[A-Z])$")
INSERIR_ATE_NIVEL = 1             # marcador sem título no texto entra até este nível (0 = capítulo)
ESTILO_MIN_TITULOS = 5            # títulos casados de um estilo para ele virar regra...
ESTILO_MIN_CONCORDANCIA = 0.8     # ...com pelo menos esta fração deles no mesmo nível


def ler_marcadores(pdf, paginas):
    """Marcadores que apontam para as páginas selecionadas, na ordem do sumário."""
    marcadores = []
    for ordem, item in enumerate(pdf.get_toc()):
        dest = item.get_dest()
        indice = dest.get_index() if dest is not None else None
        titulo = " ".join((item.get_title() or "").split())
        if titulo and indice is not None and indice + 1 in paginas:
            marcadores.append(SimpleNamespace(titulo=titulo, nivel=item.level, pagina=indice + 1,
                                              ordem=ordem, chave=chave_texto(titulo),
                                              chaves=chaves_titulo(titulo), usado=False))
    return marcadores


def estilo_do_titulo(textpage, bbox, altura):
    """(tamanho efetivo, fonte, peso) do texto na linha do meio do título, ou None."""
    topo, base = bbox["t"], bbox["b"]
    if bbox.get("coord_origin") == "TOPLEFT":
        topo, base = altura - topo, altura - base
    y = (topo + base) / 2
    estilos = Counter()
    nome = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    matriz = pdfium_c.FS_MATRIX()
    for fracao in (0.1, 0.3, 0.5, 0.7, 0.9):
        x = bbox["l"] + (bbox["r"] - bbox["l"]) * fracao
        i = pdfium_c.FPDFText_GetCharIndexAtPos(textpage.raw, x, y, 2.0, 2.0)
        if i < 0:
            continue
        # O tamanho "nominal" costuma vir 1.0, com a escala real na matriz do texto
        escala = 1.0
        if pdfium_c.FPDFText_GetMatrix(textpage.raw, i, ctypes.byref(matriz)):
            escala = (matriz.c ** 2 + matriz.d ** 2) ** 0.5 or 1.0
        tamanho = round(pdfium_c.FPDFText_GetFontSize(textpage.raw, i) * escala)
        nome.value = b""
        pdfium_c.FPDFText_GetFontInfo(textpage.raw, i, nome, len(nome), ctypes.byref(flags))
        fonte = re.sub(r"^[A-Z]{6}\+", "", nome.value.decode("utf-8", "replace"))  # tira o prefixo de subconjunto
        estilos[(tamanho, fonte, pdfium_c.FPDFText_GetFontWeight(textpage.raw, i))] += 1
    return estilos.most_common(1)[0][0] if estilos else None


def casar_marcadores(titulos, marcadores):
    """Cada título, na ordem, fica com o marcador livre de nome igual (ou quase) mais perto
    da página dele. Numa segunda passada, um nome que é o começo do outro também vale."""
    por_pagina = defaultdict(list)
    for m in marcadores:
        por_pagina[m.pagina].append(m)

    def candidatos(t):
        return [m for p in range(t.pagina - DISTANCIA_MAX_PAGINAS, t.pagina + DISTANCIA_MAX_PAGINAS + 1)
                for m in por_pagina.get(p, []) if not m.usado]

    def de_serie(m, t):
        """O marcador é o título mais o índice de uma série ("Spells - A" para "Spells")."""
        nome = INDICE_DE_SERIE.sub("", m.titulo)
        return nome != m.titulo and bool(chaves_titulo(nome) & t.chaves)

    for t in titulos:
        if not t.chave:
            continue
        iguais = [m for m in candidatos(t) if m.chaves & t.chaves]
        if iguais:
            escolhido = min(iguais, key=lambda m: abs(m.pagina - t.pagina))
        else:
            notas = [(difflib.SequenceMatcher(None, m.chave, t.chave).ratio(), m)
                     for m in candidatos(t) if min(len(m.chave), len(t.chave)) >= 8 and not de_serie(m, t)]
            nota, escolhido = max(notas, key=lambda par: par[0], default=(0, None))
            if nota < SEMELHANCA_MIN:
                escolhido = None
        if escolhido:
            escolhido.usado = True
            t.marcador = escolhido
    for t in titulos:
        if t.marcador or not t.chave:
            continue
        escolhido = min((m for m in candidatos(t) if um_comeca_o_outro(m.chave, t.chave) and not de_serie(m, t)),
                        key=lambda m: abs(m.pagina - t.pagina), default=None)
        if escolhido:
            escolhido.usado = True
            t.marcador = escolhido


def juntar_titulos_quebrados(titulos, marcadores, linhas_partes):
    """Título que o Docling quebrou em dois ("MOVEMENT, POSITION," + "AND DISTANCE"): se os
    dois, seguidos, formam o nome de um marcador perto da página, viram um título só, casado
    com ele. Só o marcador decide: sem ele, dois títulos seguidos podem ser dois de verdade.
    Devolve os títulos que sobram e as linhas a apagar (o 2º pedaço e o branco antes dele)."""
    por_chave = defaultdict(list)
    for m in marcadores:
        por_chave[m.chave].append(m)
    restantes, apagar = [], set()
    k = 0
    while k < len(titulos):
        a = titulos[k]
        b = titulos[k + 1] if k + 1 < len(titulos) else None
        if (b is not None and b.parte == a.parte
                and not any(linhas_partes[a.parte][i].strip() for i in range(a.linha + 1, b.linha))):
            m = next((m for m in por_chave.get(a.chave + b.chave, [])
                      if abs(m.pagina - a.pagina) <= DISTANCIA_MAX_PAGINAS
                      and (not m.usado or m in (a.marcador, b.marcador))), None)
            if m is not None and a.marcador in (None, m):
                if b.marcador is not None:
                    b.marcador.usado = False
                m.usado, a.marcador = True, m
                a.texto = f"{a.texto} {b.texto}"
                a.chave, a.chaves = chave_texto(a.texto), chaves_titulo(a.texto)
                apagar.update((a.parte, i) for i in range(a.linha + 1, b.linha + 1))
                restantes.append(a)
                k += 2
                continue
        restantes.append(a)
        k += 1
    return restantes, apagar


def regras_de_estilo(titulos):
    """Estilo de fonte -> nível do marcador, quando os títulos casados desse estilo concordam."""
    niveis = defaultdict(Counter)
    for t in titulos:
        if t.marcador and t.estilo:
            niveis[t.estilo][t.marcador.nivel] += 1
    regras = {}
    for estilo, contagem in niveis.items():
        nivel, n = contagem.most_common(1)[0]
        total = sum(contagem.values())
        if total >= ESTILO_MIN_TITULOS and n / total >= ESTILO_MIN_CONCORDANCIA:
            regras[estilo] = nivel
    return regras


def marcadores_a_inserir(marcadores, sequencia, titulos, unidades):
    """Onde entra cada marcador sem título casado, até INSERIR_ATE_NIVEL. sequencia é a lista
    (parte, item, linha) de todos os itens, na ordem de leitura.
    Capítulo: antes do primeiro item da página dele. Seção: a janela vai do último título
    casado da página que vem antes dela no sumário (título de tabela não conta: a tabela
    "flutua" na ordem de leitura) até o primeiro que vem depois; entra antes de (1) uma
    figura fora das bordas da página (a arte com o nome; a da borda é decoração); (2) um
    parágrafo que começa com o nome dela ("Rings bestow..."); (3) esse título que vem depois;
    (4) senão, no começo da janela. Sem linha casada a até DISTANCIA_MAX_PAGINAS (página só de
    figura, texto simples, JSON perdido): entra no começo do .md do trecho, se a página dele
    for a primeira do trecho; senão, não entra, porque a posição seria chute.
    Devolve {(parte, linha): [marcadores]}."""
    # Página "corrente" de cada item, sempre crescente (para o bisect): o Docling às vezes lista
    # uma figura da página anterior depois do primeiro item da seguinte
    paginas, corrente = [], 0
    for _, item, _ in sequencia:
        corrente = max(corrente, item.pagina)
        paginas.append(corrente)
    posicao = {(n, linha): k for k, (n, _, linha) in enumerate(sequencia) if linha is not None}
    casados = sorted(((posicao[(t.parte, t.linha)], t.marcador, t.de_tabela) for t in titulos
                      if t.marcador and (t.parte, t.linha) in posicao), key=lambda c: c[0])
    parte_que_comeca_em = {pags[0]: n for n, (_, pags) in enumerate(unidades)}
    insercoes = defaultdict(list)
    for m in marcadores:
        if m.usado or m.nivel > INSERIR_ATE_NIVEL:
            continue
        inicio = bisect.bisect_left(paginas, m.pagina)
        if inicio == len(paginas) or paginas[inicio] > m.pagina + DISTANCIA_MAX_PAGINAS:
            if m.pagina in parte_que_comeca_em:
                insercoes[(parte_que_comeca_em[m.pagina], 0)].append(m)
            continue
        alvo = inicio
        if m.nivel > 0 and paginas[inicio] == m.pagina:
            fim_pagina = bisect.bisect_right(paginas, m.pagina)
            da_pagina = [(k, mc, tabela) for k, mc, tabela in casados if inicio <= k < fim_pagina]
            inicio = max((k + 1 for k, mc, tabela in da_pagina if mc.ordem < m.ordem and not tabela),
                         default=inicio)
            limite = next((k for k, mc, _ in da_pagina if k >= inicio and mc.ordem > m.ordem), None)
            janela = range(inicio, limite if limite is not None else fim_pagina)
            figura = next((k for k in janela if sequencia[k][1].tipo == "pictures"
                           and not sequencia[k][1].decoracao), None)
            pelo_nome = next((k for k in janela if len(m.chave) >= 4 and sequencia[k][1].tipo == "texts"
                              and sequencia[k][1].chave.startswith(m.chave)), None)
            alvo = next((k for k in (figura, pelo_nome, limite) if k is not None), inicio)
        while alvo < len(sequencia) and sequencia[alvo][2] is None:  # item sem linha no .md
            alvo += 1
        if alvo < len(sequencia) and paginas[alvo] <= m.pagina + DISTANCIA_MAX_PAGINAS:
            n, _, linha = sequencia[alvo]
            insercoes[(n, linha)].append(m)
        elif m.pagina in parte_que_comeca_em:
            insercoes[(parte_que_comeca_em[m.pagina], 0)].append(m)
    for lista in insercoes.values():
        lista.sort(key=lambda m: m.ordem)
    return insercoes


def ler_titulos(ctx, unidades, partes):
    """Linhas de cada parte do Markdown, a sequência (parte, item, linha) de todos os itens dos
    JSONs e os títulos, com a página (e a posição, quando a linha casou com um item)."""
    linhas_partes, sequencia, titulos = [], [], []
    for n, ((tipo, pags), texto) in enumerate(zip(unidades, partes)):
        linhas = texto.split("\n")
        itens = itens_da_unidade(ctx, tipo, pags)
        paginas, linha_de = alinhar_linhas(linhas, itens, pags[0])
        sequencia += [(n, item, linha) for item, linha in zip(itens, linha_de)]
        item_da_linha = {linha: item for item, linha in zip(itens, linha_de) if linha is not None}
        cerca = None  # cerca do bloco de código aberto (``` ou mais longa)
        for i, linha in enumerate(linhas):
            c = CERCA_DE_CODIGO.match(linha)
            if cerca is None and c:
                cerca = c.group(1)
                continue
            if cerca is not None:
                if linha.strip() and set(linha.strip()) == {cerca[0]} and len(linha.strip()) >= len(cerca):
                    cerca = None
                continue
            m = TITULO_MD.match(linha)
            if m:
                item = item_da_linha.get(i)
                seguinte = next((x for x in linhas[i + 1:] if x.strip()), "")
                titulos.append(SimpleNamespace(
                    parte=n, linha=i, nivel=len(m.group(1)), texto=m.group(2),
                    chave=chave_texto(m.group(2)), chaves=chaves_titulo(m.group(2)),
                    pagina=paginas[i], nativa=tipo == NATIVA, bbox=item.bbox if item else None,
                    de_tabela=seguinte.startswith("|"),  # título de tabela "flutua" na página
                    estilo=None, marcador=None))
        linhas_partes.append(linhas)
    return linhas_partes, sequencia, titulos


def aplicar_niveis(pdf, unidades, linhas_partes, sequencia, titulos, marcadores):
    """Reescreve os títulos no nível dos marcadores. Devolve as novas linhas de cada parte e
    os títulos finais, na ordem (parte, linha, nível, texto, página)."""
    # Estilo de fonte dos títulos de página nativa (a escaneada não tem fonte)
    por_pagina = defaultdict(list)
    for t in titulos:
        if t.nativa and t.bbox:
            por_pagina[t.pagina].append(t)
    for pag, lista in por_pagina.items():
        try:
            page = pdf[pag - 1]
            try:
                textpage = page.get_textpage()
                try:
                    for t in lista:
                        t.estilo = estilo_do_titulo(textpage, t.bbox, page.get_height())
                finally:
                    textpage.close()
            finally:
                page.close()
        except Exception as e:  # sem estilo, os títulos da página caem nas outras regras
            log.warning(f"Estilo dos títulos da página {pag} não lido ({type(e).__name__}: {e})")

    casar_marcadores(titulos, marcadores)
    total = len(titulos)
    titulos, apagar = juntar_titulos_quebrados(titulos, marcadores, linhas_partes)
    juntados = total - len(titulos)
    regras = regras_de_estilo(titulos)
    insercoes = marcadores_a_inserir(marcadores, sequencia, titulos, unidades)

    titulo_da_linha = {(t.parte, t.linha): t for t in titulos}
    contagem = Counter()
    ultimo = None  # nível do último título de nível conhecido
    pilha = []     # (nível calculado, nível escrito) dos títulos "pais" abertos

    def escrever(nivel):
        """Fecha saltos: um título fica no máximo um nível abaixo do pai ("Spells - A", só de
        navegação, não vira título, e os feitiços sobem de #### para ###). Devolve o nível."""
        while pilha and pilha[-1][0] >= nivel:
            pilha.pop()
        escrito = min(nivel, pilha[-1][1] + 1) if pilha else nivel
        pilha.append((nivel, escrito))
        return escrito

    novas, finais = [], []
    for n, linhas in enumerate(linhas_partes):
        saida = []
        for i, linha in enumerate(linhas):
            for m in insercoes.get((n, i), []):
                ultimo = min(6, m.nivel + 1)
                nivel = escrever(ultimo)
                finais.append(SimpleNamespace(parte=n, linha=len(saida), nivel=nivel,
                                              texto=m.titulo, pagina=m.pagina))
                saida += [f"{'#' * nivel} {m.titulo}", ""]
                contagem["inseridos"] += 1
            if (n, i) in apagar:  # 2º pedaço de um título quebrado, já juntado ao 1º
                continue
            t = titulo_da_linha.get((n, i))
            if t:
                if t.marcador:
                    calculado = ultimo = min(6, t.marcador.nivel + 1)
                    contagem["marcador"] += 1
                elif t.estilo in regras:
                    calculado = ultimo = min(6, max(2, regras[t.estilo] + 1))
                    contagem["estilo"] += 1
                else:
                    calculado = min(6, (ultimo or 1) + 1)
                    contagem["abaixo"] += 1
                nivel = escrever(calculado)
                finais.append(SimpleNamespace(parte=n, linha=len(saida), nivel=nivel,
                                              texto=t.texto, pagina=t.pagina))
                linha = f"{'#' * nivel} {t.texto}"
            saida.append(linha)
        novas.append(saida)
    print(f"   {contagem['marcador']} pelo marcador, {contagem['estilo']} pelo estilo da fonte, "
          f"{contagem['abaixo']} abaixo do anterior; {contagem['inseridos']} inserido(s) a partir "
          f"do marcador; {juntados} quebrado(s) em duas linhas, juntado(s)")
    return novas, finais


def ajustar_titulos(ctx, unidades, partes):
    """Etapa da montagem: níveis dos títulos pelos marcadores do PDF e links no sumário do
    livro. Sem nada a fazer, devolve as partes como vieram."""
    pdf = pdfium.PdfDocument(str(ctx.caminho_pdf))
    try:
        marcadores = []
        if NIVEIS_PELOS_MARCADORES:
            marcadores = ler_marcadores(pdf, {p for _, pags in unidades for p in pags})
        if not marcadores and not config.LINKS_NO_SUMARIO:
            return partes
        linhas_partes, sequencia, titulos = ler_titulos(ctx, unidades, partes)
        if marcadores:
            print(f"🔖 Ajustando os níveis dos títulos pelos {len(marcadores)} marcadores do PDF...")
            linhas_partes, titulos = aplicar_niveis(pdf, unidades, linhas_partes, sequencia,
                                                    titulos, marcadores)
        if config.LINKS_NO_SUMARIO:
            links_no_sumario(linhas_partes, titulos, config.LINKS_NO_SUMARIO)
        return ["\n".join(linhas) for linhas in linhas_partes]
    finally:
        pdf.close()
