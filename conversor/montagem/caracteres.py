"""Caracteres invisíveis e traços: a etapa da montagem que tira do .md os resíduos da extração e
devolve os traços que o Docling trocou por hífen ou engoliu na quebra de linha."""

# O leitor padrão do Docling (docling-parse) lê o texto do PDF glifo a glifo, e o InDesign deixa no
# texto caracteres que não aparecem na página:
#   - soft hyphen (U+00AD), o hífen discricionário. Nos livros da Paizo, ele vem depois da 1ª
#     letra ("e<U+00AD>ffects"), para a palavra não ser hifenizada. Sai;
#   - U+0008, o tab de recuo à direita, entre o nome e o "CR" do bloco de estatística. Vira espaço,
#     e a linha que só tinha ele some;
#   - espaço de largura zero, word joiner e BOM. Saem.
# Outro caractere de controle ou desconhecido fica no texto e entra no aviso, com as páginas.
#
# Traços. O docling-parse lê travessão, meia-risca e hífen como "-" (só a largura do glifo
# muda), e o Docling trata todo "-" que fecha uma linha como hifenização: tira o sinal e junta as
# metades ("mind-|affecting" vira "mindaffecting", "13–|11" vira "1311"). Nos trechos nativos, o
# texto da página lido pelo pypdfium2, que vê o sinal certo, serve de prova. As duas buscas usam as
# letras e números em volta do traço (CONTEXTO de cada lado), que são os mesmos no PDF e no .md:
#   - o "-" do .md que casa com um traço do PDF vira o sinal dele;
#   - a forma colada (as mesmas letras e números, sem nada entre elas) ganha de volta o sinal que
#     fechava a linha no PDF. Quando o pypdfium2 marca esse hífen como hifenização (U+FFFE),
#     decide a prova do próprio livro: a forma com hífen ou a junta em outro ponto, ou, sem nenhuma
#     das duas, maiúscula depois ("Spell-Like"). Sem prova, vale a tendência do livro: se quase
#     todas as hifenizações com prova são de palavra composta (COMPOSTAS_MIN_FRACAO), como nos
#     livros da Paizo, que quase não hifenizam, ganha hífen; senão, fica junta. As sem prova entram
#     no aviso.
# O sinal segue a tipografia: travessão é "—" (pontuação, e "nulo" em DR 10/— e nas tabelas);
# meia-risca e sinal de menos são "-" (conta e intervalo: 1d4-1, 19-20), fora a meia-risca com
# espaço dos dois lados entre palavras, que é pontuação ("–"). Página escaneada não consulta o
# PDF: a camada de texto dela, se houver, é o OCR do scanner, não o que está no .md.

import re
import unicodedata
from collections import Counter, defaultdict
from types import SimpleNamespace

import pypdfium2 as pdfium

from ..config import NATIVA, log
from ..progresso import arquivos_unidade
from ..util import resumir_intervalos
from .documento import CERCA_DE_CODIGO, MARCA_DE_LISTA, itens_da_unidade, alinhar_linhas


INVISIVEIS = {"\N{SOFT HYPHEN}": "soft_hyphen", "\N{ZERO WIDTH SPACE}": "largura_zero",
              "\N{WORD JOINER}": "largura_zero", "\N{ZERO WIDTH NO-BREAK SPACE}": "largura_zero"}
RECUO = "\x08"                    # tab de recuo à direita do InDesign
HIFENIZACAO = chr(0xFFFE)         # o pypdfium2 troca por ele o hífen que fecha a linha, e tira a quebra
TRAVESSAO, MEIA_RISCA = "\N{EM DASH}", "\N{EN DASH}"
TIPO_DO_TRACO = {TRAVESSAO: "travessao", "\N{HORIZONTAL BAR}": "travessao",
                 MEIA_RISCA: "meia", "\N{MINUS SIGN}": "meia", "\N{FIGURE DASH}": "meia",
                 "-": "hifen", "\N{HYPHEN}": "hifen", "\N{NON-BREAKING HYPHEN}": "hifen",
                 HIFENIZACAO: "hifenizacao"}
MEIAS_RISCAS = "".join(c for c, tipo in TIPO_DO_TRACO.items() if tipo == "meia")
CONTEXTO = 6                      # letras e números de cada lado que identificam um traço na página
CONTEXTO_MAX = 48                 # até onde o contexto cresce para separar um traço de fim de linha repetido
# Hifenização sem prova ganha hífen se, das que têm prova no livro, pelo menos esta fração é de
# palavra composta ("mind-|affecting") e não de palavra partida ("num-|ber"), com este mínimo de
# casos. No Core Rulebook, 77 de 86 (90%); no Bestiary 1, 56 de 56
COMPOSTAS_MIN_FRACAO = 0.8
COMPOSTAS_MIN_CASOS = 10
SEPARADOR_DE_TABELA = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+$")
LINHA_DE_TABELA = re.compile(r"^\|.*\|$")
# O docling-core junta as linhas de um cabeçalho de tabela com " - " ("Treasure per Encounter -
# Slow"): esse "-" não está no PDF
SEPARADOR_DE_CABECALHO = re.compile(r"(?<=[^\s|] )-(?= [^\s|])")
CODIGO_OU_FORMULA = re.compile(r"`[^`]*`|\$[^$]+\$")
ENTIDADE = re.compile(r"&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);")
SUSPEITOS = {"Cc", "Cf", "Co", "Cs", "Cn"}  # controle, formato, uso privado, sem atribuição


def novo_relatorio():
    """Contagem do que mudou, caracteres desconhecidos (com as páginas) e hifenizações sem prova."""
    return SimpleNamespace(contagem=Counter(), desconhecidos=defaultdict(list), sem_prova=[])


def expandir(c):
    """O caractere como o Docling o escreve: ligadura (ﬁ, ﬂ) vira as letras."""
    return unicodedata.normalize("NFKC", c) if "\N{LATIN SMALL LIGATURE FF}" <= c <= "\N{LATIN SMALL LIGATURE ST}" else c


def minuscula(ch):
    """Minúscula com um caractere só: a do "İ" (U+0130) tem dois e desalinharia o fluxo."""
    m = ch.lower()
    return m if len(m) == 1 else ch


def saida_do_traco(tipo, entre_palavras):
    if tipo == "travessao":
        return TRAVESSAO
    if tipo == "meia" and entre_palavras:
        return MEIA_RISCA
    return "-"


def entre_palavras(linha, j):
    """O traço em linha[j] tem espaço dos dois lados e letra antes e depois: é pontuação."""
    antes, depois = linha[:j], linha[j + 1:]
    return (antes.endswith(" ") and depois.startswith(" ")
            and antes.rstrip()[-1:].isalpha() and depois.lstrip()[:1].isalpha())


def linhas_de_texto(linhas):
    """Para cada linha, se ela é texto do livro: fora de código, de fórmula ($$), de comentário,
    de figura e de separador de tabela."""
    marcas, cerca, formula = [], None, False
    for linha in linhas:
        s = linha.strip()
        if cerca is not None:
            if s and set(s) == {cerca[0]} and len(s) >= len(cerca):
                cerca = None
            marcas.append(False)
            continue
        c = CERCA_DE_CODIGO.match(linha)
        if c:
            cerca = c.group(1)
            marcas.append(False)
            continue
        if formula:
            formula = not s.endswith("$$")
            marcas.append(False)
            continue
        if s.startswith("$$"):
            formula = not (len(s) >= 4 and s.endswith("$$"))
            marcas.append(False)
            continue
        marcas.append(bool(s) and not s.startswith(("<!--", "![")) and not SEPARADOR_DE_TABELA.match(s))
    return marcas


def fora_de_traco(linha, cabecalho=False):
    """Posições da linha em que um "-" não é traço do livro: marcador de lista, código, fórmula e,
    no cabeçalho de tabela, o separador das linhas dele."""
    fora = set()
    m = MARCA_DE_LISTA.match(linha)
    if m:
        fora.update(range(m.start(), m.end()))
    for m in CODIGO_OU_FORMULA.finditer(linha):
        fora.update(range(m.start(), m.end()))
    if cabecalho:
        fora.update(m.start() for m in SEPARADOR_DE_CABECALHO.finditer(linha))
    return fora


def realinhar(original, nova):
    """Linha de tabela: cada célula volta à largura que tinha, para as barras continuarem alinhadas."""
    if not (LINHA_DE_TABELA.match(original) and LINHA_DE_TABELA.match(nova)):
        return nova
    velhas, celulas = original.split("|"), nova.split("|")
    if len(velhas) != len(celulas):
        return nova
    meio = [f" {c.strip().ljust(len(v) - 2)} " if len(c.strip()) + 2 <= len(v) else f" {c.strip()} "
            for v, c in zip(velhas[1:-1], celulas[1:-1])]
    return "|".join([celulas[0]] + meio + [celulas[-1]])


def limpar_linhas(linhas, rel):
    """Invisíveis, U+0008 e meia-risca: o que não precisa do PDF. A linha que só tinha U+0008 sai,
    com uma das linhas em branco em volta dela."""
    saida, pular_branca = [], False
    for linha, de_texto in zip(linhas, linhas_de_texto(linhas)):
        if pular_branca and not linha.strip():
            pular_branca = False
            continue
        pular_branca = False
        original = linha
        for c, nome in INVISIVEIS.items():
            if c in linha:
                rel.contagem[nome] += linha.count(c)
                linha = linha.replace(c, "")
        if RECUO in linha:
            rel.contagem["recuo"] += linha.count(RECUO)
            linha = re.sub(r"(?<=\S)[ \t]*\x08+[ \t]*(?=\S)", " ", linha)
            linha = re.sub(r"[ \t]*\x08+[ \t]*", "", linha)
        if de_texto and any(c in linha for c in MEIAS_RISCAS):
            fora = fora_de_traco(linha)
            # Traço no começo da linha seguido de espaço ou do fim dela viraria item de lista ou
            # régua do Markdown ("- ", "---"): fica como está. "-5" não é estrutura
            m = re.match(rf"[ \t]*[-{MEIAS_RISCAS}]+(?=[ \t]|$)", linha)
            inicio = m.end() if m else 0
            novas = []
            for j, c in enumerate(linha):
                if c in MEIAS_RISCAS and j >= inicio and j not in fora:
                    c = saida_do_traco("meia", entre_palavras(linha, j))
                    rel.contagem["meia_risca"] += c == "-"
                novas.append(c)
            linha = "".join(novas)
        if linha != original:
            linha = realinhar(original, linha)
            if not linha.strip() or re.fullmatch(r"#{1,6}\s*", linha):  # só tinha o U+0008
                rel.contagem["linhas_vazias"] += 1
                pular_branca = not saida or not saida[-1].strip()
                continue
        saida.append(linha)
    return saida


# ---------- texto do PDF ----------
def texto_da_pagina(pdf, pag):
    """Texto da página pelo pypdfium2, com as quebras de linha ("" se não leu)."""
    try:
        page = pdf[pag - 1]
        try:
            textpage = page.get_textpage()
            try:
                return textpage.get_text_range()
            finally:
                textpage.close()
        finally:
            page.close()
    except Exception as e:
        log.warning(f"Texto da página {pag} não lido pelo pypdfium2 ({type(e).__name__}: {e}); "
                    f"os traços dela ficam como o Docling deixou")
        return ""


def analisar_pagina_pdf(texto):
    """Os traços da página do PDF. O fluxo tem só as letras e números, em minúsculas e em
    sequência; cada traço fica com a posição dele no fluxo, e o tipo dele é achado pelas letras e
    números em volta. Os que fecham uma linha entre duas palavras, que o Docling cola, ficam também
    em quebras: (posição, palavra de antes, palavra de depois, tipo)."""
    fluxo, tracos, quebras = [], [], []
    for i, c in enumerate(texto):
        tipo = TIPO_DO_TRACO.get(c)
        if tipo:
            tracos.append((len(fluxo), tipo))
            antes = re.search(r"\w+$", texto[max(0, i - 80):i])
            if tipo == "hifenizacao":  # o pypdfium2 já tirou a quebra de linha
                depois = re.match(r"\w+", texto[i + 1:i + 81])
            else:
                depois = re.match(r"[ \t]*\r?\n[ \t]*(\w+)", texto[i + 1:i + 81])
            if antes and depois and texto[i - 1].isalnum():
                quebras.append((len(fluxo), "".join(map(expandir, antes.group())),
                                "".join(map(expandir, depois.group(depois.lastindex or 0))), tipo))
        for ch in expandir(c):
            if ch.isalnum():
                fluxo.append(minuscula(ch))
    fluxo = "".join(fluxo)
    por_chave, por_antes, por_depois = defaultdict(set), defaultdict(set), defaultdict(set)
    for pos, tipo in tracos:
        antes, depois = fluxo[max(0, pos - CONTEXTO):pos], fluxo[pos:pos + CONTEXTO]
        por_chave[(antes, depois)].add(tipo)
        por_antes[antes].add(tipo)
        por_depois[depois].add(tipo)
    return SimpleNamespace(fluxo=fluxo, quebras=quebras, por_chave=por_chave, por_antes=por_antes,
                           por_depois=por_depois)


def evidencias_do_livro(textos):
    """A prova para decidir a hifenização marcada pelo pypdfium2: as formas com hífen no meio de
    uma linha ("mind-affecting") e as palavras inteiras do livro, em minúsculas, e a tendência
    (das hifenizações com prova, quantas são de palavra composta)."""
    textos = ["".join(map(expandir, texto)) for texto in textos]
    compostos, palavras = Counter(), Counter()
    for texto in textos:
        compostos.update(f"{a}-{b}".lower() for a, b in re.findall(r"(\w+)-(?=(\w+))", texto))
        palavras.update(p.lower() for p in re.findall(r"\w+", texto))
    evidencia = SimpleNamespace(compostos=compostos, palavras=palavras, compostas=0, partidas=0)
    for texto in textos:
        for a, b in re.findall(rf"(\w+){HIFENIZACAO}(?=(\w+))", texto):
            com, junta = compostos[f"{a}-{b}".lower()], palavras[f"{a}{b}".lower()]
            if com != junta:
                evidencia.compostas += com > junta
                evidencia.partidas += junta > com
    casos = evidencia.compostas + evidencia.partidas
    evidencia.tendencia = casos >= COMPOSTAS_MIN_CASOS and evidencia.compostas >= COMPOSTAS_MIN_FRACAO * casos
    return evidencia


def decidir_hifenizacao(a, b, evidencia):
    """(sinal, com prova): o sinal é "-" se o hífen volta e "" se a palavra fica junta. Sem prova,
    vale a tendência do livro."""
    com, junta = evidencia.compostos[f"{a}-{b}".lower()], evidencia.palavras[f"{a}{b}".lower()]
    if com != junta:
        return ("-" if com > junta else ""), True
    if b[:1].isupper():
        return "-", True
    return ("-" if evidencia.tendencia else ""), False


# ---------- traços no .md ----------
def linhas_por_pagina(paginas, de_texto):
    da_pagina = defaultdict(list)
    for i, pag in enumerate(paginas):
        if de_texto[i]:
            da_pagina[pag].append(i)
    return da_pagina


def fluxo_das_linhas(linhas, indices, cabecalhos=frozenset()):
    """O fluxo das linhas, como o do PDF, com a (linha, coluna) de cada letra ou número, e os "-"
    que podem ser traço do livro, com a posição deles no fluxo. Entidade HTML fica de fora."""
    fluxo, onde, candidatos = [], [], []
    for i in indices:
        linha = linhas[i]
        fora = fora_de_traco(linha, i in cabecalhos)
        entidades = {j for m in ENTIDADE.finditer(linha) for j in range(m.start(), m.end())}
        for j, c in enumerate(linha):
            if j in entidades:
                continue
            if c == "-" and j not in fora:
                candidatos.append((len(fluxo), i, j))
            for ch in expandir(c):
                if ch.isalnum():
                    fluxo.append(minuscula(ch))
                    onde.append((i, j))
    return "".join(fluxo), onde, candidatos


def onde_colou(linhas, fluxos, paginas, pdf_fluxo, pos, sinal, usadas):
    """Onde o Docling colou as duas palavras da quebra que está em pos no fluxo da página do PDF:
    a (linha, coluna) do .md em que o sinal entra, com as mesmas letras e números em volta e nada
    entre eles. () se o sinal já está lá (a etapa rodou de novo); None se não achou ou não dá
    para decidir.
    O contexto pode se repetir no trecho: uma composta comum ("spell-like"), às vezes já com o
    sinal, ou um número ("of 1–|4" e um "of 14" legítimo). Então ele cresce, até CONTEXTO_MAX de
    cada lado, enquanto sobra mais de uma ocorrência. Se ainda sobram várias, a forma colada só
    vale se nenhuma das outras for a mesma passagem sem nada colado: essa pode ser a quebra de
    verdade, que o Docling não colou."""
    n = CONTEXTO
    antes, depois = pdf_fluxo[max(0, pos - n):pos], pdf_fluxo[pos:pos + n]
    if not antes or not depois:
        return None
    ocorrencias = []  # (página, posição da quebra no fluxo do .md), da página mais perto à mais longe
    for pag in paginas:
        fluxo = fluxos[pag][0] if pag in fluxos else ""
        k = fluxo.find(antes + depois)
        while k >= 0:
            ocorrencias.append((pag, k + len(antes)))
            k = fluxo.find(antes + depois, k + 1)
    while len(ocorrencias) > 1 and n < CONTEXTO_MAX:
        n *= 2
        antes, depois = pdf_fluxo[max(0, pos - n):pos], pdf_fluxo[pos:pos + n]
        maiores = [(pag, x) for pag, x in ocorrencias
                   if fluxos[pag][0][max(0, x - len(antes)):x] == antes and fluxos[pag][0][x:x + len(depois)] == depois]
        if not maiores:  # o contexto maior não casa em nenhuma: fica com as do contexto menor
            break
        ocorrencias = maiores
    coladas, ja_tem, outras = [], False, False
    for pag, x in ocorrencias:
        onde = fluxos[pag][1]
        (i0, j0), (i1, j1) = onde[x - 1], onde[x]
        if (i1, j1) in usadas:  # já é de outra quebra igual
            continue
        meio = linhas[i1][j0 + 1:j1] if i0 == i1 and j1 > j0 else None
        if meio == "" and j1 not in fora_de_traco(linhas[i1]):
            coladas.append((i1, j1))
        elif meio == sinal:
            ja_tem = True
        else:
            outras = True
    if coladas:
        return None if outras else coladas[0]
    return () if ja_tem else None


def por_distancia(paginas, pag):
    """As páginas, da mais perto de pag para a mais longe."""
    return sorted(paginas, key=lambda p: (abs(p - pag), p))


def devolver_quebras(linhas, paginas, de_texto, pags, paginas_pdf, evidencia, rel):
    """Devolve o traço que fechava a linha no PDF à forma que o Docling colou. Parte das páginas
    do trecho no PDF e procura no .md do trecho inteiro, da página mais perto para a mais longe:
    a linha que não casou com um item do JSON herda a página da linha de cima, às vezes várias
    páginas atrás (ver onde_colou)."""
    fluxos = {pag: fluxo_das_linhas(linhas, indices)[:2]
              for pag, indices in linhas_por_pagina(paginas, de_texto).items()}
    usadas, insercoes = set(), defaultdict(set)  # linha -> (coluna, sinal)
    for pag in pags:
        pdf_pag = paginas_pdf.get(pag)
        for pos, a, b, tipo in (pdf_pag.quebras if pdf_pag else []):
            sinal, provado = saida_do_traco(tipo, False), True
            if tipo == "hifenizacao":
                sinal, provado = decidir_hifenizacao(a, b, evidencia)
            if not sinal:  # fica junta, como o Docling deixou
                rel.contagem["hifenizacao_junta"] += provado
                if not provado:
                    rel.sem_prova.append((a + b, pag))
                continue
            achado = onde_colou(linhas, fluxos, por_distancia(fluxos, pag), pdf_pag.fluxo, pos, sinal, usadas)
            if achado is None:
                rel.contagem["quebra_nao_achada"] += 1
            elif achado:
                usadas.add(achado)
                insercoes[achado[0]].add((achado[1], sinal))
                rel.contagem["quebra_travessao" if sinal == TRAVESSAO else "quebra_hifen"] += 1
                if not provado:
                    rel.sem_prova.append((f"{a}{sinal}{b}", pag))
    novas = list(linhas)
    for i, lista in insercoes.items():
        linha = novas[i]
        for j, sinal in sorted(lista, reverse=True):
            linha = linha[:j] + sinal + linha[j:]
        novas[i] = linha
    return novas


def tipos_do_traco(paginas_pdf, pag, pags, antes, depois):
    """Tipos dos traços do PDF com as mesmas letras e números em volta: dos dois lados, em
    qualquer página do trecho, da mais perto da linha para a mais longe (a linha que não casou
    com item do JSON herda a página da de cima); se não houver, de um lado só, com o contexto
    inteiro e só na página da linha."""
    for p in por_distancia(pags, pag):
        if p in paginas_pdf and (antes, depois) in paginas_pdf[p].por_chave:
            return paginas_pdf[p].por_chave[(antes, depois)]
    pdf_pag = paginas_pdf.get(pag)
    if pdf_pag is None:
        return None
    if len(antes) == CONTEXTO and antes in pdf_pag.por_antes:
        return pdf_pag.por_antes[antes]
    if len(depois) == CONTEXTO and depois in pdf_pag.por_depois:
        return pdf_pag.por_depois[depois]
    return None


def devolver_tracos(linhas, paginas, de_texto, pags, paginas_pdf, rel):
    """Cada "-" do .md vira o sinal do traço do PDF que tem as mesmas letras e números em volta.
    Sem par, ou com pares de sinais diferentes, fica "-"."""
    cabecalhos = {i for i in range(len(linhas) - 1)
                  if linhas[i].startswith("|") and SEPARADOR_DE_TABELA.match(linhas[i + 1].strip())}
    novas = list(linhas)
    for pag, indices in linhas_por_pagina(paginas, de_texto).items():
        fluxo, _, candidatos = fluxo_das_linhas(linhas, indices, cabecalhos)
        for pos, i, j in candidatos:
            antes, depois = fluxo[max(0, pos - CONTEXTO):pos], fluxo[pos:pos + CONTEXTO]
            tipos = tipos_do_traco(paginas_pdf, pag, pags, antes, depois)
            if not tipos:
                rel.contagem["sem_par"] += 1
                continue
            sinais = {saida_do_traco(t, entre_palavras(linhas[i], j)) for t in tipos}
            if len(sinais) > 1:
                rel.contagem["ambiguo"] += 1
                continue
            sinal = sinais.pop()
            if sinal != "-":
                novas[i] = novas[i][:j] + sinal + novas[i][j + 1:]
                rel.contagem["travessao" if sinal == TRAVESSAO else "meia_pontuacao"] += 1
    return novas


def normalizar_trecho(texto, tipo, itens, pags, paginas_pdf, evidencia, rel, extras=()):
    """O .md de um trecho, sem os invisíveis e com os traços do PDF (só no trecho nativo).
    extras: páginas de outro trecho com linhas neste; entram só na busca do traço no meio da
    linha, porque o de fim de linha casaria com a prosa do outro trecho."""
    linhas = limpar_linhas(texto.split("\n"), rel)
    paginas, _ = alinhar_linhas(linhas, itens, pags[0])
    if tipo == NATIVA and paginas_pdf:
        de_texto = linhas_de_texto(linhas)
        linhas = devolver_quebras(linhas, paginas, de_texto, pags, paginas_pdf, evidencia, rel)
        linhas = devolver_tracos(linhas, paginas, de_texto,
                                 list(pags) + [p for p in extras if p in paginas_pdf and p not in pags],
                                 paginas_pdf, rel)
    for linha, pag in zip(linhas, paginas):
        for c in linha:
            if (unicodedata.category(c) in SUSPEITOS and c != "\t") or c == "\N{REPLACEMENT CHARACTER}":
                rel.desconhecidos[c].append(pag)
    return "\n".join(linhas)


def imprimir_relatorio(rel, evidencia):
    c = rel.contagem
    tirados = [f"{c['soft_hyphen']} soft hyphen(s)", f"{c['recuo']} U+0008 (tab de recuo à direita)"]
    if c["largura_zero"]:
        tirados.append(f"{c['largura_zero']} de largura zero")
    print(f"🔤 Caracteres: tirados {', '.join(tirados[:-1])} e {tirados[-1]}; "
          f"{c['meia_risca']} meia(s)-risca(s) do .md virou(aram) '-'")
    quebras = c["quebra_travessao"] + c["quebra_hifen"]
    print(f"   Traços pelo texto do PDF: {c['travessao']} travessão(ões) no lugar do '-', "
          f"{c['meia_pontuacao']} meia(s)-risca(s) entre palavras e {quebras} traço(s) que fechavam a linha "
          f"devolvidos ({c['quebra_travessao']} travessão(ões)); {c['hifenizacao_junta']} hifenização(ões) "
          f"ficaram juntas pela prova do livro")
    if c["ambiguo"] or c["quebra_nao_achada"]:
        print(f"   {c['ambiguo']} '-' com pares de sinais diferentes no PDF e {c['quebra_nao_achada']} "
              f"traço(s) de fim de linha não achados no .md ficaram como o Docling deixou")
    if rel.sem_prova:
        casos = evidencia.compostas + evidencia.partidas
        destino = (f"ganharam hífen, porque {evidencia.compostas} de {casos} das que têm prova no livro são "
                   f"de palavra composta" if evidencia.tendencia else "ficaram juntas, como o Docling deixou")
        exemplos = ", ".join(f"{palavra} (pág. {pag})" for palavra, pag in rel.sem_prova[:10])
        print(f"   ⚠️  {len(rel.sem_prova)} hifenização(ões) sem prova {destino}: "
              f"{exemplos}{'...' if len(rel.sem_prova) > 10 else ''}")
    if rel.desconhecidos:
        lista = "; ".join(f"U+{ord(ch):04X} ×{len(pags)} (págs. {resumir_intervalos(sorted(set(pags)))})"
                          for ch, pags in sorted(rel.desconhecidos.items()))
        print(f"   ⚠️  Caracteres desconhecidos, mantidos no texto: {lista}")


def normalizar_caracteres(ctx, unidades, partes):
    """Etapa da montagem: tira os caracteres invisíveis e devolve os traços do PDF em cada trecho.
    Trecho não convertido (a parte é só o aviso de erro) fica como está."""
    nativas = [p for tipo, pags in unidades if tipo == NATIVA for p in pags]
    pdf = pdfium.PdfDocument(str(ctx.caminho_pdf))
    try:
        textos = {p: texto_da_pagina(pdf, p) for p in nativas}
    finally:
        pdf.close()
    paginas_pdf = {p: analisar_pagina_pdf(t) for p, t in textos.items()}
    evidencia = evidencias_do_livro(textos.values())
    rel = novo_relatorio()
    novas = []
    for (tipo, pags), texto in zip(unidades, partes):
        if not arquivos_unidade(ctx, tipo, pags).md.exists():
            novas.append(texto)
            continue
        # páginas de outro trecho cujas linhas vieram para este (tabela partida, juntada pela
        # etapa das tabelas): o traço delas também é procurado lá
        extras = (getattr(ctx, "paginas_extras", None) or {}).get((tipo, tuple(pags)), ())
        novas.append(normalizar_trecho(texto, tipo, itens_da_unidade(ctx, tipo, pags), pags,
                                       paginas_pdf, evidencia, rel, extras))
    imprimir_relatorio(rel, evidencia)
    return novas
