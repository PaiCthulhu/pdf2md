"""Utilitários: intervalos de páginas, nomes de arquivo, gravação atômica e o id de cada trecho."""

import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

from .config import MARCAR_QUEBRA_DE_PAGINA, MARCADOR_PAGINA


def resumir_intervalos(paginas):
    """[1,2,3,7,9,10] -> '1-3, 7, 9-10'"""
    if not paginas:
        return "-"
    paginas = sorted(paginas)
    partes, inicio, anterior = [], paginas[0], paginas[0]
    for p in paginas[1:]:
        if p == anterior + 1:
            anterior = p
            continue
        partes.append(f"{inicio}-{anterior}" if inicio != anterior else str(inicio))
        inicio = anterior = p
    partes.append(f"{inicio}-{anterior}" if inicio != anterior else str(inicio))
    return ", ".join(partes)


def parse_paginas(entrada_str, total_paginas):
    texto = entrada_str.strip().lower()
    if texto in ("todas", "t", "all", "a", ""):
        return list(range(1, total_paginas + 1))

    paginas = set()
    for parte in texto.split(","):
        parte = parte.strip()
        try:
            if "-" in parte:
                inicio, fim = (int(x) for x in parte.split("-", 1))
                if inicio > fim:
                    inicio, fim = fim, inicio
                paginas.update(range(inicio, fim + 1))
            elif parte:
                paginas.add(int(parte))
        except ValueError:
            print(f"⚠️  Trecho ignorado: '{parte}'")

    return sorted(p for p in paginas if 1 <= p <= total_paginas)


def nome_seguro(texto):
    return re.sub(r"[^\w.-]+", "_", texto).strip("_") or "documento"


def nome_saida(nome_base, paginas, total):
    if len(paginas) == total:
        return f"{nome_base}_completo.md"
    if len(paginas) == 1:
        return f"{nome_base}_pag_{paginas[0]}.md"
    return f"{nome_base}_paginas_{resumir_intervalos(paginas).replace(', ', '_')}.md"


def separador_md():
    return f"\n\n{MARCADOR_PAGINA}\n\n" if MARCAR_QUEBRA_DE_PAGINA else "\n\n"


def gravar_atomico(caminho, texto):
    """Grava em .tmp e renomeia: um arquivo nunca fica pela metade se o processo cair."""
    caminho = Path(caminho)
    tmp = caminho.with_name(caminho.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, caminho)


def erro_de_memoria(texto):
    return "out of memory" in str(texto).lower()


def id_unidade(tipo, pags):
    base = f"{pags[0]:05d}-{pags[-1]:05d}_{tipo}"
    if pags[-1] - pags[0] + 1 != len(pags):  # seleção com buracos
        base += "_" + hashlib.md5(",".join(map(str, pags)).encode()).hexdigest()[:6]
    return base


def agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
