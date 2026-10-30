"""Links no sumário do livro."""

# Com LINKS_NO_SUMARIO, cada entrada da página de sumário do livro ("Chapter 1: Getting
# Started | 8") vira link para o título correspondente no .md. O título é achado pelo nome,
# com a mesma comparação dos marcadores; o número da página desempata os repetidos, depois de
# descontar a diferença entre a numeração impressa e a do PDF (estimada pelas entradas cujo
# nome só aparece uma vez). Entrada sem título correspondente fica sem link.

import difflib
import html
import re
from collections import Counter, defaultdict
from types import SimpleNamespace

from .documento import (
    MARCA_DE_LISTA, DISTANCIA_MAX_PAGINAS, SEMELHANCA_MIN, chave_texto, chaves_titulo,
    um_comeca_o_outro,
)


NOMES_DE_SUMARIO = {"contents", "tableofcontents", "sumario", "sumário", "indice", "índice",
                    "conteudo", "conteúdo", "conteudos", "conteúdos"}
SUMARIO_ATE_PAGINA = 30           # o sumário é procurado só aqui (o índice remissivo fica no fim)
# Entradas em texto corrido. Com pontinhos guia, cabem várias na mesma linha (o Docling junta
# as linhas do sumário num parágrafo só): "Começo ..... 8 Meio ..... 20". Sem eles, uma por
# linha, terminada no número: "Capítulo 1: Começo 8"
PONTINHOS_GUIA = re.compile(r"[.·…_]{2,}")
ENTRADA_COM_PONTINHOS = re.compile(r"(?P<texto>(?:(?![.·…_]{2,})[^|])+?)\s*[.·…_]{2,}\s*(?P<pag>\d{1,4})(?!\d)")
ENTRADA_EM_LINHA = re.compile(r"^(?P<texto>.*[^\W\d_].*?)[\s.·…_]+(?P<pag>\d{1,4})\s*$")
MODOS_DE_LINK = {1: "Obsidian", 2: "GitHub/VS Code"}


def celulas_da_tabela(linha):
    """'| a | b |' -> ['a', 'b']"""
    linha = linha.strip()
    linha = linha[1:] if linha.startswith("|") else linha
    linha = linha[:-1] if linha.endswith("|") else linha
    return [c.strip() for c in linha.split("|")]


def alvo_obsidian(texto):
    """Título como o Obsidian o usa em link: sem # | ^ : [ ] %% e com espaços simples."""
    texto = html.unescape(texto).replace("\\", "")
    return " ".join(re.sub(r"[#|^:\[\]]|%%", " ", texto).split())


def destinos_obsidian(titulos):
    """Destino do wikilink de cada título: o texto dele. Se um título anterior tem o mesmo
    texto (o link iria para ele), o caminho desde o topo: Capítulo#Seção#Título. None se nem
    o caminho desambigua."""
    caminhos, pilha = [], []
    for t in titulos:
        while pilha and pilha[-1].nivel >= t.nivel:
            pilha.pop()
        pilha.append(t)
        caminhos.append("#".join(alvo_obsidian(x.texto) for x in pilha))
    repetidos = Counter(c.lower() for c in caminhos)
    destinos, vistos = {}, set()
    for t, caminho in zip(titulos, caminhos):
        texto = alvo_obsidian(t.texto)
        if texto.lower() not in vistos:
            destinos[id(t)] = texto
        elif repetidos[caminho.lower()] == 1:
            destinos[id(t)] = caminho
        else:
            destinos[id(t)] = None
        vistos.add(texto.lower())
    return destinos


def slug_github(texto):
    """Âncora que o GitHub (e o VS Code) gera para o título: minúsculas, sem pontuação,
    cada espaço vira hífen."""
    texto = html.unescape(texto).replace("\\", "").strip().lower()
    return re.sub(r"[^\w\- ]", "", texto).replace(" ", "-")


def destinos_github(titulos):
    """Âncora de cada título; os repetidos ganham -1, -2..., na ordem, como no GitHub."""
    ocorrencias, destinos = {}, {}
    for t in titulos:
        original = slug = slug_github(t.texto)
        while slug in ocorrencias:
            ocorrencias[original] += 1
            slug = f"{original}-{ocorrencias[original]}"
        ocorrencias[slug] = 0
        destinos[id(t)] = slug
    return destinos


def entradas_do_sumario(linhas_partes, posicoes):
    """Entradas "texto + página impressa" nas linhas do sumário: células de tabela seguidas de
    uma célula com número, ou texto corrido (ENTRADA_COM_PONTINHOS, ENTRADA_EM_LINHA). A de
    texto corrido guarda onde o nome está na linha, para trocá-lo pelo link."""
    entradas = []
    for n, i in posicoes:
        linha = linhas_partes[n][i]
        if linha.lstrip().startswith("|"):
            celulas = celulas_da_tabela(linha)
            for j in range(len(celulas) - 1):
                nome = re.sub(r"[\s.·…_]+$", "", celulas[j])  # sem os pontinhos guia
                if re.search(r"[^\W\d_]", nome) and re.fullmatch(r"\d{1,4}", celulas[j + 1]):
                    entradas.append(SimpleNamespace(parte=n, linha=i, coluna=j, texto=nome,
                                                    impressa=int(celulas[j + 1])))
            continue
        achados = list(ENTRADA_COM_PONTINHOS.finditer(linha)) if PONTINHOS_GUIA.search(linha) else []
        if not achados:
            achados = [m for m in [ENTRADA_EM_LINHA.match(linha)] if m]
        for m in achados:
            inicio, fim = m.span("texto")
            nome = MARCA_DE_LISTA.sub("", linha[inicio:fim]).strip()
            if not re.search(r"[^\W\d_]", nome):
                continue
            inicio += linha[inicio:fim].index(nome)
            entradas.append(SimpleNamespace(parte=n, linha=i, coluna=None, texto=nome,
                                            impressa=int(m.group("pag")), trecho=(inicio, inicio + len(nome))))
    return entradas


def palavras_de(texto):
    return re.findall(r"[^\W_]+", html.unescape(texto).lower())


def palavras_em_ordem(curtas, longas):
    """Todas as palavras de curtas aparecem em longas, na mesma ordem."""
    resto = iter(longas)
    return all(p in resto for p in curtas)


def titulos_candidatos(entrada, titulos):
    """[(nota, título)]: 3 = mesmo nome (também sem parênteses), 2 = quase igual, 1 = um nome
    é o começo do outro, ou a entrada abrevia o título ("Movement and Distance" tem as palavras,
    em ordem, de pelo menos metade de "Movement, Position, and Distance")."""
    chave, chaves = chave_texto(entrada.texto), chaves_titulo(entrada.texto)
    palavras = palavras_de(entrada.texto)
    parecido = difflib.SequenceMatcher(None, "", chave)
    candidatos = []
    for t in titulos:
        if chaves & t.chaves:
            candidatos.append((3, t))
            continue
        if min(len(chave), len(t.chave)) >= 8:
            parecido.set_seq1(t.chave)
            if parecido.real_quick_ratio() >= SEMELHANCA_MIN and parecido.ratio() >= SEMELHANCA_MIN:
                candidatos.append((2, t))
                continue
        if um_comeca_o_outro(chave, t.chave) or (
                len(palavras) >= 2 and 2 * len(palavras) >= len(t.palavras)
                and palavras_em_ordem(palavras, t.palavras)):
            candidatos.append((1, t))
    return candidatos


def links_no_sumario(linhas_partes, titulos, modo):
    """Põe links nas entradas da página de sumário do livro. Altera linhas_partes."""
    titulos = sorted(titulos, key=lambda t: (t.parte, t.linha))
    for t in titulos:
        t.chave, t.chaves, t.palavras = chave_texto(t.texto), chaves_titulo(t.texto), palavras_de(t.texto)
    k_sumario = next((k for k, t in enumerate(titulos) if t.pagina <= SUMARIO_ATE_PAGINA
                      and t.chave in NOMES_DE_SUMARIO), None)
    if k_sumario is None:
        print("🔗 Página de sumário não encontrada: sem links.")
        return

    # Linhas do sumário: do título dele até o próximo título
    inicio = (titulos[k_sumario].parte, titulos[k_sumario].linha)
    fim = ((titulos[k_sumario + 1].parte, titulos[k_sumario + 1].linha)
           if k_sumario + 1 < len(titulos) else (len(linhas_partes), 0))
    posicoes = [(n, i) for n in range(inicio[0], min(fim[0] + 1, len(linhas_partes)))
                for i in range(len(linhas_partes[n])) if inicio < (n, i) < fim]
    entradas = entradas_do_sumario(linhas_partes, posicoes)
    alvos = [t for k, t in enumerate(titulos) if k != k_sumario]
    for e in entradas:
        e.candidatos = titulos_candidatos(e, alvos)

    # Numeração impressa x página do PDF, pelas entradas cujo nome só aparece uma vez
    diferencas = Counter()
    for e in entradas:
        exatos = [t for nota, t in e.candidatos if nota == 3]
        if len(exatos) == 1:
            diferencas[exatos[0].pagina - e.impressa] += 1
    deslocamento = diferencas.most_common(1)[0][0] if diferencas else None

    destinos = destinos_obsidian(titulos) if modo == 1 else destinos_github(titulos)
    por_linha = defaultdict(list)
    sem_link = []
    for e in entradas:
        alvo = None
        if e.candidatos:
            melhor = max(nota for nota, _ in e.candidatos)
            topo = [t for nota, t in e.candidatos if nota == melhor]
            if melhor == 3 and len(topo) == 1:
                alvo = topo[0]
            elif deslocamento is not None:
                esperada = e.impressa + deslocamento
                perto = [(nota, t) for nota, t in e.candidatos
                         if abs(t.pagina - esperada) <= DISTANCIA_MAX_PAGINAS]
                if perto:
                    alvo = max(perto, key=lambda c: (c[0], -abs(c[1].pagina - esperada)))[1]
            elif len(topo) == 1:
                alvo = topo[0]
        destino = destinos.get(id(alvo)) if alvo else None
        if destino is None:
            sem_link.append(e.texto)
            continue
        if modo == 1:
            barra = "\\|" if e.coluna is not None else "|"  # dentro de tabela a barra é escapada
            e.link = f"[[#{destino}{barra}{e.texto}]]"
        else:
            e.link = f"[{e.texto}](#{destino})"
        por_linha[(e.parte, e.linha)].append(e)

    for (n, i), lista in por_linha.items():
        if lista[0].coluna is not None:
            celulas = celulas_da_tabela(linhas_partes[n][i])
            for e in lista:
                celulas[e.coluna] = e.link
            linhas_partes[n][i] = "| " + " | ".join(celulas) + " |"
        else:
            linha = linhas_partes[n][i]
            for e in sorted(lista, key=lambda e: -e.trecho[0]):  # da direita para a esquerda
                linha = linha[:e.trecho[0]] + e.link + linha[e.trecho[1]:]
            linhas_partes[n][i] = linha
    com_link = len(entradas) - len(sem_link)
    print(f"🔗 Sumário: {com_link} de {len(entradas)} entradas com link ({MODOS_DE_LINK[modo]})"
          + (f"; sem link: {', '.join(sem_link[:8])}{'...' if len(sem_link) > 8 else ''}"
             if sem_link else ""))
