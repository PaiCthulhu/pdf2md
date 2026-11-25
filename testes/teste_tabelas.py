"""Teste da etapa das tabelas (conversor/montagem/tabelas.py), sem GPU.

1. Sintético (sempre roda): a exportação com célula mesclada e cabeçalho de duas linhas, a
   exportação "como o docling-core" de uma tabela simples, a regra do cabeçalho, a tabela
   partida (mesmo tipo de célula ou não), a família da fonte, o hífen de fim de linha, a régua
   dos vãos (a coluna que o Docling juntou se divide; a de vão em poucas linhas, não; a que não
   fecha as letras volta inteira), o rótulo de grupo (também o que já está na 1ª linha), a
   faixa da linha partida (a linha de continuação; duas faixas na mesma tabela; a faixa com
   célula mesclada e a deriva que não fecha as letras ficam como estão) e a célula rica (o texto
   dos filhos como o docling-core o exporta; a tabela refeita pelas letras do PDF; a que tem
   letra faltando ou sobrando, ou cuja régua um trecho largo fundiu, fica 1×1, com alerta; a de
   duas colunas fundidas sai com o alerta de lado a lado).
2. Livros (opcional): remonta cada PDF já convertido (texto das figuras, tabelas e caracteres)
   e confere:
   - controle: a exportação "como o Docling" desta etapa é igual à do docling-core em todas as
     tabelas, inclusive a de célula rica; toda tabela do JSON é achada no .md; e toda tabela
     sem ajuste sai byte a byte como estava;
   - nenhuma letra ou número some nem se repete em nenhuma tabela mexida (a mescla e o
     cabeçalho do docling-core repetiam o texto em cada coluna: conta uma vez);
   - rodar a etapa de novo não muda nada, e a etapa dos caracteres continua sem mudar letra;
   - os exemplos do TASK-434 e os do TASK-452 (colunas juntadas e rótulo de grupo, págs. 53, 63
     e 130 do Core; linha partida, págs. 115, 117, 143, 159, 480 e 498 do Core e 323 do
     Bestiary; célula rica, pág. 292 do Bestiary), sem os alertas que eles tinham.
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
from conversor.montagem import documento as D  # noqa: E402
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


def tabela_sintetica(dados, palavras):
    """A tabela como montar_tabela a deixa, sem PDF: as células do Docling de dados e as palavras
    dadas como (texto, l, r, linha, trecho, (i, j)), cada uma na célula que começa em (i, j). A
    caixa de cada célula é a das palavras dela."""
    celulas = T.celulas_do_docling(dados)
    por_posicao = {(c.i, c.j): c for c in celulas}
    ps = []
    for texto, l, r, linha, trecho, pos in palavras:
        t = 12 * linha
        ps.append(SimpleNamespace(texto=texto, l=l, r=r, t=t, b=t + 7, h=7, meio=t + 3.5, linha=linha,
                                  trecho=trecho, negrito=False, tab=False, familia="x", cel=por_posicao[pos]))
    for c in celulas:
        das = [p for p in ps if p.cel is c]
        c.tab = False
        c.caixa = ((min(p.l for p in das), min(p.t for p in das), max(p.r for p in das), max(p.b for p in das))
                   if das else None)
    nr = dados["num_rows"]
    return SimpleNamespace(nr=nr, nc=dados["num_cols"], nh=T.linhas_de_cabecalho(celulas, nr), celulas=celulas,
                           palavras=ps, alertas=[], acao=None, titulo=[], pagina=0, consertos=0)


def duas_colunas(com_o_2_em=10, texto_extra=None, valores=("1", "2")):
    """Duas colunas do Docling, Name e Values; na 2ª, o "1" e o "2" (valores) separados por um
    vão largo, cada um num trecho, nas linhas 1 a com_o_2_em (nas outras, só o "1"). texto_extra
    troca o texto do Docling da célula (1, 1)."""
    um, dois = valores
    celulas = [celula(0, 0, "Name", cabecalho=True), celula(0, 1, "Values", cabecalho=True)]
    palavras = [("Name", 10, 30, 0, 1, (0, 0)), ("Values", 50, 88, 0, 2, (0, 1))]
    trecho = 2
    for k in range(1, 11):
        com_o_2 = k <= com_o_2_em
        texto = texto_extra if k == 1 and texto_extra is not None else (f"{um} {dois}" if com_o_2 else um)
        celulas += [celula(k, 0, f"x{k}"), celula(k, 1, texto)]
        palavras += [(f"x{k}", 10, 20, k, trecho + 1, (k, 0)), (um, 50, 58, k, trecho + 2, (k, 1))]
        trecho += 2
        if com_o_2:
            trecho += 1
            palavras.append((dois, 80, 88, k, trecho, (k, 1)))
    return tabela_sintetica({"num_rows": 11, "num_cols": 2, "table_cells": celulas}, palavras)


def linha_da(tab, i):
    """Os textos das células da linha i, da esquerda para a direita."""
    return [c.texto for c in sorted((c for c in tab.celulas if c.i == i), key=lambda c: c.j)]


conferir(T.regua_de([SimpleNamespace(l=10, r=20, linha=0, trecho=1), SimpleNamespace(l=30, r=40, linha=0, trecho=2),
                     SimpleNamespace(l=32, r=38, linha=1, trecho=3)]) == [(10, 20), (30, 40)],
         "régua: um intervalo por pedaço contínuo da projeção dos trechos")
tab = duas_colunas()
conferir(T.regua_da_tabela(tab) == ([(10, 20), (50, 58), (80, 88)], [0, 1, 1]),
         "régua: a coluna do Docling com dois valores em todas as linhas se divide")
T.refazer_celulas(tab)
conferir(tab.nc == 3 and not tab.alertas and linha_da(tab, 1) == ["x1", "1", "2"],
         "régua: cada valor na sua coluna, sem o alerta de lado a lado")
tab = duas_colunas(valores=("-", "-"))
T.refazer_celulas(tab)
conferir(tab.nc == 3 and linha_da(tab, 1) == ["x1", "-", "-"],
         "régua: um traço em cada coluna (\"- -\" e \"-\" têm as mesmas letras: nenhuma)")
tab = duas_colunas(com_o_2_em=5)
conferir(T.regua_da_tabela(tab) is None, "régua: vão em metade das linhas não divide a coluna (QUASE_TODAS)")
tab = duas_colunas(texto_extra="1 2 Z")
T.refazer_celulas(tab)
conferir(tab.nc == 2 and any(a.startswith("células não refeitas") for a in tab.alertas),
         "régua: letras que não fecham devolvem a tabela do Docling, com as colunas dele")
conferir(tab.nc == 2 and linha_da(tab, 1) == ["x1", "1 2 Z"] and not any(c.j == 2 for c in tab.celulas),
         "régua: na volta atrás, as células são as do Docling (nenhuma na coluna 2)")
tab = duas_colunas(com_o_2_em=9)
conferir(T.regua_da_tabela(tab) is not None, "régua: o vão em 9 de 10 linhas divide a coluna (QUASE_TODAS)")
tab = duas_colunas(com_o_2_em=8)
conferir(T.regua_da_tabela(tab) is None, "régua: o vão em 8 de 10 linhas não divide a coluna (QUASE_TODAS)")

# mescla de cabeçalho sobre uma coluna que a régua divide: passa a cobrir as colunas da régua dela
celulas = [celula(0, 0, "Name", cabecalho=True), celula(0, 1, "Group", cs=2, cabecalho=True)]
palavras = [("Name", 10, 30, 0, 1, (0, 0)), ("Group", 52, 95, 0, 2, (0, 1))]
for k in range(1, 11):
    celulas += [celula(k, 0, f"x{k}"), celula(k, 1, "1 2"), celula(k, 2, "z")]
    palavras += [(f"x{k}", 10, 20, k, 3 * k, (k, 0)), ("1", 50, 58, k, 3 * k + 1, (k, 1)),
                 ("2", 80, 88, k, 3 * k + 2, (k, 1)), ("z", 110, 118, k, 3 * k + 3, (k, 2))]
tab = tabela_sintetica({"num_rows": 11, "num_cols": 3, "table_cells": celulas}, palavras)
colunas, mapa = T.regua_da_tabela(tab)
T.aplicar_regua(tab, colunas, mapa)
mescla = next(c for c in tab.celulas if c.i == 0 and c.cs > 1)
conferir(tab.nc == 4 and (mescla.j, mescla.cs) == (1, 3),
         "régua: a mescla do cabeçalho sobre a coluna dividida cobre as colunas da régua dela (1 a 3)")

# rótulo de grupo
conferir(T.grupo_do_rotulo(433, 489, [(81, 95), (120, 142), (429, 437), (451, 459), (475, 483), (499, 507)]) == (2, 5),
         "rótulo de grupo: de 1st a 4th, pela tinta das colunas")
conferir(T.grupo_do_rotulo(292, 350, [(282, 291), (299, 306), (316, 323), (333, 342), (350, 357), (367, 374)]) == (0, 4),
         "rótulo de grupo: Challenge Rating de CR 7 a 11")
conferir(T.grupo_do_rotulo(10, 600, [(81, 95), (120, 142)]) == (0, 1), "rótulo de grupo: mais largo que a tabela")


def com_rotulo(acima=False):
    """Docling de duas colunas, cabeçalho de duas linhas. Na linha 1, "Spells per Day" é um trecho
    só, na célula (1, 1); a régua o parte em duas colunas (o vão do corpo cai entre "Spells" e
    "per"). acima: a linha 0 já tem "Top" na coluna 1."""
    celulas = [celula(0, 0, "Name", cabecalho=True), celula(0, 1, "Top" if acima else "", cabecalho=True),
               celula(1, 0, "Level", cabecalho=True), celula(1, 1, "Spells per Day", cabecalho=True)]
    palavras = [("Name", 10, 30, 0, 1, (0, 0)), ("Level", 10, 30, 1, 2, (1, 0)),
                ("Spells", 52, 70, 1, 3, (1, 1)), ("per", 72, 82, 1, 3, (1, 1)), ("Day", 84, 100, 1, 3, (1, 1))]
    if acima:
        palavras.append(("Top", 60, 75, 0, 4, (0, 1)))
    for k in range(2, 12):
        celulas += [celula(k, 0, f"x{k}"), celula(k, 1, "1 2")]
        palavras += [(f"x{k}", 10, 20, k, 10 * k, (k, 0)), ("1", 50, 58, k, 10 * k + 1, (k, 1)),
                     ("2", 80, 88, k, 10 * k + 2, (k, 1))]
    return tabela_sintetica({"num_rows": 12, "num_cols": 2, "table_cells": celulas}, palavras)


tab = com_rotulo()
T.refazer_celulas(tab)
conferir(tab.nc == 3 and linha_da(tab, 0) == ["Name", "Spells per Day"] and linha_da(tab, 1) == ["Level"]
         and any((c.i, c.j, c.cs) == (0, 1, 2) for c in tab.celulas) and not tab.alertas,
         "rótulo de grupo: \"Spells per Day\" sobe para a linha de cima, mesclado sobre as duas colunas")
tab = com_rotulo(acima=True)
colunas, mapa = T.regua_da_tabela(tab)
T.aplicar_regua(tab, colunas, mapa)
onde = {p.texto: p.cel.j for p in tab.palavras if p.linha == 1}
conferir(T.subir_rotulos(tab, colunas) == set() and onde == {"Level": 0, "Spells": 1, "per": 2, "Day": 2},
         "rótulo de grupo: com texto na linha de cima, nas colunas dele, o rótulo fica onde caiu")


# faixa da linha partida
def w(j, l):
    return SimpleNamespace(j=j, l=l, r=l + 20, h=7)


def col(p):
    return p.j


conferir(T.eh_continuacao([w(3, 200)], [w(0, 81), w(3, 200)], {0, 1, 2, 3, 4}, col),
         "continuação: sem palavra na 1ª coluna ((water))")
conferir(T.eh_continuacao([w(0, 88), w(1, 150)], [w(0, 81), w(1, 150), w(2, 250)], {0, 1, 2}, col),
         "continuação: 1ª coluna recuada e sem todas as colunas (Fighting)")
conferir(not T.eh_continuacao([w(0, 81)], [w(0, 81), w(1, 150), w(2, 250)], {0, 1, 2}, col), "sem recuo abre linha (Lock)")
conferir(not T.eh_continuacao([w(0, 88), w(1, 150), w(2, 250)], [w(0, 81), w(1, 150), w(2, 250)], {0, 1, 2}, col),
         "recuada com todas as colunas abre linha")
conferir(not T.eh_continuacao([w(0, 81)], None, {0, 1}, col), "sem linha de cima e com a 1ª coluna abre linha")
# a 2ª faixa da pág. 117: "base attack bonus +6" e "Fighting" colam na linha de cima; "Greater",
# recuado mas com todas as colunas, abre linha
linhas = [[w(0, 88), w(1, 191), w(2, 337)], [w(1, 191)], [w(0, 95), w(1, 192), w(2, 337)], [w(0, 102), w(1, 192)]]
conferir(T.agrupar_linhas(linhas, {0, 1, 2}, col) == [[0, 1], [2, 3]],
         "agrupar: cada linha da tabela com as suas continuações (pág. 117)")
conferir(T.agrupar_linhas(linhas[1:], {0, 1, 2}, col, abertura=linhas[0]) == [[0], [1, 2]],
         "agrupar: a faixa que começa em continuação fica no 1º grupo")


def linha_partida(mescla=False):
    """Três colunas, cabeçalho na linha 0 e as linhas do PDF L1 (a1 b1 c1), L2 (a2 b2 c2) e L3
    (a3 b3 c3). O Docling pôs o a2 na linha 1 da tabela e o b2 e o c2 na linha 2, que não tem
    célula na coluna 0. mescla: o b2 e o c2 numa célula só, da coluna 1 à 2."""
    celulas = [celula(0, 0, "A", cabecalho=True), celula(0, 1, "B", cabecalho=True), celula(0, 2, "C", cabecalho=True),
               celula(1, 0, "a1 a2"), celula(1, 1, "b1"), celula(1, 2, "c1"),
               celula(3, 0, "a3"), celula(3, 1, "b3"), celula(3, 2, "c3")]
    celulas += [celula(2, 1, "b2 c2", cs=2)] if mescla else [celula(2, 1, "b2"), celula(2, 2, "c2")]
    onde = {"a1": (1, 0), "b1": (1, 1), "c1": (1, 2), "a2": (1, 0), "b2": (2, 1), "c2": (2, 1) if mescla else (2, 2),
            "a3": (3, 0), "b3": (3, 1), "c3": (3, 2)}
    x = {"a": 10, "b": 50, "c": 90}
    palavras = [("A", 10, 20, 0, 1, (0, 0)), ("B", 50, 60, 0, 2, (0, 1)), ("C", 90, 100, 0, 3, (0, 2))]
    palavras += [(t, x[t[0]], x[t[0]] + 10, int(t[1]), 3 * int(t[1]) + "abc".index(t[0]) + 1, pos)
                 for t, pos in onde.items()]
    return tabela_sintetica({"num_rows": 4, "num_cols": 3, "table_cells": celulas}, palavras)


tab = linha_partida()
T.refazer_celulas(tab)
conferir(tab.nr == 4 and [linha_da(tab, i) for i in (1, 2, 3)] == [["a1", "b1", "c1"], ["a2", "b2", "c2"], ["a3", "b3", "c3"]]
         and not tab.alertas, "faixa: a linha partida volta inteira, uma linha da tabela por linha do PDF, sem alerta")
tab = linha_partida(mescla=True)
T.refazer_celulas(tab)
conferir([linha_da(tab, i) for i in (1, 2, 3)] == [["a1 a2", "b1", "c1"], ["b2 c2"], ["a3", "b3", "c3"]]
         and tab.alertas == ["1 linha(s) do PDF partida(s) entre duas linhas da tabela"],
         "faixa com célula mesclada fica como está, com o alerta da linha partida")


def tabela_de_linhas(onde, textos, nr):
    """Três colunas (a, b, c), cabeçalho na linha 0. onde: palavra ("b2") -> (i, j) da célula em
    que o Docling a pôs; a linha do PDF é o número da palavra. textos: (i, j) -> texto do Docling;
    na falta, as palavras da célula."""
    celulas = [celula(0, j, h, cabecalho=True) for j, h in enumerate("ABC")]
    por_celula = {}
    for t, pos in onde.items():
        por_celula.setdefault(pos, []).append(t)
    for pos in sorted(set(por_celula) | set(textos)):
        celulas.append(celula(*pos, textos.get(pos, " ".join(por_celula.get(pos, [])))))
    x = {"a": 10, "b": 50, "c": 90}
    palavras = [(h, 10 + 40 * j, 20 + 40 * j, 0, j + 1, (0, j)) for j, h in enumerate("ABC")]
    palavras += [(t, x[t[0]], x[t[0]] + 10, int(t[1:]), 3 * int(t[1:]) + "abc".index(t[0]) + 1, pos)
                 for t, pos in onde.items()]
    return tabela_sintetica({"num_rows": nr, "num_cols": 3, "table_cells": celulas}, palavras)


# duas faixas: L1 a L3 em duas linhas da tabela (a faixa cresce) e L5 partida em duas (encolhe)
onde = {"a1": (1, 0), "b1": (1, 1), "c1": (1, 2), "a2": (1, 0), "b2": (2, 1), "c2": (2, 2),
        "a3": (2, 0), "b3": (2, 1), "c3": (2, 2), "a4": (3, 0), "b4": (3, 1), "c4": (3, 2),
        "a5": (4, 0), "b5": (4, 1), "c5": (5, 2), "a6": (6, 0), "b6": (6, 1), "c6": (6, 2)}
tab = tabela_de_linhas(onde, {}, 7)
T.refazer_celulas(tab)
conferir(tab.nr == 7 and [linha_da(tab, i) for i in range(1, 7)] == [[f"{l}{k}" for l in "abc"] for k in range(1, 7)]
         and not tab.alertas,
         "duas faixas: a de baixo encolhe, a de cima cresce, e as linhas depois de cada uma ficam no lugar")
# deriva pela contagem (L2, L4 e L6 partidas, 3 de 10) que não fecha as letras: o "Z" da célula
# (10, 2) não está no PDF. Nenhuma faixa é refeita, e o alerta da linha partida fica
onde = {f"{l}{k}": (k + 1 if l == "c" and k in (2, 4, 6) else k, "abc".index(l)) for k in range(1, 11) for l in "abc"}
tab = tabela_de_linhas(onde, {(10, 2): "c10 Z"}, 11)
T.decidir(tab, NATIVA)
conferir(tab.acao is None and linha_da(tab, 3) == ["a3", "b3", "c2 c3"]
         and tab.alertas == ["3 linha(s) do PDF partida(s) entre duas linhas da tabela"],
         "deriva que não fecha as letras: as faixas ficam como estão, com o alerta da linha partida")

# rótulo de grupo que já está na 1ª linha (o "Challenge Rating" da célula rica): fica na linha 0,
# e só a mescla muda
celulas = [celula(0, 1, "Group", cabecalho=True), celula(0, 2, "Label", cabecalho=True),
           celula(1, 0, "Name", cabecalho=True), celula(1, 1, "A", cabecalho=True), celula(1, 2, "B", cabecalho=True)]
palavras = [("Group", 52, 70, 0, 1, (0, 1)), ("Label", 72, 90, 0, 1, (0, 2)), ("Name", 10, 30, 1, 2, (1, 0)),
            ("A", 50, 58, 1, 3, (1, 1)), ("B", 80, 88, 1, 4, (1, 2))]
for k in range(2, 6):
    celulas += [celula(k, 0, f"x{k}"), celula(k, 1, "1"), celula(k, 2, "2")]
    palavras += [(f"x{k}", 10, 20, k, 10 * k, (k, 0)), ("1", 50, 58, k, 10 * k + 1, (k, 1)),
                 ("2", 80, 88, k, 10 * k + 2, (k, 2))]
tab = tabela_sintetica({"num_rows": 6, "num_cols": 3, "table_cells": celulas}, palavras)
T.subir_rotulos(tab, [(10, 20), (50, 58), (80, 88)])
for c in tab.celulas:
    c.texto = T.em_ordem([p for p in tab.palavras if p.cel is c])
na_mescla = [c for c in tab.celulas if c.i == 0 and 1 <= c.j <= 2]
conferir(tab.nh == 2 and len(na_mescla) == 1 and (na_mescla[0].j, na_mescla[0].cs, na_mescla[0].rs) == (1, 2, 1),
         "rótulo de grupo na linha 0: fica nela, mesclado de (0, 1) sobre as duas colunas, sem outra célula dentro")
nova = [re.sub(r"\s+", " ", x) for x in T.exportar(tab).split("\n")]
conferir(nova[0] == "| | Group Label | |" and nova[2] == "| Name | A | B |" and nova[3] == "| x2 | 1 | 2 |",
         "rótulo de grupo na linha 0: o texto uma vez só no exportar, sobre as colunas dele")

# célula rica: o texto dos filhos do grupo, como o docling-core o põe na célula
doc = {"groups": [{"children": [{"$ref": "#/texts/0"}, {"$ref": "#/texts/1"}]}],
       "texts": [{"label": "text", "text": "Challenge Rating"}, {"label": "text", "text": "a_b & c|d"}]}
conferir(D.texto_da_celula_rica(doc, {"ref": {"$ref": "#/groups/0"}}) == "Challenge Rating\n\na\\_b &amp; c|d",
         "célula rica: os filhos como o docling-core os exporta")
doc["texts"][1]["label"] = "list_item"
conferir(D.texto_da_celula_rica(doc, {"ref": {"$ref": "#/groups/0"}}) is None,
         "célula rica com filho que não é texto comum fica como está")


def rica_de(linhas, negritas, extra="", a_mais=()):
    """Tabela 1×1 de célula rica como montar_tabela a deixa: a célula sem caixa e as palavras do PDF
    sem célula. linhas: as linhas do PDF, cada uma [(texto, l, r, trecho)], as negritas primeiras
    em negrito. O texto do Docling é o delas, mais extra (letra que o PDF não tem). a_mais:
    palavras (texto, l, r, linha, trecho) que estão na caixa e não no texto do Docling."""
    ps = []
    for k, linha in enumerate(linhas):
        for texto, l, r, trecho in linha:
            ps.append(SimpleNamespace(texto=texto, l=l, r=r, t=12 * k, b=12 * k + 7, h=7, meio=12 * k + 3.5, linha=k,
                                      trecho=trecho, negrito=k < negritas, tab=False, familia="x", cel=None))
    for texto, l, r, k, trecho in a_mais:
        ps.append(SimpleNamespace(texto=texto, l=l, r=r, t=12 * k, b=12 * k + 7, h=7, meio=12 * k + 3.5, linha=k,
                                  trecho=trecho, negrito=False, tab=False, familia="x", cel=None))
    rico = "\n\n".join(" ".join(t for t, *_ in linha) for linha in linhas) + extra
    dados = {"num_rows": 1, "num_cols": 1,
             "table_cells": [dict(celula(0, 0, ""), ref={"$ref": "#/groups/0"}, texto_rico=rico)]}
    celulas = T.celulas_do_docling(dados)
    for c in celulas:
        c.caixa, c.tab = None, False
    return SimpleNamespace(nr=1, nc=1, nh=T.linhas_de_cabecalho(celulas, 1), celulas=celulas, palavras=ps,
                           alertas=[], acao=None, titulo=[], pagina=0, consertos=0)


def celula_rica(extra="", a_mais=()):
    """"Group Label", em negrito, sozinho na 1ª linha, sobre as colunas 1 e 2; "Name A B", em
    negrito, na 2ª; três linhas de corpo (rica_de)."""
    linhas = [[("Group", 52, 70, 1), ("Label", 72, 90, 1)], [("Name", 10, 30, 2), ("A", 50, 58, 3), ("B", 80, 88, 4)]]
    linhas += [[(f"x{k}", 10, 20, 10 * k), ("1", 50, 58, 10 * k + 1), ("2", 80, 88, 10 * k + 2)] for k in range(2, 5)]
    return rica_de(linhas, 2, extra, a_mais)


ALERTA_RICA = "tabela dentro de uma célula não refeita: as letras do PDF não fecharam com as do Docling"
tab = celula_rica()
conferir(T.eh_celula_rica(tab) and tab.celulas[0].texto.startswith("Group Label\n\nName A B"),
         "célula rica: a tabela 1×1 com o texto dos filhos (texto_rico) é reconhecida")
T.decidir(tab, NATIVA)
nova = [re.sub(r"\s+", " ", x) for x in T.exportar(tab).split("\n")]
conferir(tab.acao == "celulas" and not tab.alertas and (tab.nr, tab.nc, tab.nh) == (5, 3, 2)
         and nova[0] == "| | Group Label | |" and nova[2] == "| Name | A | B |" and nova[3] == "| x2 | 1 | 2 |",
         "célula rica: refeita pelas letras do PDF, com o rótulo da 1ª linha mesclado sobre as colunas dele")
tab = celula_rica(extra=" Z")
T.decidir(tab, NATIVA)
conferir(tab.acao is None and (tab.nr, tab.nc, tab.nh) == (1, 1, 1) and len(tab.celulas) == 1
         and tab.celulas[0].texto.endswith("Z") and all(p.cel is None for p in tab.palavras)
         and tab.alertas == [ALERTA_RICA],
         "célula rica com letras que não fecham: fica 1×1, como estava, com o alerta (e não vira bloco de texto)")
tab = celula_rica(a_mais=[("Q", 100, 108, 3, 99)])
T.decidir(tab, NATIVA)
conferir(tab.acao is None and (tab.nr, tab.nc) == (1, 1) and all(p.cel is None for p in tab.palavras)
         and tab.alertas == [ALERTA_RICA],
         "célula rica com palavra a mais na caixa (letra que o Docling não tem): fica 1×1, com o alerta")
# trecho largo no corpo, uma linha de seção como "Light Melee Weapons": funde as colunas da régua
cab = [("Name", 10, 30, 1), ("Cost", 50, 70, 2), ("Dmg", 80, 95, 3)]
corpo = [[(f"x{k}", 10, 20, 10 * k), ("1", 50, 58, 10 * k + 1), ("2", 80, 88, 10 * k + 2)] for k in range(2, 5)]
secao = [("Light", 10, 30, 99), ("Melee", 33, 55, 99), ("Weapons", 58, 85, 99)]   # um trecho só, de x 10 a 85
tab = rica_de([cab] + corpo[:1] + [secao] + corpo[1:], 1)
T.decidir(tab, NATIVA)
conferir(tab.acao is None and (tab.nr, tab.nc) == (1, 1) and all(p.cel is None for p in tab.palavras)
         and tab.alertas == [ALERTA_RICA],
         "célula rica com linha de seção que funde todas as colunas da régua: fica 1×1, com o alerta (não sai calada)")
tab = rica_de([cab] + corpo[:1] + [secao[:2]] + corpo[1:], 1)   # "Light Melee", de x 10 a 55: funde duas
T.decidir(tab, NATIVA)
conferir(tab.acao == "celulas" and tab.nc == 2
         and tab.alertas == ["3 célula(s) com dois valores lado a lado: o Docling pode ter juntado duas colunas"],
         "célula rica com trecho largo que funde duas colunas da régua: refeita, com o alerta de lado a lado")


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
            # célula rica: o texto dos filhos do grupo, como itens_do_trecho o grava no item
            for c in crua["data"]["table_cells"]:
                if "ref" in c and (rico := D.texto_da_celula_rica(bruto, c)) is not None:
                    c["texto_rico"] = rico
            # a legenda, que o docling-core põe antes da tabela, não é da etapa
            linhas = [x for x in tabela.export_to_markdown(doc).split("\n") if x.startswith("|")]
            if "\n".join(linhas) == T.exportar_como_docling(crua["data"]):
                iguais += 1
            else:
                diferentes += 1
    return iguais, diferentes


def letras_por_tabela(ctx, unidades, partes):
    """Para cada tabela mexida: as letras e números das células do Docling (cada célula uma vez;
    a célula rica, pelo texto dos filhos) e os do bloco novo. Refaz os passos da etapa, sem gravar
    nada. Devolve também quantas tabelas do JSON não foram achadas no .md."""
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
            antes.update(chave_texto(" ".join(c.get("texto_rico") or c.get("text") or ""
                                              for c in itens_de[n][k].tabela["data"]["table_cells"])))
        for idx in grupo[1:]:
            T.juntar(t0, todas[idx][4])
        bloco, _ = T.bloco_da_tabela(t0, linhas_de[n0][ini0:fim0], T.novo_relatorio(), len(grupo) > 1)
        depois = Counter(chave_texto(" ".join(x for x in bloco if not x.startswith("<!--"))))
        simples = (t0.acao is None and len(grupo) == 1 and not t0.titulo and not t0.alertas and t0.nh <= 1
                   and all(c.rs == 1 and c.cs == 1 for c in t0.celulas))
        resultado.append((t0.pagina, t0.acao, len(grupo), antes, depois, bloco == linhas_de[n0][ini0:fim0],
                          simples))
    return resultado, rel["diferentes"]


def tabelas_normais(texto):
    """As linhas de tabela do texto, sem a de separador, com os espaços repetidos num só e os
    traços como "-": compara o conteúdo sem depender da largura das colunas."""
    return [re.sub(r" +", " ", x).replace("—", "-").replace("–", "-") for x in texto.split("\n")
            if x.startswith("|") and not T.SEPARADOR_DE_TABELA.match(x)]


def tabela_depois_de(texto, titulo, n):
    """As n primeiras linhas (como em tabelas_normais) da 1ª tabela depois do título."""
    i = texto.find(titulo)
    if i < 0:
        return []
    linhas = texto[i:].split("\n")
    ini = next((k for k, x in enumerate(linhas) if x.startswith("|")), None)
    if ini is None:
        return []
    fim = next((k for k in range(ini, len(linhas)) if not linhas[k].startswith("|")), len(linhas))
    return tabelas_normais("\n".join(linhas[ini:fim]))[:n]


def exemplos_core(texto):
    def depois_de(titulo, n=8):
        i = texto.find(titulo)
        return texto[i:i + 4000].split("\n")[:n] if i >= 0 else []
    t13 = depois_de("Table 1-3: Ability Modifiers and Bonus Spells", 9)
    t33 = "\n".join(depois_de("Table 3-3: Bard", 8))
    t38 = tabela_depois_de(texto, "Table 3-8: Animal Companion Base Statistics", 3)
    t311 = tabela_depois_de(texto, "Table 3-11: Paladin", 4)
    t52 = tabela_depois_de(texto, "Table 5-2: Leadership", 3)
    L = tabelas_normais(texto)
    i115 = next((k for k, x in enumerate(L) if x.startswith("| Sickening Critical* |")), 0)
    i159 = next((k for k, x in enumerate(L) if x.startswith("| Flint and steel |")), 0)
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
        (t38 == ["| Class Level | HD | BAB | Fort | Ref | Will | Skills | Feats | Natural Armor Bonus | Str/Dex Bonus | Bonus Tricks | Special |",
                 "| 1st | 2 | +1 | +3 | +3 | +0 | 2 | 1 | +0 | +0 | 1 | Link, share spells |",
                 "| 2nd | 3 | +2 | +3 | +3 | +1 | 3 | 2 | +0 | +0 | 1 | - |"],
         "Core pág. 53: 12 colunas, Str/Dex Bonus e Bonus Tricks cada um sobre o seu número"),
        (t311[:2] == ["| | Base | Fort | Ref | Will | | Spells per Day | | | |",
                      "| Level | Attack Bonus | Save | Save | Save | Special | 1st | 2nd | 3rd | 4th |"],
         "Core pág. 63: Spells per Day sobe e fica sobre as colunas 1st a 4th"),
        (t311[2:] == ["| 1st | +1 | +2 | +0 | +2 | Aura of good, detect evil, smite evil 1/day | - | - | - | - |",
                      "| 2nd | +2 | +3 | +0 | +3 | Divine grace, lay on hands | - | - | - | - |"],
         "Core pág. 63: as quatro colunas de Spells per Day no corpo"),
        (t52 == ["| Leadership | Cohort | Number of Followers by Level | | | | | |",
                 "| Score | Level | 1st | 2nd | 3rd | 4th | 5th | 6th |",
                 "| 1 or lower | - | - | - | - | - | - | - |"],
         "Core pág. 130: 5th e 6th separados, e a mescla do grupo cobre as seis colunas"),
        (all(f"tabela para revisar (pág. {p})" not in texto for p in (53, 63, 130)),
         "Core págs. 53, 63 e 130: sem o alerta de colunas juntadas"),
        (L[i115:i115 + 4] ==
         ["| Sickening Critical* | Critical Focus, base attack bonus +11 | Whenever you score a critical hit, the target is sickened |",
          "| Staggering Critical* | Critical Focus, base attack bonus +13 | Whenever you score a critical hit, the target is staggered |",
          "| Stunning Critical* | Staggering Critical, base attack bonus +17 | Whenever you score a critical hit, the target is stunned |",
          "| Tiring Critical* | Critical Focus, base attack bonus +13 | Whenever you score a critical hit, the target is fatigued |"],
         "Core pág. 115: as linhas partidas saem inteiras, uma por linha do PDF"),
        ("| Shield, heavy | special | 1d3 | 1d4 | ×2 | - | special | B | - |" in L
         and "| Spiked shield, heavy | special | 1d4 | 1d6 | ×2 | - | special | P | - |" in L, "Core pág. 143: as duas linhas inteiras"),
        ("| Warhammer | 12 gp | 1d6 | 1d8 | ×3 | - | 5 lbs. | B | - |" in L,
         "Core pág. 143: o traço sem célula do Docling na linha do Warhammer não some"),
        # no livro, o asterisco de "Greater Two-Weapon* Fighting" fica no fim da 1ª linha
        ("| Self-Sufficient | - | +2 bonus on Heal and Survival checks |" in L
         and "| Improved Two-Weapon Fighting* | Dex 17, Two-Weapon Fighting, base attack bonus +6 | Gain additional off-hand attack |" in L
         and "| Greater Two-Weapon* Fighting | Dex 19, Improved Two-Weapon Fighting, base attack bonus +11 | Gain a third off-hand attack |" in L,
         "Core pág. 117: as duas faixas, com o recuo francês colado na linha de cima"),
        ("| - | - | 99 | Elemental command (water) | 200,000 gp |" in L
         and "| - | - | 100 | Spell storing, major | 200,000 gp |" in L, "Core pág. 480: (water) cola na linha de cima"),
        ("| 50 | Chime of opening | 3,000 gp |" in L, "Core pág. 498: a linha partida volta a ser uma"),
        ("| Grappling hook | 1 gp | 4 lbs. |" in L and "| Lantern, bullseye | 12 gp | 3 lbs. |" in L
         and "| Lantern, hooded | 7 gp | 2 lbs. |" in L and any(x.startswith("| Lock |") for x in L),
         "Core pág. 159: as três faixas, e Lock na linha dele"),
        (L[i159:i159 + 4] == ["| Flint and steel | 1 gp | - |", "| Grappling hook | 1 gp | 4 lbs. |",
                              "| Hammer | 5 sp | 2 lbs. |", "| Hourglass | 25 gp | 1 lb. |"],
         "Core pág. 159: a faixa que cresce, e a linha depois dela no lugar"),
        (all(f"tabela para revisar (pág. {p})" not in texto for p in (115, 117, 143, 159, 480, 498, 499, 500)),
         "Core: sem o alerta de linha partida"),
        (re.search(r"\| +48 \| Robe of stars +\| 58,000 gp", texto) is not None
         and re.search(r"\| +49 \| Carpet of flying, 10 ft\. by 10 ft\. +\| 60,000 gp", texto) is not None,
         "Core pág. 500: a linha com duas entradas (Robe of stars e Carpet of flying) vira duas"),
        ("## Ring of Evasion" in texto, "Core pág. 481: bloco de item vira texto, com o nome inteiro"),
    ]


def exemplos_bestiary(texto):
    i = texto.find("| Variant Monster")
    variantes = texto[i:i + 6000].split("\n\n")[0] if i >= 0 else ""
    L = tabelas_normais(texto)
    t12 = tabela_depois_de(texto, "Table 1-2: Creature Hit Dice", 4)
    return [
        (t12 == ["| | | | | | | | | Challenge Rating | | | | | | | | | | | | | |",
                 "| Creature Type | 1/2 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 |",
                 "| Aberration | 1 | 2 | 3 | 4 | 5 | 7 | 9 | 10 | 12 | 14 | 15 | 16 | 17 | 19 | 20 | 22 | 24 | 26 | 28 | 30 | 34 |",
                 "| Animal | 1 | 2 | 3 | 4 | 5 | 7 | 9 | 10 | 12 | 14 | 15 | 16 | 17 | 19 | 20 | 22 | 24 | 26 | 28 | 30 | 34 |"],
         "Bestiary pág. 292: a Tabela 1-2 como tabela de 22 colunas, Challenge Rating sobre CR 7 a 11"),
        ("| Magical beast | 1 | 2 | 3 | 4 | 5 | 6 | 8 | 9 | 10 | 12 | 13 | 14 | 16 | 18 | 19 | 20 | 21 | 23 | 25 | 28 | 31 |" in L
         and "| Vermin | 1 | 2 | 3 | 4 | 5 | 7 | 9 | 10 | 12 | 14 | 15 | 16 | 17 | 19 | 20 | 22 | 24 | 26 | 28 | 30 | 32 |" in L
         and "Challenge Rating  Creature Type" not in texto and "tabela para revisar (pág. 292)" not in texto,
         "Bestiary pág. 292: as linhas de nome com duas palavras inteiras, e sem a célula única"),
        ("| see in darkness | 311 |" in L and "| sneak attack | 68 |" in L,
         "Bestiary pág. 323: a linha partida volta inteira"),
        ("tabela para revisar (pág. 323)" not in texto, "Bestiary pág. 323: sem o alerta de linha partida"),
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
    por_tabela, nao_achadas = letras_por_tabela(ctx, unidades, partes)
    conferir(nao_achadas == 0, f"toda tabela do JSON achada no .md ({nao_achadas} não achada(s))")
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
