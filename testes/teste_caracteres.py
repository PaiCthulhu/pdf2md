"""Teste da etapa dos caracteres invisíveis e dos traços (conversor/montagem/caracteres.py), sem GPU.

1. Sintético (sempre roda):
   - sem o PDF: soft hyphen, \\x08 (tab de recuo à direita do InDesign) em título, parágrafo e
     célula de tabela, meia-risca e sinal de menos, caractere desconhecido e controles que não
     podem mudar (×, °, ½, acento, tab, hífens e notações de regra);
   - com o texto de uma página do PDF (no formato do pypdfium2): travessão devolvido no meio da
     linha, em tabela e no fim da linha, meia-risca de número colada, hífen de fim de linha e as
     três saídas da hifenização marcada pelo pypdfium2 (com prova, maiúscula e sem prova);
   - em todos: rodar de novo não muda nada, e nenhuma letra ou número muda.
2. Livros (opcional): remonta cada PDF já convertido com a etapa e confere os exemplos do
   Core Rulebook e do Bestiary 1, os mesmos invariantes e os links do sumário (modo 1).
   Só lê o PDF e a pasta _docling.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/teste_caracteres.py <pasta do script> [<pdf> <pasta _docling>]...
"""
import contextlib
import io
import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
import pypdfium2 as pdfium  # noqa: E402
from conversor import config  # noqa: E402
from conversor.config import NATIVA, ESCANEADA  # noqa: E402
from conversor.montagem.caracteres import (  # noqa: E402
    analisar_pagina_pdf, evidencias_do_livro, novo_relatorio, normalizar_trecho, normalizar_caracteres,
)
from conversor.montagem.documento import chave_texto  # noqa: E402
from conversor.montagem.figuras import recuperar_texto_das_figuras  # noqa: E402
from conversor.montagem.sumario import alvo_obsidian  # noqa: E402
from conversor.montagem.titulos import ajustar_titulos  # noqa: E402
from conversor.paginas import classificar_pagina, montar_unidades  # noqa: E402
from conversor.progresso import arquivos_unidade  # noqa: E402

falhas = []


def conferir(condicao, descricao):
    print(("✅ " if condicao else "❌ ") + descricao)
    if not condicao:
        falhas.append(descricao)


def mostrar_diferenca(obtido, esperado):
    for n, (a, b) in enumerate(zip(obtido.split("\n"), esperado.split("\n"))):
        if a != b:
            print(f"   linha {n}:\n   obtido   {a!r}\n   esperado {b!r}")
    if obtido.count("\n") != esperado.count("\n"):
        print(f"   {obtido.count(chr(10)) + 1} linha(s) obtidas, {esperado.count(chr(10)) + 1} esperadas")


def rodar(texto, tipo, textos_pdf=None, pags=(1,)):
    """Normaliza um trecho sem itens do JSON: todas as linhas ficam na 1ª página dele. Devolve o
    texto e o relatório (contagem, desconhecidos, sem prova)."""
    textos_pdf = textos_pdf or {}
    paginas_pdf = {p: analisar_pagina_pdf(t) for p, t in textos_pdf.items()}
    rel = novo_relatorio()
    saida = normalizar_trecho(texto, tipo, [], list(pags), paginas_pdf, evidencias_do_livro(textos_pdf.values()), rel)
    return saida, rel


# ---------- 1. sintético, sem o PDF ----------
print("--- Sintético, sem o PDF (trecho escaneado)")
ENTRADA = "\n".join([
    "Item Cost: spell e\xadffects, and the m\xadaterial cost.",
    "",
    "#### Pit Trap\x08",
    "",
    "#### Electricity Arc Trap\x08 CR 4",
    "",
    "### \x08 CR 18",
    "",
    "\x08",
    "",
    "| Adult Black Dragon | \x08 CR 11    |",
    "|--------------------|------------|",
    "| Harm Trap\x08 Effect  | x          |",
    "",
    "1/day\xad-summon, a 1d4\u20131 roll, a \u22125 penalty, texto \u2013 texto, Weight \u2014",
    "",
    "Controls: \u00d73, 30\u00b0, \u00bd, é, 1d6-1, DR 10/-, half-orc, a\ttab, Bell\x07Ring",
])
ESPERADO = "\n".join([
    "Item Cost: spell effects, and the material cost.",
    "",
    "#### Pit Trap",
    "",
    "#### Electricity Arc Trap CR 4",
    "",
    "### CR 18",
    "",
    "| Adult Black Dragon | CR 11      |",
    "|--------------------|------------|",
    "| Harm Trap Effect   | x          |",
    "",
    "1/day-summon, a 1d4-1 roll, a -5 penalty, texto \u2013 texto, Weight \u2014",
    "",
    "Controls: \u00d73, 30\u00b0, \u00bd, é, 1d6-1, DR 10/-, half-orc, a\ttab, Bell\x07Ring",
])
saida, rel = rodar(ENTRADA, ESCANEADA)
conferir(saida == ESPERADO, "soft hyphen sai, \\x08 vira espaço (a linha só com ele some), meia-risca e menos "
                            "viram '-', fora a meia-risca entre palavras; controles iguais")
if saida != ESPERADO:
    mostrar_diferenca(saida, ESPERADO)
conferir(rel.contagem["soft_hyphen"] == 3 and rel.contagem["recuo"] == 6,
         f"contagem: 3 soft hyphens e 6 \\x08 (obtido: {rel.contagem['soft_hyphen']} e {rel.contagem['recuo']})")
conferir(set(rel.desconhecidos) == {"\x07"}, "caractere desconhecido (\\x07) fica no texto e vai para o aviso")
conferir(rodar(saida, ESCANEADA)[0] == saida, "rodar de novo não muda nada")
conferir(chave_texto(saida) == chave_texto(ENTRADA), "nenhuma letra ou número mudou")
saida_nativa, _ = rodar(ENTRADA, NATIVA)
conferir(saida_nativa == ESPERADO, "trecho nativo sem o texto do PDF da página: só a limpeza, nenhum traço muda")


# ---------- 1b. sintético, com o texto do PDF ----------
print("\n--- Sintético, com o texto de uma página do PDF (formato do pypdfium2)")
PAGINA_PDF = "\r\n".join([
    "Bonuses of the same type are not cumulative\u2014only the greater bonus applies.",
    "Most creatures have DR 10/\u2014 against normal weapons.",
    "A half-orc deals 1d8\u20131 damage, and the result can be + or \u2013 after the roll.",
    "Reduce your cleric level \u2013 3 to find the result.",
    "Ability 10\u201311 0 \u2014 \u2014",
    "\u2022\t Fatigued: the target is fatigued.",
    "This happens in any encounter\u2014",
    "the higher the CR, the more dangerous. Table 13\u2013",
    "11 determines the amount, and a 30-",
    "foot pit is deep. These are mind\ufffeaffecting effects and Spell\ufffeLike",
    "Abilities in the dun\ufffegeon of zor\ufffeblax.",
    "Elsewhere: mind-affecting, and the dungeon is dark.",
])
MD = "\n".join([
    "Bonuses of the same type are not cumulative-only the greater bonus applies.",
    "",
    "Most creatures have DR 10/- against normal weapons.",
    "",
    "A half-orc deals 1d8-1 damage, and the result can be + or - after the roll.",
    "",
    "Reduce your cleric level - 3 to find the result.",
    "",
    "| Ability   | 10-11   | 0   | -   | -   |",
    "|-----------|---------|-----|-----|-----|",
    "",
    "- Fatigued: the target is fatigued.",
    "",
    "This happens in any encounterthe higher the CR, the more dangerous. Table 1311 determines the "
    "amount, and a 30foot pit is deep. These are mindaffecting effects and SpellLike Abilities in the "
    "dungeon of zorblax.",
    "",
    "Elsewhere: mind-affecting, and the dungeon is dark.",
])
ESPERADO_PDF = "\n".join([
    "Bonuses of the same type are not cumulative\u2014only the greater bonus applies.",
    "",
    "Most creatures have DR 10/\u2014 against normal weapons.",
    "",
    "A half-orc deals 1d8-1 damage, and the result can be + or \u2013 after the roll.",
    "",
    "Reduce your cleric level - 3 to find the result.",
    "",
    "| Ability   | 10-11   | 0   | \u2014   | \u2014   |",
    "|-----------|---------|-----|-----|-----|",
    "",
    "- Fatigued: the target is fatigued.",
    "",
    "This happens in any encounter\u2014the higher the CR, the more dangerous. Table 13-11 determines the "
    "amount, and a 30-foot pit is deep. These are mind-affecting effects and Spell-Like Abilities in the "
    "dungeon of zorblax.",
    "",
    "Elsewhere: mind-affecting, and the dungeon is dark.",
])
saida, rel = rodar(MD, NATIVA, {1: PAGINA_PDF})
conferir(saida == ESPERADO_PDF, "travessão volta no meio da linha, em 'DR 10/\u2014' e na tabela; meia-risca de conta "
                                "fica '-'; marcador de lista e separador de tabela não mudam; traço de fim de "
                                "linha volta; hifenização com prova ou maiúscula ganha hífen, com prova da "
                                "palavra junta ou sem prova fica junta")
if saida != ESPERADO_PDF:
    mostrar_diferenca(saida, ESPERADO_PDF)
conferir([palavra for palavra, _ in rel.sem_prova] == ["zorblax"],
         f"só 'zorblax' (sem prova) entra no aviso (obtido: {rel.sem_prova})")
conferir(rodar(saida, NATIVA, {1: PAGINA_PDF})[0] == saida, "rodar de novo não muda nada")
conferir(chave_texto(saida) == chave_texto(MD), "nenhuma letra ou número mudou")
conferir(rodar(MD, ESCANEADA, {1: PAGINA_PDF})[0] == MD, "trecho escaneado não consulta o PDF: nenhum traço muda")

print("\n--- Sintético, livro em que a hifenização com prova é quase toda de palavra composta")
COMPOSTAS = ["half-orc", "low-light", "full-round", "flat-footed", "two-handed", "one-handed", "off-hand",
             "spell-like", "mind-affecting", "cone-shaped", "free-willed"]
OUTRA_PAGINA = "\r\n".join([
    "In the middle of lines: " + ", ".join(COMPOSTAS) + ".",
    "At the end of lines: " + ", ".join(c.replace("-", "\ufffe") for c in COMPOSTAS) + ".",
    "And one without proof: a hip\ufffedeep pool.",
])
MD_OUTRA = ("At the end of lines: " + ", ".join(c.replace("-", "") for c in COMPOSTAS)
            + ".\n\nAnd one without proof: a hipdeep pool.")
saida, rel = rodar(MD_OUTRA, NATIVA, {1: OUTRA_PAGINA})
ESPERADO_OUTRA = "At the end of lines: " + ", ".join(COMPOSTAS) + ".\n\nAnd one without proof: a hip-deep pool."
conferir(saida == ESPERADO_OUTRA, "11 de 11 com prova são compostas: a sem prova ('hip|deep') também ganha hífen")
if saida != ESPERADO_OUTRA:
    mostrar_diferenca(saida, ESPERADO_OUTRA)
conferir([palavra for palavra, _ in rel.sem_prova] == ["hip-deep"], "e entra no aviso, com o hífen")
saida, rel = rodar(MD_OUTRA.replace("hipdeep", "hip deep"), NATIVA, {1: OUTRA_PAGINA})
conferir(rel.sem_prova == [], "sem prova que não foi achada colada no .md não entra no aviso de 'ganharam hífen'")


# ---------- 1c. casos da revisão ----------
print("\n--- Sintético, casos da revisão")
pdf_numeros = "\r\n".join(["You gain a bonus of 1\u2013", "4 points on the check.", "Ogre CR 3 DC 14 Fortitude."])
md_numeros = "You gain a bonus of 1-\n\n4 points on the check.\n\nOgre CR 3 DC 14 Fortitude."
conferir(rodar(md_numeros, NATIVA, {1: pdf_numeros})[0] == md_numeros,
         "traço de fim de linha que o Docling não colou não vai parar num número legítimo ('DC 14')")
pdf_entidade = "\r\n".join(["Roll 1\u2013", "24 on the table.", "Key | x"])
md_entidade = "Roll 1-\n\n24 on the table.\n\n| Key &#124; x |\n|---------------|"
conferir(rodar(md_entidade, NATIVA, {1: pdf_entidade})[0] == md_entidade,
         "nada entra dentro de entidade HTML ('&#124;')")
md_vizinha = "These are mindaffecting effects."
saida, _ = rodar(md_vizinha, NATIVA, {1: "Nothing here.", 2: "These are mind\ufffeaffecting effects. Also mind-affecting."},
                 pags=(1, 2))
conferir(saida == "These are mind-affecting effects.",
         "quebra de uma página sem nenhuma linha atribuída (todas herdaram a de cima) é achada na vizinha")
pdf_cabecalho = "\r\n".join(["the treasure per encounter\u2014worth more", "Grizzly bear*", "\u2014", "Party Level Slow Medium"])
md_cabecalho = "\n".join(["| Average Party - Level | Treasure per Encounter - Slow | Grizzly bear* | - |",
                          "|-----------------------|-------------------------------|---------------|---|",
                          "| 1                     | 260                           | x             | y |"])
esperado_cabecalho = md_cabecalho.replace("| - |", "| \u2014 |")
saida, _ = rodar(md_cabecalho, NATIVA, {1: pdf_cabecalho})
conferir(saida == esperado_cabecalho, "o ' - ' que o docling-core põe entre as linhas de um cabeçalho de tabela não "
                                      "vira travessão; a célula '-' do cabeçalho, sim")
if saida != esperado_cabecalho:
    mostrar_diferenca(saida, esperado_cabecalho)
md_vizinha_um_lado = "| Party Level | Treasure per Encounter - Slow |\n|---|---|"
saida, _ = rodar("x\n\n" + md_vizinha_um_lado, NATIVA, {1: "x", 2: "per encounter\u2014worth"}, pags=(1, 2))
conferir("\u2014" not in saida, "o casamento por um lado só não usa a página vizinha")
pdf_repetido = "Its spell-like abilities are strong. It uses its spell\ufffelike abilities often."
md_repetido = "Its spell-like abilities are strong. It uses its spelllike abilities often."
conferir(rodar(md_repetido, NATIVA, {1: pdf_repetido})[0] == md_repetido.replace("spelllike", "spell-like"),
         "a forma colada é achada mesmo depois de uma ocorrência com o mesmo contexto que já tem o hífen")
pdf_longe = "It uses a quickened spell" + chr(0xFFFE) + "like ability in a swift action" + chr(0x2014) + "in the same round."
md_longe = "It uses a quickened spelllike ability in a swift action-in the same round."
saida, _ = rodar(md_longe, NATIVA, {1: "Nothing here.", 2: "A spell-like one.", 3: "Nothing.", 4: pdf_longe},
                 pags=(1, 2, 3, 4))
conferir(saida == "It uses a quickened spell-like ability in a swift action" + chr(0x2014) + "in the same round.",
         "com o contexto dos dois lados, o traço é achado em qualquer página do trecho (a linha herdou uma "
         "página distante)")
MEIA, TRAV, I_PONTO = chr(0x2013), chr(0x2014), chr(0x130)
pdf_mesma = f"A bonus of 14 points to AC. Later, a bonus of 1{MEIA}\r\n4 points to saves."
md_mesma = "A bonus of 14 points to AC. Later, a bonus of 14 points to saves."
conferir(rodar(md_mesma, NATIVA, {1: pdf_mesma})[0] == md_mesma.replace("of 14 points to saves", "of 1-4 points to saves"),
         "contexto curto repetido na página: o contexto maior escolhe a forma colada certa, não o '14' legítimo")
pdf_outra = {1: f"At level 1{MEIA}\r\n4, you gain the bonus.", 2: "Nothing.", 3: "At level 14, you gain the bonus."}
md_outra = "At level 1-\n\n4, you gain the bonus.\n\nNothing.\n\nAt level 14, you gain the bonus."
conferir(rodar(md_outra, NATIVA, pdf_outra, pags=(1, 2, 3))[0] == md_outra,
         "mesmo contexto numa quebra que o Docling não colou e num '14' legítimo de outra página: nada muda")
saida, _ = rodar(f"{I_PONTO}stanbul encounterthe end", NATIVA, {1: f"{I_PONTO}stanbul encounter{TRAV}\r\nthe end"})
conferir(saida == f"{I_PONTO}stanbul encounter{TRAV}the end", "letra que vira duas em minúscula (U+0130) não desloca o sinal")
try:
    saida, _ = rodar(f"{I_PONTO} the encounterA", NATIVA, {1: f"the encounter{TRAV}\r\nA"})
    conferir(saida == f"{I_PONTO} the encounter{TRAV}A", "U+0130 só no .md, palavra curta no fim da página: o sinal entra no lugar")
except IndexError as e:
    conferir(False, f"U+0130 só no .md, palavra curta no fim da página: IndexError ({e})")
md_inicio = "\u2013 Who goes there?\n\n\u2212  2 to all rolls\n\n\u2013\u2013\u2013"
conferir(rodar(md_inicio, ESCANEADA)[0] == md_inicio,
         "meia-risca e menos no começo da linha não viram '-' (seria item de lista ou régua do Markdown)")
conferir(rodar(chr(0x2212) + "5 to hit", ESCANEADA)[0] == "-5 to hit",
         "menos colado no número no começo da linha vira '-' ('-5' não é estrutura do Markdown)")


# ---------- 2. livros ----------
def exemplos_core(texto, linhas):
    titulos = [linha for linha in linhas if linha.startswith("#")]
    return [
        ("spell effects, and the power of these items" in texto, "'e<U+00AD>ffects' sem o soft hyphen"),
        (any(t.endswith(" Electricity Arc Trap CR 4") for t in titulos), "título 'Electricity Arc Trap CR 4'"),
        (any(re.fullmatch(r"#+ Pit Trap", t) for t in titulos), "título 'Pit Trap' sem nada no fim"),
        ("such as DR 10/\u2014)." in texto, "'DR 10/\u2014' com travessão"),
        ("Step 1\u2014Determine Ability Scores" in texto, "'Step 1\u2014Determine' (soft hyphen junto do travessão)"),
        ("Table 13-11 determines" in texto, "'Table 13-11' (meia-risca de fim de linha, antes 'Table 1311')"),
        ("8th\u2014whirlwind" in texto, "'8th\u2014whirlwind' (travessão de fim de linha)"),
        ("encounter\u2014the higher the CR" in texto, "'encounter\u2014the higher the CR'"),
        ("mindaffecting" not in texto and texto.count("mind-affecting") >= 94, "'mind-affecting' sem forma colada"),
        ("halforcs" not in texto and "half-orcs" in texto, "'half-orcs' sem forma colada"),
    ]


def exemplos_bestiary(texto, linhas):
    return [
        (any(linha.startswith("| Adult Black Dragon ") and "| CR 11 " in linha for linha in linhas),
         "a célula 'CR 11' do Adult Black Dragon continua na tabela"),
        ("Location: Spell-Like Abilities." in texto, "'Spell-Like Abilities' da pág. 305 com hífen"),
        ("1/day\u2014summon (level 2" in texto, "'1/day\u2014summon' (soft hyphen junto do travessão)"),
        ("At will\u2014burning hands (DC 13)" in texto, "'At will\u2014burning hands'"),
        (any(t.endswith(" Ancient Silver Dragon CR 19") for t in linhas if t.startswith("#")),
         "título 'Ancient Silver Dragon CR 19'"),
    ]


EXEMPLOS = {"Core Rulebook": exemplos_core, "Bestiary 1": exemplos_bestiary}

args = sys.argv[2:]
for caminho_pdf, pasta_cache in zip(args[0::2], args[1::2]):
    caminho_pdf, pasta_cache = Path(caminho_pdf), Path(pasta_cache)
    print(f"\n--- {caminho_pdf.stem}")
    pdf = pdfium.PdfDocument(str(caminho_pdf))
    paginas = list(range(1, len(pdf) + 1))
    tipos = {p: classificar_pagina(pdf, p - 1) for p in paginas}
    pdf.close()
    unidades = montar_unidades(paginas, tipos)
    ctx = SimpleNamespace(caminho_pdf=caminho_pdf.resolve(), pasta_unidades=(pasta_cache / "unidades").resolve())
    partes = [arquivos_unidade(ctx, t, p).md.read_text(encoding="utf-8").strip() for t, p in unidades]
    partes = recuperar_texto_das_figuras(ctx, unidades, partes)
    limpas = normalizar_caracteres(ctx, unidades, partes)
    with contextlib.redirect_stdout(io.StringIO()):
        de_novo = normalizar_caracteres(ctx, unidades, limpas)
    conferir(de_novo == limpas, "rodar a etapa de novo não muda nada")
    conferir(all(chave_texto(a) == chave_texto(b) for a, b in zip(partes, limpas)),
             "nenhuma letra ou número mudou em nenhum trecho")
    antes, depois = "\n".join(partes), "\n".join(limpas)
    conferir(all(antes.count(c) == depois.count(c) for c in "\u00d7\u00b0\u00bd+/"), "\u00d7, \u00b0, \u00bd, + e / na mesma quantidade")
    conferir("\xad" not in depois and "\x08" not in depois, "nenhum soft hyphen nem \\x08 sobrou")
    config.LINKS_NO_SUMARIO = 1
    with contextlib.redirect_stdout(io.StringIO()):
        linhas = "\n".join(ajustar_titulos(ctx, unidades, limpas)).split("\n")
    texto = "\n".join(linhas)
    alvos = {alvo_obsidian(re.sub(r"^#+\s+", "", linha)) for linha in linhas if re.match(r"#{1,6} ", linha)}
    links = [m.group(1).split("#")[-1] for m in re.finditer(r"\[\[#(.+?)\\?\|", texto)]
    conferir(all(link in alvos for link in links), f"os {len(links)} links do sumário apontam para títulos que existem")
    for condicao, descricao in EXEMPLOS.get(caminho_pdf.stem, lambda t, l: [])(texto, linhas):
        conferir(condicao, descricao)

print(f"\n{'❌ ' + str(len(falhas)) + ' falha(s)' if falhas else '✅ Tudo certo'}")
sys.exit(1 if falhas else 0)
