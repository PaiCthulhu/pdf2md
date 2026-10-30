"""Relatório de qualidade por página (<nome>_qualidade.csv)."""

import csv
import json

from .config import OBS_ALTERNATIVO, OBS_SEGURO, OBS_TEXTO, OBS_FALHOU
from .util import resumir_intervalos
from .progresso import arquivos_unidade


def relatorio_qualidade(unidades, ctx, caminho_csv):
    linhas = {}
    for tipo, pags in unidades:
        arq = arquivos_unidade(ctx, tipo, pags).qualidade
        if not arq.exists():
            continue
        try:
            for pag, dados in json.loads(arq.read_text(encoding="utf-8")).items():
                linhas[int(pag)] = {"tipo": tipo, **dados}
        except (OSError, ValueError):
            continue

    if not linhas:
        print("ℹ️  Relatório de qualidade indisponível (versão do Docling sem notas de confiança).")
        return

    colunas = ["pagina", "tipo", "nota", "pior", "media", "ocr", "layout", "tabelas", "texto", "obs"]
    with open(caminho_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(colunas)
        for pag in sorted(linhas):
            d = linhas[pag]
            w.writerow([pag] + ["" if d.get(c) is None else d.get(c) for c in colunas[1:]])

    com_nota = {p: d for p, d in linhas.items() if d.get("nota")}
    ruins = [p for p, d in com_nota.items() if "poor" in (d.get("nota"), d.get("pior"))]
    atencao = [p for p, d in com_nota.items()
               if p not in ruins and "fair" in (d.get("nota"), d.get("pior"))]
    boas = len(com_nota) - len(ruins) - len(atencao)
    alternativas = [p for p, d in linhas.items() if d.get("obs") == OBS_ALTERNATIVO]
    seguras = [p for p, d in linhas.items() if d.get("obs") == OBS_SEGURO]
    simples = [p for p, d in linhas.items() if d.get("obs") == OBS_TEXTO]
    falhas = [p for p, d in linhas.items() if d.get("obs") == OBS_FALHOU]

    print(f"\n📊 Qualidade ({caminho_csv.name}):")
    if com_nota:
        print(f"   🔴 Revisar ({len(ruins)}): {resumir_intervalos(ruins)}")
        print(f"   🟡 Atenção ({len(atencao)}): {resumir_intervalos(atencao)}")
        print(f"   🟢 Boas    ({boas})")
    if alternativas:
        print(f"   🔁 Leitor de PDF alternativo ({len(alternativas)}): {resumir_intervalos(alternativas)}")
    if seguras:
        print(f"   🛟 Modo seguro, sem tabelas/figuras ({len(seguras)}): {resumir_intervalos(seguras)}")
    if simples:
        print(f"   📄 Só texto simples ({len(simples)}): {resumir_intervalos(simples)}")
    if falhas:
        print(f"   ❌ Não convertidas ({len(falhas)}): {resumir_intervalos(falhas)}")
