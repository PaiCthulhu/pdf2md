"""Gera PDFs sintéticos para testar o conversor (só CPU, leva segundos).

Uso: .venv/Scripts/python.exe -I testes/gerar_pdf_teste.py <destino.pdf> [misto|figura|nativo6|marcadores|sumario|sumario_sem_marcadores]
  misto       (padrão) pág. 1 com texto digital e tabela 4x3; pág. 2 = a pág. 1 como imagem a
              200 DPI, sem camada de texto (o conversor classifica como escaneada)
  figura      igual ao misto, com um gráfico de barras (imagem) na pág. 1
  nativo6     seis cópias da pág. 1 digital
  marcadores  3 páginas com sumário (marcadores) de 3 níveis: abertura de capítulo sem título
              no texto, seis títulos de 13 pt com marcador (um com erro de digitação), um de
              13 pt sem marcador e um de 10 pt sem marcador
  sumario     3 páginas: pág. 1 = página de sumário em texto corrido ("Strength ..... 1"), com a
              numeração impressa uma página atrás da do PDF; "Strength" existe nas págs. 2 e 3;
              a entrada "Missing Section" não tem título. Com marcadores de 2 níveis
  sumario_sem_marcadores  o mesmo, sem os marcadores
"""
import sys
import pypdfium2 as pdfium

destino = sys.argv[1]


def serializar(objs):
    """PDF mínimo a partir da lista de objetos (o 1º é o Catalog)."""
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        pdf += b"%010d 00000 n \n" % off
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(pdf)


def texto(fonte, tam, y, s):
    """Uma linha de texto a 72 pt da margem. F1 = Helvetica-Bold, F2 = Helvetica."""
    return f"BT /{fonte} {tam} Tf 72 {y} Td ({s}) Tj ET"


def montar_pdf(paginas, sumario=None):
    """PDF com uma página por lista de linhas e, se houver, os marcadores: sumario é uma lista
    de (título, índice da página, filhos)."""
    objs = {}
    proximo = iter(range(1, 1000))
    catalogo, raiz, f1, f2 = (next(proximo) for _ in range(4))
    ids_pag = []
    for linhas in paginas:
        pag, cont = next(proximo), next(proximo)
        dados = "\n".join(linhas).encode("latin-1")
        objs[cont] = b"<< /Length %d >>\nstream\n" % len(dados) + dados + b"\nendstream"
        objs[pag] = (b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] "
                     b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                     % (raiz, f1, f2, cont))
        ids_pag.append(pag)

    def montar(itens, pai):
        """Objetos dos marcadores. Devolve (primeiro, último, quantos visíveis)."""
        ids = [next(proximo) for _ in itens]
        total = 0
        for i, (titulo, pag, filhos) in enumerate(itens):
            d = b"<< /Title (%s) /Parent %d 0 R /Dest [%d 0 R /Fit]" % (titulo.encode("latin-1"), pai, ids_pag[pag])
            if i > 0:
                d += b" /Prev %d 0 R" % ids[i - 1]
            if i < len(ids) - 1:
                d += b" /Next %d 0 R" % ids[i + 1]
            if filhos:
                primeiro, ultimo, n = montar(filhos, ids[i])
                d += b" /First %d 0 R /Last %d 0 R /Count %d" % (primeiro, ultimo, n)
                total += n
            objs[ids[i]] = d + b" >>"
            total += 1
        return ids[0], ids[-1], total

    if sumario:
        raiz_sumario = next(proximo)
        primeiro, ultimo, n = montar(sumario, raiz_sumario)
        objs[raiz_sumario] = b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (primeiro, ultimo, n)
        objs[catalogo] = b"<< /Type /Catalog /Pages %d 0 R /Outlines %d 0 R >>" % (raiz, raiz_sumario)
    else:
        objs[catalogo] = b"<< /Type /Catalog /Pages %d 0 R >>" % raiz
    objs[raiz] = (b"<< /Type /Pages /Kids [%s] /Count %d >>"
                  % (b" ".join(b"%d 0 R" % p for p in ids_pag), len(ids_pag)))
    objs[f1] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"
    objs[f2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    return serializar([objs[i] for i in range(1, len(objs) + 1)])


def pdf_com_sumario(com_marcadores):
    """Página de sumário em texto corrido, com a numeração impressa uma página atrás da do PDF;
    "Strength" aparece duas vezes (o número da página desempata) e "Missing Section" não existe."""
    entradas = [("Ability Scores", 1), ("Strength", 1), ("Gear", 2), ("Strength", 2), ("Missing Section", 2)]
    paginas = [[texto("F1", 18, 720, "Contents")]
               + [texto("F2", 12, 690 - 20 * i, f"{nome} {'.' * 40} {pag}") for i, (nome, pag) in enumerate(entradas)],
               [texto("F1", 18, 720, "Ability Scores"),
                texto("F2", 11, 698, "Every character has ability scores that describe their talents."),
                texto("F1", 13, 664, "Strength"),
                texto("F2", 11, 646, "Strength measures the raw physical power of a character.")],
               [texto("F1", 18, 720, "Gear"),
                texto("F2", 11, 698, "Adventurers carry weapons, armor and tools on their travels."),
                texto("F1", 13, 664, "Strength"),
                texto("F2", 11, 646, "Strength of materials decides how much punishment gear can take.")]]
    sumario = [("Contents", 0, []), ("Ability Scores", 1, [("Strength", 1, [])]),
               ("Gear", 2, [("Strength", 2, [])])]
    return montar_pdf(paginas, sumario if com_marcadores else None)


def pdf_com_marcadores():
    # Pág. 1: abertura de capítulo; o nome do capítulo só existe no marcador
    paginas = [[texto("F2", 12, 700, "Welcome to the first chapter of this synthetic test book."),
                texto("F2", 12, 682, "It explains how the converter assigns heading levels.")]]
    # Pág. 2: seção de 18 pt e seis subtítulos de 13 pt, todos com marcador
    linhas = [texto("F1", 18, 720, "Ability Scores"),
              texto("F2", 11, 698, "Every character has six ability scores that describe their talents.")]
    y = 664
    for nome in ["Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"]:
        linhas += [texto("F1", 13, y, nome),
                   texto("F2", 11, y - 18, f"{nome} measures one of the core talents of a character.")]
        y -= 56
    paginas.append(linhas)
    # Pág. 3: capítulo com título no texto; "Longsword" (13 pt) e "Construction" (10 pt) sem marcador
    paginas.append([texto("F1", 22, 720, "Chapter 2 - Gear"),
                    texto("F1", 18, 680, "Equipment"),
                    texto("F2", 11, 658, "Adventurers carry weapons, armor and tools on their travels."),
                    texto("F1", 13, 620, "Longsword"),
                    texto("F2", 11, 602, "A versatile blade favored by many fighters across the realm."),
                    texto("F1", 10, 570, "Construction"),
                    texto("F2", 11, 552, "Forged from steel by a skilled smith over several long days.")])
    atributos = ["Strength", "Dexterity", "Constitutoin", "Intelligence", "Wisdom", "Charisma"]
    sumario = [("Chapter 1 - Testing", 0, [("Ability Scores", 1, [(n, 1, []) for n in atributos])]),
               ("Chapter 2 - Gear", 2, [("Equipment", 2, [])])]
    return montar_pdf(paginas, sumario)


GERADOS_DIRETO = {"marcadores": pdf_com_marcadores,
                  "sumario": lambda: pdf_com_sumario(com_marcadores=True),
                  "sumario_sem_marcadores": lambda: pdf_com_sumario(com_marcadores=False)}
if len(sys.argv) > 2 and sys.argv[2] in GERADOS_DIRETO:
    with open(destino, "wb") as f:
        f.write(GERADOS_DIRETO[sys.argv[2]]())
    print(f"ok: {destino} ({len(pdfium.PdfDocument(destino))} páginas)")
    sys.exit()

linhas = [
    "BT /F1 22 Tf 72 720 Td (Quarterly Sales Report) Tj ET",
    "BT /F2 12 Tf 72 690 Td (This page has native digital text and is used to test the converter.) Tj ET",
    "BT /F2 12 Tf 72 672 Td (Sales grew in every region, led by the North with a strong third quarter.) Tj ET",
]
# Tabela 4x3 com bordas
x0, y0, larg, alt, cols, rows = 72, 560, 150, 24, 3, 4
dados = [["Region", "Q2", "Q3"], ["North", "1,200", "1,850"], ["South", "980", "1,040"], ["West", "1,430", "1,510"]]
for r in range(rows + 1):
    y = y0 + 4 * alt - r * alt
    linhas.append(f"{x0} {y} m {x0 + cols * larg} {y} l S")
for c in range(cols + 1):
    x = x0 + c * larg
    linhas.append(f"{x} {y0} m {x} {y0 + rows * alt} l S")
for r, linha in enumerate(dados):
    for c, texto in enumerate(linha):
        fonte = "/F1" if r == 0 else "/F2"
        y = y0 + (rows - r - 1) * alt + 8
        linhas.append(f"BT {fonte} 11 Tf {x0 + c * larg + 8} {y} Td ({texto}) Tj ET")
linhas.append("BT /F2 12 Tf 72 520 Td (Total revenue for the period reached 4,400 thousand dollars.) Tj ET")
conteudo = "\n".join(linhas).encode("latin-1")

objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
    b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    b"<< /Length %d >>\nstream\n" % len(conteudo) + conteudo + b"\nendstream",
]
modo = sys.argv[2] if len(sys.argv) > 2 else "misto"
nativo = pdfium.PdfDocument(serializar(objs))

if modo == "figura":
    # Gráfico de barras como imagem na pág. 1, abaixo do texto
    from PIL import Image, ImageDraw
    graf = Image.new("RGB", (600, 300), "white")
    g = ImageDraw.Draw(graf)
    for i, (h, cor) in enumerate([(180, "#2f6fdf"), (120, "#df6f2f"), (230, "#2fa05a")]):
        g.rectangle([80 + i * 170, 270 - h, 180 + i * 170, 270], fill=cor)
    g.line([60, 270, 580, 270], fill="black", width=3)
    img = pdfium.PdfImage.new(nativo)
    img.set_bitmap(pdfium.PdfBitmap.from_pil(graf))
    img.set_matrix(pdfium.PdfMatrix().scale(300, 150).translate(72, 330))
    pag1 = nativo[0]  # mesmo objeto de página para inserir e gerar o conteúdo
    pag1.insert_obj(img)
    pag1.gen_content()

saida = pdfium.PdfDocument.new()
if modo == "nativo6":
    saida.import_pages(nativo, [0] * 6)
    saida.save(destino)
    print(f"ok: {destino} ({len(saida)} páginas)")
    sys.exit()
saida.import_pages(nativo, [0])

# Página 2: render da página 1 a 200 DPI colado como imagem (sem camada de texto)
imagem = nativo[0].render(scale=200 / 72).to_pil().convert("L")
pagina = saida.new_page(612, 792)
obj = pdfium.PdfImage.new(saida)
obj.set_bitmap(pdfium.PdfBitmap.from_pil(imagem))
obj.set_matrix(pdfium.PdfMatrix().scale(612, 792))
pagina.insert_obj(obj)
pagina.gen_content()
saida.save(destino)
print(f"ok: {destino} ({len(saida)} páginas)")
