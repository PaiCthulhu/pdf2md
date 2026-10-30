"""Teste da recuperação do texto de dentro das figuras (seção TEXTO DE DENTRO DAS FIGURAS do
conversor/montagem/figuras.py), sem GPU.

1. Sintético (sempre roda): um JSON de trecho feito à mão, nos dois modos de figura (marcador
   <!-- image --> e ![Image](...)). Uma figura engloba: a continuação de um parágrafo que o
   Docling emendou com a coluna do lado, um parágrafo novo com & e _, um título, um rótulo de
   arte, uma legenda, um número de página e uma cópia de um parágrafo do corpo. Depois, cenários
   de layout que o Core Rulebook não tem: título de largura total, dois blocos no mesmo ponto,
   filhos fora de ordem, linha de estatística, hífen, charspan adiantado e lista.
2. Core Rulebook (opcional): remonta o livro já convertido e confere as páginas 414, 416, 417 e
   446 e os títulos das perícias. Só lê o PDF e a pasta _docling.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/teste_texto_das_figuras.py <pasta do script> [<pdf> <pasta _docling>]
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
import pypdfium2 as pdfium  # noqa: E402
from conversor.config import NATIVA  # noqa: E402
from conversor.montagem.figuras import escapar_md, recuperar_texto_das_figuras  # noqa: E402
from conversor.montagem.titulos import ajustar_titulos, ler_titulos  # noqa: E402
from conversor.paginas import classificar_pagina, montar_unidades  # noqa: E402
from conversor.progresso import arquivos_unidade  # noqa: E402

falhas = []


def conferir(condicao, descricao):
    print(("✅ " if condicao else "❌ ") + descricao)
    if not condicao:
        falhas.append(descricao)


def caixa(l, t, r, b):
    return {"l": l, "t": t, "r": r, "b": b, "coord_origin": "BOTTOMLEFT"}


# ---------- 1. sintético ----------
PEDACO_1 = "Locks: Dungeon doors are often locked. By contrast, padlocks are"
PEDACO_2 = "Shrieker: This mushroom shrieks at anyone nearby."
CORPO = "You are skilled at tending to wounds and ailments of all kinds."


def texto(rotulo, conteudo, bbox, pai="#/pictures/0"):
    return {"label": rotulo, "text": conteudo, "content_layer": "body", "parent": {"$ref": pai},
            "children": [], "prov": [{"page_no": 1, "bbox": bbox, "charspan": [0, len(conteudo)]}]}


emendado = texto("text", f"{PEDACO_1} {PEDACO_2}", None, "#/body")
emendado["prov"] = [  # o fim da coluna esquerda e o começo da direita num item só
    {"page_no": 1, "bbox": caixa(72, 700, 290, 650), "charspan": [0, len(PEDACO_1)]},
    {"page_no": 1, "bbox": caixa(312, 700, 530, 680), "charspan": [len(PEDACO_1) + 1, len(emendado["text"])]}]
textos = [
    emendado,
    texto("text", "Yellow Mold: If disturbed, this mold bursts forth with spores.", caixa(312, 670, 530, 610), "#/body"),
    texto("text", CORPO, caixa(312, 580, 530, 560), "#/body"),
    # dentro da figura
    texto("text", "not built-in but usually run through two rings, one on", caixa(72, 640, 290, 632)),
    texto("text", "the door and the other on the wall. More complex locks", caixa(72, 628, 290, 620)),
    texto("text", "are built into the door itself.", caixa(72, 616, 200, 608)),
    texto("text", "15-Foot Cones", caixa(120, 560, 190, 548)),
    texto("page_footer", "77", caixa(500, 420, 520, 410)),
    texto("caption", "Winged Shield", caixa(100, 500, 160, 490)),
    texto("section_header", "Heal (Wis)", caixa(341, 600, 406, 589)),
    texto("text", CORPO, caixa(72, 470, 290, 462)),
    texto("text", "Ink & Inkpen cost 8 gp; the snake_case rule applies to everyone.", caixa(72, 440, 290, 432)),
]
doc = {
    "pages": {"1": {"page_no": 1, "size": {"width": 600, "height": 800}}},
    "body": {"children": [{"$ref": "#/texts/0"}, {"$ref": "#/texts/1"}, {"$ref": "#/pictures/0"},
                          {"$ref": "#/texts/2"}]},
    "texts": textos,
    "pictures": [{"label": "picture", "content_layer": "body", "parent": {"$ref": "#/body"},
                  "prov": [{"page_no": 1, "bbox": caixa(60, 645, 540, 400), "charspan": [0, 0]}],
                  "children": [{"$ref": f"#/texts/{i}"} for i in range(3, len(textos))]}],
}
ESPERADO = [
    f"{PEDACO_1} not built-in but usually run through two rings, one on the door and the other on "
    "the wall. More complex locks are built into the door itself.",
    "",
    "Ink &amp; Inkpen cost 8 gp; the snake\\_case rule applies to everyone.",
    "",
    PEDACO_2,
    "",
    "Yellow Mold: If disturbed, this mold bursts forth with spores.",
    "",
    "## Heal (Wis)",
    "",
    "{figura}",
    "",
    CORPO,
]

unidades = [(NATIVA, [1])]
with tempfile.TemporaryDirectory() as pasta:
    ctx = SimpleNamespace(pasta_unidades=Path(pasta))
    arquivos_unidade(ctx, NATIVA, [1]).json.write_text(json.dumps(doc), encoding="utf-8")
    for modo, figura in (("sem figuras", "<!-- image -->"), ("com figuras", "![Image](Teste_imagens/p00001_01.png)")):
        print(f"\n--- Sintético, {modo}")
        md = f"{PEDACO_1} {PEDACO_2}\n\n{textos[1]['text']}\n\n{figura}\n\n{CORPO}"
        arquivos_unidade(ctx, NATIVA, [1]).md.write_text(md, encoding="utf-8")  # o trecho está pronto
        novas = recuperar_texto_das_figuras(ctx, unidades, [md])
        esperado = "\n".join(ESPERADO).replace("{figura}", figura)
        conferir(novas[0] == esperado, "o .md sai com cada trecho no lugar, uma vez só, sem rótulo, legenda nem número")
        if novas[0] != esperado:
            print("   obtido:\n" + "\n".join(f"   | {linha}" for linha in novas[0].split("\n")))
        _, _, titulos = ler_titulos(ctx, unidades, novas)
        heal = next((t for t in titulos if t.texto == "Heal (Wis)"), None)
        conferir(heal is not None and heal.bbox is not None,
                 "a etapa dos títulos acha o título recuperado com a caixa dele (para o estilo da fonte)")
        de_novo = recuperar_texto_das_figuras(ctx, unidades, novas)
        conferir(de_novo == novas, "rodar de novo sobre o resultado não muda nada (o que já está no .md não entra de novo)")
    print("\n--- Sintético, recuperação desligada")
    ctx.itens = None
    _, sequencia, _ = ler_titulos(ctx, unidades, [md])
    conferir(not any(item.recuperado for _, item, _ in sequencia), "sem a etapa, os títulos leem só os itens do corpo")
    print("\n--- Sintético, trecho não convertido")
    arquivos_unidade(ctx, NATIVA, [1]).md.unlink()
    erro = "<!-- ERRO: páginas 1 não convertidas -->"
    conferir(recuperar_texto_das_figuras(ctx, unidades, [erro]) == [erro],
             "trecho sem .md (só o aviso de erro) fica como está, mesmo com o JSON lá")


# ---------- 1b. cenários de layout (da revisão) ----------
class Cenario:
    """Um trecho de 1 página: os itens do corpo, uma figura e os filhos dela, e o .md do corpo."""
    COL1, COL2 = (72, 290), (312, 530)

    def __init__(self, nome):
        self.nome, self.md = nome, []
        self.doc = {"pages": {"1": {"page_no": 1, "size": {"width": 600, "height": 800}}},
                    "body": {"children": []}, "texts": [], "pictures": []}

    def item(self, conteudo, bbox, rotulo="text", pai=None, provs=None):
        self.doc["texts"].append({"label": rotulo, "text": conteudo, "content_layer": "body",
                                  "parent": {"$ref": pai or "#/body"}, "children": [],
                                  "prov": provs or [{"page_no": 1, "bbox": bbox, "charspan": [0, len(conteudo)]}]})
        ref = {"$ref": f"#/texts/{len(self.doc['texts']) - 1}"}
        if pai is None:
            self.doc["body"]["children"].append(ref)
            self.md.append(("## " if rotulo == "section_header" else "") + escapar_md(conteudo))
        return ref

    def figura(self, bbox):
        self.doc["pictures"].append({"label": "picture", "content_layer": "body", "parent": {"$ref": "#/body"},
                                     "prov": [{"page_no": 1, "bbox": bbox, "charspan": [0, 0]}], "children": []})
        self.doc["body"]["children"].append({"$ref": f"#/pictures/{len(self.doc['pictures']) - 1}"})
        self.md.append("<!-- image -->")

    def filho(self, conteudo, bbox, rotulo="text"):
        self.doc["pictures"][-1]["children"].append(self.item(conteudo, bbox, rotulo, pai="#/pictures/0"))

    def conferir(self, *esperado):
        with tempfile.TemporaryDirectory() as pasta:
            ctx = SimpleNamespace(pasta_unidades=Path(pasta))
            arq = arquivos_unidade(ctx, NATIVA, [1])
            arq.json.write_text(json.dumps(self.doc), encoding="utf-8")
            arq.md.write_text("\n\n".join(self.md), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                obtido = recuperar_texto_das_figuras(ctx, [(NATIVA, [1])], ["\n\n".join(self.md)])[0]
        conferir(obtido == "\n\n".join(esperado), self.nome)
        if obtido != "\n\n".join(esperado):
            print("   obtido:\n" + "\n".join(f"   | {linha}" for linha in obtido.split("\n")))


print("\n--- Cenários de layout")
C1, C2 = Cenario.COL1, Cenario.COL2
s = Cenario("título de largura total acima: o bloco do topo da coluna 2 vem depois da coluna 1, emendado nela")
s.item("Chapter Four Dungeons", caixa(C1[0], 770, C2[1], 745), "section_header")
s.item("Dungeons are dangerous places full of traps, and the bravest of all the", caixa(C1[0], 735, C1[1], 600))
s.figura(caixa(300, 735, 540, 580))
s.filho("adventurers still fear the deepest levels where the dragons sleep.", caixa(C2[0], 730, C2[1], 690))
s.item("Beta paragraph sits in the right column well below the artwork here.", caixa(C2[0], 560, C2[1], 500))
s.conferir("## Chapter Four Dungeons",
           "Dungeons are dangerous places full of traps, and the bravest of all the adventurers still fear "
           "the deepest levels where the dragons sleep.", "<!-- image -->",
           "Beta paragraph sits in the right column well below the artwork here.")

s = Cenario("dois blocos no mesmo ponto: o do fim da coluna 1 vem antes do que abre a coluna 2")
s.figura(caixa(60, 715, 540, 590))
s.item("Alpha paragraph in the left column keeps talking about doors and", caixa(C1[0], 760, C1[1], 650))
s.item("Beta paragraph sits in the right column well below the artwork here.", caixa(C2[0], 560, C2[1], 500))
s.filho("locks that keep the dungeon safe from wandering monsters at night.", caixa(C1[0], 640, C1[1], 600))
s.filho("Gamma starts the right column with a brand new paragraph of text.", caixa(C2[0], 710, C2[1], 660))
s.conferir("<!-- image -->",
           "Alpha paragraph in the left column keeps talking about doors and locks that keep the dungeon "
           "safe from wandering monsters at night.",
           "Gamma starts the right column with a brand new paragraph of text.",
           "Beta paragraph sits in the right column well below the artwork here.")

s = Cenario("rótulo da arte entre as linhas e filhos fora de ordem: as linhas são encadeadas pela geometria")
s.item("The door is made of thick oak and reinforced with iron bands that", caixa(C1[0], 760, C1[1], 700))
s.figura(caixa(60, 690, 290, 400))
s.filho("who try to force it open.", caixa(C1[0], 664, 180, 656))
s.filho("15-Foot Cones", caixa(120, 600, 190, 590))
s.filho("make it very hard to break down, even for the strongest of heroes", caixa(C1[0], 676, C1[1], 668))
s.conferir("The door is made of thick oak and reinforced with iron bands that make it very hard to break "
           "down, even for the strongest of heroes who try to force it open.", "<!-- image -->")

s = Cenario("linha curta de estatística sem ponto: o bloco em maiúscula não é emendado nela")
s.item("Aura faint abjuration; CL 3rd", caixa(C1[0], 760, 200, 750))
s.figura(caixa(60, 745, 290, 400))
s.filho("Construction requirements Craft Wondrous Item, shield; Cost 750 gp", caixa(C1[0], 740, C1[1], 730))
s.conferir("Aura faint abjuration; CL 3rd", "Construction requirements Craft Wondrous Item, shield; Cost 750 gp",
           "<!-- image -->")

s = Cenario("hífen de quebra de linha some, como no Docling, na emenda e dentro do bloco")
s.item("The adventurers walked for hours along the dark and winding dun-", caixa(C1[0], 760, C1[1], 650))
s.figura(caixa(60, 700, 290, 400))
s.filho("geon corridor until they reached a door with an iron lock on it. Behind", caixa(C1[0], 640, C1[1], 632))
s.filho("the door lay a vast hall whose walls were covered with mo-", caixa(C1[0], 628, C1[1], 620))
s.filho("saics of ancient battles fought by the giants of old.", caixa(C1[0], 616, 250, 608))
s.conferir("The adventurers walked for hours along the dark and winding dungeon corridor until they reached a "
           "door with an iron lock on it. Behind the door lay a vast hall whose walls were covered with mosaics "
           "of ancient battles fought by the giants of old.", "<!-- image -->")

s = Cenario("charspan adiantado (o Docling tirou o hífen ao emendar): a linha não é cortada no meio da palavra")
Q1, Q2 = "Locks: Dungeon doors are often locked. By contrast, the pad-", "shrieker mushrooms grow in damp caves."
s.item(Q1[:-1] + Q2, None, provs=[
    {"page_no": 1, "bbox": caixa(C1[0], 760, C1[1], 650), "charspan": [0, len(Q1)]},
    {"page_no": 1, "bbox": caixa(C2[0], 760, C2[1], 740), "charspan": [len(Q1) + 1, len(Q1) + 1 + len(Q2)]}])
s.figura(caixa(60, 700, 540, 400))
s.filho("locks are not built-in but usually run through two rings, one on the door.", caixa(C1[0], 630, C1[1], 620))
s.conferir(escapar_md(Q1[:-1] + Q2), "locks are not built-in but usually run through two rings, one on the door.",
           "<!-- image -->")

s = Cenario("itens de lista dentro da figura saem um por linha, com '- '")
s.item("The following options are available to every character at first level:", caixa(C1[0], 760, C1[1], 740))
s.figura(caixa(60, 735, 290, 400))
for n, opcao in enumerate(["Power Attack lets you trade accuracy for raw damage on every swing",
                           "Cleave lets you strike a second foe adjacent to the first one"]):
    s.filho(opcao, caixa(C1[0], 730 - 14 * n, C1[1], 720 - 14 * n), "list_item")
s.conferir("The following options are available to every character at first level:",
           "- Power Attack lets you trade accuracy for raw damage on every swing",
           "- Cleave lets you strike a second foe adjacent to the first one", "<!-- image -->")

# ---------- 2. Core Rulebook ----------
if len(sys.argv) >= 4:
    print("\n--- Core Rulebook")
    caminho_pdf, pasta_cache = Path(sys.argv[2]), Path(sys.argv[3])
    pdf = pdfium.PdfDocument(str(caminho_pdf))
    paginas = list(range(1, len(pdf) + 1))
    tipos = {p: classificar_pagina(pdf, p - 1) for p in paginas}
    pdf.close()
    unidades = montar_unidades(paginas, tipos)
    ctx = SimpleNamespace(caminho_pdf=caminho_pdf.resolve(), pasta_unidades=(pasta_cache / "unidades").resolve())
    partes = [arquivos_unidade(ctx, t, p).md.read_text(encoding="utf-8").strip() for t, p in unidades]
    partes = recuperar_texto_das_figuras(ctx, unidades, partes)
    linhas = "\n".join(ajustar_titulos(ctx, unidades, partes)).split("\n")

    def uma_linha(trecho):
        achadas = [i for i, linha in enumerate(linhas) if trecho in linha]
        return achadas[0] if len(achadas) == 1 else None

    # (o que a linha precisa ter, o que vem logo antes dele na mesma linha ou o começo da linha de cima)
    continuacoes = [
        ("not built-in but usually run through two rings", "By contrast, padlocks are not built-in"),
        ("sunlight, or a remove disease spell destroys", "cold or fire damage, sunlight, or a remove"),
        ("Medium character or significant fire source (a torch, for",
         "Each additional Medium character or significant fire source"),
    ]
    for trecho, contexto in continuacoes:
        i = uma_linha(trecho)
        conferir(i is not None and contexto in linhas[i], f"'{trecho[:40]}...' uma vez só, emendado no parágrafo dele")
    for trecho, anterior in (("Mushrooms, puff balls, yeasts", "normal dungeon slime, others are quite dangerous."),
                             ("Phosphorescent Fungus: This strange", "A single 5-foot square of green slime"),
                             ("Shrieker: This human-sized purple mushroom", "Phosphorescent Fungus: This strange")):
        i = uma_linha(trecho)
        conferir(i is not None and linhas[i].startswith(trecho) and linhas[i - 2].startswith(anterior),
                 f"'{trecho[:35]}...' é parágrafo próprio, logo depois de '{anterior[:30]}...'")
    for titulo, primeira in (("Craft (Int)", "You are skilled in the creation"), ("Heal (Wis)", "You are skilled at tending"),
                             ("Intimidate (Cha)", "You can use this skill to frighten"),
                             ("Perform (Cha)", "You are skilled at one form"),
                             ("Ride (Dex; Armor Check Penalty)", "You are skilled at riding mounts")):
        achadas = [i for i, linha in enumerate(linhas) if linha == f"### {titulo}"]
        conferir(len(achadas) == 1 and linhas[achadas[0] + 2].startswith(primeira),
                 f"'### {titulo}' uma vez só, antes de '{primeira}...'")
    # rótulos de dentro de figuras que não existem em nenhum outro ponto do livro
    rotulos = ("15-Foot Cones", "30-Foot Lines", "Spell Origin", "Jason Bulmahn Lead Designer", "Human Gnome Half-orc")
    conferir(not any(r in linha for linha in linhas for r in rotulos),
             "rótulos de arte e nomes de item continuam fora do texto")
    acid = [linha for linha in linhas if linha.endswith(" Acid Arrow")]
    conferir(acid == ["### Acid Arrow"], "as magias continuam em ### ('Spells' não casa com o marcador 'Spells - A')")

print(f"\n{'❌ ' + str(len(falhas)) + ' falha(s)' if falhas else '✅ Tudo certo'}")
sys.exit(1 if falhas else 0)
