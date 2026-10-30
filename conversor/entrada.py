"""Entrada, interativa ou pela linha de comando: os argumentos, as variáveis de ambiente e a
fila de PDFs."""

import argparse
import os
import sys
from pathlib import Path

from . import config
from .config import LOTE_GPU, VARIAVEL_FIGURAS, VARIAVEL_LINKS, MODOS_CLI, log
from .vigia import Vigia
from .processamento import processar_pdf


def obter_arquivo_pdf():
    pdfs_locais = sorted(f for f in os.listdir(".") if f.lower().endswith(".pdf"))

    print("\n--- 📁 SELEÇÃO DO ARQUIVO PDF ---")
    if pdfs_locais:
        print("Arquivos PDF na pasta atual:")
        for idx, pdf in enumerate(pdfs_locais, 1):
            print(f"  [{idx}] {pdf}")
        print("\nDigite o número, aperte Enter para o 1º, ou informe outro caminho.")
    else:
        print("Nenhum PDF na pasta atual.")

    while True:
        entrada = input("\n👉 Nome, número ou caminho do PDF: ").strip()
        if not entrada and pdfs_locais:
            return pdfs_locais[0]
        if entrada.isdigit():
            idx = int(entrada) - 1
            if 0 <= idx < len(pdfs_locais):
                return pdfs_locais[idx]
        caminho = entrada.strip("\"'")
        if os.path.isfile(caminho) and caminho.lower().endswith(".pdf"):
            return caminho
        print("❌ Arquivo não encontrado ou inválido. Tente novamente.")


def coletar_pdfs(entradas):
    arquivos = []
    for e in entradas:
        p = Path(e.strip("\"'"))
        if p.is_dir():
            arquivos.extend(sorted(x for x in p.iterdir()
                                   if x.is_file() and x.suffix.lower() == ".pdf"))
        elif p.is_file() and p.suffix.lower() == ".pdf":
            arquivos.append(p)
        else:
            print(f"⚠️  Ignorado (não é PDF nem pasta): {e}")
    vistos, unicos = set(), []
    for a in arquivos:
        chave = a.resolve()
        if chave not in vistos:
            vistos.add(chave)
            unicos.append(a)
    return unicos


def ler_argumentos():
    ap = argparse.ArgumentParser(
        description="Converte PDFs (nativos, escaneados ou mistos) para Markdown com Docling.")
    ap.add_argument("entradas", nargs="*",
                    help="PDFs e/ou pastas com PDFs. Sem nada: modo interativo.")
    ap.add_argument("-p", "--paginas", default="todas",
                    help="Páginas: 'todas', '10-20', '1, 5, 10-15' (padrão: todas)")
    ap.add_argument("-m", "--modo", choices=list(MODOS_CLI), default="auto",
                    help="auto (padrão), nativo ou escaneado")
    ap.add_argument("-o", "--saida", default=None,
                    help="Pasta de saída (padrão: a mesma pasta de cada PDF)")
    ap.add_argument("--recomecar", action="store_true",
                    help="Ignora o progresso salvo e converte tudo de novo")
    figuras = ap.add_mutually_exclusive_group()
    figuras.add_argument("--com-figuras", action="store_true",
                         help=f"Extrai as figuras mesmo com {VARIAVEL_FIGURAS}=0")
    figuras.add_argument("--sem-figuras", action="store_true",
                         help="Não extrai figuras (só o marcador <!-- image -->)")
    ap.add_argument("--leitor-alternativo", action="store_true",
                    help="Usa o leitor de PDF pypdfium2 desde o início "
                         "(para PDFs em que o leitor padrão cai em muitas páginas)")
    return ap.parse_args()


def ler_variavel(nome, validos):
    """Valor da variável de ambiente, se for um dos válidos; avisa e ignora os outros."""
    valor = os.environ.get(nome, "").strip()
    if valor and valor not in validos:
        print(f"⚠️  {nome}={valor!r} ignorada (use {', '.join(validos[:-1])} ou {validos[-1]}).")
        return None
    return valor or None


def main():
    opcoes = ler_argumentos()
    figuras = ler_variavel(VARIAVEL_FIGURAS, ("0", "1"))
    if figuras is not None:
        config.SALVAR_FIGURAS = figuras == "1"
    links = ler_variavel(VARIAVEL_LINKS, ("0", "1", "2"))
    if links is not None:
        config.LINKS_NO_SUMARIO = int(links)
    if opcoes.com_figuras:
        config.SALVAR_FIGURAS = True
    elif opcoes.sem_figuras:
        config.SALVAR_FIGURAS = False

    # O Docling começa a carregar em segundo plano enquanto você responde às perguntas
    vigia = Vigia(LOTE_GPU)
    vigia.iniciar()

    try:
        if not opcoes.entradas:
            processar_pdf(obter_arquivo_pdf(), opcoes, vigia, interativo=True)
        else:
            pdfs = coletar_pdfs(opcoes.entradas)
            if not pdfs:
                print("❌ Nenhum PDF encontrado.")
                sys.exit(1)

            print(f"\n📚 {len(pdfs)} PDF(s) na fila.")
            com_erro = []
            for i, caminho in enumerate(pdfs, 1):
                prefixo = f"[{i}/{len(pdfs)}] " if len(pdfs) > 1 else ""
                try:
                    processar_pdf(caminho, opcoes, vigia, prefixo=prefixo)
                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    log.error(f"Erro em '{caminho}': {e}")
                    com_erro.append(caminho)

            if len(pdfs) > 1:
                print(f"\n📚 Fila concluída: {len(pdfs) - len(com_erro)} ok, {len(com_erro)} com erro.")
                for c in com_erro:
                    print(f"   ❌ {c}")

        if vigia.quedas:
            print(f"\n🧯 O Docling caiu {vigia.quedas} vez(es) e foi reiniciado. "
                  f"Detalhes técnicos em: {vigia.log}")

    except KeyboardInterrupt:
        print("\n\n⏸️  Interrompido. O progresso foi salvo — rode o mesmo comando para continuar.")
        vigia.encerrar(rapido=True)
        sys.exit(130)
    except RuntimeError as e:
        print(f"\n❌ {e}")
        vigia.encerrar()
        sys.exit(1)
    vigia.encerrar()
