"""Teste da etapa das tabelas (conversor/montagem/tabelas.py), sem GPU.

1. Sintético (sempre roda): a exportação com célula mesclada e cabeçalho de duas linhas, a
   exportação "como o docling-core" de uma tabela simples, a regra do cabeçalho, a tabela
   partida (mesmo tipo de célula ou não), a família da fonte e o hífen de fim de linha.
2. Livros (opcional): remonta cada PDF já convertido (texto das figuras, tabelas e caracteres)
   e confere:
   - controle: a exportação "como o Docling" desta etapa é igual à do docling-core em todas as
     tabelas, e toda tabela sem ajuste sai byte a byte como estava;
   - nenhuma letra ou número some nem se repete em nenhuma tabela mexida (a mescla e o
     cabeçalho do docling-core repetiam o texto em cada coluna: conta uma vez);
   - rodar a etapa de novo não muda nada, e a etapa dos caracteres continua sem mudar letra;
   - os exemplos do TASK-434 no Core Rulebook e no Bestiary 1.
   Só lê o PDF e a pasta _docling.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/teste_tabelas.py <pasta do script> [<pdf> <pasta _docling>]...
"""
import contextlib
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
import pypdfium2 as pdfium  # noqa: E402
from conversor.config import NATIVA  # noqa: E402
from conversor.montagem import tabelas as T  # noqa: E402
from conversor.montagem.caracteres import normalizar_caracteres  # noqa: E402
from conversor.montagem.documento import chave_texto, itens_da_unidade  # noqa: E402
from conversor.montagem.figuras import recuperar_texto_das_figuras  # noqa: E402
from conversor.paginas import classificar_pagina, montar_unidades  # noqa: E402
from conversor.progresso import arquivos_unidade  # noqa: E402

falhas = []


def conferir(condicao, descricao):
    print(("✅ " if condicao else "❌ ") + descricao)
    if not condicao:
        falhas.append(descricao)


def celula(i, j, texto, rs=1, cs=1, cabecalho=False):
    return {"start_row_offset_idx": i, "end_row_offset_idx": i + rs, "start_col_offset_idx": j,
            "end_col_offset_idx": j + cs, "text": texto, "column_header": cabecalho}


# ---------- 1. sintético ----------
print("# Sintético")
simples = {"num_rows": 3, "num_cols": 2, "table_cells": [
    celula(0, 0, "Name", cabecalho=True), celula(0, 1, "Page", cabecalho=True),
    celula(1, 0, "Aboleth"), celula(1, 1, "8"), celula(2, 0, "Ape | gorilla"), celula(2, 1, "17")]}
conferir(T.exportar_como_docling(simples).split("\n") == [
    "| Name               |   Page |", "|--------------------|--------|", "| Aboleth            |      8 |",
    "| Ape &#124; gorilla |     17 |"], "tabela simples: como o docling-core (números à direita, | escapado)")

dados = {"num_rows": 4, "num_cols": 4, "table_cells": [
    celula(0, 0, "Level", rs=2, cabecalho=True), celula(0, 1, "Special", rs=2, cabecalho=True),
    celula(0, 2, "Spells per Day", cs=2, cabecalho=True),
    celula(1, 2, "1st", cabecalho=True), celula(1, 3, "2nd", cabecalho=True),
    celula(2, 0, "1st"), celula(2, 1, "Can't cast", cs=3), celula(3, 0, "2nd"), celula(3, 1, "Bonus feat"),
    celula(3, 2, "1"), celula(3, 3, "-")]}
docling = T.exportar_como_docling(dados).split("\n")
conferir(docling[0].split("|")[3].strip() == "Spells per Day - 1st" and docling[2].count("Can't cast") == 3,
         "como o docling-core: cabeçalho achatado com \" - \" e a mescla repetida em cada coluna")
celulas = T.celulas_do_docling(dados)
tab = SimpleNamespace(nr=4, nc=4, celulas=celulas, nh=T.linhas_de_cabecalho(celulas, 4))
nova = [re.sub(r"\s+", " ", x) for x in T.exportar(tab).split("\n")]
conferir(tab.nh == 2, "o cabeçalho de duas linhas é contado como o docling-core conta")
conferir(nova[0] == "| Level | Special | Spells per Day | |" and nova[2] == "| | | 1st | 2nd |",
         "cabeçalho de duas linhas: o grupo no cabeçalho, os subtítulos na 1ª linha do corpo")
conferir(nova[3] == "| 1st | Can't cast | | |", "célula mesclada: o texto uma vez só, na 1ª coluna dela")
portas = {"num_rows": 3, "num_cols": 3, "table_cells": [
    celula(0, 1, "Break DC", cs=2, cabecalho=True), celula(1, 0, "Door Type", cabecalho=True),
    celula(1, 1, "Stuck", cabecalho=True), celula(1, 2, "Locked", cabecalho=True),
    celula(2, 0, "Iron"), celula(2, 1, "28"), celula(2, 2, "28")]}
celulas = T.celulas_do_docling(portas)
tab = SimpleNamespace(nr=3, nc=3, celulas=celulas, nh=T.linhas_de_cabecalho(celulas, 3))
nova = [re.sub(r"\s+", " ", x) for x in T.exportar(tab).split("\n")]
conferir(nova[0] == "| | Break DC | |" and nova[2] == "| Door Type | Stuck | Locked |",
         "cabeçalho de duas linhas: cada rótulo fica na linha em que o Docling o pôs (Door Type)")

t0 = SimpleNamespace(nc=2, nh=1, celulas=T.celulas_do_docling(simples))
continuacao = SimpleNamespace(nc=2, celulas=T.celulas_do_docling({"table_cells": [
    celula(0, 0, "Behir"), celula(0, 1, "35")]}))
outra = SimpleNamespace(nc=2, celulas=T.celulas_do_docling({"table_cells": [
    celula(0, 0, "Size"), celula(0, 1, "Modifier")]}))
com_cabecalho = SimpleNamespace(nc=2, celulas=T.celulas_do_docling({"table_cells": [
    celula(0, 0, "Name", cabecalho=True), celula(0, 1, "Page", cabecalho=True)]}))
conferir(T.continua(t0, continuacao), "tabela partida: a 2ª, sem cabeçalho e com o tipo do corpo da 1ª, continua")
conferir(not T.continua(t0, outra), "tabela partida: texto onde a 1ª tem número não continua")
conferir(not T.continua(t0, com_cabecalho), "tabela partida: a 2ª com cabeçalho próprio não continua")
conferir(T.familia_e_negrito("ABCDEF+NexusSansOT-Bold") == ("nexussansot", True)
         and T.familia_e_negrito("Lucida") == ("lucida", False), "família e negrito pelo nome da fonte")
palavras = [SimpleNamespace(texto=t, linha=k, l=x) for t, k, x in (("dun￾", 0, 10), ("geon", 1, 10), ("door", 1, 40))]
conferir(T.em_ordem(palavras) == "dungeon door", "hífen de fim de linha some e cola as metades, como o Docling")


# ---------- 2. livros ----------
def remontar(caminho_pdf, pasta_cache):
    pdf = pdfium.PdfDocument(str(caminho_pdf))
    paginas = list(range(1, len(pdf) + 1))
    tipos = {p: classificar_pagina(pdf, p - 1) for p in paginas}
    pdf.close()
    unidades = montar_unidades(paginas, tipos)
    ctx = SimpleNamespace(caminho_pdf=caminho_pdf.resolve(), pasta_unidades=(pasta_cache / "unidades").resolve())
    partes = [arquivos_unidade(ctx, t, p).md.read_text(encoding="utf-8").strip() for t, p in unidades]
    with contextlib.redirect_stdout(io.StringIO()):
        partes = recuperar_texto_das_figuras(ctx, unidades, partes)
    return ctx, unidades, partes


def controle_do_docling(ctx, unidades):
    """A exportação "como o Docling" desta etapa é igual à do docling-core, tabela a tabela."""
    from docling_core.types.doc import DoclingDocument
    iguais = diferentes = 0
    for tipo, pags in unidades:
        arq = arquivos_unidade(ctx, tipo, pags).json
        if not arq.exists():
            continue
        doc = DoclingDocument.model_validate(json.loads(arq.read_text(encoding="utf-8")))
        bruto = json.loads(arq.read_text(encoding="utf-8"))
        for tabela, crua in zip(doc.tables, bruto["tables"]):
            if any("ref" in c for c in crua["data"]["table_cells"]):
                continue  # célula rica: a etapa não refaz essa tabela
            # a legenda, que o docling-core põe antes da tabela, não é da etapa
            linhas = [x for x in tabela.export_to_markdown(doc).split("\n") if x.startswith("|")]
            if "\n".join(linhas) == T.exportar_como_docling(crua["data"]):
                iguais += 1
            else:
                diferentes += 1
    return iguais, diferentes


def letras_por_tabela(ctx, unidades, partes):
    """Para cada tabela mexida: as letras e números das células do Docling (cada célula uma vez)
    e os do bloco novo. Refaz os passos da etapa, sem gravar nada."""
    rel = T.novo_relatorio()
    linhas_de, itens_de, todas = {}, {}, []
    pdf = pdfium.PdfDocument(str(ctx.caminho_pdf))
    try:
        for n, ((tipo, pags), texto) in enumerate(zip(unidades, partes)):
            itens = itens_da_unidade(ctx, tipo, pags)
            if not any(i.tipo == "tables" for i in itens):
                continue
            linhas_de[n], itens_de[n] = texto.split("\n"), itens
            todas += [(n, *t) for t in T.tabelas_do_trecho(linhas_de[n], tipo, itens, pdf, {}, rel)]
    finally:
        pdf.close()
    resultado = []
    for grupo in T.grupos_de_tabelas(todas, linhas_de):
        n0, _, ini0, fim0, t0 = todas[grupo[0]]
        antes = Counter()
        for idx in grupo:
            n, k = todas[idx][0], todas[idx][1]
            antes.update(chave_texto(" ".join(c.get("text") or ""
                                              for c in itens_de[n][k].tabela["data"]["table_cells"])))
        for idx in grupo[1:]:
            T.juntar(t0, todas[idx][4])
        bloco, _ = T.bloco_da_tabela(t0, linhas_de[n0][ini0:fim0], T.novo_relatorio(), len(grupo) > 1)
        depois = Counter(chave_texto(" ".join(x for x in bloco if not x.startswith("<!--"))))
        simples = (t0.acao is None and len(grupo) == 1 and not t0.titulo and not t0.alertas and t0.nh <= 1
                   and all(c.rs == 1 and c.cs == 1 for c in t0.celulas))
        resultado.append((t0.pagina, t0.acao, len(grupo), antes, depois, bloco == linhas_de[n0][ini0:fim0],
                          simples))
    return resultado


def exemplos_core(texto):
    def depois_de(titulo, n=8):
        i = texto.find(titulo)
        return texto[i:i + 4000].split("\n")[:n] if i >= 0 else []
    t13 = depois_de("Table 1-3: Ability Modifiers and Bonus Spells", 9)
    t33 = "\n".join(depois_de("Table 3-3: Bard", 8))
    return [
        (any(re.match(r"\| Ability +\|.*\| Bonus Spells per Day \(by Spell Level\) +\|", x) for x in t13),
         "Core pág. 18: o grupo \"Bonus Spells per Day\" no cabeçalho, e \"Ability\" na coluna dele"),
        (any(re.match(r"\| Score +\| Modifier +\| 0 +\| 1st", x) for x in t13),
         "Core pág. 18: \"Score | Modifier | 0 | 1st...\" na 1ª linha do corpo"),
        (any(x.count("Can't cast spells tied to this ability") == 1 for x in t13),
         "Core pág. 18: \"Can't cast spells tied to this ability\" uma vez só, inteiro, na linha"),
        ("Will Save" in t33 and "Spells per Day" in t33 and "inspire courage +1 |" in t33 and "Day -" not in t33,
         "Core pág. 37: \"Will Save\", \"Spells per Day\" e o \"+1\" de \"inspire courage\" na coluna dele"),
        ("## Wand Costs\n\n| Spell Level" in texto, "Core pág. 497: o título \"Wand Costs\" sai do cabeçalho"),
        ("| Chapter 1: Getting Started   |   8 |" in texto, "Core pág. 4: o sumário continua tabela, como estava"),
        ("(pág. 63): 20 célula(s) com dois valores lado a lado" in texto,
         "Core pág. 63: alerta das colunas que o Docling juntou (1st e 2nd)"),
        (re.search(r"\(pág\. 115\): \d+ linha\(s\) do PDF partida", texto) is not None,
         "Core pág. 115: alerta da linha partida"),
        (re.search(r"\| +48 \| Robe of stars +\| 58,000 gp", texto) is not None
         and re.search(r"\| +49 \| Carpet of flying, 10 ft\. by 10 ft\. +\| 60,000 gp", texto) is not None,
         "Core pág. 500: a linha com duas entradas (Robe of stars e Carpet of flying) vira duas"),
        ("## Ring of Evasion" in texto, "Core pág. 481: bloco de item vira texto, com o nome inteiro"),
    ]


def exemplos_bestiary(texto):
    i = texto.find("| Variant Monster")
    variantes = texto[i:i + 6000].split("\n\n")[0] if i >= 0 else ""
    return [
        ("## Ocean\n\nCR 8\n\n| d%" in texto and "Ocean d%" not in texto,
         "Bestiary pág. 327: o título \"Ocean\" e o \"CR 8\" saem do cabeçalho"),
        ("## Ruined City\n\nCR 6\n\n| d%" in texto, "Bestiary pág. 327: o título que tinha linha própria também"),
        ("adamantine cobra" in variantes and "polar bear" in variantes and "| chimpanzee" in variantes
         and "| orangutan " in variantes and "| plague zombie " in variantes,
         "Bestiary págs. 322-323: os três pedaços do índice de variantes numa tabela só, sem a deriva"),
        ("| Ice golem                | 161 " in texto and "Wererat (lycanthrope)" in texto
         and "Horned devil Horse" not in texto, "Bestiary pág. 5: índice refeito linha a linha"),
        ("## Lizard\n\nCR 1/6\n\nXP 65" in texto and "\n## Defense\n\nAC 14, touch 14" in texto
         and "Str 3, Dex 15, Con 8, Int 1, Wis 12, Cha 2" in texto,
         "Bestiary pág. 132: o bloco do Lizard vira texto, na ordem do livro"),
    ]


EXEMPLOS = {"Core Rulebook": exemplos_core, "Bestiary 1": exemplos_bestiary}

argumentos = sys.argv[2:]
if len(argumentos) % 2:
    print("Uso: teste_tabelas.py <pasta do script> [<pdf> <pasta _docling>]...")
    sys.exit(2)
for caminho_pdf, pasta_cache in zip(argumentos[::2], argumentos[1::2]):
    caminho_pdf, pasta_cache = Path(caminho_pdf), Path(pasta_cache)
    print(f"\n# {caminho_pdf.name}")
    ctx, unidades, partes = remontar(caminho_pdf, pasta_cache)
    iguais, diferentes = controle_do_docling(ctx, unidades)
    conferir(diferentes == 0, f"controle: {iguais} tabela(s) exportadas como o docling-core exporta "
                              f"({diferentes} diferente(s))")
    por_tabela = letras_por_tabela(ctx, unidades, partes)
    # sem ajuste, sem mescla, sem cabeçalho de várias linhas e sem alerta: byte a byte igual
    simples = [r for r in por_tabela if r[6]]
    conferir(simples and all(r[5] for r in simples),
             f"controle: as {len(simples)} tabela(s) sem nada a ajustar saem byte a byte como estavam "
             f"({sum(not r[5] for r in simples)} diferente(s))")
    # a mescla e o cabeçalho do Docling repetiam texto: a contagem dele é por célula, uma vez
    perdas = [(p, acao, dict((a - d).most_common(3))) for p, acao, _, a, d, _, _ in por_tabela if a - d]
    sobras = [(p, acao, sum((d - a).values())) for p, acao, _, a, d, _, _ in por_tabela if d - a]
    conferir(not perdas, f"nenhuma letra ou número some de nenhuma tabela ({len(perdas)} com perda)")
    for x in perdas[:5]:
        print("   perda:", x)
    # a sobra é texto do PDF dentro da caixa de uma célula que o Docling perdeu ("Reach 0 ft."
    # saía "Reach"): só é contada
    conferir(all(acao is not None for _, acao, _ in sobras),
             f"só tabela refeita recupera texto: {len(sobras)} tabela(s), "
             f"{sum(n for _, _, n in sobras)} letra(s) e número(s) que o Docling tinha perdido")
    for x in sobras[:5]:
        print("   recuperado:", x)
    with contextlib.redirect_stdout(io.StringIO()):
        novas = T.ajustar_tabelas(ctx, unidades, partes)
        de_novo = T.ajustar_tabelas(ctx, unidades, novas)
        limpas = normalizar_caracteres(ctx, unidades, novas)
    conferir(de_novo == novas, "rodar a etapa de novo não muda nada")
    conferir(all(chave_texto(a) == chave_texto(b) for a, b in zip(novas, limpas)),
             "depois dela, a etapa dos caracteres continua sem mudar letra nem número")
    texto = "\n".join(limpas)
    for condicao, descricao in EXEMPLOS.get(caminho_pdf.stem, lambda t: [])(texto):
        conferir(condicao, descricao)

print(f"\n{'❌ ' + str(len(falhas)) + ' falha(s)' if falhas else '✅ Tudo certo'}")
sys.exit(1 if falhas else 0)
