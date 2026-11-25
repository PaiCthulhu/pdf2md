"""O que mais de uma etapa da montagem usa: ler o JSON salvo de cada trecho (o DoclingDocument,
lido como dicionário), os blocos de texto de dentro das figuras e onde eles entram, o
alinhamento dos itens com as linhas do .md, as chaves de texto e o casamento de nomes."""

import html
import json
import re
from collections import defaultdict
from types import SimpleNamespace

from ..progresso import arquivos_unidade


ROTULOS_DE_PROSA = {"text", "paragraph", "list_item"}
ROTULOS_DE_TITULO = {"section_header", "title"}
ROTULOS_DE_TEXTO_COMUM = {"text", "paragraph"}   # filhos da célula rica que o docling-core exporta como parágrafo
GRUPOS_DE_OUTRO_JEITO = {"list", "ordered_list", "inline"}   # grupos que o docling-core não exporta como parágrafos
PROSA_MIN_CARACTERES = 40         # um bloco é prosa se tem uma linha com tantos caracteres...
PROSA_MIN_PALAVRAS = 6            # ...e tantas palavras (o maior rótulo do Core Rulebook tem 29)
FOLGA_VERTICAL = 3                # pt de sobreposição tolerados com o item acima ou abaixo do bloco


def caixa_normal(prov, doc):
    """(esquerda, topo, direita, base) do prov, com a origem embaixo, como no PDF: topo > base."""
    bbox = (prov or {}).get("bbox")
    if not bbox:
        return None
    topo, base = bbox["t"], bbox["b"]
    if bbox.get("coord_origin") == "TOPLEFT":
        pagina = doc.get("pages", {}).get(str(prov.get("page_no", 1)), {})
        altura = (pagina.get("size") or {}).get("height")
        if not altura:
            return None
        topo, base = altura - topo, altura - base
    return bbox["l"], topo, bbox["r"], base


def textos_da_figura(doc, figura):
    """Itens de texto de dentro da figura, também os de grupos dentro dela, na ordem."""
    textos = []

    def visitar(ref):
        partes = str(ref.get("$ref", "")).split("/")
        try:
            item = doc[partes[1]][int(partes[2])]
        except (IndexError, KeyError, TypeError, ValueError):
            return
        if partes[1] == "texts":
            textos.append(item)
        if partes[1] in ("texts", "groups"):
            for filho in item.get("children") or []:
                visitar(filho)

    for filho in figura.get("children") or []:
        visitar(filho)
    return textos


def linha_logo_abaixo(anterior, caixa):
    """A caixa é a linha seguinte à anterior: mesma coluna, logo abaixo dela."""
    altura = max(anterior[1] - anterior[3], caixa[1] - caixa[3], 1)
    return (min(anterior[2], caixa[2]) > max(anterior[0], caixa[0])
            and -altura / 2 <= anterior[3] - caixa[1] <= altura * 1.5)


def blocos_da_figura(doc, figura, pagina_de):
    """Prosa e títulos de dentro da figura. Cada bloco tem a página, a caixa e as linhas
    (texto, caixa, rótulo). Os filhos vêm na ordem em que o PDF desenha o texto, não na da
    página, e um rótulo da arte pode cair entre duas linhas: por isso as linhas de prosa são
    encadeadas pela geometria, cada uma na linha logo acima dela, na mesma coluna."""
    blocos, prosa = [], []
    for item in textos_da_figura(doc, figura):
        prov = (item.get("prov") or [None])[0]
        caixa = caixa_normal(prov, doc)
        texto = " ".join((item.get("text") or "").split())
        rotulo = item.get("label")
        if not caixa or not texto or rotulo not in ROTULOS_DE_PROSA | ROTULOS_DE_TITULO:
            continue
        pagina = pagina_de(prov.get("page_no", 1))
        if rotulo in ROTULOS_DE_TITULO:
            blocos.append(SimpleNamespace(titulo=True, pagina=pagina, caixa=caixa,
                                          linhas=[(texto, caixa, rotulo)]))
        else:
            prosa.append((pagina, texto, caixa, rotulo))
    abertos = []
    for pagina, texto, caixa, rotulo in sorted(prosa, key=lambda linha: (linha[0], -linha[2][1])):
        bloco = next((b for b in reversed(abertos)
                      if b.pagina == pagina and linha_logo_abaixo(b.linhas[-1][1], caixa)), None)
        if bloco is None:
            bloco = SimpleNamespace(titulo=False, pagina=pagina, caixa=caixa, linhas=[])
            abertos.append(bloco)
        bloco.linhas.append((texto, caixa, rotulo))
        l, t, r, b = bloco.caixa
        bloco.caixa = (min(l, caixa[0]), max(t, caixa[1]), max(r, caixa[2]), min(b, caixa[3]))
    return blocos + [b for b in abertos if any(
        len(t) >= PROSA_MIN_CARACTERES and len(t.split()) >= PROSA_MIN_PALAVRAS for t, _, _ in b.linhas)]


def posicao_do_bloco(bloco, itens):
    """(índice entre os itens, corte, ordem) em que o bloco entra: logo depois do item mais perto
    acima dele na mesma coluna; se ele abre a coluna, logo antes do mais perto abaixo; senão,
    depois do último item da página dele ou de uma anterior. Figura não serve de vizinho: ela
    engloba o bloco.
    - O Docling às vezes emenda num item só o fim de uma coluna e o começo da outra (com uma
      caixa para cada pedaço). Se o vizinho é um pedaço do meio, o bloco entra depois do item com
      o corte: a posição, no texto do item, em que começa o pedaço seguinte.
    - O item acima pode ocupar mais de uma coluna (título de capítulo, tabela larga). Os itens que
      vêm depois dele, na página, e ficam todos à esquerda do bloco são de uma coluna anterior: o
      bloco entra depois deles.
    - ordem desempata os blocos do mesmo índice: página, corte, depois de um pedaço antes de
      antes de um pedaço, de cima para baixo."""
    l, t, r, b = bloco.caixa
    acima = abaixo = None
    for k, item in enumerate(itens):
        if item.tipo == "pictures":
            continue
        for n, (pagina, c, _) in enumerate(item.caixas):
            if pagina != bloco.pagina or c is None:
                continue
            if min(r, c[2]) <= max(l, c[0]):  # outra coluna: as colunas não se tocam
                continue
            if c[3] >= t - FOLGA_VERTICAL:
                if acima is None or c[3] - t < acima[0]:
                    acima = (c[3] - t, k, n)
            elif c[1] <= b + FOLGA_VERTICAL:
                if abaixo is None or b - c[1] < abaixo[0]:
                    abaixo = (b - c[1], k, n)

    def ordem(corte, depois_de_pedaco):
        return bloco.pagina, float("inf") if corte is None else corte, 0 if depois_de_pedaco else 1, -t

    if acima:
        _, k, n = acima
        caixas = itens[k].caixas
        if n + 1 < len(caixas):
            return k + 1, caixas[n + 1][2], ordem(caixas[n + 1][2], True)
        limite = abaixo[1] if abaixo and abaixo[1] > k else len(itens)
        anteriores = [j for j in range(k + 1, limite)
                      if any(pagina == bloco.pagina for pagina, _, _ in itens[j].caixas)
                      and all(c is not None and c[2] <= l for pagina, c, _ in itens[j].caixas
                              if pagina == bloco.pagina)]
        return max(anteriores, default=k) + 1, None, ordem(None, True)
    if abaixo:
        _, k, n = abaixo
        inicio = itens[k].caixas[n][2] if n > 0 else None
        if inicio:
            return k + 1, inicio, ordem(inicio, False)
        return k, None, ordem(None, False)
    fim = 1 + max((k for k, item in enumerate(itens) if item.pagina <= bloco.pagina), default=-1)
    return fim, None, ordem(None, True)


def com_texto_das_figuras(itens, blocos):
    """Os itens com os blocos de dentro das figuras, cada um na posição em que entra no .md.
    O item de um bloco tem .recuperado: título ou não, as linhas e o corte no item de antes."""
    entram = defaultdict(list)
    for bloco in blocos:
        indice, corte, ordem = posicao_do_bloco(bloco, itens)
        entram[indice].append((ordem, corte, bloco))
    novos = []
    for k in range(len(itens) + 1):
        for _, corte, bloco in sorted(entram.get(k, []), key=lambda x: x[0]):
            texto = " ".join(linha[0] for linha in bloco.linhas)
            l, t, r, b = bloco.caixa
            novos.append(SimpleNamespace(
                tipo="texts", chave=chave_texto(texto), texto=texto, pagina=bloco.pagina,
                decoracao=False, bbox={"l": l, "t": t, "r": r, "b": b, "coord_origin": "BOTTOMLEFT"},
                caixas=[(bloco.pagina, bloco.caixa, None)],
                recuperado=SimpleNamespace(titulo=bloco.titulo, corte=corte, linhas=bloco.linhas)))
        if k < len(itens):
            novos.append(itens[k])
    return novos


CERCA_DE_CODIGO = re.compile(r"^(`{3,}|~{3,})")
MARCA_DE_LISTA = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
DISTANCIA_MAX_PAGINAS = 2         # entre a página do título e a do marcador
SEMELHANCA_MIN = 0.9              # nome com erro de digitação no marcador (difflib)
PREFIXO_MIN = 0.4                 # "Wealth" x "Wealth and Money": fração do nome mais longo
JANELA_ALINHAMENTO = 60           # linhas procuradas à frente para achar cada item do JSON


def emendar(a, b):
    """Junta dois pedaços do mesmo parágrafo como o Docling junta as linhas: o soft hyphen do
    fim some, o hífen antes de minúscula também ("dun-" + "geon"); senão, com espaço."""
    if a.endswith("\xad"):
        return a[:-1] + b
    if a.endswith("-") and a[-2:-1].isalpha() and b[:1].islower():
        return a[:-1] + b
    return f"{a} {b}"


def escapar_md(texto):
    """O mesmo escape que o Docling aplica ao texto do Markdown: "_" e as entidades & < >."""
    return html.escape(re.sub(r"(?<!\\)_", r"\\_", texto), quote=False)


def chave_texto(texto):
    """Só letras e dígitos, em minúsculas: compara os textos do PDF, do JSON e do Markdown."""
    texto = html.unescape(texto).replace("\\", "")
    return re.sub(r"[\W_]+", "", texto.lower())


def chaves_titulo(texto):
    """A chave do título e a dele sem os parênteses: "Heal (Wis)" também casa com "Heal"."""
    return {c for c in (chave_texto(texto), chave_texto(re.sub(r"\([^)]*\)?", "", texto))) if c}


def um_comeca_o_outro(a, b):
    """"Wealth" x "Wealth and Money", "Saving Throws Against" x o nome inteiro: a chave mais
    curta abre a mais longa e não é curta demais perto dela."""
    curta, longa = sorted((a, b), key=len)
    return len(curta) >= 5 and longa.startswith(curta) and len(curta) / len(longa) >= PREFIXO_MIN


def texto_da_celula_rica(doc, celula):
    """O texto da célula rica (a tabela inteira numa célula só, como a Tabela 1-2 do Bestiary)
    como o docling-core o põe na célula: os filhos do grupo dela, cada um como parágrafo, com o
    escape do Markdown (depois, a exportação troca a quebra de linha por espaço, e os filhos saem
    separados por dois espaços). É com ele que a etapa das tabelas acha o bloco da tabela no .md.
    doc é o JSON do trecho; celula, a célula com "ref". None se o grupo ou algum filho não é texto
    comum (lista, título, tabela dentro, texto com filhos, formatação ou link): o docling-core o
    exportaria de outro jeito, e a tabela fica como está."""
    partes = str((celula.get("ref") or {}).get("$ref", "")).split("/")
    try:
        grupo = doc["groups"][int(partes[2])] if partes[1] == "groups" else None
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    if not grupo or grupo.get("label") in GRUPOS_DE_OUTRO_JEITO:
        return None
    textos = []
    for filho in grupo.get("children") or []:
        partes = str(filho.get("$ref", "")).split("/")
        try:
            item = doc["texts"][int(partes[2])] if partes[1] == "texts" else None
        except (IndexError, KeyError, TypeError, ValueError):
            return None
        if (not item or item.get("label") not in ROTULOS_DE_TEXTO_COMUM or item.get("children")
                or item.get("formatting") or item.get("hyperlink") or item.get("content_layer", "body") != "body"):
            return None
        if item.get("text"):
            # a quebra de linha simples vira quebra forçada ("  \n"), como no parágrafo do docling-core
            texto = "\n\n".join(p.replace("\n", "  \n") for p in item["text"].split("\n\n"))
            textos.append(escapar_md(texto))
    # sem texto, a conferência das letras passaria com qualquer coisa: a tabela fica como está
    return "\n\n".join(textos) or None


def itens_do_trecho(arq_json, pags, com_figuras=False):
    """Itens do corpo do DoclingDocument na ordem de leitura, com a página no PDF inteiro.
    Texto de dentro de figura não vai para o Markdown e fica de fora; com_figuras inclui a
    prosa e os títulos dele, na posição em que entram no .md (seção TEXTO DE DENTRO DAS FIGURAS).
    A célula rica das tabelas ganha o texto dos filhos em "texto_rico" (texto_da_celula_rica)."""
    doc = json.loads(arq_json.read_text(encoding="utf-8"))
    for tabela in doc.get("tables") or []:
        for c in (tabela.get("data") or {}).get("table_cells") or []:
            if "ref" in c and (rico := texto_da_celula_rica(doc, c)) is not None:
                c["texto_rico"] = rico
    itens, figuras = [], []

    def pagina_de(rel):
        return pags[rel - 1] if 1 <= rel <= len(pags) else pags[0]

    def na_margem(prov, rel):
        """Figura que encosta na borda de cima ou de baixo da página: decoração."""
        altura = (doc.get("pages", {}).get(str(rel), {}).get("size") or {}).get("height")
        caixa = caixa_normal(prov, doc)
        if not altura or not caixa:
            return False
        return caixa[1] >= altura * 0.98 or caixa[3] <= altura * 0.02

    def visitar(ref):
        partes = str(ref.get("$ref", "")).split("/")
        try:
            item = doc[partes[1]][int(partes[2])]
        except (IndexError, KeyError, TypeError, ValueError):
            return
        if item.get("content_layer", "body") != "body":
            return
        prov = (item.get("prov") or [None])[0]
        if prov:
            rel = prov.get("page_no", 1)
            # caixas: (página, caixa, onde começa no texto) de cada pedaço do item
            itens.append(SimpleNamespace(
                tipo=partes[1], chave=chave_texto(item.get("text") or ""), texto=item.get("text") or "",
                bbox=prov.get("bbox"), pagina=pagina_de(rel),
                decoracao=partes[1] == "pictures" and na_margem(prov, rel),
                caixas=[(pagina_de(p.get("page_no", 1)), caixa_normal(p, doc), (p.get("charspan") or [None])[0])
                        for p in item["prov"]],
                recuperado=None,
                tabela=item if partes[1] == "tables" else None))  # células, para a etapa das tabelas
        if partes[1] == "pictures":
            figuras.append(item)
        else:
            for filho in item.get("children") or []:
                visitar(filho)

    for filho in doc.get("body", {}).get("children") or []:
        visitar(filho)
    if com_figuras:
        itens = com_texto_das_figuras(itens, [b for f in figuras for b in blocos_da_figura(doc, f, pagina_de)])
    return itens


def itens_da_unidade(ctx, tipo, pags, com_figuras=False):
    """Itens do trecho. Se o Docling caiu nele, converter_trecho dividiu o trecho ao meio, e
    cada pedaço tem o seu JSON, enquanto o .md junta todos: refaz a mesma divisão. Página
    que ficou em texto simples não tem JSON nem itens. Se a montagem já guardou em ctx.itens
    os itens do trecho como ficaram no .md (com o texto recuperado das figuras), usa esses."""
    guardados = getattr(ctx, "itens", None) or {}
    if (tipo, tuple(pags)) in guardados:
        return guardados[(tipo, tuple(pags))]
    arq = arquivos_unidade(ctx, tipo, pags).json
    if arq.exists():
        return itens_do_trecho(arq, pags, com_figuras)
    if len(pags) == 1:
        return []
    meio = len(pags) // 2
    return (itens_da_unidade(ctx, tipo, pags[:meio], com_figuras)
            + itens_da_unidade(ctx, tipo, pags[meio:], com_figuras))


def linha_do_item(item, linha, chave):
    if item.tipo == "tables":
        return linha.startswith("|")
    if item.tipo == "pictures":
        return linha.startswith(("<!-- image", "!["))
    if not item.chave or not chave:
        return False
    if min(len(item.chave), len(chave)) < 8:
        return item.chave == chave
    n = min(len(item.chave), len(chave), 40)
    return item.chave[:n] == chave[:n]


def alinhar_linhas(linhas, itens, pagina_inicial):
    """Página de cada linha do Markdown e linha de cada item do JSON (None se não achou).
    O Markdown sai dos mesmos itens, na mesma ordem: cada item é procurado nas linhas
    seguintes à do anterior. Linha sem item herda a página da linha de cima."""
    chaves = [chave_texto(MARCA_DE_LISTA.sub("", linha)) for linha in linhas]
    paginas = [None] * len(linhas)
    linha_de = [None] * len(itens)
    cursor = 0
    for k, item in enumerate(itens):
        vistas = 0
        for i in range(cursor, len(linhas)):
            if not linhas[i].strip():
                continue
            vistas += 1
            if vistas > JANELA_ALINHAMENTO:
                break
            if linha_do_item(item, linhas[i], chaves[i]):
                paginas[i], linha_de[k], cursor = item.pagina, i, i + 1
                if item.tipo == "tables":  # a tabela ocupa várias linhas
                    while cursor < len(linhas) and linhas[cursor].startswith("|"):
                        cursor += 1
                break
    atual = pagina_inicial
    for i, pagina in enumerate(paginas):
        if pagina is None:
            paginas[i] = atual
        else:
            atual = pagina
    return paginas, linha_de
