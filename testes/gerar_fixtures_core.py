"""Gera as fixtures do teste de regressão (teste_regressao.py) a partir do Core Rulebook.

Duas bases, cada uma numa pasta com o PDF e uma pasta referencia\\ no formato da saída do
conversor (<nome>_completo.md, <nome>_qualidade.csv e <seguro>_docling\\):
- core_completo\\: cópia do PDF do livro e da referência de uma conversão inteira já feita
  (o _completo.md, o CSV e o progresso salvo). Serve para remontar o livro todo sem GPU.
- core_amostra\\: PDF só com as páginas mais difíceis do livro (PAGINAS), com os marcadores
  do livro que caem nelas, e o mapa.json com a página original e o motivo de cada uma. A
  referência dela sai da primeira conversão: teste_regressao.py conversao --atualizar.

O conteúdo é do livro: as fixtures ficam fora do repositório. Não sobrescreve nada: se a pasta
de uma base já existe, ela é pulada.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/gerar_fixtures_core.py <pdf do livro> <pasta de saída da conversão do livro> <pasta das fixtures>
"""
import io
import json
import re
import shutil
import sys
from pathlib import Path

import pypdfium2 as pdfium

# Páginas físicas do livro (contadas a partir de 1) e o motivo de cada uma
PAGINAS = [
    (4, "sumário impresso: links do sumário"),
    (6, "título recuperado de dentro de figura (Adventure Awaits!)"),
    (7, "página escaneada (OCR)"),
    (8, "capitular separada ('T he dragon'), item 1 do todo"),
    (11, "palavra partida ('half lings'), item 1"),
    (17, "palavra partida ('ref lexes'), item 1"),
    (18, "tabela Ability Modifiers and Bonus Spells, itens 6 e 8"),
    (29, "escaneada com OCR de nota baixa"),
    (36, "tabela do bardo, item 6"),
    (90, "Table 4-3: Skill Summary, título inserido fora do lugar"),
    (92, "perícia Craft recuperada de dentro de figura"),
    (93, "logo do Pathfinder lido como título, item 2"),
    (99, "perícia Heal recuperada"),
    (100, "perícia Intimidate recuperada"),
    (103, "perícia Perform recuperada"),
    (104, "perícia Ride recuperada"),
    (210, "School (Subschool): título real, controle do item 5"),
    (216, "diagrama Spell Areas, item 4"),
    (223, "escaneada com a nota mais baixa do livro"),
    (240, "título impresso Spells x marcador Spell Descriptions"),
    (241, "marcadores de série (Spells - A) e nota baixa"),
    (242, "magias em sequência"),
    (245, "campo de magia virando título (Arcane Sight, Greater), item 5"),
    (247, "página nativa com a nota mais baixa"),
    (406, "Cost of Living: título real, controle do item 5"),
    (414, "prosa recuperada de dentro de figura, item 3"),
    (416, "prosa recuperada de dentro de figura, item 3"),
    (417, "parágrafo emendado entre colunas (Shrieker), item 3"),
    (421, "caractere de controle (Electricity Arc Trap), item 7"),
    (446, "prosa recuperada e título lido como texto (Drowning)"),
    (450, "título recuperado em página de itens mágicos"),
    (462, "título recuperado em página de itens mágicos"),
    (478, "título recuperado (rings, em minúsculas)"),
]


def marcadores_da_amostra(livro, paginas):
    """Árvore (título, índice na amostra ou None, filhos) dos marcadores do livro que apontam
    para as páginas da amostra, com os pais deles. Pai cuja página ficou de fora entra sem
    destino, só para os filhos manterem o nível."""
    indice_na_amostra = {p: i for i, p in enumerate(paginas)}
    raiz = []
    pilha = [(-1, raiz)]
    for item in livro.get_toc():
        dest = item.get_dest()
        indice = dest.get_index() if dest is not None else None
        pagina = indice + 1 if indice is not None else None
        no = (item.get_title() or "", indice_na_amostra.get(pagina), [])
        while pilha[-1][0] >= item.level:
            pilha.pop()
        pilha[-1][1].append(no)
        pilha.append((item.level, no[2]))

    def podar(nos):
        ficam = []
        for titulo, indice, filhos in nos:
            filhos = podar(filhos)
            if indice is not None or filhos:
                ficam.append((titulo, indice, filhos))
        return ficam

    return podar(raiz)


def texto_pdf(texto):
    """String do PDF em UTF-16BE, em hexadecimal: aceita qualquer caractere (o – de "Table 4–3")."""
    return (b"\xfe\xff" + texto.encode("utf-16-be")).hex().upper().encode("ascii")


def com_marcadores(dados, sumario):
    """Acrescenta os marcadores ao PDF salvo pelo pdfium, numa atualização incremental.
    O pdfium não grava marcadores; o PDF que ele salva tem tabela xref simples, o catálogo
    com /Pages e a árvore de páginas plana, e é isso que este código espera."""
    fim = dados[dados.rfind(b"trailer"):]
    raiz = int(re.search(rb"/Root (\d+) 0 R", fim).group(1))
    tamanho = int(re.search(rb"/Size (\d+)", fim).group(1))
    xref_antiga = int(re.search(rb"startxref\s+(\d+)", fim).group(1))
    info = re.search(rb"/Info (\d+) 0 R", fim)
    ident = re.search(rb"/ID\s*(\[[^\]]*\])", fim)

    def objeto(num):
        m = re.search(rb"(?:^|[\r\n])%d 0 obj\s*(<<.*?>>)\s*endobj" % num, dados, re.S)
        if not m:
            raise ValueError(f"objeto {num} não encontrado")
        return m.group(1)

    catalogo = objeto(raiz)
    if b"/Outlines" in catalogo:
        raise ValueError("o PDF já tem marcadores")
    paginas_raiz = int(re.search(rb"/Pages (\d+) 0 R", catalogo).group(1))
    kids = [int(n) for n in re.findall(rb"(\d+) 0 R", re.search(rb"/Kids\s*\[([^\]]*)\]", objeto(paginas_raiz)).group(1))]

    objs = {}
    proximo = iter(range(tamanho, 10 ** 7))

    def montar(nos, pai):
        """Grava os nós de um nível. Devolve (primeiro, último)."""
        ids = [next(proximo) for _ in nos]
        for k, (titulo, indice, filhos) in enumerate(nos):
            d = b"<< /Title <%s> /Parent %d 0 R" % (texto_pdf(titulo), pai)
            if indice is not None:
                d += b" /Dest [%d 0 R /Fit]" % kids[indice]
            if k > 0:
                d += b" /Prev %d 0 R" % ids[k - 1]
            if k < len(ids) - 1:
                d += b" /Next %d 0 R" % ids[k + 1]
            if filhos:
                primeiro, ultimo = montar(filhos, ids[k])
                d += b" /First %d 0 R /Last %d 0 R /Count -%d" % (primeiro, ultimo, len(filhos))
            objs[ids[k]] = d + b" >>"
        return ids[0], ids[-1]

    num_sumario = next(proximo)
    primeiro, ultimo = montar(sumario, num_sumario)
    objs[num_sumario] = b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (primeiro, ultimo, len(sumario))
    objs[raiz] = catalogo[:-2].rstrip() + b" /Outlines %d 0 R /PageMode /UseOutlines >>" % num_sumario

    saida = bytearray(dados)
    if not saida.endswith(b"\n"):
        saida += b"\n"
    posicoes = {}
    for num in sorted(objs):
        posicoes[num] = len(saida)
        saida += b"%d 0 obj\n%s\nendobj\n" % (num, objs[num])
    inicio_xref = len(saida)
    saida += b"xref\n"
    nums = sorted(posicoes)
    grupos = [[nums[0]]]
    for num in nums[1:]:
        if num == grupos[-1][-1] + 1:
            grupos[-1].append(num)
        else:
            grupos.append([num])
    for grupo in grupos:
        saida += b"%d %d\n" % (grupo[0], len(grupo))
        for num in grupo:
            saida += b"%010d 00000 n \n" % posicoes[num]
    trailer = b"<< /Size %d /Root %d 0 R /Prev %d" % (max(objs) + 1, raiz, xref_antiga)
    if info:
        trailer += b" /Info %s 0 R" % info.group(1)
    if ident:
        trailer += b" /ID " + ident.group(1)
    saida += b"trailer\n" + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % inicio_xref
    return bytes(saida)


def conferir_marcadores(caminho, livro, paginas):
    """Os marcadores da amostra têm de ser os do livro que caem nas páginas dela, na mesma
    ordem, com o mesmo nível e a página renumerada."""
    def com_pagina(doc, traduzir):
        lista = []
        for item in doc.get_toc():
            dest = item.get_dest()
            indice = dest.get_index() if dest is not None else None
            pagina = traduzir(indice + 1) if indice is not None else None
            if pagina is not None:
                lista.append((item.get_title(), item.level, pagina))
        return lista

    indice_na_amostra = {p: i + 1 for i, p in enumerate(paginas)}
    esperado = com_pagina(livro, indice_na_amostra.get)
    amostra = pdfium.PdfDocument(str(caminho))
    obtido = com_pagina(amostra, lambda p: p)
    total, n_paginas = sum(1 for _ in amostra.get_toc()), len(amostra)
    amostra.close()
    if obtido != esperado:
        raise SystemExit(f"❌ Marcadores da amostra diferentes dos do livro: {len(obtido)} x {len(esperado)}")
    if n_paginas != len(paginas):
        raise SystemExit(f"❌ A amostra tem {n_paginas} páginas, e não {len(paginas)}")
    return len(obtido), total


def gerar_amostra(caminho_livro, pasta):
    livro = pdfium.PdfDocument(str(caminho_livro))
    paginas = [p for p, _ in PAGINAS]
    amostra = pdfium.PdfDocument.new()
    amostra.import_pages(livro, [p - 1 for p in paginas])
    buffer = io.BytesIO()
    amostra.save(buffer)
    amostra.close()

    pasta.mkdir(parents=True)
    destino = pasta / "core_amostra.pdf"
    destino.write_bytes(com_marcadores(buffer.getvalue(), marcadores_da_amostra(livro, paginas)))
    com_destino, total = conferir_marcadores(destino, livro, paginas)
    livro.close()

    mapa = {"livro": Path(caminho_livro).name,
            "paginas": [{"amostra": i + 1, "livro": p, "motivo": m} for i, (p, m) in enumerate(PAGINAS)]}
    (pasta / "mapa.json").write_text(json.dumps(mapa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"✅ core_amostra: {len(paginas)} páginas, {destino.stat().st_size / 1e6:.1f} MB, "
          f"{com_destino} marcadores com página (+{total - com_destino} pais sem página)")


def copiar_livro(caminho_livro, saida_livro, pasta):
    """Cópia do PDF e da referência (md, CSV e progresso salvo) da conversão do livro inteiro."""
    nome = caminho_livro.stem
    seguro = re.sub(r"[^\w.-]+", "_", nome).strip("_") or "documento"  # o nome_seguro do script
    md = saida_livro / f"{nome}_completo.md"
    csv = saida_livro / f"{nome}_qualidade.csv"
    cache = saida_livro / f"{seguro}_docling"
    for item in (md, csv, cache / "manifesto.json", cache / "unidades"):
        if not item.exists():
            raise SystemExit(f"❌ Não achei {item}")
    referencia = pasta / "referencia"
    referencia.mkdir(parents=True)
    shutil.copy2(caminho_livro, pasta / caminho_livro.name)  # copy2 mantém a data: o manifesto confere
    shutil.copy2(md, referencia / md.name)
    shutil.copy2(csv, referencia / csv.name)
    shutil.copytree(cache, referencia / cache.name, ignore=shutil.ignore_patterns("*.tmp"))
    print(f"✅ core_completo: {caminho_livro.name} e a conversão dele copiados")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    caminho_livro, saida_livro, fixtures = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    for nome, gerar in (("core_completo", lambda p: copiar_livro(caminho_livro, saida_livro, p)),
                        ("core_amostra", lambda p: gerar_amostra(caminho_livro, p))):
        if (fixtures / nome).exists():
            print(f"⏭️  {fixtures / nome} já existe: pulado")
        else:
            gerar(fixtures / nome)
